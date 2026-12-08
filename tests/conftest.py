"""Test fixtures for SMHI Local.

The pytest-homeassistant-custom-component plugin is used in CI for HA fixtures.
Local lightweight runs should still work even if the plugin isn't installed.
"""
from __future__ import annotations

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
