"""AWS Lambda handler for API Gateway HTTP API (v2) endpoints.

Authenticated farmer routes (Authorization: Bearer <token>):
- GET    /me                    Current farmer profile + counts
- PUT    /me                    Update farmer profile & alert preferences
- DELETE /me                    Delete farmer account and all owned data
- GET    /fields                List farmer's fields
- POST   /fields                Create field (with optional boundary polygon)
- GET    /fields/{id}           Single field detail + its crop plantings
- PUT    /fields/{id}           Update field
- DELETE /fields/{id}           Delete field and its linked plantings
- GET    /plantings             List farmer's crop plantings (?fieldId= optional)
- POST   /plantings             Add crop planting to an owned field
- PUT    /plantings/{id}        Update planting stage, season, dates, status
- DELETE /plantings/{id}        Delete planting
- GET    /my-risk               Tonight's frost risk across active plantings
- GET    /my-alerts             Farmer's alert history
- POST   /my-alerts/read        Mark an alert as read

Public & auth routes:
- GET    /health                Service status
- GET    /catalog               Crop catalog, stages, seasons, capabilities
- POST   /auth/register         Create farmer person account (hashed password)
- POST   /auth/login            Sign in and obtain session token
- POST   /auth/logout           Revoke session token

Legacy routes (preserved for existing clients/tests; email redacted):
- GET    /farmers
- POST   /farmers
- DELETE /farmers/{id}
- GET    /risk
- POST   /simulate-cold-wave    Restricted unless sample mode or authenticated
- GET    /alerts
- GET    /feedback
- GET    /feedback-summary
"""

from __future__ import annotations

import html
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from core.auth import (
    generate_session_token,
    hash_password,
    make_session_expiry,
    normalize_email,
    validate_email,
    validate_password,
    verify_password,
)
from core.config import (
    CROP_ALIASES,
    CROP_CATALOG,
    CROP_THRESHOLDS,
    GROWING_SEASONS,
    RISK_RANK,
)
from core.crop_catalogue import (
    CROP_CATEGORIES,
    FULL_CROP_CATALOGUE,
    GROWING_SEASONS_V2,
    STAGE_GROUPS,
    get_catalogue_crop,
    suggest_crops_for_location,
)
from core.feedback import normalize_answer, summarize_feedback, validate_feedback_submission
from core.geo import compute_area_estimates, normalize_boundary
from shared.evaluator import evaluate_farmer, evaluate_planting, prefetch_forecasts_for_fields
from shared.polly_client import create_presigned_audio_url
from shared.store import get_store, is_sample_data_mode


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

VALID_PLANTING_STATUSES = ("active", "planned", "harvested", "inactive")
SUPPORTED_PLANTING_CROPS = set(CROP_THRESHOLDS.keys()) | set(CROP_ALIASES.keys())

CORS_HEADERS = {
    "Content-Type": "application/json",
    "Access-Control-Allow-Origin": os.environ.get("ALLOWED_ORIGIN", "*"),
    "Access-Control-Allow-Headers": "Content-Type,Authorization",
    "Access-Control-Allow-Methods": "GET,POST,PUT,DELETE,OPTIONS",
}


def _response(status_code: int, body: Any) -> Dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": CORS_HEADERS,
        "body": json.dumps(body, ensure_ascii=False),
    }


def _html_response(status_code: int, title: str, message_hi: str, message_en: str) -> Dict[str, Any]:
    page = (
        "<!DOCTYPE html><html lang='hi'><head><meta charset='UTF-8'/>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'/>"
        f"<title>{html.escape(title)} — KisanOne</title>"
        "<style>body{font-family:Inter,'Noto Sans Devanagari',system-ui,sans-serif;background:#F8FAF7;color:#17231C;"
        "display:grid;place-items:center;min-height:100vh;margin:0;padding:16px;}"
        ".card{background:#fff;border:1px solid #E2E8E1;border-radius:16px;max-width:440px;"
        "width:100%;padding:28px;text-align:center;box-shadow:0 4px 16px rgba(23,35,28,.06);}"
        "h1{margin:0 0 12px;font-size:1.3rem;color:#237A45;}p{margin:8px 0;line-height:1.55;}"
        ".en{color:#637168;font-size:.9rem;}</style></head><body><div class='card'>"
        f"<h1>KisanOne · {html.escape(title)}</h1>"
        f"<p><strong>{html.escape(message_hi)}</strong></p>"
        f"<p class='en'>{html.escape(message_en)}</p>"
        "</div></body></html>"
    )
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "text/html; charset=utf-8",
            "Access-Control-Allow-Origin": CORS_HEADERS["Access-Control-Allow-Origin"],
        },
        "body": page,
    }


def _parse_body(event: Dict[str, Any]) -> Dict[str, Any]:
    raw = event.get("body")
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("Request body must be a JSON object.")
        return parsed
    except json.JSONDecodeError:
        raise ValueError("Request body must be valid JSON.")


def _get_header(event: Dict[str, Any], name: str) -> str:
    headers = event.get("headers") or {}
    lower_name = name.lower()
    for k, v in headers.items():
        if str(k).lower() == lower_name:
            return str(v or "")
    return ""


def _extract_bearer_token(event: Dict[str, Any]) -> Optional[str]:
    auth_header = _get_header(event, "authorization").strip()
    if not auth_header:
        return None
    parts = auth_header.split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip() or None
    return None


def _authenticate(event: Dict[str, Any], db: Any) -> Optional[Dict[str, Any]]:
    raw_token = _extract_bearer_token(event)
    if not raw_token:
        return None
    sess = db.get_session(raw_token)
    if not sess:
        return None
    return db.get_account_by_id(sess["accountId"], include_secret=False)


def _redact_public_farmer(farmer: Dict[str, Any]) -> Dict[str, Any]:
    copy = dict(farmer)
    copy.pop("email", None)
    copy.pop("subscriptionArn", None)
    return copy


def _subscribe_farmer_sns(email: str, filter_id: str, sns_client: Any = None) -> Optional[str]:
    topic_arn = os.environ.get("ALERTS_TOPIC_ARN", "")
    if not topic_arn or not email or is_sample_data_mode():
        return None
    try:
        client = sns_client
        if client is None:
            import boto3
            client = boto3.client("sns")
        resp = client.subscribe(
            TopicArn=topic_arn,
            Protocol="email",
            Endpoint=email,
            Attributes={"FilterPolicy": json.dumps({"farmerId": [filter_id]})},
            ReturnSubscriptionArn=True,
        )
        return resp.get("SubscriptionArn")
    except Exception as exc:
        logger.warning("SNS subscribe failed for %s: %s", filter_id, exc)
        return None


