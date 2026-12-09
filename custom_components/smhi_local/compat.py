"""Compatibility wrappers/exports for coordinator and tests."""
from __future__ import annotations

from .api import _obs_nearest_station as _obs_nearest_station  # noqa: F401
from .api import async_collect_layers as async_collect_layers  # noqa: F401
from .api import async_fetch_fire as async_fetch_fire  # noqa: F401
from .api import async_fetch_ice as async_fetch_ice  # noqa: F401
from .api import async_fetch_snow1g as async_fetch_snow1g  # noqa: F401
from .api import async_fetch_strang_sunshine_today as async_fetch_strang  # noqa: F401
from .api import async_fetch_warnings as async_fetch_warnings  # noqa: F401
from .api import async_fetch_water as async_fetch_water  # noqa: F401
from .cache import (  # noqa: F401
    build_cache_payload,
    guard_restored_cache_state,
    restore_cache_state,
    round_location,
)
from .derived import _cache_age_minutes as _cache_age_minutes  # noqa: F401
from .derived import _cloud_altitude_from_series as _cloud_altitude_from_series  # noqa: F401
from .derived import _compute_fire as _compute_fire  # noqa: F401
from .derived import _compute_meta as _compute_meta  # noqa: F401
from .derived import _compute_status as _compute_status  # noqa: F401
from .derived import _compute_warnings as _compute_warnings  # noqa: F401
from .derived import _data_is_stale as _data_is_stale  # noqa: F401
from .derived import _normalize_entry as _normalize_entry  # noqa: F401
from .derived import _point_in_geometry as _point_in_geometry  # noqa: F401
from .derived import _point_in_ring as _point_in_ring  # noqa: F401
from .derived import _precip_event_value as _precip_event_value  # noqa: F401
from .derived import _precip_period_text as _precip_period_text  # noqa: F401
from .derived import _sunshine_factor as _sunshine_factor  # noqa: F401
from .derived import _symbol_to_condition as _symbol_to_condition  # noqa: F401
from .derived import compute_bundles as compute_bundles  # noqa: F401
from .derived import compute_current as _derived_compute_current  # noqa: F401
from .derived import compute_derived as _derived_compute_derived  # noqa: F401
from .derived import compute_ice as compute_ice_data  # noqa: F401
from .derived import compute_water as compute_water_data  # noqa: F401
from .derived import empty_fetch_result as empty_fetch_result  # noqa: F401
from .derived import (
    fetch_error_log_decision as fetch_error_log_decision,
)  # noqa: F401
from .derived import nearest_entry as nearest_entry_func  # noqa: F401
from .derived import resolve_fetch_update as resolve_fetch_update  # noqa: F401
from .derived import (
    resolve_observation_options as resolve_observation_options,
)  # noqa: F401
from .derived import (
    resolve_warning_area_filter as resolve_warning_area_filter,
)  # noqa: F401
from .formatting import CONDITION_SV as CONDITION_SV  # noqa: F401
from .formatting import _format_local_time as _format_local_time  # noqa: F401
from .formatting import _relative_when_sv as _relative_when_sv  # noqa: F401
from .formatting import _visibility_text as _visibility_text  # noqa: F401
from .formatting import _wind_direction_sv as _wind_direction_sv  # noqa: F401
from .wrappers import (  # noqa: F401
    compute_current,
    compute_derived,
    compute_sunshine_hours_today,
    is_night,
    is_night_compat,
    sunshine_hours_today,
)

# Backward-compatible aliases.
_compute_derived = compute_derived
_compute_current = compute_current
_compute_sunshine_hours_today = compute_sunshine_hours_today
_derived_compute_sunshine_hours_today = compute_sunshine_hours_today
