"""Tests for SMHI observation/station helpers."""
from __future__ import annotations

import asyncio

from custom_components.smhi_local import api_observations as obs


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
            raise ValueError("bad json")
        return self._payload


class _Session:
    def __init__(self, responses):
        self._responses = list(responses)
        self.urls = []

    def get(self, url, timeout=None):
        self.urls.append(url)
        if not self._responses:
            raise AssertionError(f"No fake response for {url}")
        next_item = self._responses.pop(0)
        if isinstance(next_item, Exception):
            raise next_item
        return next_item


def test_haversine_km_zero_and_positive():
    assert obs._haversine_km(58.39, 13.84, 58.39, 13.84) == 0.0
    dist = obs._haversine_km(58.39, 13.84, 58.40, 13.84)
    assert 1.0 < dist < 1.3


def test_obs_station_periods_success_and_http_error():
    session = _Session([
        _Resp(200, {"period": [{"key": "latest-day"}, {"key": "corrected-archive"}, {}]}),
        _Resp(500, {}),
    ])
    periods = asyncio.run(obs._obs_station_periods(session, "https://hydro", 3, "1"))
    assert periods == ["latest-day", "corrected-archive"]
    assert asyncio.run(obs._obs_station_periods(session, "https://hydro", 3, "1")) == []


def test_obs_station_periods_handles_timeout():
    session = _Session([TimeoutError("boom")])
    assert asyncio.run(obs._obs_station_periods(session, "https://hydro", 3, "1")) == []


def test_obs_nearest_station_manual_id_found_and_missing():
    payload = {
        "station": [
            {"key": "10", "id": "A", "name": "A", "latitude": 58.0, "longitude": 13.0},
            {"key": "20", "id": "B", "name": "B", "latitude": 59.0, "longitude": 14.0},
        ]
    }
    session = _Session([_Resp(200, payload)])
    found = asyncio.run(obs._obs_nearest_station(session, "https://hydro", 3, 58.39, 13.84, manual_id="20"))
    assert found["name"] == "B"
    assert found["_distance_km"] is not None

    session = _Session([_Resp(200, payload)])
    missing = asyncio.run(obs._obs_nearest_station(session, "https://hydro", 3, 58.39, 13.84, manual_id="999"))
    assert missing is None


def test_obs_nearest_station_prefers_live_station():
    station_list = {
        "station": [
            {"key": "near", "name": "Near", "latitude": 58.39, "longitude": 13.84, "active": True},
            {"key": "far", "name": "Far", "latitude": 58.50, "longitude": 13.90, "active": True},
        ]
    }
    # station list, periods for nearest (archive only), then nearest-with-live check scans in order and breaks on first live
    session = _Session([
        _Resp(200, station_list),
        _Resp(200, {"period": [{"key": "corrected-archive"}]}),  # near
        _Resp(200, {"period": [{"key": "latest-day"}]}),         # far
    ])
    chosen = asyncio.run(obs._obs_nearest_station(session, "https://hydro", 3, 58.39, 13.84))
    # near has no live, far has live -> far should be chosen (after scan)
    assert chosen["key"] == "far"
    assert chosen["_periods_hint"] == "live"


def test_obs_latest_value_picks_latest_and_handles_bad_rows():
    station_meta = {"period": [{"key": "latest-day"}, {"key": "corrected-archive"}]}
    data_payload = {"value": [{"value": "bad"}, {"value": "12.5", "date": 1710000000000}]}
    session = _Session([_Resp(200, station_meta), _Resp(200, data_payload)])
    val, date_ms = asyncio.run(obs._obs_latest_value(session, "https://hydro", 3, "1"))
    assert val == 12.5
    assert date_ms == 1710000000000


def test_obs_latest_value_falls_back_to_archive_when_allowed():
    session = _Session([
        _Resp(200, {"period": [{"key": "corrected-archive"}]}),
        _Resp(200, {"value": [{"value": "7.0", "date": "1710000000000"}]}),
    ])
    val, date_ms = asyncio.run(obs._obs_latest_value(session, "https://hydro", 3, "1", allow_archive=True))
    assert val == 7.0
    assert date_ms == 1710000000000


def test_async_fetch_water_hydro_manual_station():
    # station meta for level, data for level, station meta for temp (same station), temp data
    session = _Session([
        _Resp(200, {"period": [{"key": "latest-day"}]}),
        _Resp(200, {"value": [{"value": "123.4", "date": 1710000000000}]}),
        _Resp(200, {"period": [{"key": "latest-day"}]}),
        _Resp(200, {"value": [{"value": "5.6"}]}),
    ])
    result = asyncio.run(obs.async_fetch_water(session, 58.39, 13.84, "hydro", manual_id="123"))
    assert result["source"] == "hydro"
    assert result["water_level"] == 123.4
    assert result["water_temperature"] == 5.6
    assert result["station_id"] == "123"


def test_async_fetch_ice_returns_none_when_no_station():
    station_list = {"station": []}
    session = _Session([_Resp(200, station_list)])
    result = asyncio.run(obs.async_fetch_ice(session, 58.39, 13.84, manual_id=None))
    assert result["ice_thickness"] is None
    assert result["ice_status"] == "Ingen isdata"


