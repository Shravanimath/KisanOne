/* KisanOne — Production-quality agricultural frost early-warning SPA.
 * Palette: #226F54 / #87C38F / #F4F0BB / #43291F / #DA2C38
 * Wide responsive layout (92% desktop width up to 1520px).
 * Language switches live ONLY inside agricultural advice & alert cards.
 */
(function () {
  "use strict";

  const { icon, brandMark } = window.KisanIcons;
  const { windLabel, confLabel, skyLabel } = window.KisanI18n;
  const API = window.KisanAPI;
  const Voice = window.KisanVoice;
  const MapHelper = window.KisanMap;

  const CropArt = window.KisanCropArt || { thumbSvg: () => "", cardSvg: () => "" };

  function cropCategoryOf(cropId) {
    const id = String(cropId || "").toLowerCase();
    const hit = (state.catalog && state.catalog.crops || []).find((c) => c.id === id);
    return (hit && hit.category) || (id === "wheat" ? "cereals" : id === "mustard" ? "oilseeds" : id === "potato" || id === "tomato" || id === "peas" || id === "vegetables" ? "vegetables" : "other");
  }

  function cropCardArtHtml(cropId, label) {
    return CropArt.cardSvg(cropId, cropCategoryOf(cropId), label || cropId);
  }

  function cropThumbArtHtml(cropId, category, label) {
    return CropArt.thumbSvg(cropId, category || cropCategoryOf(cropId), label || cropId);
  }

  const RISK_UI = {
    Low: { cls: "low", icon: "checkCircle", label: "Low risk", hi: "कम खतरा" },
    Watch: { cls: "watch", icon: "info", label: "Watch", hi: "सावधान" },
    High: { cls: "high", icon: "alertTriangle", label: "High risk", hi: "अधिक खतरा" },
    Severe: { cls: "severe", icon: "alertOctagon", label: "Severe risk", hi: "गंभीर खतरा" },
    Unavailable: { cls: "unavailable", icon: "info", label: "Risk unavailable", hi: "उपलब्ध नहीं" },
    Unsupported: { cls: "unsupported", icon: "info", label: "Monitoring N/A", hi: "मॉनिटरिंग उपलब्ध नहीं" },
    None: { cls: "unavailable", icon: "sprout", label: "No active crops", hi: "कोई फसल नहीं" },
  };

  function rUi(label) {
    return RISK_UI[label] || RISK_UI.Unavailable;
  }

  function badgeHtml(label) {
    const u = rUi(label);
    return `<span class="risk-badge risk-${u.cls}">${icon(u.icon, 14)}<span>${esc(u.label)}</span></span>`;
  }

  const state = {
    catalog: {
      crops: [],
      categories: [],
      stageGroups: {},
      seasons: [],
      seasonOptions: [],
      capabilities: { sampleDataMode: false, emailAlertsAvailable: false, bedrockEnabled: false, pollyEnabled: false },
    },
    cropPicker: {
      search: "",
      category: "all",
      showMoreCats: false,
      showOtherInput: false,
      customName: "",
      suggestions: null,
      suggestionsKey: "",
    },
    account: null,
    riskData: null,
    weatherLoading: false,
    alerts: [],
    adviceLang: "hi", // remembered preference inside advice/alert sections only
    alertLangs: {},   // per-alert inline language toggle override
    nextRoute: null,  // remembers target page if user clicks My Fields/Profile before signing in
    homeFieldFilter: "all", // all | attention | low
    farmSeasonFilter: "all",
    fieldDetailCropIdx: 0,
    reg: null,
    fieldEditor: null,
  };
  state.reg = createRegState();

  let activePicker = null;
  let activeOverviewMap = null;
  let activeChart = null;
  let toastTimer = null;

  const India = window.KisanIndia;

  function createRegState() {
    return {
      fullName: "",
      email: "",
      password: "",
      state: "",
      city: "",
      village: "",
      error: "",
      fieldErrors: {},
      saving: false,
    };
  }

  /* ------------------------------------------------------------------------ */
  /* Accessible Inline Validation Helpers                                     */
  /* ------------------------------------------------------------------------ */
  function prefersReducedMotion() {
    try {
      return Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    } catch (_) {
      return false;
    }
  }

  function errIdFor(key) {
    return "err-" + String(key || "").replace(/[^a-zA-Z0-9_-]/g, "-");
  }

  function fieldErrHtml(errors, key) {
    const msg = errors && errors[key];
    if (!msg) return "";
    return `<div id="${errIdFor(key)}" class="field-error-msg" role="alert" data-err-for="${esc(key)}">${icon("alertTriangle", 14)}<span>${esc(msg)}</span></div>`;
  }

  function validationSummaryHtml(errors, targetId, serverError, retryBtnId) {
    const keys = Object.keys(errors || {}).filter((k) => errors[k]);
    if (serverError && !keys.length) {
      return `<div class="validation-summary" role="alert">
        <span class="row-wrap" style="gap:6px;">${icon("alertOctagon", 16)} <span>${esc(serverError)}</span></span>
        ${retryBtnId ? `<button id="${retryBtnId}" type="button" class="validation-summary-btn">Retry</button>` : ""}
      </div>`;
    }
    if (!keys.length) return "";
    const label = keys.length === 1
      ? "Please correct the highlighted field."
      : `Please correct the ${keys.length} highlighted fields.`;
    return `<div class="validation-summary" role="alert" data-val-summary="${esc(targetId || "form")}">
      <span class="row-wrap" style="gap:6px;">${icon("alertOctagon", 16)} <span>${esc(label)}</span></span>
      <button type="button" class="validation-summary-btn" data-jump-next-err="1">Go to error</button>
    </div>`;
  }

  function scrollAndFocusError(el) {
    if (!el) return;
    // Automatically expand any collapsed ancestor <details> so hidden errors become visible
    let node = el;
    while (node && node.parentElement) {
      if (node.tagName === "DETAILS" && !node.open) node.open = true;
      node = node.parentElement;
    }
    // Calculate sticky header height so the invalid field is never hidden behind the navbar
    const hdr = document.querySelector(".site-header");
    const offset = (hdr && hdr.getBoundingClientRect ? hdr.getBoundingClientRect().height : 72) + 22;
    try {
      const rect = el.getBoundingClientRect();
      const targetTop = Math.max(0, (window.scrollY || window.pageYOffset || 0) + rect.top - offset);
      if (typeof window.scrollTo === "function") {
        window.scrollTo({ top: targetTop, behavior: prefersReducedMotion() ? "auto" : "smooth" });
      } else if (typeof el.scrollIntoView === "function") {
        el.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "center" });
      }
    } catch (_) {}
    if (typeof el.focus === "function") {
      try { el.focus({ preventScroll: true }); } catch (_) {}
    }
  }

  function findErrorTarget(errorKey) {
    const k = String(errorKey || "");
    // Direct DOM match via data-err-target attribute
    const direct = document.querySelector(`[data-err-target="${k}"]`);
    if (direct) return direct;
    // Match by standard ID mapping
    const map = {
      fullName: ["reg-name", "p-name"],
      email: ["reg-email", "login-email"],
      password: ["reg-pw", "login-pw"],
      state: ["reg-state", "fe-state"],
      city: ["reg-city", "fe-district"],
      village: ["reg-village", "fe-village"],
      name: ["fe-name"],
      location: ["fe-map"],
      manualAreaAcres: ["fe-manual-area"],
      crops: ["cp-search", "fe-crops-section"],
    };
    const ids = map[k] || [];
    for (const id of ids) {
      const el = document.getElementById(id);
      if (el) return el;
    }
    const cropMatch = /^crops\.(\d+)\.(\w+)$/.exec(k);
    if (cropMatch) {
      const [, idx, field] = cropMatch;
      const inp = document.querySelector(`[data-cr-idx="${idx}"][data-cr-field="${field}"]`);
      if (inp) return inp;
      const card = document.querySelector(`[data-crop-row="${idx}"]`);
      if (card) return card;
    }
    return document.getElementById(errIdFor(k));
  }

  function scrollToFirstError(errors, startKey) {
    const keys = Object.keys(errors || {}).filter((k) => errors[k]);
    if (!keys.length) return null;
    let ordered = keys
      .map((k) => ({ key: k, el: findErrorTarget(k) }))
      .filter((x) => x.el);
    // Sort by visual page order using compareDocumentPosition when available
    if (ordered.length > 1) {
      ordered.sort((a, b) => {
        if (a.el === b.el) return 0;
        if (typeof a.el.compareDocumentPosition === "function") {
          const pos = a.el.compareDocumentPosition(b.el);
          if (pos & 4) return -1;
          if (pos & 2) return 1;
        }
        return 0;
      });
    }
    if (!ordered.length) return null;
    let pick = ordered[0];
    if (startKey) {
      const curIdx = ordered.findIndex((x) => x.key === startKey);
      if (curIdx >= 0) pick = ordered[(curIdx + 1) % ordered.length];
    }
    scrollAndFocusError(pick.el);
    return pick.key;
  }

  function clearInlineErrorDom(errKey, inputEl) {
    const msgEl = document.getElementById(errIdFor(errKey));
    if (msgEl && msgEl.parentNode) msgEl.parentNode.removeChild(msgEl);
    if (inputEl) {
      inputEl.classList.remove("is-invalid");
      inputEl.removeAttribute("aria-invalid");
      inputEl.removeAttribute("aria-describedby");
      const wrap = inputEl.closest ? inputEl.closest(".field-invalid") : null;
      if (wrap) wrap.classList.remove("field-invalid");
      const card = inputEl.closest ? inputEl.closest(".crop-detail-card") : null;
      if (card && !card.querySelector(".field-error-msg")) card.classList.remove("has-error");
    }
  }

  function updateSummaryCountDom(errors) {
    const sum = document.querySelector("[data-val-summary]");
    if (!sum) return;
    const keys = Object.keys(errors || {}).filter((k) => errors[k]);
    if (!keys.length) {
      sum.style.display = "none";
      return;
    }
    sum.style.display = "";
    const txt = keys.length === 1
      ? "Please correct the highlighted field."
      : `Please correct the ${keys.length} highlighted fields.`;
    const span = sum.querySelector("span > span");
    if (span) span.textContent = txt;
  }

  function invalidAttrs(errors, key) {
    if (!errors || !errors[key]) return "";
    return `aria-invalid="true" aria-describedby="${errIdFor(key)}"`;
  }

  function validateFieldEditorModel(m) {
    const errs = {};
    if (!Number.isFinite(Number(m.lat)) || !Number.isFinite(Number(m.lng)) || Math.abs(Number(m.lat)) > 90 || Math.abs(Number(m.lng)) > 180) {
      errs.location = "Please select the field location on the map.";
    }
    if (!String(m.fieldName || "").trim()) {
      errs.name = "Please enter a name for this field.";
    }
    if (!String(m.state || "").trim()) {
      errs.state = "Please select a state.";
    }
    if (!String(m.village || "").trim()) {
      errs.village = "Please enter the village or locality.";
    }
    if (String(m.manualAreaAcres || "").trim() !== "") {
      const ma = Number(m.manualAreaAcres);
      if (!Number.isFinite(ma) || ma <= 0 || ma > 10000) {
        errs.manualAreaAcres = "Please enter a valid field area in acres.";
      }
    }
    if (!Array.isArray(m.crops) || !m.crops.length) {
      errs.crops = "Please select at least one crop.";
    } else {
      const seenActive = new Set();
      m.crops.forEach((c, idx) => {
        if (c.isCustom && !String(c.customCropName || "").trim()) {
          errs[`crops.${idx}.customCropName`] = "Please enter a name for your custom crop.";
        }
        if (!String(c.stage || "").trim()) {
          errs[`crops.${idx}.stage`] = "Please select a growth stage (or 'Not sure').";
        }
        if (!String(c.season || "").trim()) {
          errs[`crops.${idx}.season`] = "Please select a growing season.";
        } else if ((c.status || "active") === "active") {
          const dupKey = `${c.isCustom ? `custom:${String(c.customCropName || "").trim().toLowerCase()}` : c.crop}|${String(c.season).trim().toLowerCase()}`;
          if (seenActive.has(dupKey)) {
            errs[`crops.${idx}.season`] = "This crop is already added for the same growing season.";
          } else {
            seenActive.add(dupKey);
          }
        }
        if (c.sowingDate && c.expectedHarvestDate && c.expectedHarvestDate < c.sowingDate) {
          errs[`crops.${idx}.expectedHarvestDate`] = "Harvest date cannot be earlier than planting date.";
        }
      });
    }
    return errs;
  }

  function validateRegisterModel(r) {
    const errs = {};
    if (String(r.fullName || "").trim().length < 2) errs.fullName = "Please enter your full name.";
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(String(r.email || "").trim())) errs.email = "Please enter a valid email address.";
    if (String(r.password || "").length < 8) errs.password = "Password must be at least 8 characters long.";
    if (!String(r.state || "").trim()) errs.state = "Please select your state.";
    if (!String(r.city || "").trim()) errs.city = "Please enter your city or district.";
    if (!String(r.village || "").trim()) errs.village = "Please enter your village or locality.";
    return errs;
  }

  function validateLoginModel(email, password) {
    const errs = {};
    const e = String(email || "").trim();
    if (!e || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(e)) errs.email = "Please enter a valid email address.";
    if (!String(password || "")) errs.password = "Please enter your password.";
    return errs;
  }

  function getStageOptionsForCrop(cropDef) {
    const grp = (cropDef && cropDef.stageGroup) || "default";
    const groups = (state.catalog && state.catalog.stageGroups) || {};
    if (Array.isArray(groups[grp]) && groups[grp].length) return groups[grp];
    if (cropDef && Array.isArray(cropDef.stages) && cropDef.stages.length) {
      return [...cropDef.stages, { id: "not_sure", labelEn: "Not sure", labelHi: "पक्का नहीं पता", mapsTo: "flowering" }];
    }
    return [
      { id: "seedling", labelEn: "Seedling", labelHi: "पौध अवस्था", mapsTo: "seedling" },
      { id: "vegetative", labelEn: "Vegetative growth", labelHi: "बढ़वार", mapsTo: "seedling" },
      { id: "flowering", labelEn: "Flowering", labelHi: "फूल आना", mapsTo: "flowering" },
      { id: "maturity", labelEn: "Maturity / Harvest-ready", labelHi: "कटाई लायक", mapsTo: "mature" },
      { id: "not_sure", labelEn: "Not sure", labelHi: "पक्का नहीं पता", mapsTo: "flowering" },
    ];
  }

  function newCropRow(cropId, customName) {
    const isCustom = cropId === "custom";
    const def = isCustom ? null : (state.catalog.crops.find((c) => c.id === cropId) || getCropDef(cropId));
    return {
      crop: isCustom ? "custom" : (def ? def.id : cropId),
      customCropName: isCustom ? String(customName || "").trim() : "",
      isCustom,
      stage: "",          // Intentionally EMPTY — farmer must explicitly confirm stage (or Not sure)
      stageDisplay: "",
      season: "",         // Intentionally EMPTY — farmer must explicitly choose season
      variety: "",
      sowingDate: "",
      expectedHarvestDate: "",
      areaOccupied: "",
      notes: "",
      status: "active",
    };
  }

  function esc(val) {
    return String(val == null ? "" : val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function toast(msg) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 4000);
  }

  function getCropDef(cropId) {
    const id = String(cropId || "").toLowerCase();
    return state.catalog.crops.find((c) => c.id === id) || state.catalog.crops[0];
  }

  function cropTitle(cropId) {
    const d = state.catalog.crops.find((c) => c.id === String(cropId || "").toLowerCase());
    return d ? `${d.nameEn} / ${d.nameHi}` : String(cropId || "");
  }

  function cropEn(cropId) {
    const d = state.catalog.crops.find((c) => c.id === String(cropId || "").toLowerCase());
    return d ? d.nameEn : String(cropId || "");
  }

  function istGreeting(firstName) {
    let hour = 18;
    try {
      const hrStr = new Intl.DateTimeFormat("en-IN", { hour: "numeric", hour12: false, timeZone: "Asia/Kolkata" }).format(new Date());
      hour = parseInt(hrStr, 10);
    } catch (_) {}
    const part = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
    return `${part}, ${firstName}.`;
  }

  function fmtDateToday() {
    try {
      return new Date().toLocaleDateString("en-IN", {
        weekday: "long",
        day: "numeric",
        month: "long",
        year: "numeric",
        timeZone: "Asia/Kolkata",
      });
    } catch (_) {
      return "";
    }
  }

  function fmtIstTime(iso) {
    if (!iso) return "";
    try {
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return "";
      return d.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata" }) + " IST";
    } catch (_) {
      return "";
    }
  }

  function fmtDateTime(iso) {
    if (!iso) return "";
    try {
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return "";
      return d.toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata" }) + " IST";
    } catch (_) {
      return "";
    }
  }

  function cleanup() {
    Voice.stop();
    if (activePicker) { activePicker.destroy(); activePicker = null; }
    if (activeOverviewMap) { activeOverviewMap.destroy(); activeOverviewMap = null; }
    if (activeChart) { try { activeChart.destroy(); } catch (_) {} activeChart = null; }
  }

  function parseRoute() {
    const raw = (window.location.hash || "#/").replace(/^#/, "") || "/";
    const [p] = raw.split("?");
    const seg = p.split("/").filter(Boolean);
    if (!seg.length) return { name: "landing" };
    if (seg[0] === "login") return { name: "login" };
    if (seg[0] === "register") return { name: "register" };
    if (seg[0] === "home") return { name: "home" };
    if (seg[0] === "farm" && seg[1] === "new") return { name: "field-editor", mode: "create" };
    if (seg[0] === "farm" && seg[1] && seg[2] === "edit") return { name: "field-editor", mode: "edit", fieldId: decodeURIComponent(seg[1]) };
    if (seg[0] === "farm" && seg[1]) return { name: "field-detail", fieldId: decodeURIComponent(seg[1]) };
    if (seg[0] === "farm") return { name: "farm" };
    if (seg[0] === "alerts") return { name: "alerts" };
    if (seg[0] === "profile") return { name: "profile" };
    return { name: state.account ? "home" : "landing" };
  }

  function go(path) {
    const target = path.startsWith("#") ? path : `#${path}`;
    if (window.location.hash === target) render();
    else window.location.hash = target;
  }

  async function loadCatalog() {
    try {
      const data = await API.request("/catalog");
      if (Array.isArray(data.crops) && data.crops.length) state.catalog.crops = data.crops;
      if (Array.isArray(data.categories)) state.catalog.categories = data.categories;
      if (data.stageGroups) state.catalog.stageGroups = data.stageGroups;
      if (Array.isArray(data.seasons) && data.seasons.length) state.catalog.seasons = data.seasons;
      if (Array.isArray(data.seasonOptions)) state.catalog.seasonOptions = data.seasonOptions;
      if (data.capabilities) state.catalog.capabilities = data.capabilities;
    } catch (_) {
      state.catalog.crops = state.catalog.crops || [];
    }
  }

  async function loadRegionalSuggestions(stName, distName) {
    const key = `${stName || ""}|${distName || ""}`;
    if (state.cropPicker.suggestionsKey === key && state.cropPicker.suggestions) return;
    try {
      const q = `?state=${encodeURIComponent(stName || "")}&district=${encodeURIComponent(distName || "")}`;
      const data = await API.request(`/crop-suggestions${q}`);
      state.cropPicker.suggestions = data;
      state.cropPicker.suggestionsKey = key;
    } catch (_) {
      state.cropPicker.suggestions = null;
    }
  }

  async function loadSession() {
    if (!API.getToken()) { state.account = null; return; }
    try {
      const me = await API.request("/me");
      state.account = me.account;
      const pref = (me.account.alertPreferences && me.account.alertPreferences.language) || me.account.preferredLanguage;
      if (pref === "hi" || pref === "en") state.adviceLang = pref;
    } catch (_) {
      API.setToken("");
      state.account = null;
    }
  }

  async function loadFarmerData() {
    if (!state.account) return;
    // Fast non-blocking path: fetch fields + alerts straight from DB first so
    // the dashboard renders immediately with skeleton weather loaders!
    const [fieldsResp, alertsResp] = await Promise.all([
      API.request("/fields"),
      API.request("/my-alerts"),
    ]);
    state.alerts = alertsResp.alerts || [];
    if (!state.riskData || !state.riskData.lastUpdated) {
      state.riskData = {
        account: state.account,
        fields: (fieldsResp.fields || []).map((f) => Object.assign({}, f, { highestRiskLabel: f.activeCropCount > 0 ? "Loading" : "None" })),
        plantings: [],
        mostUrgent: null,
        lastUpdated: null,
      };
    }
    state.weatherLoading = true;
    const activeRoute = parseRoute().name;
    if (["landing", "home", "farm"].includes(activeRoute)) render();

    try {
      const riskResp = await API.request("/my-risk");
      state.riskData = riskResp;
    } finally {
      state.weatherLoading = false;
    }
  }

  function refreshWeatherInBackground() {
    if (!state.account) return;
    if (state._wxRefreshInFlight) return;
    state._wxRefreshInFlight = true;
    state.weatherLoading = true;
    API.request("/my-risk")
      .then((riskResp) => {
        state.riskData = riskResp;
      })
      .catch((err) => {
        if (state.riskData) {
          state.riskData.weatherError = err.message || "Weather temporarily unavailable";
          state.riskData.fields = (state.riskData.fields || []).map((f) =>
            f.highestRiskLabel === "Loading" ? Object.assign({}, f, { highestRiskLabel: "Unavailable" }) : f
          );
        }
      })
      .finally(() => {
        state.weatherLoading = false;
        state._wxRefreshInFlight = false;
        const rn = parseRoute().name;
        if (["landing", "home", "farm", "field-detail", "alerts", "profile"].includes(rn)) render();
      });
  }

  function saveAdviceLangPref(lang) {
    state.adviceLang = lang === "en" ? "en" : "hi";
    if (state.account) {
      const prefs = Object.assign({}, state.account.alertPreferences || {}, { language: state.adviceLang });
      API.request("/me", { method: "PUT", body: { preferredLanguage: state.adviceLang, alertPreferences: prefs } })
        .then((r) => { if (r.account) state.account = r.account; })
        .catch(() => {});
    }
  }

  /* ------------------------------------------------------------------------ */
  /* Shell Chrome (NO global language toggle in navbar!)                      */
  /* ------------------------------------------------------------------------ */
  function renderShell(routeName, innerHtml, opts) {
    const o = opts || {};
    const signedIn = Boolean(state.account);
    const authed = signedIn;
    const unread = signedIn ? (state.alerts || []).filter((a) => !a.read).length : 0;
    const isHomeActive = routeName === "home" || routeName === "landing";
    const first = signedIn ? String(state.account.fullName || "Farmer").split(/\s+/)[0] : "";
    const initial = first ? first.slice(0, 1).toUpperCase() : "F";

    const desktopNav = authed
      ? `<nav class="desktop-nav" aria-label="Main navigation">
          <a class="nav-link ${isHomeActive ? "active" : ""}" href="#/">${icon("home", 17)} Home</a>
          <a class="nav-link ${routeName === "farm" || routeName.startsWith("field") ? "active" : ""}" href="#/farm">${icon("farm", 17)} My Farm</a>
          <a class="nav-link ${routeName === "alerts" ? "active" : ""}" href="#/alerts">${icon("bell", 17)} Alerts${unread ? ` <span class="nav-badge">${unread}</span>` : ""}</a>
          <a class="nav-link ${routeName === "profile" ? "active" : ""}" href="#/profile">${icon("user", 17)} Profile</a>
        </nav>`
      : "";

    const headerActions = signedIn
      ? `<a href="#/profile" class="header-avatar-link" aria-label="Open profile for ${esc(state.account.fullName || "Farmer")}">
           <span class="header-avatar-circle" aria-hidden="true">${esc(initial)}</span>
           <span class="header-avatar-name">${esc(first)}</span>
         </a>`
      : `<a href="#/login" class="btn btn-ghost btn-sm">Sign In</a>
         <a href="#/register" class="btn btn-primary btn-sm">Get Started</a>`;

    const bottomNav = authed
      ? `<nav class="bottom-nav" aria-label="Mobile navigation">
          <a class="bnav-item ${isHomeActive ? "active" : ""}" href="#/">${icon("home", 20)}<span>Home</span></a>
          <a class="bnav-item ${routeName === "farm" || routeName.startsWith("field") ? "active" : ""}" href="#/farm">${icon("farm", 20)}<span>My Farm</span></a>
          <a class="bnav-item ${routeName === "alerts" ? "active" : ""}" href="#/alerts">${icon("bell", 20)}${unread ? '<span class="bnav-dot"></span>' : ""}<span>Alerts</span></a>
          <a class="bnav-item ${routeName === "profile" ? "active" : ""}" href="#/profile">${icon("user", 20)}<span>Profile</span></a>
        </nav>`
      : "";

    document.getElementById("app-root").innerHTML = `
      <header class="site-header">
        <div class="header-inner">
          <a class="brand-link" href="#/">${brandMark(30)}<span>KisanOne</span></a>
          ${desktopNav}
          <div class="header-actions">${headerActions}</div>
        </div>
      </header>
      <main id="app-main" class="app-main ${o.isFullBleed ? "landing-main" : ""} ${authed ? "" : "public-main"}">
        ${innerHtml}
      </main>
      ${bottomNav}
    `;

    if (o.isLanding) {
      document.querySelectorAll("[data-scroll-to]").forEach((link) => {
        link.addEventListener("click", (e) => {
          e.preventDefault();
          const target = document.getElementById(link.getAttribute("data-scroll-to"));
          if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
        });
      });
    }
  }

  /* ------------------------------------------------------------------------ */
  /* Public Landing Page (#/) — AURI Editorial Service Layout                 */
  /* ------------------------------------------------------------------------ */
  function renderLanding() {
    const html = `
      <section class="auri-hero" aria-label="KisanOne frost protection">
        <img class="auri-hero-bg" src="assets/hero-farmland.jpg" alt="North Indian green wheat and mustard farmland in crisp winter morning mist" loading="eager" />
        <div class="auri-hero-scrim" aria-hidden="true"></div>
        <div class="auri-hero-inner">
          <div class="auri-breadcrumb">KisanOne <span>/</span> Winter Frost Protection</div>
          <h1 class="auri-hero-title">हर फसल की सुरक्षा, हर किसान का भरोसा</h1>
          <p class="auri-hero-en">Protect your crops before frost arrives.</p>
          <p class="auri-hero-sub">
            Crop-specific evening frost warnings tailored to your fields, showing when overnight cooling will peak and what practical steps you can take before dawn.
          </p>
          <div class="auri-hero-actions">
            <a href="#/register" class="btn btn-cream">Get Started ${icon("arrowRight", 16)}</a>
            <a href="#/login" class="btn btn-outline-light">Sign In</a>
          </div>
        </div>
      </section>

      <section id="lp-overview" class="auri-band auri-band-white">
        <div class="wrap auri-overview-grid">
          <div>
            <span class="auri-kicker">Why It Matters</span>
            <h2 class="auri-h2">One cold winter night can undo months of work.</h2>
            <p class="auri-lead">
              A standard weather app might show 3°C overnight and look harmless. Under clear skies and dead-calm winds, radiative frost (<em>paala</em>) pulls leaf and ground temperatures 3 to 4°C colder — right below the freezing threshold for tender potato, mustard, and tomato crops.
            </p>
            <p class="auri-lead">
              KisanOne evaluates your exact field location, crop type, and sensitive growth stage every evening so you receive one calm, actionable warning in time to act before nightfall.
            </p>
            <a href="#/register" class="auri-text-link">Create your farmer account ${icon("arrowRight", 16)}</a>
          </div>
          <div class="auri-photo-accent">
            <img src="assets/hero-farmer.jpg" alt="Indian farmer walking along an earthen path between young wheat and blooming mustard fields" loading="lazy" />
          </div>
        </div>
      </section>

      <section id="lp-capabilities" class="auri-band auri-band-cream">
        <div class="wrap">
          <span class="auri-kicker">Core Capabilities</span>
          <h2 class="auri-h2">Practical tools built for tonight's decision</h2>
          <p class="auri-lead">Focused strictly on winter frost early warning — no cluttered dashboards or unrelated marketplace noise.</p>

          <div class="auri-cap-grid">
            <article class="auri-cap-card">
              <div class="auri-cap-img">${CropArt.cardSvg("wheat", "cereals", "Wheat field illustration")}</div>
              <div class="auri-cap-body">
                <span class="auri-cap-num">01 · Land Mapping</span>
                <h3>Field &amp; Boundary Mapping</h3>
                <p>Search your village, drop a pin, or draw editable field boundaries across Road and Satellite map views with live area estimates.</p>
              </div>
            </article>

            <article class="auri-cap-card">
              <div class="auri-cap-img">${CropArt.cardSvg("potato", "vegetables", "Potato crop illustration")}</div>
              <div class="auri-cap-body">
                <span class="auri-cap-num">02 · Frost Engine</span>
                <h3>Crop-Specific Frost Risk</h3>
                <p>Deterministic radiative-cooling checks compare estimated leaf temperature against crop and growth-stage thresholds for potato, mustard, wheat, tomato, and peas.</p>
              </div>
            </article>

            <article class="auri-cap-card">
              <div class="auri-cap-img">${CropArt.cardSvg("mustard", "oilseeds", "Mustard crop illustration")}</div>
              <div class="auri-cap-body">
                <span class="auri-cap-num">03 · Evening Guidance</span>
                <h3>Bilingual Protection Advice</h3>
                <p>Every warning shows risk level, peak cold hour, and reviewed protective steps. Switch between English and Hindi right inside any advice card.</p>
              </div>
            </article>

            <article class="auri-cap-card">
              <div class="auri-cap-img">${CropArt.cardSvg("tomato", "vegetables", "Tomato crop illustration")}</div>
              <div class="auri-cap-body">
                <span class="auri-cap-num">04 · Accessibility</span>
                <h3>Voice-Ready Alerts</h3>
                <p>Listen to advisories aloud using browser text-to-speech with play/pause/stop controls and honest Hindi voice detection — no paid hardware needed.</p>
              </div>
            </article>
          </div>
        </div>
      </section>

      <section id="lp-steps" class="auri-band auri-band-neutral">
        <div class="wrap auri-split-steps">
          <div>
            <span class="auri-kicker">Getting Started</span>
            <h2 class="auri-h2">Ready for tonight in three steps</h2>
            <p class="auri-lead">Register your farm once, manage multiple crops across seasons, and check evening risk whenever temperatures drop.</p>
            <div style="margin-top:24px;">
              <a href="#/register" class="btn btn-primary">Create Farmer Account ${icon("arrowRight", 16)}</a>
            </div>
          </div>
          <div class="auri-step-rows">
            <div class="auri-step-row">
              <div class="auri-step-idx">01</div>
              <div>
                <h3>Add your farm and crops together</h3>
                <p>Pick your actual farmland location on the map, optionally draw field boundaries, and add every active crop growing inside that field in one unified step.</p>
              </div>
            </div>
            <div class="auri-step-row">
              <div class="auri-step-idx">02</div>
              <div>
                <h3>Monitor tonight's frost risk</h3>
                <p>Your personalized dashboard ranks your fields highest-risk first, pairing an interactive map with overnight air temperature, estimated leaf temperature, and wind conditions.</p>
              </div>
            </div>
            <div class="auri-step-row">
              <div class="auri-step-idx">03</div>
              <div>
                <h3>Act before peak cold hours</h3>
                <p>Read or listen to calm Hindi/English guidance on when cooling peaks and what practical steps apply — light evening irrigation, straw cover, or protecting young nurseries.</p>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section class="auri-band auri-band-green">
        <div class="wrap auri-cta-band-inner">
          <div>
            <span class="auri-kicker auri-kicker-cream">Protect Tonight</span>
            <h2>Get live frost alerts for your own fields.</h2>
            <p>Add your farm coordinates and active crops to see real hourly weather forecasts from Open-Meteo and crop-specific overnight frost risk.</p>
          </div>
          <div class="row-wrap">
            <a href="#/register" class="btn btn-cream">Get Started ${icon("arrowRight", 16)}</a>
            <a href="#/login" class="btn btn-outline-light">Sign In</a>
          </div>
        </div>
      </section>

      <section id="lp-faq" class="auri-band auri-band-white">
        <div class="wrap auri-faq-grid">
          <div>
            <span class="auri-kicker">Common Questions</span>
            <h2 class="auri-h2">Frequently Asked Questions</h2>
            <p class="auri-lead">Clear, honest answers about how KisanOne estimates frost risk and what it can and cannot guarantee.</p>
          </div>
          <div class="auri-faq-list">
            <details class="auri-faq-item" open>
              <summary><span>Why can frost damage crops when a weather app says 3°C?</span><span class="auri-faq-plus" aria-hidden="true">+</span></summary>
              <p>Standard weather forecasts measure 2-meter air temperature. On clear, calm winter nights, soil and crop leaves radiate heat directly to the sky and can drop 3–4°C colder than the surrounding air — causing frost injury (<em>paala</em>) even above 0°C air temperature.</p>
            </details>
            <details class="auri-faq-item">
              <summary><span>Which crops and growth stages are supported?</span><span class="auri-faq-plus" aria-hidden="true">+</span></summary>
              <p>KisanOne currently supports winter frost heuristics for <strong>Potato</strong>, <strong>Mustard</strong>, <strong>Wheat</strong>, <strong>Tomato</strong>, <strong>Peas</strong>, and other tender vegetables across seedling, growing, flowering/tuber development, and harvest-ready stages. Unsupported crops are never given fabricated scores.</p>
            </details>
            <details class="auri-faq-item">
              <summary><span>Are frost scores guaranteed probabilities of crop damage?</span><span class="auri-faq-plus" aria-hidden="true">+</span></summary>
              <p>No. Radiative cooling offsets and crop thresholds in KisanOne are transparent heuristic estimates for early-warning guidance. Always validate decisions with ICAR guidelines or your local Krishi Vigyan Kendra (KVK) agriculture officer.</p>
            </details>
            <details class="auri-faq-item">
              <summary><span>Does KisanOne require paid SMS or farm sensors?</span><span class="auri-faq-plus" aria-hidden="true">+</span></summary>
              <p>No hardware sensors are required. Forecasts use live hourly weather data, voice playback works right inside your browser, and optional email frost alerts are sent after email confirmation. SMS and WhatsApp are not currently available.</p>
            </details>
          </div>
        </div>
      </section>

      <footer class="auri-footer">
        <div class="wrap">
          <div class="auri-footer-grid">
            <div>
              <div class="row-wrap" style="color:#FFFFFF;font-family:var(--font-head);font-weight:800;font-size:1.18rem;margin-bottom:10px;">
                ${brandMark(28)}<span>KisanOne</span>
              </div>
              <p style="margin:0;max-width:44ch;font-size:0.9rem;color:rgba(255,255,255,0.8);line-height:1.6;">
                Personalized winter frost early-warning platform helping Indian farmers protect vulnerable crops before cold nights arrive.
              </p>
            </div>
            <div>
              <h4>Platform</h4>
              <ul>
                <li><a href="#/register">Create Account</a></li>
                <li><a href="#/login">Sign In</a></li>
              </ul>
            </div>
            <div>
              <h4>Sections</h4>
              <ul>
                <li><a href="#lp-overview" data-scroll-to="lp-overview">Why It Matters</a></li>
                <li><a href="#lp-capabilities" data-scroll-to="lp-capabilities">Core Capabilities</a></li>
                <li><a href="#lp-steps" data-scroll-to="lp-steps">Getting Started</a></li>
                <li><a href="#lp-faq" data-scroll-to="lp-faq">FAQ</a></li>
              </ul>
            </div>
          </div>
          <div class="auri-footer-bottom">
            <span>KisanOne · Winter Frost Early-Warning</span>
            <span>Advisory only — heuristic thresholds must be validated with ICAR / local KVK agronomists.</span>
          </div>
        </div>
      </footer>
    `;
    renderShell("landing", html, { isPublic: true, isLanding: true, isFullBleed: true });
  }

  /* ------------------------------------------------------------------------ */
  /* Sign In (#/login)                                                        */
  /* ------------------------------------------------------------------------ */
  function renderLogin(errorMsg, savedVals, fieldErrs) {
    const vals = savedVals || { email: "", password: "" };
    const errs = fieldErrs || {};
    let lastJump = null;
    const html = `
      <div class="wrap-auth" style="padding-top:16px;">
        <div class="card">
          <h1 class="page-title">Sign In</h1>
          <p class="page-sub">Access your fields, crop warnings, and alerts.</p>
          <form id="login-form" class="stack" style="margin-top:18px;" novalidate>
            <div class="${errs.email ? "field-invalid" : ""}">
              <label class="field-label" for="login-email">Email address</label>
              <input id="login-email" class="input form-target ${errs.email ? "is-invalid" : ""}" type="email" autocomplete="email" value="${esc(vals.email)}" placeholder="you@example.com" ${invalidAttrs(errs, "email")} />
              ${fieldErrHtml(errs, "email")}
            </div>
            <div class="${errs.password ? "field-invalid" : ""}">
              <label class="field-label" for="login-pw">Password</label>
              <input id="login-pw" class="input form-target ${errs.password ? "is-invalid" : ""}" type="password" autocomplete="current-password" value="${esc(vals.password)}" placeholder="Enter your password" ${invalidAttrs(errs, "password")} />
              ${fieldErrHtml(errs, "password")}
            </div>
            ${validationSummaryHtml(errs, "login-form", errorMsg, errorMsg && !Object.keys(errs).length ? "login-retry-btn" : "")}
            <button id="login-btn" class="btn btn-primary btn-block" type="submit">Sign In</button>
          </form>
          <p class="text-sm muted" style="text-align:center;margin:18px 0 0;">
            New farmer? <a href="#/register" style="font-weight:600;">Create Account</a>
          </p>
        </div>
      </div>
    `;
    renderShell("login", html, { isPublic: true });
    if (Object.keys(errs).length) scrollToFirstError(errs);

    const liveErrs = Object.assign({}, errs);
    const emailEl = document.getElementById("login-email");
    const pwEl = document.getElementById("login-pw");
    emailEl?.addEventListener("input", () => {
      if (liveErrs.email && /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(emailEl.value.trim())) {
        delete liveErrs.email;
        clearInlineErrorDom("email", emailEl);
        updateSummaryCountDom(liveErrs);
      }
    });
    pwEl?.addEventListener("input", () => {
      if (liveErrs.password && pwEl.value) {
        delete liveErrs.password;
        clearInlineErrorDom("password", pwEl);
        updateSummaryCountDom(liveErrs);
      }
    });
    document.querySelector("[data-jump-next-err]")?.addEventListener("click", () => {
      lastJump = scrollToFirstError(liveErrs, lastJump);
    });

    const submitLogin = async () => {
      const email = emailEl.value.trim();
      const password = pwEl.value;
      const vErrs = validateLoginModel(email, password);
      if (Object.keys(vErrs).length) {
        return renderLogin("", { email, password }, vErrs);
      }
      const btn = document.getElementById("login-btn");
      btn.disabled = true;
      btn.textContent = "Signing in…";
      try {
        const res = await API.request("/auth/login", {
          method: "POST",
          body: { email, password },
        });
        API.setToken(res.token);
        state.account = res.account;
        await loadFarmerData();
        const dest = state.nextRoute || "/";
        state.nextRoute = null;
        go(dest);
      } catch (err) {
        const be = (err.data && err.data.fieldErrors) || {};
        renderLogin(Object.keys(be).length ? "" : err.message, { email, password }, be);
      }
    };

    document.getElementById("login-form").addEventListener("submit", (e) => {
      e.preventDefault();
      submitLogin();
    });
    document.getElementById("login-retry-btn")?.addEventListener("click", submitLogin);
  }

  /* ------------------------------------------------------------------------ */
  /* Shared Integrated Field + Professional 97-Crop Picker                    */
  /* Zero default crop selections; zero redundant crop dropdown in details.   */
  /* ------------------------------------------------------------------------ */
  function cropThumbHtml(c) {
    const cid = (c && c.id) || "other";
    const cat = (c && c.category) || "other";
    const lbl = (c && c.nameEn) || "Crop";
    return cropThumbArtHtml(cid, cat, lbl);
  }

  function cropRowHtml(row, idx, allowStatus, errs) {
    const e = errs || {};
    const isCustom = Boolean(row.isCustom || row.crop === "custom");
    const catDef = isCustom ? null : state.catalog.crops.find((c) => c.id === row.crop);
    const titleEn = isCustom ? (row.customCropName || "Custom crop") : ((catDef && catDef.nameEn) || row.crop);
    const titleHi = isCustom ? "" : ((catDef && catDef.nameHi) || "");
    const frostOk = Boolean(catDef && catDef.frostSupported);
    const stageOpts = getStageOptionsForCrop(catDef);
    const seasonOpts = state.catalog.seasons || ["Rabi — Winter", "Kharif — Monsoon", "Zaid — Summer", "Perennial / Year-round", "Other"];
    const eStage = e[`crops.${idx}.stage`];
    const eSeason = e[`crops.${idx}.season`];
    const eCustom = e[`crops.${idx}.customCropName`];
    const eSow = e[`crops.${idx}.sowingDate`];
    const eHarv = e[`crops.${idx}.expectedHarvestDate`];
    const hasOptErr = Boolean(eSow || eHarv);
    const hasAnyErr = Boolean(eStage || eSeason || eCustom || hasOptErr);

    return `
      <div class="crop-detail-card form-target ${frostOk ? "" : "is-unsupported"} ${hasAnyErr ? "has-error" : ""}" data-crop-row="${idx}">
        <div class="row-between" style="margin-bottom:10px;">
          <div class="row-wrap" style="gap:10px;">
            ${cropThumbHtml(catDef || { category: "other", nameEn: titleEn })}
            <div>
              <strong style="color:var(--brown);">${esc(titleEn)}${titleHi ? ` <span class="muted" style="font-weight:500;">(${esc(titleHi)})</span>` : ""}</strong>
              <div class="text-xs ${frostOk ? "" : "muted"}" style="${frostOk ? "color:var(--green-dark);font-weight:600;" : ""}">
                ${frostOk ? "Frost monitoring available" : "Crop-specific frost monitoring is not yet available."}
              </div>
            </div>
          </div>
          <button type="button" class="btn btn-ghost btn-sm" data-rm-crop-row="${idx}" aria-label="Remove ${esc(titleEn)}">${icon("trash", 15)} Remove</button>
        </div>

        ${isCustom ? `
          <div class="${eCustom ? "field-invalid" : ""}" style="margin-bottom:10px;">
            <label class="field-label">Custom crop name *</label>
            <input class="input form-target ${eCustom ? "is-invalid" : ""}" type="text" data-cr-field="customCropName" data-cr-idx="${idx}" value="${esc(row.customCropName || "")}" placeholder="Enter crop name" ${invalidAttrs(e, `crops.${idx}.customCropName`)} />
            ${fieldErrHtml(e, `crops.${idx}.customCropName`)}
          </div>` : ""}

        <div class="form-grid form-grid-2 ${allowStatus ? "form-grid-3" : ""}">
          <div class="${eStage ? "field-invalid" : ""}">
            <label class="field-label">Current growth stage *</label>
            <select class="select form-target ${eStage ? "is-invalid" : ""}" data-cr-field="stage" data-cr-idx="${idx}" ${invalidAttrs(e, `crops.${idx}.stage`)}>
              <option value="">Select growth stage…</option>
              ${stageOpts.map((s) => `<option value="${esc(s.id)}" data-display="${esc(s.labelEn)}" ${row.stage === s.id || row.stageDisplay === s.labelEn ? "selected" : ""}>${esc(s.labelEn)}${s.labelHi ? ` (${esc(s.labelHi)})` : ""}</option>`).join("")}
            </select>
            ${fieldErrHtml(e, `crops.${idx}.stage`)}
          </div>
          <div class="${eSeason ? "field-invalid" : ""}">
            <label class="field-label">Growing season *</label>
            <select class="select form-target ${eSeason ? "is-invalid" : ""}" data-cr-field="season" data-cr-idx="${idx}" ${invalidAttrs(e, `crops.${idx}.season`)}>
              <option value="">Select season…</option>
              ${seasonOpts.map((s) => `<option value="${esc(s)}" ${row.season === s ? "selected" : ""}>${esc(s)}</option>`).join("")}
            </select>
            ${fieldErrHtml(e, `crops.${idx}.season`)}
          </div>
          ${allowStatus ? `
            <div>
              <label class="field-label">Status</label>
              <select class="select" data-cr-field="status" data-cr-idx="${idx}">
                ${["active", "planned", "harvested", "inactive"].map((st) => `<option value="${st}" ${row.status === st ? "selected" : ""}>${st}</option>`).join("")}
              </select>
            </div>` : ""}
        </div>

        <details style="margin-top:10px;" ${hasOptErr ? "open" : ""}>
          <summary class="text-xs" style="cursor:pointer;color:${hasOptErr ? "var(--red)" : "var(--green-dark)"};font-weight:600;">Optional details (variety, dates, area, notes)${hasOptErr ? " — needs attention" : ""}</summary>
          <div class="form-grid form-grid-2" style="margin-top:10px;">
            <div>
              <label class="field-label">Variety (optional)</label>
              <input class="input" type="text" data-cr-field="variety" data-cr-idx="${idx}" value="${esc(row.variety || "")}" placeholder="e.g., Kufri Jyoti" />
            </div>
            <div>
              <label class="field-label">Cultivated area (optional)</label>
              <input class="input" type="text" data-cr-field="areaOccupied" data-cr-idx="${idx}" value="${esc(row.areaOccupied || "")}" placeholder="e.g., 0.5 acres" />
            </div>
            <div class="${eSow ? "field-invalid" : ""}">
              <label class="field-label">Sowing / planting date (optional)</label>
              <input class="input form-target ${eSow ? "is-invalid" : ""}" type="date" data-cr-field="sowingDate" data-cr-idx="${idx}" value="${esc(row.sowingDate || "")}" ${invalidAttrs(e, `crops.${idx}.sowingDate`)} />
              ${fieldErrHtml(e, `crops.${idx}.sowingDate`)}
            </div>
            <div class="${eHarv ? "field-invalid" : ""}">
              <label class="field-label">Expected harvest date (optional)</label>
              <input class="input form-target ${eHarv ? "is-invalid" : ""}" type="date" data-cr-field="expectedHarvestDate" data-cr-idx="${idx}" value="${esc(row.expectedHarvestDate || "")}" ${invalidAttrs(e, `crops.${idx}.expectedHarvestDate`)} />
              ${fieldErrHtml(e, `crops.${idx}.expectedHarvestDate`)}
            </div>
            <div style="grid-column:1 / -1;">
              <label class="field-label">Notes (optional)</label>
              <input class="input" type="text" data-cr-field="notes" data-cr-idx="${idx}" value="${esc(row.notes || "")}" placeholder="Any helpful note about this crop" />
            </div>
          </div>
        </details>

        ${!frostOk ? `<div class="crop-unsup-note">You can still register and track this crop across seasons. General overnight weather will be shown, without fabricated frost risk scores.</div>` : ""}
      </div>
    `;
  }

  function renderCropCatalogueHtml(model) {
    const pk = state.cropPicker;
    const allCrops = state.catalog.crops || [];
    const q = (pk.search || "").trim().toLowerCase();
    const cat = pk.category || "all";

    const filtered = allCrops.filter((c) => {
      if (cat === "more") {
        if (["vegetables", "fruits", "cereals", "pulses", "oilseeds"].includes(c.category)) return false;
      } else if (cat !== "all" && c.category !== cat) {
        return false;
      }
      if (!q) return true;
      const hay = [c.nameEn, c.nameHi, ...(c.aliases || [])].join(" ").toLowerCase();
      return hay.includes(q);
    });

    const isSelected = (cid) => model.crops.some((r) => !r.isCustom && r.crop === cid);

    const sugg = pk.suggestions;
    const suggCrops = sugg && Array.isArray(sugg.cropIds)
      ? sugg.cropIds.map((id) => allCrops.find((c) => c.id === id)).filter(Boolean)
      : [];

    const primaryTabs = [
      { id: "all", label: "All Crops" },
      { id: "vegetables", label: "Vegetables" },
      { id: "fruits", label: "Fruits" },
      { id: "cereals", label: "Cereals" },
      { id: "pulses", label: "Pulses" },
      { id: "oilseeds", label: "Oilseeds" },
      { id: "more", label: "More" },
    ];

    return `
      ${suggCrops.length ? `
        <div class="region-suggest-panel">
          <div class="row-between">
            <div>
              <strong style="color:var(--brown);font-size:0.92rem;">Suggested for your region</strong>
              <span class="text-xs muted" style="display:block;">${esc(sugg.label)} · Recommendations only — never auto-selected.</span>
            </div>
          </div>
          <div class="region-suggest-grid">
            ${suggCrops.map((c) => {
              const sel = isSelected(c.id);
              return `
                <button type="button" class="cat-crop-btn ${sel ? "selected" : ""}" data-toggle-crop="${esc(c.id)}">
                  ${cropThumbHtml(c)}
                  <div class="cat-crop-info">
                    <div class="cat-crop-en">${esc(c.nameEn)}</div>
                    <div class="cat-crop-hi">${esc(c.nameHi)}</div>
                  </div>
                  ${sel ? `<span class="cat-crop-check">${icon("check", 12)}</span>` : ""}
                </button>`;
            }).join("")}
          </div>
        </div>` : ""}

      <div class="row-wrap" style="margin-bottom:8px;">
        <input id="cp-search" class="input" type="search" value="${esc(pk.search)}" placeholder="Search crops in English or Hindi (e.g., Potato, आलू, Mango, आम)…" style="flex:1;min-width:220px;" />
        <button id="cp-other-toggle" type="button" class="btn btn-secondary btn-sm">${icon("plus", 14)} Other Crop</button>
      </div>

      ${pk.showOtherInput ? `
        <div class="card ${pk.customError ? "field-invalid" : ""}" style="padding:12px 14px;margin-bottom:10px;background:var(--cream-soft);border-color:${pk.customError ? "var(--red)" : "#DDD27A"};">
          <label class="field-label" for="cp-custom-name">Enter crop name not listed above</label>
          <div class="row-wrap">
            <input id="cp-custom-name" class="input ${pk.customError ? "is-invalid" : ""}" type="text" value="${esc(pk.customName)}" placeholder="e.g., Dragon Fruit, Makhana" style="flex:1;min-width:180px;" ${pk.customError ? 'aria-invalid="true" aria-describedby="err-cp-custom"' : ""} />
            <button id="cp-add-custom-btn" class="btn btn-primary btn-sm" type="button">Add Custom Crop</button>
          </div>
          ${pk.customError ? `<div id="err-cp-custom" class="field-error-msg" role="alert">${icon("alertTriangle", 14)}<span>${esc(pk.customError)}</span></div>` : ""}
        </div>` : ""}

      <div class="cat-tabs-row" role="tablist" aria-label="Crop categories">
        ${primaryTabs.map((t) => `<button type="button" class="cat-tab ${cat === t.id ? "active" : ""}" data-cat-tab="${t.id}" role="tab" aria-selected="${cat === t.id}">${t.label}</button>`).join("")}
      </div>

      <div class="catalogue-grid" id="cp-grid">
        ${filtered.length ? filtered.map((c) => {
          const sel = isSelected(c.id);
          return `
            <button type="button" class="cat-crop-btn ${sel ? "selected" : ""}" data-toggle-crop="${esc(c.id)}">
              ${cropThumbHtml(c)}
              <div class="cat-crop-info">
                <div class="cat-crop-en">${esc(c.nameEn)}</div>
                <div class="cat-crop-hi">${esc(c.nameHi)}</div>
              </div>
              ${sel ? `<span class="cat-crop-check" aria-label="Selected">${icon("check", 12)}</span>` : ""}
            </button>`;
        }).join("") : `<p class="text-sm muted" style="grid-column:1 / -1;padding:12px;">No matching crops found. Use <strong>+ Other Crop</strong> above to add a custom crop.</p>`}
      </div>
    `;
  }

  function integratedFieldSectionHtml(model, allowStatus) {
    const errs = model.fieldErrors || {};
    const areaMsg = model.area && model.area.acres
      ? `Estimated user-drawn area: ${model.area.acres} acres (${model.area.hectares} ha) — not a legally verified survey.`
      : "No boundary drawn. You can drop a pin and optionally enter your land area below.";

    const selectedBar = model.crops.length
      ? `<div class="selected-crops-bar" style="margin:12px 0;">
           <strong class="text-sm" style="color:var(--green-dark);">${model.crops.length} crop${model.crops.length === 1 ? "" : "s"} selected:</strong>
           ${model.crops.map((r, i) => {
             const lbl = r.isCustom ? (r.customCropName || "Custom crop") : ((state.catalog.crops.find((c) => c.id === r.crop) || {}).nameEn || r.crop);
             return `<span class="sel-crop-chip">${esc(lbl)}<button type="button" data-rm-crop-row="${i}" aria-label="Remove ${esc(lbl)}">&times;</button></span>`;
           }).join("")}
         </div>`
      : `<div class="form-info" style="margin:12px 0;">No crops selected yet. Please choose at least one crop you are growing before saving.</div>`;

    return `
      <div class="stack">
        <div class="${errs.location ? "section-invalid" : ""}" data-err-wrap="location">
          <h3 class="section-title" style="margin-bottom:4px;">Field location &amp; boundary</h3>
          <p class="text-sm muted" style="margin:0 0 10px;">Search a village, use GPS, switch between Road map and Satellite view, and drop a pin or draw your field corners.</p>

          <div class="row-wrap" style="margin-bottom:10px;">
            <input id="fe-search-q" class="input" type="search" placeholder="Search village, town or district…" style="flex:1;min-width:190px;" />
            <button id="fe-search-btn" class="btn btn-secondary btn-sm" type="button">${icon("search", 15)} Search</button>
            <button id="fe-gps-btn" class="btn btn-soft btn-sm" type="button">${icon("crosshair", 15)} Use current location</button>
          </div>
          <div id="fe-search-res"></div>

          <div id="fe-map" class="map-canvas form-target ${errs.location ? "is-invalid" : ""}" aria-label="Interactive field boundary map" tabindex="-1"></div>
          ${fieldErrHtml(errs, "location")}

          <div class="row-wrap" style="margin-top:10px;">
            <button id="fe-draw-btn" class="btn btn-secondary btn-sm" type="button">${icon("polygon", 15)} Draw field boundary</button>
            <button id="fe-undo-btn" class="btn btn-ghost btn-sm" type="button">${icon("undo", 15)} Undo point</button>
            <button id="fe-clear-btn" class="btn btn-ghost btn-sm" type="button">Clear boundary</button>
          </div>
          <div id="fe-area-pill" class="area-pill" style="margin-top:10px;">${esc(areaMsg)}</div>
          <p class="field-hint">Pin coordinates: <strong id="fe-coords">${Number(model.lat).toFixed(4)}, ${Number(model.lng).toFixed(4)}</strong> · Weather forecasts cover the surrounding area, not single-meter precision.</p>
        </div>

        <div class="form-grid form-grid-2">
          <div class="${errs.name ? "field-invalid" : ""}">
            <label class="field-label" for="fe-name">Field name *</label>
            <input id="fe-name" class="input form-target ${errs.name ? "is-invalid" : ""}" value="${esc(model.fieldName || "")}" placeholder="e.g., North Field" ${invalidAttrs(errs, "name")} />
            ${fieldErrHtml(errs, "name")}
          </div>
          <div class="${errs.state ? "field-invalid" : ""}">
            <label class="field-label" for="fe-state">State *</label>
            <select id="fe-state" class="select form-target ${errs.state ? "is-invalid" : ""}" ${invalidAttrs(errs, "state")}>
              <option value="">Select state…</option>
              ${India.STATES.map((s) => `<option value="${esc(s.name)}" ${model.state === s.name ? "selected" : ""}>${esc(s.name)}</option>`).join("")}
            </select>
            ${fieldErrHtml(errs, "state")}
          </div>
          <div>
            <label class="field-label" for="fe-district">City / District</label>
            <input id="fe-district" class="input" list="fe-city-list" value="${esc(model.district || "")}" placeholder="Enter city or district" />
            <datalist id="fe-city-list">
              ${India.getCitiesForState(model.state).map((c) => `<option value="${esc(c)}"></option>`).join("")}
            </datalist>
          </div>
          <div class="${errs.village ? "field-invalid" : ""}">
            <label class="field-label" for="fe-village">Village / locality *</label>
            <input id="fe-village" class="input form-target ${errs.village ? "is-invalid" : ""}" value="${esc(model.village || "")}" placeholder="Any village in India" ${invalidAttrs(errs, "village")} />
            ${fieldErrHtml(errs, "village")}
          </div>
          <div class="${errs.manualAreaAcres ? "field-invalid" : ""}">
            <label class="field-label" for="fe-manual-area">Land area in acres (optional if no polygon)</label>
            <input id="fe-manual-area" class="input form-target ${errs.manualAreaAcres ? "is-invalid" : ""}" type="number" step="0.01" min="0.01" value="${esc(model.manualAreaAcres || "")}" placeholder="e.g., 1.5" ${invalidAttrs(errs, "manualAreaAcres")} />
            ${fieldErrHtml(errs, "manualAreaAcres")}
          </div>
        </div>

        <div id="fe-crops-section" class="form-target ${errs.crops ? "section-invalid" : ""}" style="border-top:1px solid var(--border);padding-top:18px;" tabindex="-1">
          <h3 class="section-title" style="margin:0 0 4px;">What are you growing? — आपकी फसल *</h3>
          <p class="text-xs muted" style="margin:0 0 12px;">Search by English or Hindi name, browse categories, and select all crops growing in this field. Nothing is pre-selected automatically.</p>
          ${fieldErrHtml(errs, "crops")}

          ${renderCropCatalogueHtml(model)}
          ${selectedBar}

          <div id="fe-crop-rows" class="stack-sm">
            ${model.crops.map((r, i) => cropRowHtml(r, i, allowStatus, errs)).join("")}
          </div>
        </div>
      </div>
    `;
  }

  function syncFieldEditorInputs(model) {
    const nm = document.getElementById("fe-name");
    const st = document.getElementById("fe-state");
    const vl = document.getElementById("fe-village");
    const dt = document.getElementById("fe-district");
    const ma = document.getElementById("fe-manual-area");
    if (nm) model.fieldName = nm.value.trim();
    if (st) model.state = st.value.trim();
    if (vl) model.village = vl.value.trim();
    if (dt) model.district = dt.value.trim();
    if (ma) model.manualAreaAcres = ma.value.trim();

    document.querySelectorAll("[data-cr-field]").forEach((el) => {
      const idx = Number(el.getAttribute("data-cr-idx"));
      const key = el.getAttribute("data-cr-field");
      const row = model.crops[idx];
      if (!row) return;
      row[key] = el.value;
      if (key === "stage" && el.selectedOptions && el.selectedOptions[0]) {
        row.stageDisplay = el.selectedOptions[0].getAttribute("data-display") || el.value;
      }
    });
  }

  function wireIntegratedFieldSection(model, reRenderFn) {
    activePicker = MapHelper.createPicker(document.getElementById("fe-map"), {
      lat: model.lat,
      lng: model.lng,
      boundary: model.boundary,
      zoom: model.boundary && model.boundary.length >= 3 ? 16 : 14,
      onChange(info) {
        model.lat = info.lat;
        model.lng = info.lng;
        model.boundary = info.boundary;
        model.area = info.area;
        if (!model._suppressPinMark) model._pinMoved = true;
        if (model.fieldErrors && model.fieldErrors.location && Number.isFinite(Number(info.lat)) && Number.isFinite(Number(info.lng))) {
          delete model.fieldErrors.location;
          const mapEl = document.getElementById("fe-map");
          clearInlineErrorDom("location", mapEl);
          const wrap = document.querySelector('[data-err-wrap="location"]');
          if (wrap) wrap.classList.remove("section-invalid");
          updateSummaryCountDom(model.fieldErrors);
        }
        const cEl = document.getElementById("fe-coords");
        if (cEl) cEl.textContent = `${info.lat.toFixed(4)}, ${info.lng.toFixed(4)}`;
        const aEl = document.getElementById("fe-area-pill");
        if (aEl) {
          aEl.textContent = info.area && info.area.acres
            ? `Estimated user-drawn area: ${info.area.acres} acres (${info.area.hectares} ha) — not a legally verified survey.`
            : info.boundary.length
              ? `Added ${info.boundary.length} corner point(s). Tap ${3 - info.boundary.length} more to close polygon.`
              : "No boundary drawn. You can drop a pin and optionally enter your land area below.";
        }
        const dBtn = document.getElementById("fe-draw-btn");
        if (dBtn) dBtn.innerHTML = info.drawMode ? `${icon("check", 15)} Done drawing` : `${icon("polygon", 15)} Draw field boundary`;
      },
    });

    document.getElementById("fe-draw-btn")?.addEventListener("click", () => activePicker.toggleDraw());
    document.getElementById("fe-undo-btn")?.addEventListener("click", () => activePicker.undoPoint());
    document.getElementById("fe-clear-btn")?.addEventListener("click", () => activePicker.clearBoundary());

    document.getElementById("fe-gps-btn")?.addEventListener("click", () => {
      if (!navigator.geolocation) { toast("Current location is not available in this browser."); return; }
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          activePicker.setCenter(pos.coords.latitude, pos.coords.longitude, 16);
          toast("Location pinned! You can adjust the pin or draw field corners.");
        },
        () => toast("Location permission denied. Search your village or tap the map."),
        { timeout: 8000 }
      );
    });

    document.getElementById("fe-search-btn")?.addEventListener("click", async () => {
      const q = document.getElementById("fe-search-q").value.trim();
      const box = document.getElementById("fe-search-res");
      if (!q) return;
      box.innerHTML = `<p class="field-hint">Searching…</p>`;
      const hits = await MapHelper.searchLocality(q);
      if (!hits.length) { box.innerHTML = `<p class="field-hint">No matches found. Tap directly on the map.</p>`; return; }
      box.innerHTML = `<div class="search-results" style="margin-bottom:10px;">${hits.map((h) => `<button type="button" class="search-result-btn" data-fe-hit="${esc(JSON.stringify(h))}">${icon("mapPin", 14)} ${esc(h.label)}</button>`).join("")}</div>`;
      box.querySelectorAll("[data-fe-hit]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const h = JSON.parse(btn.getAttribute("data-fe-hit"));
          syncFieldEditorInputs(model);
          model.village = h.village || model.village;
          if (h.district) model.district = h.district;
          if (h.state) model.state = h.state;
          document.getElementById("fe-village").value = model.village;
          document.getElementById("fe-district").value = model.district;
          activePicker.setCenter(h.lat, h.lng, 15);
          box.innerHTML = "";
        });
      });
    });

    document.getElementById("cp-search")?.addEventListener("input", (e) => {
      syncFieldEditorInputs(model);
      state.cropPicker.search = e.target.value;
      const pos = e.target.selectionStart;
      reRenderFn();
      const inp = document.getElementById("cp-search");
      if (inp) { inp.focus(); inp.setSelectionRange(pos, pos); }
    });

    document.querySelectorAll("[data-cat-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        syncFieldEditorInputs(model);
        state.cropPicker.category = btn.getAttribute("data-cat-tab");
        reRenderFn();
      });
    });

    document.querySelectorAll("[data-toggle-crop]").forEach((btn) => {
      btn.addEventListener("click", () => {
        syncFieldEditorInputs(model);
        const cid = btn.getAttribute("data-toggle-crop");
        const existingIdx = model.crops.findIndex((r) => !r.isCustom && r.crop === cid);
        if (existingIdx >= 0) {
          model.crops.splice(existingIdx, 1);
        } else {
          model.crops.push(newCropRow(cid));
        }
        if (model.fieldErrors && model.crops.length) delete model.fieldErrors.crops;
        reRenderFn();
      });
    });

    document.getElementById("cp-other-toggle")?.addEventListener("click", () => {
      syncFieldEditorInputs(model);
      state.cropPicker.showOtherInput = !state.cropPicker.showOtherInput;
      state.cropPicker.customError = "";
      reRenderFn();
    });

    document.getElementById("cp-custom-name")?.addEventListener("input", (e) => {
      state.cropPicker.customName = e.target.value;
      if (state.cropPicker.customError && e.target.value.trim()) {
        state.cropPicker.customError = "";
        clearInlineErrorDom("cp-custom", e.target);
      }
    });

    document.getElementById("cp-add-custom-btn")?.addEventListener("click", () => {
      syncFieldEditorInputs(model);
      const name = (document.getElementById("cp-custom-name")?.value || "").trim();
      if (!name) {
        state.cropPicker.customError = "Please enter a crop name.";
        reRenderFn();
        document.getElementById("cp-custom-name")?.focus();
        return;
      }
      model.crops.push(newCropRow("custom", name));
      if (model.fieldErrors) delete model.fieldErrors.crops;
      state.cropPicker.customName = "";
      state.cropPicker.customError = "";
      state.cropPicker.showOtherInput = false;
      reRenderFn();
    });

    document.querySelectorAll("[data-rm-crop-row]").forEach((btn) => {
      btn.addEventListener("click", () => {
        syncFieldEditorInputs(model);
        model.crops.splice(Number(btn.getAttribute("data-rm-crop-row")), 1);
        reRenderFn();
      });
    });

    // Real-time error clearing (never jumps page or wipes entered values!)
    const feErrs = model.fieldErrors || {};
    const bindClear = (elId, key, checkFn) => {
      const el = document.getElementById(elId);
      if (!el) return;
      const evt = el.tagName === "SELECT" ? "change" : "input";
      el.addEventListener(evt, () => {
        if (feErrs[key] && checkFn(el.value)) {
          delete feErrs[key];
          clearInlineErrorDom(key, el);
          updateSummaryCountDom(feErrs);
        }
      });
    };
    bindClear("fe-name", "name", (v) => v.trim().length > 0);
    bindClear("fe-state", "state", (v) => v.trim().length > 0);
    bindClear("fe-village", "village", (v) => v.trim().length > 0);
    bindClear("fe-manual-area", "manualAreaAcres", (v) => {
      if (!v.trim()) return true;
      const n = Number(v);
      return Number.isFinite(n) && n > 0 && n <= 10000;
    });

    document.querySelectorAll("[data-cr-field]").forEach((el) => {
      const evt = el.tagName === "SELECT" || el.type === "date" ? "change" : "input";
      el.addEventListener(evt, () => {
        const idx = Number(el.getAttribute("data-cr-idx"));
        const field = el.getAttribute("data-cr-field");
        const key = `crops.${idx}.${field}`;
        if (model.crops[idx]) model.crops[idx][field] = el.value;
        if (feErrs[key] && el.value.trim()) {
          delete feErrs[key];
          clearInlineErrorDom(key, el);
          updateSummaryCountDom(feErrs);
        }
        if ((field === "sowingDate" || field === "expectedHarvestDate") && model.crops[idx]) {
          const s = model.crops[idx].sowingDate;
          const h = model.crops[idx].expectedHarvestDate;
          const hKey = `crops.${idx}.expectedHarvestDate`;
          if (feErrs[hKey] && (!s || !h || h >= s)) {
            delete feErrs[hKey];
            const hEl = document.querySelector(`[data-cr-idx="${idx}"][data-cr-field="expectedHarvestDate"]`);
            clearInlineErrorDom(hKey, hEl);
            updateSummaryCountDom(feErrs);
          }
        }
      });
    });
  }

  /* ------------------------------------------------------------------------ */
  /* Simple, Comfortable 1-Screen Create Account (#/register)                 */
  /* Asks only: Name, Email, Password, State, City/District, Village.         */
  /* Works for all of India — no complex multi-step wizard!                   */
  /* ------------------------------------------------------------------------ */
  function renderRegister() {
    const r = state.reg;
    const errs = r.fieldErrors || {};
    const cityOpts = India.getCitiesForState(r.state);
    let lastJump = null;

    const html = `
      <div class="wrap-auth" style="max-width:600px;padding-top:12px;">
        <div class="card">
          <h1 class="page-title">Create your KisanOne account</h1>
          <p class="page-sub">Quick setup — works across every state in India. Right after this, you can easily add your fields and crops.</p>

          <form id="simple-reg-form" class="stack" style="margin-top:20px;" novalidate>
            <div class="form-grid form-grid-2">
              <div class="${errs.fullName ? "field-invalid" : ""}">
                <label class="field-label" for="reg-name">Full name *</label>
                <input id="reg-name" class="input form-target ${errs.fullName ? "is-invalid" : ""}" value="${esc(r.fullName)}" placeholder="Your name" autocomplete="name" ${invalidAttrs(errs, "fullName")} />
                ${fieldErrHtml(errs, "fullName")}
              </div>
              <div class="${errs.email ? "field-invalid" : ""}">
                <label class="field-label" for="reg-email">Email address *</label>
                <input id="reg-email" class="input form-target ${errs.email ? "is-invalid" : ""}" type="email" value="${esc(r.email)}" placeholder="you@example.com" autocomplete="email" ${invalidAttrs(errs, "email")} />
                ${fieldErrHtml(errs, "email")}
              </div>
            </div>

            <div class="${errs.password ? "field-invalid" : ""}">
              <label class="field-label" for="reg-pw">Password *</label>
              <input id="reg-pw" class="input form-target ${errs.password ? "is-invalid" : ""}" type="password" value="${esc(r.password)}" placeholder="At least 8 characters" autocomplete="new-password" ${invalidAttrs(errs, "password")} />
              ${fieldErrHtml(errs, "password")}
            </div>

            <div class="form-info" style="padding:10px 14px;">
              Your home/main location helps us suggest nearby fields — you can still add fields from <strong>anywhere in India</strong> later.
            </div>

            <div class="form-grid form-grid-3">
              <div class="${errs.state ? "field-invalid" : ""}">
                <label class="field-label" for="reg-state">State / UT *</label>
                <select id="reg-state" class="select form-target ${errs.state ? "is-invalid" : ""}" ${invalidAttrs(errs, "state")}>
                  <option value="">Select state…</option>
                  ${India.STATES.map((s) => `<option value="${esc(s.name)}" ${r.state === s.name ? "selected" : ""}>${esc(s.name)}</option>`).join("")}
                </select>
                ${fieldErrHtml(errs, "state")}
              </div>
              <div class="${errs.city ? "field-invalid" : ""}">
                <label class="field-label" for="reg-city">City / District *</label>
                <input id="reg-city" class="input form-target ${errs.city ? "is-invalid" : ""}" list="reg-city-list" value="${esc(r.city)}" placeholder="e.g., Ludhiana, Nashik" ${invalidAttrs(errs, "city")} />
                <datalist id="reg-city-list">
                  ${cityOpts.map((c) => `<option value="${esc(c)}"></option>`).join("")}
                </datalist>
                ${fieldErrHtml(errs, "city")}
              </div>
              <div class="${errs.village ? "field-invalid" : ""}">
                <label class="field-label" for="reg-village">Village / Locality *</label>
                <input id="reg-village" class="input form-target ${errs.village ? "is-invalid" : ""}" value="${esc(r.village)}" placeholder="Your village name" ${invalidAttrs(errs, "village")} />
                ${fieldErrHtml(errs, "village")}
              </div>
            </div>

            ${validationSummaryHtml(errs, "simple-reg-form", r.error, r.error && !Object.keys(errs).length ? "reg-retry-btn" : "")}

            <button id="reg-submit-btn" class="btn btn-primary btn-block" type="submit" ${r.saving ? "disabled" : ""}>
              ${r.saving ? "Creating account…" : `Create Account & Add My First Field ${icon("arrowRight", 16)}`}
            </button>
          </form>

          <p class="text-sm muted" style="text-align:center;margin:18px 0 0;">
            Already have an account? <a href="#/login" style="font-weight:600;">Sign In</a>
          </p>
        </div>
      </div>
    `;
    renderShell("register", html, { isPublic: true });
    if (r._shouldScroll && Object.keys(errs).length) {
      r._shouldScroll = false;
      scrollToFirstError(errs);
    }

    const bindRegClear = (id, key, okFn) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.addEventListener(el.tagName === "SELECT" ? "change" : "input", () => {
        if (errs[key] && okFn(el.value)) {
          delete errs[key];
          clearInlineErrorDom(key, el);
          updateSummaryCountDom(errs);
        }
      });
    };
    bindRegClear("reg-name", "fullName", (v) => v.trim().length >= 2);
    bindRegClear("reg-email", "email", (v) => /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v.trim()));
    bindRegClear("reg-pw", "password", (v) => v.length >= 8);
    bindRegClear("reg-state", "state", (v) => v.trim().length > 0);
    bindRegClear("reg-city", "city", (v) => v.trim().length > 0);
    bindRegClear("reg-village", "village", (v) => v.trim().length > 0);

    document.querySelector("[data-jump-next-err]")?.addEventListener("click", () => {
      lastJump = scrollToFirstError(errs, lastJump);
    });

    document.getElementById("reg-state").addEventListener("change", (e) => {
      r.fullName = document.getElementById("reg-name").value.trim();
      r.email = document.getElementById("reg-email").value.trim();
      r.password = document.getElementById("reg-pw").value;
      r.state = e.target.value;
      r.city = document.getElementById("reg-city").value.trim();
      r.village = document.getElementById("reg-village").value.trim();
      const dl = document.getElementById("reg-city-list");
      if (dl) dl.innerHTML = India.getCitiesForState(r.state).map((c) => `<option value="${esc(c)}"></option>`).join("");
    });

    const submitReg = async () => {
      r.fullName = document.getElementById("reg-name").value.trim();
      r.email = document.getElementById("reg-email").value.trim();
      r.password = document.getElementById("reg-pw").value;
      r.state = document.getElementById("reg-state").value.trim();
      r.city = document.getElementById("reg-city").value.trim();
      r.village = document.getElementById("reg-village").value.trim();
      r.error = "";
      r.fieldErrors = validateRegisterModel(r);

      if (Object.keys(r.fieldErrors).length) {
        r._shouldScroll = true;
        return renderRegister();
      }

      r.saving = true;
      renderRegister();
      try {
        const res = await API.request("/auth/register", {
          method: "POST",
          body: {
            fullName: r.fullName,
            email: r.email,
            password: r.password,
            state: r.state,
            city: r.city,
            village: r.village,
            preferredLanguage: "hi",
            alertPreferences: { language: "hi", eveningWarning: true, voicePlayback: true, emailNotifications: false },
          },
        });
        API.setToken(res.token);
        state.account = res.account;
        state.reg = createRegState();
        state.fieldEditor = null;
        await loadFarmerData();
        toast("Account created! Welcome to KisanOne.");
        go("/");
      } catch (err) {
        r.saving = false;
        const be = (err.data && err.data.fieldErrors) || {};
        r.fieldErrors = be;
        r.error = Object.keys(be).length ? "" : err.message;
        r._shouldScroll = Object.keys(be).length > 0;
        renderRegister();
      }
    };

    document.getElementById("simple-reg-form").addEventListener("submit", (e) => {
      e.preventDefault();
      submitReg();
    });
    document.getElementById("reg-retry-btn")?.addEventListener("click", submitReg);
  }

  /* ------------------------------------------------------------------------ */
  /* Unified Add / Edit Field & Crops (#/farm/new, #/farm/<id>/edit)          */
  /* Recommends places near farmer's saved village/city (NOT compulsory!)     */
  /* ------------------------------------------------------------------------ */
  function initFieldEditor(mode, fieldId) {
    // Reset crop picker filters whenever opening a fresh editor session
    state.cropPicker.search = "";
    state.cropPicker.category = "all";
    state.cropPicker.showOtherInput = false;
    state.cropPicker.customName = "";
    state.cropPicker.suggestionsKey = "";
    state.cropPicker.suggestions = null;
    const acc = state.account || {};
    const defState = acc.state || "";
    const defCity = acc.city || "";
    const defVillage = acc.village || "";
    const center = India.getStateCenter(defState);

    if (mode === "edit" && state.riskData) {
      const f = (state.riskData.fields || []).find((x) => x.fieldId === fieldId);
      if (f) {
        return {
          mode: "edit",
          fieldId,
          fieldName: f.name || "",
          state: f.state || defState,
          district: f.district || defCity,
          village: f.village || "",
          lat: Number(f.lat) || center.lat,
          lng: Number(f.lng) || center.lng,
          boundary: Array.isArray(f.boundary) ? f.boundary.slice() : [],
          area: { acres: f.areaSource === "estimated_polygon" ? f.areaAcres : null, hectares: f.areaHectares || null },
          manualAreaAcres: f.areaSource === "manual_entry" && f.areaAcres ? String(f.areaAcres) : "",
          crops: (f.crops || []).map((c) => ({
            plantingId: c.plantingId,
            crop: c.crop,
            customCropName: c.customCropName || "",
            isCustom: Boolean(c.isCustom || c.crop === "custom"),
            stage: c.stage || "",
            stageDisplay: c.stageDisplay || "",
            season: c.season || "",
            variety: c.variety || "",
            sowingDate: c.sowingDate || "",
            expectedHarvestDate: c.expectedHarvestDate || "",
            areaOccupied: c.areaOccupied || "",
            notes: c.notes || "",
            status: c.status || "active",
          })),
          error: "",
          fieldErrors: {},
          saving: false,
        };
      }
    }
    return {
      mode: "create",
      fieldId: null,
      fieldName: "",
      state: defState,
      district: defCity,
      village: "",
      lat: center.lat,
      lng: center.lng,
      _pinMoved: false,
      boundary: [],
      area: { acres: null, hectares: null },
      manualAreaAcres: "",
      crops: [], // ZERO default crops — farmer MUST explicitly select what they are growing!
      error: "",
      fieldErrors: {},
      saving: false,
    };
  }

  function renderFieldEditor(route) {
    if (!state.fieldEditor || state.fieldEditor.mode !== route.mode || state.fieldEditor.fieldId !== (route.fieldId || null)) {
      state.fieldEditor = initFieldEditor(route.mode, route.fieldId);
    }
    const m = state.fieldEditor;
    m.fieldErrors = m.fieldErrors || {};
    let lastJump = null;
    const acc = state.account || {};
    const recs = m.mode === "create" ? India.getRecommendedLocations(acc.state || m.state, acc.city || m.district, acc.village) : [];
    const recsHtml = recs.length ? `
      <div class="card card-warm" style="margin-bottom:16px;padding:14px 18px;">
        <div class="text-sm" style="font-weight:700;color:var(--brown);margin-bottom:6px;">Suggested locations near you <span class="muted" style="font-weight:500;">(optional — you can add fields anywhere in India)</span></div>
        <div class="row-wrap">
          ${recs.map((rc) => `
            <button type="button" class="btn btn-secondary btn-sm" data-rec-loc="${esc(JSON.stringify(rc))}">
              ${icon("mapPin", 14)} ${esc(rc.label)}
            </button>
          `).join("")}
        </div>
      </div>` : "";

    const html = `
      <div class="wrap-form">
        <a href="${m.mode === "edit" ? `#/farm/${encodeURIComponent(m.fieldId)}` : "#/farm"}" class="text-sm muted" style="display:inline-flex;align-items:center;gap:4px;margin-bottom:8px;">
          ${icon("chevronLeft", 15)} Back to My Fields
        </a>
        <div class="page-head">
          <div>
            <h1 class="page-title">${m.mode === "edit" ? `Edit ${esc(m.fieldName)}` : "Add a Field & Its Crops"}</h1>
            <p class="page-sub">Comfortable one-screen setup — add fields from your village or anywhere in India.</p>
          </div>
          ${m.mode === "create" ? `<a href="#/farm" class="btn btn-ghost btn-sm">Skip to My Fields</a>` : ""}
        </div>
        ${recsHtml}
        <div class="card">
          ${integratedFieldSectionHtml(m, m.mode === "edit")}
          <div style="margin-top:24px;padding-top:16px;border-top:1px solid var(--border);" class="stack-sm">
            ${validationSummaryHtml(m.fieldErrors, "field-editor", m.error, m.error && !Object.keys(m.fieldErrors).length ? "fe-retry-btn" : "")}
            <div class="row-wrap" style="justify-content:flex-end;">
              <a href="#/farm" class="btn btn-secondary">Cancel</a>
              ${m.mode === "create" ? `<button id="fe-save-more-btn" class="btn btn-soft" type="button" ${m.saving ? "disabled" : ""}>${icon("plus", 15)} Save &amp; Add Another</button>` : ""}
              <button id="fe-save-btn" class="btn btn-primary" type="button" ${m.saving ? "disabled" : ""}>${m.saving ? "Saving…" : "Save Field"}</button>
            </div>
          </div>
        </div>
      </div>
    `;
    renderShell("farm-editor", html);
    wireIntegratedFieldSection(m, () => render());
    if (m._shouldScroll && Object.keys(m.fieldErrors).length) {
      m._shouldScroll = false;
      scrollToFirstError(m.fieldErrors);
    }
    document.querySelector("[data-jump-next-err]")?.addEventListener("click", () => {
      lastJump = scrollToFirstError(m.fieldErrors, lastJump);
    });
    const suggSt = m.state || acc.state || "";
    const suggDt = m.district || acc.city || "";
    const prevSuggKey = state.cropPicker.suggestionsKey;
    const prevHadSugg = Boolean(state.cropPicker.suggestions);
    const targetSuggKey = `${suggSt}|${suggDt}`;
    if (prevSuggKey !== targetSuggKey || !prevHadSugg) {
      loadRegionalSuggestions(suggSt, suggDt).then(() => {
        if (
          state.cropPicker.suggestions &&
          state.cropPicker.suggestionsKey === targetSuggKey &&
          (prevSuggKey !== targetSuggKey || !prevHadSugg) &&
          parseRoute().name === "field-editor" &&
          !document.getElementById("cp-search")?.matches(":focus")
        ) {
          renderFieldEditor(route);
        }
      });
    }

    document.getElementById("fe-state")?.addEventListener("change", (e) => {
      syncFieldEditorInputs(m);
      const dl = document.getElementById("fe-city-list");
      if (dl) dl.innerHTML = India.getCitiesForState(e.target.value).map((c) => `<option value="${esc(c)}"></option>`).join("");
      const ctr = India.getStateCenter(e.target.value);
      m._pinMoved = false;
      m._suppressPinMark = true;
      if (activePicker && !m.boundary.length) activePicker.setCenter(ctr.lat, ctr.lng, ctr.zoom);
      m._suppressPinMark = false;
    });

    document.querySelectorAll("[data-rec-loc]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const rc = JSON.parse(btn.getAttribute("data-rec-loc"));
        syncFieldEditorInputs(m);
        m.state = rc.state || m.state;
        m.district = rc.district || m.district;
        m.village = rc.village || m.village;
        const stEl = document.getElementById("fe-state");
        const dtEl = document.getElementById("fe-district");
        const vlEl = document.getElementById("fe-village");
        if (stEl) stEl.value = m.state;
        if (dtEl) dtEl.value = m.district;
        if (vlEl) vlEl.value = m.village;
        toast(`Locating ${rc.label}…`);
        const hits = await MapHelper.searchLocality(rc.label, []);
        if (hits.length && activePicker) {
          m._pinMoved = true;
          activePicker.setCenter(hits[0].lat, hits[0].lng, 13);
          toast(`Map moved to ${rc.label}. Adjust the pin or draw corners if you wish.`);
        } else {
          const ctr = India.getStateCenter(m.state);
          m._pinMoved = false;
          m._suppressPinMark = true;
          if (activePicker) activePicker.setCenter(ctr.lat, ctr.lng, ctr.zoom);
          m._suppressPinMark = false;
        }
      });
    });

    async function doSave(addAnother) {
      syncFieldEditorInputs(m);
      m.error = "";
      m.lastAddAnother = Boolean(addAnother);
      m.fieldErrors = validateFieldEditorModel(m);
      if (Object.keys(m.fieldErrors).length) {
        m._shouldScroll = true;
        return render();
      }
      m.saving = true; render();
      // If user typed a village/district without pinning or searching the map,
      // resolve real coordinates for that field so we never silently save another field's lat/lng.
      if (m.mode === "create" && !m._pinMoved && m.boundary.length < 3) {
        const queryStr = [m.village, m.district, m.state].filter(Boolean).join(", ");
        const hits = await MapHelper.searchLocality(queryStr, []);
        if (hits && hits.length && Number.isFinite(hits[0].lat) && Number.isFinite(hits[0].lng)) {
          m.lat = Math.round(hits[0].lat * 1e6) / 1e6;
          m.lng = Math.round(hits[0].lng * 1e6) / 1e6;
          m._pinMoved = true;
        } else {
          m.saving = false;
          m.fieldErrors.location = `Could not auto-locate "${queryStr}". Please search or tap your field on the map.`;
          m._shouldScroll = true;
          return render();
        }
      }
      try {
        const body = {
          name: m.fieldName,
          state: m.state,
          district: m.district,
          village: m.village,
          lat: m.lat,
          lng: m.lng,
          boundary: m.boundary.length >= 3 ? m.boundary : null,
          manualAreaAcres: m.manualAreaAcres || null,
          crops: m.crops,
        };
        const res = m.mode === "edit"
          ? await API.request(`/fields/${encodeURIComponent(m.fieldId)}/with-crops`, { method: "PUT", body })
          : await API.request("/fields-with-crops", { method: "POST", body });
        state.fieldEditor = null;
        await loadFarmerData();
        if (addAnother) {
          toast(`Saved "${res.field.name}". Add your next field below!`);
          render();
        } else {
          toast(m.mode === "edit" ? "Field and crops updated." : "Field saved! Viewing My Fields.");
          go("/farm");
        }
      } catch (err) {
        m.saving = false;
        const be = (err.data && err.data.fieldErrors) || {};
        m.fieldErrors = be;
        m.error = Object.keys(be).length ? "" : err.message;
        m._shouldScroll = Object.keys(be).length > 0;
        render();
      }
    }

    document.getElementById("fe-save-btn").addEventListener("click", () => doSave(false));
    document.getElementById("fe-save-more-btn")?.addEventListener("click", () => doSave(true));
    document.getElementById("fe-retry-btn")?.addEventListener("click", () => doSave(Boolean(m.lastAddAnother)));
  }

  /* ------------------------------------------------------------------------ */
  /* Shared Advisory Panel (Inline EN / हिन्दी / Listen ONLY inside panel)    */
  /* ------------------------------------------------------------------------ */
  function buildHeroAdvisoryHtml(item, opts) {
    const o = opts || {};
    if (!item) {
      return `
        <div class="empty-box">
          ${icon("sprout", 34)}
          <h3>No active crops to evaluate yet</h3>
          <p>Add a field and its crops to see tonight's frost risk and protection advice.</p>
          <a href="#/farm/new" class="btn btn-primary btn-sm">${icon("plus", 15)} Add field</a>
        </div>`;
    }

    const u = rUi(item.label);
    const al = state.adviceLang;
    const adviceText = al === "hi" ? (item.adviceHi || item.advice || "") : (item.adviceEn || item.advice || "");
    const peakLine = item.label === "Unavailable"
      ? "Forecast temporarily unavailable"
      : item.peak_hour
        ? `Peak risk around ${item.peak_hour}`
        : "Overnight assessment";
    const detailHref = o.detailHref || `#/farm/${encodeURIComponent(item.fieldId)}`;

    return `
      <article class="frost-hero level-${u.cls}">
        <div class="frost-hero-media">
          ${cropCardArtHtml(item.crop, item.crop_label_en || item.crop)}
          <span class="frost-hero-media-tag">${esc(item.fieldName)}${item.locality ? ` · ${esc(item.locality)}` : ""}</span>
        </div>
        <div class="frost-hero-panel">
          <div class="row-between">
            <div>
              <p class="frost-hindi-title">आज रात पाले का खतरा</p>
              <h2 class="frost-crop-heading">${esc(item.crop_label_en || item.crop)} — ${esc(item.fieldName)}</h2>
            </div>
            <div class="row-wrap">
              ${item.simulation ? `<span class="status-pill status-sim">SIMULATION</span>` : ""}
              ${badgeHtml(item.label)}
            </div>
          </div>

          <div class="row-wrap text-sm muted">
            <span class="row-wrap" style="gap:5px;">${icon("clock", 15)} <strong>${esc(peakLine)}</strong></span>
            ${item.stageDisplay ? `<span>· ${esc(item.stageDisplay)}</span>` : ""}
          </div>

          <div class="frost-advice-box" id="hero-advice-text">${esc(adviceText)}</div>

          <div class="row-between">
            <div class="row-wrap">
              ${o.openAdviceInline
                ? `<button id="hero-view-advice-btn" class="btn btn-primary btn-sm" type="button">View protection advice</button>`
                : `<a href="${detailHref}" class="btn btn-primary btn-sm">View protection advice</a>`}
              <button id="hero-listen-btn" class="btn btn-secondary btn-sm" type="button">${icon("volume", 15)} Listen to advice</button>
              <button id="hero-pause-btn" class="btn btn-ghost btn-sm hidden" type="button">Pause</button>
              <button id="hero-stop-btn" class="btn btn-ghost btn-sm hidden" type="button">${icon("stop", 14)} Stop</button>
            </div>
            <div class="advice-lang-group" role="group" aria-label="Advice language">
              <button type="button" class="advice-lang-btn ${al === "en" ? "active" : ""}" data-hero-lang="en">English</button>
              <button type="button" class="advice-lang-btn ${al === "hi" ? "active" : ""}" data-hero-lang="hi">हिन्दी</button>
            </div>
          </div>
          <p id="hero-voice-status" class="voice-status"></p>
        </div>
      </article>
    `;
  }

  function wireHeroAdvisoryControls(item, reRenderFn) {
    if (!item) return;
    document.querySelectorAll("[data-hero-lang]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const nextLang = btn.getAttribute("data-hero-lang");
        saveAdviceLangPref(nextLang);
        Voice.stop();
        if (typeof reRenderFn === "function") reRenderFn();
      });
    });

    const listenBtn = document.getElementById("hero-listen-btn");
    const pauseBtn = document.getElementById("hero-pause-btn");
    const stopBtn = document.getElementById("hero-stop-btn");
    const statusEl = document.getElementById("hero-voice-status");

    const onVoice = (ev) => {
      if (statusEl) {
        statusEl.textContent = ev.message || "";
        statusEl.classList.toggle("is-warn", Boolean(ev.warning));
      }
      const active = ev.state === "playing" || ev.state === "paused";
      pauseBtn?.classList.toggle("hidden", !active);
      stopBtn?.classList.toggle("hidden", !active);
      if (pauseBtn) pauseBtn.textContent = ev.state === "paused" ? "Resume" : "Pause";
    };

    listenBtn?.addEventListener("click", () => {
      const txt = state.adviceLang === "hi" ? (item.adviceHi || item.advice) : (item.adviceEn || item.advice);
      Voice.speak(txt, state.adviceLang, onVoice);
    });
    pauseBtn?.addEventListener("click", () => Voice.pause(onVoice));
    stopBtn?.addEventListener("click", () => Voice.stop(onVoice));
  }

  function weatherStripHtml(item) {
    const minAir = item && item.min_air_temp_c != null ? `${item.min_air_temp_c.toFixed(1)}°C` : "—";
    const peak = (item && item.peak_hour) || "—";
    const wind = item ? windLabel(item.wind_label, "en") : "—";
    const conf = item ? confLabel(item.confidence, "en") : "—";
    return `
      <div class="weather-strip">
        <div class="weather-metric"><div class="wm-icon">${icon("thermometer", 20)}</div><div><div class="wm-label">Lowest expected temp</div><div class="wm-val">${esc(minAir)}</div></div></div>
        <div class="weather-metric"><div class="wm-icon">${icon("clock", 20)}</div><div><div class="wm-label">Highest-risk time</div><div class="wm-val">${esc(peak)}</div></div></div>
        <div class="weather-metric"><div class="wm-icon">${icon("wind", 20)}</div><div><div class="wm-label">Wind condition</div><div class="wm-val">${esc(wind)}</div></div></div>
        <div class="weather-metric"><div class="wm-icon">${icon("shieldCheck", 20)}</div><div><div class="wm-label">Forecast confidence</div><div class="wm-val">${esc(conf)}</div></div></div>
      </div>
    `;
  }

  function fieldCardHtml(f, actionLabel, href, isDemo) {
    const active = (f.crops || []).filter((c) => c.status === "active");
    const leadCrop = (active[0] && active[0].crop) || (f.crops && f.crops[0] && f.crops[0].crop) || "wheat";
    const cropNames = active.length ? active.map((c) => esc(c.cropLabelEn || cropEn(c.crop))).join(", ") : "No active crops";
    const isLoadingWx = state.weatherLoading && f.highestRiskLabel === "Loading";
    const isCached = Boolean(f.isCached || f.dataSource === "open_meteo_cached");
    const cacheAge = f.cacheAgeMinutes != null ? `${f.cacheAgeMinutes}m ago` : (f.weatherFetchedAt ? fmtIstTime(f.weatherFetchedAt) : "");
    const tempNote = isLoadingWx
      ? `<span class="skel skel-line short" aria-label="Loading weather"></span>`
      : f.minAirTempC != null
        ? `${Number(f.minAirTempC).toFixed(1)}°C low${isCached ? ` <span class="cached-pill">Cached${cacheAge ? ` · ${esc(cacheAge)}` : ""}</span>` : ""}`
        : (f.highestRiskLabel === "Unavailable" ? `<span style="color:var(--red);">Weather temporarily unavailable</span>` : "");
    const badge = isLoadingWx
      ? `<span class="skel skel-pill" aria-label="Loading risk"></span>`
      : badgeHtml(f.highestRiskLabel || "None");
    return `
      <article class="field-card" data-field-card="${esc(f.fieldId)}">
        <div class="field-card-img">
          ${cropCardArtHtml(leadCrop, f.name)}
          <div class="field-card-badge">${badge}</div>
        </div>
        <div class="field-card-body">
          <h3 class="field-card-title">${esc(f.name)}</h3>
          <div class="text-xs muted">${esc(f.locality || f.village || "")}${f.areaAcres ? ` · ${f.areaAcres} acres` : ""}</div>
          <div class="text-sm"><strong>Crops:</strong> ${cropNames}</div>
          ${tempNote ? `<div class="text-xs" style="color:var(--brown-muted);font-weight:600;display:flex;align-items:center;flex-wrap:wrap;gap:6px;">${tempNote}</div>` : ""}
          <div class="field-card-foot">
            <a href="${href}" class="btn btn-soft btn-sm" ${isDemo ? `data-demo-open-field="${esc(f.fieldId)}"` : ""}>${esc(actionLabel)} ${icon("chevronRight", 14)}</a>
          </div>
        </div>
      </article>
    `;
  }

  function sortedFields(fields) {
    const order = { Severe: 4, High: 3, Watch: 2, Low: 1, Unavailable: 0, Loading: 0, Unsupported: -1, None: -2 };
    return (fields || []).slice().sort((a, b) => {
      const d = (order[b.highestRiskLabel] ?? -2) - (order[a.highestRiskLabel] ?? -2);
      return d !== 0 ? d : (b.highestRiskScore || 0) - (a.highestRiskScore || 0);
    });
  }

  /* ------------------------------------------------------------------------ */
  /* Simple Farmer-Friendly Night Temperature Cards (no confusing graph)      */
  /* ------------------------------------------------------------------------ */
  function simpleNightTempHtml(item) {
    if (!item || !Array.isArray(item.hourly_series) || !item.hourly_series.length) {
      return `
        <div class="simple-temp-card">
          <h2 class="section-title" style="margin:0;">Tonight's temperature outlook</h2>
          <p class="text-sm muted" style="margin:8px 0 0;">Temperature forecast is currently unavailable for this field. Please check again shortly.</p>
        </div>`;
    }
    const al = state.adviceLang;
    const isHi = al === "hi";
    const series = item.hourly_series;
    const findHour = (h) => series.find((p) => Number(p.hour) === h);
    const coldest = series.reduce((best, p) => (p.estimated_leaf_temp_c < best.estimated_leaf_temp_c ? p : best), series[0]);

    const slots = [
      { label: isHi ? "शाम · 8 PM" : "Evening · 8 PM", point: findHour(20) || series[0], role: "eve" },
      { label: isHi ? "आधी रात · 12 AM" : "Midnight · 12 AM", point: findHour(0) || series[Math.floor(series.length / 3)], role: "mid" },
      { label: isHi ? `सबसे ठंडा · ${coldest.hour_label}` : `Coldest · ${coldest.hour_label}`, point: coldest, role: "peak" },
      { label: isHi ? "सुबह · 8 AM" : "Morning · 8 AM", point: findHour(8) || series[series.length - 1], role: "morn" },
    ];

    const feelWord = (temp) => {
      if (temp <= 1) return isHi ? "पाले का खतरा" : "Frost risk";
      if (temp <= 4) return isHi ? "बहुत ठंडा" : "Very cold";
      if (temp <= 8) return isHi ? "ठंडा" : "Cold";
      return isHi ? "सामान्य ठंड" : "Cool";
    };

    const peakCls = item.label === "Severe" || item.label === "High"
      ? "is-coldest"
      : item.label === "Watch"
        ? "is-coldest-watch"
        : "is-coldest-safe";

    const airMin = item.min_air_temp_c != null ? `${item.min_air_temp_c.toFixed(0)}°C` : "—";
    const leafMin = item.min_estimated_leaf_temp_c != null ? `${item.min_estimated_leaf_temp_c.toFixed(0)}°C` : "—";
    const diffMsg = item.min_air_temp_c != null && item.min_estimated_leaf_temp_c != null
      ? (item.min_air_temp_c - item.min_estimated_leaf_temp_c >= 1.5
          ? (isHi
              ? `हवा का तापमान लगभग ${airMin} रहेगा, लेकिन साफ आसमान और शांत हवा के कारण पत्तियों पर ठंड और ज़्यादा (${leafMin} के आसपास) महसूस हो सकती है।`
              : `Air temperature drops to around ${airMin}, but under clear skies and calm wind, leaves can feel even colder (around ${leafMin}).`)
          : (isHi
              ? `बादल या हवा के कारण पत्तियां हवा के तापमान (${airMin}) से ज़्यादा नीचे नहीं गिरेंगी।`
              : `Clouds or wind keep leaf temperatures close to the air forecast (around ${airMin}).`))
      : "";

    const isCachedSrc = Boolean(item.isCached || item.data_source === "open_meteo_cached");
    const isSimSrc = item.simulation || (item.data_source && String(item.data_source).startsWith("fixture:"));
    const coordStr = item.lat != null && item.lng != null ? `${Number(item.lat).toFixed(2)}°N, ${Number(item.lng).toFixed(2)}°E` : "";
    const cacheTs = item.weatherFetchedAt ? fmtIstTime(item.weatherFetchedAt) : "";
    const srcLabel = isSimSrc
      ? (isHi ? "सिमुलेशन डेटा" : "SIMULATED")
      : isCachedSrc
        ? (isHi ? `कैश किया गया पूर्वानुमान${cacheTs ? ` · ${cacheTs}` : ""}` : `Cached forecast${item.cacheAgeMinutes != null ? ` (${item.cacheAgeMinutes}m old)` : ""}${cacheTs ? ` · ${cacheTs}` : ""}`)
        : (item.data_source === "open_meteo"
            ? (isHi ? `लाइव पूर्वानुमान${coordStr ? ` · ${coordStr}` : ""}` : `Live Open-Meteo${coordStr ? ` · ${coordStr}` : ""}`)
            : (isHi ? "मौसम पूर्वानुमान" : "Hourly outlook"));
    return `
      <div class="simple-temp-card">
        <div class="row-between">
          <h2 class="section-title" style="margin:0;">${isHi ? "आज रात का तापमान (आसान भाषा में)" : "Tonight's temperatures at a glance"}</h2>
          <span class="${isCachedSrc ? "cached-pill" : "text-xs " + (isSimSrc ? "" : "muted")}" style="${isSimSrc ? "font-weight:700;color:var(--red);" : ""}">${esc(srcLabel)}</span>
        </div>
        <div class="simple-temp-grid">
          ${slots.map((s) => `
            <div class="st-slot ${s.role === "peak" ? peakCls : ""}">
              <div class="st-time">${esc(s.label)}</div>
              <div class="st-temp">${s.point && s.point.temp_c != null ? `${Math.round(s.point.temp_c)}°C` : "—"}</div>
              <div class="st-feel">${s.point && s.point.temp_c != null ? esc(feelWord(s.point.estimated_leaf_temp_c)) : "—"}</div>
            </div>
          `).join("")}
        </div>
        ${diffMsg ? `<p class="st-plain-note">${esc(diffMsg)}</p>` : ""}
      </div>
    `;
  }

  /* ------------------------------------------------------------------------ */
  /* Click-to-Expand In-Depth Practical Protection Guide                      */
  /* Only opens when the farmer clicks to learn more.                         */
  /* ------------------------------------------------------------------------ */
  const CROP_DEEP_ADVICE = {
    potato: {
      en: {
        evening: [
          "Give light irrigation before sunset — moist soil holds warmth overnight.",
          "Place dry straw, grass, or crop residue loosely over young rows if available.",
          "Prepare small piles of dry leaves/grass on the upwind field edge for gentle smoke only if safe and allowed locally.",
        ],
        overnight: [
          "Check tender low-lying corners of the field just before sunrise (5–6 AM).",
          "If frost forms on leaves, avoid walking through the field until sunlight warms the plants.",
        ],
        avoid: [
          "Do not flood the field heavily — standing water harms potato roots.",
          "Do not apply unverified chemical sprays claiming to stop frost.",
        ],
        checks: ["Light evening irrigation done", "Young plants covered / mulched", "Low corners checked after sunrise"],
      },
      hi: {
        evening: [
          "शाम को सूर्यास्त से पहले हल्की सिंचाई करें — नम मिट्टी रात भर गर्माहट रोककर रखती है।",
          "अगर संभव हो तो छोटे पौधों की क्यारियों पर सूखा पुआल या घास की हल्की परत डाल दें।",
          "यदि स्थानीय रूप से सुरक्षित हो, तो हवा की दिशा वाली मेड़ पर हल्के धुएं की तैयारी रखें।",
        ],
        overnight: [
          "सुबह सूर्योदय से पहले (5–6 बजे) खेत के निचले और खुले हिस्सों पर नज़र रखें।",
          "पत्तों पर सफेद पाला दिखे तो धूप निकलने तक खेत में ज़्यादा न घूमें।",
        ],
        avoid: [
          "खेत में बहुत ज़्यादा पानी न भरें — जलभराव से आलू की जड़ों को नुकसान होता है।",
          "पाला रोकने के नाम पर बिना कृषि अधिकारी से पूछे कोई दवा या रसायन न छिड़कें।",
        ],
        checks: ["शाम को हल्की सिंचाई की", "छोटे पौधों को पुआल/घास से ढका", "सुबह धूप निकलने पर पत्तों की जांच की"],
      },
    },
    mustard: {
      en: {
        evening: [
          "Apply light evening irrigation if soil is dry, especially during flowering and pod setting.",
          "Keep gentle smoke near the upwind border of the field if local rules allow.",
        ],
        overnight: [
          "Watch flowering plants after midnight on clear, calm nights.",
          "Inspect young yellow blooms and soft pods after morning sun warms them.",
        ],
        avoid: [
          "Avoid heavy irrigation in mature mustard close to harvest.",
          "Do not rely on unverified foliar chemicals.",
        ],
        checks: ["Soil moisture checked", "Evening light irrigation done if dry", "Flowers and pods inspected in morning"],
      },
      hi: {
        evening: [
          "फूल और फली बनते समय मिट्टी सूखी हो तो शाम को हल्की सिंचाई करें।",
          "अगर सुरक्षित और अनुमति हो तो हवा आने वाली मेड़ पर हल्का धुआं करें।",
        ],
        overnight: [
          "साफ आसमान और शांत हवा वाली रात में फूल वाली फसल पर खास ध्यान दें।",
          "सुबह धूप आने के बाद पीले फूलों और कच्ची फलियों की जांच करें।",
        ],
        avoid: [
          "कटाई के करीब तैयार सरसों में भारी सिंचाई न करें।",
          "बिना विशेषज्ञ सलाह के कोई अनजाना छिड़काव न करें।",
        ],
        checks: ["मिट्टी की नमी जांची", "सूखी होने पर शाम को हल्की सिंचाई की", "सुबह फूल और फलियों की जांच की"],
      },
    },
    wheat: {
      en: {
        evening: [
          "Wheat generally handles mild frost better than potato or tomato — give light irrigation only if soil is very dry.",
          "Pay closer attention if your wheat is currently in the booting or flowering stage.",
        ],
        overnight: [
          "No heavy overnight action needed in most cases unless temperatures stay below freezing.",
          "Inspect young ear heads after sunrise on severe cold mornings.",
        ],
        avoid: [
          "Avoid standing water in cold clay soils.",
          "Do not panic-spray pesticides or fertilizers during a cold snap.",
        ],
        checks: ["Checked whether wheat is flowering", "Soil moisture checked", "Morning visual check done"],
      },
      hi: {
        evening: [
          "गेहूं आलू या टमाटर की तुलना में हल्का पाला बेहतर सहता है — मिट्टी बहुत सूखी हो तभी शाम को हल्की सिंचाई करें।",
          "यदि बाली या फूल निकल रहे हों तो थोड़ा ज़्यादा ध्यान दें।",
        ],
        overnight: [
          "सामान्य ठंडी रात में भारी तैयारी की ज़रूरत नहीं होती।",
          "ज़्यादा ठंड होने पर सुबह धूप निकलने के बाद बालियों की जांच करें।",
        ],
        avoid: [
          "ठंडी चिकनी मिट्टी में पानी खड़ा न होने दें।",
          "ठंड के समय घबराकर कोई दवा या खाद का छिड़काव न करें।",
        ],
        checks: ["बाली/फूल की अवस्था जांची", "मिट्टी में नमी देखी", "सुबह खेत की सामान्य जांच की"],
      },
    },
    tomato: {
      en: {
        evening: [
          "Cover nursery beds and young tomato plants overnight using plastic sheets, jute sacks, or thatch.",
          "Harvest any ripe or nearly-ready tomatoes before the cold night begins.",
          "Apply light evening irrigation around the soil base to help hold warmth.",
        ],
        overnight: [
          "Keep plastic covers slightly lifted off the leaves so cold plastic does not touch foliage directly.",
          "Remove covers in the morning once sunlight arrives so plants get air and warmth.",
        ],
        avoid: [
          "Do not leave plastic covers sealed all day after sunrise.",
          "Do not wet the leaves late at night.",
        ],
        checks: ["Ripe tomatoes harvested early", "Nursery/plants covered before nightfall", "Covers removed after sunrise"],
      },
      hi: {
        evening: [
          "नर्सरी और छोटे टमाटर के पौधों को रात में पॉलीथिन, जूट के बोरे या छप्पर से ढकें।",
          "जो टमाटर पक चुके हैं या तुड़ाई लायक हैं, उन्हें ठंडी रात से पहले तोड़ लें।",
          "जड़ों के पास मिट्टी में हल्की सिंचाई करें ताकि गर्माहट बनी रहे।",
        ],
        overnight: [
          "पॉलीथिन को पत्तियों से थोड़ा ऊपर रखें ताकि सीधी ठंड पत्तों को न लगे।",
          "सुबह धूप निकलने पर ढक्कन हटा दें ताकि हवा और रोशनी मिल सके।",
        ],
        avoid: [
          "दिन में धूप निकलने के बाद पॉलीथिन को बंद न रखें।",
          "देर रात पत्तों के ऊपर पानी न छिड़कें।",
        ],
        checks: ["तैयार टमाटर शाम से पहले तोड़े", "पौधों को रात में ढका", "सुबह धूप के बाद ढक्कन हटाया"],
      },
    },
    peas: {
      en: {
        evening: [
          "Give light evening irrigation if the topsoil is dry.",
          "Harvest mature, filled pea pods ahead of a severe cold night.",
          "Place straw or dry grass mulch near young tender vines.",
        ],
        overnight: [
          "Check tender flowering rows in low-lying parts of the field at dawn.",
        ],
        avoid: [
          "Do not flood the rows heavily.",
          "Avoid unverified sprays or homemade chemical mixes.",
        ],
        checks: ["Ready pea pods harvested", "Light irrigation if soil dry", "Morning pod check"],
      },
      hi: {
        evening: [
          "मिट्टी सूखी होने पर शाम को हल्की सिंचाई करें।",
          "तैयार मटर की फलियों की तुड़ाई ठंडी रात से पहले कर लें।",
          "छोटी और नाज़ुक बेलों के पास सूखा पुआल या घास की हल्की परत रखें।",
        ],
        overnight: [
          "सुबह निचले हिस्सों में फूल वाली पंक्तियों की जांच करें।",
        ],
        avoid: [
          "खेत में भारी जलभराव न करें।",
          "किसी अनजाने छिड़काव या रासायनिक मिश्रण का प्रयोग न करें।",
        ],
        checks: ["तैयार फलियां तोड़ीं", "सूखी मिट्टी में हल्की सिंचाई की", "सुबह जांच की"],
      },
    },
  };

  function adviceStorageKey(item) {
    return `k1_chk_${item.fieldId || "demo"}_${item.crop || "crop"}_${item.alert_date || "today"}`;
  }

  function loadChecks(key) {
    try { return JSON.parse(localStorage.getItem(key) || "{}"); } catch (_) { return {}; }
  }

  function saveChecks(key, obj) {
    try { localStorage.setItem(key, JSON.stringify(obj)); } catch (_) {}
  }

  function inDepthAdviceHtml(item) {
    if (!item) return "";
    const isHi = state.adviceLang === "hi";
    const key = String(item.crop || "potato").toLowerCase();
    const pack = CROP_DEEP_ADVICE[key] || CROP_DEEP_ADVICE[key === "vegetables" ? "tomato" : "potato"];
    const g = isHi ? pack.hi : pack.en;
    const sk = adviceStorageKey(item);
    const saved = loadChecks(sk);

    return `
      <details id="deep-advice-section" class="deep-advice-box form-target">
        <summary>
          <span>${isHi ? "विस्तार से बचाव के तरीके और चेकलिस्ट देखें" : "Want in-depth protection advice & tonight's checklist?"}</span>
          ${icon("chevronDown", 18)}
        </summary>
        <div class="deep-advice-body">
          <div class="da-grid">
            <div class="da-col">
              <h4>${isHi ? "शाम 7 बजे से पहले क्या करें" : "This evening (before 7 PM)"}</h4>
              <ul>${g.evening.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
            </div>
            <div class="da-col">
              <h4>${isHi ? "रात और सुबह क्या ध्यान रखें" : "Overnight & morning"}</h4>
              <ul>${g.overnight.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
            </div>
            <div class="da-col da-avoid">
              <h4>${isHi ? "किन बातों से बचें" : "What to avoid"}</h4>
              <ul>${g.avoid.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
            </div>
          </div>

          <div class="da-checklist">
            <strong class="text-sm" style="color:var(--brown);">${isHi ? "आज रात की छोटी चेकलिस्ट (टिक करें)" : "Tonight's quick checklist"}</strong>
            ${g.checks.map((label, idx) => {
              const checked = Boolean(saved[idx]);
              return `
                <label class="da-check-item ${checked ? "done" : ""}">
                  <input type="checkbox" data-da-key="${esc(sk)}" data-da-idx="${idx}" ${checked ? "checked" : ""} />
                  <span>${esc(label)}</span>
                </label>`;
            }).join("")}
          </div>

          <p class="text-xs muted" style="margin:0;">
            ${isHi
              ? "यह सामान्य कृषि बचाव सलाह है। अधिक जानकारी के लिए अपने स्थानीय कृषि विज्ञान केंद्र (KVK) या कृषि अधिकारी से संपर्क करें।"
              : "General protective guidance only — please verify local practices with your Krishi Vigyan Kendra (KVK) or agriculture officer."}
          </p>
        </div>
      </details>
    `;
  }

  function wireDeepAdviceChecklists() {
    document.querySelectorAll("[data-da-key]").forEach((cb) => {
      cb.addEventListener("change", () => {
        const k = cb.getAttribute("data-da-key");
        const i = cb.getAttribute("data-da-idx");
        const obj = loadChecks(k);
        obj[i] = cb.checked;
        saveChecks(k, obj);
        cb.closest(".da-check-item")?.classList.toggle("done", cb.checked);
      });
    });
  }

  /* ------------------------------------------------------------------------ */
  /* Unified Personalized Home (#/ when authenticated, #/home)                */
  /* Order: Nav -> Compact Hero -> 5-State Frost Status -> Fields -> Forecast */
  /* ------------------------------------------------------------------------ */
  function evaluateFarmStatus(rd) {
    const fields = rd.fields || [];
    const plantings = rd.plantings || [];
    const unsupported = plantings.filter((p) => p.label === "Unsupported" || p.supportedForFrost === false);
    const unavailable = plantings.filter((p) => p.label === "Unavailable" || p.riskUnavailable);
    const evaluated = plantings.filter((p) => !["Unavailable", "Unsupported"].includes(p.label) && !p.riskUnavailable && p.supportedForFrost !== false);
    const highSevere = evaluated
      .filter((p) => p.label === "Severe" || p.label === "High")
      .sort((a, b) => ((b.label === "Severe") - (a.label === "Severe")) || ((b.score || 0) - (a.score || 0)));
    const watch = evaluated
      .filter((p) => p.label === "Watch")
      .sort((a, b) => (b.score || 0) - (a.score || 0));
    const monitoredFieldIds = new Set(evaluated.map((p) => p.fieldId));

    let mode = "all_low";
    if (!fields.length || !plantings.length) mode = "no_crops";
    else if (highSevere.length > 0) mode = "high_severe";
    else if (watch.length > 0) mode = "watch";
    else if (unavailable.length > 0 || unsupported.length > 0) mode = "unavailable";
    else mode = "all_low";

    return {
      mode,
      fields,
      plantings,
      evaluated,
      unavailable,
      unsupported,
      highSevere,
      watch,
      monitoredFieldCount: monitoredFieldIds.size,
      affectedFieldCount: new Set([...highSevere, ...watch].map((p) => p.fieldId)).size,
      highFieldCount: new Set(highSevere.map((p) => p.fieldId)).size,
      watchFieldCount: new Set(watch.map((p) => p.fieldId)).size,
    };
  }

  function renderHome() {
    const rd = state.riskData || { fields: [], plantings: [], mostUrgent: null };
    const acc = state.account || {};
    const first = String(acc.fullName || "Farmer").split(/\s+/)[0];
    const st = evaluateFarmStatus(rd);
    const fields = sortedFields(st.fields);
    const homeFilter = state.homeFieldFilter || "all";
    const filteredHomeFields = fields.filter((f) => {
      if (homeFilter === "attention") return ["Severe", "High", "Watch", "Unavailable", "Unsupported"].includes(f.highestRiskLabel);
      if (homeFilter === "low") return f.highestRiskLabel === "Low";
      return true;
    }).slice(0, 6);

    const loc = [acc.village, acc.city, acc.state].filter(Boolean).join(", ")
      || (st.evaluated[0] && st.evaluated[0].locality)
      || (fields[0] && fields[0].locality)
      || "India";
    const al = state.adviceLang;
    const forecastRef = st.highSevere[0] || st.watch[0] || st.evaluated[0] || null;
    const minAirVals = st.evaluated.map((p) => p.min_air_temp_c).filter((v) => typeof v === "number");
    const lowestAirAll = minAirVals.length ? `${Math.min(...minAirVals).toFixed(1)}°C` : "—";
    const hasCached = st.evaluated.some((p) => p.isCached || p.data_source === "open_meteo_cached");
    const hasFixture = st.evaluated.some((p) => p.simulation || (p.data_source && String(p.data_source).startsWith("fixture:")));
    const sourceText = rd.sampleDataMode || hasFixture
      ? "SIMULATED FIXTURE"
      : state.weatherLoading
        ? "Fetching live forecast…"
        : st.unavailable.length && !st.evaluated.length
          ? "Weather temporarily unavailable"
          : hasCached
            ? "Cached forecast"
            : "Live forecast (Open-Meteo)";

    const partialNoteHtml = (st.unavailable.length > 0 || st.unsupported.length > 0) && st.mode !== "unavailable"
      ? `<div class="partial-cov-note">${icon("info", 14)} Incomplete frost monitoring: ${[
          st.unavailable.length ? `${st.unavailable.length} crop(s) missing forecast` : "",
          st.unsupported.length ? `${st.unsupported.length} crop(s) not yet supported for frost risk` : "",
        ].filter(Boolean).join(" · ")}.</div>`
      : "";

    let statusSectionHtml = "";
    let activeAdvisoryItem = null;

    if (state.weatherLoading && st.fields.length) {
      statusSectionHtml = `
        <section class="unavail-card" aria-label="Fetching weather">
          <div class="row-wrap" style="gap:16px;flex:1;">
            <span class="skel skel-pill" style="width:52px;height:52px;border-radius:14px;"></span>
            <div style="flex:1;min-width:200px;">
              <h2 class="safe-summary-h" style="margin:0 0 6px;">Checking tonight's live weather…</h2>
              <span class="skel skel-line short"></span>
            </div>
          </div>
        </section>`;
    } else if (st.mode === "no_crops") {
      // State E: No active fields or crops
      statusSectionHtml = `
        <section class="unavail-card" aria-label="Get started">
          <div class="row-wrap" style="gap:16px;">
            <div class="safe-shield-wrap" style="background:var(--cream);color:var(--brown);box-shadow:none;border:1px solid #DDD27A;">
              ${icon("sprout", 30)}
            </div>
            <div>
              <h2 class="safe-summary-h">Let's protect your first crop.</h2>
              <p class="safe-summary-sub">Add a field and its active crops so KisanOne can monitor tonight's frost risk for you.</p>
            </div>
          </div>
          <a href="#/farm/new" class="btn btn-primary">${icon("plus", 16)} Add Field</a>
        </section>`;
    } else if (st.mode === "unavailable") {
      // State D: Forecast unavailable OR unsupported active crops (NEVER show green all-safe!)
      const onlyUnsupported = st.unavailable.length === 0 && st.unsupported.length > 0;
      statusSectionHtml = `
        <section class="unavail-card" aria-label="Forecast coverage notice">
          <div class="row-wrap" style="gap:16px;">
            <div class="safe-shield-wrap" style="background:var(--cream);color:var(--brown);box-shadow:none;border:1px solid #DDD27A;">
              ${icon(onlyUnsupported ? "info" : "alertTriangle", 28)}
            </div>
            <div>
              <h2 class="safe-summary-h">${onlyUnsupported ? "Crop-specific frost monitoring is not yet available." : "Frost outlook currently unavailable."}</h2>
              <p class="safe-summary-sub">${
                onlyUnsupported
                  ? `${st.evaluated.length} of ${st.plantings.length} active crop(s) have frost monitoring. General weather conditions are shown below.`
                  : `Weather forecasts could not be retrieved for ${st.unavailable.length} active crop(s).${st.unsupported.length ? ` ${st.unsupported.length} crop(s) also lack calibrated frost thresholds.` : ""}`
              }</p>
            </div>
          </div>
          ${onlyUnsupported ? `<button id="btn-jump-forecast" class="btn btn-secondary btn-sm" type="button">View Weather</button>` : `<button id="home-retry-risk" class="btn btn-primary btn-sm" type="button">${icon("replay", 15)} Retry</button>`}
        </section>`;
    } else if (st.mode === "all_low") {
      // State A: All fields evaluated & LOW risk — compact reassurance ONLY (NO random crop/field/advice!)
      const condParts = forecastRef
        ? [skyLabel(forecastRef.sky_label, "en"), windLabel(forecastRef.wind_label, "en")].filter((x) => x && x !== "Unknown").join(" · ")
        : "";
      statusSectionHtml = `
        <section class="safe-summary-card" aria-label="Farm-wide frost status">
          <div class="safe-shield-wrap" aria-hidden="true">${icon("shieldCheck", 34)}</div>
          <div>
            <h2 class="safe-summary-h">Your fields look safe tonight.</h2>
            <p class="safe-summary-hi">आज रात पाले का खतरा कम है।</p>
            <p class="safe-summary-sub">No significant frost risk is expected across your monitored crops tonight. Forecasts can shift overnight, so check back if clear cold weather develops.</p>
            <div class="safe-meta-pills">
              <span class="sage-pill">${icon("farm", 14)} ${st.monitoredFieldCount} field${st.monitoredFieldCount === 1 ? "" : "s"} monitored</span>
              <span class="sage-pill">${icon("thermometer", 14)} Lowest expected air: ${esc(lowestAirAll)} across monitored fields</span>
              ${condParts ? `<span class="sage-pill">${icon("cloudSun", 14)} ${esc(condParts)}</span>` : ""}
              ${rd.lastUpdated ? `<span class="sage-pill">${icon("clock", 14)} Updated ${esc(fmtIstTime(rd.lastUpdated))}</span>` : ""}
            </div>
          </div>
          <div>
            <button id="btn-jump-forecast" class="btn btn-secondary btn-sm" type="button">View Forecast ${icon("chevronDown", 15)}</button>
          </div>
        </section>`;
    } else if (st.mode === "watch") {
      // State B: Watch / moderate risk — warm cream #F4F0BB distinct panel
      const lead = st.watch[0];
      activeAdvisoryItem = lead;
      const adviceTxt = al === "hi" ? (lead.adviceHi || lead.advice || "") : (lead.adviceEn || lead.advice || "");
      statusSectionHtml = `
        <section class="watch-warning-card" aria-label="Frost watch">
          <div class="watch-warning-band">
            <span class="row-wrap">${icon("info", 18)} <span>Keep an eye on tonight's conditions.</span>${lead.simulation ? ` <span class="status-pill status-sim">SIMULATION</span>` : ""}</span>
            ${badgeHtml("Watch")}
          </div>
          <div class="home-alert-body">
            <div class="affected-more-list" style="margin-top:0;">
              ${st.watch.map((p) => `
                <div class="affected-more-row" style="background:#FFFFFF;border-color:#E3DA8E;">
                  <div>
                    <strong>${esc(p.crop_label_en || p.crop)} — ${esc(p.fieldName)}</strong>
                    <span class="text-xs muted" style="margin-left:8px;">Expected window around ${esc(p.peak_hour || "early morning")}</span>
                  </div>
                  <a href="#/farm/${encodeURIComponent(p.fieldId)}" class="btn btn-secondary btn-sm">View Advice</a>
                </div>
              `).join("")}
            </div>
            <div class="frost-advice-box" style="background:#FFFFFF;border-left-color:var(--watch-solid);">${esc(adviceTxt)}</div>
            <div class="row-between">
              <div class="row-wrap">
                <button id="hero-listen-btn" class="btn btn-secondary btn-sm" type="button">${icon("volume", 15)} Listen to Advice</button>
                <button id="hero-pause-btn" class="btn btn-ghost btn-sm hidden" type="button">Pause</button>
                <button id="hero-stop-btn" class="btn btn-ghost btn-sm hidden" type="button">${icon("stop", 14)} Stop</button>
                <button id="btn-jump-forecast" class="btn btn-ghost btn-sm" type="button">View Forecast</button>
              </div>
              <div class="advice-lang-group" role="group" aria-label="Advisory language">
                <button type="button" class="advice-lang-btn ${al === "en" ? "active" : ""}" data-hero-lang="en">English</button>
                <button type="button" class="advice-lang-btn ${al === "hi" ? "active" : ""}" data-hero-lang="hi">हिंदी</button>
              </div>
            </div>
            <p id="hero-voice-status" class="voice-status"></p>
            ${partialNoteHtml}
          </div>
        </section>`;
    } else {
      // State C: High or Severe risk — prominent Crimson Red #DA2C38!
      const lead = st.highSevere[0];
      activeAdvisoryItem = lead;
      const others = [...st.highSevere.slice(1), ...st.watch];
      const adviceTxt = al === "hi" ? (lead.adviceHi || lead.advice || "") : (lead.adviceEn || lead.advice || "");
      const minLeaf = lead.min_estimated_leaf_temp_c != null ? `${lead.min_estimated_leaf_temp_c.toFixed(1)}°C` : "—";
      statusSectionHtml = `
        <section class="severe-warning-card" aria-label="Frost warning tonight">
          <div class="severe-warning-band">
            <span class="row-wrap" style="font-size:1rem;">${icon("alertOctagon", 20)} <span>Frost warning tonight</span>${lead.simulation ? ` <span class="status-pill" style="background:rgba(255,255,255,0.2);color:#fff;border-color:rgba(255,255,255,0.4);">SIMULATION</span>` : ""}</span>
            <span class="status-count-pill">${st.affectedFieldCount} affected field${st.affectedFieldCount === 1 ? "" : "s"}</span>
          </div>
          <div class="home-alert-body">
            <div class="row-between">
              <h2 class="home-alert-headline">${esc(lead.crop_label_en || lead.crop)} — ${esc(lead.fieldName)}</h2>
              ${badgeHtml(lead.label)}
            </div>
            <div class="home-alert-facts">
              <div class="ha-fact"><div class="ha-fact-k">Affected field</div><div class="ha-fact-v">${esc(lead.fieldName)}</div></div>
              <div class="ha-fact"><div class="ha-fact-k">Affected crop</div><div class="ha-fact-v">${esc(lead.crop_label_en || lead.crop)}</div></div>
              <div class="ha-fact"><div class="ha-fact-k">Critical window</div><div class="ha-fact-v">${esc(lead.peak_hour || "—")}</div></div>
              <div class="ha-fact"><div class="ha-fact-k">Est. min leaf temp</div><div class="ha-fact-v">${esc(minLeaf)}</div></div>
            </div>

            <div class="frost-advice-box" style="background:var(--red-soft);border-color:var(--red-border);border-left-color:var(--red);">${esc(adviceTxt)}</div>

            <div class="row-between">
              <div class="row-wrap">
                <a href="#/farm/${encodeURIComponent(lead.fieldId)}" class="btn btn-danger btn-sm">View Protection Advice</a>
                <button id="hero-listen-btn" class="btn btn-secondary btn-sm" type="button">${icon("volume", 15)} Listen to Advice</button>
                <button id="hero-pause-btn" class="btn btn-ghost btn-sm hidden" type="button">Pause</button>
                <button id="hero-stop-btn" class="btn btn-ghost btn-sm hidden" type="button">${icon("stop", 14)} Stop</button>
                <button id="btn-jump-forecast" class="btn btn-ghost btn-sm" type="button">View Forecast</button>
              </div>
              <div class="advice-lang-group" role="group" aria-label="Advisory language">
                <button type="button" class="advice-lang-btn ${al === "en" ? "active" : ""}" data-hero-lang="en">English</button>
                <button type="button" class="advice-lang-btn ${al === "hi" ? "active" : ""}" data-hero-lang="hi">हिंदी</button>
              </div>
            </div>
            <p id="hero-voice-status" class="voice-status"></p>

            ${others.length ? `
              <div style="border-top:1px solid var(--border);padding-top:14px;">
                <div class="text-sm" style="font-weight:700;color:var(--brown);margin-bottom:8px;">All other affected crops tonight (${others.length})</div>
                <div class="affected-more-list" style="margin-top:0;">
                  ${others.map((p) => {
                    const pLeaf = p.min_estimated_leaf_temp_c != null ? `${p.min_estimated_leaf_temp_c.toFixed(1)}°C leaf` : "";
                    return `
                      <div class="affected-more-row" style="flex-wrap:wrap;gap:10px;">
                        <div style="min-width:180px;">
                          <strong>${esc(p.crop_label_en || p.crop)} — ${esc(p.fieldName)}</strong>
                          <div class="text-xs muted" style="margin-top:2px;">
                            ${esc(p.locality || p.village || "")}${p.peak_hour ? ` · Peak ${esc(p.peak_hour)}` : ""}${pLeaf ? ` · Est. ${esc(pLeaf)}` : ""}
                          </div>
                        </div>
                        <div class="row-wrap">
                          ${badgeHtml(p.label)}
                          <a href="#/farm/${encodeURIComponent(p.fieldId)}" class="btn btn-secondary btn-sm">View Advice</a>
                        </div>
                      </div>`;
                  }).join("")}
                </div>
              </div>` : ""}
            ${partialNoteHtml}
          </div>
        </section>`;
    }

    const weatherHtml = forecastRef ? `
      <section id="home-forecast-section" class="stack-sm">
        <div class="row-between">
          <h2 class="section-title" style="margin:0;">Overnight forecast overview${forecastRef.fieldName ? ` <span class="text-sm muted" style="font-weight:500;">— ${esc(forecastRef.fieldName)}</span>` : ""}</h2>
          <div class="row-wrap">
            <span class="source-pill ${forecastRef.simulation || rd.sampleDataMode ? "is-sim" : ""}">${esc(sourceText)}</span>
            ${rd.lastUpdated ? `<span class="text-xs muted">Updated ${esc(fmtIstTime(rd.lastUpdated))}</span>` : ""}
          </div>
        </div>
        <div class="weather-cream-strip">
          <div class="weather-cream-tile"><div class="wm-icon">${icon("thermometer", 20)}</div><div><div class="wm-label">Lowest air temp (monitored)</div><div class="wm-val">${esc(lowestAirAll)}</div></div></div>
          <div class="weather-cream-tile"><div class="wm-icon">${icon("wind", 20)}</div><div><div class="wm-label">Wind speed</div><div class="wm-val">${forecastRef.avg_wind_kmh != null ? `${forecastRef.avg_wind_kmh} km/h` : esc(windLabel(forecastRef.wind_label, "en"))}</div></div></div>
          <div class="weather-cream-tile"><div class="wm-icon">${icon("cloudSun", 20)}</div><div><div class="wm-label">Humidity</div><div class="wm-val">${forecastRef.avg_humidity_pct != null ? `${Math.round(forecastRef.avg_humidity_pct)}%` : "—"}</div></div></div>
          <div class="weather-cream-tile"><div class="wm-icon">${icon("info", 20)}</div><div><div class="wm-label">Cloud conditions</div><div class="wm-val">${esc(skyLabel(forecastRef.sky_label, "en"))}</div></div></div>
        </div>
        <details id="home-forecast-toggle" class="why-box">
          <summary><span>Interactive hourly forecast (air temp vs. estimated leaf temp)</span>${icon("chevronDown", 18)}</summary>
          <div style="margin-top:14px;">
            <p class="text-xs muted" style="margin:0 0 10px;">Hover or tap any hour to inspect temperatures, wind, cloud cover, and humidity. Forecast air temperature (2m) is distinct from estimated leaf/ground temperature.</p>
            <div class="chart-wrap"><canvas id="home-forecast-chart"></canvas></div>
          </div>
        </details>
      </section>` : "";

    const showFilters = fields.length >= 2 && (st.affectedFieldCount > 0 || st.unavailable.length > 0);
    const html = `
      <section class="home-hero" aria-label="Welcome">
        <img class="home-hero-bg" src="assets/hero-farmland.jpg" alt="Green Indian farmland during a calm winter morning" loading="eager" />
        <div class="home-hero-scrim" aria-hidden="true"></div>
        <div class="home-hero-inner">
          <h1 class="home-hero-greeting">${esc(istGreeting(first))}</h1>
          <p class="home-hero-hindi">हर फसल की सुरक्षा, हर किसान का भरोसा</p>
          <div class="home-hero-meta">
            <span class="row-wrap" style="gap:5px;">${icon("mapPin", 15)} ${esc(loc)}</span>
            <span class="row-wrap" style="gap:5px;">${icon("calendar", 15)} ${esc(fmtDateToday())} (IST)</span>
          </div>
        </div>
      </section>

      <div class="home-body-wrap stack-lg">
        ${statusSectionHtml}

        <section class="stack-sm">
          <div class="row-between">
            <div class="row-wrap" style="gap:12px;">
              <h2 class="section-title" style="margin:0;font-size:1.28rem;">My Fields — मेरे खेत</h2>
              ${showFilters ? `
                <div class="filter-chips" role="group" aria-label="Filter fields">
                  <button type="button" class="filter-chip ${homeFilter === "all" ? "active" : ""}" data-hf="all">All Fields</button>
                  <button type="button" class="filter-chip ${homeFilter === "attention" ? "active-danger" : ""}" data-hf="attention">Needs Attention</button>
                  <button type="button" class="filter-chip ${homeFilter === "low" ? "active" : ""}" data-hf="low">Low Risk</button>
                </div>` : ""}
            </div>
            <div class="row-wrap">
              ${fields.length > 0 ? `<a href="#/farm" class="btn btn-secondary btn-sm">View all fields</a>` : ""}
              <a href="#/farm/new" class="btn btn-primary btn-sm">${icon("plus", 15)} Add Field</a>
            </div>
          </div>
          ${fields.length ? (filteredHomeFields.length ? `
            <div class="home-fields-grid">
              ${filteredHomeFields.map((f) => fieldCardHtml(f, "View details", `#/farm/${encodeURIComponent(f.fieldId)}`, false)).join("")}
            </div>` : `<div class="card muted text-sm">No fields match this filter.</div>`) : `
            <div class="empty-box">
              ${icon("farm", 36)}
              <h3>No fields added yet</h3>
              <p>Add your first field and its crops to see personalized overnight frost alerts.</p>
              <a href="#/farm/new" class="btn btn-primary">${icon("plus", 16)} Add First Field</a>
            </div>`}
        </section>

        ${weatherHtml}
      </div>

      <footer class="home-mini-footer">
        <div class="home-mini-footer-inner">
          <span><strong>KisanOne</strong> · One person. One moment. One winter night.</span>
          <span>Estimated frost guidance — verify critical decisions with your local KVK / agriculture officer.</span>
        </div>
      </footer>
    `;
    renderShell("home", html, { isFullBleed: true });
    if (activeAdvisoryItem) wireHeroAdvisoryControls(activeAdvisoryItem, renderHome);

    document.getElementById("home-retry-risk")?.addEventListener("click", async () => {
      try {
        toast("Retrying forecast…");
        await loadFarmerData();
        renderHome();
      } catch (err) { toast(err.message); }
    });

    document.querySelectorAll("[data-hf]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.homeFieldFilter = btn.getAttribute("data-hf");
        renderHome();
      });
    });

    document.querySelectorAll("[data-field-card]").forEach((card) => {
      card.setAttribute("tabindex", "0");
      card.addEventListener("click", (e) => {
        if (e.target.closest("a, button")) return;
        go(`/farm/${encodeURIComponent(card.getAttribute("data-field-card"))}`);
      });
      card.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          go(`/farm/${encodeURIComponent(card.getAttribute("data-field-card"))}`);
        }
      });
    });

    const ft = document.getElementById("home-forecast-toggle");
    if (ft && forecastRef) {
      ft.addEventListener("toggle", () => {
        if (ft.open) {
          if (activeChart) { try { activeChart.destroy(); } catch (_) {} activeChart = null; }
          renderTempChart(document.getElementById("home-forecast-chart"), forecastRef);
        }
      });
    }
    document.getElementById("btn-jump-forecast")?.addEventListener("click", () => {
      const fDetails = document.getElementById("home-forecast-toggle");
      if (fDetails) {
        fDetails.open = true;
        fDetails.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    });
  }

  /* ------------------------------------------------------------------------ */
  /* My Farm (#/farm)                                                         */
  /* ------------------------------------------------------------------------ */
  function renderFarm() {
    const rd = state.riskData || { fields: [] };
    const allFields = sortedFields(rd.fields);
    const seasons = [...new Set(allFields.flatMap((f) => (f.crops || []).map((c) => c.season)).filter(Boolean))];
    const filtered = state.farmSeasonFilter === "all"
      ? allFields
      : allFields.filter((f) => (f.crops || []).some((c) => c.season === state.farmSeasonFilter));

    const html = `
      <div class="wrap stack">
        <div class="page-head">
          <div>
            <h1 class="page-title">My Farm — मेरे खेत</h1>
            <p class="page-sub">All your fields arranged from highest risk to lowest risk. Map markers show approximate field locations, not measured microclimate sensors.</p>
          </div>
          <div class="row-wrap">
            ${seasons.length > 1 ? `
              <select id="farm-season-filter" class="select" style="width:auto;min-height:40px;">
                <option value="all">All seasons</option>
                ${seasons.map((s) => `<option value="${esc(s)}" ${state.farmSeasonFilter === s ? "selected" : ""}>${esc(s)}</option>`).join("")}
              </select>` : ""}
            <a href="#/farm/new" class="btn btn-primary btn-sm">${icon("plus", 16)} Add Field</a>
          </div>
        </div>

        ${allFields.length ? `
          <div class="map-fields-split">
            <div class="map-panel">
              <div id="myfarm-map" class="map-canvas map-tall"></div>
              <p class="field-hint" style="margin-top:8px;">Switch between Road map and Satellite view from the top-right layer button.</p>
            </div>
            <div class="fields-grid">
              ${filtered.map((f) => fieldCardHtml(f, "View details", `#/farm/${encodeURIComponent(f.fieldId)}`, false)).join("")}
            </div>
          </div>
        ` : `
          <div class="empty-box">
            ${icon("farm", 38)}
            <h3>No fields added yet</h3>
            <p>Add your first field and its crops together in one simple step.</p>
            <a href="#/farm/new" class="btn btn-primary">${icon("plus", 16)} Add Field</a>
          </div>`}
      </div>
    `;
    renderShell("farm", html);

    document.getElementById("farm-season-filter")?.addEventListener("change", (e) => {
      state.farmSeasonFilter = e.target.value;
      renderFarm();
    });

    if (allFields.length) {
      const selectFieldCard = (fid, scroll) => {
        document.querySelectorAll("[data-field-card]").forEach((c) => {
          const match = c.getAttribute("data-field-card") === fid;
          c.classList.toggle("is-selected", match);
          if (match && scroll) c.scrollIntoView({ behavior: "smooth", block: "nearest" });
        });
      };
      activeOverviewMap = MapHelper.createFarmOverviewMap(document.getElementById("myfarm-map"), filtered, {
        onFieldClick: (fid) => {
          selectFieldCard(fid, true);
          activeOverviewMap && activeOverviewMap.highlight(fid);
        },
      });
      document.querySelectorAll("[data-field-card]").forEach((card) => {
        card.addEventListener("click", (e) => {
          if (e.target.closest("a, button")) return;
          const fid = card.getAttribute("data-field-card");
          selectFieldCard(fid, false);
          activeOverviewMap && activeOverviewMap.highlight(fid);
        });
        card.addEventListener("mouseenter", () => {
          const fid = card.getAttribute("data-field-card");
          activeOverviewMap && activeOverviewMap.highlight(fid);
        });
      });
    }
  }

  /* ------------------------------------------------------------------------ */
  /* Field Details (#/farm/<fieldId>) + Hourly Chart                          */
  /* ------------------------------------------------------------------------ */
  function renderTempChart(canvas, item) {
    if (typeof Chart === "undefined" || !canvas || !Array.isArray(item.hourly_series) || !item.hourly_series.length) return;
    const series = item.hourly_series;
    const labels = series.map((p) => p.hour_label);
    const air = series.map((p) => p.temp_c);
    const leaf = series.map((p) => p.estimated_leaf_temp_c);
    const isElevated = item.label === "Watch" || item.label === "High" || item.label === "Severe";
    const dmg = labels.map(() => Number(item.damage_threshold_c));

    let peakIdx = 0;
    let minL = Infinity;
    leaf.forEach((v, i) => { if (v != null && v < minL) { minL = v; peakIdx = i; } });

    // Highlight peak frost window ONLY when frost risk is actually Watch/High/Severe!
    const peakPlugin = {
      id: "peakBand",
      beforeDatasetsDraw(chart) {
        if (!isElevated) return;
        const xs = chart.scales.x;
        const ys = chart.scales.y;
        if (!xs || !ys) return;
        const x = xs.getPixelForValue(peakIdx);
        const ctx = chart.ctx;
        ctx.save();
        ctx.fillStyle = item.label === "Watch" ? "rgba(183, 121, 0, 0.12)" : "rgba(218, 44, 56, 0.11)";
        ctx.fillRect(x - 16, ys.top, 32, ys.bottom - ys.top);
        ctx.restore();
      },
    };

    const datasets = [
      { label: "Forecast air temp (°C)", data: air, borderColor: "#43291F", borderWidth: 2, tension: 0.3, pointRadius: 3, pointHoverRadius: 6 },
      { label: "Estimated leaf/ground temp (°C)", data: leaf, borderColor: "#226F54", borderWidth: 2.6, tension: 0.3, pointRadius: 3, pointHoverRadius: 6 },
    ];
    if (isElevated && Number.isFinite(Number(item.damage_threshold_c))) {
      datasets.push({ label: `Crop threshold (${item.damage_threshold_c}°C)`, data: dmg, borderColor: "#DA2C38", borderDash: [6, 5], borderWidth: 2, pointRadius: 0 });
    }

    activeChart = new Chart(canvas.getContext("2d"), {
      type: "line",
      data: { labels, datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { position: "bottom", labels: { boxWidth: 12, font: { size: 11.5 }, color: "#43291F" } },
          tooltip: {
            callbacks: {
              afterBody(items) {
                const idx = items[0] && items[0].dataIndex;
                const pt = series[idx];
                if (!pt) return [];
                const extra = [];
                if (pt.wind_kmh != null) extra.push(`Wind: ${pt.wind_kmh} km/h`);
                if (pt.cloud_pct != null) extra.push(`Cloud cover: ${pt.cloud_pct}%`);
                if (pt.humidity_pct != null) extra.push(`Humidity: ${pt.humidity_pct}%`);
                return extra;
              },
            },
          },
        },
        scales: {
          y: { title: { display: true, text: "°C", color: "#5F5A52" }, grid: { color: "rgba(67,41,31,0.06)" } },
          x: { grid: { display: false }, ticks: { maxRotation: 0 } },
        },
      },
      plugins: [peakPlugin],
    });
  }

  function renderFieldDetail(fieldId) {
    const rd = state.riskData || { fields: [], plantings: [] };
    const field = (rd.fields || []).find((f) => f.fieldId === fieldId);
    if (!field) {
      renderShell("field-detail", `<div class="wrap"><div class="empty-box"><h3>Field not found</h3><a href="#/farm" class="btn btn-secondary btn-sm">Back to My Farm</a></div></div>`);
      return;
    }

    const activeEval = (rd.plantings || []).filter((p) => p.fieldId === fieldId);
    const chosen = activeEval[state.fieldDetailCropIdx] || activeEval[0] || null;
    const history = (field.crops || []).filter((c) => c.status !== "active");

    const html = `
      <div class="wrap stack-lg">
        <div>
          <a href="#/farm" class="text-sm muted" style="display:inline-flex;align-items:center;gap:4px;">${icon("chevronLeft", 15)} Back to My Farm</a>
          <div class="page-head" style="margin:6px 0 0;">
            <div>
              <h1 class="page-title">${esc(field.name)}</h1>
              <p class="page-sub">${esc([field.village, field.district, field.state].filter(Boolean).join(", "))}${field.areaAcres ? ` · ${field.areaSource === "estimated_polygon" ? "Est." : "Entered"} ${field.areaAcres} acres` : ""}</p>
            </div>
            <div class="row-wrap">
              <a href="#/farm/${encodeURIComponent(field.fieldId)}/edit" class="btn btn-primary btn-sm">${icon("edit", 15)} Edit field &amp; crops</a>
              <button id="btn-del-field" class="btn btn-danger-outline btn-sm" type="button">${icon("trash", 15)} Delete</button>
            </div>
          </div>
        </div>

        <div class="map-fields-split">
          <div class="map-panel">
            <div id="fd-map" class="map-canvas"></div>
            <p class="field-hint" style="margin-top:8px;">
              ${field.boundary && field.boundary.length >= 3 ? "User-drawn estimated boundary (not legally surveyed)." : "Saved field pin location."}
            </p>
          </div>
          <div class="stack-sm">
            <h2 class="section-title" style="margin:0;">Active crops (${activeEval.length})</h2>
            ${activeEval.length ? activeEval.map((p, i) => `
              <div class="card" style="padding:14px;cursor:pointer;border-color:${chosen && chosen.plantingId === p.plantingId ? "var(--green)" : "var(--border)"};" data-pick-fd-crop="${i}">
                <div class="row-between">
                  <div class="row-wrap">
                    ${cropThumbArtHtml(p.crop, null, p.crop_label_en)}
                    <div>
                      <strong>${esc(p.crop_label_en)} / ${esc(p.crop_label_hi)}</strong>
                      <div class="text-xs muted">${esc(p.stageDisplay || p.stage_label_en)} · ${esc(p.season)}</div>
                    </div>
                  </div>
                  <div class="row-wrap">
                    ${badgeHtml(p.label)}
                    <button type="button" class="btn btn-ghost btn-sm" data-mark-harv="${esc(p.plantingId)}">${icon("archive", 14)} Harvested</button>
                  </div>
                </div>
              </div>
            `).join("") : `<div class="card muted text-sm">No active crops in this field. Click "Edit field &amp; crops" to add some.</div>`}
          </div>
        </div>

        ${chosen ? (
          chosen.label === "Unsupported" || chosen.supportedForFrost === false
            ? `<section class="stack">
                <div class="unavail-card" aria-label="Monitoring unavailable">
                  <div class="row-wrap" style="gap:16px;">
                    <div class="safe-shield-wrap" style="background:var(--cream);color:var(--brown);box-shadow:none;border:1px solid #DDD27A;">
                      ${icon("info", 28)}
                    </div>
                    <div>
                      <h2 class="safe-summary-h">${esc(chosen.crop_label_en || chosen.customCropName || chosen.crop)} — Monitoring N/A</h2>
                      <p class="safe-summary-sub">Crop-specific frost monitoring is not yet available. You can still track this crop across seasons and view general overnight weather below.</p>
                      <div class="safe-meta-pills" style="margin-top:8px;">
                        <span class="sage-pill">${icon("thermometer", 14)} Air temp: ${chosen.min_air_temp_c != null ? `${chosen.min_air_temp_c.toFixed(1)}°C` : "—"}</span>
                        <span class="sage-pill">${icon("wind", 14)} Wind: ${esc(windLabel(chosen.wind_label, "en"))}</span>
                        <span class="sage-pill">${icon("cloudSun", 14)} Sky: ${esc(skyLabel(chosen.sky_label, "en"))}</span>
                      </div>
                    </div>
                  </div>
                  <a href="#/farm/${encodeURIComponent(field.fieldId)}/edit" class="btn btn-secondary btn-sm">${icon("edit", 14)} Edit crop</a>
                </div>
              </section>`
            : `<section class="stack">
                ${buildHeroAdvisoryHtml(chosen, { openAdviceInline: true })}
                ${simpleNightTempHtml(chosen)}
                ${inDepthAdviceHtml(chosen)}
                <details class="why-box">
                  <summary><span>Why am I receiving this warning?</span>${icon("chevronDown", 18)}</summary>
                  <ul>
                    ${(chosen.reasons || []).map((rs) => `<li>${esc(rs)}</li>`).join("")}
                    <li>Wind tonight: ${esc(windLabel(chosen.wind_label, "en"))}, sky: ${esc(skyLabel(chosen.sky_label, "en"))}.</li>
                  </ul>
                </details>
              </section>`
        ) : ""}

        ${history.length ? `
          <section>
            <h2 class="section-title">Past &amp; upcoming seasons (${history.length})</h2>
            <div class="fields-grid fields-grid-wide">
              ${history.map((c) => `
                <div class="card" style="padding:14px;">
                  <div class="row-between">
                    <strong>${esc(c.isCustom ? (c.customCropName || "Custom crop") : (c.cropLabelEn ? `${c.cropLabelEn}${c.cropLabelHi ? ` / ${c.cropLabelHi}` : ""}` : cropTitle(c.crop)))}</strong>
                    <span class="status-pill">${esc(c.status)}</span>
                  </div>
                  <div class="text-xs muted" style="margin-top:4px;">${esc(c.season)} · ${esc(c.stageDisplay || c.stage)}</div>
                </div>
              `).join("")}
            </div>
          </section>` : ""}
      </div>
    `;
    renderShell("field-detail", html);
    wireHeroAdvisoryControls(chosen, () => renderFieldDetail(fieldId));
    wireDeepAdviceChecklists();

    document.getElementById("hero-view-advice-btn")?.addEventListener("click", () => {
      const box = document.getElementById("deep-advice-section");
      if (!box) return;
      box.open = true;
      const hdr = document.querySelector(".site-header");
      const offset = (hdr && hdr.getBoundingClientRect ? hdr.getBoundingClientRect().height : 72) + 18;
      try {
        const top = Math.max(0, (window.scrollY || window.pageYOffset || 0) + box.getBoundingClientRect().top - offset);
        if (typeof window.scrollTo === "function") {
          window.scrollTo({ top, behavior: prefersReducedMotion() ? "auto" : "smooth" });
        } else if (typeof box.scrollIntoView === "function") {
          box.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start" });
        }
      } catch (_) {}
      const sum = box.querySelector ? box.querySelector("summary") : null;
      if (sum && typeof sum.focus === "function") {
        try { sum.focus({ preventScroll: true }); } catch (_) {}
      }
    });

    activeOverviewMap = MapHelper.createFarmOverviewMap(document.getElementById("fd-map"), [field], {});

    document.querySelectorAll("[data-pick-fd-crop]").forEach((card) => {
      card.addEventListener("click", (e) => {
        if (e.target.closest("[data-mark-harv]")) return;
        state.fieldDetailCropIdx = Number(card.getAttribute("data-pick-fd-crop"));
        renderFieldDetail(fieldId);
      });
    });

    document.querySelectorAll("[data-mark-harv]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const pid = btn.getAttribute("data-mark-harv");
        try {
          await API.request(`/plantings/${encodeURIComponent(pid)}`, { method: "PUT", body: { status: "harvested" } });
          state.fieldDetailCropIdx = 0;
          await loadFarmerData();
          toast("Crop marked as harvested. History preserved.");
          renderFieldDetail(fieldId);
        } catch (err) { toast(err.message); }
      });
    });

    document.getElementById("btn-del-field").addEventListener("click", async () => {
      if (!window.confirm(`Delete "${field.name}" and its crop records?`)) return;
      try {
        await API.request(`/fields/${encodeURIComponent(fieldId)}`, { method: "DELETE" });
        await loadFarmerData();
        toast("Field deleted.");
        go("/farm");
      } catch (err) { toast(err.message); }
    });
  }

  /* ------------------------------------------------------------------------ */
  /* Alerts (#/alerts) — per-alert English / हिन्दी / Listen                  */
  /* ------------------------------------------------------------------------ */
  function renderAlerts() {
    const historyItems = state.alerts || [];
    const riskOrder = { Severe: 3, High: 2, Watch: 1 };
    const liveActive = ((state.riskData && state.riskData.plantings) || [])
      .filter((p) => p.label === "Severe" || p.label === "High" || p.label === "Watch")
      .sort((a, b) => (riskOrder[b.label] - riskOrder[a.label]) || ((b.score || 0) - (a.score || 0)));

    const liveHtml = liveActive.length ? `
      <section class="stack-sm">
        <div class="row-between">
          <h2 class="section-title" style="margin:0;">Active warnings tonight (${liveActive.length})</h2>
          <span class="text-xs muted">Live forecast</span>
        </div>
        <div class="stack">
          ${liveActive.map((p, i) => {
            const key = `live:${p.plantingId || p.fieldId + "-" + p.crop}`;
            const lang = state.alertLangs[key] || state.adviceLang;
            const msg = lang === "hi" ? (p.adviceHi || p.advice || "") : (p.adviceEn || p.advice || "");
            const urgent = p.label === "Severe" || p.label === "High";
            const minLeaf = p.min_estimated_leaf_temp_c != null ? `${p.min_estimated_leaf_temp_c.toFixed(1)}°C leaf` : "";
            const isCached = Boolean(p.isCached || p.data_source === "open_meteo_cached");
            return `
              <article class="alert-card ${urgent ? "urgent" : "unread"}">
                <div class="row-between" style="flex-wrap:wrap;gap:8px;">
                  <div>
                    <strong style="font-size:1.05rem;">${esc(p.crop_label_en || cropTitle(p.crop))}${p.fieldName ? ` — ${esc(p.fieldName)}` : ""}</strong>
                    ${isCached ? `<span class="cached-pill" style="margin-left:6px;">Cached</span>` : ""}
                    <div class="text-xs muted" style="margin-top:2px;">
                      ${p.locality ? `${esc(p.locality)} · ` : ""}${p.peak_hour ? `Peak ${esc(p.peak_hour)} · ` : ""}${minLeaf ? `Est. ${esc(minLeaf)} · ` : ""}Confidence: ${esc(p.confidence || "—")}
                    </div>
                  </div>
                  ${badgeHtml(p.label)}
                </div>
                <div class="alert-msg">${esc(msg)}</div>
                <div class="row-between" style="margin-top:12px;flex-wrap:wrap;gap:8px;">
                  <div class="row-wrap">
                    <a href="#/farm/${encodeURIComponent(p.fieldId)}" class="btn btn-primary btn-sm">View advice</a>
                    <button type="button" class="btn btn-secondary btn-sm" data-live-al-listen="${i}">${icon("volume", 15)} Listen</button>
                    <button type="button" class="btn btn-ghost btn-sm" data-al-stop="1">${icon("stop", 14)} Stop</button>
                  </div>
                  <div class="advice-lang-group">
                    <button type="button" class="advice-lang-btn ${lang === "en" ? "active" : ""}" data-al-lang="en" data-al-date="${esc(key)}">English</button>
                    <button type="button" class="advice-lang-btn ${lang === "hi" ? "active" : ""}" data-al-lang="hi" data-al-date="${esc(key)}">हिन्दी</button>
                  </div>
                </div>
              </article>
            `;
          }).join("")}
        </div>
      </section>` : "";

    const historyHtml = historyItems.length ? `
      <section class="stack-sm" style="${liveActive.length ? "margin-top:8px;" : ""}">
        <h2 class="section-title" style="margin:0;">Previous alerts (${historyItems.length})</h2>
        <div class="stack">
          ${historyItems.map((a, i) => {
            const lang = state.alertLangs[a.date] || state.adviceLang;
            const msg = lang === "hi" ? (a.messageHi || a.message || "") : (a.messageEn || a.message || "");
            const urgent = a.riskLabel === "Severe" || a.riskLabel === "High";
            return `
              <article class="alert-card ${urgent ? "urgent" : (!a.read ? "unread" : "")}">
                <div class="row-between" style="flex-wrap:wrap;gap:8px;">
                  <div>
                    <strong style="font-size:1.05rem;">${esc(cropTitle(a.crop))}${a.fieldName ? ` — ${esc(a.fieldName)}` : ""}</strong>
                    ${a.simulation ? `<span class="status-pill status-sim" style="margin-left:6px;">SIMULATION</span>` : ""}
                    <div class="text-xs muted" style="margin-top:2px;">
                      ${a.peakHour ? `Peak ${esc(a.peakHour)} · ` : ""}Confidence: ${esc(a.confidence || "—")} · ${esc(fmtDateTime(a.sentAt) || a.date)}
                    </div>
                  </div>
                  ${badgeHtml(a.riskLabel)}
                </div>
                <div class="alert-msg">${esc(msg)}</div>
                <div class="row-between" style="margin-top:12px;flex-wrap:wrap;gap:8px;">
                  <div class="row-wrap">
                    <button type="button" class="btn btn-secondary btn-sm" data-al-listen="${i}">${icon("volume", 15)} Listen</button>
                    <button type="button" class="btn btn-ghost btn-sm" data-al-stop="1">${icon("stop", 14)} Stop</button>
                    ${!a.read ? `<button type="button" class="btn btn-ghost btn-sm" data-al-read="${esc(a.date)}">Mark read</button>` : ""}
                  </div>
                  <div class="advice-lang-group">
                    <button type="button" class="advice-lang-btn ${lang === "en" ? "active" : ""}" data-al-lang="en" data-al-date="${esc(a.date)}">English</button>
                    <button type="button" class="advice-lang-btn ${lang === "hi" ? "active" : ""}" data-al-lang="hi" data-al-date="${esc(a.date)}">हिन्दी</button>
                  </div>
                </div>
              </article>
            `;
          }).join("")}
        </div>
      </section>` : "";

    const emptyHtml = (!liveActive.length && !historyItems.length) ? `
      <div class="empty-box">
        ${icon("bell", 36)}
        <h3>No frost alerts yet</h3>
        <p>Active warnings appear here whenever Watch, High, or Severe risk is detected for your active crops.</p>
      </div>` : "";

    const html = `
      <div class="wrap stack">
        <div class="page-head">
          <div>
            <h1 class="page-title">पाला चेतावनी</h1>
            <p class="page-sub">Prioritized frost alerts for your fields and crops.</p>
          </div>
        </div>
        ${liveHtml}
        ${historyHtml}
        ${emptyHtml}
      </div>
    `;
    renderShell("alerts", html);

    document.querySelectorAll("[data-al-lang]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const d = btn.getAttribute("data-al-date");
        const l = btn.getAttribute("data-al-lang");
        state.alertLangs[d] = l;
        saveAdviceLangPref(l);
        renderAlerts();
      });
    });
    document.querySelectorAll("[data-live-al-listen]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const p = liveActive[Number(btn.getAttribute("data-live-al-listen"))];
        const key = `live:${p.plantingId || p.fieldId + "-" + p.crop}`;
        const l = state.alertLangs[key] || state.adviceLang;
        Voice.speak(l === "hi" ? (p.adviceHi || p.advice) : (p.adviceEn || p.advice), l, (ev) => {
          if (ev.warning || ev.state === "error") toast(ev.message);
        });
      });
    });
    document.querySelectorAll("[data-al-listen]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const a = historyItems[Number(btn.getAttribute("data-al-listen"))];
        const l = state.alertLangs[a.date] || state.adviceLang;
        Voice.speak(l === "hi" ? (a.messageHi || a.message) : (a.messageEn || a.message), l, (ev) => {
          if (ev.warning || ev.state === "error") toast(ev.message);
        });
      });
    });
    document.querySelectorAll("[data-al-stop]").forEach((b) => b.addEventListener("click", () => Voice.stop()));
    document.querySelectorAll("[data-al-read]").forEach((b) => {
      b.addEventListener("click", async () => {
        try {
          await API.request("/my-alerts/read", { method: "POST", body: { date: b.getAttribute("data-al-read") } });
          await loadFarmerData();
          renderAlerts();
        } catch (err) { toast(err.message); }
      });
    });
  }

  /* ------------------------------------------------------------------------ */
  /* Profile (#/profile) — ALL fields in one place, sorted high risk → low    */
  /* ------------------------------------------------------------------------ */
  function renderProfile(profErrMsg, profFieldErrs, profDraft) {
    const acc = state.account;
    const prefs = acc.alertPreferences || {};
    const fields = sortedFields((state.riskData && state.riskData.fields) || []);
    const initial = String(acc.fullName || "F").slice(0, 1).toUpperCase();
    const errs = profFieldErrs || {};
    const draft = profDraft || {
      fullName: acc.fullName || "",
      lang: state.adviceLang,
      emailOn: Boolean(prefs.emailNotifications),
    };
    let lastJump = null;

    const html = `
      <div class="wrap stack-lg">
        <div class="home-profile-bar">
          <div class="home-profile-id">
            <div class="profile-avatar" aria-hidden="true">${esc(initial)}</div>
            <div>
              <h1 class="home-profile-name">${esc(acc.fullName || "Farmer")}</h1>
              <p class="home-profile-meta">${esc(acc.email || "")} · ${fields.length} registered field${fields.length === 1 ? "" : "s"}</p>
            </div>
          </div>
          <a href="#/farm/new" class="btn btn-primary btn-sm">${icon("plus", 15)} Add Field</a>
        </div>

        <!-- All Fields in One Place (Highest Risk → Lowest Risk) -->
        <section class="card stack-sm">
          <div class="row-between">
            <div>
              <h2 class="section-title" style="margin:0;">My Fields (Highest Risk to Lowest)</h2>
              <p class="text-xs muted" style="margin:2px 0 0;">Click any field to view tonight's simple temperature outlook and crop protection advice.</p>
            </div>
          </div>
          ${fields.length ? `
            <div class="profile-field-list" style="margin-top:8px;">
              ${fields.map((f) => {
                const active = (f.crops || []).filter((c) => c.status === "active");
                const leadCrop = (active[0] && active[0].crop) || (f.crops && f.crops[0] && f.crops[0].crop) || "wheat";
                const cropNames = active.length ? active.map((c) => esc(c.cropLabelEn || cropEn(c.crop))).join(", ") : "No active crops";
                return `
                  <a href="#/farm/${encodeURIComponent(f.fieldId)}" class="profile-field-row">
                    <div class="pfr-left">
                      ${cropThumbArtHtml(leadCrop, null, f.name)}
                      <div>
                        <strong>${esc(f.name)}</strong>
                        <div class="text-xs muted">${esc(f.locality || f.village || "")}${f.areaAcres ? ` · ${f.areaAcres} acres` : ""}</div>
                        <div class="text-xs" style="color:var(--brown);margin-top:2px;">Crops: ${cropNames}</div>
                      </div>
                    </div>
                    <div class="row-wrap">
                      ${badgeHtml(f.highestRiskLabel || "None")}
                      ${icon("chevronRight", 16)}
                    </div>
                  </a>
                `;
              }).join("")}
            </div>` : `
            <p class="text-sm muted" style="margin:8px 0 0;">No fields registered yet. Click "Add Field" to register your farmland.</p>`}
        </section>

        <form id="prof-form" class="card stack" novalidate>
          <h2 class="section-title" style="margin:0;">Account &amp; Advice Preferences</h2>
          <div class="form-grid form-grid-2">
            <div class="${errs.fullName ? "field-invalid" : ""}">
              <label class="field-label" for="p-name">Farmer name</label>
              <input id="p-name" class="input form-target ${errs.fullName ? "is-invalid" : ""}" value="${esc(draft.fullName)}" ${invalidAttrs(errs, "fullName")} />
              ${fieldErrHtml(errs, "fullName")}
            </div>
            <div>
              <label class="field-label">Email address</label>
              <input class="input" disabled value="${esc(acc.email || "")}" style="background:var(--surface-subtle);color:var(--muted);" />
            </div>
            <div>
              <label class="field-label" for="p-lang">Preferred advice language</label>
              <select id="p-lang" class="select">
                <option value="hi" ${draft.lang === "hi" ? "selected" : ""}>हिन्दी (Hindi)</option>
                <option value="en" ${draft.lang === "en" ? "selected" : ""}>English</option>
              </select>
            </div>
          </div>
          <label class="row-wrap" style="cursor:pointer;">
            <input id="p-email-on" type="checkbox" ${draft.emailOn ? "checked" : ""} style="width:18px;height:18px;accent-color:var(--green);" />
            <span><strong>Email frost alerts</strong> <span class="text-xs muted">(${state.catalog.capabilities.emailAlertsAvailable ? "delivered after email confirmation" : "currently unavailable"})</span></span>
          </label>
          ${validationSummaryHtml(errs, "prof-form", profErrMsg, profErrMsg && !Object.keys(errs).length ? "prof-retry-btn" : "")}
          <div><button class="btn btn-primary" type="submit">Save preferences</button></div>
        </form>

        <div class="form-grid form-grid-2">
          <div class="card row-between">
            <div><strong>Sign Out</strong><div class="text-xs muted">End your session on this device.</div></div>
            <button id="p-logout" class="btn btn-secondary btn-sm" type="button">${icon("logout", 15)} Sign Out</button>
          </div>
          <div class="card row-between">
            <div><strong>Delete Account</strong><div class="text-xs muted">Permanently remove all fields and records.</div></div>
            <button id="p-del" class="btn btn-danger-outline btn-sm" type="button">${icon("trash", 15)} Delete Account</button>
          </div>
        </div>
      </div>
    `;
    renderShell("profile", html);

    if (Object.keys(errs).length) scrollToFirstError(errs);
    const liveProfErrs = Object.assign({}, errs);
    const pNameEl = document.getElementById("p-name");
    pNameEl?.addEventListener("input", () => {
      if (liveProfErrs.fullName && pNameEl.value.trim().length >= 2) {
        delete liveProfErrs.fullName;
        clearInlineErrorDom("fullName", pNameEl);
        updateSummaryCountDom(liveProfErrs);
      }
    });
    document.querySelector("[data-jump-next-err]")?.addEventListener("click", () => {
      lastJump = scrollToFirstError(liveProfErrs, lastJump);
    });

    const submitProfile = async () => {
      const fullName = pNameEl.value.trim();
      const langVal = document.getElementById("p-lang").value;
      const emailOn = document.getElementById("p-email-on").checked;
      if (fullName.length < 2) {
        return renderProfile("", { fullName: "Please enter at least 2 characters for your name." }, { fullName, lang: langVal, emailOn });
      }
      try {
        const res = await API.request("/me", {
          method: "PUT",
          body: {
            fullName,
            preferredLanguage: langVal,
            alertPreferences: Object.assign({}, prefs, { language: langVal, emailNotifications: emailOn }),
          },
        });
        state.account = res.account;
        state.adviceLang = langVal;
        toast("Preferences saved.");
        renderProfile("", {}, { fullName: res.account.fullName, lang: langVal, emailOn });
      } catch (err) {
        const be = (err.data && err.data.fieldErrors) || {};
        renderProfile(Object.keys(be).length ? "" : err.message, be, { fullName, lang: langVal, emailOn });
      }
    };

    document.getElementById("prof-form").addEventListener("submit", (e) => {
      e.preventDefault();
      submitProfile();
    });
    document.getElementById("prof-retry-btn")?.addEventListener("click", submitProfile);
    document.getElementById("p-logout").addEventListener("click", async () => {
      try { await API.request("/auth/logout", { method: "POST" }); } catch (_) {}
      API.setToken(""); state.account = null; state.riskData = null; state.alerts = [];
      go("/");
    });
    document.getElementById("p-del").addEventListener("click", async () => {
      if (!window.confirm("Delete your KisanOne account and all saved fields? This cannot be undone.")) return;
      try {
        await API.request("/me", { method: "DELETE" });
        API.setToken(""); state.account = null; state.riskData = null; state.alerts = [];
        toast("Account deleted."); go("/");
      } catch (err) { toast(err.message); }
    });
  }

  /* ------------------------------------------------------------------------ */
  /* Router                                                                   */
  /* ------------------------------------------------------------------------ */
  async function render() {
    cleanup();
    const route = parseRoute();

    if (route.name === "login") return state.account ? go("/") : renderLogin("");
    if (route.name === "register") return state.account ? go("/") : renderRegister();

    // Unified Home: public landing page when signed out, personalized Home when signed in!
    if (route.name === "landing" || route.name === "home") {
      if (!state.account) return renderLanding();
      if (!state.riskData) {
        try { await loadFarmerData(); }
        catch (err) {
          renderShell("home", `<div class="wrap"><div class="empty-box"><h3>Unable to load farm data</h3><p>${esc(err.message)}</p><button class="btn btn-primary btn-sm" id="btn-retry-home" type="button">Try again</button></div></div>`);
          document.getElementById("btn-retry-home")?.addEventListener("click", render);
          return;
        }
      }
      return renderHome();
    }

    if (!state.account) {
      state.nextRoute = (window.location.hash || "/").replace(/^#/, "");
      return go("/login");
    }
    if (!state.riskData) {
      try { await loadFarmerData(); }
      catch (err) {
        renderShell(route.name, `<div class="wrap"><div class="empty-box"><h3>Unable to load farm data</h3><p>${esc(err.message)}</p><button class="btn btn-primary btn-sm" id="btn-retry-data" type="button">Try again</button></div></div>`);
        document.getElementById("btn-retry-data")?.addEventListener("click", render);
        return;
      }
    }

    if (route.name === "home") return renderHome();
    if (route.name === "farm") return renderFarm();
    if (route.name === "field-editor") return renderFieldEditor(route);
    if (route.name === "field-detail") return renderFieldDetail(route.fieldId);
    if (route.name === "alerts") return renderAlerts();
    if (route.name === "profile") return renderProfile();
    return renderHome();
  }

  async function boot() {
    await Promise.all([loadCatalog(), loadSession()]);
    window.addEventListener("hashchange", render);
    if (state.account) {
      // Non-blocking boot: show fields immediately with skeleton weather loaders,
      // then populate live Open-Meteo risk asynchronously!
      try {
        const [fieldsResp, alertsResp] = await Promise.all([
          API.request("/fields"),
          API.request("/my-alerts"),
        ]);
        state.alerts = alertsResp.alerts || [];
        state.riskData = {
          account: state.account,
          fields: (fieldsResp.fields || []).map((f) => Object.assign({}, f, { highestRiskLabel: f.activeCropCount > 0 ? "Loading" : "None" })),
          plantings: [],
          mostUrgent: null,
          lastUpdated: null,
        };
        state.weatherLoading = (fieldsResp.fields || []).some((f) => f.activeCropCount > 0);
      } catch (_) {}
      render();
      if (state.weatherLoading) refreshWeatherInBackground();
      else API.request("/my-risk").then((r) => { state.riskData = r; render(); }).catch(() => {});
    } else {
      render();
    }
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
