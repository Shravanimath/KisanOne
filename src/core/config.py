"""Configurable heuristic constants and crop thresholds for KisanOne.

IMPORTANT:
All radiative cooling parameters and crop frost thresholds in this file are
simplified HEURISTICS intended for an early-warning hackathon prototype.
They MUST be verified with ICAR institutes or the local state agriculture
university / Krishi Vigyan Kendra (KVK) before any real-world farm use.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List


# Overnight frost assessment window (local Asia/Kolkata time, inclusive).
# 20:00 through 08:00 next morning gives 13 hourly points.
OVERNIGHT_START_HOUR: int = 20
OVERNIGHT_END_HOUR: int = 8
EXPECTED_OVERNIGHT_HOURS: int = 13

# Radiative cooling heuristic constants.
# On clear, calm winter nights in North India, leaves and bare ground lose
# longwave radiation to the sky and can cool 3-4 °C below 2m air temperature.
# Clouds and wind suppress this effect almost completely.
RADIATIVE_COOLING_CONFIG: Dict[str, float] = {
    "max_cooling_c": 3.8,       # Peak ground/leaf offset below 2m air temp (°C)
    "cloud_clear_pct": 20.0,    # <= this cloud cover gives full sky-cooling factor
    "cloud_overcast_pct": 80.0, # >= this cloud cover suppresses cooling to floor
    "cloud_min_factor": 0.08,   # Residual factor under overcast sky
    "wind_calm_kmh": 5.0,       # <= this 10m wind speed gives full calm factor
    "wind_strong_kmh": 20.0,    # >= this wind mixes air and suppresses cooling
    "wind_min_factor": 0.08,    # Residual factor under brisk wind
    "humidity_dry_pct": 65.0,   # Dry air allows slightly stronger radiative loss
    "humidity_humid_pct": 90.0, # Very humid air slightly slows cooling
    "humidity_max_bonus": 1.05, # Multiplier in dry air
    "humidity_min_mult": 0.85,  # Multiplier in very humid air
    "dew_point_margin_c": 1.5,  # Margin for noting white frost / dew deposition risk
}

# Confidence rules (based on overnight data completeness and optional multi-model spread).
CONFIDENCE_CONFIG: Dict[str, float] = {
    "high_completeness": 0.90,      # >= 90% of expected overnight hours present
    "medium_completeness": 0.60,    # >= 60% present
    "model_agree_spread_c": 2.0,    # Multi-model min-temp spread <= 2°C -> no downgrade
    "model_severe_spread_c": 3.5,   # Spread > 3.5°C -> Low confidence
}

# Ordered risk labels and their severity rank (used for de-duplication/escalation).
RISK_LABELS: List[str] = ["Low", "Watch", "High", "Severe"]
RISK_RANK: Dict[str, int] = {label: idx for idx, label in enumerate(RISK_LABELS)}

# Score span above watch_threshold_c where Low score fades smoothly from 29 to 0.
LOW_RISK_FADE_SPAN_C: float = 6.0


@dataclass(frozen=True)
class CropStageThreshold:
    """Frost temperature thresholds for a crop growth stage (in °C).

    These thresholds are compared against ESTIMATED GROUND/LEAF TEMPERATURE,
    not raw 2m air temperature.
    """

    crop_label_en: str
    crop_label_hi: str
    stage_label_en: str
    stage_label_hi: str
    watch_threshold_c: float   # Begin monitoring / preventive action
    damage_threshold_c: float  # High risk of visible frost injury (paala)
    is_sensitive_stage: bool = False
    validation_note: str = "Heuristic placeholder — verify with ICAR / state agriculture university."


# Crop thresholds (placeholder heuristics — verify with ICAR / KVK).
# Flowering and seedling stages are deliberately marked more sensitive.
CROP_THRESHOLDS: Dict[str, Dict[str, CropStageThreshold]] = {
    "potato": {
        "seedling": CropStageThreshold(
            crop_label_en="Potato", crop_label_hi="आलू",
            stage_label_en="Seedling / Early vegetative", stage_label_hi="शुरुआती बढ़वार (पौध)",
            watch_threshold_c=4.0, damage_threshold_c=1.0, is_sensitive_stage=True,
        ),
        "tuber_bulking": CropStageThreshold(
            crop_label_en="Potato", crop_label_hi="आलू",
            stage_label_en="Tuber bulking", stage_label_hi="कंद बनना",
            watch_threshold_c=3.5, damage_threshold_c=0.5, is_sensitive_stage=False,
        ),
        "mature": CropStageThreshold(
            crop_label_en="Potato", crop_label_hi="आलू",
            stage_label_en="Mature / Pre-harvest", stage_label_hi="परिपक्व अवस्था",
            watch_threshold_c=2.5, damage_threshold_c=-0.5, is_sensitive_stage=False,
        ),
    },
    "mustard": {
        "seedling": CropStageThreshold(
            crop_label_en="Mustard", crop_label_hi="सरसों",
            stage_label_en="Seedling", stage_label_hi="अंकुरण / पौध",
            watch_threshold_c=3.5, damage_threshold_c=0.5, is_sensitive_stage=True,
        ),
        "flowering": CropStageThreshold(
            crop_label_en="Mustard", crop_label_hi="सरसों",
            stage_label_en="Flowering / Pod setting", stage_label_hi="फूल और फली बनना",
            watch_threshold_c=4.5, damage_threshold_c=1.5, is_sensitive_stage=True,
        ),
        "mature": CropStageThreshold(
            crop_label_en="Mustard", crop_label_hi="सरसों",
            stage_label_en="Pod filling / Mature", stage_label_hi="दाना भराव / परिपक्व",
            watch_threshold_c=2.0, damage_threshold_c=-1.0, is_sensitive_stage=False,
        ),
    },
    "wheat": {
        "seedling": CropStageThreshold(
            crop_label_en="Wheat", crop_label_hi="गेहूं",
            stage_label_en="Seedling / Early tillering", stage_label_hi="प्रारंभिक बढ़वार",
            watch_threshold_c=2.0, damage_threshold_c=-1.0, is_sensitive_stage=False,
        ),
        "flowering": CropStageThreshold(
            crop_label_en="Wheat", crop_label_hi="गेहूं",
            stage_label_en="Booting / Flowering", stage_label_hi="बाली / फूल आना",
            watch_threshold_c=3.5, damage_threshold_c=0.5, is_sensitive_stage=True,
        ),
        "mature": CropStageThreshold(
            crop_label_en="Wheat", crop_label_hi="गेहूं",
            stage_label_en="Grain filling / Mature", stage_label_hi="दाना भराव / परिपक्व",
            watch_threshold_c=2.5, damage_threshold_c=-0.5, is_sensitive_stage=False,
        ),
    },
    "peas": {
        "seedling": CropStageThreshold(
            crop_label_en="Peas", crop_label_hi="मटर",
            stage_label_en="Seedling", stage_label_hi="पौध / शुरुआती बढ़वार",
            watch_threshold_c=3.0, damage_threshold_c=0.0, is_sensitive_stage=False,
        ),
        "flowering": CropStageThreshold(
            crop_label_en="Peas", crop_label_hi="मटर",
            stage_label_en="Flowering / Pod set", stage_label_hi="फूल और फली आना",
            watch_threshold_c=4.5, damage_threshold_c=1.5, is_sensitive_stage=True,
        ),
        "mature": CropStageThreshold(
            crop_label_en="Peas", crop_label_hi="मटर",
            stage_label_en="Pod filling / Ready for harvest", stage_label_hi="फली भराव / तुड़ाई लायक",
            watch_threshold_c=3.0, damage_threshold_c=0.0, is_sensitive_stage=False,
        ),
    },
    "vegetables": {
        "seedling": CropStageThreshold(
            crop_label_en="Vegetables (Tomato/Chilli)", crop_label_hi="सब्जियां (टमाटर/मिर्च)",
            stage_label_en="Nursery / Seedling", stage_label_hi="नर्सरी / पौध",
            watch_threshold_c=6.0, damage_threshold_c=2.5, is_sensitive_stage=True,
        ),
        "flowering": CropStageThreshold(
            crop_label_en="Vegetables (Tomato/Chilli)", crop_label_hi="सब्जियां (टमाटर/मिर्च)",
            stage_label_en="Flowering / Fruit set", stage_label_hi="फूल और फल लगना",
            watch_threshold_c=5.5, damage_threshold_c=2.0, is_sensitive_stage=True,
        ),
        "mature": CropStageThreshold(
            crop_label_en="Vegetables (Tomato/Chilli)", crop_label_hi="सब्जियां (टमाटर/मिर्च)",
            stage_label_en="Harvest-ready / Mature", stage_label_hi="तुड़ाई लायक / परिपक्व",
            watch_threshold_c=4.5, damage_threshold_c=1.5, is_sensitive_stage=False,
        ),
    },
}

# Friendly fallback stage mapping if a caller passes an unexpected alias.
DEFAULT_STAGE_BY_CROP: Dict[str, str] = {
    "potato": "tuber_bulking",
    "mustard": "flowering",
    "wheat": "flowering",
    "peas": "flowering",
    "vegetables": "flowering",
}

CROP_ALIASES: Dict[str, str] = {
    "tomato": "vegetables",
    "tomatoes": "vegetables",
    "tamatar": "vegetables",
    "chilli": "vegetables",
    "brinjal": "vegetables",
    "veg": "vegetables",
    "vegetable": "vegetables",
    "vegetables": "vegetables",
    "potato": "potato",
    "aloo": "potato",
    "mustard": "mustard",
    "sarson": "mustard",
    "wheat": "wheat",
    "gehu": "wheat",
    "pea": "peas",
    "peas": "peas",
    "matar": "peas",
}

# Farmer-friendly visual crop catalog (UI selector & simple stage descriptions).
# Note: 'tomato' maps to the 'vegetables' threshold family until crop-specific
# thresholds are validated with ICAR / local KVK agronomists.
CROP_CATALOG: List[Dict[str, object]] = [
    {
        "id": "wheat",
        "riskCrop": "wheat",
        "nameEn": "Wheat",
        "nameHi": "गेहूं",
        "season": "Rabi (Winter)",
        "stages": [
            {"id": "seedling", "labelEn": "Seedling", "labelHi": "शुरुआती पौध", "descEn": "Young shoots just coming up"},
            {"id": "growing", "labelEn": "Growing", "labelHi": "बढ़वार", "descEn": "Green stems and leaves growing", "mapsTo": "seedling"},
            {"id": "flowering", "labelEn": "Flowering", "labelHi": "बाली / फूल आना", "descEn": "Ears forming — more sensitive to frost"},
            {"id": "mature", "labelEn": "Ready for harvest", "labelHi": "कटाई लायक", "descEn": "Grains filling or turning golden"},
        ],
    },
    {
        "id": "potato",
        "riskCrop": "potato",
        "nameEn": "Potato",
        "nameHi": "आलू",
        "season": "Rabi (Winter)",
        "stages": [
            {"id": "seedling", "labelEn": "Seedling", "labelHi": "शुरुआती पौध", "descEn": "Tender young leaves — very sensitive to frost"},
            {"id": "growing", "labelEn": "Growing", "labelHi": "बढ़वार", "descEn": "Leaves spreading across the row", "mapsTo": "seedling"},
            {"id": "tuber_bulking", "labelEn": "Tuber development", "labelHi": "कंद बनना", "descEn": "Potatoes growing under the soil"},
            {"id": "mature", "labelEn": "Ready for harvest", "labelHi": "खुदाई लायक", "descEn": "Leaves drying, tubers ready soon"},
        ],
    },
    {
        "id": "mustard",
        "riskCrop": "mustard",
        "nameEn": "Mustard",
        "nameHi": "सरसों",
        "season": "Rabi (Winter)",
        "stages": [
            {"id": "seedling", "labelEn": "Seedling", "labelHi": "शुरुआती पौध", "descEn": "Small young plants"},
            {"id": "growing", "labelEn": "Growing", "labelHi": "बढ़वार", "descEn": "Stems and leaves growing", "mapsTo": "seedling"},
            {"id": "flowering", "labelEn": "Flowering", "labelHi": "फूल और फली बनना", "descEn": "Yellow blooms & young pods — frost-sensitive"},
            {"id": "mature", "labelEn": "Ready for harvest", "labelHi": "कटाई लायक", "descEn": "Pods filling and ripening"},
        ],
    },
    {
        "id": "tomato",
        "riskCrop": "vegetables",
        "nameEn": "Tomato",
        "nameHi": "टमाटर",
        "season": "Rabi (Winter)",
        "stages": [
            {"id": "seedling", "labelEn": "Seedling", "labelHi": "नर्सरी / पौध", "descEn": "Very tender plants — highest frost sensitivity"},
            {"id": "growing", "labelEn": "Growing", "labelHi": "बढ़वार", "descEn": "Plants branching before flowers", "mapsTo": "seedling"},
            {"id": "flowering", "labelEn": "Flowering", "labelHi": "फूल लगना", "descEn": "Flowers forming — frost-sensitive"},
            {"id": "fruit_dev", "labelEn": "Fruit development", "labelHi": "फल बनना", "descEn": "Green tomatoes growing on the plant", "mapsTo": "flowering"},
            {"id": "mature", "labelEn": "Ready for harvest", "labelHi": "तुड़ाई लायक", "descEn": "Fruits ready to pick"},
        ],
    },
    {
        "id": "peas",
        "riskCrop": "peas",
        "nameEn": "Peas",
        "nameHi": "मटर",
        "season": "Rabi (Winter)",
        "stages": [
            {"id": "seedling", "labelEn": "Seedling", "labelHi": "शुरुआती पौध", "descEn": "Young sprouting vines"},
            {"id": "growing", "labelEn": "Growing", "labelHi": "बढ़वार", "descEn": "Vines spreading", "mapsTo": "seedling"},
            {"id": "flowering", "labelEn": "Flowering", "labelHi": "फूल और फली आना", "descEn": "Flowers & soft pods — frost-sensitive"},
            {"id": "mature", "labelEn": "Ready for harvest", "labelHi": "तुड़ाई लायक", "descEn": "Full pods ready to pick"},
        ],
    },
    {
        "id": "vegetables",
        "riskCrop": "vegetables",
        "nameEn": "Other vegetables",
        "nameHi": "अन्य सब्जियां",
        "season": "Rabi (Winter)",
        "stages": [
            {"id": "seedling", "labelEn": "Seedling", "labelHi": "नर्सरी / पौध", "descEn": "Chilli, brinjal or tender nursery plants"},
            {"id": "growing", "labelEn": "Growing", "labelHi": "बढ़वार", "descEn": "Leafy & stem growth", "mapsTo": "seedling"},
            {"id": "flowering", "labelEn": "Flowering / Fruit set", "labelHi": "फूल और फल लगना", "descEn": "Blooms & young fruits — frost-sensitive"},
            {"id": "mature", "labelEn": "Ready for harvest", "labelHi": "तुड़ाई लायक", "descEn": "Produce ready to harvest"},
        ],
    },
]

GROWING_SEASONS: List[str] = ["Rabi (Winter)", "Kharif (Monsoon)", "Zaid (Summer)"]

# Strictly allow-listed preventive actions (passed to Bedrock; AI may NOT invent beyond these).
ACTION_ALLOW_LIST: Dict[str, Dict[str, str]] = {
    "light_evening_irrigation": {
        "en": "Light evening irrigation to keep soil slightly warm",
        "hi": "शाम को हल्की सिंचाई करें ताकि मिट्टी की गर्माहट बनी रहे",
    },
    "smoke_or_straw_cover": {
        "en": "Use gentle smoke near field edges or lay straw/mulch cover over low crops",
        "hi": "खेत के किनारे हल्का धुआं करें या छोटी फसलों पर पुआल/घास की पतली परत ढकें",
    },
    "cover_nurseries": {
        "en": "Cover nurseries and tender seedlings overnight with plastic sheets, jute bags, or thatch",
        "hi": "नर्सरी और नाज़ुक पौधों को रात में पॉलीथिन, बोरे या छप्पर से ढकें (सुबह धूप निकलने पर हटाएं)",
    },
    "early_harvest": {
        "en": "Harvest mature, ready vegetables/produce before the cold night",
        "hi": "जो सब्जियां या फसल तैयार हो चुकी हैं, उनकी तुड़ाई ठंडी रात से पहले कर लें",
    },
}

# Mandatory disclaimer footer appended to every advice message (both Bedrock & fallback).
ADVISORY_FOOTER: Dict[str, str] = {
    "hi": "यह केवल सलाह है, कृपया स्थानीय कृषि अधिकारी या कृषि विज्ञान केंद्र (KVK) से जांच करें।",
    "en": "This is an advisory only; please check with your local agriculture officer or KVK.",
}

# Preset villages around Prayagraj (Uttar Pradesh) for quick selection / fallback search.
PRESET_VILLAGES: List[Dict[str, object]] = [
    {"name": "Phulpur, Prayagraj", "village": "Phulpur", "district": "Prayagraj", "state": "Uttar Pradesh", "lat": 25.55, "lng": 82.09},
    {"name": "Soraon, Prayagraj", "village": "Soraon", "district": "Prayagraj", "state": "Uttar Pradesh", "lat": 25.60, "lng": 81.86},
    {"name": "Karchhana, Prayagraj", "village": "Karchhana", "district": "Prayagraj", "state": "Uttar Pradesh", "lat": 25.29, "lng": 81.91},
    {"name": "Handia, Prayagraj", "village": "Handia", "district": "Prayagraj", "state": "Uttar Pradesh", "lat": 25.38, "lng": 82.18},
    {"name": "Jasra, Prayagraj", "village": "Jasra", "district": "Prayagraj", "state": "Uttar Pradesh", "lat": 25.29, "lng": 81.77},
]


def get_crop_threshold(crop: str, stage: str) -> CropStageThreshold:
    """Resolve normalized crop and growth stage into its threshold config."""
    norm_crop = CROP_ALIASES.get((crop or "").strip().lower(), (crop or "").strip().lower())
    if norm_crop not in CROP_THRESHOLDS:
        raise ValueError(f"Unsupported crop '{crop}'. Supported: {sorted(CROP_THRESHOLDS.keys())}")

    stages = CROP_THRESHOLDS[norm_crop]
    norm_stage = (stage or "").strip().lower()
    if norm_stage in stages:
        return stages[norm_stage]

    # Map common synonyms cleanly.
    stage_aliases = {
        "nursery": "seedling",
        "sprouting": "seedling",
        "vegetative": "seedling",
        "growing": "seedling",
        "early": "seedling",
        "bloom": "flowering",
        "pod_setting": "flowering",
        "fruit_dev": "flowering",
        "fruit_or_tuber": "tuber_bulking" if norm_crop == "potato" else "flowering",
        "heading": "flowering",
        "bulking": "tuber_bulking",
        "tuber": "tuber_bulking",
        "harvest": "mature",
        "ready": "mature",
        "pre_harvest": "mature",
    }
    mapped = stage_aliases.get(norm_stage)
    if mapped and mapped in stages:
        return stages[mapped]

    default_stage = DEFAULT_STAGE_BY_CROP[norm_crop]
    return stages[default_stage]
