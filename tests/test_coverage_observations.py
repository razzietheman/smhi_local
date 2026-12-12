"""Targeted coverage for api_observations edge branches."""
from __future__ import annotations

import asyncio

from custom_components.smhi_local import api_observations
from custom_components.smhi_local.api_observations import (
    _obs_latest_value,
    _obs_nearest_station,
    async_fetch_water,
)


class _Resp:
    def __init__(self, status=200, payload=None, *, json_exc=None):
        self.status = status
        self._payload = payload
        self._json_exc = json_exc

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def json(self):
        if self._json_exc:
            raise self._json_exc
        return self._payload


class _Session:
    def __init__(self, responses):
        self._responses = list(responses)

    def get(self, url, timeout=None):
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def test_obs_nearest_station_error_and_shape_branches(monkeypatch):
    # HTTP error
    assert asyncio.run(_obs_nearest_station(_Session([_Resp(500)]), "b", 1, 58.0, 13.0, None)) is None
    # exception (caught types)
    assert asyncio.run(_obs_nearest_station(_Session([TimeoutError("boom")]), "b", 1, 58.0, 13.0, None)) is None
    # payload not dict
    assert asyncio.run(_obs_nearest_station(_Session([_Resp(200, [])]), "b", 1, 58.0, 13.0, None)) is None
    # stations not list
    assert asyncio.run(_obs_nearest_station(_Session([_Resp(200, {"station": "bad"})]), "b", 1, 58.0, 13.0, None)) is None

    # manual id: skip non-dict, match id, distance calc fails -> None
    payload = {"station": ["bad", {"id": "999", "name": "X"}]}  # missing lat/lon
    out = asyncio.run(_obs_nearest_station(_Session([_Resp(200, payload)]), "b", 1, 58.0, 13.0, "999"))
    assert out["id"] == "999"
    assert out["_distance_km"] is None

    # candidate collection skips bad entries and bad coords, then falls back to inactive
    payload2 = {
        "station": [
            "bad",
            {"key": "1", "active": True, "latitude": "bad", "longitude": 13.0},
            {"key": "2", "active": False, "latitude": 58.1, "longitude": 13.1, "name": "Archive"},
        ]
    }
    # prefer_live=False avoids extra period-lookups (and extra fake responses)
    out2 = asyncio.run(_obs_nearest_station(_Session([_Resp(200, payload2)]), "b", 1, 58.0, 13.0, None, prefer_live=False))
    assert out2["key"] == "2"


def test_obs_nearest_station_prefer_live_uses_periods(monkeypatch):
    # first nearest has no live periods, second does -> branch 141-154
    station_list = {
        "station": [
            {"key": "A", "active": True, "latitude": 58.01, "longitude": 13.01, "name": "NearNoLive"},
            {"key": "B", "active": True, "latitude": 58.02, "longitude": 13.02, "name": "Live"},
        ]
    }

    async def fake_periods(session, base, parameter, station_key):
        return [] if station_key == "A" else ["latest-day"]

    monkeypatch.setattr(api_observations, "_obs_station_periods", fake_periods)
    out = asyncio.run(_obs_nearest_station(_Session([_Resp(200, station_list)]), "b", 1, 58.0, 13.0, None))
    assert out["key"] == "B"
    assert out["_periods_hint"] == "live"


def test_obs_nearest_station_manual_id_not_found(monkeypatch):
    payload = {"station": [{"key": "1", "id": "1"}]}
    assert asyncio.run(_obs_nearest_station(_Session([_Resp(200, payload)]), "b", 1, 58.0, 13.0, "999")) is None


def test_obs_latest_value_http_error_exception_and_bad_payloads():
    # station meta HTTP != 200
    assert asyncio.run(_obs_latest_value(_Session([_Resp(500)]), "b", 1, "s")) == (None, None)
    # station meta exception
    assert asyncio.run(_obs_latest_value(_Session([TimeoutError("x")]), "b", 1, "s")) == (None, None)

    station = {"period": [{"key": "latest-hour"}]}
    # data HTTP != 200
    assert asyncio.run(_obs_latest_value(_Session([_Resp(200, station), _Resp(404)]), "b", 1, "s")) == (None, None)
    # data fetch exception
    assert asyncio.run(_obs_latest_value(_Session([_Resp(200, station), TimeoutError("x")]), "b", 1, "s")) == (None, None)
    # payload not dict
    assert asyncio.run(_obs_latest_value(_Session([_Resp(200, station), _Resp(200, [])]), "b", 1, "s")) == (None, None)
    # last not dict
    assert asyncio.run(_obs_latest_value(_Session([_Resp(200, station), _Resp(200, {"value": ["bad"]})]), "b", 1, "s")) == (None, None)
    # raw value None
    assert asyncio.run(_obs_latest_value(_Session([_Resp(200, station), _Resp(200, {"value": [{"value": None}]})]), "b", 1, "s")) == (None, None)


