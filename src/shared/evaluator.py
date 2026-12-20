"""Shared farmer & field-planting forecast evaluation pipeline."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import logging
import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from core.advice import build_advice_facts
from core.config import CROP_ALIASES
from core.crop_catalogue import get_catalogue_crop
from core.risk import evaluate_frost_risk
from core.weather import (
    DEFAULT_MODELS,
    WeatherAPIError,
    fetch_forecast,
    fetch_forecasts_batch,
    load_fixture,
    parse_open_meteo_response,
)
from shared.bedrock_client import generate_advice


logger = logging.getLogger(__name__)

# Live Open-Meteo cache (keyed strictly by 4dp lat/lng):
# - Fresh TTL: 20 min (configurable via WEATHER_CACHE_TTL_S)
# - Stale-if-error window: 2 h (configurable via WEATHER_STALE_MAX_S)
# - Single-flight lock prevents duplicate concurrent outbound requests for the same coordinate.
# Never caches errors or fixtures. Never invents fake temperatures.
LIVE_FORECAST_TTL_S = int(os.environ.get("WEATHER_CACHE_TTL_S", "1200"))
STALE_FORECAST_MAX_S = int(os.environ.get("WEATHER_STALE_MAX_S", "7200"))
MAX_CONCURRENT_FETCHES = 4

_CACHE_LOCK = threading.Lock()
_LIVE_FORECAST_CACHE: Dict[Tuple[float, float], Tuple[float, str, List[Dict[str, Any]]]] = {}
_CACHE_META: Dict[str, Dict[str, Any]] = {}
_INFLIGHT_EVENTS: Dict[Tuple[float, float], threading.Event] = {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def clear_live_forecast_cache() -> None:
    with _CACHE_LOCK:
        _LIVE_FORECAST_CACHE.clear()
        _CACHE_META.clear()
        _INFLIGHT_EVENTS.clear()


def _store_live_entry(key: Tuple[float, float], records: List[Dict[str, Any]], fetched_iso: Optional[str] = None) -> str:
    ts_iso = fetched_iso or _now_iso()
    with _CACHE_LOCK:
        _LIVE_FORECAST_CACHE[key] = (time.monotonic(), ts_iso, records)
    return ts_iso


def _get_cache_entry(key: Tuple[float, float], allow_stale: bool = False) -> Optional[Tuple[List[Dict[str, Any]], str, bool, int]]:
    """Return (records, fetched_at_iso, is_stale, age_minutes) or None."""
    now = time.monotonic()
    with _CACHE_LOCK:
        entry = _LIVE_FORECAST_CACHE.get(key)
    if not entry:
        return None
    mono_ts, fetched_iso, records = entry
    age_s = max(0.0, now - mono_ts)
    if age_s < LIVE_FORECAST_TTL_S:
        return records, fetched_iso, False, int(age_s // 60)
    if allow_stale and age_s < STALE_FORECAST_MAX_S:
        return records, fetched_iso, True, int(age_s // 60)
    return None


def _pack_cache_result(
    req_cache: Dict[str, Any],
    key: Tuple[float, float],
    records: List[Dict[str, Any]],
    data_source: str,
    weather_error: Optional[str],
    fetched_iso: Optional[str] = None,
    is_cached: bool = False,
    cache_age_min: Optional[int] = None,
) -> None:
    ck = f"{key[0]:.4f},{key[1]:.4f}|False|"
    req_cache[ck] = (records, None, data_source, weather_error)
    with _CACHE_LOCK:
        _CACHE_META[ck] = {
            "weatherFetchedAt": fetched_iso,
            "isCached": is_cached,
            "cacheAgeMinutes": cache_age_min,
        }


def _fetch_single_with_singleflight(key: Tuple[float, float]) -> Tuple[List[Dict[str, Any]], str, Optional[str], Optional[str], bool, Optional[int]]:
    """Fetch one coordinate with single-flight coalescing + stale-if-error fallback."""
    fresh = _get_cache_entry(key, allow_stale=False)
    if fresh:
        recs, f_iso, _, age_m = fresh
        logger.info("Weather cache HIT (fresh, %dm old) for (%.4f, %.4f)", age_m, key[0], key[1])
        return recs, "open_meteo", None, f_iso, False, age_m

    with _CACHE_LOCK:
        existing_evt = _INFLIGHT_EVENTS.get(key)
        if existing_evt is None:
            evt = threading.Event()
            _INFLIGHT_EVENTS[key] = evt
            is_leader = True
        else:
            evt = existing_evt
            is_leader = False

    if not is_leader:
        logger.info("Weather single-flight WAIT for in-flight (%.4f, %.4f)", key[0], key[1])
        evt.wait(timeout=45.0)
        after = _get_cache_entry(key, allow_stale=True)
        if after:
            recs, f_iso, is_stale, age_m = after
            return recs, ("open_meteo_cached" if is_stale else "open_meteo"), None, f_iso, is_stale, age_m
        return [], "error", "Concurrent Open-Meteo request failed.", None, False, None

    try:
        t0 = time.monotonic()
        payload = fetch_forecast(key[0], key[1])
        records = parse_open_meteo_response(payload)
        if not records:
            raise WeatherAPIError("Open-Meteo returned empty hourly records.")
        f_iso = _store_live_entry(key, records)
        logger.info("Weather FETCH OK for (%.4f, %.4f) records=%d elapsed_ms=%d", key[0], key[1], len(records), int((time.monotonic() - t0) * 1000))
        return records, "open_meteo", None, f_iso, False, 0
    except WeatherAPIError as exc:
        stale = _get_cache_entry(key, allow_stale=True)
        if stale:
            recs, f_iso, _, age_m = stale
            logger.warning("Weather API error for (%.4f, %.4f): %s — serving STALE cached forecast (%dm old)", key[0], key[1], exc, age_m)
            return recs, "open_meteo_cached", str(exc), f_iso, True, age_m
        logger.warning("Weather API error for (%.4f, %.4f): %s — no recent cache available", key[0], key[1], exc)
        return [], "error", str(exc), None, False, None
    finally:
        with _CACHE_LOCK:
            _INFLIGHT_EVENTS.pop(key, None)
        evt.set()


def prefetch_forecasts_for_fields(
    fields: Sequence[Dict[str, Any]],
    use_sample_data: Optional[bool] = None,
    weather_fetcher: Optional[Callable[..., Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Fetch live forecasts for all distinct field coordinates using batch HTTP + bounded concurrent fallback.

    Returns a request-scoped ``weather_cache`` dict compatible with ``evaluate_planting``.
    """
    sample_mode = (
        use_sample_data
        if use_sample_data is not None
        else os.environ.get("USE_SAMPLE_DATA", "false").strip().lower() in ("1", "true", "yes")
    )
    req_cache: Dict[str, Any] = {}
    if sample_mode or weather_fetcher is not None:
        return req_cache

    missing_coords: List[Tuple[float, float]] = []
    seen = set()
    for fld in fields:
        try:
            key = (round(float(fld["lat"]), 4), round(float(fld["lng"]), 4))
        except (KeyError, TypeError, ValueError):
            continue
        if key in seen:
            continue
        seen.add(key)
        fresh = _get_cache_entry(key, allow_stale=False)
        if fresh:
            recs, f_iso, _, age_m = fresh
            logger.info("Weather cache HIT (fresh, %dm old) for (%.4f, %.4f)", age_m, key[0], key[1])
            _pack_cache_result(req_cache, key, recs, "open_meteo", None, f_iso, False, age_m)
        else:
            missing_coords.append(key)

    if not missing_coords:
        return req_cache

    if len(missing_coords) == 1:
        k = missing_coords[0]
        recs, src, err, f_iso, is_c, age_m = _fetch_single_with_singleflight(k)
        _pack_cache_result(req_cache, k, recs, src, err, f_iso, is_c, age_m)
        return req_cache

    # Try single batch HTTPS round-trip first (reuses keep-alive connection).
    t0 = time.monotonic()
    try:
        batch = fetch_forecasts_batch(missing_coords)
        f_iso = _now_iso()
        for key, payload in batch.items():
            try:
                records = parse_open_meteo_response(payload)
                if not records:
                    raise WeatherAPIError("Empty hourly forecast.")
                _store_live_entry(key, records, f_iso)
                _pack_cache_result(req_cache, key, records, "open_meteo", None, f_iso, False, 0)
            except WeatherAPIError as exc:
                stale = _get_cache_entry(key, allow_stale=True)
                if stale:
                    s_recs, s_iso, _, age_m = stale
                    _pack_cache_result(req_cache, key, s_recs, "open_meteo_cached", str(exc), s_iso, True, age_m)
                else:
                    _pack_cache_result(req_cache, key, [], "error", str(exc), None, False, None)
        logger.info("Weather BATCH OK for %d coords elapsed_ms=%d", len(missing_coords), int((time.monotonic() - t0) * 1000))
    except WeatherAPIError as exc:
        logger.warning(
            "Batch Open-Meteo fetch failed for %d coords (%s); falling back to bounded concurrency (max_workers=%d).",
            len(missing_coords), exc, min(MAX_CONCURRENT_FETCHES, len(missing_coords)),
        )
        with ThreadPoolExecutor(max_workers=min(MAX_CONCURRENT_FETCHES, len(missing_coords))) as pool:
            futs = {pool.submit(_fetch_single_with_singleflight, k): k for k in missing_coords}
            for fut in as_completed(futs):
                k = futs[fut]
                recs, src, err, f_iso, is_c, age_m = fut.result()
                _pack_cache_result(req_cache, k, recs, src, err, f_iso, is_c, age_m)

    return req_cache

