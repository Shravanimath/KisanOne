/* KisanOne — Web Speech API voice wrapper.
 * Supports Play, Pause/Resume, and Stop.
 * Detects Hindi voice availability honestly so Hindi text is never silently read
 * with an English voice without informing the farmer.
 */
(function (global) {
  "use strict";

  let cachedVoices = [];
  let speaking = false;
  let paused = false;
  let lastCallback = null;

  function isSupported() {
    return typeof window !== "undefined" && "speechSynthesis" in window && typeof SpeechSynthesisUtterance !== "undefined";
  }

  function refreshVoices() {
    if (!isSupported()) return [];
    try {
      cachedVoices = window.speechSynthesis.getVoices() || [];
    } catch (_) {
      cachedVoices = [];
    }
    return cachedVoices;
  }

  function detectLang(text, preferredLang) {
    if (/[\u0900-\u097F]/.test(String(text || ""))) return "hi-IN";
    return String(preferredLang || "").toLowerCase().startsWith("hi") ? "hi-IN" : "en-IN";
  }

  function findVoice(langCode) {
    const voices = cachedVoices.length ? cachedVoices : refreshVoices();
    const target = langCode.toLowerCase();
    const prefix = target.split("-")[0];
    return (
      voices.find((v) => v.lang && v.lang.toLowerCase() === target) ||
      voices.find((v) => v.lang && v.lang.toLowerCase().startsWith(prefix)) ||
      null
    );
  }

  function hasHindiVoice() {
    return Boolean(findVoice("hi-IN"));
  }

  function stop(onState) {
    if (isSupported()) {
      try { window.speechSynthesis.cancel(); } catch (_) {}
    }
    speaking = false;
    paused = false;
    const cb = onState || lastCallback;
    lastCallback = null;
    if (typeof cb === "function") cb({ state: "idle", message: "" });
  }

  function pause(onState) {
    if (!isSupported() || !speaking) return;
    try {
      if (paused) {
        window.speechSynthesis.resume();
        paused = false;
        if (typeof onState === "function") onState({ state: "playing", message: "Resumed" });
      } else {
        window.speechSynthesis.pause();
        paused = true;
        if (typeof onState === "function") onState({ state: "paused", message: "Paused" });
      }
    } catch (_) {}
  }

  function speak(text, preferredLang, onState) {
    if (!isSupported()) {
      if (typeof onState === "function") {
        onState({ state: "unsupported", message: "Browser voice playback is not available on this device." });
      }
      return false;
    }

    const clean = String(text || "")
      .replace(/https?:\/\/\S+/g, "")
      .replace(/\[सिमुलेशन\]|\[SIMULATION\]/g, "")
      .replace(/\s+/g, " ")
      .trim();
    if (!clean) return false;

    stop();
    lastCallback = onState || null;

    const langCode = detectLang(clean, preferredLang);
    const voice = findVoice(langCode);
    const utt = new SpeechSynthesisUtterance(clean);
    utt.lang = langCode;
    utt.rate = 0.93;
    if (voice) utt.voice = voice;

    let msg = "";
    let warning = false;
    if (langCode === "hi-IN" && !voice) {
      msg = "No Hindi voice is installed on this browser/device, so playback may use an English voice.";
      warning = true;
    } else if (voice) {
      msg = `Playing (${voice.name})`;
    } else {
      msg = "Playing with browser voice…";
    }

    speaking = true;
    paused = false;
    if (typeof onState === "function") {
      onState({ state: "playing", message: msg, warning, hasVoice: Boolean(voice), langCode });
    }

    utt.onend = () => {
      speaking = false;
      paused = false;
      if (typeof onState === "function") onState({ state: "idle", message: "" });
    };
    utt.onerror = () => {
      speaking = false;
      paused = false;
      if (typeof onState === "function") onState({ state: "error", message: "Could not play audio on this device." });
    };

    try {
      window.speechSynthesis.speak(utt);
      return true;
    } catch (_) {
      speaking = false;
      if (typeof onState === "function") onState({ state: "error", message: "Voice playback failed to start." });
      return false;
    }
  }

  if (isSupported()) {
    refreshVoices();
    window.speechSynthesis.onvoiceschanged = refreshVoices;
  }

  global.KisanVoice = {
    isSupported,
    hasHindiVoice,
    speak,
    pause,
    stop,
    isSpeaking: () => speaking,
    isPaused: () => paused,
  };
})(window);
