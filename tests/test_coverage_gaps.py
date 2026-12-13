"""Additional targeted tests to raise coverage on core modules."""
from __future__ import annotations

import asyncio
import datetime as dt
from types import SimpleNamespace

import pytest
from homeassistant.util import dt as dt_util

import custom_components.smhi_local as smhi_init
from custom_components.smhi_local import api_observations as obs
from custom_components.smhi_local.const import (
    DOMAIN,
    FIRE_SENSOR_TYPES,
    META_SENSOR_TYPES,
    SENSOR_TYPES,
    WARNING_SENSOR_TYPES,
)
from custom_components.smhi_local.coordinator import (
    _is_night,
    _sunshine_hours_today,
    _symbol_to_condition,
)
from custom_components.smhi_local.derived_forecast import (
    _cloud_altitude_from_series,
    _cloud_type,
    _interval_hours,
    _normalize_entry,
    _precip_event_value,
    _precip_period_text,
    _snow_share_text,
    _sunshine_factor,
    _valid_cloud_altitude,
    compute_current,
    compute_derived,
    compute_sunshine_hours_today,
    nearest_entry,
    round_location,
)
from custom_components.smhi_local.formatting import _format_local_time as format_local_time
from custom_components.smhi_local.formatting import _relative_when_sv as relative_when_sv
from custom_components.smhi_local.formatting import _visibility_text as visibility_text
from custom_components.smhi_local.sensor import (
    SmhiDerivedSensor,
    SmhiFieldSensor,
    SmhiFireSensor,
    SmhiMetaSensor,
    SmhiWarningSensor,
    _device_info,
)
from custom_components.smhi_local.weather import SmhiWeatherEntity, _f, _forecast_interval_hours, _i

UTC = dt.UTC


def _iso(offset_minutes=0):
    return (dt_util.utcnow() + dt.timedelta(minutes=offset_minutes)).isoformat()


class _Resp:
    def __init__(self, status=200, payload=None, *, raise_json=False):
        self.status = status
        self._payload = payload
        self._raise_json = raise_json

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def json(self):
        if self._raise_json:
            raise ValueError("bad")
        return self._payload


class _Session:
    def __init__(self, responses):
        self._responses = list(responses)

    def get(self, url, timeout=None):
        if not self._responses:
            raise AssertionError(f"unexpected url {url}")
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


# -----------------
# __init__.py
# -----------------

class AsyncMockRecorder:
    def __init__(self, result=True):
        self.calls = []
        self.result = result

    async def __call__(self, *args):
        self.calls.append(args)
        return self.result


class _FakeBusEntry:
    def __init__(self):
        self.unload_callbacks = []
        self.update_callbacks = []
        self.data = {"name": "Home", "latitude": 1.0, "longitude": 2.0}
        self.options = {}
        self.entry_id = "e1"
        self.runtime_data = None

    def async_on_unload(self, cb):
        self.unload_callbacks.append(cb)

    def add_update_listener(self, cb):
        self.update_callbacks.append(cb)
        return lambda: None


def test_async_setup_entry_success(monkeypatch):
    entry = _FakeBusEntry()
    hass = SimpleNamespace(
        config_entries=SimpleNamespace(async_forward_entry_setups=AsyncMockRecorder()),
    )

    class _Coord:
        def __init__(self, hass, entry, session):
            self.hass = hass
            self.entry = entry
            self.session = session
            self.loaded = False
            self.refreshed = False

        async def async_load_cache(self):
            self.loaded = True

        async def async_config_entry_first_refresh(self):
            self.refreshed = True

    monkeypatch.setattr(smhi_init, "async_get_clientsession", lambda hass: "session")
    monkeypatch.setattr(smhi_init, "SmhiLocalCoordinator", _Coord)

    ok = asyncio.run(smhi_init.async_setup_entry(hass, entry))
    assert ok is True
    assert isinstance(entry.runtime_data, _Coord)
    assert entry.runtime_data.loaded is True
    assert entry.runtime_data.refreshed is True
    assert hass.config_entries.async_forward_entry_setups.calls == [(entry, smhi_init.PLATFORMS)]
    assert len(entry.update_callbacks) == 1


