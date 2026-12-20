"""Tests verifying per-field weather coordinate isolation (Manali vs Prayagraj),
cache keying, crop-specific risk calculation, no silent fixture fallback in live mode,
and consistent summaries across API responses.
"""

from __future__ import annotations

import json
from pathlib import Path

from api.handler import handle_request
from core.weather import WeatherAPIError
from shared.evaluator import evaluate_farmer
from shared.store import LocalJsonStore


HOURS = [
    "2026-12-20T20:00", "2026-12-20T21:00", "2026-12-20T22:00", "2026-12-20T23:00",
    "2026-12-21T00:00", "2026-12-21T01:00", "2026-12-21T02:00", "2026-12-21T03:00",
    "2026-12-21T04:00", "2026-12-21T05:00", "2026-12-21T06:00", "2026-12-21T07:00",
    "2026-12-21T08:00",
]


def _make_payload(temps: list[float], clouds: list[float], winds: list[float], hums: list[float], dews: list[float]) -> dict:
    return {
        "timezone": "Asia/Kolkata",
        "hourly": {
            "time": HOURS,
            "temperature_2m": temps,
            "cloud_cover": clouds,
            "wind_speed_10m": winds,
            "relative_humidity_2m": hums,
            "dew_point_2m": dews,
        },
    }


def _event(method: str, path: str, body: dict | None = None, token: str | None = None, query: dict | None = None) -> dict:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return {
        "requestContext": {"http": {"method": method, "path": path}},
        "headers": headers,
        "queryStringParameters": query or {},
        "body": json.dumps(body) if body is not None else None,
    }


def test_manali_and_prayagraj_fetch_distinct_weather_and_independent_risks(tmp_path):
    store = LocalJsonStore(path=str(tmp_path / "wx.json"), seed=False)

    # Farmer profile location is Lucknow (must NOT override individual field coordinates!)
    reg = handle_request(
        _event("POST", "/auth/register", {
            "fullName": "Geeta Devi",
            "email": "geeta@example.com",
            "password": "SafePassword123",
            "state": "Uttar Pradesh",
            "city": "Lucknow",
            "village": "Gomti Nagar",
        }),
        store=store,
        use_sample_data=False,
    )
    tok = json.loads(reg["body"])["token"]

    # Field 1: Phulpur, Prayagraj (mild winter night, 11–18°C)
    prayagraj_fld = json.loads(handle_request(
        _event("POST", "/fields-with-crops", {
            "name": "Phulpur Field",
            "state": "Uttar Pradesh",
            "district": "Prayagraj",
            "village": "Phulpur",
            "lat": 25.5520,
            "lng": 82.0910,
            "crops": [
                {"crop": "potato", "stage": "seedling", "season": "Rabi — Winter"},
            ],
        }, token=tok),
        store=store,
        use_sample_data=False,
    )["body"])["field"]

    # Field 2: Manali, Kullu (cold mountain night, -2 to 4°C) with TWO different crops
    manali_fld = json.loads(handle_request(
        _event("POST", "/fields-with-crops", {
            "name": "Manali Terrace",
            "state": "Himachal Pradesh",
            "district": "Kullu",
            "village": "Manali",
            "lat": 32.2396,
            "lng": 77.1887,
            "crops": [
                {"crop": "potato", "stage": "seedling", "season": "Rabi — Winter"},
                {"crop": "wheat", "stage": "maturity", "season": "Rabi — Winter"},
            ],
        }, token=tok),
        store=store,
        use_sample_data=False,
    )["body"])["field"]

    prayagraj_wx = _make_payload(
        temps=[18.0, 17.0, 16.0, 15.0, 14.0, 13.5, 13.0, 12.2, 11.8, 12.0, 12.8, 14.5, 16.5],
        clouds=[40] * 13,
        winds=[8.0] * 13,
        hums=[70] * 13,
        dews=[8.0] * 13,
    )
    manali_wx = _make_payload(
        temps=[4.0, 3.1, 2.2, 1.4, 0.8, 0.1, -0.5, -1.2, -1.8, -1.4, -0.6, 0.9, 2.8],
        clouds=[5] * 13,
        winds=[2.0] * 13,
        hums=[55] * 13,
        dews=[-4.0] * 13,
    )

    fetched_coords: list[tuple[float, float]] = []

    def fake_fetcher(lat: float, lng: float, **kw):
        fetched_coords.append((round(lat, 4), round(lng, 4)))
        if abs(lat - 32.2396) < 0.05:
            return manali_wx
        if abs(lat - 25.5520) < 0.05:
            return prayagraj_wx
        raise AssertionError(f"Unexpected coordinates fetched: {(lat, lng)} (must not use profile Lucknow!)")

    resp = handle_request(
        _event("GET", "/my-risk", token=tok),
        store=store,
        weather_fetcher=fake_fetcher,
        use_sample_data=False,
    )
    assert resp["statusCode"] == 200
    body = json.loads(resp["body"])
    assert body["sampleDataMode"] is False

    # Exactly 2 weather API calls: 1 for Phulpur, 1 for Manali (Manali's 2 crops share cache!)
    assert sorted(fetched_coords) == [(25.5520, 82.0910), (32.2396, 77.1887)]

    by_field = {f["fieldId"]: f for f in body["fields"]}
    ph_f = by_field[prayagraj_fld["fieldId"]]
    mn_f = by_field[manali_fld["fieldId"]]

    # Hourly air temps, leaf temps, and risk levels MUST differ between Manali and Prayagraj
    assert ph_f["minAirTempC"] != mn_f["minAirTempC"]
    assert ph_f["minLeafTempC"] != mn_f["minLeafTempC"]
    assert ph_f["minAirTempC"] > 10.0
    assert mn_f["minAirTempC"] < 0.0
    assert ph_f["dataSource"] == "open_meteo"
    assert mn_f["dataSource"] == "open_meteo"

    # Two crops in the same Manali field compute independent crop-specific risks
    mn_plantings = {p["crop"]: p for p in body["plantings"] if p["fieldId"] == manali_fld["fieldId"]}
    assert mn_plantings["potato"]["score"] >= mn_plantings["wheat"]["score"]
    assert mn_plantings["potato"]["watch_threshold_c"] != mn_plantings["wheat"]["watch_threshold_c"]
    assert body["mostUrgent"]["fieldId"] == manali_fld["fieldId"]


