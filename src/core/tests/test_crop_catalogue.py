"""Tests for the centralized 104-crop Indian catalogue, regional suggestions,
strict validation, unsupported/custom crop isolation, and multi-season tracking.
"""

from __future__ import annotations

import json
from pathlib import Path

from api.handler import handle_request
from checker.handler import run_check
from core.crop_catalogue import (
    CROP_CATEGORIES,
    FULL_CROP_CATALOGUE,
    GROWING_SEASONS_V2,
    STAGE_GROUPS,
    get_catalogue_crop,
    suggest_crops_for_location,
)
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


def _register(store: LocalJsonStore, email: str = "farmer@example.com") -> str:
    resp = handle_request(
        _event("POST", "/auth/register", {
            "fullName": "Test Farmer",
            "email": email,
            "password": "SafePassword123",
            "state": "Uttar Pradesh",
            "city": "Prayagraj",
            "village": "Phulpur",
        }),
        store=store,
        use_sample_data=True,
    )
    assert resp["statusCode"] == 201
    return json.loads(resp["body"])["token"]


def test_catalogue_size_categories_bilingual_and_verified_images():
    assert len(FULL_CROP_CATALOGUE) >= 80
    ids = [c["id"] for c in FULL_CROP_CATALOGUE]
    assert len(ids) == len(set(ids)), "Duplicate crop IDs in catalogue"

    cat_ids = {cat["id"] for cat in CROP_CATEGORIES}
    assert len(cat_ids) == 11
    represented = {c["category"] for c in FULL_CROP_CATALOGUE}
    assert cat_ids == represented

    for c in FULL_CROP_CATALOGUE:
        assert c["nameEn"].strip()
        assert c["nameHi"].strip()
        assert c["stageGroup"] in STAGE_GROUPS
        assert any(s["id"] == "not_sure" for s in STAGE_GROUPS[c["stageGroup"]])
        if c["frostSupported"]:
            assert c["riskCrop"]
            assert c["thresholdRef"]
        else:
            assert c["riskCrop"] is None
        # Only exact verified crop photos may be attached (never a mismatched crop photo)
        if c["image"] is not None:
            assert c["id"] in ("wheat", "potato", "mustard", "tomato", "peas")


def test_catalog_and_regional_suggestions_endpoints(tmp_path):
    store = LocalJsonStore(path=str(tmp_path / "s.json"), seed=False)

    cat_resp = handle_request(_event("GET", "/catalog"), store=store, use_sample_data=True)
    assert cat_resp["statusCode"] == 200
    cat_body = json.loads(cat_resp["body"])
    assert len(cat_body["crops"]) == len(FULL_CROP_CATALOGUE)
    assert len(cat_body["categories"]) == 11
    assert len(cat_body["seasonOptions"]) == len(GROWING_SEASONS_V2)

    up_sugg = json.loads(
        handle_request(
            _event("GET", "/crop-suggestions", query={"state": "Uttar Pradesh", "district": "Prayagraj"}),
            store=store,
            use_sample_data=True,
        )["body"]
    )
    assert 4 <= len(up_sugg["cropIds"]) <= 6
    assert "wheat" in up_sugg["cropIds"]
    assert "potato" in up_sugg["cropIds"]
    assert "official" not in up_sugg["label"].lower() or "not" in up_sugg["label"].lower()

    unk_sugg = json.loads(
        handle_request(
            _event("GET", "/crop-suggestions", query={"state": "", "district": ""}),
            store=store,
            use_sample_data=True,
        )["body"]
    )
    assert 4 <= len(unk_sugg["cropIds"]) <= 6
    assert "general" in unk_sugg["label"].lower() or "commonly" in unk_sugg["label"].lower()

    # Non-binding check: helper returns plain crop IDs with source disclosure
    direct = suggest_crops_for_location("Himachal Pradesh", "Shimla")
    assert "apple" in direct["cropIds"]


