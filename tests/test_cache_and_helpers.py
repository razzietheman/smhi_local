"""Tests for cache and observation helper modules.

These tests load modules by file path to avoid importing the package __init__
(and Home Assistant) for pure helper logic.
"""
from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "smhi_local"


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / file)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cache = _load("smhi_local_cache_testmod", "cache.py")
# observation_helpers imports from .cache and .const; load deps as package-like modules.
const = _load("smhi_local_const_testmod", "const.py")

pkg = types.ModuleType("smhi_local_testpkg")
pkg.__path__ = [str(ROOT)]
sys.modules["smhi_local_testpkg"] = pkg
sys.modules["smhi_local_testpkg.const"] = const
sys.modules["smhi_local_testpkg.cache"] = cache

spec = importlib.util.spec_from_file_location(
    "smhi_local_testpkg.observation_helpers", ROOT / "observation_helpers.py"
)
assert spec and spec.loader
obs = importlib.util.module_from_spec(spec)
sys.modules["smhi_local_testpkg.observation_helpers"] = obs
spec.loader.exec_module(obs)


def test_round_location_and_station_cache_key():
    assert cache.round_location(58.39123, 13.84567) == (58.3912, 13.8457)
    assert cache.station_cache_key(58.39123, 13.84567, "auto", "123") == "58.3912:13.8457:auto:123"
    assert cache.station_cache_key(58.39123, 13.84567, "", None) == "58.3912:13.8457:"


def test_should_refresh_optional_edge_cases():
    assert cache.should_refresh_optional(None, counter=2, interval=6) is True
    assert cache.should_refresh_optional({}, counter=2, interval=6) is True
    assert cache.should_refresh_optional(
        {"ice_thickness": None}, counter=2, interval=6, has_value_key="ice_thickness"
    ) is True

    prev = {"water_level": 1.2}
    assert cache.should_refresh_optional(prev, counter=1, interval=6) is True
    assert cache.should_refresh_optional(prev, counter=2, interval=6) is False
    assert cache.should_refresh_optional(prev, counter=7, interval=6) is True


def test_cache_map_ignores_broken_entries():
    assert cache.cache_map(None) == {}
    assert cache.cache_map([1, 2]) == {}
    assert cache.cache_map({"ok": {"a": 1}, "bad": "x", 1: {"b": 2}}) == {"ok": {"a": 1}}


def test_restore_cache_state_handles_empty_and_broken_payload():
    empty = cache.restore_cache_state(None)
    assert empty["last_good"] is None
    assert empty["water_station_cache"] == {}
    assert empty["ice_station_cache"] == {}

    broken = cache.restore_cache_state(
        {"last_good": {"nope": 1}, "last_cloud_base": "bad", "water_station_cache": {"k": "v"}}
    )
    assert broken["last_good"] is None
    assert broken["last_cloud_base"] is None
    assert broken["water_station_cache"] == {}

def test_water_and_ice_has_data_helpers():
    assert cache.water_has_data({"water_level": 1.0}) is True
    assert cache.water_has_data({"water_temperature": 2.0}) is True
    assert cache.water_has_data({"wave_height": 0.5}) is True
    assert cache.water_has_data({"water_level": None, "water_temperature": None, "wave_height": None}) is False
    assert cache.water_has_data({}) is False
    assert cache.water_has_data(None) is False

    assert cache.ice_has_data({"ice_thickness": 12.0}) is True
    assert cache.ice_has_data({"ice_thickness": 0}) is True
    assert cache.ice_has_data({"ice_thickness": None}) is False
    assert cache.ice_has_data({}) is False
    assert cache.ice_has_data("nope") is False


def test_build_cache_payload_skips_empty_and_strips_bundles():
    assert (
        cache.build_cache_payload(
            saved_at="now",
            last_good=None,
            last_cloud_base=None,
            last_cloud_top=None,
            water_station_cache={},
            ice_station_cache={},
        )
        is None
    )

    payload = cache.build_cache_payload(
        saved_at="now",
        last_good={"timeSeries": [1], "_bundles": {"x": 1}, "fetched_at": "t"},
        last_cloud_base=100.0,
        last_cloud_top=None,
        water_station_cache={"a": {"station_id": "1"}},
        ice_station_cache={},
    )
    assert payload is not None
    assert "_bundles" not in (payload["last_good"] or {})
    assert payload["last_good"]["timeSeries"] == [1]
    assert payload["water_station_cache"] == {"a": {"station_id": "1"}}

