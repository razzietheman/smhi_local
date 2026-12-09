"""Diagnostics support for SMHI Local."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

_ha_async_redact_data: Callable[[dict[str, Any], set[str]], dict[str, Any]] | None
try:
    from homeassistant.components.diagnostics import async_redact_data as _ha_async_redact_data
except ImportError:  # pragma: no cover
    _ha_async_redact_data = None


def _redact_data(data: dict[str, Any], to_redact: set[str]) -> dict[str, Any]:
    if _ha_async_redact_data is not None:
        return _ha_async_redact_data(data, to_redact)
    redacted: dict[str, Any] = {}
    for key, value in data.items():
        if key in to_redact:
            redacted[key] = "**REDACTED**"
        elif isinstance(value, dict):
            redacted[key] = _redact_data(value, to_redact)
        else:
            redacted[key] = value
    return redacted

TO_REDACT = {
    "latitude",
    "longitude",
    "lat",
    "lon",
    "coordinates",
    "geometry",
    "location",
    "station_id",
    "water_station_id",
    "ice_station_id",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    data = coordinator.source_data if coordinator is not None else {}
    bundles = data.get("_bundles") if isinstance(data, dict) else {}

    return {
        "entry": {
            "data": _redact_data(dict(entry.data), TO_REDACT),
            "options": _redact_data(dict(entry.options), TO_REDACT),
        },
        "coordinator": {
            "last_update_success": getattr(coordinator, "last_update_success", None),
            "data_is_stale": getattr(coordinator, "data_is_stale", None),
            "has_data": bool(data),
            "time_series_count": len((data or {}).get("timeSeries") or []),
            "last_success_at": (data or {}).get("last_success_at"),
            "fetched_at": (data or {}).get("fetched_at"),
            "bundle_keys": sorted(bundles.keys()) if isinstance(bundles, dict) else [],
        },
        "status": _redact_data(
            coordinator.status_bundle() if coordinator is not None else {}, TO_REDACT
        ),
        "meta": _redact_data(
            coordinator.meta_bundle() if coordinator is not None else {}, TO_REDACT
        ),
    }
