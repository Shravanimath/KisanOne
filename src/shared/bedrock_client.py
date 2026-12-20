"""Amazon Bedrock Converse API wrapper with hard timeout and template fallback.

Bedrock is ONLY used to phrase short, simple Hindi/English advice from
already-computed structured facts. It NEVER decides frost risk.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional, Tuple

from core.advice import build_bedrock_prompts, ensure_footer, render_fallback_advice


logger = logging.getLogger(__name__)
DEFAULT_TIMEOUT_S = 4.0


def generate_advice(
    facts: Dict[str, Any],
    model_id: Optional[str] = None,
    region: Optional[str] = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    use_sample_data: Optional[bool] = None,
    bedrock_client: Any = None,
) -> Tuple[str, str]:
    """Generate short farmer advice and return (text, source).

    source is either 'bedrock' or 'template_fallback'.
    """
    sample_mode = (
        use_sample_data
        if use_sample_data is not None
        else os.environ.get("USE_SAMPLE_DATA", "false").strip().lower() in ("1", "true", "yes")
    )
    resolved_model = (model_id if model_id is not None else os.environ.get("BEDROCK_MODEL_ID", "")).strip()

    if (sample_mode and bedrock_client is None) or not resolved_model:
        return render_fallback_advice(facts), "template_fallback"

    prompts = build_bedrock_prompts(facts)
    try:
        client = bedrock_client
        if client is None:
            import boto3
            from botocore.config import Config

            aws_region = region or os.environ.get("AWS_REGION", "ap-south-1")
            client = boto3.client(
                "bedrock-runtime",
                region_name=aws_region,
                config=Config(
                    connect_timeout=timeout_s,
                    read_timeout=timeout_s,
                    retries={"max_attempts": 1},
                ),
            )

        response = client.converse(
            modelId=resolved_model,
            system=[{"text": prompts["system"]}],
            messages=[{"role": "user", "content": [{"text": prompts["user"]}]}],
            inferenceConfig={"maxTokens": 220, "temperature": 0.2},
        )
        content = response.get("output", {}).get("message", {}).get("content", [])
        text_parts = [block.get("text", "") for block in content if isinstance(block, dict) and block.get("text")]
        message = "\n".join(part.strip() for part in text_parts if part.strip())
        if not message:
            logger.warning("Bedrock returned empty content; using template fallback.")
            return render_fallback_advice(facts), "template_fallback"

        return ensure_footer(message, facts.get("language", "hi")), "bedrock"
    except Exception as exc:
        logger.warning("Bedrock call failed (%s); using template fallback.", exc)
        return render_fallback_advice(facts), "template_fallback"