# No embedded/hardcoded weather fixtures live in application code.
# Live forecasts always come from Open-Meteo; tests read JSON files under /fixtures directly.
def _load_fixture_safe(fixture_name: str) -> Dict[str, Any]:
    try:
        return load_fixture(fixture_name)
    except FileNotFoundError as exc:
        raise WeatherAPIError(f"Fixture file '{fixture_name}' not found on disk.") from exc


def _fetch_model_min_temps(lat: float, lng: float, fetcher: Callable[..., Dict[str, Any]]) -> List[float]:
    """Stretch helper: query multiple weather models and gather overnight air minimums."""
    mins: List[float] = []
    for model in DEFAULT_MODELS:
        try:
            payload = fetcher(lat, lng, model=model)
            records = parse_open_meteo_response(payload)
            temps = [r["temp_c"] for r in records if r["temp_c"] is not None and (r["hour"] >= 20 or r["hour"] <= 8)]
            if temps:
                mins.append(min(temps))
        except Exception as exc:
            logger.warning("Multi-model fetch skipped for %s: %s", model, exc)
    return mins


def _summarize_conditions(hourly_series: List[Dict[str, Any]]) -> Dict[str, Any]:
    late = [p for p in hourly_series if 0 <= p.get("hour", -1) <= 6] or hourly_series
    winds = [p["wind_kmh"] for p in late if p.get("wind_kmh") is not None]
    clouds = [p["cloud_pct"] for p in late if p.get("cloud_pct") is not None]
    hums = [p["humidity_pct"] for p in late if p.get("humidity_pct") is not None]
    avg_wind = round(sum(winds) / len(winds), 1) if winds else None
    avg_cloud = round(sum(clouds) / len(clouds), 0) if clouds else None
    avg_humidity = round(sum(hums) / len(hums), 0) if hums else None

    if avg_wind is None:
        wind_label = "Unknown"
    elif avg_wind <= 6:
        wind_label = "Calm"
    elif avg_wind <= 14:
        wind_label = "Light breeze"
    else:
        wind_label = "Windy"

    if avg_cloud is None:
        sky_label = "Unknown"
    elif avg_cloud <= 25:
        sky_label = "Clear skies"
    elif avg_cloud <= 70:
        sky_label = "Partly cloudy"
    else:
        sky_label = "Cloudy"

    return {
        "avg_wind_kmh": avg_wind,
        "wind_label": wind_label,
        "avg_cloud_pct": avg_cloud,
        "sky_label": sky_label,
        "avg_humidity_pct": avg_humidity,
    }


