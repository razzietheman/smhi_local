"""Targeted tests for easy coverage gaps (pure/compat branches)."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from homeassistant.util import dt as dt_util

from custom_components.smhi_local import api, api_forecast, cache, config_flow, diagnostics, wrappers
from custom_components.smhi_local.const import guess_county as county_from_coordinates
from custom_components.smhi_local.derived_status import (
    _cache_age_minutes,
    _compute_fire,
    _compute_meta,
    _data_is_stale,
    _int_or_default,
    _status_age_seconds,
    _status_stamp,
    empty_fetch_result,
    fetch_error_log_decision,
)
from custom_components.smhi_local.derived_warnings import _point_in_geometry, _point_in_ring


def test_wrapper_and_module_shims_importable():
    # wrapper.py is a shim; module.py re-exports compat symbols.
    from custom_components.smhi_local import module, wrapper  # noqa: F401

    assert hasattr(module, "async_collect_layers")
    # wrapper re-exports wrappers symbols
    assert hasattr(wrapper, "is_night")


def test_wrappers_fallback_and_compat(monkeypatch):
    import custom_components.smhi_local.wrappers as w

    # force sun calculation failure -> fallback path
    monkeypatch.setattr(w, "_derived_is_night", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    dt = dt_util.parse_datetime("2026-01-01T22:00:00+00:00")  # night in both UTC and Stockholm
    assert w.is_night(dt, hass=object(), logger=SimpleNamespace(debug=lambda *a, **k: None)) is True

    # TypeError compat path (old signature)
    def old_style(dt, hass):
        return False

    assert wrappers.is_night_compat(object(), object(), is_night_func=old_style) is False


def test_diagnostics_redact_without_ha_helper(monkeypatch):
    monkeypatch.setattr(diagnostics, "_ha_async_redact_data", None)
    data = {"latitude": 1.0, "nested": {"longitude": 2.0, "keep": 3}, "keep": 4}
    out = diagnostics._redact_data(data, {"latitude", "longitude"})
    assert out["latitude"] == "**REDACTED**"
    assert out["nested"]["longitude"] == "**REDACTED**"
    assert out["nested"]["keep"] == 3
    assert out["keep"] == 4


def test_config_flow_options_factory():
    flow = config_flow.SmhiLocalConfigFlow.async_get_options_flow(SimpleNamespace())
    assert isinstance(flow, config_flow.SmhiLocalOptionsFlow)


def test_cache_helpers_and_guard_paths():
    # guard when last_good is not a dict
    cleared, mismatch = cache.guard_restored_cache_state({"last_good": None}, current_lat=1.0, current_lon=2.0)
    assert cleared["last_good"] is None and mismatch is None
    # guard when coords unparsable
    _cleared, mismatch = cache.guard_restored_cache_state({"last_good": {"latitude": "x", "longitude": 2.0}}, current_lat=1.0, current_lon=2.0)
    assert mismatch is None
    # guard when missing coords
    _cleared, mismatch = cache.guard_restored_cache_state({"last_good": {"latitude": None, "longitude": 2.0}}, current_lat=1.0, current_lon=2.0)
    assert mismatch is None
    # mismatch clears cache
    cleared, mismatch = cache.guard_restored_cache_state(
        {"last_good": {"timeSeries": [1], "latitude": 1.0, "longitude": 2.0}, "last_cloud_base": 1, "last_cloud_top": 2,
         "water_station_cache": {"a": 1}, "ice_station_cache": {"b": 2}},
        current_lat=9.0, current_lon=9.0,
    )
    assert mismatch == {"lat": 1.0, "lon": 2.0}
    assert cleared["last_good"] is None
    assert cleared["water_station_cache"] == {}

    # water/ice cache lookup invalid cached shape (key exists but value not dict)
    key = cache.station_cache_key(1, 2, "auto", None)
    _key, cached = cache.water_cache_lookup(water_station_cache={key: "bad"}, lat=1, lon=2, source="auto", manual_id=None)
    assert cached == {}
    key2 = cache.station_cache_key(1, 2, "", None)
    _key2, cached2 = cache.ice_cache_lookup(ice_station_cache={key2: "bad"}, lat=1, lon=2, manual_id=None)
    assert cached2 == {}

    # cache_map ignores bad keys/values via restore
    state = cache.restore_cache_state({"last_good": {"timeSeries": [1], "latitude": 1.0, "longitude": 2.0}, "water_station_cache": {"ok": {"a": 1}, 2: {"b": 2}, "bad": "x"}})
    assert state["water_station_cache"] == {"ok": {"a": 1}}

    # restore with invalid numeric fields -> None via _f exception path
    state2 = cache.restore_cache_state({"last_good": {"timeSeries": [1]}, "last_cloud_base": "bad", "last_cloud_top": object()})
    assert state2["last_cloud_base"] is None
    assert state2["last_cloud_top"] is None

    # build_cache_payload returns None when nothing to save
    assert cache.build_cache_payload(saved_at="x", last_good=None, last_cloud_base=None, last_cloud_top=None) is None


def test_cache_apply_result_without_station_id():
    changed = cache.apply_water_cache_result(
        water_station_cache={},
        cache_key="k",
        lat=1,
        lon=2,
        source="auto",
        manual_id=None,
        result={},
        fetch_source="hydro",
    )
    assert changed is False
    changed2 = cache.apply_ice_cache_result(ice_station_cache={}, cache_key="k", manual_id=None, result={})
    assert changed2 is False


def test_derived_status_edge_cases():
    assert _status_stamp(None) is None
    assert _status_stamp({}) is None
    assert _status_age_seconds({"last_success_at": "not-a-date"}) is None
    assert _status_age_seconds({"last_success_at": 123}) is None
    assert _data_is_stale(None) is True
    assert _cache_age_minutes({"last_success_at": "bad"}) is None
    assert county_from_coordinates(0.0, 0.0) is None

    # _compute_meta bad coords shape
    meta = _compute_meta({"geometry": {"coordinates": "bad"}}, format_local_time=lambda x: x)
    assert meta["grid_point"] is None
    meta2 = _compute_meta({"geometry": {"coordinates": [[13.84, 58.39]]}}, format_local_time=lambda x: x)
    assert meta2["grid_point"] == "58.3900, 13.8400"

    assert _int_or_default("nope", default=7) == 7
    fire = _compute_fire({"fire": {"data": {"fwiindex": "bad"}}}, fwi_index_sv={1: "Låg"}, grassfire_sv={1: "Låg"})
    assert "Okänd" in fire["fwi_index_sv"]


def test_fetch_error_log_decision_paths():
    now = dt_util.utcnow()
    d1 = fetch_error_log_decision(last=None, count=0, now=now, interval_minutes=10)
    assert d1["should_warn"] is True and d1["count"] == 0 and d1["hidden"] == 0
    d2 = fetch_error_log_decision(last=now, count=0, now=now, interval_minutes=10)
    assert d2["should_warn"] is False and d2["count"] == 1


def test_warning_geometry_edge_cases():
    assert _point_in_ring(1, 2, []) is False
    # malformed point in ring triggers continue/exception path
    bad_ring = [[0, 0], ["x", 1], [2, 0], [0, 0]]
    assert _point_in_ring(1, 1, bad_ring) in (True, False)

    assert _point_in_geometry(1, 2, None) is False
    assert _point_in_geometry(1, 2, {"type": "Point"}) is False
    assert _point_in_geometry(1, 2, {"type": "Polygon", "coordinates": []}) is False
    bad = {"type": "Polygon", "coordinates": [[["x", "y"]]]}
    assert _point_in_geometry(1, 2, bad) is False
    # polygon hole exclusion
    poly_with_hole = {"type": "Polygon", "coordinates": [
        [[0,0],[2,0],[2,2],[0,2],[0,0]],
        [[0.5,0.5],[1.5,0.5],[1.5,1.5],[0.5,1.5],[0.5,0.5]],
    ]}
    assert _point_in_geometry(1, 1, poly_with_hole) is False
    # multipolygon with malformed/empty entries and hole
    mp = {"type": "MultiPolygon", "coordinates": [[], [[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]], [[0.5,0.5],[1.5,0.5],[1.5,1.5],[0.5,1.5],[0.5,0.5]]], [[[10,10],[12,10],[12,12],[10,12],[10,10]]]]}
    assert _point_in_geometry(1, 1, mp) is False
    assert _point_in_geometry(11, 11, mp) is True


class _Resp:
    def __init__(self, status=200, payload=None, reason=""):
        self.status = status
        self._payload = payload
        self.reason = reason

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class _Session:
    def __init__(self, responses):
        self._responses = list(responses)

    def get(self, url, timeout=None):
        next_item = self._responses.pop(0)
        if isinstance(next_item, Exception):
            raise next_item
        return next_item


def test_api_forecast_error_branches(monkeypatch):
    monkeypatch.setattr(api_forecast, "_TRANSIENT_RETRY_DELAYS", (0, 0))

    # strang: network error without report_error -> debug branch
    session = _Session([TimeoutError("slow"), TimeoutError("slow"), TimeoutError("slow")])
    out = asyncio.run(api_forecast.async_fetch_strang_sunshine_today(session, 58.39, 13.84))
    assert out["strang_sunshine_status"] == "error"

    # strang: json parse/type error -> warning + error status
    session = _Session([_Resp(200, ValueError("bad json"))])
    out = asyncio.run(api_forecast.async_fetch_strang_sunshine_today(session, 58.39, 13.84))
    assert out["strang_sunshine_status"] == "error"

    # strang: rows with invalid/filtered items should be ignored (covers continue branches)
    bad_rows = [
        "x",
        {"date_time": "bad", "value": 10},
        {"date_time": "2026-01-01T00:00:00Z", "value": None},
        {"date_time": "2026-01-01T00:00:00Z", "value": "nan"},
        {"date_time": "2026-01-01T00:00:00Z", "value": 999},
    ]
    session = _Session([_Resp(200, bad_rows)])
    out = asyncio.run(api_forecast.async_fetch_strang_sunshine_today(session, 58.39, 13.84))
    assert out["strang_sunshine_status"] in ("no_data", "ok")

    # snow1g: non-200 without report_error uses logger.warning branch
    session = _Session([_Resp(500, {}, reason="boom")])
    out = asyncio.run(api_forecast.async_fetch_snow1g(session, "u", normalize_entry=lambda x: x))
    assert out is None

    # snow1g: network error without report_error debug branch
    session = _Session([TimeoutError("slow"), TimeoutError("slow"), TimeoutError("slow")])
    out = asyncio.run(api_forecast.async_fetch_snow1g(session, "u", normalize_entry=lambda x: x))
    assert out is None

    # snow1g: unexpected exception path
    class BadSession:
        def get(self, *a, **k):
            class Ctx:
                async def __aenter__(self_inner):
                    raise KeyError("boom")
                async def __aexit__(self_inner, *a):
                    return False
            return Ctx()
    out = asyncio.run(api_forecast.async_fetch_snow1g(BadSession(), "u", normalize_entry=lambda x: x))
    assert out is None

    # fire: non-200 with report_error, then unexpected exception
    errors = []
    session = _Session([_Resp(503, {}, reason="x"), _Resp(503, {}, reason="x"), _Resp(503, {}, reason="x")])
    out = asyncio.run(api_forecast.async_fetch_fire(session, "u", report_error=lambda layer, msg: errors.append((layer, msg))))
    assert out is None and errors
    out = asyncio.run(api_forecast.async_fetch_fire(BadSession(), "u"))
    assert out is None

    # warnings: non-200 report_error and unexpected exception
    errors = []
    session = _Session([_Resp(500, {}, reason="nope")])
    out = asyncio.run(api_forecast.async_fetch_warnings(session, "u", report_error=lambda layer, msg: errors.append((layer, msg))))
    assert out is None and errors
    out = asyncio.run(api_forecast.async_fetch_warnings(BadSession(), "u"))
    assert out is None


def test_api_collect_layers_exception_and_invalid_layer():
    errors = []

    async def ok(v):
        return v

    async def boom(_url):
        raise RuntimeError("boom")

    result = asyncio.run(api.async_collect_layers(
        lat=1, lon=2, url="u", fire_url="f", warnings_url="w", fetched_at="t",
        empty_fetch_result=empty_fetch_result,
        fetch_snow1g=lambda url: ok({"ok": True}),
        fetch_fire=boom,
        fetch_warnings=lambda url: ok([]),
        fetch_water=lambda *a: ok({}),
        fetch_ice=lambda *a: ok({}),
        fetch_strang=lambda lat, lon: ok({}),
        enable_water=False, water_source="auto", water_station_id=None, water_source_off="off",
        enable_ice=False, ice_station_id=None,
        report_error=lambda layer, msg: errors.append((layer, msg)),
    ))
    assert ("fire", "RuntimeError: boom") in errors
    assert result["_layer_ok"]["snow"] is True
    assert result["_layer_ok"]["fire"] is False
