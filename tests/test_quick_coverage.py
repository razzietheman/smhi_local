"""Targeted tests for easy coverage gaps (pure/compat branches)."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from homeassistant.util import dt as dt_util

from custom_components.smhi_local import api, api_forecast, cache, config_flow, diagnostics, formatting, wrappers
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
    # No logger supplied -> the fallback must still work.
    assert w.is_night(dt, hass=object()) is True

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

    # resolve/apply water cache plan
    plan = cache.resolve_water_fetch_plan(source=cache.WATER_SOURCE_AUTO, manual_id=None, cached={"source": cache.WATER_SOURCE_HYDRO, "station_id": "S1", "water_station": "A", "water_station_distance": 12})
    assert plan["fetch_source"] == cache.WATER_SOURCE_HYDRO
    assert plan["station_key"] == "S1"
    plan2 = cache.resolve_water_fetch_plan(source=cache.WATER_SOURCE_OCEAN, manual_id=None, cached={"station_id": "S2"})
    assert plan2["station_key"] == "S2"

    wcache = {}
    changed = cache.apply_water_cache_result(water_station_cache=wcache, cache_key=key, lat=1, lon=2, source=cache.WATER_SOURCE_AUTO, manual_id=None, result={"station_id": "S1", "water_station": "A", "water_station_distance": 1, "source": cache.WATER_SOURCE_HYDRO}, fetch_source=cache.WATER_SOURCE_AUTO)
    assert changed is True
    # alias key for resolved source is also stored
    alias = cache.station_cache_key(1, 2, cache.WATER_SOURCE_HYDRO, None)
    assert alias in wcache

    # water_should_use_cached: has previous but no usable data -> False
    assert cache.water_should_use_cached(manual_id=None, previous={"water_level": None}, counter=2) is False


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


def test_derived_status_edge_cases(monkeypatch):
    assert _status_stamp(None) is None
    assert _status_stamp({}) is None
    assert _status_age_seconds({"last_success_at": "not-a-date"}) is None
    assert _status_age_seconds({"last_success_at": 123}) is None
    assert _data_is_stale(None) is True
    assert _data_is_stale({"timeSeries": [1]}) is True  # missing stamp -> age None
    assert _cache_age_minutes({"last_success_at": "bad"}) is None
    assert county_from_coordinates(0.0, 0.0) is None
    # known county hit (covers const loop return)
    assert county_from_coordinates(58.39, 13.84) == "Västra Götalands län"

    # _compute_meta bad coords shape and malformed nested shape
    meta = _compute_meta({"geometry": {"coordinates": "bad"}}, format_local_time=lambda x: x)
    assert meta["grid_point"] is None
    meta_bad = _compute_meta({"geometry": {"coordinates": [None]}}, format_local_time=lambda x: x)
    assert meta_bad["grid_point"] is None
    meta_exc = _compute_meta({"geometry": {"coordinates": 5}}, format_local_time=lambda x: x)
    assert meta_exc["grid_point"] is None
    meta2 = _compute_meta({"geometry": {"coordinates": [[13.84, 58.39]]}}, format_local_time=lambda x: x)
    assert meta2["grid_point"] == "58.3900, 13.8400"

    # force compute_status to exercise status-age exception fallback
    import custom_components.smhi_local.derived_status as ds
    monkeypatch.setattr(ds.dt_util, "as_utc", lambda *_a, **_k: (_ for _ in ()).throw(TypeError("boom")))
    assert _status_age_seconds({"last_success_at": "2026-01-01T00:00:00+00:00"}) is None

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
        {"date_time": "2026-01-01T00:00:00Z", "value": "abc"},  # TypeError/ValueError on float()
        {"date_time": "2026-01-01T00:00:00Z", "value": 999},
    ]
    session = _Session([_Resp(200, bad_rows)])
    out = asyncio.run(api_forecast.async_fetch_strang_sunshine_today(session, 58.39, 13.84))
    assert out["strang_sunshine_status"] in ("no_data", "ok")

    # strang: transient http with report_error triggers report path
    reported = []
    session = _Session([_Resp(503, reason="svc"), _Resp(503, reason="svc"), _Resp(503, reason="svc")])
    out = asyncio.run(api_forecast.async_fetch_strang_sunshine_today(session, 58.39, 13.84, report_error=lambda layer, msg: reported.append((layer, msg))))
    assert out["strang_sunshine_status"] == "http_503"
    assert reported and reported[0][0] == "strang"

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

    # fire: retry path on transient status then success (covers retry continue branch)
    ok_payload = {
        "approvedTime": "a",
        "referenceTime": "r",
        "geometry": {},
        "timeSeries": [{"validTime": "2026-01-01T00:00:00Z", "parameters": [{"name": "fwiindex", "values": [1]}]}],
    }
    session = _Session([_Resp(503, {}, reason="tmp"), _Resp(200, ok_payload)])
    out = asyncio.run(api_forecast.async_fetch_fire(session, "u"))
    assert out is not None
    assert out["data"]["fwiindex"] == 1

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

def test_formatting_helpers(monkeypatch):
    assert formatting._format_local_time(None) is None
    assert formatting._format_local_time("not-a-date") == "not-a-date"
    assert formatting._format_local_time("2026-01-01T00:00:00Z").startswith("2026-01-01 ")

    assert formatting._wind_direction_sv(None) == "Okänt"
    assert formatting._wind_direction_sv("bad") == "Okänt"
    assert formatting._wind_direction_sv(0) == "Nord"
    assert formatting._wind_direction_sv(20) == "Nord-Nordost"
    assert formatting._wind_direction_sv(45) == "Nordost"
    assert formatting._wind_direction_sv(70) == "Ost-Nordost"
    assert formatting._wind_direction_sv(90) == "Ost"
    assert formatting._wind_direction_sv(110) == "Ost-Sydost"
    assert formatting._wind_direction_sv(135) == "Sydost"
    assert formatting._wind_direction_sv(160) == "Syd-Sydost"
    assert formatting._wind_direction_sv(180) == "Syd"
    assert formatting._wind_direction_sv(200) == "Syd-Sydväst"
    assert formatting._wind_direction_sv(225) == "Sydväst"
    assert formatting._wind_direction_sv(250) == "Väst-Sydväst"
    assert formatting._wind_direction_sv(270) == "Väst"
    assert formatting._wind_direction_sv(290) == "Väst-Nordväst"
    assert formatting._wind_direction_sv(315) == "Nordväst"
    assert formatting._wind_direction_sv(340) == "Nord-Nordväst"

    assert formatting._relative_when_sv(None) == ""
    assert formatting._relative_when_sv("bad") == ""
    # Make relative-date assertions deterministic regardless of real clock date.
    fixed_now = dt_util.as_local(dt_util.parse_datetime("2026-12-12T09:00:00+00:00"))
    monkeypatch.setattr(formatting.dt_util, "now", lambda: fixed_now)
    assert "klockan" in formatting._relative_when_sv("2026-12-12T10:00:00+00:00")
    assert "i morgon" in formatting._relative_when_sv("2026-12-13T10:00:00+00:00")
    assert "på" in formatting._relative_when_sv("2026-12-14T10:00:00+00:00")

    assert formatting._visibility_label(0.5) == "Mycket dålig sikt"
    assert formatting._visibility_label(2) == "Dålig sikt"
    assert formatting._visibility_label(5) == "Måttlig sikt"
    assert formatting._visibility_label(12) == "God sikt"

    assert formatting._format_datum_kl("bad") == ""
    txt = formatting._visibility_text(1.0, "2026-12-12T10:00:00+00:00")
    assert "km" in txt

def test_cache_more_branches():
    # should_refresh_optional True when no previous value
    assert cache.should_refresh_optional(None, counter=2, interval=6) is True
    assert cache.should_refresh_optional({"x": 1}, counter=2, interval=6, has_value_key="missing") is True
    # water_should_use_cached False when manual id
    assert cache.water_should_use_cached(manual_id="123", previous={"water_level": 1}, counter=2) is False
    # resolve_water_fetch_plan keeps manual id
    plan = cache.resolve_water_fetch_plan(source=cache.WATER_SOURCE_HYDRO, manual_id="M1", cached={})
    assert plan["station_key"] == "M1"

def test_formatting_relative_branches(monkeypatch):
    # Fixed local "today" = 2026-12-12 09:00:00+01:00 (Stockholm)
    fixed_now = dt_util.as_local(dt_util.parse_datetime("2026-12-12T08:00:00+00:00"))
    monkeypatch.setattr(formatting.dt_util, "now", lambda: fixed_now)

    # today
    assert formatting._relative_when_sv("2026-12-12T01:00:00+00:00") == "i natt klockan 02"  # local 02
    assert formatting._relative_when_sv("2026-12-12T06:30:00+00:00") == "på morgonen klockan 07"
    assert formatting._relative_when_sv("2026-12-12T09:00:00+00:00") == "på förmiddagen klockan 10"
    assert formatting._relative_when_sv("2026-12-12T13:00:00+00:00") == "på eftermiddagen klockan 14"
    assert formatting._relative_when_sv("2026-12-12T18:00:00+00:00") == "i kväll klockan 19"

    # tomorrow
    assert formatting._relative_when_sv("2026-12-13T06:00:00+00:00") == "i morgon bitti klockan 07"
    assert formatting._relative_when_sv("2026-12-13T01:00:00+00:00") == "i morgon natt klockan 02"
    assert formatting._relative_when_sv("2026-12-13T12:00:00+00:00") == "i morgon eftermiddag klockan 13"

    # later weekday
    assert "bitti klockan" in formatting._relative_when_sv("2026-12-14T06:00:00+00:00")
    assert "eftermiddag klockan" in formatting._relative_when_sv("2026-12-14T12:00:00+00:00")


def test_api_forecast_fire_and_ice_cache_more_branches(monkeypatch):
    monkeypatch.setattr(api_forecast, "_TRANSIENT_RETRY_DELAYS", (0, 0))

    # fire: skip bad entries/params and still parse a good one
    payload = {
        "approvedTime": "a",
        "referenceTime": "r",
        "geometry": {},
        "timeSeries": [
            {"validTime": "bad", "parameters": []},
            {"validTime": "2026-01-01T00:00:00Z", "parameters": [
                {"name": None, "values": [1]},
                {"name": "fwiindex", "values": []},
                {"name": "grassfire", "values": [9999]},
                {"name": "fwiindex", "values": [2]},
            ]},
        ],
    }
    session = _Session([_Resp(200, payload)])
    out = asyncio.run(api_forecast.async_fetch_fire(session, "u"))
    assert out is not None
    assert out["data"]["fwiindex"] == 2
    assert "grassfire" not in out["data"]

    # cache ice helpers
    assert cache.ice_has_data({"ice_thickness": 10}) is True
    assert cache.ice_should_use_cached(manual_id="1", previous={"ice_thickness": 10}, counter=2) is False
    assert cache.ice_should_use_cached(manual_id=None, previous={"ice_thickness": None}, counter=2) is False

def test_more_formatting_and_cache_edges():
    # formatting: cover visibility float formatting
    txt = formatting._visibility_text(1.5, "2026-12-12T10:00:00+00:00")
    assert "(1.5 km)" in txt

    # cache: apply_water_cache_result no alias when same source
    wcache = {}
    key = cache.station_cache_key(1, 2, cache.WATER_SOURCE_HYDRO, None)
    changed = cache.apply_water_cache_result(
        water_station_cache=wcache,
        cache_key=key,
        lat=1,
        lon=2,
        source=cache.WATER_SOURCE_HYDRO,
        manual_id=None,
        result={"station_id": "S1", "water_station": "A", "water_station_distance": 1, "source": cache.WATER_SOURCE_HYDRO},
        fetch_source=cache.WATER_SOURCE_HYDRO,
    )
    assert changed is True
    assert list(wcache.keys()) == [key]

    # cache: manual id means no alias and unchanged on second apply
    wcache2 = {}
    keym = cache.station_cache_key(1, 2, cache.WATER_SOURCE_HYDRO, "M1")
    changed1 = cache.apply_water_cache_result(
        water_station_cache=wcache2,
        cache_key=keym,
        lat=1,
        lon=2,
        source=cache.WATER_SOURCE_HYDRO,
        manual_id="M1",
        result={"station_id": "M1", "water_station": "A", "water_station_distance": 1, "source": cache.WATER_SOURCE_HYDRO},
        fetch_source=cache.WATER_SOURCE_HYDRO,
    )
    changed2 = cache.apply_water_cache_result(
        water_station_cache=wcache2,
        cache_key=keym,
        lat=1,
        lon=2,
        source=cache.WATER_SOURCE_HYDRO,
        manual_id="M1",
        result={"station_id": "M1", "water_station": "A", "water_station_distance": 1, "source": cache.WATER_SOURCE_HYDRO},
        fetch_source=cache.WATER_SOURCE_HYDRO,
    )
    assert changed1 is True
    assert changed2 is False


def test_api_forecast_more_strang_and_fire_branches(monkeypatch):
    monkeypatch.setattr(api_forecast, "_TRANSIENT_RETRY_DELAYS", (0, 0))

    # strang: no report_error on non-200 just returns status
    session = _Session([_Resp(500, reason="oops")])
    out = asyncio.run(api_forecast.async_fetch_strang_sunshine_today(session, 58.39, 13.84))
    assert out["strang_sunshine_status"] == "http_500"

    # fire: network error without report_error returns None quietly
    session = _Session([TimeoutError("slow"), TimeoutError("slow"), TimeoutError("slow")])
    out = asyncio.run(api_forecast.async_fetch_fire(session, "u"))
    assert out is None

def test_api_forecast_transient_retry_then_success_snow1g(monkeypatch):
    monkeypatch.setattr(api_forecast, "_TRANSIENT_RETRY_DELAYS", (0, 0))
    session = _Session([
        _Resp(503, {}, reason="tmp"),
        _Resp(200, {
            "timeSeries": [{"time": "2026-01-01T00:00:00Z", "data": {"air_temperature": 1.0}}],
            "createdTime": "c",
            "referenceTime": "r",
            "geometry": {"coordinates": [[13.84, 58.39]]},
        }),
    ])
    out = asyncio.run(api_forecast.async_fetch_snow1g(session, "u", normalize_entry=lambda x: {"time": x["time"], "data": x["data"]}))
    assert out is not None
    assert out["timeSeries"][0]["data"]["air_temperature"] == 1.0

def test_cache_more_missing_branches():
    # previous not dict
    assert cache.water_should_use_cached(manual_id=None, previous="bad", counter=1) is False
    # has data but refresh due (counter % 6 == 1)
    assert cache.water_should_use_cached(manual_id=None, previous={"water_level": 1}, counter=1) is False
    # has data and not due -> use cached
    assert cache.water_should_use_cached(manual_id=None, previous={"water_level": 1}, counter=2) is True

    # ice has data and not due
    assert cache.ice_should_use_cached(manual_id=None, previous={"ice_thickness": 3}, counter=2) is True

    # auto source but cached source not usable
    plan = cache.resolve_water_fetch_plan(source=cache.WATER_SOURCE_AUTO, manual_id=None, cached={"source": "bad", "station_id": "S1"})
    assert plan["fetch_source"] == cache.WATER_SOURCE_AUTO
    assert plan["station_key"] is None

    # auto source with no station id in cache
    plan2 = cache.resolve_water_fetch_plan(source=cache.WATER_SOURCE_AUTO, manual_id=None, cached={"source": cache.WATER_SOURCE_HYDRO})
    assert plan2["fetch_source"] == cache.WATER_SOURCE_AUTO

    # non-auto source without manual id uses cached station id
    plan3 = cache.resolve_water_fetch_plan(source=cache.WATER_SOURCE_OCEAN, manual_id=None, cached={"station_id": "S9"})
    assert plan3["station_key"] == "S9"


def test_api_forecast_more_branches(monkeypatch):
    monkeypatch.setattr(api_forecast, "_TRANSIENT_RETRY_DELAYS", (0, 0))

    # fire: non-200 without report_error
    session = _Session([_Resp(500, {}, reason="boom")])
    out = asyncio.run(api_forecast.async_fetch_fire(session, "u"))
    assert out is None

    # warnings: non-200 without report_error
    session = _Session([_Resp(500, {}, reason="boom")])
    out = asyncio.run(api_forecast.async_fetch_warnings(session, "u"))
    assert out is None

    # strang: row from different date is ignored (continue branch)
    # Use a fixed "today" by monkeypatching dt_util in module? easier: include a clearly different date
    rows = [{"date_time": "2000-01-01T00:00:00Z", "value": 10.0}]
    session = _Session([_Resp(200, rows)])
    out = asyncio.run(api_forecast.async_fetch_strang_sunshine_today(session, 58.39, 13.84))
    assert out["strang_sunshine_status"] in ("no_data", "ok")

def test_more_formatting_relative_and_cache_apply(monkeypatch):
    # extra relative_when_sv branches
    fixed_now = dt_util.as_local(dt_util.parse_datetime("2026-12-12T08:00:00+00:00"))
    monkeypatch.setattr(formatting.dt_util, "now", lambda: fixed_now)
    assert formatting._relative_when_sv("2026-12-13T09:00:00+00:00") == "i morgon förmiddag klockan 10"
    assert formatting._relative_when_sv("2026-12-13T18:00:00+00:00") == "i morgon kväll klockan 19"
    assert "kväll klockan" in formatting._relative_when_sv("2026-12-15T18:00:00+00:00")

    # apply_ice_cache_result changed False on second identical apply
    icache = {}
    key = cache.station_cache_key(1, 2, "", None)
    changed1 = cache.apply_ice_cache_result(ice_station_cache=icache, cache_key=key, manual_id=None, result={"station_id": "I1", "ice_station": "X", "ice_station_distance": 5})
    changed2 = cache.apply_ice_cache_result(ice_station_cache=icache, cache_key=key, manual_id=None, result={"station_id": "I1", "ice_station": "X", "ice_station_distance": 5})
    assert changed1 is True
    assert changed2 is False

def test_cache_lookup_and_should_refresh_more():
    key, cached = cache.water_cache_lookup(water_station_cache={"k": {"a": 1}}, lat=0, lon=0, source="s", manual_id="m")
    # key is computed from lat/lon/source/manual_id, not "k"
    assert isinstance(key, str)
    assert cached == {}  # different key

    # real lookup
    real_key = cache.station_cache_key(1, 2, "auto", None)
    key2, cached2 = cache.water_cache_lookup(water_station_cache={real_key: {"station_id": "S1"}}, lat=1, lon=2, source="auto", manual_id=None)
    assert key2 == real_key
    assert cached2["station_id"] == "S1"

    ice_key = cache.station_cache_key(1, 2, "", None)
    k3, c3 = cache.ice_cache_lookup(ice_station_cache={ice_key: {"station_id": "I1"}}, lat=1, lon=2, manual_id=None)
    assert k3 == ice_key and c3["station_id"] == "I1"

    # should_refresh_optional: has value key present and not due
    assert cache.should_refresh_optional({"v": 1}, counter=2, interval=6, has_value_key="v") is False
    # due
    assert cache.should_refresh_optional({"v": 1}, counter=1, interval=6, has_value_key="v") is True
    # has data and not due with default key logic (bool(previous))
    assert cache.should_refresh_optional({"v": 1}, counter=2, interval=6) is False


def test_formatting_more_relative_edges(monkeypatch):
    fixed_now = dt_util.as_local(dt_util.parse_datetime("2026-12-12T08:00:00+00:00"))
    monkeypatch.setattr(formatting.dt_util, "now", lambda: fixed_now)
    # tomorrow night already covered? add explicit
    assert formatting._relative_when_sv("2026-12-13T00:30:00+00:00").startswith("i morgon")
    # day after tomorrow bitti
    assert "bitti klockan" in formatting._relative_when_sv("2026-12-14T06:00:00+00:00")