def test_guard_restored_cache_state_ignores_other_location():
    state = {
        "last_good": {"timeSeries": [1], "latitude": 58.39, "longitude": 13.84},
        "last_cloud_base": 100.0,
        "last_cloud_top": 200.0,
        "water_station_cache": {"k": {"station_id": "1"}},
        "ice_station_cache": {"k": {"station_id": "2"}},
        "saved_at": "t",
    }
    cleared, ignored = cache.guard_restored_cache_state(state, current_lat=59.33, current_lon=18.07)
    assert ignored == {"lat": 58.39, "lon": 13.84}
    assert cleared["last_good"] is None
    assert cleared["last_cloud_base"] is None
    assert cleared["last_cloud_top"] is None
    assert cleared["water_station_cache"] == {}
    assert cleared["ice_station_cache"] == {}


def test_guard_restored_cache_state_keeps_same_location():
    state = {
        "last_good": {"timeSeries": [1], "latitude": 58.39123, "longitude": 13.84567},
        "last_cloud_base": 100.0,
        "last_cloud_top": 200.0,
        "water_station_cache": {"k": {"station_id": "1"}},
        "ice_station_cache": {"k": {"station_id": "2"}},
    }
    kept, ignored = cache.guard_restored_cache_state(state, current_lat=58.3912, current_lon=13.8457)
    assert ignored is None
    assert kept == state


def test_guard_restored_cache_state_keeps_when_coords_missing_or_invalid():
    missing = {"last_good": {"timeSeries": [1]}, "water_station_cache": {"k": {"station_id": "1"}}}
    kept, ignored = cache.guard_restored_cache_state(missing, current_lat=58.39, current_lon=13.84)
    assert ignored is None
    assert kept == missing

    invalid = {"last_good": {"timeSeries": [1], "latitude": "bad", "longitude": 13.84}}
    kept2, ignored2 = cache.guard_restored_cache_state(invalid, current_lat=58.39, current_lon=13.84)
    assert ignored2 is None
    assert kept2 == invalid


def test_water_station_id_change_and_alias_cache():
    station_cache: dict = {}
    cache_key, cached = obs.water_cache_lookup(
        water_station_cache=station_cache,
        lat=58.39,
        lon=13.84,
        source="auto",
        manual_id=None,
    )
    assert cached == {}

    result = {
        "station_id": "100",
        "water_station": "A",
        "water_station_distance": 10.0,
        "source": "hydro",
    }
    changed = obs.apply_water_cache_result(
        water_station_cache=station_cache,
        cache_key=cache_key,
        lat=58.39,
        lon=13.84,
        source="auto",
        manual_id=None,
        result=result,
        fetch_source="auto",
    )
    assert changed is True
    assert station_cache["58.39:13.84:auto:"]["station_id"] == "100"
    assert station_cache["58.39:13.84:hydro:"]["station_id"] == "100"  # alias

    changed2 = obs.apply_water_cache_result(
        water_station_cache=station_cache,
        cache_key=cache_key,
        lat=58.39,
        lon=13.84,
        source="auto",
        manual_id=None,
        result=result,
        fetch_source="auto",
    )
    assert changed2 is False

    changed3 = obs.apply_water_cache_result(
        water_station_cache=station_cache,
        cache_key=cache_key,
        lat=58.39,
        lon=13.84,
        source="auto",
        manual_id=None,
        result={**result, "station_id": "200", "water_station": "B"},
        fetch_source="auto",
    )
    assert changed3 is True
    assert station_cache["58.39:13.84:auto:"]["station_id"] == "200"


def test_water_manual_id_does_not_use_cached_and_updates_cache():
    prev = {"water_level": 1.0, "water_temperature": 10.0, "wave_height": None}
    assert obs.water_should_use_cached(manual_id="999", previous=prev, counter=2, interval=6) is False

    station_cache: dict = {}
    key = "58.39:13.84:hydro:999"
    changed = obs.apply_water_cache_result(
        water_station_cache=station_cache,
        cache_key=key,
        lat=58.39,
        lon=13.84,
        source="hydro",
        manual_id="999",
        result={"water_station": "Manual", "water_station_distance": 1.0, "source": "hydro"},
        fetch_source="hydro",
    )
    assert changed is True
    assert station_cache[key]["station_id"] == "999"


