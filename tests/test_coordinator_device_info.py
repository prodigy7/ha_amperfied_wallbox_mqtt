"""Unit tests for the DeviceInfo that AmperfiedWallboxCoordinator.async_setup()
builds from the one-time factory-topic snapshot.
"""
from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo

from custom_components.amperfied_wallbox.const import (
    DOMAIN,
    TOPIC_EOL_BOX_SERIAL,
    TOPIC_EOL_ETH0_MAC,
    TOPIC_EOL_HARDWARE_VERSION,
    TOPIC_EOL_PRODUCT_NAME,
    TOPIC_EOL_SOFTWARE_VERSION,
)
from custom_components.amperfied_wallbox.coordinator import AmperfiedWallboxCoordinator

from .helpers import FakeEntry


class _FakeClient:
    def __init__(self, device_data: dict[str, Any]) -> None:
        self._device_data = device_data

    async def async_connect(self) -> None:
        return None

    async def async_get_device_info(self) -> dict[str, Any]:
        return self._device_data

    async def async_subscribe_telemetry(self, callback: Any) -> None:
        return None

    async def async_get_charge_log(self, **kwargs: Any) -> dict[str, Any]:
        return {}


class _FakeEntry(FakeEntry):
    def async_on_unload(self, func: Any) -> None:
        return None


async def _setup(tmp_path: Any, device_data: dict[str, Any]) -> AmperfiedWallboxCoordinator:
    hass = HomeAssistant(str(tmp_path))
    coordinator = AmperfiedWallboxCoordinator(hass, _FakeEntry(), _FakeClient(device_data))
    await coordinator.async_setup()
    return coordinator


def _expected(**details: Any) -> DeviceInfo:
    """DeviceInfo is a dict in older Home Assistant versions and a dataclass in
    newer ones. Comparing whole objects works in both without a deprecated read.
    """
    fields: dict[str, Any] = {
        "identifiers": {(DOMAIN, _FakeEntry().entry_id)},
        "name": "Amperfied Wallbox",
        "manufacturer": "Amperfied / Heidelberg",
        "model": "connect.solar",
        **details,
    }
    return DeviceInfo(**fields)


@pytest.mark.asyncio
async def test_details_taken_from_factory_topics(tmp_path: Any) -> None:
    coordinator = await _setup(
        tmp_path,
        {
            TOPIC_EOL_PRODUCT_NAME: "connect.home",
            TOPIC_EOL_SOFTWARE_VERSION: {"value": "5.1.0"},
            TOPIC_EOL_HARDWARE_VERSION: "1.2",
            TOPIC_EOL_BOX_SERIAL: "SN-1",
            TOPIC_EOL_ETH0_MAC: "006034abc123",
        },
    )

    assert coordinator.device_info == _expected(
        model="connect.home",
        sw_version="5.1.0",
        hw_version="1.2",
        serial_number="SN-1",
        connections={(CONNECTION_NETWORK_MAC, "00:60:34:ab:c1:23")},
    )


@pytest.mark.asyncio
async def test_model_falls_back_to_connect_solar(tmp_path: Any) -> None:
    coordinator = await _setup(tmp_path, {})

    assert coordinator.device_info == _expected()


@pytest.mark.asyncio
async def test_device_info_is_not_changed_after_creation(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Item assignment on DeviceInfo stops working in Home Assistant 2027.12."""
    if issubclass(DeviceInfo, dict) or not hasattr(DeviceInfo, "__setitem__"):
        pytest.skip("DeviceInfo is still a dict in this Home Assistant version")

    def _fail(self: Any, key: str, value: Any) -> None:
        raise AssertionError(f"DeviceInfo[{key!r}] was set")

    monkeypatch.setattr(DeviceInfo, "__setitem__", _fail)

    await _setup(tmp_path, {TOPIC_EOL_PRODUCT_NAME: "connect.home"})