def fetch_hourly_for_coords(
    lat: float,
    lng: float,
    simulate_cold_wave: bool = False,
    fixture_override: Optional[str] = None,
    use_sample_data: Optional[bool] = None,
    weather_fetcher: Optional[Callable[..., Dict[str, Any]]] = None,
) -> tuple[List[Dict[str, Any]], Optional[List[float]], str, Optional[str]]:
    """Fetch and parse hourly weather records with clean error & fixture handling."""
    sample_mode = (
        use_sample_data
        if use_sample_data is not None
        else os.environ.get("USE_SAMPLE_DATA", "false").strip().lower() in ("1", "true", "yes")
    )
    fetcher = weather_fetcher or fetch_forecast
    multi_model = os.environ.get("MULTI_MODEL_ENABLED", "false").strip().lower() in ("1", "true", "yes")

    model_min_temps: Optional[List[float]] = None
    weather_error: Optional[str] = None
    data_source = "open_meteo"

    try:
        if simulate_cold_wave:
            payload = _load_fixture_safe("frost_night")
            data_source = "simulation_fixture"
        elif fixture_override:
            payload = _load_fixture_safe(fixture_override)
            data_source = f"fixture:{fixture_override}"
        elif sample_mode:
            payload = _load_fixture_safe("mild_night")
            data_source = "fixture:mild_night"
        else:
            coord_key = (round(float(lat), 4), round(float(lng), 4))
            if weather_fetcher is None and not multi_model:
                recs, src, err, _, _, _ = _fetch_single_with_singleflight(coord_key)
                return recs, None, src, err
            payload = fetcher(lat, lng)
            if multi_model:
                mins = _fetch_model_min_temps(lat, lng, fetcher)
                if len(mins) >= 2:
                    model_min_temps = mins

        records = parse_open_meteo_response(payload)
        if not simulate_cold_wave and not fixture_override and not sample_mode and weather_fetcher is None and records:
            _store_live_entry((round(float(lat), 4), round(float(lng), 4)), records)
    except WeatherAPIError as exc:
        logger.warning("Weather API error for (%.3f, %.3f): %s", lat, lng, exc)
        weather_error = str(exc)
        records = []
        data_source = "error"

    return records, model_min_temps, data_source, weather_error


