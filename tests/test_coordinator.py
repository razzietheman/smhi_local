"""Coordinator behaviour: caches, bundles, filtering and station handling."""
from __future__ import annotations

import asyncio
import datetime as dt
import logging

from homeassistant.util import dt as dt_util

from custom_components.smhi_local.const import (
    CACHE_MAX_AGE_MINUTES,
    DATA_STATUS_CURRENT,
    DATA_STATUS_NONE,
    DATA_STATUS_STALE,
)
from custom_components.smhi_local.coordinator import (
    SmhiLocalCoordinator,
    _obs_nearest_station,
)

UTC = dt.UTC


def iso(offset_minutes: float = 0) -> str:
    # Build from UTC so adding minutes is absolute and cannot land in a
    # nonexistent local wall-clock time around a DST transition.
    return (dt_util.utcnow() + dt.timedelta(minutes=offset_minutes)).isoformat()


class FakeEntry:
    def __init__(self, options=None, data=None):
        self.entry_id = "test-entry"
        self.options = options or {}
        self.data = data or {"latitude": 58.39, "longitude": 13.84}


class FakeResponse:
    def __init__(self, payload, status=200, reason=""):
        self.payload = payload
        self.status = status
        self.reason = reason

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    async def json(self):
        return self.payload

    async def text(self):
        return ""


class FakeSession:
    def __init__(self, snow=None, fire=None, warnings=None):
        self.snow = snow or FakeResponse(SNOW_PAYLOAD)
        self.fire = fire or FakeResponse(FIRE_PAYLOAD)
        self.warnings = warnings or FakeResponse(WARNINGS_PAYLOAD)
        self.urls = []

    def get(self, url, timeout=None):
        self.urls.append(url)
        if "fwif1g" in url:
            return self.fire
        if "warnings" in url:
            return self.warnings
        return self.snow


class TimeoutSession(FakeSession):
    """Simulates the host losing connectivity to all SMHI endpoints."""

    def get(self, url, timeout=None):
        self.urls.append(url)
        raise TimeoutError()


SNOW_PAYLOAD = {
    "createdTime": iso(-120),
    "referenceTime": iso(-120),
    "geometry": {"type": "Point", "coordinates": [13.84, 58.39]},
    "timeSeries": [
        {
            "time": iso(-60),
            "data": {
                "air_temperature": 2.0,
                "symbol_code": 4,
                "wind_from_direction": 90,
                "cloud_base_altitude": 1000,
            },
        },
        {
            "time": iso(60),
            "data": {
                "air_temperature": 5.0,
                "symbol_code": 1,
                "wind_from_direction": 180,
                "cloud_base_altitude": 1200,
            },
        },
    ],
}

FIRE_PAYLOAD = {
    "approvedTime": iso(-60),
    "timeSeries": [
        {
            "validTime": iso(0),
            "parameters": [
                {"name": "fwiindex", "values": [2]},
                {"name": "grassfire", "values": [1]},
            ],
        }
    ],
}

WARNINGS_PAYLOAD = []


def set_data(coord, data):
    """Replace coordinator data and invalidate its precomputed bundles."""
    coord.data = {key: value for key, value in data.items() if key != "_bundles"}


def make_coordinator(session=None, options=None):
    coord = object.__new__(SmhiLocalCoordinator)
    coord.hass = object()
    coord.entry = FakeEntry(options)
    coord.session = session
    coord.data = None
    coord.last_update_success = True
    coord._last_good = None
    coord._last_cloud_base = None
    coord._last_cloud_top = None
    coord._last_fetch_error_log = {}
    coord._fetch_error_counts = {}
    coord._water_station_cache = {}
    coord._ice_station_cache = {}
    coord._water_poll_counter = 0
    coord._ice_poll_counter = 0

    async def no_save():
        return None

    coord.async_save_cache = no_save
    return coord


def previous_cache():
    return {
        "timeSeries": SNOW_PAYLOAD["timeSeries"],
        "fetched_at": iso(-(CACHE_MAX_AGE_MINUTES + 10)),
        "last_success_at": iso(-(CACHE_MAX_AGE_MINUTES + 10)),
        "fire": {"data": {"fwiindex": 5}},
        "warnings": [{"event": {"sv": "Gammal varning"}}],
        "last_fire_success_at": iso(-(CACHE_MAX_AGE_MINUTES + 10)),
        "last_warnings_success_at": iso(-(CACHE_MAX_AGE_MINUTES + 10)),
    }


