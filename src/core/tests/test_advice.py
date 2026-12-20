"""Tests for structured advice facts, Bedrock prompt guardrails, and fallback templates."""

from core.advice import (
    build_advice_facts,
    build_bedrock_prompts,
    ensure_footer,
    render_fallback_advice,
)
from core.config import ADVISORY_FOOTER


SAMPLE_RISK = {
    "crop": "potato",
    "crop_label_en": "Potato",
    "crop_label_hi": "आलू",
    "stage_label_en": "Seedling / Early vegetative",
    "stage_label_hi": "शुरुआती बढ़वार (पौध)",
    "label": "Severe",
    "score": 88,
    "peak_hour": "4 AM",
    "min_estimated_leaf_temp_c": -0.6,
    "min_air_temp_c": 3.0,
    "confidence": "High",
    "reasons": ["Clear sky and calm wind expected after midnight."],
}


def test_hindi_fallback_contains_key_facts_and_footer():
    farmer = {"village": "Phulpur, Prayagraj", "crop": "potato", "language": "hi"}
    facts = build_advice_facts(farmer, SAMPLE_RISK, is_simulation=True)
    msg = render_fallback_advice(facts)

    assert "[सिमुलेशन]" in msg
    assert "आलू" in msg
    assert "4 AM" in msg
    assert "-0.6°C" in msg
    assert "उच्च" in msg
    assert "खतरा:" in msg
    assert "कब:" in msg
    assert "शाम 7 बजे तक" in msg
    assert "क्या करें:" in msg
    assert ADVISORY_FOOTER["hi"] in msg
    # Exactly 3 advice lines + 1 mandatory footer line
    assert len(msg.strip().splitlines()) == 4


def test_english_fallback_per_crop_uses_allow_listed_actions():
    for crop, expected_word in [
        ("potato", "irrigation"),
        ("mustard", "smoke"),
        ("wheat", "irrigation"),
        ("vegetables", "Cover nurseries"),
    ]:
        farmer = {"village": "Soraon", "crop": crop, "language": "en"}
        risk = dict(SAMPLE_RISK, crop=crop, crop_label_en=crop.title())
        facts = build_advice_facts(farmer, risk)
        msg = render_fallback_advice(facts)

        assert "Risk:" in msg
        assert "When:" in msg
        assert "Action:" in msg
        assert expected_word in msg
        assert "Severe" in msg
        assert "High" in msg
        assert ADVISORY_FOOTER["en"] in msg
        assert len(msg.strip().splitlines()) == 4


def test_bedrock_prompt_enforces_guardrails():
    farmer = {"village": "Karchhana", "crop": "vegetables", "language": "hi"}
    facts = build_advice_facts(farmer, SAMPLE_RISK, is_simulation=True)
    prompts = build_bedrock_prompts(facts)

    sys_p = prompts["system"]
    usr_p = prompts["user"]
    assert "EXACTLY 3 short" in sys_p
    assert "खतरा:" in sys_p
    assert "कब:" in sys_p
    assert "क्या करें:" in sys_p
    assert "शाम 7 बजे तक" in sys_p
    assert "Do NOT invent chemicals" in sys_p
    assert "allow-listed" in sys_p
    assert "Allow-listed actions" in usr_p
    assert "SIMULATION" in usr_p


def test_ensure_footer_is_idempotent():
    once = ensure_footer("Short line.", "hi")
    twice = ensure_footer(once, "hi")
    assert once == twice
    assert twice.count(ADVISORY_FOOTER["hi"]) == 1