def test_live_mode_never_falls_back_to_mild_fixture_on_api_error_or_empty(tmp_path):
    store = LocalJsonStore(path=str(tmp_path / "err.json"), seed=False)
    reg = handle_request(
        _event("POST", "/auth/register", {
            "fullName": "Offline Test",
            "email": "off@example.com",
            "password": "SafePassword123",
        }),
        store=store,
        use_sample_data=False,
    )
    tok = json.loads(reg["body"])["token"]
    handle_request(
        _event("POST", "/fields-with-crops", {
            "name": "Manali Plot",
            "state": "Himachal Pradesh",
            "district": "Kullu",
            "village": "Manali",
            "lat": 32.2396,
            "lng": 77.1887,
            "crops": [{"crop": "potato", "stage": "seedling", "season": "Rabi — Winter"}],
        }, token=tok),
        store=store,
        use_sample_data=False,
    )

    def fail_fetcher(lat, lng, **kw):
        raise WeatherAPIError("Upstream timeout")

    r_err = json.loads(handle_request(
        _event("GET", "/my-risk", token=tok),
        store=store,
        weather_fetcher=fail_fetcher,
        use_sample_data=False,
    )["body"])
    p = r_err["plantings"][0]
    assert p["label"] == "Unavailable"
    assert p["label"] != "Low"
    assert p["score"] is None
    assert p["riskUnavailable"] is True
    assert p["data_source"] == "error"
    assert p["min_air_temp_c"] is None
    assert p["hourly_series"] == []

    # Empty hourly temperature array must also return Unavailable (never false Low risk)
    def empty_fetcher(lat, lng, **kw):
        return {"hourly": {"time": [], "temperature_2m": []}}

    r_empty = json.loads(handle_request(
        _event("GET", "/my-risk", token=tok),
        store=store,
        weather_fetcher=empty_fetcher,
        use_sample_data=False,
    )["body"])
    pe = r_empty["plantings"][0]
    assert pe["label"] == "Unavailable"
    assert pe["score"] is None
    assert pe["riskUnavailable"] is True

    # Legacy evaluate_farmer must also mark Unavailable on API error
    legacy = evaluate_farmer(
        farmer={"farmerId": "l1", "village": "Manali", "lat": 32.2396, "lng": 77.1887, "crop": "potato", "stage": "seedling"},
        use_sample_data=False,
        weather_fetcher=fail_fetcher,
    )
    assert legacy["label"] == "Unavailable"
    assert legacy["score"] is None


