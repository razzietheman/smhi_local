"""Tests for SMHI API orchestration helpers."""
from __future__ import annotations

import asyncio
import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "smhi_local"


def _load_api_module():
    # Load api.py with stubbed sibling modules to avoid importing HA via
    # api_forecast/api_observations (which depend on homeassistant.util.dt).
    pkg = types.ModuleType("smhi_local_api_testpkg")
    pkg.__path__ = [str(ROOT)]
    sys.modules["smhi_local_api_testpkg"] = pkg

    for name in ("api_forecast", "api_observations"):
        mod = types.ModuleType(f"smhi_local_api_testpkg.{name}")
        # Minimal symbols imported by api.py
        if name == "api_forecast":
            for fn in (
                "async_fetch_fire",
                "async_fetch_snow1g",
                "async_fetch_strang_sunshine_today",
                "async_fetch_warnings",
            ):
                setattr(mod, fn, lambda *a, **k: None)
        else:
            mod._haversine_km = lambda *a, **k: 0.0
            for fn in (
                "_obs_latest_value",
                "_obs_nearest_station",
                "_obs_station_periods",
                "async_fetch_ice",
                "async_fetch_water",
            ):
                setattr(mod, fn, lambda *a, **k: None)
        sys.modules[f"smhi_local_api_testpkg.{name}"] = mod

    spec = importlib.util.spec_from_file_location("smhi_local_api_testpkg.api", ROOT / "api.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["smhi_local_api_testpkg.api"] = mod
    spec.loader.exec_module(mod)
    return mod


smhi_api = _load_api_module()


def _empty_fetch_result(**kwargs):
    result = {
        "timeSeries": [],
        "fire": None,
        "warnings": [],
        "strang": None,
        "water": None,
        "ice": None,
    }
    result.update(kwargs)
    return result


def test_collect_layers_reports_parse_errors_for_optional_layers():
    errors = []

    async def ok_snow(_url):
        return {"timeSeries": [{"time": "t", "data": {}}]}

    async def ok_fire(_url):
        return {"data": {"fwi": 1}}

    async def ok_warn(_url):
        return []

    async def ok_strang(_lat, _lon):
        return {"strang_sunshine_status": "ok"}

    async def bad_water(*_a, **_k):
        raise ValueError("bad water payload")

    async def bad_ice(*_a, **_k):
        raise KeyError("bad ice payload")

    result = asyncio.run(
        smhi_api.async_collect_layers(
            lat=58.39,
            lon=13.84,
            url="snow",
            fire_url="fire",
            warnings_url="warn",
            fetched_at="now",
            empty_fetch_result=_empty_fetch_result,
            fetch_snow1g=ok_snow,
            fetch_fire=ok_fire,
            fetch_warnings=ok_warn,
            fetch_water=bad_water,
            fetch_ice=bad_ice,
            fetch_strang=ok_strang,
            enable_water=True,
            water_source="auto",
            water_station_id=None,
            water_source_off="off",
            enable_ice=True,
            ice_station_id=None,
            report_error=lambda layer, msg: errors.append((layer, msg)),
        )
    )

    assert result["timeSeries"]
    assert result["water"] is None
    assert result["ice"] is None
    assert ("water", "ValueError: bad water payload") in errors
    assert any(layer == "ice" and msg.startswith("KeyError:") and "bad ice payload" in msg for layer, msg in errors)


def test_collect_layers_skips_disabled_water_and_ice():
    called = {"water": 0, "ice": 0}

    async def ok_snow(_url):
        return {"timeSeries": [{"time": "t", "data": {}}]}

    async def none(*_a, **_k):
        return None

    async def water(*_a, **_k):
        called["water"] += 1
        return {"water_level": 1}

    async def ice(*_a, **_k):
        called["ice"] += 1
        return {"ice_thickness": 1}

    result = asyncio.run(
        smhi_api.async_collect_layers(
            lat=58.39,
            lon=13.84,
            url="snow",
            fire_url="fire",
            warnings_url="warn",
            fetched_at="now",
            empty_fetch_result=_empty_fetch_result,
            fetch_snow1g=ok_snow,
            fetch_fire=none,
            fetch_warnings=none,
            fetch_water=water,
            fetch_ice=ice,
            fetch_strang=none,
            enable_water=False,
            water_source="auto",
            water_station_id=None,
            water_source_off="off",
            enable_ice=False,
            ice_station_id=None,
            report_error=lambda *_a: None,
        )
    )

    assert called == {"water": 0, "ice": 0}
    assert result["water"] is None
    assert result["ice"] is None

def test_collect_layers_reports_network_errors_for_optional_layers():
    errors = []

    async def ok_snow(_url):
        return {"timeSeries": [{"time": "t", "data": {}}]}

    async def none(*_a, **_k):
        return None

    async def timeout_water(*_a, **_k):
        raise TimeoutError("slow")

    async def timeout_ice(*_a, **_k):
        raise TimeoutError("slow ice")

    result = asyncio.run(
        smhi_api.async_collect_layers(
            lat=58.39,
            lon=13.84,
            url="snow",
            fire_url="fire",
            warnings_url="warn",
            fetched_at="now",
            empty_fetch_result=_empty_fetch_result,
            fetch_snow1g=ok_snow,
            fetch_fire=none,
            fetch_warnings=none,
            fetch_water=timeout_water,
            fetch_ice=timeout_ice,
            fetch_strang=none,
            enable_water=True,
            water_source="auto",
            water_station_id=None,
            water_source_off="off",
            enable_ice=True,
            ice_station_id=None,
            report_error=lambda layer, msg: errors.append((layer, msg)),
        )
    )

    assert result["water"] is None
    assert result["ice"] is None
    assert ("water", "TimeoutError: slow") in errors
    assert ("ice", "TimeoutError: slow ice") in errors