def test_async_setup_entry_failure_raises_config_entry_not_ready(monkeypatch):
    from homeassistant.exceptions import ConfigEntryNotReady

    entry = _FakeBusEntry()
    hass = SimpleNamespace(config_entries=SimpleNamespace(async_forward_entry_setups=AsyncMockRecorder()))

    class _Coord:
        def __init__(self, hass, entry, session):
            pass

        async def async_load_cache(self):
            return None

        async def async_config_entry_first_refresh(self):
            raise RuntimeError("boom")

    monkeypatch.setattr(smhi_init, "async_get_clientsession", lambda hass: "session")
    monkeypatch.setattr(smhi_init, "SmhiLocalCoordinator", _Coord)

    with pytest.raises(ConfigEntryNotReady):
        asyncio.run(smhi_init.async_setup_entry(hass, entry))


def test_async_unload_entry_and_update_listener():
    entry = _FakeBusEntry()
    hass = SimpleNamespace(
        config_entries=SimpleNamespace(
            async_unload_platforms=AsyncMockRecorder(result=True),
            async_reload=AsyncMockRecorder(result=None),
        )
    )
    assert asyncio.run(smhi_init.async_unload_entry(hass, entry)) is True
    assert hass.config_entries.async_unload_platforms.calls == [(entry, smhi_init.PLATFORMS)]

    asyncio.run(smhi_init._async_update_listener(hass, entry))
    assert hass.config_entries.async_reload.calls == [(entry.entry_id,)]


# -----------------
# weather.py
# -----------------

def test_weather_properties_and_helpers():
    coord = SimpleNamespace(
        latitude=58.39,
        longitude=13.84,
        data_is_stale=False,
        last_update_success=True,
        source_data={"timeSeries": [{"time": _iso(-30), "data": {"air_temperature": 1}}]},
        status_bundle=lambda: {
            "data_status": "Aktuell",
            "data_status_last_success": "2026-01-01T00:00:00Z",
            "data_status_fetched_at": "now",
        },
        current_bundle=lambda: {
            "condition": "sunny",
            "air_temperature": 3.2,
            "air_pressure_at_mean_sea_level": 1012.0,
            "relative_humidity": 88,
            "wind_speed": 4.0,
            "wind_from_direction": 180,
            "visibility_in_air": 10000,
            "wind_speed_of_gust": 7.0,
            "symbol_code": 2,
            "time": _iso(0),
            "fetched_at": "now",
            "latitude": 58.39,
            "longitude": 13.84,
        },
    )
    ent = SmhiWeatherEntity(coord, SimpleNamespace(entry_id="abc"), "SMHI")
    assert ent.available is True
    assert ent.condition == "sunny"
    assert ent.native_temperature == 3.2
    assert ent.native_pressure == 1012.0
    assert ent.humidity == 88
    assert ent.native_wind_speed == 4.0
    assert ent.wind_bearing == 180
    assert ent.native_visibility == 10000
    assert ent.native_wind_gust_speed == 7.0
    attrs = ent.extra_state_attributes
    # extra_state_attributes exposes selected status/meta fields.
    assert attrs["data_status"] == "Aktuell"
    assert attrs["last_success_at"] == "2026-01-01T00:00:00Z"
    assert attrs["fetched_at"] == "now"
    assert attrs["cache_ttl_minutes"] == 360

    # _f/_i helpers
    assert _f("1.5") == 1.5
    assert _f("bad") is None
    assert _i("2") == 2
    assert _i("bad") is None

    # forecast interval hours fallback branches
    now = dt_util.utcnow()
    points = [(now, {}), (now + dt.timedelta(hours=2), {}), (now + dt.timedelta(hours=5), {})]
    assert _forecast_interval_hours(points, 0) == 2.0
    assert _forecast_interval_hours(points, 2) == 3.0  # uses prev
    # bad delta fallback to 1.0
    points2 = [(now, {}), (now + dt.timedelta(hours=20), {})]
    assert _forecast_interval_hours(points2, 0) == 1.0


