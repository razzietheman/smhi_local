"""Config flow for SMHI Local."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE, CONF_NAME
from homeassistant.core import callback

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigFlowResult
else:
    try:
        from homeassistant.config_entries import ConfigFlowResult
    except ImportError:  # pragma: no cover
        from homeassistant.data_entry_flow import FlowResult as ConfigFlowResult
from homeassistant.helpers import config_validation as cv

from .const import (
    CONF_ENABLE_ICE,
    CONF_ENABLE_WATER,
    CONF_ICE_STATION_ID,
    CONF_UPDATE_INTERVAL,
    CONF_WARNING_AREA,
    CONF_WATER_SOURCE,
    CONF_WATER_STATION_ID,
    DEFAULT_NAME,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    WATER_SOURCE_AUTO,
    WATER_SOURCE_HYDRO,
    WATER_SOURCE_OCEAN,
    WATER_SOURCE_OFF,
)


class SmhiLocalConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle config flow."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manual lat/lon or use home zone defaults."""
        errors: dict[str, str] = {}

        hass_lat = self.hass.config.latitude
        hass_lon = self.hass.config.longitude

        if user_input is not None:
            lat = user_input[CONF_LATITUDE]
            lon = user_input[CONF_LONGITUDE]
            name = user_input.get(CONF_NAME) or DEFAULT_NAME

            await self.async_set_unique_id(f"smhi_{round(lat, 3)}_{round(lon, 3)}")
            self._abort_if_unique_id_configured()

            return self.async_create_entry(
                title=name,
                data={
                    CONF_NAME: name,
                    CONF_LATITUDE: lat,
                    CONF_LONGITUDE: lon,
                },
                options={
                    CONF_UPDATE_INTERVAL: DEFAULT_UPDATE_INTERVAL,
                    CONF_WARNING_AREA: "",  # point-in-polygon
                    CONF_ENABLE_WATER: False,
                    CONF_WATER_SOURCE: WATER_SOURCE_AUTO,
                    CONF_WATER_STATION_ID: "",
                    CONF_ENABLE_ICE: False,
                    CONF_ICE_STATION_ID: "",
                },
            )

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_NAME, default=DEFAULT_NAME): str,
                    vol.Required(CONF_LATITUDE, default=hass_lat): cv.latitude,
                    vol.Required(CONF_LONGITUDE, default=hass_lon): cv.longitude,
                }
            ),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle reconfiguration of an existing entry."""
        errors: dict[str, str] = {}
        entry = self._get_reconfigure_entry()
        current = {**entry.data, **entry.options}

        if user_input is not None:
            lat = user_input[CONF_LATITUDE]
            lon = user_input[CONF_LONGITUDE]
            name = user_input.get(CONF_NAME) or current.get(CONF_NAME) or DEFAULT_NAME
            new_unique_id = f"smhi_{round(lat, 3)}_{round(lon, 3)}"

            # Allow changing coordinates during reconfigure, but block duplicates.
            for existing in self._async_current_entries():
                if (
                    existing.entry_id != entry.entry_id
                    and existing.unique_id == new_unique_id
                ):
                    return self.async_abort(reason="already_configured")

            self.hass.config_entries.async_update_entry(
                entry,
                unique_id=new_unique_id,
                title=name,
                data={
                    CONF_NAME: name,
                    CONF_LATITUDE: lat,
                    CONF_LONGITUDE: lon,
                },
            )
            return self.async_abort(reason="reconfigure_successful")

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_NAME,
                        default=current.get(CONF_NAME, DEFAULT_NAME),
                    ): str,
                    vol.Required(
                        CONF_LATITUDE,
                        default=current.get(CONF_LATITUDE, self.hass.config.latitude),
                    ): cv.latitude,
                    vol.Required(
                        CONF_LONGITUDE,
                        default=current.get(CONF_LONGITUDE, self.hass.config.longitude),
                    ): cv.longitude,
                }
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        """Options flow."""
        return SmhiLocalOptionsFlow()


class SmhiLocalOptionsFlow(config_entries.OptionsFlow):
    """Handle options."""

    def _current_options(self) -> dict[str, Any]:
        """Read options on both old and new Home Assistant versions.

        ``OptionsFlow.config_entry`` was added in HA 2024.11. Older supported
        releases use the config entry id as the flow handler instead.
        """
        # Newer HA blocks access to config_entry before initialization; treat as absent.
        try:
            entry = self.config_entry
        except (AttributeError, RuntimeError, ValueError):
            entry = None
        if entry is None:
            entry = getattr(self, "_config_entry", None)
        if entry is None:
            entries = getattr(getattr(self, "hass", None), "config_entries", None)
            if entries is not None:
                entry = entries.async_get_entry(self.handler)
        return dict(entry.options) if entry is not None else {}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current = self._current_options()
        # Prefer empty warning filter (geometry mode) if previously set to a county
        warn_default = current.get(CONF_WARNING_AREA, "")
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_UPDATE_INTERVAL,
                        default=current.get(
                            CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL
                        ),
                    ): vol.All(vol.Coerce(int), vol.Range(min=60, max=3600)),
                    vol.Optional(
                        CONF_WARNING_AREA,
                        default=warn_default if warn_default is not None else "",
                    ): str,
                    vol.Optional(
                        CONF_ENABLE_WATER,
                        default=current.get(CONF_ENABLE_WATER, False),
                    ): bool,
                    vol.Optional(
                        CONF_WATER_SOURCE,
                        default=current.get(CONF_WATER_SOURCE, WATER_SOURCE_AUTO),
                    ): vol.In(
                        {
                            WATER_SOURCE_AUTO: "Auto (närmaste)",
                            WATER_SOURCE_HYDRO: "Sjö / vattendrag (hydroobs)",
                            WATER_SOURCE_OCEAN: "Hav (ocobs)",
                            WATER_SOURCE_OFF: "Av",
                        }
                    ),
                    vol.Optional(
                        CONF_WATER_STATION_ID,
                        default=current.get(CONF_WATER_STATION_ID, ""),
                    ): str,
                    vol.Optional(
                        CONF_ENABLE_ICE,
                        default=current.get(CONF_ENABLE_ICE, False),
                    ): bool,
                    vol.Optional(
                        CONF_ICE_STATION_ID,
                        default=current.get(CONF_ICE_STATION_ID, ""),
                    ): str,
                }
            ),
        )
