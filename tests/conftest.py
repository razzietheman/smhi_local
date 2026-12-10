"""Test fixtures for SMHI Local.

The pytest-homeassistant-custom-component plugin is used in CI for HA fixtures.
Local lightweight runs should still work even if the plugin isn't installed.
"""
from __future__ import annotations

import asyncio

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
