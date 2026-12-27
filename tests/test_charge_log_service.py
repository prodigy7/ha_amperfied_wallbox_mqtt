"""Tests that get_charge_log works when called through Home Assistant."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant

from custom_components import amperfied_wallbox as integration
from custom_components.amperfied_wallbox.const import DOMAIN

CHARGE_LOG = {"type": "text/json", "value": [{"energy": 42.622}]}


@pytest.mark.asyncio
async def test_service_returns_the_charge_log(tmp_path: Path) -> None:
    hass = HomeAssistant(str(tmp_path))
    hass.config_entries = MagicMock(async_forward_entry_setups=AsyncMock())
    client = MagicMock(async_get_charge_log=AsyncMock(return_value=CHARGE_LOG))
    coordinator = SimpleNamespace(
        client=client,
        async_setup=AsyncMock(),
        async_set_update_error=MagicMock(),
        card_usage=MagicMock(async_start=AsyncMock()),
    )
    entry: Any = SimpleNamespace(
        entry_id="test_entry",
        data={"host": "h", "device_prefix": "p", "username": "u", "password": "x"},
    )
    window = {
        "filter_after": "2026-12-01T00:00:00+0100",
        "filter_before": "2026-12-31T00:00:00+0100",
    }
    try:
        with (
            patch.object(integration, "AmperfiedWallboxClient", return_value=client),
            patch.object(integration, "AmperfiedWallboxCoordinator", return_value=coordinator),
        ):
            assert await integration.async_setup_entry(hass, entry)
        response = await hass.services.async_call(
            DOMAIN, "get_charge_log", window, blocking=True, return_response=True
        )
    finally:
        await hass.async_stop(force=True)

    assert response == CHARGE_LOG
    client.async_get_charge_log.assert_awaited_once_with(**window)
