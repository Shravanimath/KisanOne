"""Pure-Python feedback token & summary helpers (NO AWS imports)."""

from __future__ import annotations

import secrets
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode


VALID_ANSWERS = ("yes", "no")
DEFAULT_TOKEN_TTL_SECONDS = 7 * 24 * 3600  # 7 days


def generate_feedback_token() -> str:
    """Create a cryptographically random URL-safe per-alert feedback token."""
    return secrets.token_urlsafe(24)


def make_token_expiry(now_epoch: Optional[int] = None, ttl_seconds: int = DEFAULT_TOKEN_TTL_SECONDS) -> int:
    base = int(time.time()) if now_epoch is None else int(now_epoch)
    return base + int(ttl_seconds)


def normalize_answer(raw: Optional[str]) -> Optional[str]:
    val = (raw or "").strip().lower()
    if val in VALID_ANSWERS:
        return val
    return None


def validate_feedback_submission(
    token_record: Optional[Dict[str, Any]],
    raw_answer: Optional[str],
    now_epoch: Optional[int] = None,
) -> Tuple[bool, str]:
    """Validate a farmer's feedback link click against stored token record.

    Returns (is_valid, code). Codes: 'ok', 'invalid_answer', 'token_not_found',
    'token_expired', 'token_already_used'.
    """
    answer = normalize_answer(raw_answer)
    if answer is None:
        return False, "invalid_answer"

    if not token_record or not token_record.get("farmerId") or not token_record.get("date"):
        return False, "token_not_found"

    now = int(time.time()) if now_epoch is None else int(now_epoch)
    expires_at = token_record.get("expiresAt")
    if expires_at is not None and int(expires_at) < now:
        return False, "token_expired"

    if token_record.get("used"):
        return False, "token_already_used"

    return True, "ok"


def build_feedback_links(api_base_url: str, token: str) -> Tuple[str, str]:
    """Build Yes/No GET /feedback URLs for inclusion in an alert email."""
    base = (api_base_url or "").rstrip("/")
    yes_q = urlencode({"token": token, "answer": "yes"})
    no_q = urlencode({"token": token, "answer": "no"})
    return f"{base}/feedback?{yes_q}", f"{base}/feedback?{no_q}"


def summarize_feedback(reports: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregate farmer ground-truth frost reports for the Village view."""
    yes_count = 0
    no_count = 0
    demo_count = 0
    real_count = 0

    for item in reports:
        ans = normalize_answer(item.get("answer"))
        if ans == "yes":
            yes_count += 1
        elif ans == "no":
            no_count += 1
        if item.get("isDemo"):
            demo_count += 1
        else:
            real_count += 1

    total = yes_count + no_count
    pct = int(round((yes_count / total) * 100)) if total else 0
    return {
        "total": total,
        "yes": yes_count,
        "no": no_count,
        "frostConfirmedPct": pct,
        "demoCount": demo_count,
        "realCount": real_count,
    }