def test_local_server_defaults_to_live_open_meteo_mode():
    src = (Path(__file__).resolve().parents[3] / "scripts" / "run_local_demo.py").read_text(encoding="utf-8")
    assert 'os.environ.setdefault("USE_LOCAL_STORE", "true")' in src
    assert 'os.environ.setdefault("USE_SAMPLE_DATA", "false")' in src
    assert 'USE_SAMPLE_DATA", "true"' not in src


def test_get_store_uses_local_json_store_when_live_weather_enabled_locally(monkeypatch, tmp_path):
    from shared.store import LocalJsonStore, get_store

    monkeypatch.setenv("USE_LOCAL_STORE", "true")
    monkeypatch.setenv("USE_SAMPLE_DATA", "false")
    monkeypatch.setenv("LOCAL_STATE_PATH", str(tmp_path / "local.json"))
    monkeypatch.delenv("FARMERS_TABLE", raising=False)

    st = get_store()
    assert isinstance(st, LocalJsonStore)

    # Registration and login must succeed locally without AWS credentials or DynamoDB
    reg = handle_request(
        _event("POST", "/auth/register", {
            "fullName": "Local Live Farmer",
            "email": "locallive@example.com",
            "password": "SafePassword123",
        }),
    )
    assert reg["statusCode"] == 201
    login = handle_request(
        _event("POST", "/auth/login", {
            "email": "locallive@example.com",
            "password": "SafePassword123",
        }),
    )
    assert login["statusCode"] == 200


