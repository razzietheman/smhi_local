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
from .cache import ice_has_data as _ice_has_data
from .cache import water_has_data as _water_has_data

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
        try:
            return await fetch_water(lat, lon, water_source, water_station_id)
        except (ClientError, TimeoutError) as ex:
            report_error("water", f"{type(ex).__name__}: {ex}")
        except (ValueError, TypeError, KeyError) as ex:
            report_error("water", f"{type(ex).__name__}: {ex}")
            logger.warning("SMHI water observations failed: %s", ex)
        return None

    async def _ice_task() -> dict[str, Any] | None:
        try:
            return await fetch_ice(lat, lon, ice_station_id)
        except (ClientError, TimeoutError) as ex:
            report_error("ice", f"{type(ex).__name__}: {ex}")
        except (ValueError, TypeError, KeyError) as ex:
            report_error("ice", f"{type(ex).__name__}: {ex}")
            logger.warning("SMHI ice observations failed: %s", ex)
        return None

    async def _none() -> None:
        return None

    results = await asyncio.gather(
        fetch_snow1g(url),
        fetch_fire(fire_url),
        fetch_warnings(warnings_url),
        fetch_strang(lat, lon),
        _water_task() if (enable_water and water_source != water_source_off) else _none(),
        _ice_task() if enable_ice else _none(),
        return_exceptions=True,
    )

    def _result_or_none(name: str, value: Any) -> Any:
        if isinstance(value, BaseException):
            report_error(name, f"{type(value).__name__}: {value}")
            logger.warning("SMHI %s layer failed unexpectedly: %s", name, value)
            return None
        return value

    snow = _result_or_none("snow", results[0])
    fire = _result_or_none("fire", results[1])
    warnings_payload = _result_or_none("warnings", results[2])
    strang = _result_or_none("strang", results[3])
    water = _result_or_none("water", results[4])
    ice = _result_or_none("ice", results[5])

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
    water_ok = _water_has_data(water)

    result["ice"] = ice
    ice_ok = _ice_has_data(ice)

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

