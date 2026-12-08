"""Cache helpers for SMHI Local."""
from __future__ import annotations

from typing import Any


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
        }
    last_good = data.get("last_good")
    if not (isinstance(last_good, dict) and last_good.get("timeSeries")):
        last_good = None

    def _f(val: Any) -> float | None:
        try:
            return float(val) if val is not None else None
        except (TypeError, ValueError):
            return None

    return {
        "last_good": last_good,
        "last_cloud_base": _f(data.get("last_cloud_base")),
        "last_cloud_top": _f(data.get("last_cloud_top")),
        "water_station_cache": cache_map(data.get("water_station_cache")),
        "ice_station_cache": cache_map(data.get("ice_station_cache")),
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
) -> dict[str, Any] | None:
    """Build persistent cache payload (without derived bundles)."""
    has_station_cache = bool(water_station_cache or ice_station_cache)
    if (
        last_good is None
        and last_cloud_base is None
        and last_cloud_top is None
        and not has_station_cache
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
    }