def test_weather_recent_series_filters_invalid_points():
    coord = SimpleNamespace(
        latitude=58.39,
        longitude=13.84,
        source_data={
            "timeSeries": [
                None,
                {"time": "bad", "data": {}},
                {"data": {"air_temperature": 1}},
                {"time": _iso(-10), "data": {"air_temperature": 2, "symbol_code": 3}},
            ]
        },
    )
    ent = SmhiWeatherEntity(coord, SimpleNamespace(entry_id="abc"), "SMHI")
    pts = ent._recent_series_points(coord.source_data["timeSeries"])
    assert len(pts) == 1
    assert pts[0][1]["data"]["air_temperature"] == 2



# -----------------
# derived_forecast.py
# -----------------

def test_derived_forecast_basic_helpers():
    assert _valid_cloud_altitude(100) == 100.0
    assert _valid_cloud_altitude(9999) is None
    assert _valid_cloud_altitude(-1) is None
    assert _valid_cloud_altitude("bad") is None

    # _normalize_entry snow1g format
    e = _normalize_entry({"time": _iso(0), "data": {"air_temperature": 1.2, "symbol_code": "3", "cloud_base_altitude": 9999}})
    assert e["time"]
    assert e["data"]["air_temperature"] == 1.2
    assert e["data"]["symbol_code"] == 3
    assert "cloud_base_altitude" not in e["data"]

    # pmp3g format
    e2 = _normalize_entry({"validTime": _iso(0), "parameters": [{"name": "t", "values": [2.5]}, {"name": "Wsymb2", "values": [4]}]})
    assert e2["data"]["air_temperature"] == 2.5
    assert e2["data"]["symbol_code"] == 4
    assert _normalize_entry({"parameters": []}) is None

    # interval hours clamp
    now = dt_util.utcnow()
    points = [(now, {}), (now + dt.timedelta(hours=2), {})]
    assert _interval_hours(points, 0, now) == 2.0
    assert _interval_hours([(now, {})], 0, now) == 1.0

    # snow share / precip event
    assert _snow_share_text({"precipitation_category": 1, "air_temperature": 3}) == "Ej tillämpligt"
    assert _snow_share_text({"precipitation_category": 2, "air_temperature": 0, "precipitation_frozen_part": 100}) == "Allt snö"
    assert _snow_share_text({"precipitation_category": 6, "air_temperature": 0, "precipitation_frozen_part": 0}) == "Ej tillämpligt"
    assert _snow_share_text({"precipitation_category": 7, "air_temperature": 0, "precipitation_frozen_part": 40}) == "40% snö"
    assert _precip_event_value({"precipitation_amount_mean": 0.2, "probability_of_precipitation": 80}) == 0.2
    assert _precip_event_value({"precipitation_amount_mean": 0.2, "probability_of_precipitation": 10}) is None


def test_derived_forecast_cloud_and_period_text():
    now = dt_util.utcnow()
    # sunshine factor
    assert _sunshine_factor({"symbol_code": 1}) == 1.0
    assert _sunshine_factor({"symbol_code": 7, "cloud_area_fraction": 2}) <= 0.05
    f = _sunshine_factor({"low_type_cloud_area_fraction": 8, "medium_type_cloud_area_fraction": 0, "high_type_cloud_area_fraction": 0, "symbol_code": 3})
    assert 0.0 <= f <= 0.1

    # cloud type
    assert _cloud_type({"low_type_cloud_area_fraction": 0, "medium_type_cloud_area_fraction": 0, "high_type_cloud_area_fraction": 0}) == "Klar himmel"
    assert "Cumulonimbus" in _cloud_type({"low_type_cloud_area_fraction": 8, "cloud_base_altitude": 1000, "cloud_top_altitude": 7000, "thunderstorm_probability": 50})
    assert "Cirrus" in _cloud_type({"high_type_cloud_area_fraction": 6, "cloud_base_altitude": 8000, "cloud_top_altitude": 8200})

    # nearest altitude from series within window
    series = [
        {"time": _iso(0), "data": {"cloud_base_altitude": 9999}},
        {"time": _iso(20), "data": {"cloud_base_altitude": 1200}},
        {"time": _iso(300), "data": {"cloud_base_altitude": 500}},
    ]
    assert _cloud_altitude_from_series(series, "cloud_base_altitude", now.timestamp(), window_seconds=3600) == 1200.0

    # precip period text ongoing
    s2 = [
        {"time": _iso(-60), "data": {"precipitation_amount_mean": 0.5, "probability_of_precipitation": 90}},
        {"time": _iso(0), "data": {"precipitation_amount_mean": 0.5, "probability_of_precipitation": 90}},
        {"time": _iso(60), "data": {"precipitation_amount_mean": 0.0, "probability_of_precipitation": 0}},
    ]
    txt = _precip_period_text(s2, now.timestamp())
    assert txt != "Ingen nederbörd"
    assert "-" in txt