def test_resolve_water_fetch_plan_uses_cached_resolution():
    plan = obs.resolve_water_fetch_plan(
        source="auto",
        manual_id=None,
        cached={"source": "ocean", "station_id": "55", "water_station": "S", "water_station_distance": 3.2},
    )
    assert plan["fetch_source"] == "ocean"
    assert plan["station_key"] == "55"

    manual = obs.resolve_water_fetch_plan(source="auto", manual_id="77", cached={"station_id": "55"})
    assert manual["station_key"] == "77"
    assert manual["fetch_source"] == "auto"


def test_resolve_water_fetch_plan_non_auto_without_station_id():
    plan = cache.resolve_water_fetch_plan(source="hydro", manual_id=None, cached={})
    assert plan["fetch_source"] == "hydro"
    assert plan["station_key"] is None
    assert plan["station_name"] is None
    assert plan["station_distance"] is None

def test_station_cache_helpers_available_from_cache_domain():
    # Domain ownership: station-cache branch helpers live in cache.py.
    station_cache: dict = {}
    key, cached = cache.water_cache_lookup(
        water_station_cache=station_cache,
        lat=58.39,
        lon=13.84,
        source="auto",
        manual_id=None,
    )
    assert key == "58.39:13.84:auto:"
    assert cached == {}

    plan = cache.resolve_water_fetch_plan(
        source="auto",
        manual_id=None,
        cached={"source": "hydro", "station_id": "10"},
    )
    assert plan["fetch_source"] == "hydro"
    assert plan["station_key"] == "10"

    assert cache.water_should_use_cached(manual_id=None, previous={"water_level": 1.0}, counter=2, interval=6) is True
    assert cache.ice_should_use_cached(manual_id=None, previous={"ice_thickness": 1.0}, counter=2, interval=6) is True

    changed = cache.apply_ice_cache_result(
        ice_station_cache={},
        cache_key="58.3912:13.8457:",
        manual_id=None,
        result={"station_id": "11", "ice_station": "I1", "ice_station_distance": 9.0},
    )
    assert changed is True

def test_observation_helpers_is_compat_wrapper_for_cache_domain():
    # Compatibility: old import path should expose same functions.
    names = [
        "apply_ice_cache_result",
        "apply_water_cache_result",
        "ice_cache_lookup",
        "ice_should_use_cached",
        "resolve_water_fetch_plan",
        "should_refresh_optional",
        "station_cache_key",
        "water_cache_lookup",
        "water_should_use_cached",
    ]
    for name in names:
        assert getattr(obs, name) is getattr(cache, name)


def test_station_cache_result_noop_when_no_station_id():
    water_cache: dict = {}
    changed = cache.apply_water_cache_result(
        water_station_cache=water_cache,
        cache_key="k",
        lat=58.39,
        lon=13.84,
        source="auto",
        manual_id=None,
        result={"water_station": "X", "water_station_distance": 1.0, "source": "hydro"},
        fetch_source="auto",
    )
    assert changed is False
    assert water_cache == {}

    ice_cache: dict = {}
    changed_ice = cache.apply_ice_cache_result(
        ice_station_cache=ice_cache,
        cache_key="k",
        manual_id=None,
        result={"ice_station": "X", "ice_station_distance": 1.0},
    )
    assert changed_ice is False
    assert ice_cache == {}


def test_ice_cache_lookup_change_and_throttle():
    station_cache: dict = {}
    key, cached = obs.ice_cache_lookup(ice_station_cache=station_cache, lat=58.39, lon=13.84, manual_id=None)
    assert cached == {}
    assert key == "58.39:13.84:"

    assert obs.ice_should_use_cached(manual_id=None, previous={"ice_thickness": 12.0}, counter=2, interval=6) is True
    assert obs.ice_should_use_cached(manual_id=None, previous={"ice_thickness": 12.0}, counter=7, interval=6) is False
    assert obs.ice_should_use_cached(manual_id="1", previous={"ice_thickness": 12.0}, counter=2, interval=6) is False

    changed = obs.apply_ice_cache_result(
        ice_station_cache=station_cache,
        cache_key=key,
        manual_id=None,
        result={"station_id": "11", "ice_station": "I1", "ice_station_distance": 9.0},
    )
    assert changed is True
    changed_same = obs.apply_ice_cache_result(
        ice_station_cache=station_cache,
        cache_key=key,
        manual_id=None,
        result={"station_id": "11", "ice_station": "I1", "ice_station_distance": 9.0},
    )
    assert changed_same is False
