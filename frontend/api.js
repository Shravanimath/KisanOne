/* KisanOne — Minimal API client with session token handling */
(function (global) {
  "use strict";

  const cfg = global.KISANONE_CONFIG || {};
  const API_BASE = (cfg.API_BASE_URL || "").replace(/\/$/, "");
  const TOKEN_KEY = "kisanone_session_token";

  function getToken() {
    try {
      return localStorage.getItem(TOKEN_KEY) || "";
    } catch (_) {
      return "";
    }
  }

  function setToken(token) {
    try {
      if (token) localStorage.setItem(TOKEN_KEY, token);
      else localStorage.removeItem(TOKEN_KEY);
    } catch (_) {}
  }

  async function request(path, options) {
    const opts = options || {};
    const headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    const token = getToken();
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }

    let resp;
    try {
      resp = await fetch(API_BASE + path, {
        method: opts.method || "GET",
        headers,
        body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      });
    } catch (netErr) {
      const err = new Error("Unable to reach the server. Check your internet connection and try again.");
      err.status = 0;
      throw err;
    }

    const raw = await resp.text();
    let data = {};
    try {
      data = raw ? JSON.parse(raw) : {};
    } catch (_) {
      data = {};
    }

    if (!resp.ok) {
      const err = new Error(data.error || `Request failed (${resp.status})`);
      err.status = resp.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  global.KisanAPI = {
    getToken,
    setToken,
    request,
    apiBase: API_BASE,
  };
})(window);
