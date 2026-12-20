"""Amazon Polly Hindi voice alert synthesis + private S3 upload + presigned URLs.

Verified AWS documentation details (live describe-voices requires AWS CLI login):
- LanguageCode: 'hi-IN' (Hindi India)
- VoiceId: 'Kajal' (Neural bilingual Hindi/Indian-English voice available in ap-south-1)
- Fallback VoiceId: 'Aditi' (Standard engine)
- OutputFormat: 'mp3'
- Private S3 bucket with PublicAccessBlock + 3-day lifecycle expiration rule.

If Polly or S3 fails or is disabled (USE_SAMPLE_DATA=true), degrades gracefully
without blocking text/email frost alerts.
"""

from __future__ import annotations

import logging
import os
import uuid
from typing import Any, Optional, Tuple


logger = logging.getLogger(__name__)

DEFAULT_POLLY_VOICE = "Kajal"
DEFAULT_POLLY_ENGINE = "neural"
FALLBACK_POLLY_VOICE = "Aditi"
FALLBACK_POLLY_ENGINE = "standard"
DEFAULT_PRESIGN_EXPIRES_S = 24 * 3600  # 24 hours


def _build_clients(region: Optional[str] = None) -> Tuple[Any, Any]:
    import boto3
    from botocore.config import Config

    aws_region = region or os.environ.get("AWS_REGION", "ap-south-1")
    cfg = Config(connect_timeout=4.0, read_timeout=6.0, retries={"max_attempts": 1})
    return boto3.client("polly", region_name=aws_region, config=cfg), boto3.client("s3", region_name=aws_region, config=cfg)


def _synthesize_mp3(polly_client: Any, text: str, language: str, voice_id: str, engine: str) -> bytes:
    lang_code = "en-IN" if str(language).lower().startswith("en") else "hi-IN"
    resp = polly_client.synthesize_speech(
        Text=text[:2900],  # Polly plain-text limit safety margin
        OutputFormat="mp3",
        VoiceId=voice_id,
        Engine=engine,
        LanguageCode=lang_code,
    )
    stream = resp.get("AudioStream")
    if stream is None:
        raise RuntimeError("Polly returned no AudioStream.")
    return stream.read()


def create_presigned_audio_url(
    s3_key: Optional[str],
    bucket_name: Optional[str] = None,
    expires_s: int = DEFAULT_PRESIGN_EXPIRES_S,
    s3_client: Any = None,
    use_sample_data: Optional[bool] = None,
) -> Optional[str]:
    """Generate a temporary presigned GET URL for an already-uploaded MP3 object."""
    if not s3_key:
        return None
    sample_mode = (
        use_sample_data
        if use_sample_data is not None
        else os.environ.get("USE_SAMPLE_DATA", "false").strip().lower() in ("1", "true", "yes")
    )
    bucket = (bucket_name if bucket_name is not None else os.environ.get("VOICE_BUCKET", "")).strip()
    if (sample_mode and s3_client is None) or not bucket:
        return None
    try:
        client = s3_client
        if client is None:
            import boto3
            client = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "ap-south-1"))
        return client.generate_presigned_url(
            "get_object",
            Params={"Bucket": bucket, "Key": s3_key},
            ExpiresIn=expires_s,
        )
    except Exception as exc:
        logger.warning("Failed to presign S3 audio key %s: %s", s3_key, exc)
        return None


def _is_subscription_required(exc: Exception) -> bool:
    """Detect AWS Polly SubscriptionRequiredException without hard-requiring botocore."""
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        code = str(response.get("Error", {}).get("Code", ""))
        if code == "SubscriptionRequiredException":
            return True
    return "SubscriptionRequiredException" in str(exc) or "SubscriptionRequired" in type(exc).__name__


def _polly_enabled_flag() -> bool:
    return os.environ.get("POLLY_ENABLED", "true").strip().lower() not in ("0", "false", "no")