def test_update_preserves_failed_layers_from_previous_cache():
    session = FakeSession(
        fire=FakeResponse({}, status=500),
        warnings=FakeResponse([], status=200),
    )
    prev = previous_cache()
    coord = make_coordinator(session)
    coord._last_good = prev

    result = asyncio.run(coord._async_update_data())

    assert result["fire"] == prev["fire"]
    assert result["warnings"] == []
    assert result["last_success_at"] == result["fetched_at"]
    assert result["last_fire_success_at"] == prev["last_fire_success_at"]
    # Bundles are computed exactly once per update.
    assert "_bundles" in result
    assert coord.current_bundle() is result["_bundles"]["current"]


def test_update_keeps_forecast_success_time_when_forecast_fails():
    prev = previous_cache()
    session = FakeSession(
        snow=FakeResponse({}, status=503),
        warnings=FakeResponse({}, status=500),
    )
    coord = make_coordinator(session)
    coord._last_good = prev

    result = asyncio.run(coord._async_update_data())

    assert result["last_success_at"] == prev["last_success_at"]
    assert result["fetched_at"] != prev["fetched_at"]
    assert result["fire"]["data"]["fwiindex"] == 2  # fresh fire data
    assert result["warnings"] == prev["warnings"]  # failed poll → preserved
    assert coord.status_bundle()["data_status"] == DATA_STATUS_STALE


def test_status_bundle_reports_current_stale_and_missing():
    coord = make_coordinator()
    set_data(
        coord,
        {
            "timeSeries": SNOW_PAYLOAD["timeSeries"],
            "last_success_at": iso(-5),
            "fetched_at": iso(0),
        },
    )
    assert coord.status_bundle()["data_status"] == DATA_STATUS_CURRENT
    assert coord.data_is_stale is False

    set_data(
        coord,
        {
            "timeSeries": SNOW_PAYLOAD["timeSeries"],
            "last_success_at": iso(-(CACHE_MAX_AGE_MINUTES + 5)),
            "fetched_at": iso(0),
        },
    )
    assert coord.status_bundle()["data_status"] == DATA_STATUS_STALE
    assert coord.data_is_stale is True

    set_data(coord, {"timeSeries": []})
    assert coord.status_bundle()["data_status"] == DATA_STATUS_NONE


def test_warning_name_filter_is_or_with_geometry():
    inside = {
        "type": "Polygon",
        "coordinates": [[[13, 58], [15, 58], [15, 59], [13, 59], [13, 58]]],
    }
    far = {
        "type": "Polygon",
        "coordinates": [[[20, 60], [21, 60], [21, 61], [20, 61], [20, 60]]],
    }

    def warning(name, geom):
        return {
            "event": {"sv": "Testvarning"},
            "warningAreas": [
                {
                    "areaName": {"sv": name},
                    "area": {"geometry": geom},
                    "warningLevel": {"code": "YELLOW", "sv": "Gul"},
                }
            ],
        }

    warnings = [
        warning("Stockholms län", far),  # name match only
        warning("Västra Götalands län", inside),  # geometry match only
        warning("Skåne län", far),  # no match
    ]
    coord = make_coordinator(options={"warning_area": "stockholm"})
    set_data(coord, {"warnings": warnings})
    assert coord.warnings_bundle()["warnings_count"] == 2  # name OR geometry

    coord.entry.options = {"warning_area": ""}
    set_data(coord, {"warnings": warnings})
    assert coord.warnings_bundle()["warnings_count"] == 1  # geometry only

    coord.entry.options = {"warning_area": "all"}
    set_data(coord, {"warnings": warnings})
    assert coord.warnings_bundle()["warnings_count"] == 3


def test_manual_station_id_is_not_silently_ignored(caplog):
    session = FakeSession(snow=FakeResponse({"station": []}))
    with caplog.at_level(logging.WARNING):
        station = asyncio.run(
            _obs_nearest_station(
                session, "https://example.test", 3, 58.39, 13.84, "MISSING"
            )
        )
    assert station is None
    assert "MISSING" in caplog.text


