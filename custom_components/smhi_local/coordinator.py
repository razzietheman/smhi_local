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

from .api import (
    _obs_nearest_station as _obs_nearest_station,
)
from .api import (
    async_collect_layers as _api_collect_layers,
)
from .api import (
    async_fetch_fire as _api_fetch_fire,
)
from .api import (
    async_fetch_ice as _api_fetch_ice,
)
from .api import (
    async_fetch_snow1g as _api_fetch_snow1g,
)
from .api import (
    async_fetch_strang_sunshine_today as _api_fetch_strang,
)
from .api import (
    async_fetch_warnings as _api_fetch_warnings,
)
from .api import (
    async_fetch_water as _api_fetch_water,
)
from .cache import (
    build_cache_payload as _build_cache_payload,
)
from .cache import (
    restore_cache_state as _restore_cache_state,
)
from .cache import (
    round_location as _round_location,
)
from .cache import (
    should_refresh_optional as _should_refresh_optional,
)
from .cache import (
    station_cache_key as _station_cache_key,
)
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
    STORAGE_VERSION,
    WARNING_AREA_ALL,
    WATER_SOURCE_AUTO,
    WATER_SOURCE_HYDRO,
    WATER_SOURCE_OCEAN,
    WATER_SOURCE_OFF,
)
from .derived import (
    _cache_age_minutes as _cache_age_minutes,
)
from .derived import (
    _cloud_altitude_from_series as _cloud_altitude_from_series,
)
from .derived import (
    _compute_fire,
    _compute_meta,
    _compute_status,
    _compute_warnings,
    _data_is_stale,
    _normalize_entry,
)
from .derived import (
    _point_in_geometry as _point_in_geometry,
)
from .derived import (
    _point_in_ring as _point_in_ring,
)
from .derived import (
    _precip_event_value as _precip_event_value,
)
from .derived import (
    _precip_period_text as _precip_period_text,
)
from .derived import (
    _sunshine_factor as _sunshine_factor,
)
from .derived import (
    _symbol_to_condition as _symbol_to_condition,
)
from .derived import (
    compute_bundles as _compute_bundles,
)
from .derived import (
    compute_current as _derived_compute_current,
)
from .derived import (
    compute_derived as _derived_compute_derived,
)
from .derived import (
    compute_ice as _compute_ice_data,
)
from .derived import (
    compute_sunshine_hours_today as _derived_compute_sunshine_hours_today,
)
from .derived import (
    compute_water as _compute_water_data,
)
from .derived import (
    empty_fetch_result as _empty_fetch_result,
)
from .derived import (
    fetch_error_log_decision as _fetch_error_log_decision,
)
from .derived import (
    is_night as _derived_is_night,
)
from .derived import (
    nearest_entry as _nearest_entry_func,
)
from .derived import (
    resolve_fetch_update as _resolve_fetch_update,
)
from .derived import (
    resolve_observation_options as _resolve_observation_options,
)
from .derived import (
    resolve_warning_area_filter as _resolve_warning_area_filter,
)
from .formatting import (
    CONDITION_SV,
)
from .formatting import (
    _format_local_time as _format_local_time,
)
from .formatting import (
    _relative_when_sv as _relative_when_sv,
)
from .formatting import (
    _visibility_text as _visibility_text,
)
from .formatting import (
    _wind_direction_sv as _wind_direction_sv,
)

# Backward-compatible aliases for older imports/patch points.
_compute_derived = compute_derived = _derived_compute_derived
_compute_current = compute_current = _derived_compute_current
_compute_sunshine_hours_today = compute_sunshine_hours_today = _derived_compute_sunshine_hours_today

_LOGGER = logging.getLogger(__name__)


def _is_night(
    dt: Any,
    hass: HomeAssistant | None,
    *,
    latitude: float | None = None,
    longitude: float | None = None,
) -> bool:
    """Night for *this forecast timestamp*.

    Wrapper kept in coordinator for monkeypatch/test compatibility.
    """
    try:
        return _derived_is_night(dt, hass, latitude=latitude, longitude=longitude)
    except Exception as ex:  # noqa: BLE001
        _LOGGER.debug("SMHI Local: sun calculation unavailable (%s)", ex)
        hour = dt_util.as_local(dt).hour if dt is not None else dt_util.now().hour
        return hour < 6 or hour >= 21


