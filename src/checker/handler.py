"""AWS Lambda handler for scheduled frost checks (EventBridge).

Triggered by EventBridge schedules (IST -> UTC):
- 17:30 IST (cron 0 12 * * ? *) -> evening_alert
- 22:00 IST (cron 30 16 * * ? *) -> recheck_2200
- 02:00 IST (cron 30 20 * * ? *) -> recheck_0200

For each registered farmer:
1. Fetch forecast (or frost_night fixture if simulation flag is active).
2. Compute frost risk & confidence (pure Python, never AI).
3. Check de-duplication table (do not re-alert unless risk label gets worse).
4. Generate concise 3-line Hindi/English advice (Bedrock Converse + template fallback).
5. Synthesize Hindi/English voice alert via Amazon Polly -> private S3 MP3 presigned URL
   (skipped gracefully if Polly fails or sample mode is active).
6. Create a random per-alert feedback token (Yes/No links in email).
7. Publish to the single SNS topic with MessageAttribute farmerId for per-farmer filtering.
8. Record alert & update lastCheckedAt timestamp.
"""

from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional

from core.dedup import should_send_alert
from core.feedback import build_feedback_links, generate_feedback_token, make_token_expiry
from shared.evaluator import evaluate_farmer, evaluate_planting
from shared.polly_client import synthesize_voice_alert
from shared.store import get_store, is_sample_data_mode


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def _format_alert_email_body(
    result: Dict[str, Any],
    escalated: bool,
    audio_url: Optional[str],
    yes_url: Optional[str],
    no_url: Optional[str],
) -> str:
    """Assemble a clear, structured SNS email body with field, crop, risk, temps, peak time, and advice."""
    is_hi = str(result.get("language", "hi")).lower().startswith("hi")
    parts = []

    if result.get("simulation"):
        parts.append("[SIMULATION — TEST NOTIFICATION ONLY / सिमुलेशन परीक्षण सूचना]")

    if escalated:
        parts.append(
            "पूर्वानुमान बदला, खतरा बढ़ा (Forecast updated, risk increased)!"
            if is_hi
            else "Forecast updated, risk increased!"
        )

    field_name = result.get("fieldName") or result.get("village") or "Your field"
    location = result.get("locality") or result.get("village") or ""
    crop_name = result.get("crop_label_hi") if is_hi else result.get("crop_label_en")
    crop_name = crop_name or result.get("crop_label_en") or result.get("crop") or ""
    risk_lbl = result.get("label") or ""
    peak = result.get("peak_hour") or ("जल्द सुबह" if is_hi else "Early morning")
    leaf_t = result.get("min_estimated_leaf_temp_c")
    air_t = result.get("min_air_temp_c")
    temp_parts = []
    if leaf_t is not None:
        temp_parts.append(f"{float(leaf_t):.1f}°C ({'अनुमानित पत्ती' if is_hi else 'est. leaf'})")
    if air_t is not None:
        temp_parts.append(f"{float(air_t):.1f}°C ({'हवा' if is_hi else 'air'})")
    temp_line = " / ".join(temp_parts) if temp_parts else "—"

    if is_hi:
        parts.append(
            f"खेत: {field_name}" + (f" ({location})" if location and location != field_name else "") + "\n"
            f"फसल: {crop_name}\n"
            f"जोखिम स्तर: {risk_lbl}\n"
            f"न्यूनतम तापमान: {temp_line}\n"
            f"सबसे अधिक जोखिम का समय: {peak}\n"
        )
    else:
        parts.append(
            f"Field: {field_name}" + (f" ({location})" if location and location != field_name else "") + "\n"
            f"Crop: {crop_name}\n"
            f"Risk level: {risk_lbl}\n"
            f"Estimated min temperature: {temp_line}\n"
            f"Expected peak risk time: {peak}\n"
        )

    parts.append(result["advice"])

    if audio_url:
        parts.append(f"\nसुनें / Listen (MP3, valid 24h): {audio_url}")

    if yes_url and no_url:
        parts.append(
            "\nसुबह बताएं — क्या आपके खेत में पाला पड़ा? / Did frost happen?\n"
            f"हाँ पाला पड़ा / Yes: {yes_url}\n"
            f"नहीं / No: {no_url}"
        )

    return "\n".join(parts)


