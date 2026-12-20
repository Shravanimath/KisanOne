"""Tests for Polly voice alerts, re-check escalation/dedup, and feedback token loop."""

from __future__ import annotations

import io
import json
import time
from pathlib import Path
from unittest.mock import MagicMock

from api.handler import handle_request
from checker.handler import run_check
from core.feedback import (
    build_feedback_links,
    generate_feedback_token,
    make_token_expiry,
    summarize_feedback,
    validate_feedback_submission,
)
from core.weather import load_fixture
from shared.polly_client import synthesize_voice_alert
from shared.store import LocalJsonStore


FIXTURES_DIR = Path(__file__).resolve().parents[3] / "fixtures"


def _http_event(method: str, path: str, query: dict | None = None, headers: dict | None = None) -> dict:
    return {
        "requestContext": {"http": {"method": method, "path": path}},
        "queryStringParameters": query or {},
        "headers": headers or {},
        "body": None,
    }


def _make_hourly_payload(temps: list[float], clouds: float = 0.0, wind: float = 2.0) -> dict:
    times = [
        "2026-12-19T20:00", "2026-12-19T21:00", "2026-12-19T22:00", "2026-12-19T23:00",
        "2026-12-20T00:00", "2026-12-20T01:00", "2026-12-20T02:00", "2026-12-20T03:00",
        "2026-12-20T04:00", "2026-12-20T05:00", "2026-12-20T06:00", "2026-12-20T07:00",
        "2026-12-20T08:00",
    ]
    return {
        "timezone": "Asia/Kolkata",
        "utc_offset_seconds": 19800,
        "hourly": {
            "time": times,
            "temperature_2m": temps,
            "cloud_cover": [clouds] * 13,
            "wind_speed_10m": [wind] * 13,
            "relative_humidity_2m": [65] * 13,
            "dew_point_2m": [0.0] * 13,
        },
    }


def test_feedback_token_validation_and_summary():
    tok = generate_feedback_token()
    assert len(tok) >= 24

    now = int(time.time())
    valid_rec = {
        "token": tok,
        "farmerId": "f1",
        "date": "2026-12-19",
        "used": False,
        "expiresAt": make_token_expiry(now_epoch=now, ttl_seconds=3600),
    }

    assert validate_feedback_submission(valid_rec, "yes", now_epoch=now) == (True, "ok")
    assert validate_feedback_submission(valid_rec, "maybe", now_epoch=now) == (False, "invalid_answer")
    assert validate_feedback_submission(None, "yes", now_epoch=now) == (False, "token_not_found")
    assert validate_feedback_submission(dict(valid_rec, expiresAt=now - 5), "yes", now_epoch=now) == (False, "token_expired")
    assert validate_feedback_submission(dict(valid_rec, used=True), "no", now_epoch=now) == (False, "token_already_used")

    yes_url, no_url = build_feedback_links("https://example.com/", tok)
    assert f"token={tok}" in yes_url and "answer=yes" in yes_url
    assert f"token={tok}" in no_url and "answer=no" in no_url

    summary = summarize_feedback([
        {"answer": "yes", "isDemo": True},
        {"answer": "no", "isDemo": True},
        {"answer": "yes", "isDemo": False},
    ])
    assert summary == {"total": 3, "yes": 2, "no": 1, "frostConfirmedPct": 67, "demoCount": 2, "realCount": 1}


