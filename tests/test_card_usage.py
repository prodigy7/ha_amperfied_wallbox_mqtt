"""Unit tests for card_usage.py: who is energy booked to, and what gets published."""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from custom_components.amperfied_wallbox import card_usage
from custom_components.amperfied_wallbox.card_usage import (
    NOT_ASSIGNED,
    CardUsage,
    Session,
    card_from_authorization,
    sessions_from_log,
    split_by_session,
)
from custom_components.amperfied_wallbox.config_flow import AmperfiedWallboxOptionsFlow
from custom_components.amperfied_wallbox.const import (
    DOMAIN,
    TOPIC_CHARGE_PERMISSION,
    TOPIC_POWERMETER_ENERGY,
)

ANNA = {"source": "rfid", "uuid": "aa:aa", "label": "Anna", "timestamp": "2026-12-01T10:30:00Z"}
BEN = {"source": "rfid", "uuid": "bb:bb", "label": "Ben", "timestamp": "2026-12-01T12:10:00Z"}
ANNA_CARD = card_from_authorization(ANNA)
BEN_CARD = card_from_authorization(BEN)


def _at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 1, hour, minute, tzinfo=UTC)


def _log(*sessions: tuple[dict[str, Any], float, float]) -> dict[str, Any]:
    return {
        "value": [
            {"authentication": who, "meter": {"posBegin": begin, "posEnd": end}}
            for who, begin, end in sessions
        ]
    }


class TestCardFromAuthorization:
    def test_label_change_keeps_the_key_and_uuid_stays_private(self) -> None:
        renamed = card_from_authorization({**ANNA, "label": "Anna 2"})
        assert renamed.key == ANNA_CARD.key
        assert renamed.name == "Anna 2"
        assert "aa:aa" not in ANNA_CARD.key

    def test_card_without_label(self) -> None:
        assert card_from_authorization({**ANNA, "label": ""}).name.startswith("RFID card ")

    def test_other_sources(self) -> None:
        card = card_from_authorization({"source": "web", "label": "admin"})
        assert (card.key, card.name) == ("source_web", "Web interface")

    @pytest.mark.parametrize("raw", [None, {}, {"source": "none"}, {"source": "", "uuid": ""}])
    def test_nobody(self, raw: Any) -> None:
        assert card_from_authorization(raw) == NOT_ASSIGNED


def test_sessions_from_log_sorts_and_drops_empty_ones() -> None:
    log = _log((BEN, 20, 30), (ANNA, 5, 5), (ANNA, 1, 10))
    log["value"].append({"authentication": None})
    assert sessions_from_log(log) == [Session(ANNA_CARD, 1, 10), Session(BEN_CARD, 20, 30)]
    assert sessions_from_log({}) == []


def test_split_by_session_adds_up_to_the_meter() -> None:
    sessions = [Session(ANNA_CARD, 0, 10), Session(BEN_CARD, 12, 20)]
    assert split_by_session(8, 15, sessions) == {ANNA_CARD: 2, BEN_CARD: 3, NOT_ASSIGNED: 2}


@pytest.fixture
def published() -> dict[str, list[Any]]:
    return {}


@pytest_asyncio.fixture
async def usage(tmp_path: Path, published: dict[str, list[Any]]) -> Any:
    """CardUsage with a fake wallbox and recorder; the clock is set per test."""
    hass = HomeAssistant(str(tmp_path))
    coordinator: Any = SimpleNamespace(
        data={},
        last_update_success=True,
        client=SimpleNamespace(
            async_get_charge_log=AsyncMock(return_value={"value": []}),
            async_get_rfid_list=AsyncMock(return_value=[]),
        ),
        entry=SimpleNamespace(entry_id="01TESTENTRY", options={"price_per_kwh": 0.5}),
    )
    instance = CardUsage(hass, coordinator)

    def _publish(_hass: Any, metadata: Any, rows: list[Any]) -> None:
        published.setdefault(metadata["name"], []).extend(rows)

    with (
        patch.object(card_usage, "CATCH_UP_DELAY_SECONDS", 0),
        patch.object(card_usage, "async_add_external_statistics", _publish),
        patch.object(CardUsage, "_async_meter_history", AsyncMock(return_value=[])),
    ):
        yield instance
    await hass.async_stop(force=True)