def publish_sns_alert(
    topic_arn: str,
    farmer: Dict[str, Any],
    result: Dict[str, Any],
    email_body: str,
    escalated: bool = False,
    sns_client: Any = None,
    max_retries: int = 2,
) -> Optional[str]:
    """Publish one farmer's frost alert to the shared SNS topic with filter attribute and bounded retries."""
    if not topic_arn:
        logger.info("No ALERTS_TOPIC_ARN configured; skipping SNS publish for %s.", farmer.get("farmerId"))
        return None

    client = sns_client
    if client is None:
        import boto3
        client = boto3.client("sns")

    sim_tag = "[SIMULATION] " if result.get("simulation") else ""
    esc_tag = "Risk Increased - " if escalated else ""
    place = result.get("locality") or result.get("village") or result.get("fieldName") or "Field"
    subject = f"{sim_tag}{esc_tag}KisanOne {result['label']} Frost Alert - {place}"[:100]

    last_exc: Optional[Exception] = None
    for attempt in range(max_retries + 1):
        try:
            resp = client.publish(
                TopicArn=topic_arn,
                Subject=subject,
                Message=email_body,
                MessageAttributes={
                    "farmerId": {
                        "DataType": "String",
                        "StringValue": str(farmer["farmerId"]),
                    },
                    "riskLabel": {
                        "DataType": "String",
                        "StringValue": str(result["label"]),
                    },
                },
            )
            msg_id = resp.get("MessageId")
            logger.info(
                "SNS publish OK farmerId=%s label=%s msgId=%s attempt=%d/%d",
                farmer.get("farmerId"), result.get("label"), msg_id, attempt + 1, max_retries + 1,
            )
            return msg_id
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "SNS publish failed farmerId=%s attempt=%d/%d err=%s",
                farmer.get("farmerId"), attempt + 1, max_retries + 1, exc,
            )
            if attempt < max_retries:
                time.sleep(0.5 * (2 ** attempt))

    raise RuntimeError(f"SNS publish failed after {max_retries + 1} attempts: {last_exc}") from last_exc