def test_polly_success_fallback_and_graceful_skip():
    polly_ok = MagicMock()
    polly_ok.synthesize_speech.return_value = {"AudioStream": io.BytesIO(b"ID3mp3data")}
    s3_ok = MagicMock()
    s3_ok.generate_presigned_url.return_value = "https://s3.example/presigned.mp3"

    key, url, status = synthesize_voice_alert(
        text="खतरा: आलू में पाला।",
        farmer_id="f1",
        alert_date="2026-12-19",
        language="hi",
        bucket_name="my-voice-bucket",
        polly_client=polly_ok,
        s3_client=s3_ok,
        use_sample_data=False,
    )
    assert key and key.startswith("alerts/f1/2026-12-19_")
    assert url == "https://s3.example/presigned.mp3"
    assert status == "polly:Kajal:neural"
    s3_ok.put_object.assert_called_once()
    assert polly_ok.synthesize_speech.call_args.kwargs["Engine"] == "neural"
    assert polly_ok.synthesize_speech.call_args.kwargs["LanguageCode"] == "hi-IN"

    # Neural fails -> falls back to Aditi/standard
    polly_fb = MagicMock()
    polly_fb.synthesize_speech.side_effect = [
        RuntimeError("neural unavailable"),
        {"AudioStream": io.BytesIO(b"ID3fallback")},
    ]
    _, url2, status2 = synthesize_voice_alert(
        text="नमस्ते",
        farmer_id="f1",
        alert_date="2026-12-19",
        bucket_name="my-voice-bucket",
        polly_client=polly_fb,
        s3_client=s3_ok,
        use_sample_data=False,
    )
    assert url2 == "https://s3.example/presigned.mp3"
    assert status2 == "polly:Aditi:standard"

    # Both fail -> skips audio gracefully
    polly_dead = MagicMock()
    polly_dead.synthesize_speech.side_effect = RuntimeError("polly down")
    key3, url3, status3 = synthesize_voice_alert(
        text="नमस्ते",
        farmer_id="f1",
        alert_date="2026-12-19",
        bucket_name="my-voice-bucket",
        polly_client=polly_dead,
        s3_client=s3_ok,
        use_sample_data=False,
    )
    assert key3 is None and url3 is None and status3 == "polly_failed"


def test_polly_subscription_required_and_disabled_skip_cleanly(monkeypatch):
    class FakeSubError(Exception):
        def __init__(self):
            super().__init__("An error occurred (SubscriptionRequiredException)")
            self.response = {"Error": {"Code": "SubscriptionRequiredException"}}

    polly_sub = MagicMock()
    polly_sub.synthesize_speech.side_effect = FakeSubError()
    s3_mock = MagicMock()

    key, url, status = synthesize_voice_alert(
        text="खतरा: आलू में पाला।",
        farmer_id="f1",
        alert_date="2026-12-19",
        language="hi",
        bucket_name="my-voice-bucket",
        polly_client=polly_sub,
        s3_client=s3_mock,
        use_sample_data=False,
        polly_enabled=True,
    )
    assert key is None and url is None
    assert status == "polly_subscription_required"
    # Must NOT waste a retry on Aditi/standard when account lacks Polly subscription
    assert polly_sub.synthesize_speech.call_count == 1
    s3_mock.put_object.assert_not_called()

    # POLLY_ENABLED=false skips Polly completely
    monkeypatch.setenv("POLLY_ENABLED", "false")
    polly_unused = MagicMock()
    key2, url2, status2 = synthesize_voice_alert(
        text="नमस्ते",
        farmer_id="f1",
        alert_date="2026-12-19",
        bucket_name="my-voice-bucket",
        polly_client=polly_unused,
        s3_client=s3_mock,
        use_sample_data=False,
    )
    assert key2 is None and url2 is None
    assert status2 == "polly_disabled_browser_tts"
    polly_unused.synthesize_speech.assert_not_called()