def test_field_with_crops_validation_rules(tmp_path):
    store = LocalJsonStore(path=str(tmp_path / "val.json"), seed=False)
    tok = _register(store)

    # 0 crops rejected
    r_empty = handle_request(
        _event("POST", "/fields-with-crops", {
            "name": "North Field",
            "village": "Phulpur",
            "lat": 25.55,
            "lng": 82.09,
            "crops": [],
        }, token=tok),
        store=store,
        use_sample_data=True,
    )
    assert r_empty["statusCode"] == 400
    assert "at least one crop" in json.loads(r_empty["body"])["error"].lower()

    # Missing stage rejected
    r_no_stage = handle_request(
        _event("POST", "/fields-with-crops", {
            "name": "North Field",
            "village": "Phulpur",
            "lat": 25.55,
            "lng": 82.09,
            "crops": [{"crop": "potato", "stage": "", "season": "Rabi — Winter"}],
        }, token=tok),
        store=store,
        use_sample_data=True,
    )
    assert r_no_stage["statusCode"] == 400

    # Missing season rejected
    r_no_season = handle_request(
        _event("POST", "/fields-with-crops", {
            "name": "North Field",
            "village": "Phulpur",
            "lat": 25.55,
            "lng": 82.09,
            "crops": [{"crop": "potato", "stage": "seedling", "season": ""}],
        }, token=tok),
        store=store,
        use_sample_data=True,
    )
    assert r_no_season["statusCode"] == 400

    # Custom crop without name rejected
    r_no_cname = handle_request(
        _event("POST", "/fields-with-crops", {
            "name": "North Field",
            "village": "Phulpur",
            "lat": 25.55,
            "lng": 82.09,
            "crops": [{"crop": "custom", "isCustom": True, "customCropName": "", "stage": "not_sure", "season": "Other"}],
        }, token=tok),
        store=store,
        use_sample_data=True,
    )
    assert r_no_cname["statusCode"] == 400

    # Harvest earlier than sowing rejected
    r_bad_dates = handle_request(
        _event("POST", "/fields-with-crops", {
            "name": "North Field",
            "village": "Phulpur",
            "lat": 25.55,
            "lng": 82.09,
            "crops": [{
                "crop": "onion",
                "stage": "vegetative",
                "season": "Rabi — Winter",
                "sowingDate": "2026-11-20",
                "expectedHarvestDate": "2026-11-01",
            }],
        }, token=tok),
        store=store,
        use_sample_data=True,
    )
    assert r_bad_dates["statusCode"] == 400
    assert "earlier than" in json.loads(r_bad_dates["body"])["error"].lower()