def _is_night_compat(
    dt: Any,
    hass: HomeAssistant | None,
    *,
    latitude: float | None = None,
    longitude: float | None = None,
) -> bool:
    """Call monkeypatch-friendly _is_night with optional coordinates."""
    try:
        return _is_night(dt, hass, latitude=latitude, longitude=longitude)
    except TypeError:
        return _is_night(dt, hass)



def _sunshine_hours_today(
    series: list[dict[str, Any]],
    hass: HomeAssistant | None,
    strang_hours: float | None = None,
    strang_last_hour_end: str | None = None,
    *,
    latitude: float | None = None,
    longitude: float | None = None,
) -> dict[str, Any]:
    """Estimate today's sunshine hours.

    Wrapper kept in coordinator so tests can monkeypatch ``_is_night`` here.
    """
    return _derived_compute_sunshine_hours_today(
        series,
        hass,
        strang_hours=strang_hours,
        strang_last_hour_end=strang_last_hour_end,
        is_night_func=lambda dt, h=hass: _is_night_compat(
            dt, h, latitude=latitude, longitude=longitude
        ),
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
        self._store = Store(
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
        except Exception:  # noqa: BLE001
            _LOGGER.exception("SMHI Local: could not load persistent cache")
            return
        state = _restore_cache_state(data)
        self._water_station_cache = dict(state.get("water_station_cache") or {})
        self._ice_station_cache = dict(state.get("ice_station_cache") or {})
        last_good = state.get("last_good")
        if isinstance(last_good, dict):
            try:
                lat = float(last_good.get("latitude"))
                lon = float(last_good.get("longitude"))
            except (TypeError, ValueError):
                lat = lon = None
            if (
                lat is not None
                and lon is not None
                and (
                    round(lat, 4) != self._resolved_location()[0]
                    or round(lon, 4) != self._resolved_location()[1]
                )
            ):
                _LOGGER.info(
                    "SMHI Local: ignoring cached forecast for different location (%s, %s)",
                    lat,
                    lon,
                )
                last_good = None
        if last_good is not None:
            self._last_good = last_good
            _LOGGER.info(
                "SMHI Local: restored forecast cache (%s points, saved %s)",
                len(self._last_good.get("timeSeries") or []),
                state.get("saved_at"),
            )
        self._last_cloud_base = state["last_cloud_base"]
        self._last_cloud_top = state["last_cloud_top"]

    async def async_save_cache(self) -> None:
        """Write last_good + cloud holds to disk (without derived bundles)."""
        payload = _build_cache_payload(
            saved_at=dt_util.utcnow().isoformat(),
            last_good=self._last_good,
            last_cloud_base=self._last_cloud_base,
            last_cloud_top=self._last_cloud_top,
            water_station_cache=self._water_station_cache,
            ice_station_cache=self._ice_station_cache,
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
        except Exception:  # noqa: BLE001
            _LOGGER.exception("SMHI Local: could not save persistent cache")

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
        if not decision["should_warn"]:
            _LOGGER.debug("SMHI %s: %s (throttled)", layer, reason)
            return
        hidden = int(decision["hidden"])
        suffix = f" ({hidden} more failed attempts)" if hidden else ""
        _LOGGER.warning("SMHI %s: %s%s", layer, reason, suffix)

    def _nearest_entry(
        self, series: list[dict[str, Any]]
    ) -> dict[str, Any] | None:
        """Pick timeSeries entry closest to now."""
        return _nearest_entry_func(series, dt_util.now().timestamp())

    def _cached_bundle(self, name: str, compute) -> dict[str, Any]:
        """Return a bundle computed once per coordinator update."""
        data = self.source_data
        bundles = data.get("_bundles") or {}
        if isinstance(bundles.get(name), dict):
            return bundles[name]
        return compute(data)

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

    def _compute_derived(self, data: dict[str, Any]) -> dict[str, Any]:
        """Compute derived sensors from the full timeSeries."""
        series = data.get("timeSeries") or []
        strang = data.get("strang") or {}
        return _derived_compute_derived(
            series,
            hass=self.hass,
            strang_hours=strang.get("strang_sunshine_today_hours"),
            strang_last_hour_end=strang.get("strang_last_hour_end"),
            sunshine_hours_today_func=lambda series_, hass_, strang_hours=None, strang_last_hour_end=None: _sunshine_hours_today(
                series_,
                hass_,
                strang_hours,
                strang_last_hour_end,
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
            self.entry.options,
            enable_key=CONF_ENABLE_WATER,
            source_key=CONF_WATER_SOURCE,
            station_key=CONF_WATER_STATION_ID,
            default_source=WATER_SOURCE_AUTO,
        )

    def _ice_observation_options(self) -> dict[str, Any]:
        """Resolve enabled/station for optional ice observations."""
        return _resolve_observation_options(
            self.entry.options,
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
            self.entry.options,
            self.entry.data,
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

    async def _async_fetch_water(
        self,
        lat: float,
        lon: float,
        source: str,
        manual_id: str | None,
    ) -> dict[str, Any]:
        """Resolve nearest hydro/ocean station and latest readings."""
        cache_key = _station_cache_key(lat, lon, source, manual_id)
        cached = self._water_station_cache.get(cache_key) or {}

        # Optional sampling throttle for auto station selection. Manual station
        # IDs are always fetched (explicit user choice).
        if manual_id is None:
            self._water_poll_counter += 1
            previous = (self._last_good or {}).get("water") if isinstance(self._last_good, dict) else None
            if (
                isinstance(previous, dict)
                and any(previous.get(k) is not None for k in ("water_level", "water_temperature", "wave_height"))
                and not _should_refresh_optional(previous, counter=self._water_poll_counter, interval=6)
            ):
                return previous

        fetch_source = source
        station_key = manual_id
        station_name = cached.get("water_station")
        station_distance = cached.get("water_station_distance")

        if not manual_id:
            if source == WATER_SOURCE_AUTO:
                resolved_source = cached.get("source")
                if resolved_source in (WATER_SOURCE_HYDRO, WATER_SOURCE_OCEAN) and cached.get("station_id"):
                    fetch_source = resolved_source
                    station_key = cached.get("station_id")
            elif cached.get("station_id"):
                station_key = cached.get("station_id")

        result = await _api_fetch_water(
            self.session,
            lat,
            lon,
            fetch_source,
            manual_id,
            station_key=station_key,
            station_name=station_name,
            station_distance=station_distance,
        )

        changed = False
        resolved_source = str(result.get("source") or fetch_source)
        station_id = manual_id or result.get("station_id")
        if station_id:
            entry = {
                "station_id": station_id,
                "water_station": result.get("water_station"),
                "water_station_distance": result.get("water_station_distance"),
                "source": resolved_source,
            }
            changed = self._water_station_cache.get(cache_key) != entry
            self._water_station_cache[cache_key] = entry
            if not manual_id and source != resolved_source:
                alias_key = _station_cache_key(lat, lon, resolved_source, None)
                changed = changed or self._water_station_cache.get(alias_key) != entry
                self._water_station_cache[alias_key] = entry
        if changed:
            await self.async_save_cache()
        return result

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
        cache_key = _station_cache_key(lat, lon, "", manual_id)
        cached = self._ice_station_cache.get(cache_key) or {}

        # Optional sampling throttle: manual IDs are always fetched.
        if manual_id is None:
            self._ice_poll_counter += 1
            previous = (self._last_good or {}).get("ice") if isinstance(self._last_good, dict) else None
            if (
                isinstance(previous, dict)
                and previous.get("ice_thickness") is not None
                and not _should_refresh_optional(
                    previous,
                    counter=self._ice_poll_counter,
                    interval=6,
                    has_value_key="ice_thickness",
                )
            ):
                return previous

        result = await _api_fetch_ice(
            self.session,
            lat,
            lon,
            manual_id,
            station_key=cached.get("station_id") if not manual_id else None,
            station_name=cached.get("ice_station"),
            station_distance=cached.get("ice_station_distance"),
        )

        station_id = manual_id or result.get("station_id")
        if station_id:
            entry = {
                "station_id": station_id,
                "ice_station": result.get("ice_station"),
                "ice_station_distance": result.get("ice_station_distance"),
            }
            if self._ice_station_cache.get(cache_key) != entry:
                self._ice_station_cache[cache_key] = entry
                await self.async_save_cache()
        return result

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

