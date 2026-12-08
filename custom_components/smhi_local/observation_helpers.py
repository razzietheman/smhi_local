"""Helpers for optional water/ice observation station handling."""
from __future__ import annotations

from typing import Any

from .cache import should_refresh_optional, station_cache_key
from .const import WATER_SOURCE_AUTO, WATER_SOURCE_HYDRO, WATER_SOURCE_OCEAN


def water_cache_lookup(
    *,
    water_station_cache: dict[str, Any],
    lat: float,
    lon: float,
    source: str,
    manual_id: str | None,
) -> tuple[str, dict[str, Any]]:
    """Return cache key and cached entry for a water request."""
    cache_key = station_cache_key(lat, lon, source, manual_id)
    cached = water_station_cache.get(cache_key) or {}
    return cache_key, cached if isinstance(cached, dict) else {}


def water_should_use_cached(
    *,
    manual_id: str | None,
    previous: Any,
    counter: int,
    interval: int = 6,
) -> bool:
    """Whether water fetch can reuse previous data for this poll."""
    if manual_id is not None:
        return False
    if not isinstance(previous, dict):
        return False
    if not any(
        previous.get(k) is not None
        for k in ("water_level", "water_temperature", "wave_height")
    ):
        return False
    return not should_refresh_optional(previous, counter=counter, interval=interval)


def resolve_water_fetch_plan(
    *,
    source: str,
    manual_id: str | None,
    cached: dict[str, Any],
) -> dict[str, Any]:
    """Resolve which source/station to fetch for water observations."""
    fetch_source = source
    station_key = manual_id
    station_name = cached.get("water_station")
    station_distance = cached.get("water_station_distance")

    if not manual_id:
        if source == WATER_SOURCE_AUTO:
            resolved_source = cached.get("source")
            if (
                resolved_source in (WATER_SOURCE_HYDRO, WATER_SOURCE_OCEAN)
                and cached.get("station_id")
            ):
                fetch_source = resolved_source
                station_key = cached.get("station_id")
        elif cached.get("station_id"):
            station_key = cached.get("station_id")

    return {
        "fetch_source": fetch_source,
        "station_key": station_key,
        "station_name": station_name,
        "station_distance": station_distance,
    }


def apply_water_cache_result(
    *,
    water_station_cache: dict[str, Any],
    cache_key: str,
    lat: float,
    lon: float,
    source: str,
    manual_id: str | None,
    result: dict[str, Any],
    fetch_source: str,
) -> bool:
    """Store resolved water station in cache. Returns True when changed."""
    resolved_source = str(result.get("source") or fetch_source)
    station_id = manual_id or result.get("station_id")
    if not station_id:
        return False

    entry = {
        "station_id": station_id,
        "water_station": result.get("water_station"),
        "water_station_distance": result.get("water_station_distance"),
        "source": resolved_source,
    }
    changed = water_station_cache.get(cache_key) != entry
    water_station_cache[cache_key] = entry

    if not manual_id and source != resolved_source:
        alias_key = station_cache_key(lat, lon, resolved_source, None)
        changed = changed or water_station_cache.get(alias_key) != entry
        water_station_cache[alias_key] = entry
    return changed


def ice_cache_lookup(
    *,
    ice_station_cache: dict[str, Any],
    lat: float,
    lon: float,
    manual_id: str | None,
) -> tuple[str, dict[str, Any]]:
    """Return cache key and cached entry for an ice request."""
    cache_key = station_cache_key(lat, lon, "", manual_id)
    cached = ice_station_cache.get(cache_key) or {}
    return cache_key, cached if isinstance(cached, dict) else {}


def ice_should_use_cached(
    *,
    manual_id: str | None,
    previous: Any,
    counter: int,
    interval: int = 6,
) -> bool:
    """Whether ice fetch can reuse previous data for this poll."""
    if manual_id is not None:
        return False
    if not isinstance(previous, dict) or previous.get("ice_thickness") is None:
        return False
    return not should_refresh_optional(
        previous,
        counter=counter,
        interval=interval,
        has_value_key="ice_thickness",
    )


def apply_ice_cache_result(
    *,
    ice_station_cache: dict[str, Any],
    cache_key: str,
    manual_id: str | None,
    result: dict[str, Any],
) -> bool:
    """Store resolved ice station in cache. Returns True when changed."""
    station_id = manual_id or result.get("station_id")
    if not station_id:
        return False
    entry = {
        "station_id": station_id,
        "ice_station": result.get("ice_station"),
        "ice_station_distance": result.get("ice_station_distance"),
    }
    changed = ice_station_cache.get(cache_key) != entry
    ice_station_cache[cache_key] = entry
    return changed