def test_singleflight_cache_stale_fallback_and_recovery(monkeypatch):
    import threading
    import time as time_mod
    from shared import evaluator as ev

    ev.clear_live_forecast_cache()

    calls = 0
    calls_lock = threading.Lock()
    sample_wx = _make_payload(
        temps=[12.0, 11.0, 10.0, 9.0, 8.0, 7.5, 7.0, 6.8, 6.5, 6.9, 7.6, 9.0, 11.0],
        clouds=[15] * 13,
        winds=[4.0] * 13,
        hums=[65] * 13,
        dews=[3.0] * 13,
    )

    def slow_fetch(lat, lng, **kw):
        nonlocal calls
        with calls_lock:
            calls += 1
        time_mod.sleep(0.08)
        return sample_wx

    monkeypatch.setattr(ev, "fetch_forecast", slow_fetch)

    key = (32.2396, 77.1887)
    results = []
    threads = [threading.Thread(target=lambda: results.append(ev._fetch_single_with_singleflight(key))) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # Single-flight: 4 concurrent requests for the same coordinate made ONLY 1 outbound call!
    assert calls == 1
    assert all(r[1] == "open_meteo" and not r[4] for r in results)

    # Fresh cache hit makes 0 extra calls
    recs, src, err, f_iso, is_c, _ = ev._fetch_single_with_singleflight(key)
    assert calls == 1
    assert src == "open_meteo" and f_iso is not None and not is_c

    # Force entry past fresh TTL (20m) but within stale window (2h), and make API fail -> stale-if-error!
    with ev._CACHE_LOCK:
        old_ts, old_iso, old_recs = ev._LIVE_FORECAST_CACHE[key]
        ev._LIVE_FORECAST_CACHE[key] = (old_ts - (ev.LIVE_FORECAST_TTL_S + 300), old_iso, old_recs)

    def fail_fetch(lat, lng, **kw):
        raise WeatherAPIError("Simulated timeout")

    monkeypatch.setattr(ev, "fetch_forecast", fail_fetch)
    cache = ev.prefetch_forecasts_for_fields([{"fieldId": "f1", "lat": key[0], "lng": key[1]}], use_sample_data=False)
    eval_stale = ev.evaluate_planting(
        account={"accountId": "a1", "preferredLanguage": "en"},
        field={"fieldId": "f1", "name": "Manali", "village": "Manali", "lat": key[0], "lng": key[1]},
        planting={"plantingId": "p1", "crop": "potato", "stage": "seedling"},
        use_sample_data=False,
        weather_cache=cache,
    )
    assert eval_stale["data_source"] == "open_meteo_cached"
    assert eval_stale["isCached"] is True
    assert eval_stale["riskUnavailable"] is False
    assert eval_stale["weatherFetchedAt"] == old_iso
    assert eval_stale["min_air_temp_c"] == 6.5

    # Recovery: once Open-Meteo succeeds again, fresh data replaces stale cache!
    monkeypatch.setattr(ev, "fetch_forecast", slow_fetch)
    cache_rec = ev.prefetch_forecasts_for_fields([{"fieldId": "f1", "lat": key[0], "lng": key[1]}], use_sample_data=False)
    eval_rec = ev.evaluate_planting(
        account={"accountId": "a1", "preferredLanguage": "en"},
        field={"fieldId": "f1", "name": "Manali", "village": "Manali", "lat": key[0], "lng": key[1]},
        planting={"plantingId": "p1", "crop": "potato", "stage": "seedling"},
        use_sample_data=False,
        weather_cache=cache_rec,
    )
    assert eval_rec["data_source"] == "open_meteo"
    assert eval_rec["isCached"] is False

    # Beyond stale window (2h+) + API fail -> MUST return Unavailable (never fake temps / Low risk!)
    with ev._CACHE_LOCK:
        ev._LIVE_FORECAST_CACHE[key] = (time_mod.monotonic() - (ev.STALE_FORECAST_MAX_S + 60), old_iso, old_recs)
    monkeypatch.setattr(ev, "fetch_forecast", fail_fetch)
    cache_exp = ev.prefetch_forecasts_for_fields([{"fieldId": "f1", "lat": key[0], "lng": key[1]}], use_sample_data=False)
    eval_exp = ev.evaluate_planting(
        account={"accountId": "a1", "preferredLanguage": "en"},
        field={"fieldId": "f1", "name": "Manali", "village": "Manali", "lat": key[0], "lng": key[1]},
        planting={"plantingId": "p1", "crop": "potato", "stage": "seedling"},
        use_sample_data=False,
        weather_cache=cache_exp,
    )
    assert eval_exp["label"] == "Unavailable"
    assert eval_exp["score"] is None
    assert eval_exp["riskUnavailable"] is True
    assert eval_exp["hourly_series"] == []
    ev.clear_live_forecast_cache()


def test_batch_failure_falls_back_to_concurrent_per_coord_fetches(monkeypatch):
    from shared import evaluator as ev

    ev.clear_live_forecast_cache()
    monkeypatch.setattr(ev, "fetch_forecasts_batch", lambda coords, **kw: (_ for _ in ()).throw(WeatherAPIError("batch error")))

    seen = []
    seen_lock = __import__("threading").Lock()

    def single(lat, lng, **kw):
        with seen_lock:
            seen.append((round(lat, 4), round(lng, 4)))
        if lat > 30:
            return _make_payload([4.0] * 13, [5] * 13, [2.0] * 13, [60] * 13, [-1.0] * 13)
        return _make_payload([14.0] * 13, [30] * 13, [8.0] * 13, [70] * 13, [9.0] * 13)

    monkeypatch.setattr(ev, "fetch_forecast", single)
    cache = ev.prefetch_forecasts_for_fields(
        [
            {"fieldId": "p", "lat": 25.5520, "lng": 82.0910},
            {"fieldId": "m", "lat": 32.2396, "lng": 77.1887},
        ],
        use_sample_data=False,
    )
    assert sorted(seen) == [(25.5520, 82.0910), (32.2396, 77.1887)]
    assert cache["25.5520,82.0910|False|"][2] == "open_meteo"
    assert cache["32.2396,77.1887|False|"][2] == "open_meteo"
    ev.clear_live_forecast_cache()