def test_unsupported_and_custom_crops_never_receive_fabricated_frost_risk(tmp_path):
    store = LocalJsonStore(path=str(tmp_path / "unsup.json"), seed=False)
    tok = _register(store)
    frost_payload = load_fixture("frost_night", FIXTURES_DIR)

    # Register mango (unsupported fruit), onion (unsupported veg), and Makhana (custom crop)
    # — intentionally outside UP winter suggestions too.
    saved = handle_request(
        _event("POST", "/fields-with-crops", {
            "name": "Orchard & Pond Plot",
            "state": "Uttar Pradesh",
            "district": "Prayagraj",
            "village": "Phulpur",
            "lat": 25.55,
            "lng": 82.09,
            "crops": [
                {"crop": "mango", "stage": "flowering", "season": "Perennial / Year-round", "variety": "Dasheri"},
                {"crop": "onion", "stage": "vegetative", "season": "Rabi — Winter", "notes": "Red Nashik"},
                {"crop": "custom", "isCustom": True, "customCropName": "Makhana", "stage": "not_sure", "season": "Other"},
            ],
        }, token=tok),
        store=store,
        use_sample_data=True,
    )
    assert saved["statusCode"] == 201
    fid = json.loads(saved["body"])["field"]["fieldId"]

    risk_resp = handle_request(
        _event("GET", "/my-risk", token=tok),
        store=store,
        weather_fetcher=lambda lat, lng, **kw: frost_payload,
        use_sample_data=False,
    )
    assert risk_resp["statusCode"] == 200
    body = json.loads(risk_resp["body"])
    assert len(body["plantings"]) == 3

    for p in body["plantings"]:
        assert p["supportedForFrost"] is False
        assert p["label"] == "Unsupported"
        assert p["label"] != "Low"
        assert p["score"] is None
        assert p["min_estimated_leaf_temp_c"] is None
        assert "not yet available" in p["frostNotice"].lower()
        assert p["hourly_series"] == []
        # General weather conditions are still provided
        assert p["min_air_temp_c"] is not None

    by_crop = {p["crop_label_en"]: p for p in body["plantings"]}
    assert "Makhana" in by_crop
    assert by_crop["Makhana"]["isCustom"] is True
    assert by_crop["Mango"]["variety"] == "Dasheri"
    assert by_crop["Onion"]["notes"] == "Red Nashik"
    assert body["fields"][0]["highestRiskLabel"] == "Unsupported"

    # Checker must skip unsupported/custom crops instead of sending fabricated frost alerts
    summary = run_check(
        store=store,
        weather_fetcher=lambda lat, lng, **kw: frost_payload,
        use_sample_data=False,
    )
    assert summary["plantingsChecked"] == 3
    assert summary["alertsSent"] == 0
    assert summary["skipped"] == 3

    # Editing field preserves all saved crops and allows adding same crop in another season
    existing = body["fields"][0]["crops"]
    upd = handle_request(
        _event("PUT", f"/fields/{fid}/with-crops", {
            "name": "Orchard & Pond Plot",
            "crops": [
                {
                    "plantingId": existing[0]["plantingId"],
                    "crop": "mango",
                    "stage": "fruit_dev",
                    "season": "Perennial / Year-round",
                    "variety": "Dasheri",
                    "status": "active",
                },
                {
                    "plantingId": existing[1]["plantingId"],
                    "crop": "onion",
                    "stage": "vegetative",
                    "season": "Rabi — Winter",
                    "status": "active",
                },
                {
                    "plantingId": existing[2]["plantingId"],
                    "crop": "custom",
                    "isCustom": True,
                    "customCropName": "Makhana",
                    "stage": "not_sure",
                    "season": "Other",
                    "status": "active",
                },
                {
                    "crop": "onion",
                    "stage": "seedling",
                    "season": "Kharif — Monsoon",
                    "status": "planned",
                },
            ],
        }, token=tok),
        store=store,
        use_sample_data=True,
    )
    assert upd["statusCode"] == 200
    assert len(json.loads(upd["body"])["plantings"]) == 4


def test_not_sure_stage_downgrades_high_confidence_and_adds_reason(tmp_path):
    store = LocalJsonStore(path=str(tmp_path / "ns.json"), seed=False)
    tok = _register(store)
    frost_payload = load_fixture("frost_night", FIXTURES_DIR)

    saved = handle_request(
        _event("POST", "/fields-with-crops", {
            "name": "West Field",
            "village": "Phulpur",
            "lat": 25.55,
            "lng": 82.09,
            "crops": [
                {"crop": "potato", "stage": "not_sure", "season": "Rabi — Winter"},
            ],
        }, token=tok),
        store=store,
        use_sample_data=True,
    )
    assert saved["statusCode"] == 201
    assert get_catalogue_crop("potato")["frostSupported"] is True

    risk_resp = handle_request(
        _event("GET", "/my-risk", token=tok),
        store=store,
        weather_fetcher=lambda lat, lng, **kw: frost_payload,
        use_sample_data=False,
    )
    p = json.loads(risk_resp["body"])["plantings"][0]
    assert p["supportedForFrost"] is True
    assert p["confidence"] in ("Low", "Medium")
    assert any("not sure" in r.lower() for r in p["reasons"])


def test_posting_and_updating_single_custom_planting_validates_dates(tmp_path):
    store = LocalJsonStore(path=str(tmp_path / "single.json"), seed=False)
    tok = _register(store)
    fld = json.loads(handle_request(
        _event("POST", "/fields", {"name": "Plot 1", "village": "Phulpur", "lat": 25.55, "lng": 82.09}, token=tok),
        store=store,
        use_sample_data=True,
    )["body"])["field"]

    bad = handle_request(
        _event("POST", "/plantings", {
            "fieldId": fld["fieldId"],
            "crop": "custom",
            "isCustom": True,
            "customCropName": "",
            "season": "Other",
        }, token=tok),
        store=store,
        use_sample_data=True,
    )
    assert bad["statusCode"] == 400

    ok = handle_request(
        _event("POST", "/plantings", {
            "fieldId": fld["fieldId"],
            "crop": "custom",
            "isCustom": True,
            "customCropName": "Stevia",
            "variety": "Local",
            "stage": "not_sure",
            "season": "Perennial / Year-round",
            "sowingDate": "2026-06-01",
            "expectedHarvestDate": "2026-10-01",
        }, token=tok),
        store=store,
        use_sample_data=True,
    )
    assert ok["statusCode"] == 201
    pid = json.loads(ok["body"])["planting"]["plantingId"]

    bad_upd = handle_request(
        _event("PUT", f"/plantings/{pid}", {"expectedHarvestDate": "2026-05-01"}, token=tok),
        store=store,
        use_sample_data=True,
    )
    assert bad_upd["statusCode"] == 400


