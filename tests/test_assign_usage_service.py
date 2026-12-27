"""Tests that assign_usage works when called through Home Assistant."""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant

from custom_components import amperfied_wallbox as integration
from custom_components.amperfied_wallbox.const import DOMAIN


@pytest.mark.asyncio
async def test_service_reports_what_was_moved(tmp_path: Path) -> None:
    hass = HomeAssistant(str(tmp_path))
    hass.config_entries = MagicMock(async_forward_entry_setups=AsyncMock())
    hour = datetime(2026, 12, 4, 10, tzinfo=UTC)
    assign = AsyncMock(return_value={hour: 4.0})
    coordinator = SimpleNamespace(
        async_setup=AsyncMock(),
        async_set_update_error=MagicMock(),
        card_usage=MagicMock(async_start=AsyncMock(), async_assign_unassigned=assign),
    )
    entry: Any = SimpleNamespace(
        entry_id="test_entry",
        data={"host": "h", "device_prefix": "p", "username": "u", "password": "x"},
    )
    try:
        with (
            patch.object(integration, "AmperfiedWallboxClient"),
            patch.object(integration, "AmperfiedWallboxCoordinator", return_value=coordinator),
        ):
            assert await integration.async_setup_entry(hass, entry)
        response = await hass.services.async_call(
            DOMAIN,
            "assign_usage",
            {"card": "Anna", "start": "2026-12-04T00:00:00+00:00"},
            blocking=True,
            return_response=True,
        )
    finally:
        await hass.async_stop(force=True)

    assert response["moved_kwh"] == 4.0
    assert [datetime.fromisoformat(row["start"]) for row in response["hours"]] == [hour]
    assign.assert_awaited_once_with("Anna", datetime(2026, 12, 4, tzinfo=UTC), None)
