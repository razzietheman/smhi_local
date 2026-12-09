"""SMHI API facade/orchestration.

Forecast/analysis fetches live in api_forecast.py.
Observation/station fetches live in api_observations.py.
This module keeps stable import paths and layer orchestration.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from aiohttp import ClientError

from .api_forecast import (  # noqa: F401
    async_fetch_fire,
    async_fetch_snow1g,
    async_fetch_strang_sunshine_today,
    async_fetch_warnings,
)
from .api_observations import (  # noqa: F401
    _haversine_km,
    _obs_latest_value,
    _obs_nearest_station,
    _obs_station_periods,
    async_fetch_ice,
    async_fetch_water,
)

_LOGGER = logging.getLogger(__name__)


async def async_collect_layers(
    *,
    lat: float,
    lon: float,
    url: str,
    fire_url: str,
    warnings_url: str,
    fetched_at: str,
    empty_fetch_result,
    fetch_snow1g,
    fetch_fire,
    fetch_warnings,
    fetch_water,
    fetch_ice,
    fetch_strang,
    enable_water: bool,
    water_source: str,
    water_station_id: str | None,
    water_source_off: str,
    enable_ice: bool,
    ice_station_id: str | None,
    report_error,
    logger=_LOGGER,
) -> dict[str, Any]:
    """Fetch all SMHI layers and return raw result with per-layer status.

    This function is intentionally orchestration-only; actual HTTP/parsing lives
    in the fetch_* helpers. Coordinator passes bound wrappers so monkeypatching
    coordinator methods still affects behavior.
    """
    result = empty_fetch_result(lat=lat, lon=lon, fetched_at=fetched_at)

    async def _water_task() -> dict[str, Any] | None:
        if not enable_water or water_source == water_source_off:
            return None
        try:
            return await fetch_water(lat, lon, water_source, water_station_id)
        except (ClientError, TimeoutError) as ex:
            report_error("water", f"{type(ex).__name__}: {ex}")
        except (ValueError, TypeError, KeyError) as ex:
            report_error("water", f"{type(ex).__name__}: {ex}")
            logger.warning("SMHI water observations failed: %s", ex)
        return None

    async def _ice_task() -> dict[str, Any] | None:
        if not enable_ice:
            return None
        try:
            return await fetch_ice(lat, lon, ice_station_id)
        except (ClientError, TimeoutError) as ex:
            report_error("ice", f"{type(ex).__name__}: {ex}")
        except (ValueError, TypeError, KeyError) as ex:
            report_error("ice", f"{type(ex).__name__}: {ex}")
            logger.warning("SMHI ice observations failed: %s", ex)
        return None

    snow_task = asyncio.create_task(fetch_snow1g(url))
    fire_task = asyncio.create_task(fetch_fire(fire_url))
    warnings_task = asyncio.create_task(fetch_warnings(warnings_url))
    strang_task = asyncio.create_task(fetch_strang(lat, lon))
    water_task = asyncio.create_task(_water_task())
    ice_task = asyncio.create_task(_ice_task())

    snow, fire, warnings_payload, strang, water, ice = await asyncio.gather(
        snow_task, fire_task, warnings_task, strang_task, water_task, ice_task
    )

    snow_ok = False
    fire_ok = False
    warn_ok = False

    if snow:
        result.update(snow)
        snow_ok = True

    if fire:
        result["fire"] = fire
        fire_ok = True

    if warnings_payload is not None:
        result["warnings"] = warnings_payload
        warn_ok = True

    result["water"] = water
    water_ok = bool(water) and any(
        water.get(key) is not None
        for key in ("water_level", "water_temperature", "wave_height")
    )

    result["ice"] = ice
    ice_ok = bool(ice) and ice.get("ice_thickness") is not None

    # --- STRÅNG sunshine duration (analysis, optional/best-effort) ---
    # Best-effort only: do not preserve yesterday's value on failure.
    result["strang"] = strang

    result["_layer_ok"] = {
        "snow": snow_ok,
        "fire": fire_ok,
        "warnings": warn_ok,
        "water": water_ok,
        "ice": ice_ok,
    }
    return result