def evaluate_planting(
    account: Dict[str, Any],
    field: Dict[str, Any],
    planting: Dict[str, Any],
    simulate_cold_wave: bool = False,
    fixture_override: Optional[str] = None,
    use_sample_data: Optional[bool] = None,
    weather_fetcher: Optional[Callable[..., Dict[str, Any]]] = None,
    bedrock_client: Any = None,
    enable_advice: bool = True,
    weather_cache: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Evaluate overnight frost risk for a single (account, field, crop planting)."""
    sample_mode = (
        use_sample_data
        if use_sample_data is not None
        else os.environ.get("USE_SAMPLE_DATA", "false").strip().lower() in ("1", "true", "yes")
    )
    lat = float(field["lat"])
    lng = float(field["lng"])
    raw_crop = str(planting["crop"]).lower()
    is_custom = bool(planting.get("isCustom") or raw_crop == "custom")
    custom_name = str(planting.get("customCropName") or "").strip()
    cat_crop = None if is_custom else get_catalogue_crop(raw_crop)
    frost_supported = bool(cat_crop and cat_crop.get("frostSupported"))
    risk_crop_key = (cat_crop.get("riskCrop") if frost_supported else None) or CROP_ALIASES.get(raw_crop)

    stage = str(planting.get("stage", "not_sure")).strip().lower() or "not_sure"
    stage_for_engine = "flowering" if stage == "not_sure" else stage
    language = "en" if str(
        (account.get("alertPreferences") or {}).get("language")
        or account.get("preferredLanguage")
        or "hi"
    ).lower().startswith("en") else "hi"

    cache_key = f"{lat:.4f},{lng:.4f}|{simulate_cold_wave}|{fixture_override or ''}"
    if weather_cache is not None and cache_key in weather_cache:
        records, model_min_temps, data_source, weather_error = weather_cache[cache_key]
    else:
        records, model_min_temps, data_source, weather_error = fetch_hourly_for_coords(
            lat=lat,
            lng=lng,
            simulate_cold_wave=simulate_cold_wave,
            fixture_override=fixture_override,
            use_sample_data=sample_mode,
            weather_fetcher=weather_fetcher,
        )
        logger.info(
            "Weather evaluated for field=%s (%.4f, %.4f): source=%s records=%d error=%s",
            field.get("name", field.get("fieldId", "?")),
            lat,
            lng,
            data_source,
            len(records),
            bool(weather_error),
        )
        if weather_cache is not None:
            weather_cache[cache_key] = (records, model_min_temps, data_source, weather_error)

    locality = field.get("locality") or ", ".join(
        p for p in [field.get("village", ""), field.get("district", "")] if p
    )

    # Strictly separate crop registration availability from frost-risk engine support.
    # Unsupported or custom crops NEVER inherit wheat/potato thresholds and NEVER show Low risk!
    if not frost_supported or not risk_crop_key:
        cond = _summarize_conditions(records)
        temps = [r["temp_c"] for r in records if r.get("temp_c") is not None]
        disp_en = custom_name if is_custom and custom_name else (cat_crop["nameEn"] if cat_crop else raw_crop.replace("_", " ").title())
        disp_hi = custom_name if is_custom and custom_name else (cat_crop["nameHi"] if cat_crop else disp_en)
        return {
            "accountId": account.get("accountId", ""),
            "fieldId": field.get("fieldId", ""),
            "fieldName": field.get("name", ""),
            "locality": locality,
            "state": field.get("state", ""),
            "district": field.get("district", ""),
            "village": field.get("village", ""),
            "lat": lat,
            "lng": lng,
            "boundary": field.get("boundary"),
            "areaAcres": field.get("areaAcres") if field.get("areaAcres") is not None else field.get("manualAreaAcres"),
            "areaHectares": field.get("areaHectares"),
            "areaSource": "estimated_polygon" if field.get("areaAcres") is not None else ("manual_entry" if field.get("manualAreaAcres") is not None else None),
            "boundaryIsEstimate": bool(field.get("boundaryIsEstimate", True)),
            "supportedForFrost": False,
            "riskUnavailable": False,
            "plantingId": planting.get("plantingId", ""),
            "crop": raw_crop,
            "customCropName": custom_name,
            "isCustom": is_custom,
            "crop_label_en": disp_en,
            "crop_label_hi": disp_hi,
            "stage": stage,
            "stageDisplay": planting.get("stageDisplay", "Not sure" if stage == "not_sure" else stage),
            "stage_label_en": planting.get("stageDisplay", "Not sure" if stage == "not_sure" else stage),
            "stage_label_hi": "पक्का नहीं पता" if stage == "not_sure" else planting.get("stageDisplay", stage),
            "season": planting.get("season", ""),
            "variety": planting.get("variety", ""),
            "sowingDate": planting.get("sowingDate", ""),
            "expectedHarvestDate": planting.get("expectedHarvestDate", ""),
            "areaOccupied": planting.get("areaOccupied", ""),
            "notes": planting.get("notes", ""),
            "status": planting.get("status", "active"),
            "label": "Unsupported",
            "score": None,
            "confidence": "None",
            "confidence_reason": "Crop-specific frost monitoring is not yet available for this crop.",
            "frostNotice": "Crop-specific frost monitoring is not yet available.",
            "peak_hour": None,
            "min_air_temp_c": round(min(temps), 1) if temps else None,
            "min_estimated_leaf_temp_c": None,
            "language": language,
            "isDemo": bool(account.get("isDemo", False) or field.get("isDemo", False)),
            "simulation": bool(simulate_cold_wave),
            "data_source": data_source,
            "advice_source": "unsupported",
            "advice": "Crop-specific frost monitoring is not yet available. General weather conditions are still shown.",
            "adviceHi": "इस फसल के लिए पाला जोखिम अनुमान अभी उपलब्ध नहीं है। सामान्य मौसम जानकारी देखी जा सकती है।",
            "adviceEn": "Crop-specific frost monitoring is not yet available. General weather conditions are still shown.",
            "reasons": ["Reliable crop-specific frost thresholds are not yet calibrated for this crop."],
            "hourly_series": [],
            "weather_error": weather_error,
            **cond,
        }

    risk = evaluate_frost_risk(
        hourly_records=records,
        crop=risk_crop_key,
        stage=stage_for_engine,
        model_min_temps_c=model_min_temps,
    )

    if stage == "not_sure":
        if risk.get("confidence") == "High":
            risk["confidence"] = "Medium"
        risk["confidence_reason"] = (risk.get("confidence_reason") or "") + " Growth stage marked 'Not sure' — using a conservative general estimate."
        risk["reasons"] = list(risk.get("reasons") or []) + ["Growth stage was marked 'Not sure', so a cautious general frost threshold was used."]

    # Preserve specific display names from catalogue (e.g. Tomato / Brinjal / Chilli)
    if cat_crop:
        risk["crop_label_en"] = cat_crop["nameEn"]
        risk["crop_label_hi"] = cat_crop["nameHi"]
    risk["crop"] = raw_crop
    risk["risk_crop"] = risk_crop_key

    missing_weather = (not (risk.get("hourly_series") or [])) or (bool(weather_error) and data_source != "open_meteo_cached")
    if missing_weather:
        err_note = weather_error or "No hourly overnight temperature records were returned for these coordinates."
        risk["confidence"] = "Low"
        risk["confidence_reason"] = f"Weather forecast unavailable: {err_note}"
        risk["reasons"] = [f"Could not retrieve forecast for ({lat:.4f}, {lng:.4f}): {err_note}"]
        risk["label"] = "Unavailable"
        risk["score"] = None

    cond = _summarize_conditions(risk.get("hourly_series") or [])

    # Generate BOTH Hindi and English advisories so inline EN / हिन्दी buttons
    # switch instantaneously without altering global navigation or making extra calls.
    advice_en = ""
    advice_hi = ""
    advice_source = "none"
    if enable_advice and not missing_weather:
        for lang_code in ("hi", "en"):
            pseudo_farmer = {
                "village": locality or field.get("name", ""),
                "crop": raw_crop,
                "language": lang_code,
            }
            facts = build_advice_facts(pseudo_farmer, risk, is_simulation=simulate_cold_wave)
            txt, src = generate_advice(
                facts=facts,
                use_sample_data=sample_mode,
                bedrock_client=bedrock_client if lang_code == language else None,
            )
            if lang_code == "hi":
                advice_hi = txt
            else:
                advice_en = txt
            if lang_code == language:
                advice_source = src
    elif missing_weather:
        advice_hi = "अभी इस खेत का मौसम पूर्वानुमान उपलब्ध नहीं है। कृपया थोड़ी देर बाद दोबारा जांच करें।"
        advice_en = "Weather forecast is currently unavailable for this field. Please check again shortly."
        advice_source = "unavailable"

    advice_text = advice_hi if language == "hi" else advice_en

    return {
        "accountId": account.get("accountId", ""),
        "fieldId": field.get("fieldId", ""),
        "fieldName": field.get("name", ""),
        "locality": locality,
        "state": field.get("state", ""),
        "district": field.get("district", ""),
        "village": field.get("village", ""),
        "lat": lat,
        "lng": lng,
        "boundary": field.get("boundary"),
        "areaAcres": field.get("areaAcres") if field.get("areaAcres") is not None else field.get("manualAreaAcres"),
        "areaHectares": field.get("areaHectares"),
        "areaSource": "estimated_polygon" if field.get("areaAcres") is not None else ("manual_entry" if field.get("manualAreaAcres") is not None else None),
        "boundaryIsEstimate": bool(field.get("boundaryIsEstimate", True)),
        "supportedForFrost": True,
        "riskUnavailable": missing_weather,
        "plantingId": planting.get("plantingId", ""),
        "customCropName": custom_name,
        "isCustom": is_custom,
        "variety": planting.get("variety", ""),
        "notes": planting.get("notes", ""),
        "frostNotice": None,
        "season": planting.get("season", "Rabi — Winter"),
        "stage": stage,
        "stageDisplay": planting.get("stageDisplay", risk.get("stage_label_en", stage)),
        "sowingDate": planting.get("sowingDate", ""),
        "expectedHarvestDate": planting.get("expectedHarvestDate", ""),
        "areaOccupied": planting.get("areaOccupied", ""),
        "status": planting.get("status", "active"),
        "language": language,
        "isDemo": bool(account.get("isDemo", False) or field.get("isDemo", False)),
        "simulation": bool(simulate_cold_wave),
        "data_source": data_source,
        "isCached": bool(data_source == "open_meteo_cached" or (_CACHE_META.get(cache_key) or {}).get("isCached", False)),
        "weatherFetchedAt": (_CACHE_META.get(cache_key) or {}).get("weatherFetchedAt"),
        "cacheAgeMinutes": (_CACHE_META.get(cache_key) or {}).get("cacheAgeMinutes"),
        "advice_source": advice_source,
        "advice": advice_text,
        "adviceHi": advice_hi,
        "adviceEn": advice_en,
        "weather_error": weather_error,
        **cond,
        **risk,
    }


def evaluate_farmer(
    farmer: Dict[str, Any],
    simulate_cold_wave: bool = False,
    use_sample_data: Optional[bool] = None,
    weather_fetcher: Optional[Callable[..., Dict[str, Any]]] = None,
    bedrock_client: Any = None,
    enable_advice: bool = True,
) -> Dict[str, Any]:
    """Compute frost risk + advice + metadata for one legacy farmer record."""
    sample_mode = (
        use_sample_data
        if use_sample_data is not None
        else os.environ.get("USE_SAMPLE_DATA", "false").strip().lower() in ("1", "true", "yes")
    )
    lat = float(farmer["lat"])
    lng = float(farmer["lng"])
    crop = str(farmer["crop"])
    stage = str(farmer["stage"])

    fixture_name = str(farmer.get("demo_fixture", "mild_night")) if (sample_mode and not simulate_cold_wave) else None
    records, model_min_temps, data_source, weather_error = fetch_hourly_for_coords(
        lat=lat,
        lng=lng,
        simulate_cold_wave=simulate_cold_wave,
        fixture_override=fixture_name,
        use_sample_data=sample_mode,
        weather_fetcher=weather_fetcher,
    )

    risk = evaluate_frost_risk(
        hourly_records=records,
        crop=crop,
        stage=stage,
        model_min_temps_c=model_min_temps,
    )

    if weather_error or not (risk.get("hourly_series") or []):
        err_note = weather_error or "No hourly overnight temperature records available."
        risk["confidence"] = "Low"
        risk["confidence_reason"] = f"Weather forecast unavailable: {err_note}"
        risk["reasons"] = [f"Could not fetch live forecast ({err_note}). Please check again later."]
        risk["label"] = "Unavailable"
        risk["score"] = None

    advice_text = ""
    advice_source = "none"
    if enable_advice and not (weather_error or not (risk.get("hourly_series") or [])):
        facts = build_advice_facts(farmer, risk, is_simulation=simulate_cold_wave)
        advice_text, advice_source = generate_advice(
            facts=facts,
            use_sample_data=sample_mode,
            bedrock_client=bedrock_client,
        )

    cond = _summarize_conditions(risk.get("hourly_series") or [])

    return {
        "farmerId": farmer["farmerId"],
        "farmerName": farmer.get("farmerName", ""),
        "farmerNameHi": farmer.get("farmerNameHi", farmer.get("farmerName", "")),
        "farmSize": farmer.get("farmSize", ""),
        "farmSizeHi": farmer.get("farmSizeHi", farmer.get("farmSize", "")),
        "isDemo": bool(farmer.get("isDemo", False)),
        "village": farmer.get("village", ""),
        "lat": lat,
        "lng": lng,
        "crop": crop,
        "stage": stage,
        "language": farmer.get("language", "hi"),
        "simulation": bool(simulate_cold_wave),
        "data_source": data_source,
        "isCached": bool(data_source == "open_meteo_cached"),
        "advice_source": advice_source,
        "advice": advice_text,
        **cond,
        **risk,
    }
