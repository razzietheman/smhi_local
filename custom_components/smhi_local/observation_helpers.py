"""Helpers for optional water/ice observation station handling.

Compatibility wrapper: implementations live in cache.py (domain module).
"""
from __future__ import annotations

from .cache import (  # noqa: F401
    apply_ice_cache_result,
    apply_water_cache_result,
    ice_cache_lookup,
    ice_should_use_cached,
    resolve_water_fetch_plan,
    should_refresh_optional,
    station_cache_key,
    water_cache_lookup,
    water_should_use_cached,
)

__all__ = [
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