def synthesize_voice_alert(
    text: str,
    farmer_id: str,
    alert_date: str,
    language: str = "hi",
    bucket_name: Optional[str] = None,
    voice_id: Optional[str] = None,
    engine: Optional[str] = None,
    expires_s: int = DEFAULT_PRESIGN_EXPIRES_S,
    polly_client: Any = None,
    s3_client: Any = None,
    use_sample_data: Optional[bool] = None,
    polly_enabled: Optional[bool] = None,
) -> Tuple[Optional[str], Optional[str], str]:
    """Synthesize Hindi/English MP3 via Polly, upload to private S3, return presigned URL.

    Returns (s3_key, presigned_url, status). Automatically falls back (returning
    no S3 URL) when Polly is disabled, in sample mode, or returns
    SubscriptionRequiredException so the frontend uses the free Web Speech API.
    """
    enabled = _polly_enabled_flag() if polly_enabled is None else bool(polly_enabled)
    if not enabled:
        return None, None, "polly_disabled_browser_tts"

    sample_mode = (
        use_sample_data
        if use_sample_data is not None
        else os.environ.get("USE_SAMPLE_DATA", "false").strip().lower() in ("1", "true", "yes")
    )
    bucket = (bucket_name if bucket_name is not None else os.environ.get("VOICE_BUCKET", "")).strip()
    clean_text = (text or "").strip()
    if not clean_text:
        return None, None, "empty_text"

    if (sample_mode and polly_client is None) or not bucket:
        return None, None, "skipped_sample_or_unconfigured"

    primary_voice = (voice_id or os.environ.get("POLLY_VOICE_ID", DEFAULT_POLLY_VOICE)).strip()
    primary_engine = (engine or os.environ.get("POLLY_ENGINE", DEFAULT_POLLY_ENGINE)).strip()

    try:
        if polly_client is None or s3_client is None:
            p_def, s_def = _build_clients()
            polly = polly_client or p_def
            s3 = s3_client or s_def
        else:
            polly = polly_client
            s3 = s3_client

        used_voice = primary_voice
        used_engine = primary_engine
        try:
            audio_bytes = _synthesize_mp3(polly, clean_text, language, primary_voice, primary_engine)
        except Exception as first_exc:
            if _is_subscription_required(first_exc):
                logger.info(
                    "Polly returned SubscriptionRequiredException for %s; skipping Polly (browser Web Speech API fallback).",
                    farmer_id,
                )
                return None, None, "polly_subscription_required"
            if primary_engine == FALLBACK_POLLY_ENGINE and primary_voice == FALLBACK_POLLY_VOICE:
                raise
            logger.warning("Polly %s/%s failed (%s); trying fallback %s/%s.",
                           primary_voice, primary_engine, first_exc, FALLBACK_POLLY_VOICE, FALLBACK_POLLY_ENGINE)
            used_voice = FALLBACK_POLLY_VOICE
            used_engine = FALLBACK_POLLY_ENGINE
            try:
                audio_bytes = _synthesize_mp3(polly, clean_text, language, used_voice, used_engine)
            except Exception as second_exc:
                if _is_subscription_required(second_exc):
                    logger.info(
                        "Polly fallback returned SubscriptionRequiredException for %s; skipping Polly.",
                        farmer_id,
                    )
                    return None, None, "polly_subscription_required"
                raise

        safe_date = alert_date.replace("#", "_")
        s3_key = f"alerts/{farmer_id}/{safe_date}_{uuid.uuid4().hex[:8]}.mp3"
        s3.put_object(
            Bucket=bucket,
            Key=s3_key,
            Body=audio_bytes,
            ContentType="audio/mpeg",
        )
        url = create_presigned_audio_url(s3_key, bucket_name=bucket, expires_s=expires_s, s3_client=s3, use_sample_data=False)
        return s3_key, url, f"polly:{used_voice}:{used_engine}"
    except Exception as exc:
        logger.warning("Polly voice alert skipped for %s (%s).", farmer_id, exc)
        return None, None, "polly_failed"
