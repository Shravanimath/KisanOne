"""Centralized Indian agricultural & horticultural crop catalogue (pure Python, NO AWS imports).

Single source of truth served by GET /catalog and consumed by the frontend crop picker
and backend validation/frost-monitoring pipeline.

IMPORTANT:
- Crop registration availability is strictly SEPARATE from frost-risk engine support.
- Only crops with ``frostSupported=True`` have heuristic thresholds in ``core.config``.
- All other crops (and custom farmer-entered crops) can be registered and tracked
  across seasons, but MUST NOT receive fabricated frost scores or inherit another
  crop's thresholds.
- Regional crop suggestions below are transparent agro-climatic heuristics (locally
  cached, no external API dependency). They are NOT official government mandates and
  never restrict what a farmer can grow or register.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional


GROWING_SEASONS_V2: List[Dict[str, str]] = [
    {"id": "Rabi — Winter", "label": "Rabi — Winter"},
    {"id": "Kharif — Monsoon", "label": "Kharif — Monsoon"},
    {"id": "Zaid — Summer", "label": "Zaid — Summer"},
    {"id": "Perennial / Year-round", "label": "Perennial / Year-round"},
    {"id": "Other", "label": "Other or non-standard growing season"},
]

CROP_CATEGORIES: List[Dict[str, str]] = [
    {"id": "cereals", "label": "Cereals & Millets", "labelHi": "अनाज और मोटे अनाज", "primary": "true"},
    {"id": "vegetables", "label": "Vegetables", "labelHi": "सब्जियां", "primary": "true"},
    {"id": "fruits", "label": "Fruits", "labelHi": "फल", "primary": "true"},
    {"id": "pulses", "label": "Pulses", "labelHi": "दालें", "primary": "true"},
    {"id": "oilseeds", "label": "Oilseeds", "labelHi": "तिलहन", "primary": "true"},
    {"id": "spices", "label": "Spices & Herbs", "labelHi": "मसाले और जड़ी-बूटियां", "primary": "false"},
    {"id": "commercial", "label": "Commercial Crops", "labelHi": "नकदी फसलें", "primary": "false"},
    {"id": "flowers", "label": "Flowers", "labelHi": "फूल", "primary": "false"},
    {"id": "plantation", "label": "Plantation Crops", "labelHi": "बागान फसलें", "primary": "false"},
    {"id": "fodder", "label": "Fodder Crops", "labelHi": "चारा फसलें", "primary": "false"},
    {"id": "other", "label": "Other Crops", "labelHi": "अन्य फसलें", "primary": "false"},
]

# Crop-type-specific growth stages; every group includes an explicit "Not sure" option.
STAGE_GROUPS: Dict[str, List[Dict[str, str]]] = {
    "cereals": [
        {"id": "germination", "labelEn": "Germination", "labelHi": "अंकुरण", "mapsTo": "seedling"},
        {"id": "seedling", "labelEn": "Seedling", "labelHi": "पौध अवस्था", "mapsTo": "seedling"},
        {"id": "vegetative", "labelEn": "Vegetative growth", "labelHi": "बढ़वार", "mapsTo": "seedling"},
        {"id": "flowering", "labelEn": "Flowering", "labelHi": "फूल / बाली आना", "mapsTo": "flowering"},
        {"id": "grain_filling", "labelEn": "Grain filling", "labelHi": "दाना भराव", "mapsTo": "mature"},
        {"id": "maturity", "labelEn": "Maturity / Ready to harvest", "labelHi": "कटाई लायक", "mapsTo": "mature"},
        {"id": "not_sure", "labelEn": "Not sure", "labelHi": "पक्का नहीं पता", "mapsTo": "flowering"},
    ],
    "vegetables": [
        {"id": "seedling", "labelEn": "Seedling", "labelHi": "नर्सरी / पौध", "mapsTo": "seedling"},
        {"id": "vegetative", "labelEn": "Vegetative growth", "labelHi": "बढ़वार", "mapsTo": "seedling"},
        {"id": "flowering", "labelEn": "Flowering", "labelHi": "फूल लगना", "mapsTo": "flowering"},
        {"id": "fruit_or_tuber", "labelEn": "Fruit or tuber development", "labelHi": "फल / कंद बनना", "mapsTo": "tuber_bulking"},
        {"id": "harvest_ready", "labelEn": "Harvest-ready", "labelHi": "तुड़ाई / खुदाई लायक", "mapsTo": "mature"},
        {"id": "not_sure", "labelEn": "Not sure", "labelHi": "पक्का नहीं पता", "mapsTo": "flowering"},
    ],
    "fruits": [
        {"id": "dormant", "labelEn": "Dormant", "labelHi": "सुप्त अवस्था", "mapsTo": "mature"},
        {"id": "budding", "labelEn": "Budding", "labelHi": "कली आना", "mapsTo": "flowering"},
        {"id": "flowering", "labelEn": "Flowering", "labelHi": "फूल आना", "mapsTo": "flowering"},
        {"id": "fruit_dev", "labelEn": "Fruit development", "labelHi": "फल बनना", "mapsTo": "flowering"},
        {"id": "maturity", "labelEn": "Maturity / Ready to pick", "labelHi": "पककर तैयार", "mapsTo": "mature"},
        {"id": "not_sure", "labelEn": "Not sure", "labelHi": "पक्का नहीं पता", "mapsTo": "flowering"},
    ],
    "default": [
        {"id": "germination", "labelEn": "Germination / Planting", "labelHi": "अंकुरण / बुआई", "mapsTo": "seedling"},
        {"id": "vegetative", "labelEn": "Vegetative growth", "labelHi": "बढ़वार", "mapsTo": "seedling"},
        {"id": "flowering", "labelEn": "Flowering / Pod set", "labelHi": "फूल / फली आना", "mapsTo": "flowering"},
        {"id": "maturity", "labelEn": "Maturity / Harvest-ready", "labelHi": "कटाई लायक", "mapsTo": "mature"},
        {"id": "not_sure", "labelEn": "Not sure", "labelHi": "पक्का नहीं पता", "mapsTo": "flowering"},
    ],
}

# Crop visuals are rendered via the consistent local botanical SVG system (frontend/crop-art.js).
# Keeping image=None avoids shipping partial/mismatched crop photographs.
VERIFIED_CROP_PHOTOS: Dict[str, str] = {}


def _c(
    cid: str,
    name_en: str,
    name_hi: str,
    category: str,
    seasons: List[str],
    stage_group: str = "default",
    aliases: Optional[List[str]] = None,
    frost_supported: bool = False,
    risk_crop: Optional[str] = None,
    threshold_ref: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "id": cid,
        "nameEn": name_en,
        "nameHi": name_hi,
        "aliases": aliases or [],
        "category": category,
        "seasons": seasons,
        "stageGroup": stage_group,
        "image": VERIFIED_CROP_PHOTOS.get(cid),
        "frostSupported": frost_supported,
        "riskCrop": risk_crop if frost_supported else None,
        "thresholdRef": threshold_ref,
    }


R = "Rabi — Winter"
K = "Kharif — Monsoon"
Z = "Zaid — Summer"
P = "Perennial / Year-round"

# 96 commonly cultivated Indian agricultural & horticultural crops across 11 categories.
FULL_CROP_CATALOGUE: List[Dict[str, Any]] = [
    # --- Cereals & Millets (12) ---
    _c("wheat", "Wheat", "गेहूँ", "cereals", [R], "cereals", ["gehu", "gehun", "kanak", "gahu"], True, "wheat", "Hackathon heuristic — validate with ICAR/KVK"),
    _c("paddy", "Rice (Paddy)", "धान / चावल", "cereals", [K, R], "cereals", ["rice", "dhan", "chawal"]),
    _c("maize", "Maize (Corn)", "मक्का", "cereals", [K, R, Z], "cereals", ["corn", "makka", "bhutta"]),
    _c("barley", "Barley", "जौ", "cereals", [R], "cereals", ["jau", "jav"]),
    _c("bajra", "Pearl Millet (Bajra)", "बाजरा", "cereals", [K], "cereals", ["pearl millet", "kambu"]),
    _c("jowar", "Sorghum (Jowar)", "ज्वार", "cereals", [K, R], "cereals", ["sorghum", "cholam"]),
    _c("ragi", "Finger Millet (Ragi)", "रागी / मंडुआ", "cereals", [K], "cereals", ["finger millet", "nachni", "mandua"]),
    _c("oats", "Oats", "जई", "cereals", [R], "cereals", ["jai"]),
    _c("foxtail_millet", "Foxtail Millet", "कंगनी", "cereals", [K], "cereals", ["kangni", "korra"]),
    _c("little_millet", "Little Millet", "कुटकी", "cereals", [K], "cereals", ["kutki", "samai"]),
    _c("kodo_millet", "Kodo Millet", "कोदो", "cereals", [K], "cereals", ["kodo", "kodra"]),
    _c("barnyard_millet", "Barnyard Millet", "सांवा / झंगोरा", "cereals", [K], "cereals", ["sanwa", "jhangora"]),

    # --- Vegetables (26) ---
    _c("potato", "Potato", "आलू", "vegetables", [R], "vegetables", ["aloo", "alu", "batata"], True, "potato", "Hackathon heuristic — validate with ICAR/KVK"),
    _c("tomato", "Tomato", "टमाटर", "vegetables", [R, K, Z], "vegetables", ["tamatar"], True, "vegetables", "Hackathon heuristic (vegetables family) — validate with ICAR/KVK"),
    _c("peas", "Green Peas", "मटर", "vegetables", [R], "vegetables", ["pea", "matar", "hara matar"], True, "peas", "Hackathon heuristic — validate with ICAR/KVK"),
    _c("onion", "Onion", "प्याज", "vegetables", [R, K], "vegetables", ["pyaj", "pyaz", "kanda"]),
    _c("brinjal", "Brinjal (Eggplant)", "बैंगन", "vegetables", [R, K, Z], "vegetables", ["eggplant", "baingan", "vangi"], True, "vegetables", "Hackathon heuristic (vegetables family) — validate with ICAR/KVK"),
    _c("chilli", "Chilli", "मिर्च", "vegetables", [K, R, Z], "vegetables", ["mirch", "mirchi", "pepper"], True, "vegetables", "Hackathon heuristic (vegetables family) — validate with ICAR/KVK"),
    _c("cauliflower", "Cauliflower", "फूलगोभी", "vegetables", [R], "vegetables", ["phoolgobhi", "gobhi"]),
    _c("cabbage", "Cabbage", "पत्तागोभी", "vegetables", [R], "vegetables", ["pattagobhi", "bandgobhi"]),
    _c("carrot", "Carrot", "गाजर", "vegetables", [R], "vegetables", ["gajar"]),
    _c("radish", "Radish", "मूली", "vegetables", [R, Z], "vegetables", ["mooli", "muli"]),
    _c("spinach", "Spinach", "पालक", "vegetables", [R, K], "vegetables", ["palak"]),
    _c("okra", "Okra (Ladyfinger)", "भिंडी", "vegetables", [K, Z], "vegetables", ["bhindi", "ladyfinger"]),
    _c("capsicum", "Capsicum (Bell Pepper)", "शिमला मिर्च", "vegetables", [R, K], "vegetables", ["shimla mirch", "bell pepper"]),
    _c("bottle_gourd", "Bottle Gourd", "लौकी", "vegetables", [Z, K], "vegetables", ["lauki", "ghiya", "dudhi"]),
    _c("bitter_gourd", "Bitter Gourd", "करेला", "vegetables", [Z, K], "vegetables", ["karela"]),
    _c("ridge_gourd", "Ridge Gourd", "तोरई", "vegetables", [Z, K], "vegetables", ["torai", "turai"]),
    _c("pumpkin", "Pumpkin", "कद्दू", "vegetables", [Z, K], "vegetables", ["kaddu", "sitaphal"]),
    _c("cucumber", "Cucumber", "खीरा", "vegetables", [Z, K], "vegetables", ["kheera", "kakdi"]),
    _c("fenugreek_leaf", "Fenugreek (Methi)", "मेथी", "vegetables", [R], "vegetables", ["methi"]),
    _c("coriander_leaf", "Coriander (Dhaniya)", "धनिया", "vegetables", [R, K], "vegetables", ["dhaniya", "cilantro"]),
    _c("garlic", "Garlic", "लहसुन", "vegetables", [R], "vegetables", ["lahsun", "lasan"]),
    _c("turnip", "Turnip", "शलजम", "vegetables", [R], "vegetables", ["shalgam"]),
    _c("broccoli", "Broccoli", "ब्रोकली", "vegetables", [R], "vegetables", ["broccoli"]),
    _c("french_beans", "French Beans", "फ्रेंच बीन्स / सेम", "vegetables", [R, K], "vegetables", ["beans", "sem"]),
    _c("sweet_potato", "Sweet Potato", "शकरकंद", "vegetables", [K, R], "vegetables", ["shakarkand"]),
    _c("beetroot", "Beetroot", "चुकंदर", "vegetables", [R], "vegetables", ["chukandar"]),
    _c("drumstick", "Drumstick (Moringa)", "सहजन", "vegetables", [P], "vegetables", ["sahjan", "moringa"]),

    # --- Fruits (18) ---
    _c("mango", "Mango", "आम", "fruits", [P], "fruits", ["aam"]),
    _c("banana", "Banana", "केला", "fruits", [P], "fruits", ["kela"]),
    _c("guava", "Guava", "अमरूद", "fruits", [P], "fruits", ["amrood", "peru"]),
    _c("kinnow", "Kinnow / Mandarin", "किन्नू / संतरा", "fruits", [P], "fruits", ["mandarin", "orange", "santra", "kinnow"]),
    _c("pomegranate", "Pomegranate", "अनार", "fruits", [P], "fruits", ["anar"]),
    _c("papaya", "Papaya", "पपीता", "fruits", [P], "fruits", ["papita"]),
    _c("apple", "Apple", "सेब", "fruits", [P], "fruits", ["seb"]),
    _c("grapes", "Grapes", "अंगूर", "fruits", [P], "fruits", ["angoor", "draksha"]),
    _c("litchi", "Litchi", "लीची", "fruits", [P], "fruits", ["lychee"]),
    _c("strawberry", "Strawberry", "स्ट्रॉबेरी", "fruits", [R], "fruits", ["strawberry"]),
    _c("peach", "Peach", "आड़ू", "fruits", [P], "fruits", ["aadoo"]),
    _c("plum", "Plum", "आलूबुखारा", "fruits", [P], "fruits", ["aloobukhara"]),
    _c("pear", "Pear", "नाशपाती", "fruits", [P], "fruits", ["nashpati"]),
    _c("sapota", "Sapota (Chikoo)", "चीकू", "fruits", [P], "fruits", ["chikoo"]),
    _c("watermelon", "Watermelon", "तरबूज", "fruits", [Z], "fruits", ["tarbooj"]),
    _c("muskmelon", "Muskmelon", "खरबूजा", "fruits", [Z], "fruits", ["kharbooja"]),
    _c("amla", "Amla (Indian Gooseberry)", "आंवला", "fruits", [P], "fruits", ["aonla", "gooseberry"]),
    _c("ber", "Ber (Indian Jujube)", "बेर", "fruits", [P], "fruits", ["jujube"]),

    # --- Pulses (8) ---
    _c("chickpea", "Chickpea (Chana)", "चना", "pulses", [R], "default", ["chana", "gram", "bengal gram"]),
    _c("pigeon_pea", "Pigeon Pea (Arhar/Tur)", "अरहर / तुअर", "pulses", [K], "default", ["arhar", "tur", "toor"]),
    _c("moong", "Green Gram (Moong)", "मूंग", "pulses", [K, Z], "default", ["green gram", "mung"]),
    _c("urad", "Black Gram (Urad)", "उड़द", "pulses", [K, Z], "default", ["black gram", "mash"]),
    _c("lentil", "Lentil (Masoor)", "मसूर", "pulses", [R], "default", ["masoor", "masur"]),
    _c("rajma", "Kidney Bean (Rajma)", "राजमा", "pulses", [R, K], "default", ["kidney bean"]),
    _c("cowpea", "Cowpea (Lobia)", "लोबिया", "pulses", [K, Z], "default", ["lobia", "chawli"]),
    _c("horse_gram", "Horse Gram", "कुलथी", "pulses", [K, R], "default", ["kulthi"]),

    # --- Oilseeds (8) ---
    _c("mustard", "Mustard (Sarson)", "सरसों", "oilseeds", [R], "default", ["sarson", "rai", "rapeseed"], True, "mustard", "Hackathon heuristic — validate with ICAR/KVK"),
    _c("groundnut", "Groundnut (Peanut)", "मूंगफली", "oilseeds", [K, R, Z], "default", ["peanut", "moongfali"]),
    _c("soybean", "Soybean", "सोयाबीन", "oilseeds", [K], "default", ["soya", "soyabean"]),
    _c("sesame", "Sesame (Til)", "तिल", "oilseeds", [K, R], "default", ["til"]),
    _c("sunflower", "Sunflower", "सूरजमुखी", "oilseeds", [R, Z, K], "default", ["surajmukhi"]),
    _c("linseed", "Linseed (Flax)", "अलसी", "oilseeds", [R], "default", ["alsi", "flax"]),
    _c("castor", "Castor", "अरंडी", "oilseeds", [K], "default", ["arandi"]),
    _c("safflower", "Safflower", "कुसुम", "oilseeds", [R], "default", ["kusum"]),

    # --- Spices & Herbs (9) ---
    _c("turmeric", "Turmeric", "हल्दी", "spices", [K, P], "default", ["haldi"]),
    _c("ginger", "Ginger", "अदरक", "spices", [K, P], "default", ["adrak"]),
    _c("cumin", "Cumin (Jeera)", "जीरा", "spices", [R], "default", ["jeera"]),
    _c("fennel", "Fennel (Saunf)", "सौंफ", "spices", [R], "default", ["saunf"]),
    _c("ajwain", "Carom Seeds (Ajwain)", "अजवाइन", "spices", [R], "default", ["ajwain"]),
    _c("black_pepper", "Black Pepper", "काली मिर्च", "spices", [P], "default", ["kali mirch"]),
    _c("cardamom", "Cardamom", "इलायची", "spices", [P], "default", ["elaichi"]),
    _c("mint", "Mint (Pudina)", "पुदीना", "spices", [Z, P], "default", ["pudina"]),
    _c("tulsi", "Holy Basil (Tulsi)", "तुलसी", "spices", [P, K], "default", ["tulsi"]),

    # --- Commercial Crops (5) ---
    _c("sugarcane", "Sugarcane", "गन्ना", "commercial", [P, K], "default", ["ganna", "ikh"]),
    _c("cotton", "Cotton", "कपास", "commercial", [K], "default", ["kapas", "narma"]),
    _c("jute", "Jute", "जूट / पटसन", "commercial", [K], "default", ["patsan"]),
    _c("tea", "Tea", "चाय", "commercial", [P], "default", ["chai"]),
    _c("coffee", "Coffee", "कॉफ़ी", "commercial", [P], "default", ["coffee"]),

    # --- Flowers (5) ---
    _c("marigold", "Marigold", "गेंदा", "flowers", [R, K, Z], "default", ["genda"]),
    _c("rose", "Rose", "गुलाब", "flowers", [P], "default", ["gulab"]),
    _c("jasmine", "Jasmine", "चमेली / मोगरा", "flowers", [P], "default", ["chameli", "mogra"]),
    _c("chrysanthemum", "Chrysanthemum", "गुलदाउदी", "flowers", [R], "default", ["guldaudi"]),
    _c("gladiolus", "Gladiolus", "ग्लैडियोलस", "flowers", [R], "default", ["gladiolus"]),

    # --- Plantation Crops (4) ---
    _c("coconut", "Coconut", "नारियल", "plantation", [P], "fruits", ["nariyal"]),
    _c("arecanut", "Arecanut (Supari)", "सुपारी", "plantation", [P], "fruits", ["supari"]),
    _c("cashew", "Cashew", "काजू", "plantation", [P], "fruits", ["kaju"]),
    _c("rubber", "Rubber", "रबर", "plantation", [P], "default", ["rubber"]),

    # --- Fodder Crops (4) ---
    _c("berseem", "Berseem Clover", "बरसीम", "fodder", [R], "default", ["berseem"]),
    _c("lucerne", "Lucerne (Alfalfa)", "रिजका", "fodder", [P, R], "default", ["alfalfa", "rijka"]),
    _c("napier_grass", "Napier Grass", "नेपियर घास", "fodder", [P], "default", ["napier"]),
    _c("sorghum_fodder", "Fodder Sorghum (Chari)", "चरी", "fodder", [K, Z], "default", ["chari"]),

    # --- Other Crops (4) ---
    _c("aloe_vera", "Aloe Vera", "एलोवेरा / घृतकुमारी", "other", [P], "default", ["ghritkumari"]),
    _c("ashwagandha", "Ashwagandha", "अश्वगंधा", "other", [K, R], "default", ["ashwagandha"]),
    _c("isabgol", "Psyllium (Isabgol)", "इसबगोल", "other", [R], "default", ["isabgol"]),
    _c("lemongrass", "Lemongrass", "लेमनग्रास", "other", [P], "default", ["lemongrass"]),
]

CATALOGUE_BY_ID: Dict[str, Dict[str, Any]] = {item["id"]: item for item in FULL_CROP_CATALOGUE}

# Agro-climatic regional hints (heuristic defaults — NOT official live mandi/crop APIs).
_REGIONAL_WINTER_SUGGESTIONS: Dict[str, List[str]] = {
    "north_plains": ["wheat", "potato", "mustard", "chickpea", "peas", "onion"],
    "west_semi_arid": ["wheat", "mustard", "chickpea", "cumin", "onion", "tomato"],
    "central": ["wheat", "chickpea", "mustard", "lentil", "potato", "garlic"],
    "east": ["potato", "wheat", "mustard", "peas", "cauliflower", "tomato"],
    "south": ["paddy", "tomato", "onion", "chilli", "groundnut", "banana"],
    "hills": ["apple", "potato", "peas", "wheat", "cabbage", "cauliflower"],
    "northeast": ["paddy", "potato", "mustard", "ginger", "tomato", "cabbage"],
}

_STATE_TO_ZONE: Dict[str, str] = {
    "punjab": "north_plains",
    "haryana": "north_plains",
    "uttar pradesh": "north_plains",
    "delhi": "north_plains",
    "chandigarh": "north_plains",
    "rajasthan": "west_semi_arid",
    "gujarat": "west_semi_arid",
    "maharashtra": "west_semi_arid",
    "madhya pradesh": "central",
    "chhattisgarh": "central",
    "bihar": "east",
    "west bengal": "east",
    "jharkhand": "east",
    "odisha": "east",
    "andhra pradesh": "south",
    "telangana": "south",
    "karnataka": "south",
    "tamil nadu": "south",
    "kerala": "south",
    "puducherry": "south",
    "goa": "south",
    "himachal pradesh": "hills",
    "uttarakhand": "hills",
    "jammu and kashmir": "hills",
    "ladakh": "hills",
    "assam": "northeast",
    "meghalaya": "northeast",
    "manipur": "northeast",
    "mizoram": "northeast",
    "nagaland": "northeast",
    "tripura": "northeast",
    "arunachal pradesh": "northeast",
    "sikkim": "northeast",
}


def get_catalogue_crop(crop_id: str) -> Optional[Dict[str, Any]]:
    norm = (crop_id or "").strip().lower()
    if norm in CATALOGUE_BY_ID:
        return CATALOGUE_BY_ID[norm]
    if norm == "vegetables":
        return {
            "id": "vegetables",
            "nameEn": "Vegetables",
            "nameHi": "सब्जियां",
            "aliases": [],
            "category": "vegetables",
            "seasons": [R, K, Z],
            "stageGroup": "vegetables",
            "image": None,
            "frostSupported": True,
            "riskCrop": "vegetables",
            "thresholdRef": "Hackathon heuristic (vegetables family) — validate with ICAR/KVK",
        }
    return None


def suggest_crops_for_location(
    state: str = "",
    district: str = "",
    season: str = R,
) -> Dict[str, Any]:
    """Return 4–6 honest, non-binding crop suggestions based on state & season."""
    st_clean = (state or "").strip()
    zone = _STATE_TO_ZONE.get(st_clean.lower())
    if zone:
        ids = _REGIONAL_WINTER_SUGGESTIONS[zone][:6]
        label = f"Commonly grown seasonal crops in {st_clean}"
    else:
        ids = ["wheat", "potato", "mustard", "chickpea", "peas", "tomato"]
        label = "Commonly grown winter crops across India (regional data unavailable)"
    return {
        "cropIds": ids,
        "label": label,
        "sourceNote": "General agro-climatic suggestion only — not an official survey. Choose any crop from the full catalogue.",
    }