def test_compute_current_and_derived_smoke():
    now = dt_util.utcnow()
    # Nearest point is closest to now and contains cloud altitudes.
    series = [
        {"time": (now - dt.timedelta(hours=2)).isoformat(), "data": {"air_temperature": 1.0, "symbol_code": 4, "cloud_area_fraction": 4, "wind_from_direction": 90}},
        {"time": (now + dt.timedelta(minutes=10)).isoformat(), "data": {"air_temperature": 2.0, "symbol_code": 18, "precipitation_amount_mean": 0.5, "probability_of_precipitation": 100, "visibility_in_air": 2.0, "thunderstorm_probability": 30, "cloud_area_fraction": 8, "wind_from_direction": 180, "cloud_base_altitude": 900, "cloud_top_altitude": 3000}},
        {"time": (now + dt.timedelta(hours=2)).isoformat(), "data": {"air_temperature": 1.0, "symbol_code": 4, "cloud_area_fraction": 2, "wind_from_direction": 200}},
    ]
    nearest = nearest_entry(series, now.timestamp())
    assert nearest == series[1]
    nearest_ts = dt_util.parse_datetime(nearest["time"]).timestamp()
    bundle, base, top = compute_current(
        series,
        nearest,
        hass=object(),
        now_ts=nearest_ts,
        last_cloud_base=None,
        last_cloud_top=None,
        is_night_func=lambda dt, hass: False,
        condition_sv={"cloudy": "Molnigt", "rainy": "Regnigt", "partlycloudy": "Delvis molnigt"},
        wind_direction_sv=lambda deg: "N",
    )
    assert bundle["condition"] in {"cloudy", "rainy", "partlycloudy"}
    assert "cloud_type" in bundle
    # Altitudes come from the nearest point's own data.
    assert base == 900.0
    assert top == 3000.0

    derived = compute_derived(
        series,
        hass=object(),
        strang_hours=None,
        strang_last_hour_end=None,
        sunshine_hours_today_func=lambda *a, **k: {"sunshine_hours_today": 1.0, "sunshine_source": "smhi_cloud_estimate"},
        now_ts=nearest_ts,
        bad_visibility_km=10.0,
        format_local_time=format_local_time,
        visibility_text=visibility_text,
        relative_when_sv=relative_when_sv,
    )
    assert derived["precip_next_12h"] >= 0.0
    # Visibility 2.0 km (< 10 km) in nearby series should be reported.
    assert derived["next_bad_visibility_km"] == 2.0
    assert isinstance(derived["next_bad_visibility_time"], str)
    assert "thunder_risk_text" in derived
    assert round_location(58.39123, 13.84567) == (58.3912, 13.8457)


def test_compute_sunshine_hours_today_cloud_estimate():
    now = dt_util.now().replace(hour=12, minute=0, second=0, microsecond=0)
    series = [
        {"time": now.isoformat(), "data": {"symbol_code": 1, "cloud_area_fraction": 0}},
        {"time": (now + dt.timedelta(hours=1)).isoformat(), "data": {"symbol_code": 6, "cloud_area_fraction": 8}},
    ]
    out = compute_sunshine_hours_today(series, hass=object(), strang_hours=None, strang_last_hour_end=None, is_night_func=lambda dt, hass: False)
    assert out["sunshine_source"] == "smhi_cloud_estimate"
    assert out["sunshine_hours_today"] >= 0.0

    out2 = compute_sunshine_hours_today(series, hass=object(), strang_hours=2.0, strang_last_hour_end=(now - dt.timedelta(minutes=30)).isoformat(), is_night_func=lambda dt, hass: False)
    assert out2["sunshine_source"] == "smhi_strang_plus_forecast"
    assert out2["sunshine_observed_hours"] == 2.0


