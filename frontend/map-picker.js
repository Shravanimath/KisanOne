/* KisanOne — Interactive Leaflet Maps
 * Supports: Road & Satellite layers, fullscreen toggle, draggable pin,
 * editable polygon boundary drawing (drag vertices, undo, clear),
 * genuine geodesic-approximate area calculation (acres & hectares),
 * and multi-field Farm Overview map with bidirectional card highlighting.
 */
(function (global) {
  "use strict";

  const SQM_PER_ACRE = 4046.8564224;
  const SQM_PER_HECTARE = 10000.0;
  const EARTH_RADIUS_M = 6371000.0;

  const RISK_COLORS = {
    Low: "#226F54",
    Watch: "#B77900",
    High: "#C95410",
    Severe: "#DA2C38",
    Unavailable: "#6B726D",
    None: "#6B726D",
  };

  function addBaseLayers(map) {
    const road = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap",
      maxZoom: 19,
    });
    const satellite = L.tileLayer(
      "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
      {
        attribution: "Tiles &copy; Esri &mdash; Source: Esri, Maxar, Earthstar Geographics",
        maxZoom: 19,
      }
    );
    road.addTo(map);
    L.control.layers({ "Road map": road, Satellite: satellite }, null, { position: "topright" }).addTo(map);
    return { road, satellite };
  }

  function addFullscreenControl(containerEl, map) {
    if (!containerEl || !containerEl.requestFullscreen) return;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "map-fs-btn";
    btn.title = "Toggle full screen";
    btn.setAttribute("aria-label", "Toggle map full screen");
    btn.textContent = "Full screen";
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (document.fullscreenElement === containerEl) {
        document.exitFullscreen().catch(() => {});
      } else {
        containerEl.requestFullscreen().catch(() => {});
      }
    });
    document.addEventListener("fullscreenchange", () => {
      btn.textContent = document.fullscreenElement === containerEl ? "Exit full screen" : "Full screen";
      setTimeout(() => map.invalidateSize(), 150);
    });
    containerEl.appendChild(btn);
  }

  function estimateArea(points) {
    if (!Array.isArray(points) || points.length < 3) {
      return { sqm: 0, acres: null, hectares: null };
    }
    const refLat = points.reduce((s, p) => s + p.lat, 0) / points.length;
    const refLng = points.reduce((s, p) => s + p.lng, 0) / points.length;
    const cosLat = Math.cos((refLat * Math.PI) / 180);
    const xy = points.map((p) => ({
      x: (((p.lng - refLng) * Math.PI) / 180) * EARTH_RADIUS_M * cosLat,
      y: (((p.lat - refLat) * Math.PI) / 180) * EARTH_RADIUS_M,
    }));
    let area2 = 0;
    for (let i = 0; i < xy.length; i++) {
      const a = xy[i];
      const b = xy[(i + 1) % xy.length];
      area2 += a.x * b.y - b.x * a.y;
    }
    const sqm = Math.abs(area2) * 0.5;
    if (sqm <= 0) return { sqm: 0, acres: null, hectares: null };
    return {
      sqm: Math.round(sqm),
      acres: Math.round((sqm / SQM_PER_ACRE) * 100) / 100,
      hectares: Math.round((sqm / SQM_PER_HECTARE) * 100) / 100,
    };
  }

  async function searchLocality(query) {
    const q = String(query || "").trim();
    if (!q) return [];
    try {
      const url = `https://nominatim.openstreetmap.org/search?format=json&limit=5&countrycodes=in&addressdetails=1&q=${encodeURIComponent(q)}`;
      const ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
      const timer = ctrl ? setTimeout(() => ctrl.abort(), 8000) : null;
      const resp = await fetch(url, { headers: { Accept: "application/json" }, signal: ctrl ? ctrl.signal : undefined });
      if (timer) clearTimeout(timer);
      if (resp.ok) {
        const items = await resp.json();
        return (items || []).map((it) => {
          const addr = it.address || {};
          return {
            label: it.display_name.split(",").slice(0, 3).join(", "),
            village: addr.village || addr.town || addr.suburb || addr.city || it.name || q,
            district: addr.state_district || addr.county || addr.city_district || "",
            state: addr.state || "",
            lat: Number(it.lat),
            lng: Number(it.lon),
          };
        });
      }
    } catch (_) {}
    return [];
  }

  function createPicker(containerEl, opts) {
    if (typeof L === "undefined" || !containerEl) {
      if (containerEl) containerEl.innerHTML = `<div class="map-fallback">Map unavailable offline. You can still select a preset or enter coordinates.</div>`;
      return {
        setCenter: () => {},
        toggleDraw: () => false,
        undoPoint: () => {},
        clearBoundary: () => {},
        getState: () => ({ lat: opts.lat, lng: opts.lng, boundary: [], area: { acres: null, hectares: null } }),
        destroy: () => {},
      };
    }

    const startLat = Number(opts.lat) || 22.5937;
    const startLng = Number(opts.lng) || 78.9629;
    let drawMode = false;
    let points = Array.isArray(opts.boundary)
      ? opts.boundary.map((p) => ({ lat: Number(p.lat), lng: Number(p.lng) }))
      : [];

    const map = L.map(containerEl, { scrollWheelZoom: true }).setView([startLat, startLng], Number(opts.zoom) || 5);
    addBaseLayers(map);
    addFullscreenControl(containerEl, map);

    const pinIcon = L.divIcon({
      className: "k1-pin-wrap",
      html: `<div class="k1-pin" style="background:#226F54;"></div>`,
      iconSize: [22, 22],
      iconAnchor: [11, 11],
    });
    const pin = L.marker([startLat, startLng], { draggable: true, icon: pinIcon }).addTo(map);
    const polyLayer = L.layerGroup().addTo(map);

    function emit() {
      const pos = pin.getLatLng();
      if (typeof opts.onChange === "function") {
        opts.onChange({
          lat: Math.round(pos.lat * 1e6) / 1e6,
          lng: Math.round(pos.lng * 1e6) / 1e6,
          boundary: points.slice(),
          area: estimateArea(points),
          drawMode,
        });
      }
    }

    function renderBoundary() {
      polyLayer.clearLayers();
      if (!points.length) return;
      const latlngs = points.map((p) => [p.lat, p.lng]);
      if (points.length >= 3) {
        L.polygon(latlngs, { color: "#226F54", weight: 2.5, fillColor: "#87C38F", fillOpacity: 0.28 }).addTo(polyLayer);
      } else if (points.length === 2) {
        L.polyline(latlngs, { color: "#226F54", weight: 2.5, dashArray: "6,5" }).addTo(polyLayer);
      }
      // Draggable vertex handles so farmers can edit polygon points smoothly.
      points.forEach((p, idx) => {
        const handleIcon = L.divIcon({
          className: "k1-vertex-wrap",
          html: `<div class="k1-vertex">${idx + 1}</div>`,
          iconSize: [20, 20],
          iconAnchor: [10, 10],
        });
        const handle = L.marker([p.lat, p.lng], { draggable: true, icon: handleIcon });
        handle.on("drag", (ev) => {
          const np = ev.target.getLatLng();
          points[idx] = { lat: Math.round(np.lat * 1e6) / 1e6, lng: Math.round(np.lng * 1e6) / 1e6 };
          const updatedLatLngs = points.map((q) => [q.lat, q.lng]);
          polyLayer.eachLayer((lyr) => {
            if (lyr instanceof L.Polygon) lyr.setLatLngs(updatedLatLngs);
          });
        });
        handle.on("dragend", () => {
          if (points.length >= 3) {
            const cLat = points.reduce((s, q) => s + q.lat, 0) / points.length;
            const cLng = points.reduce((s, q) => s + q.lng, 0) / points.length;
            pin.setLatLng([cLat, cLng]);
          }
          renderBoundary();
          emit();
        });
        handle.addTo(polyLayer);
      });
    }

    pin.on("dragend", emit);
    map.on("click", (evt) => {
      const { lat, lng } = evt.latlng;
      if (drawMode) {
        points.push({ lat: Math.round(lat * 1e6) / 1e6, lng: Math.round(lng * 1e6) / 1e6 });
        if (points.length >= 3) {
          const cLat = points.reduce((s, q) => s + q.lat, 0) / points.length;
          const cLng = points.reduce((s, q) => s + q.lng, 0) / points.length;
          pin.setLatLng([cLat, cLng]);
        } else if (points.length === 1) {
          pin.setLatLng([lat, lng]);
        }
        renderBoundary();
        emit();
      } else {
        pin.setLatLng([lat, lng]);
        emit();
      }
    });

    renderBoundary();
    if (points.length >= 3) {
      setTimeout(() => {
        map.invalidateSize();
        map.fitBounds(L.latLngBounds(points.map((p) => [p.lat, p.lng])), { padding: [36, 36], maxZoom: 17 });
      }, 120);
    } else {
      setTimeout(() => map.invalidateSize(), 120);
    }

    return {
      setCenter(lat, lng, zoom) {
        const lt = Number(lat);
        const lg = Number(lng);
        if (!Number.isFinite(lt) || !Number.isFinite(lg)) return;
        pin.setLatLng([lt, lg]);
        map.setView([lt, lg], zoom || 15);
        emit();
      },
      toggleDraw(force) {
        drawMode = typeof force === "boolean" ? force : !drawMode;
        containerEl.classList.toggle("is-drawing", drawMode);
        emit();
        return drawMode;
      },
      undoPoint() {
        if (points.length) {
          points.pop();
          renderBoundary();
          emit();
        }
      },
      clearBoundary() {
        points = [];
        renderBoundary();
        emit();
      },
      getState() {
        const pos = pin.getLatLng();
        return {
          lat: Math.round(pos.lat * 1e6) / 1e6,
          lng: Math.round(pos.lng * 1e6) / 1e6,
          boundary: points.slice(),
          area: estimateArea(points),
        };
      },
      destroy() {
        try { map.remove(); } catch (_) {}
      },
    };
  }

  function createFarmOverviewMap(containerEl, fields, opts) {
    if (typeof L === "undefined" || !containerEl) return null;
    const options = opts || {};
    const validFields = (fields || []).filter((f) => Number.isFinite(Number(f.lat)) && Number.isFinite(Number(f.lng)));
    const center = validFields.length ? [Number(validFields[0].lat), Number(validFields[0].lng)] : [22.5937, 78.9629];
    const map = L.map(containerEl, { scrollWheelZoom: false }).setView(center, validFields.length ? 14 : 5);
    addBaseLayers(map);
    addFullscreenControl(containerEl, map);

    const bounds = [];
    const layersByField = {};

    validFields.forEach((f) => {
      const risk = f.highestRiskLabel || "Low";
      const color = RISK_COLORS[risk] || RISK_COLORS.Low;
      const lat = Number(f.lat);
      const lng = Number(f.lng);
      bounds.push([lat, lng]);

      let poly = null;
      if (Array.isArray(f.boundary) && f.boundary.length >= 3) {
        const latlngs = f.boundary.map((p) => [Number(p.lat), Number(p.lng)]);
        latlngs.forEach((ll) => bounds.push(ll));
        poly = L.polygon(latlngs, {
          color,
          weight: 2.5,
          fillColor: color,
          fillOpacity: 0.24,
        }).addTo(map);
        poly.on("click", () => {
          if (typeof options.onFieldClick === "function") options.onFieldClick(f.fieldId);
        });
      }

      const pinIcon = L.divIcon({
        className: "k1-risk-pin-wrap",
        html: `<div class="k1-risk-pin" style="background:${color};"><span>${f.name ? String(f.name).slice(0, 1).toUpperCase() : "F"}</span></div>`,
        iconSize: [28, 28],
        iconAnchor: [14, 14],
      });
      const marker = L.marker([lat, lng], { icon: pinIcon }).addTo(map);
      marker.bindTooltip(`${f.name} · ${risk}`, { direction: "top", offset: [0, -14], className: "k1-tooltip" });
      const activeCrops = Array.isArray(f.crops)
        ? f.crops.filter((c) => c.status === "active").map((c) => c.cropLabelEn || c.crop).join(", ")
        : "";
      const safeName = String(f.name || "Field").replace(/[&<>"']/g, "");
      const safeLoc = String(f.locality || f.village || "").replace(/[&<>"']/g, "");
      const safeCrops = String(activeCrops || "No active crops").replace(/[&<>"']/g, "");
      marker.bindPopup(
        `<div style="min-width:170px;font-family:Inter,sans-serif;line-height:1.45;">` +
        `<strong style="color:#43291F;font-size:13.5px;">${safeName}</strong><br/>` +
        `<span style="color:#5F5A52;font-size:12px;">${safeLoc}</span><br/>` +
        `<span style="font-size:12px;"><strong>Crops:</strong> ${safeCrops}</span><br/>` +
        `<span style="display:inline-block;margin-top:4px;padding:2px 8px;border-radius:999px;background:${color};color:#fff;font-size:11px;font-weight:700;">${risk}</span>` +
        (f.fieldId ? ` <a href="#/farm/${encodeURIComponent(f.fieldId)}" style="margin-left:6px;font-size:12px;font-weight:600;color:#226F54;">Details →</a>` : "") +
        `</div>`
      );
      marker.on("click", () => {
        if (typeof options.onFieldClick === "function") options.onFieldClick(f.fieldId);
      });
      layersByField[f.fieldId] = { poly, marker, color, lat, lng };
    });

    if (bounds.length > 1) {
      setTimeout(() => {
        map.invalidateSize();
        map.fitBounds(L.latLngBounds(bounds), { padding: [36, 36], maxZoom: 16 });
      }, 120);
    } else {
      setTimeout(() => map.invalidateSize(), 120);
    }

    return {
      map,
      highlight(fieldId) {
        Object.entries(layersByField).forEach(([id, entry]) => {
          const active = id === fieldId;
          if (entry.poly) {
            entry.poly.setStyle({ weight: active ? 4 : 2.5, fillOpacity: active ? 0.38 : 0.22 });
          }
          if (active) {
            map.panTo([entry.lat, entry.lng], { animate: true, duration: 0.35 });
            entry.marker.openTooltip();
          }
        });
      },
      destroy() {
        try { map.remove(); } catch (_) {}
      },
    };
  }

  global.KisanMap = {
    estimateArea,
    searchLocality,
    createPicker,
    createFarmOverviewMap,
  };
})(window);
