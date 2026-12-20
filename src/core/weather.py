"""Open-Meteo weather client, response parser, and local fixture loader.

Pure Python (stdlib only, no AWS imports).
Verified Open-Meteo /v1/forecast hourly variables:
  temperature_2m (°C), cloud_cover (%), wind_speed_10m (km/h),
  relative_humidity_2m (%), dew_point_2m (°C)
Timezone: Asia/Kolkata (returns ISO-8601 local timestamps like '2026-12-19T20:00').
"""

from __future__ import annotations

import http.client
import json
import logging
import socket
import ssl
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


logger = logging.getLogger(__name__)

OPEN_METEO_HOST = "api.open-meteo.com"
OPEN_METEO_PATH = "/v1/forecast"
OPEN_METEO_URL = f"https://{OPEN_METEO_HOST}{OPEN_METEO_PATH}"
HOURLY_VARIABLES = (
    "temperature_2m",
    "cloud_cover",
    "wind_speed_10m",
    "relative_humidity_2m",
    "dew_point_2m",
)
DEFAULT_TIMEZONE = "Asia/Kolkata"
DEFAULT_CONNECT_TIMEOUT_S = 6.0
DEFAULT_READ_TIMEOUT_S = 14.0
DEFAULT_HTTP_TIMEOUT_S = DEFAULT_READ_TIMEOUT_S
DEFAULT_HTTP_RETRIES = 2
DEFAULT_BACKOFF_BASE_S = 0.5

# Thread-local keep-alive HTTPS connection pool for connection reuse (stdlib only).
_THREAD_LOCAL = threading.local()
_SSL_CONTEXT = ssl.create_default_context()

# Optional multi-model comparison list for stretch confidence adjustment.
DEFAULT_MODELS = ("ecmwf_ifs025", "gfs_seamless", "icon_seamless")


class WeatherAPIError(RuntimeError):
    """Raised when a forecast fetch or fixture payload signals an API error."""


