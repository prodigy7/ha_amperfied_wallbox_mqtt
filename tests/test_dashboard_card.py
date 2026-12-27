"""Tests that the dashboard card is served and loaded in the UI."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components import amperfied_wallbox as integration
from custom_components.amperfied_wallbox import dashboard_card


@pytest.mark.asyncio
async def test_card_is_served_and_loaded_with_the_version() -> None:
    hass = MagicMock()
    hass.http.async_register_static_paths = AsyncMock()
    with (
        patch.object(
            dashboard_card,
            "async_get_integration",
            AsyncMock(return_value=SimpleNamespace(version="1.2.3")),
        ),
        patch.object(dashboard_card, "add_extra_js_url") as add_url,
    ):
        assert await integration.async_setup(hass, {})

    [path] = hass.http.async_register_static_paths.await_args.args[0]
    assert Path(path.path).is_file()
    # A changed version must change the URL, or browsers keep the old card.
    add_url.assert_called_once_with(hass, f"{path.url_path}?v=1.2.3")
