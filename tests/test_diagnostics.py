"""Diagnostics redaction smoke test."""
from __future__ import annotations

import asyncio

from custom_components.smhi_local.diagnostics import async_get_config_entry_diagnostics


class FakeCoordinator:
    last_update_success = True
    data_is_stale = False
    source_data = {
        "timeSeries": [1, 2, 3],
        "last_success_at": "2026-01-01T00:00:00+00:00",
        "fetched_at": "2026-01-01T00:05:00+00:00",
        "_bundles": {"current": {}, "status": {}},
    }

    def status_bundle(self):
        return {"data_status": "Aktuell", "latitude": 58.39}

    def meta_bundle(self):
        return {"grid_point": "58.3900, 13.8400"}


class FakeEntry:
    data = {"latitude": 58.39, "longitude": 13.84, "name": "Home"}
    options = {"water_station_id": "123"}
    runtime_data = FakeCoordinator()


def test_diagnostics_redacts_coordinates_and_ids():
    result = asyncio.run(async_get_config_entry_diagnostics(object(), FakeEntry()))
    assert result["entry"]["data"]["latitude"] == "**REDACTED**"
    assert result["entry"]["data"]["longitude"] == "**REDACTED**"
    assert result["entry"]["options"]["water_station_id"] == "**REDACTED**"
    assert result["coordinator"]["time_series_count"] == 3
    assert result["status"]["latitude"] == "**REDACTED**"
