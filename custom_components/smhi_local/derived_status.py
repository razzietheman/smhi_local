"""Pure derived/helper functions for SMHI Local."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .cache import build_cache_payload as _build_cache_payload
from .cache import restore_cache_state as _restore_cache_state
from .const import (
    CACHE_MAX_AGE_MINUTES,
)

build_cache_payload = _build_cache_payload
restore_cache_state = _restore_cache_state

# Wsymb2 → precip type label
_SYMBOL_PRECIP = {
    **{s: "Regnskurar" for s in (8, 9, 10)},
    11: "Åskskurar",
    **{s: "Snöblandade skurar" for s in (12, 13, 14)},
    **{s: "Snöskurar" for s in (15, 16, 17)},
    **{s: "Regn" for s in (18, 19, 20)},
    21: "Åska",
    **{s: "Snöblandat regn" for s in (22, 23, 24)},
    **{s: "Snö" for s in (25, 26, 27)},
}


def _data_is_stale(
    data: dict[str, Any] | None,
    *,
    max_age_minutes: int = CACHE_MAX_AGE_MINUTES,
) -> bool:
    """True when no forecast exists or the last successful fetch is too old."""
    if not data or not data.get("timeSeries"):
        return True
    stamp = data.get("last_success_at") or data.get("fetched_at")
    if not stamp:
        return True
    dt = dt_util.parse_datetime(stamp)
    if dt is None:
        return True
    try:
        age = (dt_util.utcnow() - dt_util.as_utc(dt)).total_seconds()
    except (TypeError, ValueError, OverflowError):
        return True
    return age > max_age_minutes * 60

def _cache_age_minutes(data: dict[str, Any] | None) -> int | None:
    """Age of the last successful forecast fetch, in whole minutes."""
    if not data:
        return None
    stamp = data.get("last_success_at") or data.get("fetched_at")
    dt = dt_util.parse_datetime(stamp) if stamp else None
    if dt is None:
        return None
    try:
        return max(0, int((dt_util.utcnow() - dt_util.as_utc(dt)).total_seconds() // 60))
    except (TypeError, ValueError, OverflowError):
        return None

def fetch_error_log_decision(
    *,
    last: Any,
    count: int,
    now: Any,
    interval_minutes: int,
) -> dict[str, Any]:
    """Decide whether a repeated fetch failure should be logged as warning."""
    next_count = int(count) + 1
    if last is not None and (now - last) < timedelta(minutes=interval_minutes):
        return {
            "should_warn": False,
            "hidden": 0,
            "last": last,
            "count": next_count,
        }
    return {
        "should_warn": True,
        "hidden": next_count - 1,
        "last": now,
        "count": 0,
    }

def _compute_meta(data: dict[str, Any], *, format_local_time) -> dict[str, Any]:
    """Compute forecast metadata."""
    created = data.get("createdTime")
    ref = data.get("referenceTime")
    geom = data.get("geometry") or {}
    coords = None
    try:
        c0 = geom.get("coordinates")
        # snow1g: [lon, lat] ; fire sometimes [[lon, lat]]
        if c0 and isinstance(c0[0], (int, float)):
            coords = c0
        elif c0 and isinstance(c0[0], (list, tuple)):
            coords = c0[0]
    except (TypeError, IndexError, KeyError):
        coords = None
    grid = None
    if coords and len(coords) >= 2:
        grid = f"{float(coords[1]):.4f}, {float(coords[0]):.4f}"
    return {
        "forecast_created": format_local_time(created) if created else None,
        "forecast_reference": format_local_time(ref) if ref else None,
        "grid_point": grid,
    }

def _compute_fire(data: dict[str, Any], *, fwi_index_sv: dict[int, str], grassfire_sv: dict[int, str]) -> dict[str, Any]:
    """Compute fire weather indices."""
    fire = data.get("fire") or {}
    d = dict(fire.get("data") or {})
    fwi_raw = d.get("fwiindex")
    try:
        idx = int(float(fwi_raw)) if fwi_raw is not None else -1
    except (TypeError, ValueError):
        idx = -1
    grass_raw = d.get("grassfire")
    try:
        gf = int(float(grass_raw)) if grass_raw is not None else -1
    except (TypeError, ValueError):
        gf = -1
    d["fwi_index_sv"] = fwi_index_sv.get(idx, f"Okänd ({idx})")
    d["grassfire_sv"] = grassfire_sv.get(gf, f"Okänd ({gf})")
    return d

def compute_status(
    data: dict[str, Any],
    *,
    data_status_current: str,
    data_status_stale: str,
    data_status_none: str,
    cache_max_age_minutes: int,
    format_local_time,
) -> dict[str, Any]:
    """Compute data status, age and original success timestamps."""
    if not data.get("timeSeries"):
        status = data_status_none
    elif _data_is_stale(data, max_age_minutes=cache_max_age_minutes):
        status = data_status_stale
    else:
        status = data_status_current
    return {
        "data_status": status,
        "data_status_last_success": format_local_time(data.get("last_success_at")),
        "data_status_fetched_at": format_local_time(data.get("fetched_at")),
        "data_status_age_minutes": _cache_age_minutes(data),
        "data_status_ttl_minutes": cache_max_age_minutes,
        "data_status_last_success_iso": data.get("last_success_at"),
        "data_status_fetched_at_iso": data.get("fetched_at"),
    }


# Backward-compatible alias
_compute_status = compute_status

def compute_bundles(data: dict[str, Any], compute_map: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Compute and store all entity bundles once per coordinator update."""
    return {name: fn(data) for name, fn in compute_map.items()}