def test_timeouts_are_logged_concisely_and_throttled(caplog):
    """A transient outage must not spam warnings when cache exists."""
    coord = make_coordinator(TimeoutSession())
    coord._last_good = previous_cache()

    with caplog.at_level(logging.DEBUG, logger="custom_components.smhi_local.coordinator"):
        asyncio.run(coord._async_update_data())
        asyncio.run(coord._async_update_data())

    warnings = [
        r for r in caplog.records if r.levelno == logging.WARNING and "SMHI " in r.message
    ]
    assert warnings == []
    debug_msgs = [r.message for r in caplog.records if r.levelno == logging.DEBUG and "SMHI " in r.message]
    assert any("snow1g" in m and "tillfälligt fel" in m and "använder cache" in m for m in debug_msgs)
    assert any("strang" in m and "tillfälligt fel" in m and ("ingen cache" in m or "använder cache" in m) for m in debug_msgs)
    # throttled second pass should not emit another warning-level summary
    assert all("Traceback" not in r.message for r in caplog.records)


def test_http_errors_with_cache_are_demoted_to_debug(caplog):
    session = FakeSession(
        snow=FakeResponse({}, status=503, reason="Service Unavailable"),
        fire=FakeResponse({}, status=503, reason="Service Unavailable"),
        warnings=FakeResponse({}, status=503, reason="Service Unavailable"),
    )
    coord = make_coordinator(session)
    coord._last_good = previous_cache()

    with caplog.at_level(logging.DEBUG, logger="custom_components.smhi_local.coordinator"):
        asyncio.run(coord._async_update_data())

    warnings = [r for r in caplog.records if r.levelno == logging.WARNING and "SMHI " in r.message]
    assert warnings == []
    debug_msgs = [r.message for r in caplog.records if r.levelno == logging.DEBUG and "SMHI " in r.message]
    assert any("SMHI snow1g" in m and "tillfälligt fel" in m and "HTTP 503" in m and "använder cache" in m for m in debug_msgs)
    assert any("SMHI fire" in m and "tillfälligt fel" in m and "HTTP 503" in m and "använder cache" in m for m in debug_msgs)
    assert "<html>" not in caplog.text.lower()

def test_strang_sunshine_404_returns_not_available():
    coord = make_coordinator(FakeSession(snow=FakeResponse({}, status=404)))
    # call directly
    class _Resp:
        status = 404
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def json(self): return []
    class _Sess:
        def get(self, *a, **k): return _Resp()
    result = asyncio.run(coord._async_fetch_strang_sunshine_today(_Sess()))
    assert result["strang_sunshine_status"] == "not_available"
    assert result["strang_sunshine_today_hours"] is None
    assert result["strang_last_hour_end"] is None


def test_strang_sunshine_sums_only_completed_hours(monkeypatch):
    from homeassistant.util import dt as dt_util
    fixed_now = dt.datetime(2026, 6, 20, 12, 30, tzinfo=UTC)
    monkeypatch.setattr(dt_util, "now", lambda: fixed_now)
    monkeypatch.setattr(dt_util, "utcnow", lambda: fixed_now)

    rows = [
        {"date_time": "2026-06-20T10:00:00Z", "value": 60.0},  # ends 11:00 <= 12:30 => include
        {"date_time": "2026-06-20T11:00:00Z", "value": 30.0},  # ends 12:00 <= 12:30 => include
        {"date_time": "2026-06-20T12:00:00Z", "value": 60.0},  # ends 13:00 > 12:30 => exclude (ongoing)
    ]

    class _Resp:
        status = 200
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def json(self): return rows
    class _Sess:
        def get(self, *a, **k): return _Resp()

    coord = make_coordinator(_Sess())
    result = asyncio.run(coord._async_fetch_strang_sunshine_today(_Sess()))
    assert result["strang_sunshine_status"] == "ok"
    assert result["strang_sunshine_today_hours"] == 1.5  # 90 min
    assert result["strang_sunshine_samples"] == 2
    assert result["strang_last_hour_end"] == "2026-06-20T12:00:00+00:00"

def test_water_station_cache_reuses_station_key(monkeypatch):
    """A cached station choice must skip the stations-list lookup."""
    import custom_components.smhi_local.coordinator as coord_mod

    coord = make_coordinator(None)
    cache_key = f"{round(58.39, 4)}:{round(13.84, 4)}:auto:"
    coord._water_station_cache = {
        cache_key: {
            "station_id": "STN-1",
            "water_station": "Vattenstation",
            "water_station_distance": 1.5,
            "source": "hydro",
        }
    }

    recorded = {}

    async def fake_fetch(session, lat, lon, source, manual_id, **kwargs):
        recorded["kwargs"] = kwargs
        recorded["source"] = source
        return {
            "water_level": 1.0,
            "water_temperature": 2.0,
            "wave_height": None,
            "water_station": "Vattenstation",
            "water_station_distance": 1.5,
            "source": source,
            "station_id": "STN-1",
        }

    async def boom(*args, **kwargs):
        raise AssertionError("station lookup must not run")

    monkeypatch.setattr(coord_mod, "_api_fetch_water", fake_fetch)
    monkeypatch.setattr(coord_mod, "_obs_nearest_station", boom)

    result = asyncio.run(coord._async_fetch_water(58.39, 13.84, "auto", None))
    assert result["water_level"] == 1.0
    assert recorded["kwargs"]["station_key"] == "STN-1"
    assert recorded["kwargs"]["station_name"] == "Vattenstation"
    assert recorded["kwargs"]["station_distance"] == 1.5
    # hydro was resolved from the cache, not looked up live
    assert recorded["source"] == "hydro"


