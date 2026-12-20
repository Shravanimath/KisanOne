"""Tests for alert de-duplication rules."""

from core.dedup import should_send_alert


def test_low_risk_never_alerts():
    send, reason = should_send_alert("Low", existing_alert=None)
    assert send is False
    assert reason == "below_threshold"


def test_first_watch_alert_sends():
    send, reason = should_send_alert("Watch", existing_alert=None)
    assert send is True
    assert reason == "new_alert"


def test_duplicate_same_label_is_skipped():
    existing = {"farmerId": "f1", "date": "2026-12-19", "riskLabel": "Watch"}
    send, reason = should_send_alert("Watch", existing_alert=existing)
    assert send is False
    assert reason == "duplicate_or_not_worse"


def test_downgraded_label_is_skipped():
    existing = {"farmerId": "f1", "date": "2026-12-19", "riskLabel": "High"}
    send, reason = should_send_alert("Watch", existing_alert=existing)
    assert send is False
    assert reason == "duplicate_or_not_worse"


def test_escalated_label_resends():
    existing_watch = {"farmerId": "f1", "date": "2026-12-19", "riskLabel": "Watch"}
    send, reason = should_send_alert("High", existing_alert=existing_watch)
    assert send is True
    assert reason == "escalated"

    existing_high = {"farmerId": "f1", "date": "2026-12-19", "riskLabel": "High"}
    send, reason = should_send_alert("Severe", existing_alert=existing_high)
    assert send is True
    assert reason == "escalated"


def test_invalid_label_rejected():
    send, reason = should_send_alert("Extreme", existing_alert=None)
    assert send is False
    assert reason == "invalid_label"