def test_backend_returns_multiple_field_errors_for_inline_mapping(tmp_path):
    store = LocalJsonStore(path=str(tmp_path / "fe.json"), seed=False)

    # Registration returns fieldErrors for all bad fields at once
    reg_bad = handle_request(
        _event("POST", "/auth/register", {
            "fullName": "A",
            "email": "not-an-email",
            "password": "short",
        }),
        store=store,
        use_sample_data=True,
    )
    assert reg_bad["statusCode"] == 400
    rb = json.loads(reg_bad["body"])
    assert set(["fullName", "email", "password"]).issubset(rb["fieldErrors"].keys())

    tok = _register(store, email="inline@example.com")

    # Login wrong password maps to fieldErrors.password
    login_bad = handle_request(
        _event("POST", "/auth/login", {"email": "inline@example.com", "password": "wrong"}),
        store=store,
        use_sample_data=True,
    )
    assert login_bad["statusCode"] == 401
    assert "password" in json.loads(login_bad["body"])["fieldErrors"]

    # Profile short name maps to fieldErrors.fullName
    prof_bad = handle_request(
        _event("PUT", "/me", {"fullName": "X"}, token=tok),
        store=store,
        use_sample_data=True,
    )
    assert prof_bad["statusCode"] == 400
    assert "fullName" in json.loads(prof_bad["body"])["fieldErrors"]

    # Unified field-with-crops collects ALL errors including per-crop keys & manual area
    multi_bad = handle_request(
        _event("POST", "/fields-with-crops", {
            "name": "",
            "village": "",
            "lat": 25.55,
            "lng": 82.09,
            "manualAreaAcres": -5,
            "crops": [
                {
                    "crop": "potato",
                    "stage": "",
                    "season": "",
                    "sowingDate": "2026-11-20",
                    "expectedHarvestDate": "2026-11-01",
                },
            ],
        }, token=tok),
        store=store,
        use_sample_data=True,
    )
    assert multi_bad["statusCode"] == 400
    fe = json.loads(multi_bad["body"])["fieldErrors"]
    assert "name" in fe
    assert "village" in fe
    assert "manualAreaAcres" in fe
    assert "crops.0.stage" in fe
    assert "crops.0.season" in fe
    assert "crops.0.expectedHarvestDate" in fe
    assert "earlier than" in fe["crops.0.expectedHarvestDate"].lower()


def test_register_sns_subscription_uses_real_account_id_not_pending(tmp_path, monkeypatch):
    from unittest.mock import MagicMock

    store = LocalJsonStore(path=str(tmp_path / "sns.json"), seed=False)
    monkeypatch.setenv("ALERTS_TOPIC_ARN", "arn:aws:sns:ap-south-1:123456789012:kisanone-alerts")
    sns_mock = MagicMock()
    sns_mock.subscribe.return_value = {"SubscriptionArn": "pending confirmation"}

    resp = handle_request(
        _event("POST", "/auth/register", {
            "fullName": "SNS Farmer",
            "email": "sns@example.com",
            "password": "SafePassword123",
            "alertPreferences": {"language": "hi", "emailNotifications": True},
        }),
        store=store,
        sns_client=sns_mock,
        use_sample_data=False,
    )
    assert resp["statusCode"] == 201
    acct_id = json.loads(resp["body"])["account"]["accountId"]
    assert sns_mock.subscribe.call_count == 1
    filter_policy = json.loads(sns_mock.subscribe.call_args.kwargs["Attributes"]["FilterPolicy"])
    assert filter_policy == {"farmerId": [acct_id]}
    assert filter_policy != {"farmerId": ["pending"]}


