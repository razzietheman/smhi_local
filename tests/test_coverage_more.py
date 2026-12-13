"""Extra targeted coverage for coordinator/api_observations easy branches."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from custom_components.smhi_local import api_observations
from custom_components.smhi_local.api_observations import (
    _obs_latest_value,
    _obs_station_periods,
    async_fetch_ice,
    async_fetch_water,
)
from custom_components.smhi_local.coordinator import SmhiLocalCoordinator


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
        return self._responses.pop(0)


def _make_coord():
    coord = object.__new__(SmhiLocalCoordinator)
    coord._last_good = None
    coord._last_cloud_base = None
    coord._last_cloud_top = None
    coord._water_station_cache = {}
    coord._ice_station_cache = {}
    coord._water_poll_counter = 0
    coord._ice_poll_counter = 0
    coord._store = SimpleNamespace(async_save=lambda payload: None)
    coord.hass = SimpleNamespace()
    # latitude/longitude are properties derived from entry.data.
    coord.entry = SimpleNamespace(options={}, data={"latitude": 58.39, "longitude": 13.84})
    coord._resolved_location = lambda: (58.39, 13.84)
    return coord


def test_obs_station_period_keys_non_dict_and_non_list():
    assert asyncio.run(_obs_station_periods(_Session([_Resp(200, [])]), "b", 1, "s")) == []
    assert asyncio.run(_obs_station_periods(_Session([_Resp(200, {"period": "bad"})]), "b", 1, "s")) == []


def test_obs_latest_value_handles_non_dict_and_bad_shapes():
    # station meta not dict
    assert asyncio.run(_obs_latest_value(_Session([_Resp(200, [])]), "b", 1, "s")) == (None, None)
    # station with period key that resolves to no rows then bad payload shapes
    station = {"period": [{"key": "latest-hour"}]}
    bad_data = {"value": "bad"}  # values not list
    assert asyncio.run(_obs_latest_value(_Session([_Resp(200, station), _Resp(200, bad_data)]), "b", 1, "s")) == (None, None)
    # value list but last entry not dict / raw value None / bad float
    station2 = {"period": [{"key": "latest-hour"}]}
    data = {"value": ["bad", {"value": None}, {"value": "x", "date": "bad"}]}
    # first picked from end is bad-dict? actually last is {"value":"x"...} -> bad float => continues; then None; then "bad"
    out = asyncio.run(_obs_latest_value(_Session([_Resp(200, station2), _Resp(200, data)]), "b", 1, "s"))
    assert out == (None, None)


def test_fetch_water_and_ice_return_empty_when_no_station(monkeypatch):
    async def _none(*a, **k):
        return None

    monkeypatch.setattr(api_observations, "_obs_nearest_station", _none)
    out_w = asyncio.run(async_fetch_water(_Session([]), 58.0, 13.0, "ocean", None))
    # API keeps requested source but returns no resolved station payload.
    assert out_w["source"] == "ocean"
    assert out_w["water_station"] is None
    out_i = asyncio.run(async_fetch_ice(_Session([]), 58.0, 13.0, None))
    assert out_i["ice_thickness"] is None


def test_coordinator_cache_layer_and_bundle_wrappers():
    coord = _make_coord()
    # _has_cached_layer branches
    assert coord._has_cached_layer("snow1g") is False
    coord._last_good = {"timeSeries": [1], "fire": {"x": 1}, "warnings": [], "water": {"a": 1}, "ice": {"b": 1}}
    assert coord._has_cached_layer("snow1g") is True
    assert coord._has_cached_layer("fire") is True
    assert coord._has_cached_layer("warnings") is True
    assert coord._has_cached_layer("water") is True
    assert coord._has_cached_layer("ice") is True
    assert coord._has_cached_layer("strang") is False

    # bundle wrappers
    coord._cached_bundle = lambda name, fn: {"name": name}
    assert coord.derived_bundle()["name"] == "derived"
    assert coord.meta_bundle()["name"] == "meta"
    assert coord.fire_bundle()["name"] == "fire"
    assert coord.water_bundle()["name"] == "water"
    assert coord.ice_bundle()["name"] == "ice"
    assert coord.status_bundle()["name"] == "status"

    # compute wrappers
    coord._last_good = {"timeSeries": [], "strang": {}, "fire": None, "warnings": [], "water": {}, "ice": {}}
    assert isinstance(coord._compute_meta(coord._last_good), dict)
    assert isinstance(coord._compute_fire(coord._last_good), dict)
    assert isinstance(coord._compute_water(coord._last_good), dict)
    assert isinstance(coord._compute_ice(coord._last_good), dict)


def test_coordinator_async_save_cache_noop_and_exception_paths():
    coord = _make_coord()

    # no last_good -> returns None (line 279 branch via _build_cache_payload None)
    asyncio.run(coord.async_save_cache())

    coord._last_good = {
        "timeSeries": [{"time": "2026-01-01T00:00:00Z", "data": {}}],
        "location": {"latitude": 58.39, "longitude": 13.84},
    }

    # async_delay_save path
    called = {}
    coord._store = SimpleNamespace(async_delay_save=lambda fn, delay: called.setdefault("delay", delay))
    asyncio.run(coord.async_save_cache())
    assert called["delay"] == 60

    # fallback async_save path
    saved = {}

    async def _save(payload):
        saved["payload"] = payload

    coord._store = SimpleNamespace(async_save=_save)
    asyncio.run(coord.async_save_cache())
    assert "payload" in saved

    # exception path
    async def _boom(payload):
        raise OSError("disk")

    coord._store = SimpleNamespace(async_save=_boom)
    asyncio.run(coord.async_save_cache())


def test_coordinator_async_load_cache_handles_error_and_restores():
    coord = _make_coord()

    async def _boom_load():
        raise OSError("bad")

    coord._store = SimpleNamespace(async_load=_boom_load)
    asyncio.run(coord.async_load_cache())

    async def _load():
        return {
            "saved_at": "2026-01-01T00:00:00Z",
            "location": {"latitude": 58.39, "longitude": 13.84},
            "last_good": {
                "timeSeries": [{"time": "2026-01-01T00:00:00Z"}],
                # guard_restored_cache_state checks top-level lat/lon on last_good
                "latitude": 58.39,
                "longitude": 13.84,
            },
            "last_cloud_base": 100.0,
            "last_cloud_top": 200.0,
            # cache_map keeps only dict values
            "water_station_cache": {"a": {"station_id": "1"}},
            "ice_station_cache": {"b": {"station_id": "2"}},
        }

    coord2 = _make_coord()
    coord2._store = SimpleNamespace(async_load=_load)
    asyncio.run(coord2.async_load_cache())
    assert coord2._last_good is not None
    assert coord2._last_cloud_base == 100.0
    assert coord2._water_station_cache == {"a": {"station_id": "1"}}
    assert coord2._ice_station_cache == {"b": {"station_id": "2"}}


def test_coordinator_observation_throttle_returns_previous():
    coord = _make_coord()
    coord._last_good = {"water": {"water_level": 1}, "ice": {"ice_thickness": 2}}

    async def _fetch(*, cached):
        return {"water_level": 99}

    out = asyncio.run(
        coord._async_fetch_observation(
            layer="water",
            manual_id=None,
            previous=coord._last_good["water"],
            counter_name="_water_poll_counter",
            cache_lookup=lambda: ("k", None),
            should_use_cached=lambda *, previous, counter: True,
            fetch=_fetch,
            apply_cache_result=lambda **k: False,
        )
    )
    # should_use_cached => previous returned without calling fetch
    assert out == {"water_level": 1}


def test_coordinator_observation_manual_id_skips_throttle():
    coord = _make_coord()
    calls = {}

    async def _fetch(*, cached):
        calls["cached"] = cached
        return {"ice_thickness": 3}

    def _throttle_should_not_run(**_kwargs):
        raise AssertionError("throttle must not run for a manual station")

    out = asyncio.run(
        coord._async_fetch_observation(
            layer="ice",
            manual_id="77",
            previous=None,
            counter_name="_ice_poll_counter",
            cache_lookup=lambda: ("k", {"cached": True}),
            should_use_cached=_throttle_should_not_run,
            fetch=_fetch,
            apply_cache_result=lambda **k: False,
        )
    )
    assert out == {"ice_thickness": 3}
    assert calls["cached"] == {"cached": True}
    assert coord._ice_poll_counter == 0


def test_coordinator_init_covers_constructor(monkeypatch):
    """Cover __init__ wiring (lines 168-198)."""
    from custom_components.smhi_local import coordinator as coord_mod

    calls = {}

    def fake_super_init(self, hass, logger, *, name, update_interval, config_entry):
        calls["name"] = name
        calls["update_interval"] = update_interval
        calls["config_entry"] = config_entry

    monkeypatch.setattr(coord_mod.DataUpdateCoordinator, "__init__", fake_super_init)
    monkeypatch.setattr(
        coord_mod,
        "Store",
        lambda hass, version, key: SimpleNamespace(hass=hass, version=version, key=key),
    )

    entry = SimpleNamespace(
        entry_id="eid123",
        options={"update_interval": 600},
        data={"latitude": 58.39, "longitude": 13.84},
    )
    hass = SimpleNamespace()
    session = object()
    coord = SmhiLocalCoordinator(hass, entry, session)

    assert calls["name"] == coord_mod.DOMAIN
    assert calls["update_interval"].total_seconds() == 600
    assert coord._last_good is None
    assert coord._water_poll_counter == 0
    assert coord._ice_poll_counter == 0
    assert coord._water_station_cache == {}
