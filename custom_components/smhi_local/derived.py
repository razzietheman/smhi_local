"""Pure derived/helper functions for SMHI Local.

Compatibility facade; implementation split by domain.
"""
from __future__ import annotations

from .cache import build_cache_payload, guard_restored_cache_state, restore_cache_state  # noqa: F401
from .derived_forecast import (  # noqa: F401
    _as_float,
    _cloud_altitude_from_series,
    _cloud_type,
    _feels_like,
    _normalize_entry,
    _precip_event_value,
    _precip_period_text,
    _precip_type_label,
    _snow_share_text,
    _sunshine_factor,
    _symbol_to_condition,
    _valid_cloud_altitude,
    compute_current,
    compute_derived,
    SUNSHINE_TRACK_MAX_GAP_S,
    compute_sunshine_hours_today,
    is_night,
    update_sunshine_history,
    nearest_entry,
    round_location,
)
from .derived_status import (  # noqa: F401
    _cache_age_minutes,
    _compute_fire,
    _compute_meta,
    _compute_status,
    _data_is_stale,
    compute_bundles,
    compute_ice,
    compute_water,
    empty_fetch_result,
    fetch_error_log_decision,
    merge_fetch_result,
    resolve_fetch_update,
    resolve_observation_options,
)
from .derived_warnings import (  # noqa: F401
    _compute_warnings,
    _point_in_geometry,
    _point_in_ring,
    resolve_warning_area_filter,
)