def _state(usage: Any, now: datetime, meter: float, who: dict[str, Any]) -> Any:
    """Sets the wallbox state and the clock."""
    usage.coordinator.data = {TOPIC_POWERMETER_ENERGY: meter, TOPIC_CHARGE_PERMISSION: who}
    return patch.object(card_usage.dt_util, "utcnow", return_value=now)


def _update(usage: Any, now: datetime, meter: float, who: dict[str, Any]) -> None:
    with _state(usage, now, meter, who):
        usage._on_update()


async def _catch_up(usage: Any, now: datetime, meter: float, who: dict[str, Any]) -> None:
    with _state(usage, now, meter, who):
        await usage._async_catch_up()


async def _publish(usage: Any, now: datetime) -> None:
    with patch.object(card_usage.dt_util, "utcnow", return_value=now):
        await usage._async_publish()


def _sums(published: dict[str, list[Any]]) -> dict[str, float]:
    return {name: rows[-1]["sum"] for name, rows in published.items()}


@pytest.mark.asyncio
async def test_live_booking_per_hour_and_card(usage: Any, published: dict[str, list[Any]]) -> None:
    await _catch_up(usage, _at(10), 100.0, {})
    _update(usage, _at(10, 20), 100.1, {})
    _update(usage, _at(10, 40), 103.1, ANNA)
    _update(usage, _at(11, 10), 105.1, ANNA)
    _update(usage, _at(11, 20), 105.1, {})
    _update(usage, _at(11, 50), 109.1, BEN)
    await _publish(usage, _at(11, 55))
    assert "Wallbox: Ben" not in published  # the running hour is not final yet
    await _publish(usage, _at(12))

    anna = [(row["start"], row["state"], row["sum"]) for row in published["Wallbox: Anna"]]
    assert anna == [(_at(10), 3.0, 3.0), (_at(11), 2.0, 5.0)]
    assert _sums(published) == {
        "Wallbox: Not assigned": 0.1,
        "Wallbox: Not assigned (cost)": 0.05,
        "Wallbox: Anna": 5.0,
        "Wallbox: Anna (cost)": 2.5,
        "Wallbox: Ben": 4.0,
        "Wallbox: Ben (cost)": 2.0,
    }


@pytest.mark.asyncio
async def test_first_start_uses_the_recorded_meter(
    usage: Any, published: dict[str, list[Any]]
) -> None:
    usage._async_meter_history.return_value = [
        (_at(8), 100.0),
        (_at(9), 104.0),
        (_at(10), 105.0),
        (_at(11), 105.0),
    ]
    usage.coordinator.client.async_get_charge_log.return_value = _log((ANNA, 100.0, 103.0))
    # Ben started at 12:10 and is still charging: not in the log yet.
    await _catch_up(usage, _at(13), 111.0, BEN)
    await _publish(usage, _at(14))

    assert [row["start"] for row in published["Wallbox: Anna"]] == [_at(9)]
    sums = _sums(published)
    assert sums["Wallbox: Anna"] == 3.0
    assert sums["Wallbox: Ben"] == 6.0
    assert sums["Wallbox: Not assigned"] == 2.0


@pytest.mark.asyncio
async def test_downtime_is_split_with_the_charge_log(
    usage: Any, published: dict[str, list[Any]]
) -> None:
    await _catch_up(usage, _at(10), 100.0, ANNA)
    usage.coordinator.last_update_success = False
    usage._on_update()
    assert not usage._ready
    usage.coordinator.last_update_success = True
    usage.coordinator.client.async_get_charge_log.return_value = _log(
        (ANNA, 95.0, 102.0), (BEN, 102.0, 107.0)
    )
    await _catch_up(usage, _at(15), 107.0, {})
    await _publish(usage, _at(16))

    sums = _sums(published)
    assert (sums["Wallbox: Anna"], sums["Wallbox: Ben"]) == (2.0, 5.0)