def test_compute_sunshine_hours_today_without_strang_boundary(monkeypatch):
    fixed = dt.datetime(2026, 6, 20, 12, 0, tzinfo=dt.UTC)
    monkeypatch.setattr(dt_util, "now", lambda: fixed)
    monkeypatch.setattr(dt_util, "utcnow", lambda: fixed)
    series = [
        {"time": fixed.isoformat(), "data": {"symbol_code": 1, "cloud_area_fraction": 0}},
        {
            "time": (fixed + dt.timedelta(hours=1)).isoformat(),
            "data": {"symbol_code": 1, "cloud_area_fraction": 0},
        },
    ]
    # strang_hours is present but no usable boundary -> fall back to "now".
    out = compute_sunshine_hours_today(
        series,
        hass=object(),
        strang_hours=2.0,
        strang_last_hour_end=None,
        is_night_func=lambda dt, hass: False,
    )
    assert out["sunshine_source"] == "smhi_strang_plus_forecast"
    assert out["sunshine_observed_hours"] == 2.0
    assert out["sunshine_forecast_remaining_hours"] is not None


# -----------------
# sensor.py / coordinator helpers
# -----------------

def test_sensor_device_info_and_basic_entities():
    entry = SimpleNamespace(entry_id="eid", data={"latitude": 58.39, "longitude": 13.84, "location_name": "Skövde"})
    info = _device_info(entry, "SMHI")
    # _device_info uses the provided device_name as-is.
    assert info["name"] == "SMHI"
    assert (DOMAIN, "eid") in info["identifiers"]

    coord = SimpleNamespace(
        data_is_stale=False,
        last_update_success=True,
        data={},
        meta_bundle=lambda: {"reference_time": "2026-01-01T00:00:00Z", "fetched_at": "2026-01-01T00:05:00Z"},
        derived_bundle=lambda: {"sunshine_hours_today": 3.2},
        fire_bundle=lambda: {"fwiindex": 2, "fwiindex_risk": "Låg"},
        warnings_bundle=lambda: {"warnings_count": 0, "warnings": []},
        current_bundle=lambda: {"air_temperature": 1.2},
    )

    meta_desc = META_SENSOR_TYPES[0]
    coord_meta = dict(coord.meta_bundle())
    coord_meta.setdefault("reference_time", "2026-01-01T00:00:00Z")
    coord_meta.setdefault("forecast_reference_time", "2026-01-01T00:00:00Z")
    coord_meta.setdefault("fetched_at", "2026-01-01T00:05:00Z")
    coord_meta.setdefault(meta_desc["key"], "2026-01-01T00:00:00Z")
    coord.meta_bundle = lambda coord_meta=coord_meta: coord_meta
    meta = SmhiMetaSensor(coord, entry, "SMHI", meta_desc)
    assert meta.native_value == coord_meta[meta_desc["key"]]
    attrs = meta.extra_state_attributes
    # Only forecast_reference/created include fetched_at in attrs.
    if attrs is not None and "fetched_at" in attrs:
        assert attrs["fetched_at"] == "2026-01-01T00:05:00Z"

    derived_desc = next(d for d in [{"key":"sunshine_hours_today","name":"Soltimmar idag","icon":"mdi:white-balance-sunny","unit":"h","state_class":"measurement","device_class":None,"enabled_default":True}])
    derived = SmhiDerivedSensor(coord, entry, "SMHI", derived_desc)
    assert derived.native_value == 3.2
    assert derived.state_class is not None

    fire_desc = next(d for d in FIRE_SENSOR_TYPES if d["key"] == "fwiindex")
    coord_fire = dict(coord.fire_bundle())
    coord_fire.setdefault("fwiindex", 2)
    coord.fire_bundle = lambda coord_fire=coord_fire: coord_fire
    fire = SmhiFireSensor(coord, entry, "SMHI", fire_desc)
    assert fire.native_value == 2

    warn_desc = next(d for d in WARNING_SENSOR_TYPES if d["key"] == "warnings_count")
    coord_warn = dict(coord.warnings_bundle())
    coord_warn.setdefault("warnings_count", 0)
    coord_warn.setdefault("warnings_list", [])
    coord.warnings_bundle = lambda coord_warn=coord_warn: coord_warn
    warn = SmhiWarningSensor(coord, entry, "SMHI", warn_desc)
    assert warn.native_value == 0

    summary_desc = next(d for d in WARNING_SENSOR_TYPES if d["key"] == "warnings_summary")
    coord_warn.setdefault("warnings_summary", "Inga varningar")
    warn_summary = SmhiWarningSensor(coord, entry, "SMHI", summary_desc)
    assert warn_summary.native_value == "Inga varningar"
    assert warn_summary.extra_state_attributes["warnings"] == []

    field_desc = next((d for d in SENSOR_TYPES if d["key"] == "air_temperature"), SENSOR_TYPES[0])
    field = SmhiFieldSensor(coord, entry, "SMHI", field_desc)
    assert field.native_value == 1.2
    # SmhiFieldSensor only adds extra attrs for wind direction/cloud altitude keys.
    assert field.extra_state_attributes == {}


