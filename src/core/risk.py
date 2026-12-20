"""Pure-Python frost risk calculation engine (NO AWS imports).

Steps:
1. Extract the upcoming overnight window (20:00 to 08:00 local time).
2. Estimate ground/leaf temperature = air temp - radiative cooling heuristic.
   Cooling is largest (up to ~3.8 °C) under clear skies and calm wind,
   and drops near zero when overcast or windy.
3. Compare minimum estimated leaf temperature against crop/stage thresholds.
4. Return score (0-100), label (Low/Watch/High/Severe), human-readable reasons,
   peak-risk hour, confidence (High/Medium/Low), and hourly series for charts.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from core.config import (
    CONFIDENCE_CONFIG,
    EXPECTED_OVERNIGHT_HOURS,
    LOW_RISK_FADE_SPAN_C,
    OVERNIGHT_END_HOUR,
    OVERNIGHT_START_HOUR,
    RADIATIVE_COOLING_CONFIG,
    get_crop_threshold,
)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _lerp_clamped(value: float, x0: float, y0: float, x1: float, y1: float) -> float:
    """Linearly interpolate between (x0, y0) and (x1, y1), clamped outside [x0, x1]."""
    if x1 == x0:
        return y0
    if value <= x0:
        return y0
    if value >= x1:
        return y1
    ratio = (value - x0) / (x1 - x0)
    return y0 + ratio * (y1 - y0)


def compute_radiative_cooling_c(
    cloud_pct: Optional[float],
    wind_kmh: Optional[float],
    humidity_pct: Optional[float] = None,
) -> float:
    """Estimate nocturnal radiative cooling drop (°C) below 2m air temperature.

    HEURISTIC: assumes maximum cooling under clear skies (<=20% cloud) and
    calm wind (<=5 km/h), tapering down sharply as clouds or wind increase.
    When cloud or wind data is missing, defaults conservatively to moderate values.
    """
    cfg = RADIATIVE_COOLING_CONFIG

    # Conservative middle defaults if an optional variable is null.
    c_val = 50.0 if cloud_pct is None else _clamp(cloud_pct, 0.0, 100.0)
    w_val = 8.0 if wind_kmh is None else max(0.0, wind_kmh)

    cloud_factor = _lerp_clamped(
        c_val,
        cfg["cloud_clear_pct"], 1.0,
        cfg["cloud_overcast_pct"], cfg["cloud_min_factor"],
    )
    wind_factor = _lerp_clamped(
        w_val,
        cfg["wind_calm_kmh"], 1.0,
        cfg["wind_strong_kmh"], cfg["wind_min_factor"],
    )

    if humidity_pct is None:
        hum_factor = 1.0
    else:
        hum_factor = _lerp_clamped(
            _clamp(humidity_pct, 0.0, 100.0),
            cfg["humidity_dry_pct"], cfg["humidity_max_bonus"],
            cfg["humidity_humid_pct"], cfg["humidity_min_mult"],
        )

    cooling = cfg["max_cooling_c"] * cloud_factor * wind_factor * hum_factor
    return round(_clamp(cooling, 0.0, cfg["max_cooling_c"]), 2)


def extract_overnight_window(hourly_records: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], str]:
    """Select the first overnight window (20:00 -> next-day 08:00 local).

    Returns (window_records, alert_date) where alert_date is the YYYY-MM-DD
    of the evening the frost night starts (e.g. '2026-12-19' for Dec 19-20).
    """
    if not hourly_records:
        return [], ""

    # Anchor on the first evening start hour (>= 20:00) found in the series.
    anchor_date: Optional[str] = None
    for rec in hourly_records:
        if rec.get("hour") == OVERNIGHT_START_HOUR:
            anchor_date = rec["date"]
            break

    if anchor_date is None:
        # Fallback: if data starts after midnight (e.g. 00:00-08:00), pick its date as night-of prev day.
        first_rec = hourly_records[0]
        first_date = datetime.strptime(first_rec["date"], "%Y-%m-%d").date()
        if first_rec.get("hour", 0) <= OVERNIGHT_END_HOUR:
            anchor_dt = first_date - timedelta(days=1)
        else:
            anchor_dt = first_date
        anchor_date = anchor_dt.isoformat()

    next_date = (datetime.strptime(anchor_date, "%Y-%m-%d").date() + timedelta(days=1)).isoformat()

    window: List[Dict[str, Any]] = []
    for rec in hourly_records:
        d = rec.get("date")
        h = rec.get("hour")
        if d == anchor_date and h is not None and h >= OVERNIGHT_START_HOUR:
            window.append(rec)
        elif d == next_date and h is not None and h <= OVERNIGHT_END_HOUR:
            window.append(rec)

    window.sort(key=lambda r: r["time"])
    return window, anchor_date


def score_from_thresholds(
    estimated_leaf_temp_c: float,
    watch_threshold_c: float,
    damage_threshold_c: float,
) -> Tuple[int, str]:
    """Map estimated ground/leaf temperature vs crop thresholds to (score 0-100, label)."""
    if damage_threshold_c >= watch_threshold_c:
        # Guard against misconfigured thresholds.
        watch_threshold_c = damage_threshold_c + 1.0

    midpoint = (watch_threshold_c + damage_threshold_c) / 2.0

    if estimated_leaf_temp_c <= damage_threshold_c:
        extra = damage_threshold_c - estimated_leaf_temp_c
        score = _clamp(80.0 + extra * 5.0, 80.0, 100.0)
        return int(round(score)), "Severe"

    if estimated_leaf_temp_c <= midpoint:
        span = max(midpoint - damage_threshold_c, 0.1)
        frac = (midpoint - estimated_leaf_temp_c) / span
        score = 55.0 + frac * 24.0
        return int(round(_clamp(score, 55.0, 79.0))), "High"

    if estimated_leaf_temp_c <= watch_threshold_c:
        span = max(watch_threshold_c - midpoint, 0.1)
        frac = (watch_threshold_c - estimated_leaf_temp_c) / span
        score = 30.0 + frac * 24.0
        return int(round(_clamp(score, 30.0, 54.0))), "Watch"

    above = estimated_leaf_temp_c - watch_threshold_c
    score = 29.0 * (1.0 - above / LOW_RISK_FADE_SPAN_C)
    return int(round(_clamp(score, 0.0, 29.0))), "Low"


def format_hour_label(hour: int) -> str:
    """Format 24h integer hour into human-readable '4 AM', '12 AM', '8 PM'."""
    if hour == 0:
        return "12 AM"
    if hour < 12:
        return f"{hour} AM"
    if hour == 12:
        return "12 PM"
    return f"{hour - 12} PM"


def compute_confidence(
    valid_hours: int,
    expected_hours: int = EXPECTED_OVERNIGHT_HOURS,
    model_min_temps_c: Optional[List[float]] = None,
) -> Tuple[str, str, Optional[float]]:
    """Compute honest forecast confidence (High/Medium/Low), reason, and model spread."""
    cfg = CONFIDENCE_CONFIG
    completeness = (valid_hours / expected_hours) if expected_hours > 0 else 0.0

    spread_c: Optional[float] = None
    if model_min_temps_c and len(model_min_temps_c) >= 2:
        spread_c = round(max(model_min_temps_c) - min(model_min_temps_c), 2)

    if completeness >= cfg["high_completeness"]:
        level = "High"
        reason = f"Complete overnight forecast ({valid_hours}/{expected_hours} hours)."
    elif completeness >= cfg["medium_completeness"]:
        level = "Medium"
        reason = f"Partial overnight forecast ({valid_hours}/{expected_hours} hours)."
    else:
        level = "Low"
        reason = f"Incomplete overnight forecast ({valid_hours}/{expected_hours} hours)."

    # Optional stretch: downgrade confidence when multiple weather models disagree.
    if spread_c is not None:
        if spread_c > cfg["model_severe_spread_c"]:
            level = "Low"
            reason += f" Weather models disagree by {spread_c:.1f} °C."
        elif spread_c > cfg["model_agree_spread_c"]:
            if level == "High":
                level = "Medium"
            reason += f" Weather models differ by {spread_c:.1f} °C."
        else:
            reason += f" Weather models agree within {spread_c:.1f} °C."

    return level, reason, spread_c


def _build_reasons(
    peak: Dict[str, Any],
    threshold_watch: float,
    threshold_damage: float,
    crop_label_en: str,
    stage_label_en: str,
    is_sensitive: bool,
    avg_cloud_after_midnight: Optional[float],
    avg_wind_after_midnight: Optional[float],
    label: str,
) -> List[str]:
    reasons: List[str] = []
    peak_hr = format_hour_label(peak["hour"])
    est_t = peak["estimated_leaf_temp_c"]
    air_t = peak["temp_c"]
    cooling = peak["radiative_cooling_c"]

    sky_desc = "clear sky" if (avg_cloud_after_midnight is not None and avg_cloud_after_midnight <= 25) else (
        "heavy cloud cover" if (avg_cloud_after_midnight is not None and avg_cloud_after_midnight >= 70) else "partly cloudy sky"
    )
    wind_desc = "calm/light wind" if (avg_wind_after_midnight is not None and avg_wind_after_midnight <= 6) else (
        "brisk wind" if (avg_wind_after_midnight is not None and avg_wind_after_midnight >= 15) else "moderate breeze"
    )

    if cooling >= 2.0:
        reasons.append(
            f"{sky_desc.capitalize()} and {wind_desc} expected after midnight; "
            f"strong ground cooling (~{cooling:.1f} °C below air temp)."
        )
    elif cooling <= 0.8:
        reasons.append(
            f"{sky_desc.capitalize()} and {wind_desc} limit radiative cooling "
            f"(~{cooling:.1f} °C below air temp), keeping frost risk lower."
        )
    else:
        reasons.append(
            f"{sky_desc.capitalize()} and {wind_desc} give moderate cooling "
            f"(~{cooling:.1f} °C below air temp)."
        )

    reasons.append(
        f"Estimated ground/leaf temperature {est_t:.1f} °C at {peak_hr} "
        f"(2m air forecast {air_t:.1f} °C)."
    )

    if peak.get("dew_point_c") is not None:
        margin = RADIATIVE_COOLING_CONFIG["dew_point_margin_c"]
        if est_t <= peak["dew_point_c"] + margin and est_t <= 2.0:
            reasons.append(
                f"Leaf temperature drops close to or below dew point ({peak['dew_point_c']:.1f} °C) "
                f"— white frost (paala) possible."
            )

    if label in ("High", "Severe"):
        reasons.append(
            f"Below {crop_label_en} ({stage_label_en}) watch threshold {threshold_watch:.1f} °C "
            f"(damage threshold {threshold_damage:.1f} °C)."
        )
    elif label == "Watch":
        reasons.append(
            f"Approaching {crop_label_en} ({stage_label_en}) damage threshold "
            f"({threshold_damage:.1f} °C; watch starts at {threshold_watch:.1f} °C)."
        )
    else:
        reasons.append(
            f"Safely above {crop_label_en} ({stage_label_en}) watch threshold ({threshold_watch:.1f} °C)."
        )

    if is_sensitive and label != "Low":
        reasons.append(f"{stage_label_en} is a frost-sensitive growth stage.")

    return reasons


def evaluate_frost_risk(
    hourly_records: List[Dict[str, Any]],
    crop: str,
    stage: str,
    model_min_temps_c: Optional[List[float]] = None,
) -> Dict[str, Any]:
    """Evaluate overnight frost risk for a single crop/stage from hourly records.

    Returns a JSON-serializable dictionary suitable for both the checker Lambda
    and the REST API /risk endpoint.
    """
    threshold = get_crop_threshold(crop, stage)
    window, alert_date = extract_overnight_window(hourly_records)

    hourly_series: List[Dict[str, Any]] = []
    valid_points: List[Dict[str, Any]] = []

    for rec in window:
        temp_c = rec.get("temp_c")
        if temp_c is None:
            continue
        cooling = compute_radiative_cooling_c(
            rec.get("cloud_pct"),
            rec.get("wind_kmh"),
            rec.get("humidity_pct"),
        )
        est_leaf = round(temp_c - cooling, 2)
        point = {
            "time": rec["time"],
            "hour": rec["hour"],
            "hour_label": format_hour_label(rec["hour"]),
            "temp_c": round(temp_c, 2),
            "cloud_pct": rec.get("cloud_pct"),
            "wind_kmh": rec.get("wind_kmh"),
            "humidity_pct": rec.get("humidity_pct"),
            "dew_point_c": rec.get("dew_point_c"),
            "radiative_cooling_c": cooling,
            "estimated_leaf_temp_c": est_leaf,
        }
        hourly_series.append(point)
        valid_points.append(point)

    confidence, confidence_reason, model_spread_c = compute_confidence(
        valid_hours=len(valid_points),
        expected_hours=EXPECTED_OVERNIGHT_HOURS,
        model_min_temps_c=model_min_temps_c,
    )

    if not valid_points:
        return {
            "alert_date": alert_date or "",
            "crop": crop,
            "crop_label_en": threshold.crop_label_en,
            "crop_label_hi": threshold.crop_label_hi,
            "stage": stage,
            "stage_label_en": threshold.stage_label_en,
            "stage_label_hi": threshold.stage_label_hi,
            "label": "Low",
            "score": 0,
            "confidence": "Low",
            "confidence_reason": "No valid overnight temperature records available.",
            "model_spread_c": model_spread_c,
            "peak_hour": None,
            "peak_time": None,
            "min_air_temp_c": None,
            "min_estimated_leaf_temp_c": None,
            "max_cooling_c": None,
            "watch_threshold_c": threshold.watch_threshold_c,
            "damage_threshold_c": threshold.damage_threshold_c,
            "validation_note": threshold.validation_note,
            "reasons": ["Forecast data is missing for tonight's window (20:00–08:00 IST)."],
            "hourly_series": [],
        }

    # Peak-risk hour is the hour with the lowest estimated ground/leaf temperature.
    peak = min(valid_points, key=lambda p: p["estimated_leaf_temp_c"])
    score, label = score_from_thresholds(
        estimated_leaf_temp_c=peak["estimated_leaf_temp_c"],
        watch_threshold_c=threshold.watch_threshold_c,
        damage_threshold_c=threshold.damage_threshold_c,
    )

    # After-midnight (00:00–06:00) averages give clearer natural-language reasons.
    late = [p for p in valid_points if 0 <= p["hour"] <= 6] or valid_points
    clouds = [p["cloud_pct"] for p in late if p["cloud_pct"] is not None]
    winds = [p["wind_kmh"] for p in late if p["wind_kmh"] is not None]
    avg_cloud = sum(clouds) / len(clouds) if clouds else None
    avg_wind = sum(winds) / len(winds) if winds else None

    reasons = _build_reasons(
        peak=peak,
        threshold_watch=threshold.watch_threshold_c,
        threshold_damage=threshold.damage_threshold_c,
        crop_label_en=threshold.crop_label_en,
        stage_label_en=threshold.stage_label_en,
        is_sensitive=threshold.is_sensitive_stage,
        avg_cloud_after_midnight=avg_cloud,
        avg_wind_after_midnight=avg_wind,
        label=label,
    )

    return {
        "alert_date": alert_date,
        "crop": crop,
        "crop_label_en": threshold.crop_label_en,
        "crop_label_hi": threshold.crop_label_hi,
        "stage": stage,
        "stage_label_en": threshold.stage_label_en,
        "stage_label_hi": threshold.stage_label_hi,
        "label": label,
        "score": score,
        "confidence": confidence,
        "confidence_reason": confidence_reason,
        "model_spread_c": model_spread_c,
        "peak_hour": peak["hour_label"],
        "peak_time": peak["time"],
        "min_air_temp_c": peak["temp_c"],
        "min_estimated_leaf_temp_c": peak["estimated_leaf_temp_c"],
        "max_cooling_c": peak["radiative_cooling_c"],
        "watch_threshold_c": threshold.watch_threshold_c,
        "damage_threshold_c": threshold.damage_threshold_c,
        "validation_note": threshold.validation_note,
        "reasons": reasons,
        "hourly_series": hourly_series,
    }
