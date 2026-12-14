"""Cache helpers for SMHI Local."""
from __future__ import annotations

from typing import Any

try:
    from .const import WATER_SOURCE_AUTO, WATER_SOURCE_HYDRO, WATER_SOURCE_OCEAN
except ImportError:  # pragma: no cover - standalone test loading
    WATER_SOURCE_AUTO = "auto"
    WATER_SOURCE_HYDRO = "hydro"
    WATER_SOURCE_OCEAN = "ocean"


def round_location(lat: float, lon: float, *, decimals: int = 4) -> tuple[float, float]:
    """Round coordinates for endpoint/cache key stability."""
    return round(float(lat), decimals), round(float(lon), decimals)


def station_cache_key(lat: float, lon: float, source: str = "", manual_id: str | None = None) -> str:
    """Build a stable station-cache key for a rounded location."""
    lat_v, lon_v = round_location(lat, lon)
    if source:
        return f"{lat_v}:{lon_v}:{source}:{manual_id or ''}"
    return f"{lat_v}:{lon_v}:{manual_id or ''}"


def should_refresh_optional(previous: Any, *, counter: int, interval: int = 6, has_value_key: str | None = None) -> bool:
    """Return True when optional observation data should be refreshed.

    Manual selections are handled by caller. For auto selections we refresh on
    first call and then every ``interval`` polls; otherwise keep previous data.
    """
    if not isinstance(previous, dict):
        return True
    has_data = previous.get(has_value_key) is not None if has_value_key else bool(previous)
    if not has_data:
        return True
    return counter % interval == 1


def cache_map(value: Any) -> dict[str, Any]:
    """Return a sanitized mapping of station cache entries."""
    if not isinstance(value, dict):
        return {}
    out: dict[str, Any] = {}
    for key, item in value.items():
        if isinstance(key, str) and isinstance(item, dict):
            out[key] = dict(item)
    return out


def restore_cache_state(data: dict[str, Any] | None) -> dict[str, Any]:
    """Restore persisted coordinator cache state."""
    if not data or not isinstance(data, dict):
        return {
            "last_good": None,
            "last_cloud_base": None,
            "last_cloud_top": None,
            "water_station_cache": {},
            "ice_station_cache": {},
            "sunshine_today_hours": None,
            "sunshine_today_last_sample": None,
            "sunshine_today_date": None,
        }
    last_good = data.get("last_good")
    if not (isinstance(last_good, dict) and last_good.get("timeSeries")):
        last_good = None

    def _f(val: Any) -> float | None:
        try:
            return float(val) if val is not None else None
        except (TypeError, ValueError):
            return None

    sun_hours = _f(data.get("sunshine_today_hours"))
    sun_last = data.get("sunshine_today_last_sample")
    if not isinstance(sun_last, str) or not sun_last:
        sun_last = None
    sun_date = data.get("sunshine_today_date")
    if not isinstance(sun_date, str) or not sun_date:
        sun_date = None

    return {
        "last_good": last_good,
        "last_cloud_base": _f(data.get("last_cloud_base")),
        "last_cloud_top": _f(data.get("last_cloud_top")),
        "water_station_cache": cache_map(data.get("water_station_cache")),
        "ice_station_cache": cache_map(data.get("ice_station_cache")),
        "sunshine_today_hours": sun_hours,
        "sunshine_today_last_sample": sun_last,
        "sunshine_today_date": sun_date,
        "saved_at": data.get("saved_at"),
    }


def build_cache_payload(
    *,
    saved_at: str,
    last_good: dict[str, Any] | None,
    last_cloud_base: float | None,
    last_cloud_top: float | None,
    water_station_cache: dict[str, Any] | None = None,
    ice_station_cache: dict[str, Any] | None = None,
    sunshine_today_hours: float | None = None,
    sunshine_today_last_sample: str | None = None,
    sunshine_today_date: str | None = None,
) -> dict[str, Any] | None:
    """Build persistent cache payload (without derived bundles)."""
    has_station_cache = bool(water_station_cache or ice_station_cache)
    has_sunshine = any(
        v is not None for v in (sunshine_today_hours, sunshine_today_last_sample, sunshine_today_date)
    )
    if (
        last_good is None
        and last_cloud_base is None
        and last_cloud_top is None
        and not has_station_cache
        and not has_sunshine
    ):
        return None
    clean_last_good = (
        {key: value for key, value in last_good.items() if key != "_bundles"}
        if last_good
        else None
    )
    return {
        "saved_at": saved_at,
        "last_good": clean_last_good,
        "last_cloud_base": last_cloud_base,
        "last_cloud_top": last_cloud_top,
        "water_station_cache": water_station_cache or {},
        "ice_station_cache": ice_station_cache or {},
        "sunshine_today_hours": sunshine_today_hours,
        "sunshine_today_last_sample": sunshine_today_last_sample,
        "sunshine_today_date": sunshine_today_date,
    }


def guard_restored_cache_state(
    state: dict[str, Any],
    *,
    current_lat: float,
    current_lon: float,
    decimals: int = 4,
) -> tuple[dict[str, Any], dict[str, float] | None]:
    """Drop restored forecast/station cache when it belongs to another location."""
    last_good = state.get("last_good")
    if not isinstance(last_good, dict):
        return state, None

    lat_raw = last_good.get("latitude")
    lon_raw = last_good.get("longitude")
    try:
        lat = float(lat_raw) if lat_raw is not None else None
        lon = float(lon_raw) if lon_raw is not None else None
    except (TypeError, ValueError):
        return state, None
    if lat is None or lon is None:
        return state, None

    if (
        round(lat, decimals) == round(float(current_lat), decimals)
        and round(lon, decimals) == round(float(current_lon), decimals)
    ):
        return state, None

    cleared = {
        **state,
        "last_good": None,
        "last_cloud_base": None,
        "last_cloud_top": None,
        "water_station_cache": {},
        "ice_station_cache": {},
        "sunshine_today_hours": None,
        "sunshine_today_last_sample": None,
        "sunshine_today_date": None,
    }
    return cleared, {"lat": lat, "lon": lon}


# --- Optional observation/station cache helpers ---


def water_has_data(value: Any) -> bool:
    """Return True when a water observation payload contains any usable value."""
    return isinstance(value, dict) and any(
        value.get(key) is not None
        for key in ("water_level", "water_temperature", "wave_height")
    )


def ice_has_data(value: Any) -> bool:
    """Return True when an ice observation payload contains a usable value."""
    return isinstance(value, dict) and value.get("ice_thickness") is not None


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
    if not water_has_data(previous):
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
    if not ice_has_data(previous):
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
