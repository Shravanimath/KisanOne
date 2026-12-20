"""Integration tests for API Lambda, Checker Lambda, Bedrock wrapper, and stores using mocks."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock

from api.handler import handle_request
from checker.handler import run_check
from core.config import ADVISORY_FOOTER
from core.weather import load_fixture
from shared.bedrock_client import generate_advice
from shared.store import DynamoDBStore, LocalJsonStore, SIMULATION_SK, SYSTEM_PK


FIXTURES_DIR = Path(__file__).resolve().parents[3] / "fixtures"


def _http_event(method: str, path: str, body: dict | None = None, query: dict | None = None) -> dict:
    return {
        "requestContext": {"http": {"method": method, "path": path}},
        "queryStringParameters": query or {},
        "body": json.dumps(body) if body is not None else None,
    }


def test_api_crud_risk_simulate_and_alerts_local_store(tmp_path):
    store = LocalJsonStore(path=str(tmp_path / "state.json"), seed=False)

    # Create farmer
    resp = handle_request(
        _http_event("POST", "/farmers", {
            "village": "Phulpur, Prayagraj",
            "lat": 25.55,
            "lng": 82.09,
            "crop": "potato",
            "stage": "seedling",
            "email": "kisan@example.com",
            "language": "hi",
        }),
        store=store,
        use_sample_data=True,
    )
    assert resp["statusCode"] == 201
    farmer_id = json.loads(resp["body"])["farmer"]["farmerId"]

    # List farmers
    resp = handle_request(_http_event("GET", "/farmers"), store=store, use_sample_data=True)
    assert resp["statusCode"] == 200
    assert len(json.loads(resp["body"])["farmers"]) == 1

    # Validation error
    bad = handle_request(
        _http_event("POST", "/farmers", {"village": "X", "crop": "mango", "stage": "seedling", "email": "a@b.com", "lat": 25, "lng": 82}),
        store=store,
        use_sample_data=True,
    )
    assert bad["statusCode"] == 400

    # Simulate cold wave -> /risk shows SIMULATION + Severe
    sim_resp = handle_request(_http_event("POST", "/simulate-cold-wave", {"active": True}), store=store, use_sample_data=True)
    assert sim_resp["statusCode"] == 200
    assert json.loads(sim_resp["body"])["simulation"] is True

    risk_resp = handle_request(_http_event("GET", "/risk"), store=store, use_sample_data=True)
    risk_data = json.loads(risk_resp["body"])
    assert risk_data["simulation"] is True
    assert risk_data["risks"][0]["label"] == "Severe"
    assert "[सिमुलेशन]" in risk_data["risks"][0]["advice"]

    # Checker publishes alert once, skips duplicate on second run
    run1 = run_check(store=store, use_sample_data=True, clear_simulation_after=False)
    assert run1["alertsSent"] == 1
    assert run1["skipped"] == 0

    run2 = run_check(store=store, use_sample_data=True, clear_simulation_after=True)
    assert run2["alertsSent"] == 0
    assert run2["skipped"] == 1
    assert store.get_simulation_flag() is False

    # GET /alerts returns the sent alert
    alerts_resp = handle_request(_http_event("GET", "/alerts"), store=store, use_sample_data=True)
    alerts = json.loads(alerts_resp["body"])["alerts"]
    assert len(alerts) == 1
    assert alerts[0]["riskLabel"] == "Severe"
    assert alerts[0]["simulation"] is True

    # Delete farmer
    del_resp = handle_request(_http_event("DELETE", f"/farmers/{farmer_id}"), store=store, use_sample_data=True)
    assert del_resp["statusCode"] == 200
    assert store.list_farmers() == []


def test_checker_sns_publish_with_farmer_filter_attribute(tmp_path):
    store = LocalJsonStore(path=str(tmp_path / "state.json"), seed=False)
    farmer = store.create_farmer({
        "farmerId": "f-101",
        "village": "Handia, Prayagraj",
        "lat": 25.38,
        "lng": 82.18,
        "crop": "mustard",
        "stage": "flowering",
        "email": "test@example.com",
        "language": "en",
    })
    frost_payload = load_fixture("frost_night", FIXTURES_DIR)
    sns_mock = MagicMock()
    sns_mock.publish.return_value = {"MessageId": "msg-abc-123"}

    summary = run_check(
        store=store,
        sns_client=sns_mock,
        weather_fetcher=lambda lat, lng, **kw: frost_payload,
        topic_arn="arn:aws:sns:ap-south-1:123456789012:kisanone-alerts",
        use_sample_data=False,
    )
    assert summary["alertsSent"] == 1
    sns_mock.publish.assert_called_once()
    call_kwargs = sns_mock.publish.call_args.kwargs
    assert call_kwargs["MessageAttributes"]["farmerId"]["StringValue"] == farmer["farmerId"]
    assert call_kwargs["MessageAttributes"]["riskLabel"]["StringValue"] == "Severe"


def test_bedrock_client_success_and_fallback():
    facts = {
        "village": "Phulpur",
        "crop": "potato",
        "crop_label_en": "Potato",
        "crop_label_hi": "आलू",
        "stage_label_en": "Seedling",
        "stage_label_hi": "पौध",
        "label": "High",
        "score": 70,
        "peak_hour": "4 AM",
        "estimated_temp_c": 1.2,
        "confidence": "High",
        "language": "hi",
        "allow_list_actions": ["शाम को हल्की सिंचाई करें"],
        "is_simulation": False,
    }

    ok_client = MagicMock()
    ok_client.converse.return_value = {
        "output": {"message": {"content": [{"text": "आज रात आलू में अधिक खतरा है।\n4 AM पर 1.2°C रह सकता है।\nशाम को हल्की सिंचाई करें। (भरोसा: उच्च)"}]}}
    }
    msg, src = generate_advice(facts, model_id="amazon.nova-micro-v1:0", use_sample_data=False, bedrock_client=ok_client)
    assert src == "bedrock"
    assert ADVISORY_FOOTER["hi"] in msg

    failing_client = MagicMock()
    failing_client.converse.side_effect = TimeoutError("Bedrock timed out")
    fb_msg, fb_src = generate_advice(facts, model_id="amazon.nova-micro-v1:0", use_sample_data=False, bedrock_client=failing_client)
    assert fb_src == "template_fallback"
    assert "आलू" in fb_msg
    assert ADVISORY_FOOTER["hi"] in fb_msg


def test_api_aws_mode_subscribes_and_unsubscribes_sns(tmp_path):
    store = LocalJsonStore(path=str(tmp_path / "state.json"), seed=False)
    sns_mock = MagicMock()
    sns_mock.subscribe.return_value = {"SubscriptionArn": "arn:aws:sns:ap-south-1:123:topic:sub-1"}

    import os
    old_arn = os.environ.get("ALERTS_TOPIC_ARN")
    os.environ["ALERTS_TOPIC_ARN"] = "arn:aws:sns:ap-south-1:123:topic"
    try:
        resp = handle_request(
            _http_event("POST", "/farmers", {
                "village": "Soraon",
                "lat": 25.60,
                "lng": 81.86,
                "crop": "wheat",
                "stage": "flowering",
                "email": "wheat@example.com",
                "language": "hi",
            }),
            store=store,
            sns_client=sns_mock,
            use_sample_data=False,
        )
        assert resp["statusCode"] == 201
        farmer_id = json.loads(resp["body"])["farmer"]["farmerId"]
        sns_mock.subscribe.assert_called_once()
        fp = json.loads(sns_mock.subscribe.call_args.kwargs["Attributes"]["FilterPolicy"])
        assert fp == {"farmerId": [farmer_id]}

        handle_request(_http_event("DELETE", f"/farmers/{farmer_id}"), store=store, sns_client=sns_mock, use_sample_data=False)
        sns_mock.unsubscribe.assert_called_once_with(SubscriptionArn="arn:aws:sns:ap-south-1:123:topic:sub-1")
    finally:
        if old_arn is None:
            os.environ.pop("ALERTS_TOPIC_ARN", None)
        else:
            os.environ["ALERTS_TOPIC_ARN"] = old_arn


def test_dynamodb_store_normalizes_decimals_and_hides_system_flag():
    farmers_table = MagicMock()
    alerts_table = MagicMock()
    farmers_table.scan.return_value = {
        "Items": [{"farmerId": "f1", "lat": Decimal("25.55"), "lng": Decimal("82.09"), "village": "Phulpur"}]
    }
    alerts_table.scan.return_value = {
        "Items": [
            {"farmerId": SYSTEM_PK, "date": SIMULATION_SK, "active": True},
            {"farmerId": "f1", "date": "2026-12-19", "score": Decimal("88"), "riskLabel": "Severe", "sentAt": "2026-12-19T12:00:00+00:00"},
        ]
    }
    ddb_resource = MagicMock()
    ddb_resource.Table.side_effect = lambda name: farmers_table if "farmers" in name else alerts_table

    store = DynamoDBStore("farmers-tbl", "alerts-tbl", dynamodb_resource=ddb_resource)
    farmers = store.list_farmers()
    assert isinstance(farmers[0]["lat"], float)
    alerts = store.list_alerts()
    assert len(alerts) == 1
    assert alerts[0]["farmerId"] == "f1"
    assert isinstance(alerts[0]["score"], int)


def test_api_weather_error_graceful_fallback(tmp_path):
    store = LocalJsonStore(path=str(tmp_path / "state.json"), seed=False)
    store.create_farmer({
        "farmerId": "err-1",
        "village": "Jasra",
        "lat": 25.29,
        "lng": 81.77,
        "crop": "vegetables",
        "stage": "seedling",
        "email": "jasra@example.com",
        "language": "en",
    })
    err_payload = load_fixture("api_error", FIXTURES_DIR)
    resp = handle_request(
        _http_event("GET", "/risk"),
        store=store,
        weather_fetcher=lambda lat, lng, **kw: err_payload,
        use_sample_data=False,
    )
    assert resp["statusCode"] == 200
    item = json.loads(resp["body"])["risks"][0]
    assert item["confidence"] == "Low"
    assert item["data_source"] == "error"


def test_seeded_demo_persona_ramesh_and_optional_profile_fields(tmp_path):
    store = LocalJsonStore(path=str(tmp_path / "seeded.json"), seed=True)
    farmers = store.list_farmers()
    ramesh = next(f for f in farmers if f["farmerId"] == "demo-ramesh")
    assert ramesh["farmerName"] == "Ramesh Kumar"
    assert ramesh["farmSize"] == "2 bigha"
    assert ramesh["isDemo"] is True
    assert ramesh["lat"] == 25.55
    assert ramesh["lng"] == 82.09

    resp = handle_request(_http_event("GET", "/risk"), store=store, use_sample_data=True)
    risks = json.loads(resp["body"])["risks"]
    ramesh_risk = next(r for r in risks if r["farmerId"] == "demo-ramesh")
    assert ramesh_risk["farmerName"] == "Ramesh Kumar"
    assert ramesh_risk["farmSize"] == "2 bigha"
    assert ramesh_risk["isDemo"] is True
    assert "खतरा:" in ramesh_risk["advice"]
    assert "कब:" in ramesh_risk["advice"]
    assert "क्या करें:" in ramesh_risk["advice"]