def _unsubscribe_farmer_sns(subscription_arn: Optional[str], sns_client: Any = None) -> None:
    if not subscription_arn or "pending" in subscription_arn.lower() or is_sample_data_mode():
        return
    try:
        client = sns_client
        if client is None:
            import boto3
            client = boto3.client("sns")
        client.unsubscribe(SubscriptionArn=subscription_arn)
    except Exception as exc:
        logger.warning("SNS unsubscribe skipped for %s: %s", subscription_arn, exc)


def _latest_alerts_by_farmer(alerts: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    latest: Dict[str, Dict[str, Any]] = {}
    for a in alerts:
        fid = a.get("farmerId")
        if fid and fid not in latest:
            latest[fid] = a
    return latest


def _validate_lat_lng(body: Dict[str, Any]) -> tuple[float, float]:
    try:
        lat = float(body["lat"])
        lng = float(body["lng"])
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0):
            raise ValueError("out of range")
        return round(lat, 6), round(lng, 6)
    except (KeyError, TypeError, ValueError):
        raise ValueError("Valid numeric lat and lng are required.")


def _resolve_crop_input(raw_crop: str) -> str:
    norm = (raw_crop or "").strip().lower()
    if norm == "custom":
        return "custom"
    if get_catalogue_crop(norm) or norm in SUPPORTED_PLANTING_CROPS:
        return norm
    raise ValueError(f"Unknown crop '{raw_crop}'. Choose from the crop catalogue or select Other Crop.")


def _validate_iso_date(raw: str, field_label: str) -> str:
    val = str(raw or "").strip()
    if not val:
        return ""
    try:
        datetime.strptime(val, "%Y-%m-%d")
        return val
    except ValueError:
        raise ValueError(f"{field_label} must be a valid date (YYYY-MM-DD).")


def _validate_crop_dates(sowing: str, harvest: str) -> tuple[str, str]:
    s = _validate_iso_date(sowing, "Sowing date")
    h = _validate_iso_date(harvest, "Expected harvest date")
    if s and h and h < s:
        raise ValueError("Expected harvest date cannot be earlier than the sowing date.")
    return s, h


def _normalize_alert_prefs(raw: Any, default_lang: str = "hi") -> Dict[str, Any]:
    src = raw if isinstance(raw, dict) else {}
    lang_raw = str(src.get("language") or default_lang or "hi").lower()
    return {
        "language": "en" if lang_raw.startswith("en") else "hi",
        "emailNotifications": bool(src.get("emailNotifications", False)),
        "eveningWarning": bool(src.get("eveningWarning", True)),
        "voicePlayback": bool(src.get("voicePlayback", True)),
    }


def _rank_sort_key(item: Dict[str, Any]) -> tuple[int, int]:
    lbl = str(item.get("label", "Low"))
    if lbl == "Unavailable":
        return (-1, -1)
    if lbl == "Unsupported":
        return (-2, -2)
    return (RISK_RANK.get(lbl, 0), int(item.get("score") or 0))