def test_ice_station_cache_reuses_station_key(monkeypatch):
    """A cached ice station choice must skip the stations-list lookup."""
    import custom_components.smhi_local.coordinator as coord_mod

    coord = make_coordinator(None)
    cache_key = f"{round(58.39, 4)}:{round(13.84, 4)}:"
    coord._ice_station_cache = {
        cache_key: {
            "station_id": "ICE-1",
            "ice_station": "Isstation",
            "ice_station_distance": 0.8,
        }
    }

    recorded = {}

    async def fake_fetch(session, lat, lon, manual_id, **kwargs):
        recorded["kwargs"] = kwargs
        return {
            "ice_thickness": 12.5,
            "ice_station": "Isstation",
            "ice_station_distance": 0.8,
            "ice_observed_at": None,
            "ice_status": "Ingen isdata",
            "station_id": "ICE-1",
        }

    async def boom(*args, **kwargs):
        raise AssertionError("station lookup must not run")

    monkeypatch.setattr(coord_mod, "_api_fetch_ice", fake_fetch)
    monkeypatch.setattr(coord_mod, "_obs_nearest_station", boom)

    result = asyncio.run(coord._async_fetch_ice(58.39, 13.84, None))
    assert result["ice_thickness"] == 12.5
    assert recorded["kwargs"]["station_key"] == "ICE-1"
    assert recorded["kwargs"]["station_name"] == "Isstation"
    assert recorded["kwargs"]["station_distance"] == 0.8


def test_strang_sunshine_ongoing_hour_not_counted(monkeypatch):
    """An hour whose end is after 'now' must not be counted (ongoing hour)."""
    from homeassistant.util import dt as dt_util
    fixed_now = dt.datetime(2026, 6, 20, 12, 30, tzinfo=UTC)
    monkeypatch.setattr(dt_util, "now", lambda: fixed_now)
    monkeypatch.setattr(dt_util, "utcnow", lambda: fixed_now)

    rows = [
        {"date_time": "2026-06-20T11:00:00Z", "value": 45.0},  # ends 12:00 <= 12:30 => include
        {"date_time": "2026-06-20T12:00:00Z", "value": 60.0},  # ends 13:00 > 12:30 => ongoing, exclude
    ]

    class _Resp:
        status = 200
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def json(self): return rows
    class _Sess:
        def get(self, *a, **k): return _Resp()

    coord = make_coordinator(_Sess())
    result = asyncio.run(coord._async_fetch_strang_sunshine_today(_Sess()))
    assert result["strang_sunshine_status"] == "ok"
    assert result["strang_sunshine_today_hours"] == 0.75  # 45 min
    assert result["strang_sunshine_samples"] == 1
    assert result["strang_last_hour_end"] == "2026-06-20T12:00:00+00:00"


def test_strang_sunshine_skips_leading_missing_hours_before_first_observation(monkeypatch):
    """Leading missing hours before first observed row should not create a gap stop."""
    from homeassistant.util import dt as dt_util
    fixed_now = dt.datetime(2026, 6, 20, 12, 30, tzinfo=UTC)
    monkeypatch.setattr(dt_util, "now", lambda: fixed_now)
    monkeypatch.setattr(dt_util, "utcnow", lambda: fixed_now)

    # No 00:00-09:00 rows, but data starts at 10:00 and is contiguous.
    rows = [
        {"date_time": "2026-06-20T10:00:00Z", "value": 60.0},
        {"date_time": "2026-06-20T11:00:00Z", "value": 30.0},
        {"date_time": "2026-06-20T12:00:00Z", "value": 60.0},  # ongoing
    ]

    class _Resp:
        status = 200
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def json(self): return rows
    class _Sess:
        def get(self, *a, **k): return _Resp()

    coord = make_coordinator(_Sess())
    result = asyncio.run(coord._async_fetch_strang_sunshine_today(_Sess()))
    assert result["strang_sunshine_status"] == "ok"
    assert result["strang_sunshine_today_hours"] == 1.5
    assert result["strang_sunshine_samples"] == 2
    assert result["strang_last_hour_end"] == "2026-06-20T12:00:00+00:00"


