"""DataUpdateCoordinator for SMHI Local – snow1g fetch, cache, derived fields."""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from aiohttp import ClientSession
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .compat import (  # noqa: F401
    CONDITION_SV,
    _cache_age_minutes,
    _cloud_altitude_from_series,
    _compute_current,
    _compute_derived,
    _compute_fire,
    _compute_meta,
    _compute_status,
    _compute_sunshine_hours_today,
    _compute_warnings,
    _data_is_stale,
    _format_local_time,
    _normalize_entry,
    _obs_nearest_station,
    _point_in_geometry,
    _point_in_ring,
    _precip_event_value,
    _precip_period_text,
    _relative_when_sv,
    _sunshine_factor,
    _symbol_to_condition,
    _visibility_text,
    _wind_direction_sv,
)
from .compat import async_collect_layers as _api_collect_layers
from .compat import async_fetch_fire as _api_fetch_fire
from .compat import async_fetch_ice as _api_fetch_ice
from .compat import async_fetch_snow1g as _api_fetch_snow1g
from .compat import async_fetch_strang as _api_fetch_strang
from .compat import async_fetch_warnings as _api_fetch_warnings
from .compat import async_fetch_water as _api_fetch_water
from .compat import build_cache_payload as _build_cache_payload
from .compat import compute_bundles as _compute_bundles
from .compat import compute_current as _derived_compute_current
from .compat import compute_derived as _derived_compute_derived
from .compat import compute_ice_data as _compute_ice_data
from .compat import compute_water_data as _compute_water_data
from .compat import empty_fetch_result as _empty_fetch_result
from .compat import fetch_error_log_decision as _fetch_error_log_decision
from .compat import guard_restored_cache_state as _guard_restored_cache_state
from .compat import nearest_entry_func as _nearest_entry_func
from .compat import resolve_fetch_update as _resolve_fetch_update
from .compat import resolve_observation_options as _resolve_observation_options
from .compat import resolve_warning_area_filter as _resolve_warning_area_filter
from .compat import restore_cache_state as _restore_cache_state
from .compat import round_location as _round_location
from .const import (
    API_FIRE_URL,
    API_URL,
    API_WARNINGS_URL,
    BAD_VISIBILITY_KM,
    CACHE_MAX_AGE_MINUTES,
    CONF_ENABLE_ICE,
    CONF_ENABLE_WATER,
    CONF_ICE_STATION_ID,
    CONF_LATITUDE,
    CONF_LONGITUDE,
    CONF_UPDATE_INTERVAL,
    CONF_WATER_SOURCE,
    CONF_WATER_STATION_ID,
    DATA_STATUS_CURRENT,
    DATA_STATUS_NONE,
    DATA_STATUS_STALE,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    FETCH_ERROR_LOG_INTERVAL_MINUTES,
    FWI_INDEX_SV,
    GRASSFIRE_SV,
    OBSERVATION_REFRESH_EVERY_N_POLLS,
    STORAGE_VERSION,
    WARNING_AREA_ALL,
    WATER_SOURCE_AUTO,
    WATER_SOURCE_OFF,
)

from .derived_forecast import _precip_type_label as _precip_type_label  # noqa: E402
from .derived_forecast import _snow_share_text as _snow_share_text  # noqa: E402

# Backward-compatible function aliases used by tests/monkeypatching.
from .derived_forecast import accumulate_sunshine_hours as _accumulate_sunshine_hours  # noqa: E402
from .observation_helpers import (
    apply_ice_cache_result,
    apply_water_cache_result,
    ice_cache_lookup,
    ice_should_use_cached,
    resolve_water_fetch_plan,
    water_cache_lookup,
    water_should_use_cached,
)
from .wrappers import (
    is_night as _module_is_night,
)
from .wrappers import (
    is_night_compat as _module_is_night_compat,
)
from .wrappers import (
    sunshine_hours_today as _module_sunshine_hours_today,
)

# Backward-compatible aliases for older imports/patch points.
compute_derived = _compute_derived
compute_current = _compute_current
compute_sunshine_hours_today = _compute_sunshine_hours_today

_LOGGER = logging.getLogger(__name__)


# Thin compatibility aliases: implementation lives in wrappers.py.
# Keep module-level names for monkeypatch/import compatibility.