def test_obs_latest_value_archive_and_bad_parse_branches():
    # includes corrected-archive and hits bad-date parse fallback
    station = {"period": [{"key": "corrected-archive"}]}
    payload = {"value": [{"value": "1.5", "date": "bad"}]}
    out = asyncio.run(_obs_latest_value(_Session([_Resp(200, station), _Resp(200, payload)]), "b", 1, "s", allow_archive=True))
    assert out == (1.5, None)

    # bad numeric value is skipped -> no value
    station2 = {"period": [{"key": "latest-hour"}]}
    payload2 = {"value": [{"value": "bad"}]}
    out2 = asyncio.run(_obs_latest_value(_Session([_Resp(200, station2), _Resp(200, payload2)]), "b", 1, "s"))
    assert out2 == (None, None)


def test_fetch_water_fallback_and_auto_branches(monkeypatch):
    async def fake_nearest(session, base, parameter, lat, lon, manual_id, *, prefer_live=False, fallback_parameters=()):
        # Return nearest station for fallback lookups and auto selection.
        if parameter == 3:
            return {"key": "H1", "name": "Hydro", "_distance_km": 10.0}
        if parameter == 6:
            return {"key": "O1", "name": "Ocean", "_distance_km": 20.0}
        if parameter == 4:
            return {"key": "H4", "name": "HydroTemp", "_distance_km": 5.0}
        if parameter == 5:
            return {"key": "O5", "name": "OceanTemp", "_distance_km": 1.0}
        if parameter == 1:
            return {"key": "O1W", "name": "OceanWave", "_distance_km": 2.0}
        return None

    async def fake_latest(session, base, parameter, station_key, *, allow_archive=False):
        # Primary hydro/ocean lookups return missing temp/wave so fallback is used.
        if base == api_observations.HYDRO_BASE and parameter == 3:
            return 12.3, 123
        if base == api_observations.HYDRO_BASE and parameter == 4 and station_key == "H1":
            return None, None
        if base == api_observations.HYDRO_BASE and parameter == 4 and station_key == "H4":
            return 7.7, None
        if base == api_observations.OCEAN_BASE and parameter == 6:
            return 55.0, None
        if base == api_observations.OCEAN_BASE and parameter == 5 and station_key == "O1":
            return None, None
        if base == api_observations.OCEAN_BASE and parameter == 5 and station_key == "O5":
            return 9.9, None
        if base == api_observations.OCEAN_BASE and parameter == 1 and station_key == "O1":
            return None, None
        if base == api_observations.OCEAN_BASE and parameter == 1 and station_key == "O1W":
            return 1.2, None
        return None, None

    monkeypatch.setattr(api_observations, "_obs_nearest_station", fake_nearest)
    monkeypatch.setattr(api_observations, "_obs_latest_value", fake_latest)

    hydro = asyncio.run(async_fetch_water(_Session([]), 58.0, 13.0, "hydro", None))
    assert hydro["water_temperature"] == 7.7
    assert hydro["water_level"] == 12.3

    ocean = asyncio.run(async_fetch_water(_Session([]), 58.0, 13.0, "ocean", None))
    assert ocean["water_temperature"] == 9.9
    assert ocean["wave_height"] == 1.2

    # auto picks hydro when nearer
    auto = asyncio.run(async_fetch_water(_Session([]), 58.0, 13.0, "auto", None))
    assert auto["source"] == "hydro"

    # auto fallback to hydro when only hydro station exists
    async def only_hydro(session, base, parameter, lat, lon, manual_id, *, prefer_live=False, fallback_parameters=()):
        if parameter in (3, 4):
            return {"key": "H1", "name": "Hydro", "_distance_km": 10.0}
        return None
    monkeypatch.setattr(api_observations, "_obs_nearest_station", only_hydro)
    auto2 = asyncio.run(async_fetch_water(_Session([]), 58.0, 13.0, "auto", None))
    assert auto2["source"] == "hydro"