def test_strang_sunshine_stops_at_first_missing_hour_after_data(monkeypatch):
    """A gap after observed data must stop summation (forecast fills the rest)."""
    from homeassistant.util import dt as dt_util
    fixed_now = dt.datetime(2026, 6, 20, 13, 30, tzinfo=UTC)
    monkeypatch.setattr(dt_util, "now", lambda: fixed_now)
    monkeypatch.setattr(dt_util, "utcnow", lambda: fixed_now)

    rows = [
        {"date_time": "2026-06-20T10:00:00Z", "value": 60.0},  # include
        # 11:00 missing -> gap, stop here
        {"date_time": "2026-06-20T12:00:00Z", "value": 30.0},  # must NOT be counted
    ]

    class _Resp:
        status = 200
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def json(self): return rows
    class _Sess:
        def get(self, *a, **k): return _Resp()

    coord = make_coordinator(_Sess())
    result = asyncio.run(coord._async_fetch_strang_sunshine_today(_Sess()))
    assert result["strang_sunshine_status"] == "ok"
    assert result["strang_sunshine_today_hours"] == 1.0
    assert result["strang_sunshine_samples"] == 1
    assert result["strang_last_hour_end"] == "2026-06-20T11:00:00+00:00"


def test_strang_sunshine_404_has_no_boundary(monkeypatch):
    """404 means no STRÅNG data/boundary (forecast-only fallback upstream)."""
    from homeassistant.util import dt as dt_util
    fixed_now = dt.datetime(2026, 6, 20, 12, 30, tzinfo=UTC)
    monkeypatch.setattr(dt_util, "now", lambda: fixed_now)
    monkeypatch.setattr(dt_util, "utcnow", lambda: fixed_now)

    class _Resp:
        status = 404
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def json(self): return []
    class _Sess:
        def get(self, *a, **k): return _Resp()

    coord = make_coordinator(_Sess())
    result = asyncio.run(coord._async_fetch_strang_sunshine_today(_Sess()))
    assert result["strang_sunshine_status"] == "not_available"
    assert result["strang_sunshine_today_hours"] is None
    assert result["strang_last_hour_end"] is None


def test_strang_sunshine_boundary_equals_now_no_double_count(monkeypatch):
    """An hour ending exactly at now is complete; the next hour must not be counted."""
    from homeassistant.util import dt as dt_util
    fixed_now = dt.datetime(2026, 6, 20, 12, 0, 0, tzinfo=UTC)
    monkeypatch.setattr(dt_util, "now", lambda: fixed_now)
    monkeypatch.setattr(dt_util, "utcnow", lambda: fixed_now)

    rows = [
        {"date_time": "2026-06-20T10:00:00Z", "value": 60.0},  # ends 11:00 <= 12:00 => include
        {"date_time": "2026-06-20T11:00:00Z", "value": 30.0},  # ends 12:00 <= 12:00 => include (completed)
        {"date_time": "2026-06-20T12:00:00Z", "value": 60.0},  # ends 13:00 > 12:00 => exclude
    ]

    class _Resp:
        status = 200
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def json(self): return rows
    class _Sess:
        def get(self, *a, **k): return _Resp()

    coord = make_coordinator(_Sess())
    result = asyncio.run(coord._async_fetch_strang_sunshine_today(_Sess()))
    assert result["strang_sunshine_status"] == "ok"
    assert result["strang_sunshine_today_hours"] == 1.5  # 90 min, not 150
    assert result["strang_sunshine_samples"] == 2
    assert result["strang_last_hour_end"] == "2026-06-20T12:00:00+00:00"


def test_station_cache_persists_through_cache_payload_roundtrip():
    """Station caches must survive an HA restart via the persistent cache."""
    from custom_components.smhi_local.derived import (
        build_cache_payload,
        restore_cache_state,
    )

    payload = build_cache_payload(
        saved_at="2026-12-07T12:00:00+00:00",
        last_good=None,
        last_cloud_base=None,
        last_cloud_top=None,
        water_station_cache={"58.39:13.84:auto:": {"station_id": "STN-1"}},
        ice_station_cache={"58.39:13.84:": {"station_id": "ICE-1"}},
    )
    assert payload is not None
    state = restore_cache_state(payload)
    assert state["water_station_cache"]["58.39:13.84:auto:"]["station_id"] == "STN-1"
    assert state["ice_station_cache"]["58.39:13.84:"]["station_id"] == "ICE-1"


