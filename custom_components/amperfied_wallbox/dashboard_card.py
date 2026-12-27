"""Serves the dashboard card (frontend/usage-card.js) and loads it in the UI."""
from __future__ import annotations

from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import DOMAIN

CARD_URL = f"/{DOMAIN}/usage-card.js"
CARD_PATH = Path(__file__).parent / "frontend" / "usage-card.js"


async def async_register_dashboard_card(hass: HomeAssistant) -> None:
    """Makes the card available on all dashboards, without a manual resource.

    The version in the URL makes browsers fetch the card again after an update.
    """
    integration = await async_get_integration(hass, DOMAIN)
    await hass.http.async_register_static_paths([StaticPathConfig(CARD_URL, str(CARD_PATH))])
    add_extra_js_url(hass, f"{CARD_URL}?v={integration.version}")