def test_fetch_water_auto_ocean_closer_and_no_station(monkeypatch):
    async def fake_nearest(session, base, parameter, lat, lon, manual_id, *, prefer_live=False, fallback_parameters=()):
        if parameter == 3:
            return {"key": "H1", "name": "Hydro", "_distance_km": 50.0}
        if parameter == 6:
            return {"key": "O1", "name": "Ocean", "_distance_km": 1.0}
        if parameter == 5:
            return {"key": "O5", "name": "OceanTemp", "_distance_km": 1.0}
        if parameter == 1:
            return {"key": "O1W", "name": "OceanWave", "_distance_km": 1.0}
        return None

    async def fake_latest(session, base, parameter, station_key, *, allow_archive=False):
        if (base, parameter) == (api_observations.OCEAN_BASE, 6):
            return 10.0, None
        if (base, parameter) == (api_observations.OCEAN_BASE, 5):
            return 8.0, None
        if (base, parameter) == (api_observations.OCEAN_BASE, 1):
            return 0.5, None
        if (base, parameter) == (api_observations.HYDRO_BASE, 3):
            return 99.0, None
        if (base, parameter) == (api_observations.HYDRO_BASE, 4):
            return 4.0, None
        return None, None

    monkeypatch.setattr(api_observations, "_obs_nearest_station", fake_nearest)
    monkeypatch.setattr(api_observations, "_obs_latest_value", fake_latest)

    out = asyncio.run(async_fetch_water(_Session([]), 58.0, 13.0, "auto", None))
    assert out["source"] == "ocean"

    # no stations at all
    async def none_station(*a, **k):
        return None

    monkeypatch.setattr(api_observations, "_obs_nearest_station", none_station)
    out2 = asyncio.run(async_fetch_water(_Session([]), 58.0, 13.0, "auto", None))
    # When nothing is found, async_fetch_water keeps the requested source ("auto").
    assert out2["source"] == "auto"
    assert out2["water_station"] is None


def test_fetch_water_auto_falls_back_to_hydro_when_only_hydro_exists(monkeypatch):
    # o_st is None, h_st exists but distance is "worse" than default o_d (9999)
    # so first branch is false and final hydro fallback (line 397) is used.
    async def fake_nearest(session, base, parameter, lat, lon, manual_id, *, prefer_live=False, fallback_parameters=()):
        if base == api_observations.HYDRO_BASE and parameter == 3:
            return {"key": "H1", "name": "Hydro", "_distance_km": 10000.0}
        if base == api_observations.HYDRO_BASE and parameter == 4:
            return {"key": "H4", "name": "HydroTemp", "_distance_km": 1.0}
        return None

    async def fake_latest(session, base, parameter, station_key, *, allow_archive=False):
        if (base, parameter, station_key) == (api_observations.HYDRO_BASE, 3, "H1"):
            return 1.0, None
        if (base, parameter, station_key) == (api_observations.HYDRO_BASE, 4, "H1"):
            return None, None
        if (base, parameter, station_key) == (api_observations.HYDRO_BASE, 4, "H4"):
            return 2.0, None
        return None, None

    monkeypatch.setattr(api_observations, "_obs_nearest_station", fake_nearest)
    monkeypatch.setattr(api_observations, "_obs_latest_value", fake_latest)

    out = asyncio.run(async_fetch_water(_Session([]), 58.0, 13.0, "auto", None))
    assert out["source"] == "hydro"
    assert out["water_temperature"] == 2.0


def test_fetch_water_hydro_and_ocean_no_key(monkeypatch):
    async def no_key_station(session, base, parameter, lat, lon, manual_id, *, prefer_live=False, fallback_parameters=()):
        return None

    monkeypatch.setattr(api_observations, "_obs_nearest_station", no_key_station)
    hydro = asyncio.run(async_fetch_water(_Session([]), 58.0, 13.0, "hydro", None))
    assert hydro["water_station"] is None
    ocean = asyncio.run(async_fetch_water(_Session([]), 58.0, 13.0, "ocean", None))
    assert ocean["water_station"] is None


def test_fetch_water_fallback_returns_none_when_no_temp_station(monkeypatch):
    async def fake_nearest(session, base, parameter, lat, lon, manual_id, *, prefer_live=False, fallback_parameters=()):
        # primary station exists for level/wave source, but no temp fallback station (param 4/5/1 fallback lookups)
        if base == api_observations.HYDRO_BASE and parameter == 3:
            return {"key": "H1", "name": "Hydro", "_distance_km": 1.0}
        if base == api_observations.OCEAN_BASE and parameter == 6:
            return {"key": "O1", "name": "Ocean", "_distance_km": 1.0}
        return None

    async def fake_latest(session, base, parameter, station_key, *, allow_archive=False):
        if (base, parameter) == (api_observations.HYDRO_BASE, 3):
            return 10.0, None
        if (base, parameter) == (api_observations.HYDRO_BASE, 4):
            return None, None
        if (base, parameter) == (api_observations.OCEAN_BASE, 6):
            return 20.0, None
        if (base, parameter) == (api_observations.OCEAN_BASE, 5):
            return None, None
        if (base, parameter) == (api_observations.OCEAN_BASE, 1):
            return None, None
        return None, None

    monkeypatch.setattr(api_observations, "_obs_nearest_station", fake_nearest)
    monkeypatch.setattr(api_observations, "_obs_latest_value", fake_latest)

    hydro = asyncio.run(async_fetch_water(_Session([]), 58.0, 13.0, "hydro", None))
    assert hydro["water_temperature"] is None
    ocean = asyncio.run(async_fetch_water(_Session([]), 58.0, 13.0, "ocean", None))
    assert ocean["water_temperature"] is None
    assert ocean["wave_height"] is None
