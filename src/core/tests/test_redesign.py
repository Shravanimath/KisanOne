"""Tests for KisanOne farmer-field-planting model, auth, ownership isolation, geo area, and demo mode."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

from api.handler import handle_request
from checker.handler import run_check
from core.auth import hash_password, verify_password
from core.config import CROP_CATALOG, get_crop_threshold
from core.geo import compute_area_estimates, normalize_boundary
from core.weather import load_fixture
from shared.store import LocalJsonStore


FIXTURES_DIR = Path(__file__).resolve().parents[3] / "fixtures"


def _event(method: str, path: str, body: dict | None = None, token: str | None = None, query: dict | None = None) -> dict:
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return {
        "requestContext": {"http": {"method": method, "path": path}},
        "headers": headers,
        "queryStringParameters": query or {},
        "body": json.dumps(body) if body is not None else None,
    }


def test_password_hashing_uses_salted_pbkdf2():
    h1 = hash_password("WinterFrost123")
    h2 = hash_password("WinterFrost123")
    assert h1 != h2
    assert "WinterFrost123" not in h1
    assert h1.startswith("pbkdf2_sha256$")
    assert verify_password("WinterFrost123", h1) is True
    assert verify_password("WrongPassword", h1) is False


def test_geo_boundary_validation_and_area_estimate():
    # Roughly a 100m x 100m square near Prayagraj (~1 ha / ~2.47 acres)
    pts = [
        {"lat": 25.5500, "lng": 82.0900},
        {"lat": 25.5500, "lng": 82.0910},
        {"lat": 25.5509, "lng": 82.0910},
        {"lat": 25.5509, "lng": 82.0900},
    ]
    norm, err = normalize_boundary(pts)
    assert err is None
    assert len(norm) == 4
    areas = compute_area_estimates(norm)
    assert 0.9 <= areas["areaHectares"] <= 1.15
    assert 2.2 <= areas["areaAcres"] <= 2.85

    bad_norm, bad_err = normalize_boundary([{"lat": 25.55, "lng": 82.09}])
    assert bad_norm is None
    assert "at least 3" in bad_err.lower()


def test_peas_and_crop_catalog_stages():
    peas = get_crop_threshold("peas", "flowering")
    assert peas.crop_label_en == "Peas"
    assert peas.is_sensitive_stage is True

    tomato_growing = get_crop_threshold("tomato", "growing")
    assert tomato_growing.crop_label_en.startswith("Vegetables")

    ids = [c["id"] for c in CROP_CATALOG]
    for expected in ("wheat", "potato", "mustard", "tomato", "peas", "vegetables"):
        assert expected in ids


def test_farmer_fields_multiple_crops_seasons_and_ownership_isolation(tmp_path):
    store = LocalJsonStore(path=str(tmp_path / "state.json"), seed=False)

    # Register Farmer A
    reg_a = handle_request(
        _event("POST", "/auth/register", {
            "fullName": "Ramesh Kumar",
            "email": "ramesh@example.com",
            "password": "StrongPassword1",
            "preferredLanguage": "hi",
            "alertPreferences": {"language": "hi", "eveningWarning": True, "voicePlayback": True, "emailNotifications": False},
        }),
        store=store,
        use_sample_data=True,
    )
    assert reg_a["statusCode"] == 201
    body_a = json.loads(reg_a["body"])
    token_a = body_a["token"]
    assert "passwordHash" not in body_a["account"]

    # Duplicate email rejected
    dup = handle_request(
        _event("POST", "/auth/register", {
            "fullName": "Duplicate",
            "email": "ramesh@example.com",
            "password": "StrongPassword1",
        }),
        store=store,
        use_sample_data=True,
    )
    assert dup["statusCode"] == 409

    # Register Farmer B
    reg_b = handle_request(
        _event("POST", "/auth/register", {
            "fullName": "Sunita Devi",
            "email": "sunita@example.com",
            "password": "StrongPassword2",
            "preferredLanguage": "en",
        }),
        store=store,
        use_sample_data=True,
    )
    token_b = json.loads(reg_b["body"])["token"]

    # Unauthenticated access rejected
    assert handle_request(_event("GET", "/fields"), store=store, use_sample_data=True)["statusCode"] == 401
    assert handle_request(_event("GET", "/my-risk"), store=store, use_sample_data=True)["statusCode"] == 401

    # Farmer A creates North Field with optional boundary polygon
    fld_resp = handle_request(
        _event("POST", "/fields", {
            "name": "North Field",
            "state": "Uttar Pradesh",
            "district": "Prayagraj",
            "village": "Phulpur",
            "lat": 25.552,
            "lng": 82.091,
            "boundary": [
                {"lat": 25.552, "lng": 82.090},
                {"lat": 25.552, "lng": 82.091},
                {"lat": 25.553, "lng": 82.091},
                {"lat": 25.553, "lng": 82.090},
            ],
        }, token=token_a),
        store=store,
        use_sample_data=True,
    )
    assert fld_resp["statusCode"] == 201
    field_a = json.loads(fld_resp["body"])["field"]
    assert field_a["areaAcres"] > 0
    assert field_a["boundaryIsEstimate"] is True

    # Farmer B CANNOT read, modify, delete, or add crops to Farmer A's field
    assert handle_request(_event("GET", f"/fields/{field_a['fieldId']}", token=token_b), store=store, use_sample_data=True)["statusCode"] == 404
    assert handle_request(_event("PUT", f"/fields/{field_a['fieldId']}", {"name": "Hacked"}, token=token_b), store=store, use_sample_data=True)["statusCode"] == 404
    assert handle_request(_event("DELETE", f"/fields/{field_a['fieldId']}", token=token_b), store=store, use_sample_data=True)["statusCode"] == 404
    assert handle_request(_event("POST", "/plantings", {"fieldId": field_a["fieldId"], "crop": "wheat"}, token=token_b), store=store, use_sample_data=True)["statusCode"] == 404

    # Farmer A adds TWO crops in the same North Field + one future-season crop
    p1 = json.loads(handle_request(
        _event("POST", "/plantings", {
            "fieldId": field_a["fieldId"],
            "crop": "potato",
            "stage": "seedling",
            "stageDisplay": "Seedling",
            "season": "Rabi (Winter)",
            "status": "active",
        }, token=token_a),
        store=store, use_sample_data=True,
    )["body"])["planting"]

    p2 = json.loads(handle_request(
        _event("POST", "/plantings", {
            "fieldId": field_a["fieldId"],
            "crop": "wheat",
            "stage": "seedling",
            "stageDisplay": "Growing",
            "season": "Rabi (Winter)",
            "status": "active",
        }, token=token_a),
        store=store, use_sample_data=True,
    )["body"])["planting"]

    p3 = json.loads(handle_request(
        _event("POST", "/plantings", {
            "fieldId": field_a["fieldId"],
            "crop": "peas",
            "stage": "seedling",
            "season": "Zaid (Summer)",
            "status": "planned",
        }, token=token_a),
        store=store, use_sample_data=True,
    )["body"])["planting"]

    # Farmer A evaluates frost risk on a frost night -> only ACTIVE crops evaluated, Potato > Wheat
    frost_payload = load_fixture("frost_night", FIXTURES_DIR)
    risk_resp = handle_request(
        _event("GET", "/my-risk", token=token_a),
        store=store,
        weather_fetcher=lambda lat, lng, **kw: frost_payload,
        use_sample_data=False,
    )
    assert risk_resp["statusCode"] == 200
    rd = json.loads(risk_resp["body"])
    assert len(rd["plantings"]) == 2  # planned Zaid peas excluded from tonight's frost risk
    assert rd["mostUrgent"]["crop"] == "potato"
    assert rd["mostUrgent"]["score"] > rd["plantings"][1]["score"]
    assert "email" not in rd["mostUrgent"]

    # Mark Potato as harvested -> preserves historical record, removes from active risk
    upd = handle_request(
        _event("PUT", f"/plantings/{p1['plantingId']}", {"status": "harvested"}, token=token_a),
        store=store, use_sample_data=True,
    )
    assert upd["statusCode"] == 200
    assert json.loads(upd["body"])["planting"]["status"] == "harvested"

    detail = json.loads(handle_request(
        _event("GET", f"/fields/{field_a['fieldId']}", token=token_a),
        store=store, use_sample_data=True,
    )["body"])
    assert len(detail["plantings"]) == 3  # history kept!

    rd_after = json.loads(handle_request(
        _event("GET", "/my-risk", token=token_a),
        store=store,
        weather_fetcher=lambda lat, lng, **kw: frost_payload,
        use_sample_data=False,
    )["body"])
    assert len(rd_after["plantings"]) == 1
    assert rd_after["plantings"][0]["plantingId"] == p2["plantingId"]

    # Farmer B still cannot modify Farmer A's planting
    assert handle_request(_event("PUT", f"/plantings/{p3['plantingId']}", {"status": "active"}, token=token_b), store=store, use_sample_data=True)["statusCode"] == 404

    # Checker generates planting alerts for Farmer A without leaking to Farmer B
    summary = run_check(
        store=store,
        weather_fetcher=lambda lat, lng, **kw: frost_payload,
        use_sample_data=False,
    )
    assert summary["plantingsChecked"] == 1
    assert summary["alertsSent"] == 1

    alerts_a = json.loads(handle_request(_event("GET", "/my-alerts", token=token_a), store=store, use_sample_data=True)["body"])["alerts"]
    alerts_b = json.loads(handle_request(_event("GET", "/my-alerts", token=token_b), store=store, use_sample_data=True)["body"])["alerts"]
    assert len(alerts_a) == 1
    assert alerts_a[0]["fieldName"] == "North Field"
    assert len(alerts_b) == 0

    # Mark alert read
    mark = handle_request(_event("POST", "/my-alerts/read", {"date": alerts_a[0]["date"]}, token=token_a), store=store, use_sample_data=True)
    assert mark["statusCode"] == 200

    # Delete account cascades cleanly
    assert handle_request(_event("DELETE", "/me", token=token_a), store=store, use_sample_data=True)["statusCode"] == 200
    assert handle_request(_event("GET", "/me", token=token_a), store=store, use_sample_data=True)["statusCode"] == 401


def test_demo_routes_are_removed_and_local_store_starts_empty(tmp_path):
    store = LocalJsonStore(path=str(tmp_path / "empty.json"))
    assert store.list_farmers() == []
    assert store.list_feedback() == []

    # Removed /demo/* endpoints must return 404
    assert handle_request(_event("GET", "/demo/state"), store=store, use_sample_data=False)["statusCode"] == 404
    assert handle_request(_event("POST", "/demo/simulate", {"active": True}), store=store, use_sample_data=False)["statusCode"] == 404

    # Real farmer accounts start with zero sample/demo data
    reg = handle_request(
        _event("POST", "/auth/register", {
            "fullName": "Real Farmer",
            "email": "real@example.com",
            "password": "RealPassword1",
        }),
        store=store, use_sample_data=False,
    )
    token = json.loads(reg["body"])["token"]
    my_risk = json.loads(handle_request(_event("GET", "/my-risk", token=token), store=store, use_sample_data=False)["body"])
    assert my_risk["fields"] == []
    assert my_risk["plantings"] == []


def test_public_endpoints_redact_emails_and_guard_production_simulation(tmp_path):
    store = LocalJsonStore(path=str(tmp_path / "state.json"), seed=True)
    farmers_resp = json.loads(handle_request(_event("GET", "/farmers"), store=store, use_sample_data=True)["body"])
    for f in farmers_resp["farmers"]:
        assert "email" not in f

    risk_resp = json.loads(handle_request(_event("GET", "/risk"), store=store, use_sample_data=True)["body"])
    for r in risk_resp["risks"]:
        assert "email" not in r

    # In non-sample AWS mode, unauthenticated POST /simulate-cold-wave is blocked (403)
    blocked = handle_request(
        _event("POST", "/simulate-cold-wave", {"active": True}),
        store=store,
        use_sample_data=False,
    )
    assert blocked["statusCode"] == 403


def test_atomic_field_with_crops_and_unavailable_weather_risk(tmp_path):
    store = LocalJsonStore(path=str(tmp_path / "atomic.json"), seed=False)
    reg = handle_request(
        _event("POST", "/auth/register", {
            "fullName": "Anita Devi",
            "email": "anita@example.com",
            "password": "SafePassword9",
        }),
        store=store,
        use_sample_data=True,
    )
    tok = json.loads(reg["body"])["token"]

    # Reject duplicate active crop in same field & season
    dup = handle_request(
        _event("POST", "/fields-with-crops", {
            "name": "South Plot",
            "village": "Soraon",
            "lat": 25.6,
            "lng": 81.86,
            "crops": [
                {"crop": "potato", "stage": "seedling", "season": "Rabi (Winter)"},
                {"crop": "potato", "stage": "mature", "season": "Rabi (Winter)"},
            ],
        }, token=tok),
        store=store,
        use_sample_data=True,
    )
    assert dup["statusCode"] == 400

    # Save field + 2 crops + manual area in one atomic call
    saved = handle_request(
        _event("POST", "/fields-with-crops", {
            "name": "East Plot",
            "village": "Soraon",
            "district": "Prayagraj",
            "lat": 25.6,
            "lng": 81.86,
            "manualAreaAcres": 2.25,
            "crops": [
                {"crop": "potato", "stage": "seedling", "stageDisplay": "Seedling", "season": "Rabi (Winter)"},
                {"crop": "mustard", "stage": "flowering", "stageDisplay": "Flowering", "season": "Rabi (Winter)"},
            ],
        }, token=tok),
        store=store,
        use_sample_data=True,
    )
    assert saved["statusCode"] == 201
    sbody = json.loads(saved["body"])
    fid = sbody["field"]["fieldId"]
    assert sbody["field"]["manualAreaAcres"] == 2.25
    assert sbody["field"]["areaSource"] == "manual_entry"
    assert len(sbody["plantings"]) == 2

    # Consolidated edit updates field name + marks one crop harvested + adds wheat
    upd = handle_request(
        _event("PUT", f"/fields/{fid}/with-crops", {
            "name": "East Farm",
            "crops": [
                {"plantingId": sbody["plantings"][0]["plantingId"], "crop": "potato", "stage": "seedling", "status": "harvested"},
                {"plantingId": sbody["plantings"][1]["plantingId"], "crop": "mustard", "stage": "flowering", "status": "active"},
                {"crop": "wheat", "stage": "seedling", "status": "active"},
            ],
        }, token=tok),
        store=store,
        use_sample_data=True,
    )
    assert upd["statusCode"] == 200
    ubody = json.loads(upd["body"])
    assert ubody["field"]["name"] == "East Farm"
    assert len(ubody["plantings"]) == 3

    # /my-risk returns BOTH adviceHi and adviceEn for instant inline switching
    mr = json.loads(handle_request(_event("GET", "/my-risk", token=tok), store=store, use_sample_data=True)["body"])
    assert mr["mostUrgent"]["adviceHi"]
    assert mr["mostUrgent"]["adviceEn"]
    assert "खतरा:" in mr["mostUrgent"]["adviceHi"]
    assert "Risk:" in mr["mostUrgent"]["adviceEn"]

    # When weather API fails, risk MUST be 'Unavailable', NEVER 'Low' or 'No risk'
    err_payload = load_fixture("api_error", FIXTURES_DIR)
    err_risk = json.loads(handle_request(
        _event("GET", "/my-risk", token=tok),
        store=store,
        weather_fetcher=lambda lat, lng, **kw: err_payload,
        use_sample_data=False,
    )["body"])
    assert err_risk["mostUrgent"]["label"] == "Unavailable"
    assert err_risk["mostUrgent"]["score"] is None
    assert err_risk["mostUrgent"]["riskUnavailable"] is True

