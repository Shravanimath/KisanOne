"""Structured advice facts, Bedrock prompt builder, and template fallback.

Pure Python (no AWS imports).
Amazon Bedrock ONLY writes the short friendly advice text from structured facts.
Risk decisions NEVER come from the AI. If Bedrock is unavailable or times out,
deterministic Hindi/English templates below are used.
"""

from __future__ import annotations

from typing import Any, Dict, List

from core.config import ACTION_ALLOW_LIST, ADVISORY_FOOTER, CROP_ALIASES


LABEL_HI: Dict[str, str] = {
    "Low": "कम खतरा",
    "Watch": "सावधान (निगरानी)",
    "High": "अधिक खतरा",
    "Severe": "गंभीर पाला खतरा",
}

CONFIDENCE_HI: Dict[str, str] = {
    "High": "उच्च",
    "Medium": "मध्यम",
    "Low": "कम",
}

# Pre-written crop-specific action IDs from ACTION_ALLOW_LIST.
RECOMMENDED_ACTIONS: Dict[str, List[str]] = {
    "potato": ["light_evening_irrigation", "smoke_or_straw_cover"],
    "mustard": ["light_evening_irrigation", "smoke_or_straw_cover"],
    "wheat": ["light_evening_irrigation"],
    "peas": ["light_evening_irrigation", "smoke_or_straw_cover"],
    "vegetables": ["cover_nurseries", "light_evening_irrigation", "early_harvest"],
}


def build_advice_facts(
    farmer: Dict[str, Any],
    risk_result: Dict[str, Any],
    is_simulation: bool = False,
) -> Dict[str, Any]:
    """Assemble strictly structured facts to pass to Bedrock or fallback templates."""
    raw_crop = str(farmer.get("crop", risk_result.get("crop", "potato"))).lower()
    norm_crop = CROP_ALIASES.get(raw_crop, "potato")
    language = "en" if str(farmer.get("language", "hi")).lower().startswith("en") else "hi"

    action_ids = RECOMMENDED_ACTIONS.get(norm_crop, ["light_evening_irrigation", "smoke_or_straw_cover"])
    allow_list = [ACTION_ALLOW_LIST[aid][language] for aid in action_ids if aid in ACTION_ALLOW_LIST]

    return {
        "village": str(farmer.get("village", "")),
        "crop": norm_crop,
        "crop_label_en": risk_result.get("crop_label_en", norm_crop.title()),
        "crop_label_hi": risk_result.get("crop_label_hi", norm_crop),
        "stage_label_en": risk_result.get("stage_label_en", ""),
        "stage_label_hi": risk_result.get("stage_label_hi", ""),
        "label": risk_result.get("label", "Low"),
        "score": risk_result.get("score", 0),
        "peak_hour": risk_result.get("peak_hour") or "4 AM",
        "estimated_temp_c": risk_result.get("min_estimated_leaf_temp_c"),
        "air_temp_c": risk_result.get("min_air_temp_c"),
        "confidence": risk_result.get("confidence", "Medium"),
        "language": language,
        "allow_list_actions": allow_list,
        "reasons": risk_result.get("reasons", []),
        "is_simulation": is_simulation,
    }


def build_bedrock_prompts(facts: Dict[str, Any]) -> Dict[str, str]:
    """Create strict system & user prompts for the Amazon Bedrock Converse API."""
    is_hi = facts["language"] == "hi"
    allowed = "\n".join(f"- {act}" for act in facts["allow_list_actions"])

    if is_hi:
        format_rule = (
            "Write EXACTLY 3 short, calm, practical lines in simple Hindi (Devanagari script) "
            "using these exact line prefixes:\n"
            "खतरा: (what crop, risk label, estimated leaf temperature, honest confidence)\n"
            "कब: (peak cold hour and when to finish preventive action, e.g., शाम 7 बजे तक)\n"
            "क्या करें: (only allow-listed actions below)\n"
        )
    else:
        format_rule = (
            "Write EXACTLY 3 short, calm, practical lines in simple English "
            "using these exact line prefixes:\n"
            "Risk: (crop, risk label, estimated leaf temperature, honest confidence)\n"
            "When: (peak cold hour and when to finish preventive action, e.g., by 7 PM)\n"
            "Action: (only allow-listed actions below)\n"
        )

    system_prompt = (
        "You are an agricultural frost-alert writer helping small farmers in North India. "
        f"{format_rule}"
        "STRICT RULES:\n"
        "1. Use ONLY the facts and allow-listed actions provided by the user.\n"
        "2. Do NOT invent chemicals, pesticides, sprays, fertilizers, doses, or medical claims.\n"
        "3. Do NOT change the risk label, temperature, peak hour, or confidence level.\n"
        "4. Always mention the risk level, peak cold hour, estimated ground/leaf temperature, and honest confidence level.\n"
        "5. Do NOT add markdown bullets or extra commentary."
    )

    crop_name = facts["crop_label_hi"] if is_hi else facts["crop_label_en"]
    stage_name = facts["stage_label_hi"] if is_hi else facts["stage_label_en"]
    est_t = facts["estimated_temp_c"]
    temp_str = f"{est_t:.1f} °C" if isinstance(est_t, (int, float)) else "unknown"

    user_prompt = (
        f"Crop: {crop_name} ({stage_name})\n"
        f"Village: {facts['village']}\n"
        f"Frost risk label: {facts['label']}\n"
        f"Peak risk time: {facts['peak_hour']}\n"
        f"Action deadline: {'शाम 7 बजे तक' if is_hi else 'by 7 PM'}\n"
        f"Estimated ground/leaf temperature: {temp_str}\n"
        f"Forecast confidence: {facts['confidence']}\n"
        f"Allow-listed actions (choose only from these):\n{allowed}\n"
    )
    if facts.get("is_simulation"):
        user_prompt += "Note: Prefix line 1 gently with SIMULATION so the farmer knows this is a test.\n"

    return {"system": system_prompt, "user": user_prompt}


