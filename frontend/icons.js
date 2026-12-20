/* KisanOne — Consistent Lucide-style stroke icons (inline SVG, zero bloat) */
(function (global) {
  "use strict";

  const PATHS = {
    home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V20h14V9.5"/><path d="M9.5 20v-6h5v6"/>',
    farm: '<path d="M2 20h20"/><path d="M4 20c0-4 3-7 8-7s8 3 8 7"/><path d="M12 13V6"/><path d="M12 9c-2.5 0-4-1.8-4-4 2.5 0 4 1.8 4 4Z"/><path d="M12 7c2.5 0 4-1.8 4-4-2.5 0-4 1.8-4 4Z"/>',
    bell: '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 7h18s-3 0-3-7"/><path d="M10.3 21a2 2 0 0 0 3.4 0"/>',
    user: '<circle cx="12" cy="8" r="4"/><path d="M4 20c1.6-4 5-6 8-6s6.4 2 8 6"/>',
    shieldCheck: '<path d="M12 3 4 6v6c0 5 3.4 8.5 8 9 4.6-.5 8-4 8-9V6l-8-3Z"/><path d="m9 12 2 2 4-4"/>',
    shieldAlert: '<path d="M12 3 4 6v6c0 5 3.4 8.5 8 9 4.6-.5 8-4 8-9V6l-8-3Z"/><path d="M12 8v4"/><path d="M12 16h.01"/>',
    alertTriangle: '<path d="m10.3 3.9-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.7-3.1l-8-14a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
    alertOctagon: '<path d="M7.8 2h8.4L22 7.8v8.4L16.2 22H7.8L2 16.2V7.8L7.8 2Z"/><path d="M12 8v4"/><path d="M12 16h.01"/>',
    checkCircle: '<circle cx="12" cy="12" r="9"/><path d="m8.5 12 2.4 2.4 4.6-4.8"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><path d="M12 8h.01"/>',
    volume: '<path d="M11 5 6 9H3v6h3l5 4V5Z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M18.8 5.2a9 9 0 0 1 0 13.6"/>',
    stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    replay: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>',
    chevronRight: '<path d="m9 6 6 6-6 6"/>',
    chevronLeft: '<path d="m15 6-6 6 6 6"/>',
    chevronDown: '<path d="m6 9 6 6 6-6"/>',
    plus: '<path d="M12 5v14"/><path d="M5 12h14"/>',
    edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
    trash: '<path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="M19 6l-1 14H6L5 6"/>',
    check: '<path d="m5 12 5 5L20 7"/>',
    x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
    mapPin: '<path d="M12 21s7-5.7 7-11a7 7 0 1 0-14 0c0 5.3 7 11 7 11Z"/><circle cx="12" cy="10" r="2.5"/>',
    crosshair: '<circle cx="12" cy="12" r="8"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/><circle cx="12" cy="12" r="1.5"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    polygon: '<path d="M5 7 13 4l6 6-3 9H7L5 7Z"/><circle cx="5" cy="7" r="1.5"/><circle cx="13" cy="4" r="1.5"/><circle cx="19" cy="10" r="1.5"/><circle cx="16" cy="19" r="1.5"/><circle cx="7" cy="19" r="1.5"/>',
    undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10a6 6 0 1 1 0 12h-3"/>',
    thermometer: '<path d="M14 14.8V5a2 2 0 1 0-4 0v9.8a4 4 0 1 0 4 0Z"/>',
    wind: '<path d="M17.7 7.7a2.5 2.5 0 1 1 1.8 4.3H2"/><path d="M9.6 4.6A2 2 0 1 1 11 8H2"/><path d="M12.6 19.4A2 2 0 1 0 14 16H2"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18"/>',
    sprout: '<path d="M7 20h10"/><path d="M12 20v-9"/><path d="M12 11c-3.5 0-6-2.2-6-5.5 3.5 0 6 2.2 6 5.5Z"/><path d="M12 13c3.5 0 6-2.2 6-5.5-3.5 0-6 2.2-6 5.5Z"/>',
    globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><path d="M12 3a13.5 13.5 0 0 1 0 18"/><path d="M12 3a13.5 13.5 0 0 0 0 18"/>',
    logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5"/><path d="M21 12H9"/>',
    snowflake: '<path d="M12 3v18M4.2 7.5l15.6 9M19.8 7.5l-15.6 9"/><path d="m10 5 2 2 2-2M10 19l2-2 2 2"/>',
    flask: '<path d="M9 3h6"/><path d="M10 3v6L4.5 19a1.5 1.5 0 0 0 1.3 2h12.4a1.5 1.5 0 0 0 1.3-2L14 9V3"/><path d="M7 15h10"/>',
    cloudSun: '<path d="M12 2v2M4.9 4.9l1.4 1.4M20 12h2M17.7 4.9l-1.4 1.4"/><path d="M15.9 10.6a4 4 0 0 0-7.2-1.2"/><path d="M8 19h8.5a3.5 3.5 0 0 0 .5-7A5 5 0 0 0 7 13a3 3 0 0 0 1 6Z"/>',
    leaf: '<path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.5 19 2c1 2 2 4.2 2 8 0 5.5-4.8 10-10 10Z"/><path d="M2 21c0-3 1.8-5.4 5.1-6C9.5 14.5 12 13 13 12"/>',
    wheat: '<path d="M12 22V6"/><path d="M12 10c-2.5 0-4-1.5-4-4 2.5 0 4 1.5 4 4Z"/><path d="M12 10c2.5 0 4-1.5 4-4-2.5 0-4 1.5-4 4Z"/><path d="M12 15c-2.5 0-4-1.5-4-4 2.5 0 4 1.5 4 4Z"/><path d="M12 15c2.5 0 4-1.5 4-4-2.5 0-4 1.5-4 4Z"/>',
    circleDot: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3"/>',
    mail: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/>',
    archive: '<rect x="3" y="4" width="18" height="4" rx="1"/><path d="M5 8v11a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8"/><path d="M10 12h4"/>',
    arrowRight: '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/>',
    play: '<polygon points="7 4 20 12 7 20 7 4"/>',
  };

  function icon(name, size, cls) {
    const s = size || 18;
    const body = PATHS[name] || PATHS.info;
    const extra = cls ? ` class="ico ${cls}"` : ' class="ico"';
    return `<svg${extra} viewBox="0 0 24 24" width="${s}" height="${s}" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
  }

  function brandMark(size) {
    const s = size || 30;
    return `<svg viewBox="0 0 32 32" width="${s}" height="${s}" fill="none" aria-hidden="true">
      <rect width="32" height="32" rx="9" fill="#226F54"/>
      <path d="M16 24V11" stroke="#FFFFFF" stroke-width="2.2" stroke-linecap="round"/>
      <path d="M16 15.5c-4 0-6.5-2.6-6.5-6.5 4 0 6.5 2.6 6.5 6.5Z" fill="#87C38F" stroke="#FFFFFF" stroke-width="1.5" stroke-linejoin="round"/>
      <path d="M16 13.5c3.5 0 6-2.4 6-5.5-3.5 0-6 2.4-6 5.5Z" stroke="#F4F0BB" stroke-width="1.6" stroke-linejoin="round"/>
    </svg>`;
  }

  function cropIcon(cropId, size) {
    const id = String(cropId || "").toLowerCase();
    if (id === "wheat") return icon("wheat", size);
    if (id === "potato") return icon("circleDot", size);
    if (id === "mustard") return icon("sprout", size);
    if (id === "tomato") return icon("circleDot", size);
    if (id === "peas") return icon("leaf", size);
    return icon("leaf", size);
  }

  global.KisanIcons = { icon, brandMark, cropIcon };
})(window);