@pytest.mark.asyncio
async def test_downtime_with_the_same_authorization_needs_no_log(
    usage: Any, published: dict[str, list[Any]]
) -> None:
    await _catch_up(usage, _at(10), 100.0, ANNA)
    client = usage.coordinator.client
    client.async_get_charge_log.reset_mock()
    await _catch_up(usage, _at(12), 104.0, ANNA)
    await _publish(usage, _at(13))
    client.async_get_charge_log.assert_not_awaited()
    assert _sums(published)["Wallbox: Anna"] == 4.0


@pytest.mark.asyncio
async def test_failed_log_request_loses_nothing(usage: Any, published: dict[str, list[Any]]) -> None:
    await _catch_up(usage, _at(10), 100.0, {})
    usage._ready = False
    client = usage.coordinator.client
    client.async_get_charge_log.side_effect = TimeoutError
    await _catch_up(usage, _at(12), 104.0, ANNA)
    assert not usage._ready
    client.async_get_charge_log.side_effect = None
    client.async_get_charge_log.return_value = _log((ANNA, 100.0, 105.0))
    await _catch_up(usage, _at(13), 105.0, {})
    await _publish(usage, _at(14))
    assert _sums(published)["Wallbox: Anna"] == 5.0


@pytest.mark.asyncio
async def test_bookkeeping_survives_a_restart(usage: Any, published: dict[str, list[Any]]) -> None:
    await _catch_up(usage, _at(10), 100.0, ANNA)
    _update(usage, _at(10, 30), 102.0, ANNA)
    await usage.async_stop()

    restarted = CardUsage(usage.hass, usage.coordinator)
    with patch.object(card_usage, "async_at_started", return_value=lambda: None):
        await restarted.async_start()
    await _catch_up(restarted, _at(11), 103.0, ANNA)
    await _publish(restarted, _at(12))
    assert _sums(published)["Wallbox: Anna"] == 3.0


@pytest.mark.asyncio
async def test_meter_glitch_and_replacement(usage: Any, published: dict[str, list[Any]]) -> None:
    await _catch_up(usage, _at(10), 100.0, ANNA)
    _update(usage, _at(10, 1), 99.9, ANNA)  # glitch: must not be booked twice
    _update(usage, _at(10, 2), 100.0, ANNA)
    _update(usage, _at(10, 3), 0.0, ANNA)  # new meter
    _update(usage, _at(10, 4), 1.5, ANNA)
    await _publish(usage, _at(11))
    assert _sums(published)["Wallbox: Anna"] == 1.5


@pytest.mark.asyncio
async def test_stop_after_a_reload_leaves_nothing_behind(usage: Any) -> None:
    """When Home Assistant already runs, the listeners are added during async_start."""
    usage.hass.set_state(CoreState.running)
    remove_listener, remove_timer = MagicMock(), MagicMock()
    usage.coordinator.async_add_listener = MagicMock(return_value=remove_listener)
    usage._start_catch_up = MagicMock()
    with patch.object(card_usage, "async_track_utc_time_change", return_value=remove_timer):
        await usage.async_start()
        await usage.hass.async_block_till_done()
    usage._start_catch_up.assert_called_once()
    await usage.async_stop()
    remove_listener.assert_called_once()
    remove_timer.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(("new_price", "reloads"), [(0.5, 1), (0.6, 0)])
async def test_recalculating_costs_takes_effect_immediately(
    usage: Any, new_price: float, reloads: int
) -> None:
    """Home Assistant reloads by itself only if the saved options changed."""
    usage._cards = {"card_x": {"name": "X", "energy": 1.0, "cost": 0.5}}
    usage.coordinator.card_usage = usage
    entry = usage.coordinator.entry
    flow = AmperfiedWallboxOptionsFlow()
    flow.hass = MagicMock(data={DOMAIN: {entry.entry_id: usage.coordinator}})
    flow.async_create_entry = MagicMock()  # type: ignore[method-assign]
    with patch.object(AmperfiedWallboxOptionsFlow, "config_entry", entry):
        await flow.async_step_init({"price_per_kwh": new_price, "recalculate_costs": True})
    assert usage._cards["card_x"]["cost"] is None
    assert flow.hass.config_entries.async_schedule_reload.call_count == reloads
    flow.async_create_entry.assert_called_once_with(data={"price_per_kwh": new_price})