def ensure_footer(message: str, language: str = "hi") -> str:
    """Append the mandatory advisory disclaimer footer if not already present."""
    lang = "en" if str(language).lower().startswith("en") else "hi"
    footer = ADVISORY_FOOTER[lang]
    clean = (message or "").strip()
    if footer in clean:
        return clean
    return f"{clean}\n{footer}" if clean else footer


def render_fallback_advice(facts: Dict[str, Any]) -> str:
    """Deterministic 3-line Hindi/English fallback message per crop when Bedrock fails."""
    lang = facts.get("language", "hi")
    label = facts.get("label", "Low")
    crop = facts.get("crop", "potato")
    peak_hr = facts.get("peak_hour", "4 AM")
    est_t = facts.get("estimated_temp_c")
    temp_str = f"{est_t:.1f}°C" if isinstance(est_t, (int, float)) else "--"
    confidence = facts.get("confidence", "Medium")
    sim_prefix_hi = "[सिमुलेशन] " if facts.get("is_simulation") else ""
    sim_prefix_en = "[SIMULATION] " if facts.get("is_simulation") else ""

    if lang == "hi":
        crop_hi = facts.get("crop_label_hi", "फसल")
        label_hi = LABEL_HI.get(label, label)
        conf_hi = CONFIDENCE_HI.get(confidence, confidence)
        crop_actions_hi = {
            "potato": "हल्की सिंचाई करें और किनारे हल्का धुआं या पुआल की आड़ लगाएं।",
            "mustard": "हल्की सिंचाई करें और खेत की मेड़ पर हल्का धुआं करें।",
            "wheat": "हल्की सिंचाई करें ताकि मिट्टी की गर्माहट रात भर बनी रहे।",
            "peas": "शाम को हल्की सिंचाई करें और नाज़ुक पौधों के पास पुआल या हल्के धुएं का सहारा लें।",
            "vegetables": "नर्सरी और सब्जियां रात में पॉलीथिन या बोरे से ढकें, तैयार सब्जी पहले तोड़ लें और हल्की सिंचाई करें।",
        }
        action_hi = crop_actions_hi.get(crop, crop_actions_hi["potato"])
        if label == "Low":
            body = (
                f"{sim_prefix_hi}खतरा: आज रात {crop_hi} में पाले का {label_hi} है ({temp_str}, भरोसा: {conf_hi})।\n"
                f"कब: सबसे ठंडा समय {peak_hr} के आसपास रहेगा।\n"
                f"क्या करें: अभी खास बचाव की ज़रूरत नहीं, बस मौसम पर नज़र रखें।"
            )
        elif label == "Watch":
            body = (
                f"{sim_prefix_hi}खतरा: आज रात {crop_hi} में {label_hi} है (पत्तों का तापमान {temp_str}, भरोसा: {conf_hi})।\n"
                f"कब: सबसे ठंडा समय {peak_hr} बजे — शाम 7 बजे तक तैयारी कर लें।\n"
                f"क्या करें: {action_hi}"
            )
        else:
            body = (
                f"{sim_prefix_hi}खतरा: आज रात {crop_hi} पर {label_hi} है (पत्तों का तापमान {temp_str}, भरोसा: {conf_hi})।\n"
                f"कब: सबसे ज़्यादा खतरा {peak_hr} बजे — शाम 7 बजे तक बचाव पूरा करें।\n"
                f"क्या करें: {action_hi}"
            )
        return ensure_footer(body, "hi")

    # English fallback (3 short lines matching Hindi structure)
    crop_en = facts.get("crop_label_en", "crop")
    crop_actions_en = {
        "potato": "Do light evening irrigation and use gentle smoke or straw cover near young rows.",
        "mustard": "Apply light evening irrigation and keep gentle smoke near field edges if safe.",
        "wheat": "Give light evening irrigation to help retain soil warmth overnight.",
        "peas": "Do light evening irrigation and place straw/mulch cover near young rows if possible.",
        "vegetables": "Cover nurseries overnight with plastic/jute sheets, harvest mature produce early, and do light irrigation.",
    }
    action_en = crop_actions_en.get(crop, crop_actions_en["potato"])
    if label == "Low":
        body = (
            f"{sim_prefix_en}Risk: Low frost risk tonight for {crop_en} ({temp_str}, Confidence: {confidence}).\n"
            f"When: Coldest hour is expected around {peak_hr}.\n"
            f"Action: No urgent protection needed tonight; keep monitoring."
        )
    elif label == "Watch":
        body = (
            f"{sim_prefix_en}Risk: Watch — {crop_en} leaf temp may dip to {temp_str} (Confidence: {confidence}).\n"
            f"When: Peak risk around {peak_hr} — prepare by 7 PM.\n"
            f"Action: {action_en}"
        )
    else:
        body = (
            f"{sim_prefix_en}Risk: {label} frost alert for {crop_en} ({temp_str}, Confidence: {confidence}).\n"
            f"When: Peak risk around {peak_hr} — finish protection by 7 PM.\n"
            f"Action: {action_en}"
        )
    return ensure_footer(body, "en")