def _build_fields_with_risk(
    fields: List[Dict[str, Any]],
    all_plantings: List[Dict[str, Any]],
    evaluated_active: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    risk_by_planting = {p["plantingId"]: p for p in evaluated_active if p.get("plantingId")}
    result = []
    for fld in fields:
        fid = fld["fieldId"]
        f_plantings = [p for p in all_plantings if p.get("fieldId") == fid]
        active_risks = [risk_by_planting[p["plantingId"]] for p in f_plantings if p["plantingId"] in risk_by_planting]
        known_risks = [r for r in active_risks if r.get("label") not in ("Unavailable", "Unsupported")]
        known_risks.sort(key=_rank_sort_key, reverse=True)
        unavail_only = [r for r in active_risks if r.get("label") == "Unavailable"]
        highest = known_risks[0] if known_risks else (unavail_only[0] if unavail_only else (active_risks[0] if active_risks else None))
        air_vals = [r["min_air_temp_c"] for r in active_risks if r.get("min_air_temp_c") is not None]
        leaf_vals = [r["min_estimated_leaf_temp_c"] for r in active_risks if r.get("min_estimated_leaf_temp_c") is not None]
        sources = sorted({str(r.get("data_source", "")) for r in active_risks if r.get("data_source")})
        area_acres = fld.get("areaAcres") if fld.get("areaAcres") is not None else fld.get("manualAreaAcres")
        area_source = "estimated_polygon" if fld.get("areaAcres") is not None else ("manual_entry" if fld.get("manualAreaAcres") is not None else None)
        result.append({
            **fld,
            "areaAcres": area_acres,
            "areaSource": area_source,
            "plantingCount": len(f_plantings),
            "activeCropCount": len([p for p in f_plantings if p.get("status", "active") == "active"]),
            "highestRiskLabel": highest["label"] if highest else "None",
            "highestRiskScore": highest["score"] if (highest and highest.get("score") is not None) else 0,
            "minAirTempC": min(air_vals) if air_vals else None,
            "minLeafTempC": min(leaf_vals) if leaf_vals else None,
            "dataSource": sources[0] if len(sources) == 1 else ("mixed" if sources else None),
            "isCached": any(r.get("isCached") or r.get("data_source") == "open_meteo_cached" for r in active_risks),
            "weatherFetchedAt": highest.get("weatherFetchedAt") if highest else None,
            "cacheAgeMinutes": highest.get("cacheAgeMinutes") if highest else None,
            "weatherError": highest.get("weather_error") if highest else None,
            "crops": [
                {
                    "plantingId": p["plantingId"],
                    "crop": p["crop"],
                    "customCropName": p.get("customCropName", ""),
                    "isCustom": bool(p.get("isCustom") or p["crop"] == "custom"),
                    "stage": p.get("stage", ""),
                    "stageDisplay": p.get("stageDisplay", p.get("stage", "")),
                    "season": p.get("season", ""),
                    "variety": p.get("variety", ""),
                    "status": p.get("status", "active"),
                    "sowingDate": p.get("sowingDate", ""),
                    "expectedHarvestDate": p.get("expectedHarvestDate", ""),
                    "areaOccupied": p.get("areaOccupied", ""),
                    "notes": p.get("notes", ""),
                    "supportedForFrost": bool(
                        risk_by_planting[p["plantingId"]].get("supportedForFrost", False)
                        if p["plantingId"] in risk_by_planting
                        else (get_catalogue_crop(p["crop"]) or {}).get("frostSupported", False)
                    ),
                    "riskLabel": risk_by_planting[p["plantingId"]]["label"] if p["plantingId"] in risk_by_planting else None,
                    "riskScore": risk_by_planting[p["plantingId"]]["score"] if p["plantingId"] in risk_by_planting else None,
                    "peakHour": risk_by_planting[p["plantingId"]]["peak_hour"] if p["plantingId"] in risk_by_planting else None,
                    "minAirTempC": risk_by_planting[p["plantingId"]]["min_air_temp_c"] if p["plantingId"] in risk_by_planting else None,
                    "minLeafTempC": risk_by_planting[p["plantingId"]]["min_estimated_leaf_temp_c"] if p["plantingId"] in risk_by_planting else None,
                    "dataSource": risk_by_planting[p["plantingId"]]["data_source"] if p["plantingId"] in risk_by_planting else None,
                    "cropLabelEn": (
                        risk_by_planting[p["plantingId"]]["crop_label_en"]
                        if p["plantingId"] in risk_by_planting
                        else (p.get("customCropName") or (get_catalogue_crop(p["crop"]) or {}).get("nameEn") or p["crop"].replace("_", " ").title())
                    ),
                    "cropLabelHi": (
                        risk_by_planting[p["plantingId"]]["crop_label_hi"]
                        if p["plantingId"] in risk_by_planting
                        else (p.get("customCropName") or (get_catalogue_crop(p["crop"]) or {}).get("nameHi") or p["crop"])
                    ),
                }
                for p in f_plantings
            ],
        })
    return result


def handle_request(
    event: Dict[str, Any],
    store: Any = None,
    sns_client: Any = None,
    bedrock_client: Any = None,
    s3_client: Any = None,
    weather_fetcher: Optional[Callable[..., Dict[str, Any]]] = None,
    use_sample_data: Optional[bool] = None,
) -> Dict[str, Any]:
    """Router separated from lambda_handler for clean local testing."""
    db = store or get_store()
    sample_mode = is_sample_data_mode() if use_sample_data is None else use_sample_data

    http_ctx = (event.get("requestContext") or {}).get("http") or {}
    method = str(http_ctx.get("method") or event.get("httpMethod") or "GET").upper()
    raw_path = str(http_ctx.get("path") or event.get("rawPath") or event.get("path") or "/")
    path = raw_path.rstrip("/") or "/"
    query = event.get("queryStringParameters") or {}

    if method == "OPTIONS":
        return _response(200, {"ok": True})

    # ------------------------------------------------------------------
    # Health & Catalog
    # ------------------------------------------------------------------
    if method == "GET" and path in ("/", "/health"):
        return _response(200, {
            "service": "KisanOne",
            "status": "ok",
            "sampleDataMode": sample_mode,
            "simulationActive": db.get_simulation_flag(),
            "lastCheckedAt": db.get_last_checked_at(),
        })

    if method == "GET" and path == "/catalog":
        return _response(200, {
            "crops": FULL_CROP_CATALOGUE,
            "categories": CROP_CATEGORIES,
            "stageGroups": STAGE_GROUPS,
            "seasons": [s["id"] for s in GROWING_SEASONS_V2],
            "seasonOptions": GROWING_SEASONS_V2,
            "legacyCrops": CROP_CATALOG,
            "capabilities": {
                "authMode": "demo_session" if sample_mode else "backend_session",
                "sampleDataMode": sample_mode,
                "otpAvailable": False,
                "smsAvailable": False,
                "whatsappAvailable": False,
                "voiceCallsAvailable": False,
                "emailAlertsAvailable": not sample_mode and bool(os.environ.get("ALERTS_TOPIC_ARN")),
                "browserVoiceAvailable": True,
                "bedrockEnabled": (not sample_mode) and bool(os.environ.get("BEDROCK_MODEL_ID", "").strip()),
                "pollyEnabled": os.environ.get("POLLY_ENABLED", "false").strip().lower() == "true",
            },
        })

    if method == "GET" and path == "/crop-suggestions":
        st_q = str(query.get("state", "")).strip()
        dist_q = str(query.get("district", "")).strip()
        season_q = str(query.get("season", "Rabi — Winter")).strip()
        return _response(200, suggest_crops_for_location(st_q, dist_q, season_q))

    # ------------------------------------------------------------------
    # Auth: Register / Login / Logout
    # ------------------------------------------------------------------
    if method == "POST" and path == "/auth/register":
        try:
            body = _parse_body(event)
        except ValueError as exc:
            return _response(400, {"error": str(exc)})

        full_name = str(body.get("fullName", "")).strip()
        email = normalize_email(str(body.get("email", "")))
        password = str(body.get("password", ""))
        acc_state = str(body.get("state", "")).strip()
        acc_city = str(body.get("city", "")).strip()
        acc_village = str(body.get("village", "")).strip()
        pref_lang = "en" if str(body.get("preferredLanguage", "hi")).lower().startswith("en") else "hi"

        reg_errors: Dict[str, str] = {}
        if not full_name or len(full_name) < 2:
            reg_errors["fullName"] = "Please enter your full name."
        if not validate_email(email):
            reg_errors["email"] = "Please enter a valid email address."
        pw_ok, pw_err = validate_password(password)
        if not pw_ok:
            reg_errors["password"] = pw_err
        if reg_errors:
            first_msg = next(iter(reg_errors.values()))
            return _response(400, {"error": first_msg, "fieldErrors": reg_errors})

        alert_prefs = _normalize_alert_prefs(body.get("alertPreferences"), default_lang=pref_lang)

        try:
            account = db.create_account({
                "fullName": full_name,
                "email": email,
                "state": acc_state,
                "city": acc_city,
                "village": acc_village,
                "passwordHash": hash_password(password),
                "preferredLanguage": pref_lang,
                "alertPreferences": alert_prefs,
            })
        except ValueError as exc:
            return _response(409, {"error": str(exc), "fieldErrors": {"email": str(exc)}})

        # Subscribe SNS using the real accountId so FilterPolicy delivers this farmer's alerts.
        if not sample_mode and alert_prefs["emailNotifications"]:
            real_arn = _subscribe_farmer_sns(email, account["accountId"], sns_client=sns_client)
            if real_arn:
                db.update_account(account["accountId"], {"subscriptionArn": real_arn})

        token = generate_session_token()
        db.create_session(token, account["accountId"], make_session_expiry())
        return _response(201, {
            "token": token,
            "account": account,
            "authMode": "demo_session" if sample_mode else "backend_session",
        })

    if method == "POST" and path == "/auth/login":
        try:
            body = _parse_body(event)
        except ValueError as exc:
            return _response(400, {"error": str(exc)})

        email = normalize_email(str(body.get("email", "")))
        password = str(body.get("password", ""))
        login_errors: Dict[str, str] = {}
        if not email:
            login_errors["email"] = "Please enter your email address."
        if not password:
            login_errors["password"] = "Please enter your password."
        if login_errors:
            return _response(400, {"error": "Email and password are required.", "fieldErrors": login_errors})

        acc = db.get_account_by_email(email, include_secret=True)
        if not acc or not verify_password(password, acc.get("passwordHash", "")):
            return _response(401, {"error": "Invalid email or password.", "fieldErrors": {"password": "Email or password is incorrect."}})

        token = generate_session_token()
        db.create_session(token, acc["accountId"], make_session_expiry())
        safe_acc = db.get_account_by_id(acc["accountId"], include_secret=False)
        return _response(200, {
            "token": token,
            "account": safe_acc,
            "authMode": "demo_session" if sample_mode else "backend_session",
        })

    if method == "POST" and path == "/auth/logout":
        raw_token = _extract_bearer_token(event)
        if raw_token:
            db.delete_session(raw_token)
        return _response(200, {"ok": True})

    # ------------------------------------------------------------------
    # Authenticated Farmer Profile (/me)
    # ------------------------------------------------------------------
    if path == "/me":
        account = _authenticate(event, db)
        if not account:
            return _response(401, {"error": "Please sign in to continue."})
        account_id = account["accountId"]

        if method == "GET":
            fields = db.list_fields_for_account(account_id)
            plantings = db.list_plantings_for_account(account_id)
            return _response(200, {
                "account": account,
                "fieldCount": len(fields),
                "activePlantingCount": len([p for p in plantings if p.get("status", "active") == "active"]),
            })

        if method == "PUT":
            try:
                body = _parse_body(event)
            except ValueError as exc:
                return _response(400, {"error": str(exc)})

            updates: Dict[str, Any] = {}
            if "fullName" in body:
                name = str(body.get("fullName", "")).strip()
                if len(name) < 2:
                    return _response(400, {"error": "Full name must be at least 2 characters.", "fieldErrors": {"fullName": "Please enter at least 2 characters for your name."}})
                updates["fullName"] = name
            for loc_k in ("state", "city", "village"):
                if loc_k in body:
                    updates[loc_k] = str(body.get(loc_k, "")).strip()
            if "preferredLanguage" in body:
                updates["preferredLanguage"] = "en" if str(body["preferredLanguage"]).lower().startswith("en") else "hi"
            if "alertPreferences" in body:
                current_lang = updates.get("preferredLanguage", account.get("preferredLanguage", "hi"))
                new_prefs = _normalize_alert_prefs(body["alertPreferences"], default_lang=current_lang)
                updates["alertPreferences"] = new_prefs
                if not sample_mode and new_prefs["emailNotifications"] and not account.get("subscriptionArn"):
                    sub_arn = _subscribe_farmer_sns(account["email"], account_id, sns_client=sns_client)
                    if sub_arn:
                        updates["subscriptionArn"] = sub_arn

            updated = db.update_account(account_id, updates)
            return _response(200, {"account": updated})

        if method == "DELETE":
            raw_acc = db.get_account_by_id(account_id, include_secret=True)
            if raw_acc and not sample_mode:
                _unsubscribe_farmer_sns(raw_acc.get("subscriptionArn"), sns_client=sns_client)
            db.delete_account(account_id)
            return _response(200, {"deleted": True})

    # ------------------------------------------------------------------
    # Unified Field + Multiple Crops Save (POST /fields-with-crops)
    # ------------------------------------------------------------------
    if method == "POST" and path == "/fields-with-crops":
        account = _authenticate(event, db)
        if not account:
            return _response(401, {"error": "Please sign in to continue."})
        account_id = account["accountId"]
        try:
            body = _parse_body(event)
        except ValueError as exc:
            return _response(400, {"error": str(exc)})

        fe_errors: Dict[str, str] = {}
        lat = lng = 0.0
        try:
            lat, lng = _validate_lat_lng(body)
        except ValueError:
            fe_errors["location"] = "Please select the field location on the map."

        name = str(body.get("name", "")).strip()
        village = str(body.get("village", "")).strip()
        district = str(body.get("district", "")).strip()
        state = str(body.get("state", "")).strip()
        if not name:
            fe_errors["name"] = "Please enter a name for this field."
        if not village:
            fe_errors["village"] = "Please enter the village or locality."

        raw_crops = body.get("crops") or []
        validated_crops = []
        seen_active = set()
        if not isinstance(raw_crops, list) or not raw_crops:
            fe_errors["crops"] = "Please select at least one crop."
        else:
            for idx, c in enumerate(raw_crops):
                crop_id = ""
                try:
                    crop_id = _resolve_crop_input(str(c.get("crop", "")))
                except ValueError as exc:
                    fe_errors[f"crops.{idx}.crop"] = str(exc)
                    continue
                is_custom = bool(c.get("isCustom") or crop_id == "custom")
                custom_name = str(c.get("customCropName", "")).strip()
                cname = custom_name or crop_id
                if is_custom and not custom_name:
                    fe_errors[f"crops.{idx}.customCropName"] = "Please enter a name for your custom crop."
                season = str(c.get("season", "")).strip()
                if not season:
                    fe_errors[f"crops.{idx}.season"] = "Please select a growing season."
                stage = str(c.get("stage", "")).strip().lower()
                if not stage:
                    fe_errors[f"crops.{idx}.stage"] = "Please select a growth stage (or 'Not sure')."
                sow_d = ""
                harv_d = ""
                try:
                    sow_d = _validate_iso_date(c.get("sowingDate", ""), "Sowing date")
                except ValueError:
                    fe_errors[f"crops.{idx}.sowingDate"] = "Please enter a valid planting date."
                try:
                    harv_d = _validate_iso_date(c.get("expectedHarvestDate", ""), "Expected harvest date")
                except ValueError:
                    fe_errors[f"crops.{idx}.expectedHarvestDate"] = "Please enter a valid harvest date."
                if sow_d and harv_d and harv_d < sow_d:
                    fe_errors[f"crops.{idx}.expectedHarvestDate"] = "Harvest date cannot be earlier than planting date."
                status = str(c.get("status", "active")).strip().lower()
                if status not in VALID_PLANTING_STATUSES:
                    fe_errors[f"crops.{idx}.status"] = f"status must be one of {VALID_PLANTING_STATUSES}."
                dup_key = (f"custom:{custom_name.lower()}" if is_custom else crop_id, season.lower())
                if status == "active" and season:
                    if dup_key in seen_active:
                        fe_errors[f"crops.{idx}.season"] = f"Duplicate active crop '{cname}' in {season}."
                    else:
                        seen_active.add(dup_key)
                if not any(k.startswith(f"crops.{idx}.") for k in fe_errors):
                    validated_crops.append({
                        "crop": crop_id,
                        "customCropName": custom_name,
                        "isCustom": is_custom,
                        "stage": stage,
                        "stageDisplay": str(c.get("stageDisplay", "Not sure" if stage == "not_sure" else stage.replace("_", " ").title())).strip(),
                        "season": season,
                        "variety": str(c.get("variety", "")).strip(),
                        "sowingDate": sow_d,
                        "expectedHarvestDate": harv_d,
                        "areaOccupied": str(c.get("areaOccupied", "")).strip(),
                        "status": status,
                        "notes": str(c.get("notes", "")).strip(),
                    })

        boundary, b_err = normalize_boundary(body.get("boundary"))
        if b_err:
            fe_errors["location"] = b_err
        areas = compute_area_estimates(boundary) if not b_err else {"areaSqm": None, "areaAcres": None, "areaHectares": None}
        manual_area = None
        if areas["areaAcres"] is None and body.get("manualAreaAcres") not in (None, ""):
            try:
                ma = float(body["manualAreaAcres"])
                if ma <= 0 or ma > 10000:
                    raise ValueError()
                manual_area = round(ma, 2)
            except (TypeError, ValueError):
                fe_errors["manualAreaAcres"] = "Please enter a valid field area in acres."

        if fe_errors:
            return _response(400, {"error": next(iter(fe_errors.values())), "fieldErrors": fe_errors})

        locality = ", ".join(p for p in [village, district] if p) or village
        saved_field = db.create_field({
            "accountId": account_id,
            "name": name,
            "state": state,
            "district": district,
            "village": village,
            "locality": locality,
            "lat": lat,
            "lng": lng,
            "boundary": boundary,
            "areaSqm": areas["areaSqm"],
            "areaAcres": areas["areaAcres"],
            "areaHectares": areas["areaHectares"],
            "manualAreaAcres": manual_area,
            "areaSource": "estimated_polygon" if areas["areaAcres"] is not None else ("manual_entry" if manual_area is not None else None),
            "boundaryIsEstimate": True,
        })

        saved_plantings = []
        for vc in validated_crops:
            saved_plantings.append(db.create_planting({
                "accountId": account_id,
                "fieldId": saved_field["fieldId"],
                **vc,
            }))

        return _response(201, {"field": saved_field, "plantings": saved_plantings})

    # ------------------------------------------------------------------
    # Consolidated Edit Field & Crops (PUT /fields/{id}/with-crops)
    # ------------------------------------------------------------------
    if method == "PUT" and path.startswith("/fields/") and path.endswith("/with-crops"):
        account = _authenticate(event, db)
        if not account:
            return _response(401, {"error": "Please sign in to continue."})
        account_id = account["accountId"]
        field_id = path[len("/fields/"):-len("/with-crops")].strip("/")
        existing = db.get_field(account_id, field_id)
        if not existing:
            return _response(404, {"error": "Field not found."})
        try:
            body = _parse_body(event)
        except ValueError as exc:
            return _response(400, {"error": str(exc)})

        ue_errors: Dict[str, str] = {}
        lat = float(existing["lat"])
        lng = float(existing["lng"])
        try:
            lat, lng = _validate_lat_lng({
                "lat": body.get("lat", existing["lat"]),
                "lng": body.get("lng", existing["lng"]),
            })
        except ValueError:
            ue_errors["location"] = "Please select the field location on the map."

        name = str(body.get("name", existing["name"])).strip()
        village = str(body.get("village", existing.get("village", ""))).strip()
        district = str(body.get("district", existing.get("district", ""))).strip()
        state = str(body.get("state", existing.get("state", ""))).strip()
        if not name:
            ue_errors["name"] = "Please enter a name for this field."
        if not village:
            ue_errors["village"] = "Please enter the village or locality."

        boundary = existing.get("boundary")
        if "boundary" in body:
            boundary, b_err = normalize_boundary(body.get("boundary"))
            if b_err:
                ue_errors["location"] = b_err
        areas = compute_area_estimates(boundary) if "location" not in ue_errors else {"areaSqm": None, "areaAcres": None, "areaHectares": None}
        manual_area = existing.get("manualAreaAcres")
        if "manualAreaAcres" in body:
            if body["manualAreaAcres"] in (None, ""):
                manual_area = None
            else:
                try:
                    ma = float(body["manualAreaAcres"])
                    if ma <= 0 or ma > 10000:
                        raise ValueError()
                    manual_area = round(ma, 2)
                except (TypeError, ValueError):
                    ue_errors["manualAreaAcres"] = "Please enter a valid field area in acres."

        prepared_crops: List[tuple[str, Dict[str, Any]]] = []
        if isinstance(body.get("crops"), list):
            seen_active = set()
            for idx, c in enumerate(body["crops"]):
                try:
                    crop_id = _resolve_crop_input(str(c.get("crop", "")))
                except ValueError as exc:
                    ue_errors[f"crops.{idx}.crop"] = str(exc)
                    continue
                is_custom = bool(c.get("isCustom") or crop_id == "custom")
                custom_name = str(c.get("customCropName", "")).strip()
                cname = custom_name or crop_id
                if is_custom and not custom_name:
                    ue_errors[f"crops.{idx}.customCropName"] = "Please enter a name for your custom crop."
                sow_d = ""
                harv_d = ""
                try:
                    sow_d = _validate_iso_date(c.get("sowingDate", ""), "Sowing date")
                except ValueError:
                    ue_errors[f"crops.{idx}.sowingDate"] = "Please enter a valid planting date."
                try:
                    harv_d = _validate_iso_date(c.get("expectedHarvestDate", ""), "Expected harvest date")
                except ValueError:
                    ue_errors[f"crops.{idx}.expectedHarvestDate"] = "Please enter a valid harvest date."
                if sow_d and harv_d and harv_d < sow_d:
                    ue_errors[f"crops.{idx}.expectedHarvestDate"] = "Harvest date cannot be earlier than planting date."
                season = str(c.get("season", "Rabi — Winter")).strip() or "Rabi — Winter"
                status = str(c.get("status", "active")).strip().lower()
                if status not in VALID_PLANTING_STATUSES:
                    ue_errors[f"crops.{idx}.status"] = f"status must be one of {VALID_PLANTING_STATUSES}."
                dup_key = (f"custom:{custom_name.lower()}" if is_custom else crop_id, season.lower())
                if status == "active":
                    if dup_key in seen_active:
                        ue_errors[f"crops.{idx}.season"] = f"Duplicate active crop '{cname}' in {season}."
                    else:
                        seen_active.add(dup_key)
                stage = str(c.get("stage", "not_sure")).strip().lower() or "not_sure"
                if not any(k.startswith(f"crops.{idx}.") for k in ue_errors):
                    prepared_crops.append((
                        str(c.get("plantingId", "")).strip(),
                        {
                            "crop": crop_id,
                            "customCropName": custom_name,
                            "isCustom": is_custom,
                            "stage": stage,
                            "stageDisplay": str(c.get("stageDisplay", "Not sure" if stage == "not_sure" else stage.replace("_", " ").title())).strip(),
                            "season": season,
                            "variety": str(c.get("variety", "")).strip(),
                            "sowingDate": sow_d,
                            "expectedHarvestDate": harv_d,
                            "areaOccupied": str(c.get("areaOccupied", "")).strip(),
                            "status": status,
                            "notes": str(c.get("notes", "")).strip(),
                        },
                    ))

        if ue_errors:
            return _response(400, {"error": next(iter(ue_errors.values())), "fieldErrors": ue_errors})

        updated_field = db.update_field(account_id, field_id, {
            "name": name,
            "state": state,
            "district": district,
            "village": village,
            "locality": ", ".join(p for p in [village, district] if p) or village,
            "lat": lat,
            "lng": lng,
            "boundary": boundary,
            "areaSqm": areas["areaSqm"],
            "areaAcres": areas["areaAcres"],
            "areaHectares": areas["areaHectares"],
            "manualAreaAcres": manual_area,
            "areaSource": "estimated_polygon" if areas["areaAcres"] is not None else ("manual_entry" if manual_area is not None else None),
            "boundaryIsEstimate": True,
        })

        updated_plantings = []
        if isinstance(body.get("crops"), list):
            for pid, payload in prepared_crops:
                if pid and db.get_planting(account_id, pid):
                    if payload["status"] == "harvested":
                        payload["harvestedAt"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
                    saved_p = db.update_planting(account_id, pid, payload)
                else:
                    saved_p = db.create_planting({"accountId": account_id, "fieldId": field_id, **payload})
                if saved_p:
                    updated_plantings.append(saved_p)
        else:
            updated_plantings = db.list_plantings_for_field(account_id, field_id)

        return _response(200, {"field": updated_field, "plantings": updated_plantings})

    # ------------------------------------------------------------------
    # Authenticated Fields (/fields, /fields/{id})
    # ------------------------------------------------------------------
    if path == "/fields":
        account = _authenticate(event, db)
        if not account:
            return _response(401, {"error": "Please sign in to continue."})
        account_id = account["accountId"]

        if method == "GET":
            fields = db.list_fields_for_account(account_id)
            plantings = db.list_plantings_for_account(account_id)
            return _response(200, {"fields": _build_fields_with_risk(fields, plantings, [])})

        if method == "POST":
            try:
                body = _parse_body(event)
                lat, lng = _validate_lat_lng(body)
            except ValueError as exc:
                return _response(400, {"error": str(exc)})

            name = str(body.get("name", "")).strip()
            village = str(body.get("village", "")).strip()
            district = str(body.get("district", "")).strip()
            state = str(body.get("state", "")).strip()
            if not name:
                return _response(400, {"error": "Field name is required."})
            if not village:
                return _response(400, {"error": "Village or locality is required."})

            boundary, b_err = normalize_boundary(body.get("boundary"))
            if b_err:
                return _response(400, {"error": b_err})
            areas = compute_area_estimates(boundary)
            locality = ", ".join(p for p in [village, district] if p) or village

            saved = db.create_field({
                "accountId": account_id,
                "name": name,
                "state": state,
                "district": district,
                "village": village,
                "locality": locality,
                "lat": lat,
                "lng": lng,
                "boundary": boundary,
                "areaSqm": areas["areaSqm"],
                "areaAcres": areas["areaAcres"],
                "areaHectares": areas["areaHectares"],
                "boundaryIsEstimate": True,
            })
            return _response(201, {"field": saved})

    if path.startswith("/fields/"):
        account = _authenticate(event, db)
        if not account:
            return _response(401, {"error": "Please sign in to continue."})
        account_id = account["accountId"]
        field_id = path.split("/fields/", 1)[1].strip("/")

        existing = db.get_field(account_id, field_id)
        if not existing:
            return _response(404, {"error": "Field not found."})

        if method == "GET":
            plantings = db.list_plantings_for_field(account_id, field_id)
            return _response(200, {"field": existing, "plantings": plantings})

        if method == "PUT":
            try:
                body = _parse_body(event)
            except ValueError as exc:
                return _response(400, {"error": str(exc)})

            updates: Dict[str, Any] = {}
            for key in ("name", "state", "district", "village"):
                if key in body:
                    updates[key] = str(body[key]).strip()
            if "name" in updates and not updates["name"]:
                return _response(400, {"error": "Field name cannot be empty."})
            if "lat" in body or "lng" in body:
                try:
                    lat, lng = _validate_lat_lng({
                        "lat": body.get("lat", existing["lat"]),
                        "lng": body.get("lng", existing["lng"]),
                    })
                    updates["lat"] = lat
                    updates["lng"] = lng
                except ValueError as exc:
                    return _response(400, {"error": str(exc)})
            if "boundary" in body:
                boundary, b_err = normalize_boundary(body.get("boundary"))
                if b_err:
                    return _response(400, {"error": b_err})
                areas = compute_area_estimates(boundary)
                updates.update({
                    "boundary": boundary,
                    "areaSqm": areas["areaSqm"],
                    "areaAcres": areas["areaAcres"],
                    "areaHectares": areas["areaHectares"],
                    "boundaryIsEstimate": True,
                })
            v_val = updates.get("village", existing.get("village", ""))
            d_val = updates.get("district", existing.get("district", ""))
            updates["locality"] = ", ".join(p for p in [v_val, d_val] if p) or v_val

            updated = db.update_field(account_id, field_id, updates)
            return _response(200, {"field": updated})

        if method == "DELETE":
            db.delete_field(account_id, field_id)
            return _response(200, {"deleted": field_id})

    # ------------------------------------------------------------------
    # Authenticated Crop Plantings (/plantings, /plantings/{id})
    # ------------------------------------------------------------------
    if path == "/plantings":
        account = _authenticate(event, db)
        if not account:
            return _response(401, {"error": "Please sign in to continue."})
        account_id = account["accountId"]

        if method == "GET":
            fid = str(query.get("fieldId", "")).strip()
            if fid:
                if not db.get_field(account_id, fid):
                    return _response(404, {"error": "Field not found."})
                return _response(200, {"plantings": db.list_plantings_for_field(account_id, fid)})
            return _response(200, {"plantings": db.list_plantings_for_account(account_id)})

        if method == "POST":
            try:
                body = _parse_body(event)
                crop = _resolve_crop_input(str(body.get("crop", "")))
                sow_d, harv_d = _validate_crop_dates(body.get("sowingDate", ""), body.get("expectedHarvestDate", ""))
            except ValueError as exc:
                return _response(400, {"error": str(exc)})

            field_id = str(body.get("fieldId", "")).strip()
            if not field_id or not db.get_field(account_id, field_id):
                return _response(404, {"error": "Please select one of your registered fields."})

            is_custom = bool(body.get("isCustom") or crop == "custom")
            custom_name = str(body.get("customCropName", "")).strip()
            if is_custom and not custom_name:
                return _response(400, {"error": "Please enter a name for your custom crop."})

            stage = str(body.get("stage", "seedling")).strip().lower() or "seedling"
            status = str(body.get("status", "active")).strip().lower()
            if status not in VALID_PLANTING_STATUSES:
                return _response(400, {"error": f"status must be one of {VALID_PLANTING_STATUSES}."})

            saved = db.create_planting({
                "accountId": account_id,
                "fieldId": field_id,
                "crop": crop,
                "customCropName": custom_name,
                "isCustom": is_custom,
                "stage": stage,
                "stageDisplay": str(body.get("stageDisplay", "Not sure" if stage == "not_sure" else stage.replace("_", " ").title())).strip(),
                "season": str(body.get("season", "Rabi — Winter")).strip() or "Rabi — Winter",
                "variety": str(body.get("variety", "")).strip(),
                "sowingDate": sow_d,
                "expectedHarvestDate": harv_d,
                "areaOccupied": str(body.get("areaOccupied", "")).strip(),
                "status": status,
                "notes": str(body.get("notes", "")).strip(),
            })
            return _response(201, {"planting": saved})

    if path.startswith("/plantings/"):
        account = _authenticate(event, db)
        if not account:
            return _response(401, {"error": "Please sign in to continue."})
        account_id = account["accountId"]
        planting_id = path.split("/plantings/", 1)[1].strip("/")

        existing = db.get_planting(account_id, planting_id)
        if not existing:
            return _response(404, {"error": "Crop planting not found."})

        if method == "PUT":
            try:
                body = _parse_body(event)
            except ValueError as exc:
                return _response(400, {"error": str(exc)})

            updates: Dict[str, Any] = {}
            if "crop" in body:
                try:
                    updates["crop"] = _resolve_crop_input(str(body["crop"]))
                except ValueError as exc:
                    return _response(400, {"error": str(exc)})
            if "isCustom" in body:
                updates["isCustom"] = bool(body["isCustom"])
            if "customCropName" in body:
                updates["customCropName"] = str(body["customCropName"] or "").strip()
            eff_crop = updates.get("crop", existing.get("crop", ""))
            eff_custom = updates.get("isCustom", bool(existing.get("isCustom") or eff_crop == "custom"))
            eff_custom_name = updates.get("customCropName", str(existing.get("customCropName", "")).strip())
            if (eff_crop == "custom" or eff_custom) and not eff_custom_name:
                return _response(400, {"error": "Please enter a name for your custom crop."})
            for key in ("stage", "stageDisplay", "season", "variety", "sowingDate", "expectedHarvestDate", "areaOccupied", "notes"):
                if key in body:
                    updates[key] = str(body[key] or "").strip()
            if "sowingDate" in updates or "expectedHarvestDate" in updates:
                try:
                    sow_d, harv_d = _validate_crop_dates(
                        updates.get("sowingDate", existing.get("sowingDate", "")),
                        updates.get("expectedHarvestDate", existing.get("expectedHarvestDate", "")),
                    )
                    if "sowingDate" in updates:
                        updates["sowingDate"] = sow_d
                    if "expectedHarvestDate" in updates:
                        updates["expectedHarvestDate"] = harv_d
                except ValueError as exc:
                    return _response(400, {"error": str(exc)})
            if "status" in body:
                status = str(body["status"]).strip().lower()
                if status not in VALID_PLANTING_STATUSES:
                    return _response(400, {"error": f"status must be one of {VALID_PLANTING_STATUSES}."})
                updates["status"] = status
                if status == "harvested" and not existing.get("harvestedAt"):
                    updates["harvestedAt"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

            updated = db.update_planting(account_id, planting_id, updates)
            return _response(200, {"planting": updated})

        if method == "DELETE":
            db.delete_planting(account_id, planting_id)
            return _response(200, {"deleted": planting_id})

    # ------------------------------------------------------------------
    # Authenticated Risk & Alerts (/my-risk, /my-alerts)
    # ------------------------------------------------------------------
    if method == "GET" and path == "/my-risk":
        account = _authenticate(event, db)
        if not account:
            return _response(401, {"error": "Please sign in to continue."})
        account_id = account["accountId"]

        fields = db.list_fields_for_account(account_id)
        fields_by_id = {f["fieldId"]: f for f in fields}
        all_plantings = db.list_plantings_for_account(account_id)
        active_plantings = [p for p in all_plantings if p.get("status", "active") == "active"]

        active_field_ids = {p.get("fieldId") for p in active_plantings if p.get("fieldId")}
        active_fields = [fields_by_id[fid] for fid in active_field_ids if fid in fields_by_id]
        weather_cache = prefetch_forecasts_for_fields(
            active_fields,
            use_sample_data=sample_mode,
            weather_fetcher=weather_fetcher,
        )
        evaluated: List[Dict[str, Any]] = []
        for p in active_plantings:
            fld = fields_by_id.get(p.get("fieldId"))
            if not fld:
                continue
            item = evaluate_planting(
                account=account,
                field=fld,
                planting=p,
                simulate_cold_wave=False,
                use_sample_data=sample_mode,
                weather_fetcher=weather_fetcher,
                bedrock_client=bedrock_client,
                enable_advice=True,
                weather_cache=weather_cache,
            )
            evaluated.append(item)

        evaluated.sort(key=_rank_sort_key, reverse=True)
        most_urgent = evaluated[0] if evaluated else None
        fields_summary = _build_fields_with_risk(fields, all_plantings, evaluated)

        return _response(200, {
            "account": account,
            "sampleDataMode": sample_mode,
            "lastUpdated": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "lastCheckedAt": db.get_last_checked_at(),
            "mostUrgent": most_urgent,
            "plantings": evaluated,
            "fields": fields_summary,
            "disclaimer": "Risk scores are simplified heuristic estimates, not scientifically validated probabilities of crop damage. Verify with ICAR / local KVK.",
        })

    if method == "GET" and path == "/my-alerts":
        account = _authenticate(event, db)
        if not account:
            return _response(401, {"error": "Please sign in to continue."})
        alerts = db.list_alerts_for_account(account["accountId"])
        return _response(200, {"alerts": alerts})

    if method == "POST" and path == "/my-alerts/read":
        account = _authenticate(event, db)
        if not account:
            return _response(401, {"error": "Please sign in to continue."})
        try:
            body = _parse_body(event)
        except ValueError as exc:
            return _response(400, {"error": str(exc)})
        alert_date = str(body.get("date", "")).strip()
        if not alert_date:
            return _response(400, {"error": "Alert date key is required."})
        ok = db.mark_alert_read(account["accountId"], alert_date)
        return _response(200 if ok else 404, {"ok": ok})

    # ------------------------------------------------------------------
    # Legacy endpoints (preserved for existing CLI/tests; emails redacted)
    # ------------------------------------------------------------------
    if method == "GET" and path == "/farmers":
        safe_farmers = [_redact_public_farmer(f) for f in db.list_farmers()]
        return _response(200, {"farmers": safe_farmers})

    if method == "POST" and path == "/farmers":
        try:
            body = _parse_body(event)
        except ValueError as exc:
            return _response(400, {"error": str(exc)})

        village = str(body.get("village", "")).strip()
        email = str(body.get("email", "")).strip()
        raw_crop = str(body.get("crop", "")).strip().lower()
        crop = CROP_ALIASES.get(raw_crop, raw_crop)
        stage = str(body.get("stage", "")).strip().lower()
        language = "en" if str(body.get("language", "hi")).lower().startswith("en") else "hi"

        if not village:
            return _response(400, {"error": "village is required."})
        if crop not in CROP_THRESHOLDS:
            return _response(400, {"error": f"crop must be one of {sorted(CROP_THRESHOLDS.keys())}."})
        if not stage:
            return _response(400, {"error": "stage is required."})
        if not email or "@" not in email:
            return _response(400, {"error": "A valid email address is required for SNS alerts."})
        try:
            lat, lng = _validate_lat_lng(body)
        except ValueError as exc:
            return _response(400, {"error": str(exc)})

        farmer_id = str(uuid.uuid4())[:8]
        sub_arn = None if sample_mode else _subscribe_farmer_sns(email, farmer_id, sns_client=sns_client)

        farmer = {
            "farmerId": farmer_id,
            "farmerName": str(body.get("farmerName", "")).strip(),
            "farmSize": str(body.get("farmSize", "")).strip(),
            "isDemo": False,
            "village": village,
            "lat": lat,
            "lng": lng,
            "crop": crop,
            "stage": stage,
            "email": email,
            "language": language,
        }
        if sub_arn:
            farmer["subscriptionArn"] = sub_arn

        saved = db.create_farmer(farmer)
        note = (
            "Sample mode: email alert subscription skipped locally."
            if sample_mode
            else "Check your email inbox to confirm the AWS SNS alert subscription."
        )
        return _response(201, {"farmer": _redact_public_farmer(saved), "note": note})

    if method == "DELETE" and path.startswith("/farmers/"):
        farmer_id = path.split("/farmers/", 1)[1].strip("/")
        if not farmer_id:
            return _response(400, {"error": "farmerId is required."})
        removed = db.delete_farmer(farmer_id)
        if not removed:
            return _response(404, {"error": f"Farmer '{farmer_id}' not found."})
        if not sample_mode:
            _unsubscribe_farmer_sns(removed.get("subscriptionArn"), sns_client=sns_client)
        return _response(200, {"deleted": removed["farmerId"]})

    if method == "GET" and path == "/risk":
        sim_query = str(query.get("simulate", "")).lower() in ("1", "true", "yes")
        sim_active = sim_query or db.get_simulation_flag()
        last_checked = db.get_last_checked_at()
        latest_alerts = _latest_alerts_by_farmer(db.list_alerts())
        farmers = db.list_farmers()

        results = []
        for f in farmers:
            item = evaluate_farmer(
                farmer=f,
                simulate_cold_wave=sim_active,
                use_sample_data=sample_mode,
                weather_fetcher=weather_fetcher,
                bedrock_client=bedrock_client,
                enable_advice=True,
            )
            latest_alert = latest_alerts.get(f["farmerId"])
            audio_key = (latest_alert or {}).get("audioKey") or ""
            audio_url = create_presigned_audio_url(
                audio_key,
                s3_client=s3_client,
                use_sample_data=sample_mode,
            ) if audio_key else None
            item["audioUrl"] = audio_url
            item["audioStatus"] = (latest_alert or {}).get("audioStatus") or ("unavailable" if not audio_url else "ready")
            item["lastCheckedAt"] = last_checked
            results.append(_redact_public_farmer(item))

        return _response(200, {
            "simulation": sim_active,
            "sampleDataMode": sample_mode,
            "lastCheckedAt": last_checked,
            "count": len(results),
            "risks": results,
            "disclaimer": "Frost thresholds are heuristic placeholders to be validated with ICAR / local KVK agronomists.",
        })

    if method == "POST" and path == "/simulate-cold-wave":
        # Protect production simulation endpoint; use /demo/simulate for public demos.
        allow_public_sim = os.environ.get("ALLOW_PUBLIC_SIMULATION", "false").strip().lower() == "true"
        if not sample_mode and not allow_public_sim and not _authenticate(event, db):
            return _response(403, {"error": "Simulation is disabled in live mode."})
        try:
            body = _parse_body(event)
        except ValueError as exc:
            return _response(400, {"error": str(exc)})
        active = bool(body.get("active", True))
        flag = db.set_simulation_flag(active)
        return _response(200, {
            "simulation": flag["active"],
            "updatedAt": flag["updatedAt"],
            "message": (
                "SIMULATION enabled: the next /risk call and checker run will use the frost_night fixture."
                if flag["active"]
                else "SIMULATION cleared: returning to normal forecast mode."
            ),
        })

    if method == "GET" and path == "/alerts":
        return _response(200, {"alerts": db.list_alerts()})

    if method == "GET" and path == "/feedback":
        token = str(query.get("token", "")).strip()
        raw_answer = query.get("answer")
        want_json = str(query.get("format", "")).lower() == "json" or (
            "application/json" in _get_header(event, "accept").lower()
        )

        token_rec = db.get_feedback_token(token) if token else None
        ok, code = validate_feedback_submission(token_rec, raw_answer)
        if not ok:
            msg_map = {
                "invalid_answer": ("अमान्य उत्तर। कृपया लिंक से हाँ या नहीं चुनें।", "Invalid answer. Please choose yes or no."),
                "token_not_found": ("यह लिंक मान्य नहीं है।", "This feedback token was not found."),
                "token_expired": ("यह लिंक समाप्त हो चुका है।", "This feedback link has expired."),
                "token_already_used": ("आपकी रिपोर्ट पहले ही दर्ज की जा चुकी है। धन्यवाद!", "Feedback for this alert was already recorded. Thank you!"),
            }
            hi_msg, en_msg = msg_map[code]
            status = 409 if code == "token_already_used" else (410 if code == "token_expired" else 400)
            if want_json:
                return _response(status, {"ok": False, "error": code, "message": en_msg})
            return _html_response(status, "Feedback", hi_msg, en_msg)

        answer = normalize_answer(raw_answer)
        record = {
            "farmerId": token_rec["farmerId"],
            "date": token_rec["date"],
            "village": token_rec.get("village", ""),
            "crop": token_rec.get("crop", ""),
            "riskLabel": token_rec.get("riskLabel", ""),
            "answer": answer,
            "isDemo": bool(token_rec.get("isDemo", False)),
        }
        db.put_feedback(record)
        db.mark_feedback_token_used(token)

        hi_done = "धन्यवाद! आपने बताया कि पाला पड़ा।" if answer == "yes" else "धन्यवाद! आपने बताया कि पाला नहीं पड़ा।"
        en_done = f"Thank you! Recorded your frost report: {answer.upper()}."
        if want_json:
            return _response(200, {"ok": True, "feedback": record, "message": en_done})
        return _html_response(200, "धन्यवाद / Thank you", hi_done, en_done)

    if method == "GET" and path == "/feedback-summary":
        reports = db.list_feedback()
        return _response(200, {
            "summary": summarize_feedback(reports),
            "reports": reports,
        })

    return _response(404, {"error": f"Route not found: {method} {path}"})


def lambda_handler(event: Dict[str, Any], context: Any) -> Dict[str, Any]:
    return handle_request(event)
