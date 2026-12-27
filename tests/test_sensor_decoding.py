"""Unit tests for sensor.py's decoding helpers and native_value/attributes.

Uses the recorded telemetry fixtures (tests/fixtures/*.json, real snapshots
from a live wallbox) instead of hand-rolled data, so these tests double as
a regression check against actually-observed payload shapes.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.components.sensor import SensorDeviceClass

from custom_components.amperfied_wallbox.sensor import (
    SENSOR_DESCRIPTIONS,
    AmperfiedWallboxSensor,
    _charge_permission_attributes,
    _charge_permission_source,
    _grid_field,
    _grid_field_sum,
    _last_session_attributes,
    _last_session_energy,
    _semicolon_field,
    _state_key,
)

from .helpers import FakeCoordinator, FakeEntry


def _sensor_for(data: dict[str, Any], key: str) -> AmperfiedWallboxSensor:
    description = next(d for d in SENSOR_DESCRIPTIONS if d.key == key)
    return AmperfiedWallboxSensor(FakeCoordinator(data), FakeEntry(), description)


class TestSemicolonField:
    def test_extracts_by_index(self) -> None:
        assert _semicolon_field("3054;3070;2965", 0) == 3054.0
        assert _semicolon_field("3054;3070;2965", 2) == 2965.0

    def test_alternating_voltage_current_layout(self) -> None:
        raw = "229.29;13.533;230.53;13.551;230.44;13.018"
        assert _semicolon_field(raw, 0) == 229.29  # voltage L1
        assert _semicolon_field(raw, 1) == 13.533  # current L1
        assert _semicolon_field(raw, 4) == 230.44  # voltage L3

    def test_ndigits_rounds_the_result(self) -> None:
        raw = "229.29;13.533;230.53;13.551;230.44;13.018"
        assert _semicolon_field(raw, 0, ndigits=0) == 229.0
        assert _semicolon_field(raw, 2, ndigits=0) == 231.0  # 230.53 rounds up
        assert _semicolon_field(raw, 1, ndigits=1) == 13.5

    def test_ndigits_none_leaves_full_precision(self) -> None:
        assert _semicolon_field("229.29", 0, ndigits=None) == 229.29

    def test_ndigits_does_not_affect_none_result(self) -> None:
        assert _semicolon_field("not-a-number", 0, ndigits=0) is None

    def test_out_of_range_returns_none(self) -> None:
        assert _semicolon_field("0;0;0", 5) is None

    def test_non_string_returns_none(self) -> None:
        assert _semicolon_field(None, 0) is None
        assert _semicolon_field({"value": "x"}, 0) is None


class TestGridField:
    def test_field_and_sum(self) -> None:
        raw = {"surplusPower": 42.0, "gridPower": [1.0, 2.0, 3.0]}
        assert _grid_field(raw, "surplusPower") == 42.0
        assert _grid_field_sum(raw, "gridPower") == 6.0

    def test_non_dict_returns_none(self) -> None:
        assert _grid_field(None, "surplusPower") is None
        assert _grid_field_sum("not a dict", "gridPower") is None

    def test_missing_key_returns_none(self) -> None:
        assert _grid_field_sum({}, "gridPower") is None


class TestChargePermission:
    def test_source_and_attributes_for_rfid(self) -> None:
        raw = {
            "uuid": "de:ad:be:ef:00:11:22",
            "cardnum": "-",
            "label": "Autoschlüssel Fob",
            "source": "rfid",
            "timestamp": "2026-07-18T16:18:32Z",
        }
        assert _charge_permission_source(raw) == "rfid"
        attrs = _charge_permission_attributes(raw)
        assert attrs == {"label": "Autoschlüssel Fob", "timestamp": "2026-07-18T16:18:32Z"}
        # uuid/cardnum identify a physical RFID card -- must never leak into attributes.
        assert "uuid" not in attrs
        assert "cardnum" not in attrs

    def test_empty_permission_is_none(self) -> None:
        assert _charge_permission_source({}) == "none"
        assert _charge_permission_attributes({}) == {}


class TestLastSession:
    def test_energy_and_attributes(self) -> None:
        raw = {
            "energy": 0.064,
            "begin": "2026-07-18T18:18:32+0200",
            "end": "2026-07-18T18:19:25+0200",
            "chargingDuration": 28,
            "sessionDuration": 53,
            "authentication": {
                "source": "rfid",
                "label": "Autoschlüssel Fob",
                "uuid": "should-never-appear",
            },
        }
        assert _last_session_energy(raw) == 0.064
        attrs = _last_session_attributes(raw)
        assert attrs["source"] == "rfid"
        assert attrs["label"] == "Autoschlüssel Fob"
        assert attrs["chargingDuration"] == 28
        assert "uuid" not in attrs


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("charging_power", 0),
        ("total_energy", 1999.167),
        ("pcb_temperature", 34.0),
        ("ev_state", "a1"),
        ("wallbox_state", "available"),
        ("power_limit", 0),
        ("energy_manager_state", "available"),
        ("active_phases", 3),
        ("limiter", "nocar"),
        ("phase_switch_state", "ready"),
        ("charge_permission_source", "none"),
        ("surplus_power", 0.0),
        ("grid_power", 0.0),
        ("house_power", 0.0),
        ("power_phase_1", 0.0),
        ("voltage_phase_1", 233.0),  # rounded to whole volts, see _semicolon_field
        ("current_phase_1", 0.0),
    ],
)
def test_native_value_idle(telemetry_idle: dict[str, Any], key: str, expected: Any) -> None:
    assert _sensor_for(telemetry_idle, key).native_value == expected


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("charging_power", 9089),
        ("ev_state", "c2"),
        ("wallbox_state", "charging"),
        ("power_limit", 9660),
        ("energy_manager_state", "limit_current"),
        ("limiter", "none"),
        ("charge_permission_source", "rfid"),
        ("power_phase_1", 3054.0),
        ("power_phase_2", 3070.0),
        ("power_phase_3", 2965.0),
        ("voltage_phase_1", 229.0),  # rounded to whole volts, see _semicolon_field
        ("current_phase_1", 13.533),
        ("voltage_phase_3", 230.0),  # rounded to whole volts
        ("current_phase_3", 13.018),
    ],
)
def test_native_value_charging(telemetry_charging: dict[str, Any], key: str, expected: Any) -> None:
    assert _sensor_for(telemetry_charging, key).native_value == expected


def test_last_charge_session_sensor(telemetry_idle: dict[str, Any]) -> None:
    sensor = _sensor_for(telemetry_idle, "last_charge_session_energy")
    assert sensor.native_value == 0.064
    attrs = sensor.extra_state_attributes
    assert attrs is not None
    assert attrs["source"] == "rfid"
    assert "uuid" not in attrs


def test_charge_permission_source_rich_rfid_attributes(telemetry_charging: dict[str, Any]) -> None:
    sensor = _sensor_for(telemetry_charging, "charge_permission_source")
    assert sensor.native_value == "rfid"
    attrs = sensor.extra_state_attributes
    assert attrs is not None
    assert attrs["label"] == "Autoschlüssel Fob"
    assert "uuid" not in attrs
    assert "cardnum" not in attrs


def test_all_sensor_descriptions_have_unique_keys() -> None:
    keys = [d.key for d in SENSOR_DESCRIPTIONS]
    assert len(keys) == len(set(keys))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("B2", "b2"),
        ("SuspendedEV", "suspended_ev"),
        ("SuspendedEVSE", "suspended_evse"),
        ("CarPlugedIn", "car_pluged_in"),
        ("powermeterFailSafe", "powermeter_fail_safe"),
        ("nocar", "nocar"),
    ],
)
def test_state_key(raw: str, expected: str) -> None:
    assert _state_key(raw) == expected


def test_unknown_state_is_shown_instead_of_rejected() -> None:
    sensor = _sensor_for({"api/t/chargectrl/wbState": "SomethingNew"}, "wallbox_state")
    # Set by Home Assistant when the entity is added; state needs it for units.
    sensor.platform_data = SimpleNamespace(
        platform_name="amperfied_wallbox",
        domain="sensor",
        default_language_platform_translations={},
    )
    assert sensor.state == "something_new"
    assert "something_new" not in (sensor.entity_description.options or [])


def test_enum_sensor_without_data() -> None:
    sensor = _sensor_for({}, "ev_state")
    assert sensor.native_value is None
    assert sensor.options == sensor.entity_description.options


@pytest.mark.parametrize("file", ["strings.json", "translations/en.json", "translations/de.json"])
def test_every_enum_state_is_translated(file: str) -> None:
    component = Path(__file__).parent.parent / "custom_components" / "amperfied_wallbox"
    sensors = json.loads((component / file).read_text(encoding="utf-8"))["entity"]["sensor"]
    enums = [d for d in SENSOR_DESCRIPTIONS if d.device_class is SensorDeviceClass.ENUM]
    assert len(enums) == 6
    for description in enums:
        states = sensors[description.translation_key]["state"]
        assert set(states) == set(description.options or [])
        # Same key rule as hassfest
        assert all(re.fullmatch(r"[a-z0-9](?:[a-z0-9_-]*[a-z0-9])?", key) for key in states)
