"""Amperfied Wallbox (MQTT Integration) integration for Home Assistant."""
from __future__ import annotations

import logging

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryNotReady,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from .api import (
    AmperfiedWallboxAuthError,
    AmperfiedWallboxClient,
    AmperfiedWallboxConnectionError,
)
from .card_usage import async_remove_stored_usage
from .const import CONF_DEVICE_PREFIX, CONF_HOST, CONF_PASSWORD, CONF_USERNAME, DOMAIN
from .coordinator import AmperfiedWallboxCoordinator
from .dashboard_card import async_register_dashboard_card

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS: list[str] = ["sensor", "binary_sensor", "button", "switch"]

SERVICE_GET_CHARGE_LOG = "get_charge_log"

SERVICE_GET_CHARGE_LOG_SCHEMA = vol.Schema(
    {
        vol.Optional("config_entry_id"): str,
        vol.Required("filter_after"): str,
        vol.Required("filter_before"): str,
    }
)

SERVICE_ASSIGN_USAGE = "assign_usage"

SERVICE_ASSIGN_USAGE_SCHEMA = vol.Schema(
    {
        vol.Optional("config_entry_id"): str,
        vol.Required("card"): str,
        vol.Optional("start"): cv.datetime,
        vol.Optional("end"): cv.datetime,
    }
)


def _get_coordinator(hass: HomeAssistant, call: ServiceCall) -> AmperfiedWallboxCoordinator:
    """The wallbox a service call is meant for."""
    coordinators: dict[str, AmperfiedWallboxCoordinator] = hass.data.get(DOMAIN, {})
    entry_id = call.data.get("config_entry_id")

    if entry_id is not None:
        coordinator = coordinators.get(entry_id)
        if coordinator is None:
            raise ServiceValidationError(f"Unknown config_entry_id: {entry_id}")
    elif len(coordinators) == 1:
        coordinator = next(iter(coordinators.values()))
    else:
        raise ServiceValidationError(
            "Multiple Amperfied Wallbox config entries loaded -- please specify config_entry_id."
        )
    return coordinator


async def _async_handle_assign_usage(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Service handler for amperfied_wallbox.assign_usage (statistics only)."""
    start, end = (
        dt_util.as_utc(call.data[key]) if key in call.data else None for key in ("start", "end")
    )
    moved = await _get_coordinator(hass, call).card_usage.async_assign_unassigned(
        call.data["card"], start, end
    )
    return {
        "moved_kwh": round(sum(moved.values()), 3),
        "hours": [
            {"start": dt_util.as_local(hour).isoformat(), "kwh": round(kwh, 3)}
            for hour, kwh in sorted(moved.items())
        ],
    }


async def _async_handle_get_charge_log(hass: HomeAssistant, call: ServiceCall) -> ServiceResponse:
    """Service handler for amperfied_wallbox.get_charge_log (api/cmd/clog/get)."""
    coordinator = _get_coordinator(hass, call)
    try:
        return await coordinator.client.async_get_charge_log(
            filter_after=call.data["filter_after"],
            filter_before=call.data["filter_before"],
        )
    except TimeoutError as err:
        raise HomeAssistantError(
            "The wallbox did not respond in time to the charge log request."
        ) from err
    except AmperfiedWallboxConnectionError as err:
        raise HomeAssistantError(f"Not connected to the wallbox: {err}") from err


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Registers what all wallboxes share."""
    await async_register_dashboard_card(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Sets up a config entry."""
    client = AmperfiedWallboxClient(
        host=entry.data[CONF_HOST],
        device_prefix=entry.data[CONF_DEVICE_PREFIX],
        username=entry.data[CONF_USERNAME],
        password=entry.data[CONF_PASSWORD],
    )
    coordinator = AmperfiedWallboxCoordinator(hass, entry, client)
    client.set_callbacks(
        # Extended outage: mark entities unavailable instead of silently
        # keeping stale values forever (cleared automatically by the next
        # successful telemetry update, see async_set_update_error docs).
        on_connection_lost=coordinator.async_set_update_error,
        # Password changed on the wallbox after setup: prompt the user to
        # re-enter it via HA's standard reauth flow instead of retrying
        # forever with credentials that will never work again.
        on_persistent_auth_failure=lambda: entry.async_start_reauth(hass),
    )

    try:
        await coordinator.async_setup()
    except AmperfiedWallboxAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except AmperfiedWallboxConnectionError as err:
        # Temporary (wallbox offline, network hiccup, HA starting up before
        # the router) -- HA will retry with backoff on its own.
        raise ConfigEntryNotReady(str(err)) from err

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = coordinator

    if not hass.services.has_service(DOMAIN, SERVICE_GET_CHARGE_LOG):
        # Must be an async function: Home Assistant does not await the
        # coroutine a plain lambda would return.
        async def _handle_get_charge_log(call: ServiceCall) -> ServiceResponse:
            return await _async_handle_get_charge_log(hass, call)

        hass.services.async_register(
            DOMAIN,
            SERVICE_GET_CHARGE_LOG,
            _handle_get_charge_log,
            schema=SERVICE_GET_CHARGE_LOG_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_ASSIGN_USAGE):

        async def _handle_assign_usage(call: ServiceCall) -> ServiceResponse:
            return await _async_handle_assign_usage(hass, call)

        hass.services.async_register(
            DOMAIN,
            SERVICE_ASSIGN_USAGE,
            _handle_assign_usage,
            schema=SERVICE_ASSIGN_USAGE_SCHEMA,
            supports_response=SupportsResponse.OPTIONAL,
        )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await coordinator.card_usage.async_start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unloads a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator: AmperfiedWallboxCoordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.card_usage.async_stop()
        await coordinator.client.async_disconnect()
        if not hass.data[DOMAIN]:
            hass.services.async_remove(DOMAIN, SERVICE_GET_CHARGE_LOG)
            hass.services.async_remove(DOMAIN, SERVICE_ASSIGN_USAGE)
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Cleans up after a config entry was deleted."""
    await async_remove_stored_usage(hass, entry.entry_id)
