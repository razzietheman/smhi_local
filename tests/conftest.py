"""Test fixtures for SMHI Local.

The pytest-homeassistant-custom-component plugin is used in CI for HA fixtures.
Local lightweight runs should still work even if the plugin isn't installed.
"""
from __future__ import annotations

import asyncio
from zoneinfo import ZoneInfo

import pytest

try:
    import pytest_homeassistant_custom_component  # noqa: F401
except Exception:  # pragma: no cover - depends on local test env
    pytest_plugins = []
else:
    pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(request):
    """Enable custom integrations when HA plugin fixture is available."""
    name = "enable_custom_integrations"
    if name in request.fixturenames:
        request.getfixturevalue(name)
    yield


@pytest.fixture(autouse=True)
def _ha_timezone(request):
    """Make tests deterministic regardless of host timezone.

    Default to Europe/Stockholm (integration target locale). Tests that need
    another zone should set it explicitly.
    """
    # Ensure teardown runs before HA plugin's verify_cleanup, which asserts
    # that DEFAULT_TIME_ZONE is datetime.UTC.
    if "verify_cleanup" in request.fixturenames:
        request.getfixturevalue("verify_cleanup")

    try:
        from homeassistant.util import dt as dt_util

        original = dt_util.DEFAULT_TIME_ZONE
        dt_util.set_default_time_zone(ZoneInfo("Europe/Stockholm"))
    except Exception:
        original = None
    yield
    try:
        from homeassistant.util import dt as dt_util

        if original is not None:
            dt_util.set_default_time_zone(original)
        else:
            dt_util.set_default_time_zone(dt_util.UTC)
    except Exception:
        pass


@pytest.fixture(autouse=True)
def _fast_api_retries(monkeypatch):
    """Keep API retries instant so tests do not wait on backoff delays.

    The number of attempts is unchanged; only the sleep durations become 0.
    """
    try:
        from custom_components.smhi_local import api_forecast
    except Exception:  # pragma: no cover - local runs without HA deps
        yield
        return
    monkeypatch.setattr(api_forecast, "_TRANSIENT_RETRY_DELAYS", (0, 0))
    yield


@pytest.fixture(autouse=True)
def enable_event_loop_debug():
    """Override HA plugin autouse fixture.

    On Python 3.13, pytest-homeassistant-custom-component's fixture may call
    asyncio.get_event_loop() when no current loop exists, which raises.
    Provide a compatible debug-enabled loop for tests.
    """
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
    try:
        loop.set_debug(True)
    except Exception:
        pass
    yield