def test_recheck_dedup_escalation_email_links_and_feedback_api(tmp_path, monkeypatch):
    monkeypatch.setenv("VOICE_BUCKET", "voice-bkt")
    store = LocalJsonStore(path=str(tmp_path / "state.json"), seed=False)
    store.create_farmer({
        "farmerId": "f-recheck",
        "village": "Phulpur, Prayagraj",
        "lat": 25.55,
        "lng": 82.09,
        "crop": "potato",
        "stage": "seedling",  # watch=4.0, damage=1.0
        "email": "ramesh@example.com",
        "language": "hi",
    })

    polly_mock = MagicMock()
    polly_mock.synthesize_speech.return_value = {"AudioStream": io.BytesIO(b"mp3")}
    s3_mock = MagicMock()
    s3_mock.generate_presigned_url.return_value = "https://s3.example/alert.mp3"
    sns_mock = MagicMock()
    sns_mock.publish.return_value = {"MessageId": "m-1"}

    # Air temp ~6.8 with clear/calm cooling ~3.6 -> leaf ~3.2°C (Watch for potato seedling)
    watch_payload = _make_hourly_payload([6.8] * 13, clouds=0.0, wind=2.0)
    # Severe frost night fixture -> leaf ~-0.7°C (Severe)
    severe_payload = load_fixture("frost_night", FIXTURES_DIR)

    # 1) 17:30 IST run -> Watch alert sent with Polly link & Yes/No feedback links
    r1 = run_check(
        store=store,
        sns_client=sns_mock,
        polly_client=polly_mock,
        s3_client=s3_mock,
        weather_fetcher=lambda lat, lng, **kw: watch_payload,
        topic_arn="arn:aws:sns:ap-south-1:123:topic",
        public_api_base_url="https://api.example.com",
        voice_bucket="voice-bkt",
        use_sample_data=False,
        mode="evening_alert",
    )
    assert r1["alertsSent"] == 1
    assert r1["escalated"] == 0
    body1 = sns_mock.publish.call_args.kwargs["Message"]
    assert "सुनें / Listen" in body1
    assert "https://s3.example/alert.mp3" in body1
    assert "https://api.example.com/feedback?" in body1
    assert "answer=yes" in body1 and "answer=no" in body1
    assert store.get_last_checked_at() is not None

    # 2) 22:00 IST re-check with SAME Watch risk -> skipped (de-duplication)
    r2 = run_check(
        store=store,
        sns_client=sns_mock,
        polly_client=polly_mock,
        s3_client=s3_mock,
        weather_fetcher=lambda lat, lng, **kw: watch_payload,
        topic_arn="arn:aws:sns:ap-south-1:123:topic",
        public_api_base_url="https://api.example.com",
        voice_bucket="voice-bkt",
        use_sample_data=False,
        mode="recheck_2200",
    )
    assert r2["alertsSent"] == 0
    assert r2["skipped"] == 1
    assert sns_mock.publish.call_count == 1

    # 3) 02:00 IST re-check when forecast worsens -> escalated!
    r3 = run_check(
        store=store,
        sns_client=sns_mock,
        polly_client=polly_mock,
        s3_client=s3_mock,
        weather_fetcher=lambda lat, lng, **kw: severe_payload,
        topic_arn="arn:aws:sns:ap-south-1:123:topic",
        public_api_base_url="https://api.example.com",
        voice_bucket="voice-bkt",
        use_sample_data=False,
        mode="recheck_0200",
    )
    assert r3["alertsSent"] == 1
    assert r3["escalated"] == 1
    assert sns_mock.publish.call_count == 2
    esc_kwargs = sns_mock.publish.call_args.kwargs
    assert "Risk Increased" in esc_kwargs["Subject"]
    assert "खतरा बढ़ा" in esc_kwargs["Message"]

    # 4) GET /feedback with stored token works once, blocks replay (409)
    latest_alert = store.list_alerts()[0]
    token = latest_alert["feedbackToken"]

    bad_ans = handle_request(
        _http_event("GET", "/feedback", query={"token": token, "answer": "unsure", "format": "json"}),
        store=store, use_sample_data=False,
    )
    assert bad_ans["statusCode"] == 400

    ok_fb = handle_request(
        _http_event("GET", "/feedback", query={"token": token, "answer": "yes", "format": "json"}),
        store=store, use_sample_data=False,
    )
    assert ok_fb["statusCode"] == 200
    assert json.loads(ok_fb["body"])["feedback"]["answer"] == "yes"

    replay = handle_request(
        _http_event("GET", "/feedback", query={"token": token, "answer": "no", "format": "json"}),
        store=store, use_sample_data=False,
    )
    assert replay["statusCode"] == 409

    # 5) GET /feedback-summary reports the recorded answer
    sum_resp = handle_request(_http_event("GET", "/feedback-summary"), store=store, use_sample_data=False)
    sum_data = json.loads(sum_resp["body"])
    assert sum_data["summary"]["yes"] == 1
    assert sum_data["summary"]["total"] == 1

    # 6) GET /risk returns lastCheckedAt and presigned audioUrl
    risk_resp = handle_request(
        _http_event("GET", "/risk"),
        store=store,
        s3_client=s3_mock,
        weather_fetcher=lambda lat, lng, **kw: severe_payload,
        use_sample_data=False,
    )
    risk_data = json.loads(risk_resp["body"])
    assert risk_data["lastCheckedAt"] == r3["lastCheckedAt"]
    assert risk_data["risks"][0]["audioUrl"] == "https://s3.example/alert.mp3"
