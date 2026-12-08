"""Compatibility wrappers used by coordinator/tests.

Centralizes monkeypatch-friendly wrappers so coordinator can stay focused on
orchestration and HA plumbing.
"""
from __future__ import annotations

from typing import Any

from homeassistant.util import dt as dt_util

from .derived import (
    compute_current as _derived_compute_current,
)
from .derived import (
    compute_derived as _derived_compute_derived,
)
from .derived import (
    compute_sunshine_hours_today as _derived_compute_sunshine_hours_today,
)
from .derived import (
    is_night as _derived_is_night,
)


def is_night(
    dt: Any,
    hass,
    *,
    latitude: float | None = None,
    longitude: float | None = None,
    logger=None,
) -> bool:
    """Night for *this forecast timestamp* (compat wrapper for tests/patching)."""
    try:
        return _derived_is_night(dt, hass, latitude=latitude, longitude=longitude)
    except (TypeError, ValueError, AttributeError, ImportError, RuntimeError) as ex:
        if logger is not None:
            logger.debug("SMHI Local: sun calculation unavailable (%s)", ex)
        hour = dt_util.as_local(dt).hour if dt is not None else dt_util.now().hour
        return hour < 6 or hour >= 21
    except Exception as ex:  # noqa: BLE001
        # Keep a last-resort fallback for unexpected runtime issues.
        if logger is not None:
            logger.debug("SMHI Local: sun calculation unavailable (unexpected: %s)", ex)
        hour = dt_util.as_local(dt).hour if dt is not None else dt_util.now().hour
        return hour < 6 or hour >= 21


def is_night_compat(
    dt: Any,
    hass,
    *,
    latitude: float | None = None,
    longitude: float | None = None,
    logger=None,
    is_night_func=None,
) -> bool:
    """Call monkeypatch-friendly is_night with optional coordinates."""
    fn = is_night_func or is_night
    try:
        return fn(dt, hass, latitude=latitude, longitude=longitude)
    except TypeError:
        return fn(dt, hass)


def sunshine_hours_today(
    series: list[dict[str, Any]],
    hass,
    strang_hours: float | None = None,
    strang_last_hour_end: str | None = None,
    *,
    latitude: float | None = None,
    longitude: float | None = None,
    is_night_func=None,
) -> dict[str, Any]:
    """Estimate today's sunshine hours (compat wrapper for tests/patching)."""
    fn = is_night_func or is_night
    return _derived_compute_sunshine_hours_today(
        series,
        hass,
        strang_hours=strang_hours,
        strang_last_hour_end=strang_last_hour_end,
        is_night_func=lambda dt, h=hass: is_night_compat(
            dt,
            h,
            latitude=latitude,
            longitude=longitude,
            logger=None,
            is_night_func=fn,
        ),
    )


# Backward-compatible aliases.
compute_derived = _derived_compute_derived
compute_current = _derived_compute_current
compute_sunshine_hours_today = _derived_compute_sunshine_hours_today