def test_coordinator_wrappers_basic():
    assert _symbol_to_condition(1, night=False) == "sunny"
    assert _symbol_to_condition(1, night=True) == "clear-night"
    # night wrapper fallback path (no hass sun)
    now = dt_util.utcnow()
    assert isinstance(_is_night(now, hass=object(), latitude=58.39, longitude=13.84), bool)
    # sunshine wrapper delegates
    series = [{"time": dt_util.now().isoformat(), "data": {"symbol_code": 1, "cloud_area_fraction": 0}}]
    out = _sunshine_hours_today(series, hass=object(), strang_hours=None, strang_last_hour_end=None, latitude=58.39, longitude=13.84)
    assert "sunshine_hours_today" in out

# -----------------
# api_observations.py
# -----------------

def test_obs_nearest_station_excludes_inactive_then_fallback(monkeypatch):
    payload = {
        "station": [
            {"key": "inactive", "name": "I", "latitude": 58.39, "longitude": 13.84, "active": False},
        ]
    }
    session = _Session([_Resp(200, payload)])
    # prefer_live True but only archive available on inactive; should still return nearest inactive as fallback
    monkeypatch.setattr(obs, "_obs_station_periods", lambda *a, **k: asyncio.sleep(0, result=[]))
    chosen = asyncio.run(obs._obs_nearest_station(session, "https://hydro", 3, 58.39, 13.84, prefer_live=True))
    assert chosen["key"] == "inactive"
    assert chosen["_periods_hint"] == "nearest"


def test_obs_latest_value_bad_json_and_bad_rows():
    session = _Session([
        _Resp(200, {"period": [{"key": "latest-day"}]}),
        _Resp(200, {"value": [None, {"value": None}, {"value": "x", "date": "y"}]}),
    ])
    assert asyncio.run(obs._obs_latest_value(session, "https://hydro", 3, "1")) == (None, None)

    # json parse error
    session2 = _Session([_Resp(200, None, raise_json=True)])
    assert asyncio.run(obs._obs_latest_value(session2, "https://hydro", 3, "1")) == (None, None)


async def _no_sleep(*args, **kwargs):
    return None


def test_resolve_station_identity_uses_fallback_parameter(monkeypatch):
    calls = []

    async def fake_nearest(session, base, parameter, lat, lon, manual_id, *, prefer_live=True):
        calls.append(parameter)
        if parameter == 3:
            return None
        return {"key": "77", "name": "Fallback", "_distance_km": 1.2}

    monkeypatch.setattr(obs, "_obs_nearest_station", fake_nearest)
    key, name, dist = asyncio.run(
        obs._resolve_station_identity(
            _Session([]), "https://hydro", 3, 58.0, 13.0, None, fallback_parameters=(5,)
        )
    )
    assert calls == [3, 5]
    assert (key, name, dist) == ("77", "Fallback", 1.2)