def parse_open_meteo_response(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Parse a standard Open-Meteo hourly JSON payload into normalized records.

    Missing or null numeric values are preserved as None so risk/confidence
    logic can honestly report incomplete data.
    """
    if not isinstance(payload, dict):
        raise WeatherAPIError("Invalid forecast payload: expected JSON object.")

    if payload.get("error"):
        reason = payload.get("reason", "Unknown Open-Meteo API error")
        raise WeatherAPIError(str(reason))

    hourly = payload.get("hourly")
    if not isinstance(hourly, dict) or not isinstance(hourly.get("time"), list):
        raise WeatherAPIError("Invalid forecast payload: missing 'hourly.time' list.")

    times = hourly["time"]
    temps = hourly.get("temperature_2m") or []
    clouds = hourly.get("cloud_cover") or []
    winds = hourly.get("wind_speed_10m") or []
    humidities = hourly.get("relative_humidity_2m") or []
    dew_points = hourly.get("dew_point_2m") or []

    records: List[Dict[str, Any]] = []
    for idx, ts in enumerate(times):
        if not isinstance(ts, str) or "T" not in ts:
            continue
        date_part, time_part = ts.split("T", 1)
        try:
            hour = int(time_part.split(":", 1)[0])
        except ValueError:
            continue

        records.append({
            "time": ts,
            "date": date_part,
            "hour": hour,
            "temp_c": _to_float(temps, idx),
            "cloud_pct": _to_float(clouds, idx),
            "wind_kmh": _to_float(winds, idx),
            "humidity_pct": _to_float(humidities, idx),
            "dew_point_c": _to_float(dew_points, idx),
        })
    return records


def _to_float(arr: List[Any], idx: int) -> Optional[float]:
    if idx >= len(arr) or arr[idx] is None:
        return None
    try:
        return float(arr[idx])
    except (TypeError, ValueError):
        return None


def _get_keepalive_conn(connect_timeout_s: float) -> http.client.HTTPSConnection:
    conn = getattr(_THREAD_LOCAL, "om_conn", None)
    if conn is None:
        conn = http.client.HTTPSConnection(
            OPEN_METEO_HOST,
            port=443,
            timeout=connect_timeout_s,
            context=_SSL_CONTEXT,
        )
        _THREAD_LOCAL.om_conn = conn
    return conn


def _reset_keepalive_conn() -> None:
    conn = getattr(_THREAD_LOCAL, "om_conn", None)
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
        _THREAD_LOCAL.om_conn = None


def _http_get_json(
    url: str,
    timeout_s: float = DEFAULT_READ_TIMEOUT_S,
    connect_timeout_s: float = DEFAULT_CONNECT_TIMEOUT_S,
    retries: int = DEFAULT_HTTP_RETRIES,
    log_label: str = "",
) -> Any:
    """GET JSON with keep-alive connection reuse, separate connect/read timeouts,
    and bounded retries with exponential backoff. Never returns fake weather data.
    """
    parsed = urllib.parse.urlsplit(url)
    target_path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
    headers = {
        "User-Agent": "KisanOne-PaalaAlert/1.0",
        "Accept": "application/json",
        "Accept-Encoding": "identity",
        "Connection": "keep-alive",
    }

    last_exc: Optional[Exception] = None
    for attempt in range(retries + 1):
        t0 = time.monotonic()
        try:
            conn = _get_keepalive_conn(connect_timeout_s)
            if conn.sock is None:
                # Apply connect timeout specifically while opening TCP+TLS socket.
                raw_sock = socket.create_connection((OPEN_METEO_HOST, 443), timeout=connect_timeout_s)
                conn.sock = _SSL_CONTEXT.wrap_socket(raw_sock, server_hostname=OPEN_METEO_HOST)
            conn.sock.settimeout(timeout_s)
            conn.request("GET", target_path, headers=headers)
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8")
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            if resp.status >= 500 or resp.status == 429:
                _reset_keepalive_conn()
                raise WeatherAPIError(f"Open-Meteo HTTP {resp.status}")
            if resp.status >= 400:
                logger.warning("Open-Meteo %s HTTP %d in %dms", log_label, resp.status, elapsed_ms)
                raise WeatherAPIError(f"Open-Meteo HTTP {resp.status}: {raw[:160]}")
            logger.info("Open-Meteo GET %s status=%d elapsed_ms=%d attempt=%d/%d", log_label, resp.status, elapsed_ms, attempt + 1, retries + 1)
            try:
                return json.loads(raw)
            except json.JSONDecodeError as exc:
                raise WeatherAPIError(f"Open-Meteo returned invalid JSON: {exc}") from exc
        except WeatherAPIError as exc:
            last_exc = exc
            if "HTTP 4" in str(exc) and "HTTP 429" not in str(exc):
                raise
        except (http.client.HTTPException, socket.timeout, TimeoutError, OSError, ssl.SSLError) as exc:
            _reset_keepalive_conn()
            last_exc = exc
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            logger.warning("Open-Meteo GET %s failed attempt=%d/%d elapsed_ms=%d err=%s", log_label, attempt + 1, retries + 1, elapsed_ms, exc)

        if attempt < retries:
            delay = DEFAULT_BACKOFF_BASE_S * (2 ** attempt)
            logger.info("Open-Meteo retrying %s in %.1fs (attempt %d/%d)", log_label, delay, attempt + 2, retries + 1)
            time.sleep(delay)

    raise WeatherAPIError(f"Open-Meteo request failed after {retries + 1} attempts: {last_exc}") from last_exc


def fetch_forecast(
    lat: float,
    lng: float,
    timeout_s: float = DEFAULT_READ_TIMEOUT_S,
    model: Optional[str] = None,
) -> Dict[str, Any]:
    """Fetch live forecast JSON from Open-Meteo (free, no API key required)."""
    params = {
        "latitude": f"{lat:.4f}",
        "longitude": f"{lng:.4f}",
        "hourly": ",".join(HOURLY_VARIABLES),
        "timezone": DEFAULT_TIMEZONE,
        "forecast_days": "2",
    }
    if model:
        params["models"] = model

    url = f"{OPEN_METEO_URL}?{urllib.parse.urlencode(params)}"
    label = f"({lat:.4f},{lng:.4f})" + (f"[{model}]" if model else "")
    payload = _http_get_json(url, timeout_s=timeout_s, log_label=label)
    if not isinstance(payload, dict):
        raise WeatherAPIError("Open-Meteo returned unexpected non-object response.")
    if payload.get("error"):
        raise WeatherAPIError(str(payload.get("reason", "Open-Meteo returned error")))
    return payload


def fetch_forecasts_batch(
    coords: Sequence[Tuple[float, float]],
    timeout_s: float = DEFAULT_READ_TIMEOUT_S,
    model: Optional[str] = None,
) -> Dict[Tuple[float, float], Dict[str, Any]]:
    """Fetch live forecasts for multiple distinct (lat, lng) pairs in ONE Open-Meteo request.

    Keys in the returned dict are rounded to 4 decimal places matching Open-Meteo params.
    """
    unique: List[Tuple[float, float]] = []
    seen = set()
    for lat, lng in coords:
        key = (round(float(lat), 4), round(float(lng), 4))
        if key not in seen:
            seen.add(key)
            unique.append(key)

    if not unique:
        return {}
    if len(unique) == 1:
        k = unique[0]
        return {k: fetch_forecast(k[0], k[1], timeout_s=timeout_s, model=model)}

    params = {
        "latitude": ",".join(f"{k[0]:.4f}" for k in unique),
        "longitude": ",".join(f"{k[1]:.4f}" for k in unique),
        "hourly": ",".join(HOURLY_VARIABLES),
        "timezone": DEFAULT_TIMEZONE,
        "forecast_days": "2",
    }
    if model:
        params["models"] = model

    url = f"{OPEN_METEO_URL}?{urllib.parse.urlencode(params)}"
    raw = _http_get_json(url, timeout_s=timeout_s, log_label=f"batch({len(unique)} coords)")
    if isinstance(raw, dict):
        if raw.get("error"):
            raise WeatherAPIError(str(raw.get("reason", "Open-Meteo batch error")))
        raise WeatherAPIError("Open-Meteo batch response was not a list.")
    if not isinstance(raw, list) or len(raw) != len(unique):
        raise WeatherAPIError("Open-Meteo batch response length mismatch.")

    results: Dict[Tuple[float, float], Dict[str, Any]] = {}
    for k, payload in zip(unique, raw):
        if not isinstance(payload, dict) or payload.get("error"):
            reason = payload.get("reason", "Open-Meteo coordinate error") if isinstance(payload, dict) else "Invalid entry"
            raise WeatherAPIError(str(reason))
        results[k] = payload
    return results


def load_fixture(fixture_name: str, fixtures_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Load a named JSON fixture from /fixtures (e.g., 'frost_night')."""
    base_dir = fixtures_dir or Path(__file__).resolve().parents[2] / "fixtures"
    filename = fixture_name if fixture_name.endswith(".json") else f"{fixture_name}.json"
    path = base_dir / filename
    if not path.exists():
        raise FileNotFoundError(f"Fixture not found: {path}")
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)