def test_async_load_cache_restores_station_caches():
    """Station caches must be restored on coordinator load (HA restart)."""
    from custom_components.smhi_local.derived import build_cache_payload

    coord = make_coordinator(None)
    payload = build_cache_payload(
        saved_at="2026-12-07T12:00:00+00:00",
        last_good=None,
        last_cloud_base=None,
        last_cloud_top=None,
        water_station_cache={"58.39:13.84:auto:": {"station_id": "STN-1"}},
        ice_station_cache={"58.39:13.84:": {"station_id": "ICE-1"}},
    )

    class FakeStore:
        async def async_load(self):
            return payload

    coord._store = FakeStore()
    asyncio.run(coord.async_load_cache())
    assert coord._water_station_cache
    assert coord._ice_station_cache

def test_async_load_cache_ignores_station_cache_for_different_location():
    """Station/cloud cache from another location must not leak into this entry."""
    from custom_components.smhi_local.derived import build_cache_payload

    coord = make_coordinator(None)
    coord.entry.data = {"latitude": 59.33, "longitude": 18.07}  # different location
    payload = build_cache_payload(
        saved_at="2026-12-07T12:00:00+00:00",
        last_good={
            "timeSeries": [{"validTime": "2026-12-07T12:00:00Z", "parameters": []}],
            "latitude": 58.39,
            "longitude": 13.84,
        },
        last_cloud_base=123.0,
        last_cloud_top=456.0,
        water_station_cache={"58.39:13.84:auto:": {"station_id": "STN-1"}},
        ice_station_cache={"58.39:13.84:": {"station_id": "ICE-1"}},
    )

    class FakeStore:
        async def async_load(self):
            return payload

    coord._store = FakeStore()
    asyncio.run(coord.async_load_cache())
    assert coord._last_good is None
    assert coord._last_cloud_base is None
    assert coord._last_cloud_top is None
    assert coord._water_station_cache == {}
    assert coord._ice_station_cache == {}

def test_transient_http_errors_without_cache_warn_clearly(caplog):
    session = FakeSession(
        snow=FakeResponse({}, status=503, reason="Service Unavailable"),
        fire=FakeResponse({}, status=503, reason="Service Unavailable"),
        warnings=FakeResponse({}, status=503, reason="Service Unavailable"),
    )
    coord = make_coordinator(session)
    coord._last_good = {}  # no usable cache

    with caplog.at_level(logging.DEBUG, logger="custom_components.smhi_local.coordinator"):
        try:
            asyncio.run(coord._async_update_data())
        except Exception:
            # Expected: no snow1g cache + failed fetch => UpdateFailed
            pass

    warnings = [r.message for r in caplog.records if r.levelno == logging.WARNING and "SMHI " in r.message]
    assert any("SMHI snow1g" in m and "tillfälligt fel" in m and "ingen cache att använda" in m for m in warnings)
    assert any("SMHI fire" in m and "tillfälligt fel" in m and "ingen cache att använda" in m for m in warnings)


def test_cached_bundle_reuses_stores_and_skips_non_dict_results():
    coord = make_coordinator()

    # Cached bundle wins over recomputation.
    coord.data = {"_bundles": {"current": {"value": 1}}}
    assert coord._cached_bundle("current", lambda _data: {"value": 2}) == {"value": 1}

    # Missing entry in an existing bundles dict -> compute and store in place.
    coord.data = {"_bundles": {"other": {"value": 0}}}
    out = coord._cached_bundle("current", lambda _data: {"value": 2})
    assert out == {"value": 2}
    assert coord.data["_bundles"]["current"] == {"value": 2}
    assert coord.data["_bundles"]["other"] == {"value": 0}

    # Non-dict result is returned but never cached.
    coord.data = {"timeSeries": []}
    assert coord._cached_bundle("broken", lambda _data: None) is None
    assert "_bundles" not in coord.data


def test_strang_sunshine_without_args_uses_coordinator_location():
    class _Resp:
        status = 404

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def json(self):
            return []

    class _Sess:
        def get(self, *args, **kwargs):
            return _Resp()

    coord = make_coordinator(_Sess())
    result = asyncio.run(coord._async_fetch_strang_sunshine_today())
    assert result["strang_sunshine_status"] == "not_available"
    assert result["strang_sunshine_today_hours"] is None