@pytest.mark.asyncio
async def test_renamed_card_updates_the_statistics_without_a_new_session(
    usage: Any, published: dict[str, list[Any]]
) -> None:
    await _catch_up(usage, _at(10), 100.0, ANNA)
    _update(usage, _at(10, 30), 102.0, ANNA)
    await _publish(usage, _at(11))
    assert "Wallbox: Kona" not in published

    client = usage.coordinator.client
    client.async_get_rfid_list.return_value = [{**ANNA, "label": "Kona"}, BEN]
    await _publish(usage, _at(12))
    assert published["Wallbox: Kona"] == []
    assert published["Wallbox: Kona (cost)"] == []
    assert not any("Ben" in name for name in published)  # never charged

    # The running session still carries the old label, and the list may fail.
    client.async_get_rfid_list.side_effect = TimeoutError
    _update(usage, _at(12, 30), 103.0, ANNA)
    await _publish(usage, _at(13))
    assert published["Wallbox: Kona"][-1]["sum"] == 3.0


async def _assign(usage: Any, published: dict[str, list[Any]], *args: Any) -> dict[datetime, float]:
    """Assigns with a recorder that knows what was published so far."""

    async def _hourly(statistic_id: str) -> list[tuple[datetime, float]]:
        kind = statistic_id.rsplit("_", 1)[1]
        key = next(k for k in usage._cards if usage.statistic_id(k, kind) == statistic_id)
        name = f"Wallbox: {usage._cards[key]['name']}" + (" (cost)" if kind == "cost" else "")
        return list({row["start"]: row["state"] for row in published.get(name, [])}.items())

    with (
        patch.object(usage, "_async_wait_for_recorder", AsyncMock()),
        patch.object(usage, "_async_hourly", _hourly),
    ):
        return await usage.async_assign_unassigned(*args)


async def _unassigned_sessions(usage: Any) -> None:
    """Anna charges at 10, nobody at 11 and 13, with standby at 12."""
    await _catch_up(usage, _at(10), 100.0, {})
    _update(usage, _at(10, 30), 103.0, ANNA)
    _update(usage, _at(11, 30), 107.0, {})
    _update(usage, _at(12, 30), 107.002, {})
    _update(usage, _at(13, 30), 112.002, {})
    await _publish(usage, _at(14))


@pytest.mark.asyncio
async def test_assigning_moves_charging_but_not_standby(
    usage: Any, published: dict[str, list[Any]]
) -> None:
    await _unassigned_sessions(usage)

    assert await _assign(usage, published, "Anna") == pytest.approx({_at(11): 4.0, _at(13): 5.0})

    assert _sums(published) == {
        "Wallbox: Anna": 12.0,
        "Wallbox: Anna (cost)": 6.0,
        "Wallbox: Not assigned": 0.002,
        "Wallbox: Not assigned (cost)": 0.001,
    }
    # Later bookings continue from the corrected totals.
    _update(usage, _at(14, 30), 113.002, ANNA)
    await _publish(usage, _at(15))
    assert published["Wallbox: Anna"][-1]["sum"] == 13.0
    assert published["Wallbox: Anna (cost)"][-1]["sum"] == 6.5
    # A second call has nothing left to move.
    assert await _assign(usage, published, "Anna") == {}


@pytest.mark.asyncio
async def test_assigning_a_time_window(usage: Any, published: dict[str, list[Any]]) -> None:
    await _unassigned_sessions(usage)

    assert list(await _assign(usage, published, "Anna", _at(12), _at(14))) == [_at(13)]

    assert _sums(published)["Wallbox: Anna"] == 8.0
    assert _sums(published)["Wallbox: Not assigned"] == 4.002


@pytest.mark.asyncio
async def test_assigning_to_an_unknown_card_changes_nothing(
    usage: Any, published: dict[str, list[Any]]
) -> None:
    await _unassigned_sessions(usage)
    before = _sums(published)

    with pytest.raises(ServiceValidationError, match="Known cards: Anna"):
        await _assign(usage, published, "Ben")

    assert _sums(published) == before
