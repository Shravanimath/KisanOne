/* KisanOne — Focused English/Hindi language helpers.
 * Strategy: simple English by default for navigation, buttons, labels, and settings;
 * Hindi prominently for warnings, recommended actions, important notifications, and voice.
 * No cluttered simultaneous bilingual sentences.
 */
(function (global) {
  "use strict";

  const STORAGE_KEY = "kisanone_lang";

  function getSavedLang() {
    try {
      const v = localStorage.getItem(STORAGE_KEY);
      if (v === "hi" || v === "en") return v;
    } catch (_) {}
    return "en";
  }

  function saveLang(lang) {
    try {
      localStorage.setItem(STORAGE_KEY, lang === "hi" ? "hi" : "en");
    } catch (_) {}
  }

  const STRINGS = {
    en: {
      nav_home: "Home",
      nav_farm: "My Farm",
      nav_alerts: "Alerts",
      nav_profile: "Profile",
      sign_in: "Sign in",
      get_started: "Get started",
      sign_out: "Sign out",
      try_demo: "Try demo mode",
      hero_title: "Know before frost strikes.",
      hero_sub: "Get crop-specific frost warnings for your fields and know how to protect your crops before a cold night.",
      benefit_1_t: "Early frost warnings",
      benefit_1_d: "Checked every evening before cold nights so you have time to act.",
      benefit_2_t: "Crop-specific advice",
      benefit_2_d: "Guidance tailored to what is growing in each field and its stage.",
      benefit_3_t: "Alerts you can understand",
      benefit_3_d: "Clear warnings in simple English or Hindi, with listen-aloud support.",
      tonight_glance: "Tonight at a glance",
      lowest_temp: "Lowest expected temp",
      peak_risk_time: "Highest-risk time",
      wind_cond: "Wind condition",
      confidence: "Forecast confidence",
      listen: "Listen to advice",
      stop: "Stop",
      replay: "Replay",
      view_details: "View details",
      your_fields: "Your fields and crops",
      no_urgent_title: "No significant frost risk estimated tonight",
      no_urgent_sub: "Forecasts can change overnight. Keep an eye on clear skies and check again if temperatures dip.",
      why_warning: "Why am I receiving this warning?",
      last_updated: "Last updated",
      back: "Back",
      cont: "Continue",
      cancel: "Cancel",
      save: "Save",
      edit: "Edit",
      add_field: "Add field",
      add_crop: "Add crop",
      add_another_crop: "Add another crop",
      manage_crops: "Manage crops",
      mark_harvested: "Mark harvested",
      demo_banner: "Demo Mode — Synthetic sample farm data. No real farmer records or alerts are affected.",
    },
    hi: {
      nav_home: "होम",
      nav_farm: "मेरा खेत",
      nav_alerts: "अलर्ट",
      nav_profile: "प्रोफ़ाइल",
      sign_in: "साइन इन",
      get_started: "शुरू करें",
      sign_out: "लॉग आउट",
      try_demo: "डेमो देखें",
      hero_title: "पाला पड़ने से पहले जानें।",
      hero_sub: "अपने हर खेत और फसल के लिए शाम को पाले की चेतावनी और सरल बचाव सलाह पाएं।",
      benefit_1_t: "समय पर चेतावनी",
      benefit_1_d: "ठंडी रात से पहले शाम को ही पाले का अनुमान ताकि तैयारी हो सके।",
      benefit_2_t: "फसल के अनुसार सलाह",
      benefit_2_d: "हर खेत की फसल और अवस्था के हिसाब से अलग सुरक्षा उपाय।",
      benefit_3_t: "आसान भाषा में अलर्ट",
      benefit_3_d: "सरल हिन्दी या अंग्रेज़ी में स्पष्ट सलाह, सुनने की सुविधा के साथ।",
      tonight_glance: "आज रात का मौसम",
      lowest_temp: "न्यूनतम अनुमानित तापमान",
      peak_risk_time: "सबसे ज़्यादा खतरे का समय",
      wind_cond: "हवा की स्थिति",
      confidence: "अनुमान का भरोसा",
      listen: "सलाह सुनें",
      stop: "रोकें",
      replay: "फिर से सुनें",
      view_details: "विवरण देखें",
      your_fields: "आपके खेत और फसलें",
      no_urgent_title: "आज रात पाले का बड़ा खतरा नहीं दिख रहा है",
      no_urgent_sub: "मौसम रात में बदल सकता है। साफ आसमान या अचानक ठंड होने पर फिर से जांच लें।",
      why_warning: "मुझे यह चेतावनी क्यों मिल रही है?",
      last_updated: "आखिरी अपडेट",
      back: "पीछे",
      cont: "आगे बढ़ें",
      cancel: "रद्द करें",
      save: "सेव करें",
      edit: "बदलें",
      add_field: "खेत जोड़ें",
      add_crop: "फसल जोड़ें",
      add_another_crop: "एक और फसल जोड़ें",
      manage_crops: "फसलें संभालें",
      mark_harvested: "कटाई हो गई",
      demo_banner: "डेमो मोड — यह नमूना डेटा है। इससे किसी असली किसान के रिकॉर्ड या अलर्ट पर असर नहीं पड़ता।",
    },
  };

  function t(key, lang) {
    const l = lang === "hi" ? "hi" : "en";
    return (STRINGS[l] && STRINGS[l][key]) || STRINGS.en[key] || key;
  }

  const RISK_META = {
    Low: {
      cls: "low",
      icon: "checkCircle",
      en: "Low risk",
      hi: "कम खतरा",
      headlineEn: "LOW FROST RISK TONIGHT",
      headlineHi: "आज रात पाले का कम खतरा",
    },
    Watch: {
      cls: "watch",
      icon: "info",
      en: "Watch",
      hi: "सावधान",
      headlineEn: "FROST WATCH TONIGHT",
      headlineHi: "आज रात पाले के प्रति सावधान रहें",
    },
    High: {
      cls: "high",
      icon: "alertTriangle",
      en: "High risk",
      hi: "अधिक खतरा",
      headlineEn: "HIGH FROST RISK TONIGHT",
      headlineHi: "आज रात पाले का अधिक खतरा",
    },
    Severe: {
      cls: "severe",
      icon: "alertOctagon",
      en: "Severe risk",
      hi: "गंभीर खतरा",
      headlineEn: "SEVERE FROST RISK TONIGHT",
      headlineHi: "आज रात पाले का गंभीर खतरा",
    },
    None: {
      cls: "low",
      icon: "sprout",
      en: "No active crops",
      hi: "कोई सक्रिय फसल नहीं",
      headlineEn: "NO ACTIVE CROPS",
      headlineHi: "कोई सक्रिय फसल नहीं",
    },
  };

  function riskMeta(label) {
    return RISK_META[label] || RISK_META.Low;
  }

  const WIND_HI = {
    Calm: "शांत हवा",
    "Light breeze": "हल्की हवा",
    Windy: "तेज़ हवा",
    Unknown: "अज्ञात",
  };

  const CONF_HI = {
    High: "उच्च",
    Medium: "मध्यम",
    Low: "कम",
  };

  const SKY_HI = {
    "Clear skies": "साफ आसमान",
    "Partly cloudy": "आंशिक बादल",
    Cloudy: "घने बादल",
    Unknown: "अज्ञात",
  };

  function windLabel(val, lang) {
    return lang === "hi" ? (WIND_HI[val] || val || "—") : (val || "—");
  }
  function confLabel(val, lang) {
    return lang === "hi" ? (CONF_HI[val] || val || "—") : (val || "—");
  }
  function skyLabel(val, lang) {
    return lang === "hi" ? (SKY_HI[val] || val || "—") : (val || "—");
  }

  // Fallback crop catalog if API /catalog hasn't loaded yet
  const DEFAULT_CROPS = [
    {
      id: "wheat", nameEn: "Wheat", nameHi: "गेहूं", season: "Rabi (Winter)",
      stages: [
        { id: "seedling", labelEn: "Seedling", labelHi: "शुरुआती पौध", descEn: "Young shoots just coming up" },
        { id: "growing", labelEn: "Growing", labelHi: "बढ़वार", descEn: "Green stems and leaves growing", mapsTo: "seedling" },
        { id: "flowering", labelEn: "Flowering", labelHi: "बाली / फूल आना", descEn: "Ears forming — more sensitive to frost" },
        { id: "mature", labelEn: "Ready for harvest", labelHi: "कटाई लायक", descEn: "Grains filling or turning golden" },
      ],
    },
    {
      id: "potato", nameEn: "Potato", nameHi: "आलू", season: "Rabi (Winter)",
      stages: [
        { id: "seedling", labelEn: "Seedling", labelHi: "शुरुआती पौध", descEn: "Tender young leaves — very sensitive" },
        { id: "growing", labelEn: "Growing", labelHi: "बढ़वार", descEn: "Leaves spreading across the row", mapsTo: "seedling" },
        { id: "tuber_bulking", labelEn: "Tuber development", labelHi: "कंद बनना", descEn: "Potatoes growing under the soil" },
        { id: "mature", labelEn: "Ready for harvest", labelHi: "खुदाई लायक", descEn: "Tubers ready soon" },
      ],
    },
    {
      id: "mustard", nameEn: "Mustard", nameHi: "सरसों", season: "Rabi (Winter)",
      stages: [
        { id: "seedling", labelEn: "Seedling", labelHi: "शुरुआती पौध", descEn: "Small young plants" },
        { id: "growing", labelEn: "Growing", labelHi: "बढ़वार", descEn: "Stems and leaves growing", mapsTo: "seedling" },
        { id: "flowering", labelEn: "Flowering", labelHi: "फूल और फली बनना", descEn: "Yellow blooms — frost-sensitive" },
        { id: "mature", labelEn: "Ready for harvest", labelHi: "कटाई लायक", descEn: "Pods filling and ripening" },
      ],
    },
    {
      id: "tomato", nameEn: "Tomato", nameHi: "टमाटर", season: "Rabi (Winter)",
      stages: [
        { id: "seedling", labelEn: "Seedling", labelHi: "नर्सरी / पौध", descEn: "Very tender — highest frost sensitivity" },
        { id: "growing", labelEn: "Growing", labelHi: "बढ़वार", descEn: "Branching before flowers", mapsTo: "seedling" },
        { id: "flowering", labelEn: "Flowering", labelHi: "फूल लगना", descEn: "Flowers forming — sensitive" },
        { id: "fruit_dev", labelEn: "Fruit development", labelHi: "फल बनना", descEn: "Green tomatoes growing", mapsTo: "flowering" },
        { id: "mature", labelEn: "Ready for harvest", labelHi: "तुड़ाई लायक", descEn: "Fruits ready to pick" },
      ],
    },
    {
      id: "peas", nameEn: "Peas", nameHi: "मटर", season: "Rabi (Winter)",
      stages: [
        { id: "seedling", labelEn: "Seedling", labelHi: "शुरुआती पौध", descEn: "Young sprouting vines" },
        { id: "growing", labelEn: "Growing", labelHi: "बढ़वार", descEn: "Vines spreading", mapsTo: "seedling" },
        { id: "flowering", labelEn: "Flowering", labelHi: "फूल और फली आना", descEn: "Flowers & soft pods — sensitive" },
        { id: "mature", labelEn: "Ready for harvest", labelHi: "तुड़ाई लायक", descEn: "Full pods ready to pick" },
      ],
    },
    {
      id: "vegetables", nameEn: "Other vegetables", nameHi: "अन्य सब्जियां", season: "Rabi (Winter)",
      stages: [
        { id: "seedling", labelEn: "Seedling", labelHi: "नर्सरी / पौध", descEn: "Chilli, brinjal or tender nursery" },
        { id: "growing", labelEn: "Growing", labelHi: "बढ़वार", descEn: "Leafy & stem growth", mapsTo: "seedling" },
        { id: "flowering", labelEn: "Flowering / Fruit set", labelHi: "फूल और फल लगना", descEn: "Blooms & young fruits — sensitive" },
        { id: "mature", labelEn: "Ready for harvest", labelHi: "तुड़ाई लायक", descEn: "Produce ready to harvest" },
      ],
    },
  ];

  global.KisanI18n = {
    getSavedLang,
    saveLang,
    t,
    riskMeta,
    windLabel,
    confLabel,
    skyLabel,
    DEFAULT_CROPS,
  };
})(window);
