"""Config/options flow tests, including pre-2024.11 HA compatibility."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from custom_components.smhi_local.config_flow import (
    SmhiLocalConfigFlow,
    SmhiLocalOptionsFlow,
)
from custom_components.smhi_local.const import (
    CONF_ENABLE_ICE,
    CONF_ENABLE_WATER,
    CONF_UPDATE_INTERVAL,
    CONF_WARNING_AREA,
    DEFAULT_NAME,
    DEFAULT_UPDATE_INTERVAL,
)


class Entry:
    def __init__(self, options, data=None, entry_id="entry-1"):
        self.options = options
        self.data = data or {"name": "SMHI", "latitude": 58.39, "longitude": 13.84}
        self.entry_id = entry_id


class _FlowManager:
    def async_progress_by_handler(self, handler, include_uninitialized=False, match_context=None):
        return []


class ConfigEntries:
    def __init__(self, entry):
        self.entry = entry
        self.flow = _FlowManager()
        self._entries = [entry]

    def async_get_entry(self, entry_id):
        return self.entry if entry_id == "entry-1" else None

    def async_entries(self, domain=None, include_ignore=True, include_disabled=True):
        if domain is None:
            return list(self._entries)
        return [e for e in self._entries if getattr(e, "domain", domain) == domain]

    def async_entry_for_domain_unique_id(self, domain, unique_id, *args, **kwargs):
        for entry in self._entries:
            if getattr(entry, "domain", None) not in (None, domain):
                continue
            if getattr(entry, "unique_id", None) == unique_id:
                return entry
        return None

    def async_update_entry(self, entry_obj, **kwargs):
        for key, value in kwargs.items():
            setattr(entry_obj, key, value)


class Hass:
    def __init__(self, entry):
        self.config = type("Config", (), {"latitude": 58.39, "longitude": 13.84})()
        self.config_entries = ConfigEntries(entry)


def test_user_step_creates_entry_with_sensible_defaults():
    flow = object.__new__(SmhiLocalConfigFlow)
    flow.hass = Hass(Entry({}))
    flow.context = {}

    result = asyncio.run(
        flow.async_step_user(
            {"latitude": 58.3912, "longitude": 13.8451, "name": ""}
        )
    )

    assert result["title"] == DEFAULT_NAME
    assert result["data"]["latitude"] == 58.3912
    assert result["options"][CONF_UPDATE_INTERVAL] == DEFAULT_UPDATE_INTERVAL
    assert result["options"][CONF_WARNING_AREA] == ""
    assert result["options"][CONF_ENABLE_WATER] is False
    assert result["options"][CONF_ENABLE_ICE] is False
    assert flow.context["unique_id"] == "smhi_58.391_13.845"


def _set_config_entry(flow, entry):
    """Set config_entry compatibly across HA versions.

    Newer HA deprecates/blocks explicit assignment of config_entry.
    """
    try:
        flow.config_entry = entry
    except (AttributeError, RuntimeError, ValueError):
        # Newer HA stores it internally; fall back to private attribute.
        flow._config_entry = entry


def test_options_flow_reads_entry_on_new_and_old_home_assistant():
    entry = Entry(
        {
            CONF_UPDATE_INTERVAL: 900,
            CONF_WARNING_AREA: "all",
            CONF_ENABLE_WATER: True,
            CONF_ENABLE_ICE: True,
        }
    )

    # HA 2024.11+: OptionsFlow exposes config_entry directly.
    new = object.__new__(SmhiLocalOptionsFlow)
    _set_config_entry(new, entry)
    assert new._current_options()[CONF_UPDATE_INTERVAL] == 900

    # HA 2024.8–2024.10: fall back to the flow handler (= config entry id).
    old = object.__new__(SmhiLocalOptionsFlow)
    old.hass = Hass(entry)
    old.handler = "entry-1"
    assert old._current_options()[CONF_WARNING_AREA] == "all"
    form = asyncio.run(old.async_step_init())
    assert form["step_id"] == "init"
    schema = form["data_schema"].schema
    # Ensure defaults are present for key options.
    defaults = {k.schema: k.default() if callable(k.default) else k.default for k in schema if hasattr(k, "schema")}
    assert defaults["update_interval"] == 900
    assert defaults["warning_area"] == "all"

    old.handler = "missing"
    assert old._current_options() == {}


def test_options_flow_submits_user_input():
    entry = Entry({CONF_UPDATE_INTERVAL: 300})
    flow = object.__new__(SmhiLocalOptionsFlow)
    _set_config_entry(flow, entry)

    result = asyncio.run(
        flow.async_step_init(
            {
                CONF_UPDATE_INTERVAL: 1800,
                CONF_WARNING_AREA: "Västra Götaland",
                CONF_ENABLE_WATER: True,
                "water_source": "auto",
                "water_station_id": "123",
                CONF_ENABLE_ICE: False,
                "ice_station_id": "",
            }
        )
    )

    assert result.get("type") in (None, "create_entry")
    assert result["data"][CONF_UPDATE_INTERVAL] == 1800
    assert result["data"][CONF_WARNING_AREA] == "Västra Götaland"
    assert result["data"][CONF_ENABLE_WATER] is True


def test_options_flow_defaults_when_entry_missing():
    flow = object.__new__(SmhiLocalOptionsFlow)
    flow.hass = Hass(Entry({}))
    flow.handler = "missing-entry"
    # no config_entry attribute
    assert flow._current_options() == {}
    flow.async_show_form = lambda **kw: kw
    form = asyncio.run(flow.async_step_init())
    assert form["step_id"] == "init"
    defaults = {
        k.schema: (k.default() if callable(k.default) else k.default)
        for k in form["data_schema"].schema
        if hasattr(k, "schema")
    }
    assert defaults["update_interval"] == DEFAULT_UPDATE_INTERVAL


def test_reconfigure_flow_shows_form_and_updates_entry():
    entry = Entry({}, data={"name": "SMHI", "latitude": 58.39, "longitude": 13.84}, entry_id="entry-1")
    flow = object.__new__(SmhiLocalConfigFlow)
    flow.hass = Hass(entry)

    # Stub HA helpers used by reconfigure flow.
    flow._get_reconfigure_entry = lambda: entry
    flow._async_current_entries = lambda: [entry]
    flow.async_show_form = lambda **kw: kw

    updated = {}

    class _ConfigEntries:
        def async_update_entry(self, entry_obj, **kwargs):
            updated["entry"] = entry_obj
            updated.update(kwargs)

    flow.hass.config_entries = _ConfigEntries()
    flow.async_abort = lambda *, reason: {"type": "abort", "reason": reason}

    # Show form
    form = asyncio.run(flow.async_step_reconfigure(None))
    assert form["step_id"] == "reconfigure"

    # Submit (coordinate change must be allowed)
    result = asyncio.run(
        flow.async_step_reconfigure(
            {"name": "Hemma", "latitude": 59.33, "longitude": 18.07}
        )
    )
    assert result["type"] == "abort"
    assert result["reason"] == "reconfigure_successful"
    assert updated["entry"] is entry
    assert updated["unique_id"] == "smhi_59.33_18.07"
    assert updated["title"] == "Hemma"
    assert updated["data"]["name"] == "Hemma"
    assert updated["data"]["latitude"] == 59.33
    assert updated["data"]["longitude"] == 18.07


def test_user_step_shows_form_with_home_defaults():
    flow = object.__new__(SmhiLocalConfigFlow)
    flow.hass = Hass(Entry({}))
    flow.async_show_form = lambda **kw: kw

    form = asyncio.run(flow.async_step_user(None))

    assert form["step_id"] == "user"
    defaults = {
        k.schema: (k.default() if callable(k.default) else k.default)
        for k in form["data_schema"].schema
        if hasattr(k, "schema")
    }
    assert defaults["name"] == DEFAULT_NAME
    assert defaults["latitude"] == 58.39
    assert defaults["longitude"] == 13.84


def test_reconfigure_flow_aborts_on_duplicate_coordinates():
    entry = Entry({}, data={"name": "SMHI", "latitude": 58.39, "longitude": 13.84}, entry_id="entry-1")
    other = Entry({}, data={"name": "Other", "latitude": 1.0, "longitude": 2.0}, entry_id="entry-2")
    other.unique_id = "smhi_1.0_2.0"
    flow = object.__new__(SmhiLocalConfigFlow)
    flow.hass = Hass(entry)
    flow._get_reconfigure_entry = lambda: entry
    flow._async_current_entries = lambda: [entry, other]
    flow.async_abort = lambda *, reason: {"type": "abort", "reason": reason}
    flow.async_update_reload_and_abort = lambda *a, **k: {"type": "abort", "reason": "reconfigure_successful"}

    result = asyncio.run(flow.async_step_reconfigure({"name": "X", "latitude": 1.0, "longitude": 2.0}))
    assert result["type"] == "abort"
    assert result["reason"] == "already_configured"


def test_options_flow_without_hass_or_entry_returns_empty_defaults():
    flow = object.__new__(SmhiLocalOptionsFlow)
    # No config_entry/_config_entry and no hass -> nothing to look up.
    assert flow._current_options() == {}


def test_current_options_reads_a_present_config_entry():
    # Exercise the "entry is already available" path directly so it is covered
    # regardless of how each Home Assistant version exposes OptionsFlow.
    entry = Entry({CONF_UPDATE_INTERVAL: 123})
    fake_self = SimpleNamespace(config_entry=entry)
    options = SmhiLocalOptionsFlow._current_options(fake_self)
    assert options[CONF_UPDATE_INTERVAL] == 123