def empty_fetch_result(*, lat: float, lon: float, fetched_at: str) -> dict[str, Any]:
    """Build the initial result skeleton for a coordinator update."""
    return {
        "timeSeries": [],
        "fetched_at": fetched_at,
        "latitude": lat,
        "longitude": lon,
        "createdTime": None,
        "referenceTime": None,
        "geometry": None,
        "fire": None,
        "warnings": [],
        "last_success_at": None,
    }

def merge_fetch_result(
    *,
    previous: dict[str, Any] | None,
    result: dict[str, Any],
    snow_ok: bool,
    layer_ok: dict[str, bool],
    lat: float,
    lon: float,
) -> dict[str, Any] | None:
    """Merge a new fetch result with previous cache.

    Returns the final data dict, or None when forecast failed and there is no
    previous cache to fall back to.
    """
    previous = dict(previous or {})
    for key, ok in layer_ok.items():
        if ok:
            result[f"last_{key}_success_at"] = result["fetched_at"]
        else:
            result[key] = previous.get(key, result.get(key))
            result[f"last_{key}_success_at"] = previous.get(f"last_{key}_success_at")

    if snow_ok:
        final = dict(result)
        final["last_success_at"] = result["fetched_at"]
        return final

    if not previous:
        return None
    final = dict(previous)
    for key, ok in layer_ok.items():
        if ok:
            final[key] = result[key]
            final[f"last_{key}_success_at"] = result[f"last_{key}_success_at"]
    # STRÅNG is best-effort and date-specific; never carry old values.
    final["strang"] = result.get("strang")
    # last_success_at deliberately stays at the last snow1g success.
    final["fetched_at"] = result["fetched_at"]
    final["latitude"] = lat
    final["longitude"] = lon
    return final

def resolve_fetch_update(
    *,
    previous: dict[str, Any] | None,
    result: dict[str, Any],
    lat: float,
    lon: float,
) -> dict[str, Any] | None:
    """Resolve a collected layer result into final coordinator data.

    Pops `_layer_ok` from *result* (same contract as coordinator fetch flow).
    Returns None when forecast failed and there is no previous cache.
    """
    layer_ok = result.pop("_layer_ok")
    snow_ok = bool(layer_ok.get("snow"))
    return merge_fetch_result(
        previous=previous,
        result=result,
        snow_ok=snow_ok,
        layer_ok={k: bool(v) for k, v in layer_ok.items() if k != "snow"},
        lat=lat,
        lon=lon,
    )

def compute_water(data: dict[str, Any]) -> dict[str, Any]:
    """Compute water observation fields."""
    return dict(data.get("water") or {})

def compute_ice(data: dict[str, Any]) -> dict[str, Any]:
    """Compute ice observation fields."""
    return dict(data.get("ice") or {})

def resolve_observation_options(
    options: dict[str, Any],
    *,
    enable_key: str,
    source_key: str | None = None,
    station_key: str,
    default_source: str | None = None,
) -> dict[str, Any]:
    """Resolve common observation options from config entry options."""
    enabled = bool(options.get(enable_key, False))
    source = options.get(source_key, default_source) if source_key else None
    station_id = str(options.get(station_key) or "").strip() or None
    return {"enabled": enabled, "source": source, "station_id": station_id}