def test_async_fetch_water_auto_chooses_ocean_and_hydro_fallback(monkeypatch):
    async def fake_nearest(session, base, parameter, lat, lon, manual_id, *, prefer_live=True):
        if base == obs.HYDRO_BASE:
            return {"key": "h1", "name": "Hydro", "_distance_km": 99.0}
        return {"key": "o1", "name": "Ocean", "_distance_km": 1.0}

    async def fake_latest(session, base, parameter, station_key, *, allow_archive=False):
        return {
            (obs.OCEAN_BASE, 6): (10.0, None),
            (obs.OCEAN_BASE, 5): (8.0, None),
            (obs.OCEAN_BASE, 1): (2.0, None),
            (obs.HYDRO_BASE, 3): (11.0, None),
            (obs.HYDRO_BASE, 4): (7.0, None),
        }[(base, parameter)]

    monkeypatch.setattr(obs, "_obs_nearest_station", fake_nearest)
    monkeypatch.setattr(obs, "_obs_latest_value", fake_latest)
    result = asyncio.run(obs.async_fetch_water(_Session([]), 58.0, 13.0, "auto", None))
    assert result["source"] == obs.WATER_SOURCE_OCEAN
    assert result["wave_height"] == 2.0

    # hydro closer branch
    async def fake_nearest_hydro(session, base, parameter, lat, lon, manual_id, *, prefer_live=True):
        if base == obs.HYDRO_BASE:
            return {"key": "h1", "name": "Hydro", "_distance_km": 1.0}
        return {"key": "o1", "name": "Ocean", "_distance_km": 9.0}

    monkeypatch.setattr(obs, "_obs_nearest_station", fake_nearest_hydro)
    result2 = asyncio.run(obs.async_fetch_water(_Session([]), 58.0, 13.0, "auto", None))
    assert result2["source"] == obs.WATER_SOURCE_HYDRO


def test_async_fetch_water_ocean_fallback_to_hydro_when_only_hydro_exists(monkeypatch):
    async def fake_nearest(session, base, parameter, lat, lon, manual_id, *, prefer_live=True):
        if base == obs.HYDRO_BASE:
            return {"key": "h1", "name": "Hydro", "_distance_km": 1.0}
        return None

    async def fake_latest(session, base, parameter, station_key, *, allow_archive=False):
        return (1.0, None)

    monkeypatch.setattr(obs, "_obs_nearest_station", fake_nearest)
    monkeypatch.setattr(obs, "_obs_latest_value", fake_latest)
    result = asyncio.run(obs.async_fetch_water(_Session([]), 58.0, 13.0, "auto", None))
    assert result["source"] == obs.WATER_SOURCE_HYDRO


def test_async_fetch_ice_recent_and_old_measurement(monkeypatch):
    now_ms = int(dt_util.utcnow().timestamp() * 1000)
    old_ms = int((dt_util.utcnow() - dt.timedelta(days=200)).timestamp() * 1000)

    async def fake_resolve(*a, **k):
        return "1", "Station", 3.5

    async def fake_latest_recent(*a, **k):
        return 20.0, now_ms

    monkeypatch.setattr(obs, "_resolve_station_identity", fake_resolve)
    monkeypatch.setattr(obs, "_obs_latest_value", fake_latest_recent)
    out = asyncio.run(obs.async_fetch_ice(_Session([]), 1, 2, None))
    assert out["ice_thickness"] == 20.0
    assert "Istjocklek 20 cm" == out["ice_status"]

    async def fake_latest_old(*a, **k):
        return 20.0, old_ms

    monkeypatch.setattr(obs, "_obs_latest_value", fake_latest_old)
    out2 = asyncio.run(obs.async_fetch_ice(_Session([]), 1, 2, None))
    assert "Senaste mätning" in out2["ice_status"]

    async def fake_latest_none(*a, **k):
        return None, old_ms

    monkeypatch.setattr(obs, "_obs_latest_value", fake_latest_none)
    out3 = asyncio.run(obs.async_fetch_ice(_Session([]), 1, 2, None))
    assert out3["ice_status"] == "Ingen aktuell isdata"
