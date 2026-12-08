"""Weather entity for SMHI Local – current + hourly + daily forecast."""
from __future__ import annotations

import inspect
from typing import Any

from homeassistant.components.weather import (
    Forecast,
    WeatherEntity,
    WeatherEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    UnitOfLength,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import CACHE_MAX_AGE_MINUTES, CONF_NAME, DEFAULT_NAME, DOMAIN
from .coordinator import SmhiLocalCoordinator, _is_night, _symbol_to_condition

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up weather entity."""
    coordinator: SmhiLocalCoordinator = entry.runtime_data
    name = entry.data.get(CONF_NAME, DEFAULT_NAME)
    async_add_entities([SmhiWeatherEntity(coordinator, entry, name)])


class SmhiWeatherEntity(CoordinatorEntity[SmhiLocalCoordinator], WeatherEntity):
    """SMHI weather with hourly and daily forecasts."""

    _attr_has_entity_name = True
    _attr_name = None  # device name only → weather.smhi / weather.smhi_skovde via title
    _attr_attribution = "Data from SMHI Open Data (CC BY 4.0). Powered by Rasmus"
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_native_pressure_unit = UnitOfPressure.HPA
    _attr_native_wind_speed_unit = UnitOfSpeed.METERS_PER_SECOND
    _attr_native_visibility_unit = UnitOfLength.KILOMETERS
    _attr_native_precipitation_unit = "mm"
    _attr_supported_features = (
        WeatherEntityFeature.FORECAST_HOURLY | WeatherEntityFeature.FORECAST_DAILY
    )

    def __init__(
        self,
        coordinator: SmhiLocalCoordinator,
        entry: ConfigEntry,
        device_name: str,
    ) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_weather"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=device_name,
            manufacturer="Rasmus",
            model="SMHI SNOW1g · lokal prognos",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://opendata.smhi.se",
        )

    def _handle_coordinator_update(self) -> None:
        """Push updated forecasts to weather subscribers.

        WeatherEntity.async_update_listeners is a coroutine on current HA
        versions, so schedule it as a task instead of calling it directly
        (which would leave the coroutine un-awaited).
        """
        update_listeners = getattr(self, "async_update_listeners", None)
        if callable(update_listeners):
            task = update_listeners(("daily", "hourly"))
            if inspect.iscoroutine(task):
                hass = getattr(self, "hass", None)
                if hass is not None and hasattr(hass, "async_create_task"):
                    hass.async_create_task(task)
                else:  # pragma: no cover
                    task.close()
        super()._handle_coordinator_update()

    def _bundle(self) -> dict[str, Any]:
        return self.coordinator.current_bundle()

    @property
    def available(self) -> bool:
        """Do not present stale cached weather as current."""
        return super().available and not self.coordinator.data_is_stale

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        status = self.coordinator.status_bundle()
        return {
            "data_status": status.get("data_status"),
            "last_success_at": status.get("data_status_last_success"),
            "fetched_at": status.get("data_status_fetched_at"),
            "cache_ttl_minutes": CACHE_MAX_AGE_MINUTES,
        }

    @property
    def condition(self) -> str | None:
        return self._bundle().get("condition") or "cloudy"

    @property
    def native_temperature(self) -> float | None:
        v = self._bundle().get("air_temperature")
        return float(v) if v is not None else None

    @property
    def native_pressure(self) -> float | None:
        v = self._bundle().get("air_pressure_at_mean_sea_level")
        return float(v) if v is not None else None

    @property
    def humidity(self) -> float | None:
        v = self._bundle().get("relative_humidity")
        return float(v) if v is not None else None

    @property
    def native_wind_speed(self) -> float | None:
        v = self._bundle().get("wind_speed")
        return float(v) if v is not None else None

    @property
    def wind_bearing(self) -> float | None:
        v = self._bundle().get("wind_from_direction")
        return float(v) if v is not None else None

    @property
    def native_visibility(self) -> float | None:
        v = self._bundle().get("visibility_in_air")
        return float(v) if v is not None else None

    @property
    def native_wind_gust_speed(self) -> float | None:
        v = self._bundle().get("wind_speed_of_gust")
        return float(v) if v is not None else None

    async def async_forecast_hourly(self) -> list[Forecast] | None:
        """Hourly forecast from timeSeries (from ~now)."""
        data = self.coordinator.source_data
        series = data.get("timeSeries") or []
        if not series:
            return None

        now_ts = dt_util.now().timestamp()
        out: list[Forecast] = []

        for e in series:
            if not e or "time" not in e or "data" not in e:
                continue
            dt = dt_util.parse_datetime(e["time"])
            if dt is None:
                continue
            if dt.timestamp() < now_ts - 1800:
                continue

            d = e["data"]
            symbol = int(d.get("symbol_code") or 6)
            night = _is_night(
                dt,
                self.hass,
                latitude=getattr(self.coordinator, "latitude", None),
                longitude=getattr(self.coordinator, "longitude", None),
            )
            cond = _symbol_to_condition(symbol, night)

            out.append(
                Forecast(
                    datetime=e["time"],
                    condition=cond,
                    native_temperature=_f(d.get("air_temperature")),
                    native_precipitation=_f(d.get("precipitation_amount_mean")),
                    precipitation_probability=_i(d.get("probability_of_precipitation")),
                    native_wind_speed=_f(d.get("wind_speed")),
                    wind_bearing=_f(d.get("wind_from_direction")),
                    humidity=_f(d.get("relative_humidity")),
                    native_pressure=_f(d.get("air_pressure_at_mean_sea_level")),
                    native_wind_gust_speed=_f(d.get("wind_speed_of_gust")),
                )
            )
        return out

    async def async_forecast_daily(self) -> list[Forecast] | None:
        """Daily min/max aggregated from hourly points from now onwards."""
        data = self.coordinator.source_data
        series = data.get("timeSeries") or []
        if not series:
            return None

        now_ts = dt_util.now().timestamp()
        # Pre-parse valid points so we can estimate interval length.
        points: list[tuple[Any, dict[str, Any]]] = []
        for e in series:
            if not e or "time" not in e or "data" not in e:
                continue
            dt = dt_util.parse_datetime(e["time"])
            if dt is None or dt.timestamp() < now_ts - 1800:
                continue
            points.append((dt, e))

        days: dict[str, dict[str, Any]] = {}
        for idx, (dt, e) in enumerate(points):
            local = dt_util.as_local(dt)
            key = local.date().isoformat()
            payload = e["data"]
            temp = _f(payload.get("air_temperature"))
            if temp is None:
                continue

            precip_rate = _f(payload.get("precipitation_amount_mean")) or 0.0
            # SMHI gives precipitation as mm for the period; interval can be > 1h.
            next_dt = points[idx + 1][0] if idx + 1 < len(points) else None
            prev_dt = points[idx - 1][0] if idx - 1 >= 0 else None
            interval_hours = 1.0
            if next_dt is not None:
                delta_h = (next_dt.timestamp() - dt.timestamp()) / 3600
                if 0 < delta_h <= 6:
                    interval_hours = delta_h
            elif prev_dt is not None:
                delta_h = (dt.timestamp() - prev_dt.timestamp()) / 3600
                if 0 < delta_h <= 6:
                    interval_hours = delta_h
            precip = precip_rate * interval_hours
            prob = _i(payload.get("probability_of_precipitation")) or 0
            wind = _f(payload.get("wind_speed"))
            gust = _f(payload.get("wind_speed_of_gust"))
            symbol = int(payload.get("symbol_code") or 6)
            hour = local.hour
            # Prefer a daytime point near midday for icon/wind/bearing.
            score = (1 if 6 <= hour <= 18 else 0, -abs(12 - hour))
            day = days.get(key)
            if day is None:
                days[key] = {
                    "min": temp,
                    "max": temp,
                    "sym": symbol,
                    "time": e["time"],
                    "precip": precip,
                    "prob": prob,
                    "wind": wind,
                    "gust": gust,
                    "bearing": _f(payload.get("wind_from_direction")),
                    "score": score,
                }
                continue

            day["min"] = min(day["min"], temp)
            day["max"] = max(day["max"], temp)
            day["precip"] = (day.get("precip") or 0.0) + precip
            day["prob"] = max(day.get("prob") or 0, prob)
            if (wind or 0.0) >= (day.get("wind") or 0.0):
                day["wind"] = wind
            if (gust or 0.0) >= (day.get("gust") or 0.0):
                day["gust"] = gust
            if score >= day["score"]:
                day["score"] = score
                day["sym"] = symbol
                day["time"] = e["time"]
                day["bearing"] = _f(payload.get("wind_from_direction"))

        out: list[Forecast] = []
        for key in sorted(days.keys()):
            d = days[key]
            symbol = int(d.get("sym") or 6)
            # daily: prefer day-style condition (not night)
            cond = _symbol_to_condition(symbol, night=False)
            out.append(
                Forecast(
                    datetime=d["time"],
                    condition=cond,
                    native_temperature=d["max"],
                    native_templow=d["min"],
                    native_precipitation=round(d.get("precip", 0.0), 1) if d.get("precip") else 0.0,
                    precipitation_probability=d.get("prob"),
                    native_wind_speed=d.get("wind"),
                    wind_bearing=d.get("bearing"),
                    native_wind_gust_speed=d.get("gust"),
                )
            )
        return out


def _f(val: Any) -> float | None:
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _i(val: Any) -> int | None:
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None