def test_async_fetch_ice_handles_bad_date():
    session = _Session([
        _Resp(200, {"period": [{"key": "corrected-archive"}]}),
        _Resp(200, {"value": [{"value": "25", "date": "bad-date"}]}),
    ])
    result = asyncio.run(obs.async_fetch_ice(session, 58.39, 13.84, manual_id="77"))
    # bad date is ignored by parser -> no observed_at, but thickness still returned
    assert result["ice_thickness"] == 25.0
    assert result["ice_status"] == "Istjocklek 25 cm"


def test_async_fetch_ice_handles_bad_date_formatting(monkeypatch):
    session = _Session([
        _Resp(200, {"period": [{"key": "corrected-archive"}]}),
        _Resp(200, {"value": [{"value": "25", "date": 1710000000000}]}),
    ])

    def _boom(_ts):
        raise ValueError("bad timestamp")

    monkeypatch.setattr(obs.dt_util, "utc_from_timestamp", _boom)
    result = asyncio.run(obs.async_fetch_ice(session, 58.39, 13.84, manual_id="77"))
    assert result["ice_thickness"] == 25.0
    assert result["ice_observed_at"] == "1710000000000"
    assert result["ice_status"] == "Isdata tillgänglig"


def test_obs_latest_value_handles_non_dict_payload_and_bad_values():
    session = _Session([
        _Resp(200, {"period": [{"key": "latest-day"}]}),
        _Resp(200, {"value": "not-a-list"}),
    ])
    val, date_ms = asyncio.run(obs._obs_latest_value(session, "https://hydro", 3, "1"))
    assert (val, date_ms) == (None, None)


def test_obs_nearest_station_http_error_returns_none():
    session = _Session([_Resp(500, {})])
    assert asyncio.run(obs._obs_nearest_station(session, "https://hydro", 3, 58.39, 13.84)) is None

def test_obs_nearest_station_handles_bad_payload_shapes():
    session = _Session([_Resp(200, {"station": "bad"})])
    assert asyncio.run(obs._obs_nearest_station(session, "https://hydro", 3, 58.39, 13.84)) is None


def test_obs_station_periods_handles_bad_shapes():
    session = _Session([_Resp(200, {"period": "bad"})])
    assert asyncio.run(obs._obs_station_periods(session, "https://hydro", 3, "1")) == []


def test_obs_latest_value_handles_non_dict_station_meta():
    session = _Session([_Resp(200, ["bad"])])
    val, date_ms = asyncio.run(obs._obs_latest_value(session, "https://hydro", 3, "1"))
    assert (val, date_ms) == (None, None)


def test_async_fetch_water_returns_empty_when_no_station_found():
    # auto: hydro station lookup + ocean station lookup both empty
    session = _Session([_Resp(200, {"station": []}), _Resp(200, {"station": []})])
    result = asyncio.run(obs.async_fetch_water(session, 58.39, 13.84, "auto", manual_id=None))
    assert result["water_level"] is None
    assert result["water_temperature"] is None
    assert result["water_station"] is None
    assert result["source"] == "auto"

def test_async_fetch_water_ocean_wave_fallback_uses_archive():
    # manual ocean station: level ok, temp from same station (archive), wave missing on station then fallback station (archive)
    session = _Session([
        _Resp(200, {"period": [{"key": "latest-day"}]}),  # level periods (manual station 55)
        _Resp(200, {"value": [{"value": "10.0"}]}),       # level
        _Resp(200, {"period": [{"key": "corrected-archive"}]}),  # temp periods same station
        _Resp(200, {"value": [{"value": "8.5"}]}),         # temp archive
        _Resp(200, {"period": [{"key": "corrected-archive"}]}),  # wave periods same station (no live)
        _Resp(200, {"value": [{"value": "1.2"}]}),         # wave archive on same station
    ])
    result = asyncio.run(obs.async_fetch_water(session, 58.39, 13.84, "ocean", manual_id="55"))
    assert result["source"] == "ocean"
    assert result["station_id"] == "55"
    assert result["water_level"] == 10.0
    assert result["water_temperature"] == 8.5
    assert result["wave_height"] == 1.2


def test_obs_station_periods_skips_non_dict_entries():
    session = _Session([
        _Resp(200, {"period": [{"key": "latest-hour"}, "bad", {}, {"key": ""}]}),
    ])
    periods = asyncio.run(obs._obs_station_periods(session, "https://hydro", 3, "1"))
    assert periods == ["latest-hour"]


def test_obs_latest_value_handles_non_list_and_malformed_periods():
    # period not a list -> no keys -> no data request, clean (None, None).
    session = _Session([_Resp(200, {"period": "bad"})])
    assert asyncio.run(obs._obs_latest_value(session, "https://hydro", 3, "1")) == (None, None)

    # non-dict rows and dicts without a key are skipped, valid key still used.
    session = _Session([
        _Resp(200, {"period": ["bad", {}, {"key": "latest-day"}]}),
        _Resp(200, {"value": [{"value": "3.5"}]}),
    ])
    val, date_ms = asyncio.run(obs._obs_latest_value(session, "https://hydro", 3, "1"))
    assert val == 3.5
    assert date_ms is None


def test_async_fetch_ice_without_thickness_or_date_leaves_default_status():
    session = _Session([
        _Resp(200, {"period": [{"key": "corrected-archive"}]}),
        _Resp(200, {"value": [{"value": "bad"}]}),
    ])
    result = asyncio.run(obs.async_fetch_ice(session, 58.39, 13.84, manual_id="77"))
    assert result["ice_thickness"] is None
    assert result["ice_observed_at"] is None
    assert result["ice_status"] == "Ingen isdata"
