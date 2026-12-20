"""Tests for frost risk scoring, radiative cooling, crop thresholds, and weather parsing."""

import sys
from pathlib import Path

import pytest

from core.config import CROP_THRESHOLDS, get_crop_threshold
from core.risk import (
    compute_confidence,
    compute_radiative_cooling_c,
    evaluate_frost_risk,
    extract_overnight_window,
    score_from_thresholds,
)
from core.weather import WeatherAPIError, load_fixture, parse_open_meteo_response


FIXTURES_DIR = Path(__file__).resolve().parents[3] / "fixtures"


def test_radiative_cooling_clear_calm_vs_cloudy_windy():
    clear_calm = compute_radiative_cooling_c(cloud_pct=0, wind_kmh=2, humidity_pct=65)
    cloudy_windy = compute_radiative_cooling_c(cloud_pct=95, wind_kmh=20, humidity_pct=90)
    assert 3.0 <= clear_calm <= 4.0
    assert cloudy_windy < 0.3
    assert clear_calm > cloudy_windy + 2.5


def test_overnight_window_extracts_20_to_08():
    records = parse_open_meteo_response(load_fixture("frost_night", FIXTURES_DIR))
    window, alert_date = extract_overnight_window(records)
    assert alert_date == "2026-12-19"
    assert len(window) == 13
    assert window[0]["time"] == "2026-12-19T20:00"
    assert window[-1]["time"] == "2026-12-20T08:00"


def test_mild_night_fixture_is_low_risk_for_all_crops():
    records = parse_open_meteo_response(load_fixture("mild_night", FIXTURES_DIR))
    for crop, stages in CROP_THRESHOLDS.items():
        for stage in stages:
            result = evaluate_frost_risk(records, crop=crop, stage=stage)
            assert result["label"] == "Low"
            assert 0 <= result["score"] < 30
            assert result["confidence"] == "High"


def test_frost_night_fixture_is_severe_for_sensitive_crops():
    records = parse_open_meteo_response(load_fixture("frost_night", FIXTURES_DIR))
    potato = evaluate_frost_risk(records, crop="potato", stage="seedling")
    mustard = evaluate_frost_risk(records, crop="mustard", stage="flowering")
    vegetables = evaluate_frost_risk(records, crop="vegetables", stage="seedling")

    for res in (potato, mustard, vegetables):
        assert res["label"] == "Severe"
        assert res["score"] >= 80
        assert res["peak_hour"] == "4 AM"
        assert res["min_estimated_leaf_temp_c"] < 0.0
        assert res["max_cooling_c"] >= 3.0
        assert len(res["hourly_series"]) == 13
        assert any("clear sky" in r.lower() for r in res["reasons"])


def test_cloudy_windy_cold_has_lower_risk_than_clear_calm():
    frost_records = parse_open_meteo_response(load_fixture("frost_night", FIXTURES_DIR))
    cloudy_records = parse_open_meteo_response(load_fixture("cloudy_windy_cold", FIXTURES_DIR))

    clear_res = evaluate_frost_risk(frost_records, crop="potato", stage="tuber_bulking")
    cloudy_res = evaluate_frost_risk(cloudy_records, crop="potato", stage="tuber_bulking")

    assert clear_res["score"] > cloudy_res["score"]
    assert clear_res["max_cooling_c"] > cloudy_res["max_cooling_c"] + 2.5
    assert cloudy_res["label"] == "Low"


def test_sensitive_stages_have_higher_thresholds():
    mustard_flowering = get_crop_threshold("mustard", "flowering")
    mustard_mature = get_crop_threshold("mustard", "mature")
    assert mustard_flowering.is_sensitive_stage is True
    assert mustard_flowering.watch_threshold_c > mustard_mature.watch_threshold_c

    wheat_flowering = get_crop_threshold("wheat", "flowering")
    wheat_seedling = get_crop_threshold("wheat", "seedling")
    assert wheat_flowering.is_sensitive_stage is True
    assert wheat_flowering.damage_threshold_c > wheat_seedling.damage_threshold_c

    veg_seedling = get_crop_threshold("tomato", "nursery")
    assert veg_seedling.crop_label_en.startswith("Vegetables")
    assert veg_seedling.is_sensitive_stage is True


def test_score_monotonic_as_temperature_drops():
    temps = [12.0, 8.0, 5.0, 4.0, 3.0, 2.0, 1.0, 0.0, -1.5]
    scores = [score_from_thresholds(t, watch_threshold_c=4.0, damage_threshold_c=1.0)[0] for t in temps]
    assert scores == sorted(scores)
    assert score_from_thresholds(1.0, 4.0, 1.0)[1] == "Severe"
    assert score_from_thresholds(2.0, 4.0, 1.0)[1] == "High"
    assert score_from_thresholds(3.5, 4.0, 1.0)[1] == "Watch"
    assert score_from_thresholds(6.0, 4.0, 1.0)[1] == "Low"


def test_confidence_completeness_and_model_disagreement():
    level, _, _ = compute_confidence(valid_hours=13, expected_hours=13)
    assert level == "High"

    level, _, _ = compute_confidence(valid_hours=9, expected_hours=13)
    assert level == "Medium"

    level, _, _ = compute_confidence(valid_hours=4, expected_hours=13)
    assert level == "Low"

    # Multi-model disagreement > 2°C downgrades High -> Medium
    level, reason, spread = compute_confidence(13, 13, model_min_temps_c=[2.0, 4.5])
    assert level == "Medium"
    assert spread == 2.5
    assert "differ" in reason.lower()

    # Multi-model disagreement > 3.5°C downgrades to Low
    level, reason, spread = compute_confidence(13, 13, model_min_temps_c=[1.0, 5.0])
    assert level == "Low"
    assert spread == 4.0
    assert "disagree" in reason.lower()


def test_api_error_fixture_raises_weather_error():
    payload = load_fixture("api_error", FIXTURES_DIR)
    with pytest.raises(WeatherAPIError):
        parse_open_meteo_response(payload)


def test_core_module_has_no_aws_imports():
    core_dir = Path(__file__).resolve().parents[1]
    for py_file in core_dir.glob("*.py"):
        source = py_file.read_text(encoding="utf-8")
        assert "import boto3" not in source
        assert "from boto3" not in source
        assert "botocore" not in source
    assert "boto3" not in [m for m in sys.modules if m.startswith("core.")]
