"""Tests for the KisanOne SNS email notification workflow, retries, deduplication,
failure isolation, email content, and CheckerFunction IAM permissions.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

from api.handler import handle_request
from checker.handler import _format_alert_email_body, publish_sns_alert, run_check
from shared.store import LocalJsonStore


HOURS = [
    "2026-12-20T20:00", "2026-12-20T21:00", "2026-12-20T22:00", "2026-12-20T23:00",
    "2026-12-21T00:00", "2026-12-21T01:00", "2026-12-21T02:00", "2026-12-21T03:00",
    "2026-12-21T04:00", "2026-12-21T05:00", "2026-12-21T06:00", "2026-12-21T07:00",
    "2026-12-21T08:00",
]


def _wx(temps: list[float]) -> dict:
    return {
        "timezone": "Asia/Kolkata",
        "hourly": {
            "time": HOURS,
            "temperature_2m": temps,
            "cloud_cover": [5] * 13,
            "wind_speed_10m": [2.0] * 13,
            "relative_humidity_2m": [60] * 13,
            "dew_point_2m": [-1.0] * 13,
        },
    }


def _event(method: str, path: str, body: dict | None = None, token: str | None = None) -> dict:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return {
        "requestContext": {"http": {"method": method, "path": path}},
        "headers": headers,
        "queryStringParameters": {},
        "body": json.dumps(body) if body is not None else None,
    }


def _seed_account_and_field(store: LocalJsonStore, email: str, email_on: bool = True) -> str:
    reg = handle_request(
        _event("POST", "/auth/register", {
            "fullName": "Test Farmer",
            "email": email,
            "password": "SafePassword123",
            "preferredLanguage": "en",
            "alertPreferences": {"language": "en", "emailNotifications": email_on, "eveningWarning": True, "voicePlayback": True},
        }),
        store=store,
        use_sample_data=True,
    )
    body = json.loads(reg["body"])
    tok = body["token"]
    aid = body["account"]["accountId"]
    handle_request(
        _event("POST", "/fields-with-crops", {
            "name": "North Orchard",
            "state": "Uttarakhand",
            "district": "Nainital",
            "village": "Mukteshwar",
            "lat": 29.4722,
            "lng": 79.6479,
            "crops": [{"crop": "tomato", "stage": "flowering", "season": "Rabi — Winter"}],
        }, token=tok),
        store=store,
        use_sample_data=False,
    )
    return aid


def test_email_body_contains_all_required_fields_and_simulation_tag():
    body = _format_alert_email_body(
        {
            "language": "en",
            "fieldName": "North Orchard",
            "locality": "Mukteshwar, Nainital",
            "crop_label_en": "Tomato",
            "label": "High",
            "min_estimated_leaf_temp_c": 1.8,
            "min_air_temp_c": 4.9,
            "peak_hour": "6 AM",
            "advice": "Cover nurseries overnight with plastic/jute sheets.",
            "simulation": True,
        },
        escalated=True,
        audio_url=None,
        yes_url=None,
        no_url=None,
    )
    assert "[SIMULATION" in body
    assert "Forecast updated, risk increased!" in body
    assert "North Orchard" in body
    assert "Mukteshwar, Nainital" in body
    assert "Tomato" in body
    assert "High" in body
    assert "1.8°C" in body
    assert "4.9°C" in body
    assert "6 AM" in body
    assert "Cover nurseries overnight" in body


def test_sns_publish_retries_transient_error_then_succeeds():
    sns = MagicMock()
    sns.publish.side_effect = [RuntimeError("Transient SNS 503"), {"MessageId": "msg-ok-123"}]
    msg_id = publish_sns_alert(
        topic_arn="arn:aws:sns:ap-south-1:123456789012:alerts",
        farmer={"farmerId": "acct-1"},
        result={"label": "High", "locality": "Mukteshwar, Nainital", "simulation": False},
        email_body="Alert text",
        sns_client=sns,
        max_retries=2,
    )
    assert msg_id == "msg-ok-123"
    assert sns.publish.call_count == 2


def test_checker_sends_once_deduplicates_escalates_and_handles_opt_out_and_failures(tmp_path):
    store = LocalJsonStore(path=str(tmp_path / "mail.json"), seed=False)
    aid_on = _seed_account_and_field(store, "optin@example.com", email_on=True)
    aid_off = _seed_account_and_field(store, "optout@example.com", email_on=False)

    sns = MagicMock()
    sns.publish.return_value = {"MessageId": "sns-msg-1"}
    high_wx = _wx([7.6, 7.2, 6.9, 6.7, 6.5, 6.5, 6.6, 6.7, 6.8, 7.0, 7.2, 7.6, 8.5])
    severe_wx = _wx([2.0, 1.5, 1.0, 0.5, 0.2, 0.0, -0.4, -0.8, -1.0, -0.6, 0.0, 1.0, 2.5])
    arn = "arn:aws:sns:ap-south-1:123456789012:kisanone-alerts"

    # 1. First run: opted-in gets email, opted-out does NOT
    s1 = run_check(store=store, sns_client=sns, weather_fetcher=lambda *a, **kw: high_wx, topic_arn=arn, use_sample_data=False)
    assert s1["alertsSent"] == 2
    assert s1["emailsSent"] == 1
    assert s1["emailFailures"] == 0
    assert sns.publish.call_count == 1
    pub_kwargs = sns.publish.call_args.kwargs
    assert pub_kwargs["MessageAttributes"]["farmerId"]["StringValue"] == aid_on
    assert "North Orchard" in pub_kwargs["Message"]
    assert "Tomato" in pub_kwargs["Message"]

    alerts_on = store.list_alerts_for_account(aid_on)
    alerts_off = store.list_alerts_for_account(aid_off)
    assert alerts_on[0]["emailStatus"] == "sent"
    assert alerts_off[0]["emailStatus"] == "skipped_opted_out"

    # 2. Duplicate run at same risk level -> ZERO additional emails
    s2 = run_check(store=store, sns_client=sns, weather_fetcher=lambda *a, **kw: high_wx, topic_arn=arn, use_sample_data=False)
    assert s2["emailsSent"] == 0
    assert sns.publish.call_count == 1

    # 3. Escalation (High -> Severe) -> sends 1 escalated email
    s3 = run_check(store=store, sns_client=sns, weather_fetcher=lambda *a, **kw: severe_wx, topic_arn=arn, use_sample_data=False)
    assert s3["escalated"] == 2
    assert s3["emailsSent"] == 1
    assert sns.publish.call_count == 2
    assert "Forecast updated, risk increased!" in sns.publish.call_args.kwargs["Message"]

    # 4. No topic ARN (localhost) -> does not crash, records skipped_no_topic
    store_local = LocalJsonStore(path=str(tmp_path / "local.json"), seed=False)
    aid_loc = _seed_account_and_field(store_local, "loc@example.com", email_on=True)
    sl = run_check(store=store_local, sns_client=sns, weather_fetcher=lambda *a, **kw: high_wx, topic_arn="", use_sample_data=False)
    assert sl["emailsSent"] == 0
    assert store_local.list_alerts_for_account(aid_loc)[0]["emailStatus"] == "skipped_no_topic"

    # 5. Permanent SNS error -> does not crash checker, records emailStatus='failed'
    store_fail = LocalJsonStore(path=str(tmp_path / "fail.json"), seed=False)
    aid_fail = _seed_account_and_field(store_fail, "fail@example.com", email_on=True)
    sns_fail = MagicMock()
    sns_fail.publish.side_effect = RuntimeError("AccessDeniedException")
    sf = run_check(store=store_fail, sns_client=sns_fail, weather_fetcher=lambda *a, **kw: high_wx, topic_arn=arn, use_sample_data=False)
    assert sf["emailsSent"] == 0
    assert sf["emailFailures"] == 1
    assert store_fail.list_alerts_for_account(aid_fail)[0]["emailStatus"] == "failed"


def test_template_grants_checker_dynamodb_getitem_for_accounts_and_fields():
    tpl = (Path(__file__).resolve().parents[3] / "template.yaml").read_text(encoding="utf-8")
    idx = tpl.index("Sid: ReadFarmers")
    block = tpl[idx:idx + 220]
    assert "dynamodb:Scan" in block
    assert "dynamodb:GetItem" in block