def run_check(
    store: Any = None,
    sns_client: Any = None,
    bedrock_client: Any = None,
    polly_client: Any = None,
    s3_client: Any = None,
    weather_fetcher: Optional[Callable[..., Dict[str, Any]]] = None,
    topic_arn: Optional[str] = None,
    public_api_base_url: Optional[str] = None,
    voice_bucket: Optional[str] = None,
    use_sample_data: Optional[bool] = None,
    clear_simulation_after: bool = True,
    mode: str = "evening_alert",
) -> Dict[str, Any]:
    """Core checker routine separated from lambda_handler for easy testing."""
    db = store or get_store()
    sample_mode = is_sample_data_mode() if use_sample_data is None else use_sample_data
    arn = topic_arn if topic_arn is not None else os.environ.get("ALERTS_TOPIC_ARN", "")
    api_base = (public_api_base_url if public_api_base_url is not None else os.environ.get("PUBLIC_API_BASE_URL", "")).strip()
    bucket = voice_bucket if voice_bucket is not None else os.environ.get("VOICE_BUCKET", "")

    sim_active = db.get_simulation_flag()
    farmers = db.list_farmers()
    checked_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    summary: Dict[str, Any] = {
        "mode": mode,
        "checked": len(farmers),
        "alertsSent": 0,
        "emailsSent": 0,
        "emailFailures": 0,
        "escalated": 0,
        "skipped": 0,
        "simulation": sim_active,
        "lastCheckedAt": checked_at,
        "details": [],
    }

    for farmer in farmers:
        result = evaluate_farmer(
            farmer=farmer,
            simulate_cold_wave=sim_active,
            use_sample_data=sample_mode,
            weather_fetcher=weather_fetcher,
            bedrock_client=bedrock_client,
            enable_advice=True,
        )
        if not result.get("supportedForFrost", True):
            summary["skipped"] += 1
            continue
        alert_date = result.get("alert_date") or "unknown"
        # In simulation mode, tag the date key clearly so a test doesn't suppress real alerts.
        dedup_date = f"{alert_date}#SIM" if sim_active else alert_date
        existing = db.get_alert(farmer["farmerId"], dedup_date)

        send, reason = should_send_alert(result["label"], existing)
        escalated = reason == "escalated"
        msg_id = None
        audio_key = None
        audio_url = None
        audio_status = "skipped"
        token = None

        if send:
            # 1) Polly Hindi/English voice alert -> private S3 MP3 -> presigned URL
            audio_key, audio_url, audio_status = synthesize_voice_alert(
                text=result["advice"],
                farmer_id=farmer["farmerId"],
                alert_date=dedup_date,
                language=result.get("language", "hi"),
                bucket_name=bucket,
                polly_client=polly_client,
                s3_client=s3_client,
                use_sample_data=sample_mode,
            )

            # 2) Random per-alert feedback token (stored in FeedbackTokensTable)
            token = generate_feedback_token()
            db.put_feedback_token({
                "token": token,
                "farmerId": farmer["farmerId"],
                "date": dedup_date,
                "village": farmer.get("village", ""),
                "crop": farmer.get("crop", ""),
                "riskLabel": result["label"],
                "used": False,
                "expiresAt": make_token_expiry(),
                "isDemo": bool(farmer.get("isDemo", False) or sim_active),
            })

            yes_url, no_url = (None, None)
            if api_base:
                yes_url, no_url = build_feedback_links(api_base, token)

            email_body = _format_alert_email_body(result, escalated, audio_url, yes_url, no_url)

            if not sample_mode and arn:
                msg_id = publish_sns_alert(arn, farmer, result, email_body, escalated=escalated, sns_client=sns_client)

            db.put_alert({
                "farmerId": farmer["farmerId"],
                "date": dedup_date,
                "village": farmer.get("village", ""),
                "crop": farmer.get("crop", ""),
                "stage": farmer.get("stage", ""),
                "riskLabel": result["label"],
                "score": result["score"],
                "confidence": result["confidence"],
                "peakHour": result.get("peak_hour"),
                "estimatedTempC": str(result.get("min_estimated_leaf_temp_c")),
                "message": result["advice"],
                "messageHi": result.get("adviceHi", result["advice"]),
                "messageEn": result.get("adviceEn", result["advice"]),
                "adviceSource": result["advice_source"],
                "audioKey": audio_key or "",
                "audioStatus": audio_status,
                "escalated": escalated,
                "feedbackToken": token,
                "simulation": sim_active,
                "checkedMode": mode,
                "snsMessageId": msg_id or ("local-simulated" if sample_mode else "none"),
            })
            summary["alertsSent"] += 1
            if escalated:
                summary["escalated"] += 1
        else:
            summary["skipped"] += 1

        summary["details"].append({
            "farmerId": farmer["farmerId"],
            "village": farmer.get("village", ""),
            "riskLabel": result["label"],
            "score": result["score"],
            "alertSent": send,
            "escalated": escalated,
            "reason": reason,
            "adviceSource": result["advice_source"],
            "audioStatus": audio_status,
        })

    # Also evaluate active crop plantings belonging to registered farmer accounts.
    active_plantings = db.list_all_active_plantings() if hasattr(db, "list_all_active_plantings") else []
    weather_cache: Dict[str, Any] = {}
    summary["plantingsChecked"] = len(active_plantings)

    for planting in active_plantings:
        account_id = planting.get("accountId", "")
        field_id = planting.get("fieldId", "")
        account = db.get_account_by_id(account_id, include_secret=False)
        field = db.get_field(account_id, field_id)
        if not account or not field:
            continue

        result = evaluate_planting(
            account=account,
            field=field,
            planting=planting,
            simulate_cold_wave=False,
            use_sample_data=sample_mode,
            weather_fetcher=weather_fetcher,
            bedrock_client=bedrock_client,
            enable_advice=True,
            weather_cache=weather_cache,
        )
        if not result.get("supportedForFrost", True):
            summary["skipped"] += 1
            continue
        alert_date = result.get("alert_date") or "unknown"
        dedup_date = f"{alert_date}#{planting['plantingId']}"
        existing = db.get_alert(account_id, dedup_date)
        send, reason = should_send_alert(result["label"], existing)
        escalated = reason == "escalated"

        if send:
            prefs = account.get("alertPreferences") or {}
            msg_id = None
            audio_key = None
            audio_url = None
            audio_status = "skipped"
            token = None

            email_status = "skipped_disabled"
            email_error = ""
            if prefs.get("eveningWarning", True):
                audio_key, audio_url, audio_status = synthesize_voice_alert(
                    text=result["advice"],
                    farmer_id=account_id,
                    alert_date=dedup_date,
                    language=result.get("language", "hi"),
                    bucket_name=bucket,
                    polly_client=polly_client,
                    s3_client=s3_client,
                    use_sample_data=sample_mode,
                )
                token = generate_feedback_token()
                db.put_feedback_token({
                    "token": token,
                    "farmerId": account_id,
                    "date": dedup_date,
                    "village": field.get("locality", field.get("village", "")),
                    "crop": planting.get("crop", ""),
                    "riskLabel": result["label"],
                    "used": False,
                    "expiresAt": make_token_expiry(),
                    "isDemo": False,
                })
                yes_url, no_url = (build_feedback_links(api_base, token) if api_base else (None, None))
                email_body = _format_alert_email_body(result, escalated, audio_url, yes_url, no_url)
                if sample_mode:
                    email_status = "skipped_sample_mode"
                elif not prefs.get("emailNotifications", False):
                    email_status = "skipped_opted_out"
                elif not arn:
                    email_status = "skipped_no_topic"
                    logger.warning("ALERTS_TOPIC_ARN not configured; alert saved in DB but email skipped for accountId=%s", account_id)
                else:
                    try:
                        msg_id = publish_sns_alert(
                            arn,
                            {"farmerId": account_id},
                            result,
                            email_body,
                            escalated=escalated,
                            sns_client=sns_client,
                        )
                        if msg_id:
                            email_status = "sent"
                            summary["emailsSent"] += 1
                        else:
                            email_status = "skipped_no_topic"
                    except Exception as exc:
                        email_status = "failed"
                        email_error = str(exc)
                        summary["emailFailures"] += 1
                        logger.error("Email alert failed for accountId=%s fieldId=%s: %s", account_id, field_id, exc)

            db.put_alert({
                "farmerId": account_id,
                "accountId": account_id,
                "fieldId": field_id,
                "fieldName": field.get("name", ""),
                "plantingId": planting["plantingId"],
                "date": dedup_date,
                "village": field.get("locality", field.get("village", "")),
                "crop": planting.get("crop", ""),
                "cropHi": result.get("crop_label_hi", ""),
                "stage": planting.get("stage", ""),
                "riskLabel": result["label"],
                "score": result["score"],
                "confidence": result["confidence"],
                "peakHour": result.get("peak_hour"),
                "estimatedTempC": str(result.get("min_estimated_leaf_temp_c")),
                "message": result["advice"],
                "messageHi": result.get("adviceHi", result["advice"]),
                "messageEn": result.get("adviceEn", result["advice"]),
                "adviceSource": result["advice_source"],
                "audioKey": audio_key or "",
                "audioStatus": audio_status,
                "escalated": escalated,
                "feedbackToken": token or "",
                "simulation": False,
                "read": False,
                "checkedMode": mode,
                "emailStatus": email_status,
                "emailError": email_error,
                "snsMessageId": msg_id or ("local-simulated" if sample_mode else "none"),
            })
            summary["alertsSent"] += 1
            if escalated:
                summary["escalated"] += 1
        else:
            summary["skipped"] += 1

    db.set_last_checked_at(checked_at)

    if sim_active and clear_simulation_after:
        db.set_simulation_flag(False)

    logger.info("Checker completed: %s", {k: v for k, v in summary.items() if k != "details"})
    return summary


def lambda_handler(event: Dict[str, Any], context: Any) -> Dict[str, Any]:
    """Entry point invoked by EventBridge schedules (17:30, 22:00, 02:00 IST)."""
    mode = (event or {}).get("mode", "evening_alert")
    logger.info("Starting KisanOne checker run (mode=%s)", mode)
    clear_flag = bool((event or {}).get("clearSimulation", True))
    return run_check(clear_simulation_after=clear_flag, mode=mode)