def _is_night(dt, hass, *, latitude=None, longitude=None):
    return _module_is_night(dt, hass, latitude=latitude, longitude=longitude, logger=_LOGGER)


def _is_night_compat(dt, hass, *, latitude=None, longitude=None):
    return _module_is_night_compat(
        dt,
        hass,
        latitude=latitude,
        longitude=longitude,
        logger=_LOGGER,
        is_night_func=_is_night,
    )


def _sunshine_hours_today(
    series,
    hass,
    strang_hours=None,
    strang_last_hour_end=None,
    *,
    today_observed_hours=None,
    latitude=None,
    longitude=None,
):
    return _module_sunshine_hours_today(
        series,
        hass,
        strang_hours=strang_hours,
        strang_last_hour_end=strang_last_hour_end,
        today_observed_hours=today_observed_hours,
        latitude=latitude,
        longitude=longitude,
        is_night_func=_is_night,
    )

class SmhiLocalCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetch SMHI forecast; keep last good timeSeries on failure."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        session: ClientSession,
    ) -> None:
        """Initialize."""
        interval = entry.options.get(
            CONF_UPDATE_INTERVAL,
            entry.data.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL),
        )
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=interval),
            config_entry=entry,
        )
        self.entry = entry
        self.session = session
        self._last_good: dict[str, Any] | None = None
        # Hold last valid cloud altitudes so history has no gaps on SMHI 9999
        self._last_cloud_base: float | None = None
        self._last_cloud_top: float | None = None
        # Persist cache across HA restarts (.storage/smhi_local.<entry_id>)
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        # Throttle repeated fetch failures so an outage does not flood the log.
        self._last_fetch_error_log: dict[str, Any] = {}
        self._fetch_error_counts: dict[str, int] = {}

        # Cache resolved station choices to avoid station-list lookups on every poll.
        self._water_station_cache: dict[str, Any] = {}
        self._ice_station_cache: dict[str, Any] = {}
        # Sampling throttle for optional water/ice data (poll every 6th).
        self._water_poll_counter = 0
        self._ice_poll_counter = 0
        # Running "sunshine so far today" accumulator (persisted across restarts).
        self._sunshine_today_hours: float | None = None
        self._sunshine_today_last_sample: str | None = None
        self._sunshine_today_date: str | None = None

    @property
    def source_data(self) -> dict[str, Any]:
        """Raw data (live or cached) used as input for all bundles."""
        return self.data or self._last_good or {}

    @property
    def data_is_stale(self) -> bool:
        """Cached forecast older than CACHE_MAX_AGE_MINUTES."""
        return _data_is_stale(self.source_data)

    @property
    def latitude(self) -> float:
        return float(self.entry.data[CONF_LATITUDE])

    @property
    def longitude(self) -> float:
        return float(self.entry.data[CONF_LONGITUDE])

    async def async_load_cache(self) -> None:
        """Restore last_good + cloud holds from disk (survives HA restart)."""
        try:
            data = await self._store.async_load()
        except (OSError, ValueError, TypeError, RuntimeError) as err:
            _LOGGER.warning("SMHI Local: could not load persistent cache (%s)", err)
            return
        state = _restore_cache_state(data)
        current_lat, current_lon = self._resolved_location()
        state, ignored_location = _guard_restored_cache_state(
            state,
            current_lat=current_lat,
            current_lon=current_lon,
            decimals=4,
        )
        if ignored_location is not None:
            _LOGGER.info(
                "SMHI Local: ignoring cached forecast/station cache for different location (%s, %s)",
                ignored_location["lat"],
                ignored_location["lon"],
            )

        last_good = state.get("last_good")
        self._water_station_cache = dict(state.get("water_station_cache") or {})
        self._ice_station_cache = dict(state.get("ice_station_cache") or {})
        if isinstance(last_good, dict):
            self._last_good = last_good
            _LOGGER.info(
                "SMHI Local: restored forecast cache (%s points, saved %s)",
                len(self._last_good.get("timeSeries") or []),
                state.get("saved_at"),
            )
        self._last_cloud_base = state["last_cloud_base"]
        self._last_cloud_top = state["last_cloud_top"]
        sun_hours = state.get("sunshine_today_hours")
        self._sunshine_today_hours = float(sun_hours) if sun_hours is not None else None
        sun_last = state.get("sunshine_today_last_sample")
        self._sunshine_today_last_sample = str(sun_last) if isinstance(sun_last, str) and sun_last else None
        sun_date = state.get("sunshine_today_date")
        self._sunshine_today_date = str(sun_date) if isinstance(sun_date, str) and sun_date else None

    async def async_save_cache(self) -> None:
        """Write last_good + cloud holds to disk (without derived bundles)."""
        payload = _build_cache_payload(
            saved_at=dt_util.utcnow().isoformat(),
            last_good=self._last_good,
            last_cloud_base=self._last_cloud_base,
            last_cloud_top=self._last_cloud_top,
            water_station_cache=self._water_station_cache,
            ice_station_cache=self._ice_station_cache,
            sunshine_today_hours=self._sunshine_today_hours,
            sunshine_today_last_sample=self._sunshine_today_last_sample,
            sunshine_today_date=self._sunshine_today_date,
        )
        if payload is None:
            return
        try:
            delay_save = getattr(self._store, "async_delay_save", None)
            if callable(delay_save):
                delay_save(lambda: payload, 60)
            else:
                await self._store.async_save(payload)
            _LOGGER.debug("SMHI Local: persistent cache save scheduled")
        except (OSError, ValueError, TypeError, RuntimeError) as err:
            _LOGGER.warning("SMHI Local: could not save persistent cache (%s)", err)

    def _has_cached_layer(self, layer: str) -> bool:
        """Return True when a previous good value exists for a failed layer."""
        prev = self._last_good
        if not isinstance(prev, dict):
            return False
        if layer == "snow1g":
            return bool(prev.get("timeSeries"))
        if layer == "fire":
            return prev.get("fire") is not None
        if layer == "warnings":
            return isinstance(prev.get("warnings"), list)
        if layer == "water":
            return isinstance(prev.get("water"), dict) and bool(prev.get("water"))
        if layer == "ice":
            return isinstance(prev.get("ice"), dict) and bool(prev.get("ice"))
        # Best-effort layers (e.g. STRÅNG) have no user-visible stale fallback.
        return False

    @staticmethod
    def _is_transient_fetch_error(reason: str) -> bool:
        reason_l = str(reason or "").lower()
        transient_markers = (
            "http 429",
            "http 502",
            "http 503",
            "http 504",
            "timeout",
            "clienterror",
            "temporarily unavailable",
            "service unavailable",
            "too many requests",
        )
        return any(marker in reason_l for marker in transient_markers)

    def _report_fetch_error(self, layer: str, reason: str) -> None:
        """Log a fetch failure concisely, throttled per data layer."""
        decision = _fetch_error_log_decision(
            last=self._last_fetch_error_log.get(layer),
            count=self._fetch_error_counts.get(layer, 0),
            now=dt_util.utcnow(),
            interval_minutes=FETCH_ERROR_LOG_INTERVAL_MINUTES,
        )
        self._last_fetch_error_log[layer] = decision["last"]
        self._fetch_error_counts[layer] = decision["count"]
        has_cache = self._has_cached_layer(layer)
        transient = self._is_transient_fetch_error(reason)
        best_effort = layer in {"strang"}

        if not decision["should_warn"]:
            _LOGGER.debug("SMHI %s: %s (throttled)", layer, reason)
            return

        hidden = int(decision["hidden"])
        suffix = f" ({hidden} more failed attempts)" if hidden else ""
        if transient and has_cache:
            _LOGGER.debug(
                "SMHI %s: tillfälligt fel (%s), använder cache%s",
                layer,
                reason,
                suffix,
            )
            return

        if transient and best_effort:
            _LOGGER.debug(
                "SMHI %s: tillfälligt fel (%s), ingen cache%s",
                layer,
                reason,
                suffix,
            )
            return

        if transient:
            _LOGGER.warning(
                "SMHI %s: tillfälligt fel (%s), ingen cache att använda%s",
                layer,
                reason,
                suffix,
            )
            return

        _LOGGER.warning("SMHI %s: %s%s", layer, reason, suffix)

    def _nearest_entry(
        self, series: list[dict[str, Any]]
    ) -> dict[str, Any] | None:
        """Pick timeSeries entry closest to now."""
        return _nearest_entry_func(series, dt_util.now().timestamp())

    def _cached_bundle(self, name: str, compute) -> dict[str, Any]:
        """Return a bundle computed once per coordinator update."""
        data = self.source_data
        bundles = data.get("_bundles")
        if isinstance(bundles, dict):
            cached = bundles.get(name)
            if isinstance(cached, dict):
                return cached

        bundle = compute(data)

        # Store for reuse when called outside finalize() or by multiple entities.
        if isinstance(data, dict) and isinstance(bundle, dict):
            if not isinstance(bundles, dict):
                bundles = {}
                data["_bundles"] = bundles
            bundles.setdefault(name, bundle)
        return bundle

    def current_bundle(self) -> dict[str, Any]:
        """Current values + condition from nearest point."""
        return self._cached_bundle("current", self._compute_current)

    def _compute_current(self, data: dict[str, Any]) -> dict[str, Any]:
        """Compute current values + condition from nearest point."""
        series = data.get("timeSeries") or []
        entry = self._nearest_entry(series)
        bundle, new_base, new_top = _derived_compute_current(
            series,
            entry,
            hass=self.hass,
            now_ts=dt_util.now().timestamp(),
            last_cloud_base=self._last_cloud_base,
            last_cloud_top=self._last_cloud_top,
            is_night_func=lambda dt, h=self.hass: _is_night_compat(
                dt, h, latitude=self.latitude, longitude=self.longitude
            ),
            condition_sv=CONDITION_SV,
            wind_direction_sv=_wind_direction_sv,
        )
        self._last_cloud_base = new_base
        self._last_cloud_top = new_top
        return bundle

    def derived_bundle(self) -> dict[str, Any]:
        """Scan future series for next precip, 12h sum, thunder, bad visibility."""
        return self._cached_bundle("derived", self._compute_derived)

    def _accumulate_sunshine(self, series: list[dict[str, Any]]) -> dict[str, Any]:
        """Advance the running 'sunshine so far today' estimate.

        Uses the nearest forecast point's cloud/symbol to estimate how much of
        the elapsed interval since the previous poll had direct sun. The total
        is monotonic during the local day and resets at midnight.
        """
        now = dt_util.now()
        local_now = dt_util.as_local(now)
        today = local_now.date()
        today_key = today.isoformat()

        stored_date = getattr(self, "_sunshine_today_date", None)
        stored_hours = getattr(self, "_sunshine_today_hours", None)
        stored_last = getattr(self, "_sunshine_today_last_sample", None)
        last_sample = None
        if isinstance(stored_last, str) and stored_last:
            last_sample = dt_util.parse_datetime(stored_last)

        entry = self._nearest_entry(series)
        point_data = (entry or {}).get("data") or {}
        factor = _sunshine_factor(point_data) if point_data else 0.0
        daylight_fraction = 0.0
        if not _is_night_compat(now, self.hass, latitude=self.latitude, longitude=self.longitude):
            daylight_fraction = 1.0

        result = _accumulate_sunshine_hours(
            now=now,
            total_hours=stored_hours if stored_date == today_key else 0.0,
            last_sample=last_sample if stored_date == today_key else None,
            sample_date=today if stored_date == today_key else None,
            factor=factor,
            daylight_fraction=daylight_fraction,
        )

        new_hours = float(result.get("hours") or 0.0)
        new_last = result.get("last_sample")
        new_last_iso = new_last.isoformat() if new_last else None
        changed = (
            stored_date != today_key
            or stored_last != new_last_iso
            or round(float(stored_hours or 0.0), 6) != round(new_hours, 6)
        )
        self._sunshine_today_hours = new_hours
        self._sunshine_today_last_sample = new_last_iso
        self._sunshine_today_date = today_key
        if changed:
            hass = getattr(self, "hass", None)
            async_create_task = getattr(hass, "async_create_task", None)
            if callable(async_create_task):
                async_create_task(self.async_save_cache())
        return {
            "sunshine_today_hours": self._sunshine_today_hours,
            "sunshine_today_last_sample": self._sunshine_today_last_sample,
            "sunshine_today_date": self._sunshine_today_date,
        }

    def _compute_derived(self, data: dict[str, Any]) -> dict[str, Any]:
        """Compute derived sensors from the full timeSeries."""
        series = data.get("timeSeries") or []
        strang = data.get("strang") or {}
        sun_state = self._accumulate_sunshine(series)
        if isinstance(data, dict):
            data.update({k: v for k, v in sun_state.items() if k.startswith("sunshine_today_")})
        return _derived_compute_derived(
            series,
            hass=self.hass,
            strang_hours=strang.get("strang_sunshine_today_hours"),
            strang_last_hour_end=strang.get("strang_last_hour_end"),
            today_observed_hours=sun_state.get("sunshine_today_hours"),
            sunshine_hours_today_func=lambda series_, hass_, strang_hours=None, strang_last_hour_end=None, today_observed_hours=None: _sunshine_hours_today(
                series_,
                hass_,
                strang_hours,
                strang_last_hour_end,
                today_observed_hours=today_observed_hours,
                latitude=self.latitude,
                longitude=self.longitude,
            ),
            now_ts=dt_util.now().timestamp(),
            bad_visibility_km=BAD_VISIBILITY_KM,
            format_local_time=_format_local_time,
            visibility_text=_visibility_text,
            relative_when_sv=_relative_when_sv,
        )

    def _finalize(self, data: dict[str, Any]) -> dict[str, Any]:
        """Compute all entity bundles once, after every layer is resolved."""
        data["_bundles"] = _compute_bundles(
            data,
            {
                "current": self._compute_current,
                "derived": self._compute_derived,
                "meta": self._compute_meta,
                "fire": self._compute_fire,
                "warnings": self._compute_warnings,
                "water": self._compute_water,
                "ice": self._compute_ice,
                "status": self._compute_status,
            },
        )
        return data

    def _water_observation_options(self) -> dict[str, Any]:
        """Resolve enabled/source/station for optional water observations."""
        return _resolve_observation_options(
            dict(self.entry.options),
            enable_key=CONF_ENABLE_WATER,
            source_key=CONF_WATER_SOURCE,
            station_key=CONF_WATER_STATION_ID,
            default_source=WATER_SOURCE_AUTO,
        )

    def _ice_observation_options(self) -> dict[str, Any]:
        """Resolve enabled/station for optional ice observations."""
        return _resolve_observation_options(
            dict(self.entry.options),
            enable_key=CONF_ENABLE_ICE,
            station_key=CONF_ICE_STATION_ID,
        )

    async def _async_collect_layers(self, lat: float, lon: float) -> dict[str, Any]:
        """Fetch all layers and return a raw result with per-layer status."""
        water_opts = self._water_observation_options()
        ice_opts = self._ice_observation_options()
        return await _api_collect_layers(
            lat=lat,
            lon=lon,
            url=API_URL.format(lat=lat, lon=lon),
            fire_url=API_FIRE_URL.format(lat=lat, lon=lon),
            warnings_url=API_WARNINGS_URL,
            fetched_at=dt_util.now().isoformat(),
            empty_fetch_result=_empty_fetch_result,
            fetch_snow1g=self._async_fetch_snow1g,
            fetch_fire=self._async_fetch_fire,
            fetch_warnings=self._async_fetch_warnings,
            fetch_water=self._async_fetch_water,
            fetch_ice=self._async_fetch_ice,
            fetch_strang=self._async_fetch_strang_sunshine_today,
            enable_water=bool(water_opts["enabled"]),
            water_source=str(water_opts["source"] or WATER_SOURCE_AUTO),
            water_station_id=water_opts["station_id"],
            water_source_off=WATER_SOURCE_OFF,
            enable_ice=bool(ice_opts["enabled"]),
            ice_station_id=ice_opts["station_id"],
            report_error=self._report_fetch_error,
            logger=_LOGGER,
        )

    def _resolved_location(self) -> tuple[float, float]:
        """Rounded lat/lon used for SMHI endpoints and cache keys."""
        return _round_location(self.latitude, self.longitude, decimals=4)

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch all layers; preserve last good per layer on failure."""
        lat, lon = self._resolved_location()

        result = await self._async_collect_layers(lat, lon)

        # --- Resolve every layer independently, keeping the last good value ---
        final = _resolve_fetch_update(
            previous=self._last_good,
            result=result,
            lat=lat,
            lon=lon,
        )
        if final is None:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="forecast_unavailable",
            )

        return await self._async_store_final(final)

    async def _async_store_final(self, final: dict[str, Any]) -> dict[str, Any]:
        """Finalize, persist and return the resolved coordinator result."""
        self._last_good = self._finalize(final)
        await self.async_save_cache()
        return self._last_good

    def meta_bundle(self) -> dict[str, Any]:
        """Forecast metadata for sensors."""
        return self._cached_bundle("meta", self._compute_meta)

    def _compute_meta(self, data: dict[str, Any]) -> dict[str, Any]:
        """Compute forecast metadata."""
        return _compute_meta(data, format_local_time=_format_local_time)

    def fire_bundle(self) -> dict[str, Any]:
        """Fire weather indices for nearest day."""
        return self._cached_bundle("fire", self._compute_fire)

    def _compute_fire(self, data: dict[str, Any]) -> dict[str, Any]:
        """Compute fire weather indices."""
        return _compute_fire(data, fwi_index_sv=FWI_INDEX_SV, grassfire_sv=GRASSFIRE_SV)

    def _warning_area_filter(self) -> str | None:
        """Optional name filter. None = geometry-only (default). 'all' = no filter."""
        return _resolve_warning_area_filter(
            dict(self.entry.options),
            dict(self.entry.data),
            warning_area_all=WARNING_AREA_ALL,
        )

    def warnings_bundle(self) -> dict[str, Any]:
        """IBWW warnings relevant to the configured point."""
        return self._cached_bundle("warnings", self._compute_warnings)

    def _compute_warnings(self, data: dict[str, Any]) -> dict[str, Any]:
        """Filter IBWW warnings."""
        return _compute_warnings(
            data,
            lat=float(self.latitude),
            lon=float(self.longitude),
            area_opt=self._warning_area_filter(),
            warning_area_all=WARNING_AREA_ALL,
        )

    async def _async_fetch_snow1g(self, url: str) -> dict[str, Any] | None:
        """Fetch SMHI snow1g forecast."""
        return await _api_fetch_snow1g(
            self.session,
            url,
            normalize_entry=_normalize_entry,
            report_error=self._report_fetch_error,
            logger=_LOGGER,
        )

    async def _async_fetch_fire(self, url: str) -> dict[str, Any] | None:
        """Fetch SMHI fwif1g fire weather."""
        return await _api_fetch_fire(
            self.session,
            url,
            report_error=self._report_fetch_error,
            logger=_LOGGER,
        )

    async def _async_fetch_warnings(self, url: str) -> list[dict[str, Any]] | None:
        """Fetch SMHI IBWW warnings."""
        return await _api_fetch_warnings(
            self.session,
            url,
            report_error=self._report_fetch_error,
            logger=_LOGGER,
        )

    async def _async_fetch_strang_sunshine_today(self, lat: Any = None, lon: Any = None) -> dict[str, Any]:
        """Fetch SMHI STRÅNG sunshine duration for today.

        Backward compatible signature:
        - (session) for older tests/callers
        - (lat, lon) for internal coordinator calls
        """
        session = self.session
        if lon is None:
            # Old signature: (session)
            if lat is not None:
                session = lat
            lat_v = round(self.latitude, 2)
            lon_v = round(self.longitude, 2)
        else:
            lat_v = round(float(lat), 2)
            lon_v = round(float(lon), 2)
        return await _api_fetch_strang(
            session,
            lat_v,
            lon_v,
            report_error=self._report_fetch_error,
            logger=_LOGGER,
        )

    async def _async_fetch_observation(
        self,
        *,
        layer: str,
        manual_id: str | None,
        previous: Any,
        counter_name: str,
        cache_lookup,
        should_use_cached,
        fetch,
        apply_cache_result,
    ) -> dict[str, Any]:
        """Shared cache/throttle/fetch flow for optional observation layers."""
        cache_key, cached = cache_lookup()

        if manual_id is None:
            setattr(self, counter_name, int(getattr(self, counter_name)) + 1)
            if should_use_cached(previous=previous, counter=getattr(self, counter_name)):
                return previous

        result = await fetch(cached=cached)
        if apply_cache_result(cache_key=cache_key, result=result):
            await self.async_save_cache()
        return result

    async def _async_fetch_water(
        self,
        lat: float,
        lon: float,
        source: str,
        manual_id: str | None,
    ) -> dict[str, Any]:
        """Resolve nearest hydro/ocean station and latest readings."""
        previous = (self._last_good or {}).get("water") if isinstance(self._last_good, dict) else None
        plan_holder: dict[str, Any] = {}

        async def _fetch(*, cached: dict[str, Any]) -> dict[str, Any]:
            plan = resolve_water_fetch_plan(source=source, manual_id=manual_id, cached=cached)
            plan_holder["plan"] = plan
            return await _api_fetch_water(
                self.session,
                lat,
                lon,
                plan["fetch_source"],
                manual_id,
                station_key=plan["station_key"],
                station_name=plan["station_name"],
                station_distance=plan["station_distance"],
            )

        return await self._async_fetch_observation(
            layer="water",
            manual_id=manual_id,
            previous=previous,
            counter_name="_water_poll_counter",
            cache_lookup=lambda: water_cache_lookup(
                water_station_cache=self._water_station_cache,
                lat=lat,
                lon=lon,
                source=source,
                manual_id=manual_id,
            ),
            should_use_cached=lambda *, previous, counter: water_should_use_cached(
                manual_id=manual_id,
                previous=previous,
                counter=counter,
                interval=OBSERVATION_REFRESH_EVERY_N_POLLS,
            ),
            fetch=_fetch,
            apply_cache_result=lambda *, cache_key, result: apply_water_cache_result(
                water_station_cache=self._water_station_cache,
                cache_key=cache_key,
                lat=lat,
                lon=lon,
                source=source,
                manual_id=manual_id,
                result=result,
                fetch_source=(plan_holder.get("plan") or {}).get("fetch_source", source),
            ),
        )

    def water_bundle(self) -> dict[str, Any]:
        """Latest water observation fields for sensors."""
        return self._cached_bundle("water", self._compute_water)

    def _compute_water(self, data: dict[str, Any]) -> dict[str, Any]:
        """Compute water observation fields."""
        return _compute_water_data(data)

    async def _async_fetch_ice(
        self, lat: float, lon: float, manual_id: str | None
    ) -> dict[str, Any]:
        """Ice thickness from hydroobs (param 7); seasonal archive data."""
        previous = (self._last_good or {}).get("ice") if isinstance(self._last_good, dict) else None
        return await self._async_fetch_observation(
            layer="ice",
            manual_id=manual_id,
            previous=previous,
            counter_name="_ice_poll_counter",
            cache_lookup=lambda: ice_cache_lookup(
                ice_station_cache=self._ice_station_cache,
                lat=lat,
                lon=lon,
                manual_id=manual_id,
            ),
            should_use_cached=lambda *, previous, counter: ice_should_use_cached(
                manual_id=manual_id,
                previous=previous,
                counter=counter,
                interval=OBSERVATION_REFRESH_EVERY_N_POLLS,
            ),
            fetch=lambda *, cached: _api_fetch_ice(
                self.session,
                lat,
                lon,
                manual_id,
                station_key=cached.get("station_id") if not manual_id else None,
                station_name=cached.get("ice_station"),
                station_distance=cached.get("ice_station_distance"),
            ),
            apply_cache_result=lambda *, cache_key, result: apply_ice_cache_result(
                ice_station_cache=self._ice_station_cache,
                cache_key=cache_key,
                manual_id=manual_id,
                result=result,
            ),
        )

    def ice_bundle(self) -> dict[str, Any]:
        return self._cached_bundle("ice", self._compute_ice)

    def _compute_ice(self, data: dict[str, Any]) -> dict[str, Any]:
        """Compute ice observation fields."""
        return _compute_ice_data(data)

    def status_bundle(self) -> dict[str, Any]:
        """Freshness/status for the dedicated status sensor."""
        return self._cached_bundle("status", self._compute_status)

    def _compute_status(self, data: dict[str, Any]) -> dict[str, Any]:
        """Compute data status, age and original success timestamps."""
        return _compute_status(
            data,
            data_status_current=DATA_STATUS_CURRENT,
            data_status_stale=DATA_STATUS_STALE,
            data_status_none=DATA_STATUS_NONE,
            cache_max_age_minutes=CACHE_MAX_AGE_MINUTES,
            format_local_time=_format_local_time,
        )

