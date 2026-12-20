"""Pure-Python authentication helpers (NO AWS imports, stdlib only).

Uses salted PBKDF2-HMAC-SHA256 for password hashing and SHA-256 hashing for
opaque session tokens stored server-side. Never stores plaintext passwords or
raw session tokens.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from typing import Optional, Tuple


PBKDF2_ITERATIONS = 210_000
PBKDF2_ALGO = "pbkdf2_sha256"
SESSION_TTL_SECONDS = 14 * 24 * 3600  # 14 days
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def validate_email(email: str) -> bool:
    norm = normalize_email(email)
    return bool(norm and len(norm) <= 254 and EMAIL_RE.match(norm))


def validate_password(password: str) -> Tuple[bool, str]:
    pw = password or ""
    if len(pw) < 8:
        return False, "Password must be at least 8 characters long."
    if len(pw) > 128:
        return False, "Password is too long."
    return True, ""


def hash_password(password: str) -> str:
    """Hash a password with a random 16-byte salt using PBKDF2-HMAC-SHA256."""
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"{PBKDF2_ALGO}${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored PBKDF2 hash in constant time."""
    if not password or not stored_hash:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 4 or parts[0] != PBKDF2_ALGO:
        return False
    try:
        iterations = int(parts[1])
        salt = bytes.fromhex(parts[2])
        expected = bytes.fromhex(parts[3])
    except ValueError:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


def email_lookup_key(email: str) -> str:
    """Stable lookup key derived from normalized email without exposing email in keys."""
    digest = hashlib.sha256(normalize_email(email).encode("utf-8")).hexdigest()[:32]
    return f"email_{digest}"


def generate_session_token() -> str:
    return secrets.token_urlsafe(32)


def hash_session_token(token: str) -> str:
    digest = hashlib.sha256((token or "").encode("utf-8")).hexdigest()
    return f"sess_{digest[:40]}"


def make_session_expiry(now_epoch: Optional[int] = None, ttl_seconds: int = SESSION_TTL_SECONDS) -> int:
    base = int(time.time()) if now_epoch is None else int(now_epoch)
    return base + int(ttl_seconds)
