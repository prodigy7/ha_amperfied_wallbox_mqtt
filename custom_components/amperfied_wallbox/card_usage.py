"""Energy and cost per RFID card as long-term statistics.

Every increase of the wallbox's energy meter is booked to whoever currently
holds the charge authorization. Once an hour the bookings are written as
external statistics (one energy and, with a price configured, one cost
statistic per card), which the Energy dashboard and statistics cards can use.
Energy without an authorization (standby, sessions missing in the charge log)
is booked to "Not assigned", so all series together always add up to the meter.

While Home Assistant was not listening (first start, downtime, lost
connection), the missing part is reconstructed from the wallbox's charge log.
Its sessions carry the meter reading at begin and end, so this is a pure
comparison of meter readings and doesn't depend on clocks.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    statistics_during_period,
)
from homeassistant.components.recorder.tasks import SynchronizeTask
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_utc_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import EnergyConverter

from .const import (
    CONF_PRICE_PER_KWH,
    DOMAIN,
    TOPIC_CHARGE_PERMISSION,
    TOPIC_POWERMETER_ENERGY,
)

if TYPE_CHECKING:
    from .coordinator import AmperfiedWallboxCoordinator

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
# After (re)connecting, all retained topics arrive in a burst. Wait for it, so
# meter reading and authorization are both current before comparing them.
CATCH_UP_DELAY_SECONDS = 10
RECORDER_WAIT_SECONDS = 60
# Also marks the regular final write when Home Assistant stops.
SAVE_DELAY_SECONDS = 2 * 3600
# A larger drop than this means the meter was replaced, not a glitch.
METER_RESET_KWH = 1.0
# An hour with less than this is standby (about 0.002 kWh), not charging.
CHARGING_KWH_PER_HOUR = 0.1
_EPOCH = datetime(2000, 1, 1, tzinfo=UTC)
# Everything the wallbox has, including entries from before its clock was set.
_LOG_START = "2020-01-01T00:00:00+0100"

SOURCE_NAMES = {"app": "App", "web": "Web interface"}


@dataclass(frozen=True)
class Card:
    """Who energy is booked to: an RFID card, another source, or nobody."""

    key: str
    name: str


NOT_ASSIGNED = Card("unassigned", "Not assigned")


@dataclass(frozen=True)
class Session:
    """The meter range a card was charging in."""

    card: Card
    begin: float
    end: float


def card_from_authorization(raw: Any) -> Card:
    """The card behind a chargePermission or charge log authentication.

    RFID cards are identified by a hash of their uuid: the label can be
    changed at any time, and the uuid itself is treated as personal data (see
    diagnostics.py) and must not end up in statistic IDs.
    """
    if not isinstance(raw, dict):
        return NOT_ASSIGNED
    source = raw.get("source")
    if raw.get("uuid"):
        digest = hashlib.sha256(raw["uuid"].encode()).hexdigest()[:8]
        return Card(f"card_{digest}", raw.get("label") or f"RFID card {digest[:4]}")
    if not source or source == "none":
        return NOT_ASSIGNED
    key = "".join(c if c.isascii() and c.isalnum() else "_" for c in source.lower())
    return Card(f"source_{key}", SOURCE_NAMES.get(source, source))


def sessions_from_log(response: Any) -> list[Session]:
    """Completed sessions with consumption from a clog/get response, oldest first."""
    entries = response.get("value") if isinstance(response, dict) else None
    sessions = []
    for entry in entries or []:
        meter = entry.get("meter") or {}
        begin, end = meter.get("posBegin"), meter.get("posEnd")
        if begin is None or end is None or end <= begin:
            continue
        sessions.append(Session(card_from_authorization(entry.get("authentication")), begin, end))
    return sorted(sessions, key=lambda session: session.begin)


def split_by_session(start: float, end: float, sessions: list[Session]) -> dict[Card, float]:
    """Distributes the meter range start..end to the sessions it overlaps."""
    usage: dict[Card, float] = {}
    rest = end - start
    for session in sessions:
        overlap = min(end, session.end) - max(start, session.begin)
        if overlap > 0:
            usage[session.card] = usage.get(session.card, 0.0) + overlap
            rest -= overlap
    if rest > 1e-6:
        usage[NOT_ASSIGNED] = usage.get(NOT_ASSIGNED, 0.0) + rest
    return usage


def _hour(moment: datetime) -> datetime:
    return moment.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def _store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.card_usage.{entry_id}")


async def async_remove_stored_usage(hass: HomeAssistant, entry_id: str) -> None:
    """Deletes the bookkeeping of a removed config entry (statistics are kept)."""
    await _store(hass, entry_id).async_remove()


class CardUsage:
    """Books the energy meter to cards and publishes the statistics."""

    def __init__(self, hass: HomeAssistant, coordinator: AmperfiedWallboxCoordinator) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self.entry = coordinator.entry
        self._store = _store(hass, self.entry.entry_id)
        self._lock = asyncio.Lock()
        # False while bookings may be missing, see _async_catch_up.
        self._ready = False
        self._connection_lost = False
        self._catch_up_task: asyncio.Task[None] | None = None
        self._unsubscribe: list[Any] = []

        # --- Persisted ---
        self._meter: float | None = None  # reading everything is booked up to
        self._permission: list[Any] | None = None  # [card key, timestamp] at that reading
        # Booked but not yet published: hour (ISO, UTC) -> card key -> kWh
        self._pending: dict[str, dict[str, float]] = {}
        # Card key -> name and running totals of the published statistics.
        # cost is None until the first cost statistic has been written.
        self._cards: dict[str, dict[str, Any]] = {}

    async def async_start(self) -> None:
        """Loads the bookkeeping and starts listening once Home Assistant runs.

        The recorder only works off its queue after the start has finished, so
        nothing here may wait for it earlier.
        """
        if (stored := await self._store.async_load()) is not None:
            self._meter = stored["meter"]
            self._permission = stored["permission"]
            self._pending = stored["pending"]
            self._cards = stored["cards"]
        # If Home Assistant already runs (reload), this calls _async_on_started
        # right away, which adds its own listeners: append, don't assign.
        self._unsubscribe.append(async_at_started(self.hass, self._async_on_started))

    async def async_stop(self) -> None:
        """Stops booking and saves."""
        while self._unsubscribe:
            self._unsubscribe.pop()()
        if self._catch_up_task is not None:
            self._catch_up_task.cancel()
        if self._meter is not None:
            await self._store.async_save(self._as_dict())

    def async_recalculate_costs(self) -> None:
        """Rebuilds all past costs with the current price on the next publish."""
        for card in self._cards.values():
            card["cost"] = None

    def _as_dict(self) -> dict[str, Any]:
        return {
            "meter": self._meter,
            "permission": self._permission,
            "pending": self._pending,
            "cards": self._cards,
        }

    async def _async_on_started(self, _hass: HomeAssistant) -> None:
        self._unsubscribe.append(self.coordinator.async_add_listener(self._on_update))
        self._unsubscribe.append(
            async_track_utc_time_change(self.hass, self._async_on_hour, minute=0, second=30)
        )
        self._start_catch_up()

    # --- Reading the wallbox state -------------------------------------------------

    def _reading(self) -> float | None:
        raw = (self.coordinator.data or {}).get(TOPIC_POWERMETER_ENERGY)
        value = raw.get("value") if isinstance(raw, dict) else raw
        return float(value) if isinstance(value, (int, float)) else None

    def _current(self) -> tuple[Card, str | None]:
        """Who holds the charge authorization, and since when."""
        raw = (self.coordinator.data or {}).get(TOPIC_CHARGE_PERMISSION)
        return card_from_authorization(raw), raw.get("timestamp") if isinstance(raw, dict) else None

    # --- Booking -------------------------------------------------------------------

    def _book(self, card: Card, kwh: float, hour: datetime) -> None:
        # The label only names new cards: sessions keep the label they were
        # started with, so later names come from _async_update_names.
        self._cards.setdefault(card.key, {"name": card.name, "energy": 0.0, "cost": None})
        bookings = self._pending.setdefault(hour.isoformat(), {})
        bookings[card.key] = bookings.get(card.key, 0.0) + kwh

    @callback
    def _on_update(self) -> None:
        """Books the meter increase since the last telemetry message."""
        if not self.coordinator.last_update_success:
            self._ready = False
            self._connection_lost = True
            return
        if self._connection_lost:
            self._connection_lost = False
            self._start_catch_up()
        if not self._ready:
            return
        reading = self._reading()
        if reading is None or self._meter is None:
            return
        card, since = self._current()
        if reading > self._meter:
            self._book(card, reading - self._meter, _hour(dt_util.utcnow()))
            self._meter = reading
        elif self._meter - reading > METER_RESET_KWH:
            _LOGGER.warning("Energy meter dropped from %s to %s kWh", self._meter, reading)
            self._meter = reading
        self._permission = [card.key, since]

    def _start_catch_up(self) -> None:
        if self._catch_up_task is None or self._catch_up_task.done():
            self._catch_up_task = self.entry.async_create_background_task(
                self.hass, self._async_catch_up(), name="amperfied_wallbox_card_usage_catch_up"
            )

    async def _async_catch_up(self) -> None:
        """Books what happened while nobody was listening, then publishes.

        On failure the next full hour tries again; the meter range stays open
        until then, so nothing gets lost.
        """
        await asyncio.sleep(CATCH_UP_DELAY_SECONDS)
        try:
            history = await self._async_meter_history() if self._meter is None else []
            sessions: list[Session] = []
            if self._needs_charge_log():
                sessions = sessions_from_log(
                    await self.coordinator.client.async_get_charge_log(
                        filter_after=_LOG_START,
                        filter_before=(dt_util.now() + timedelta(days=1)).strftime(
                            "%Y-%m-%dT%H:%M:%S%z"
                        ),
                    )
                )
        except Exception:
            _LOGGER.warning("Could not update the usage per card, trying again later", exc_info=True)
            return
        reading = self._reading()
        if reading is None or not self.coordinator.last_update_success:
            return
        self._book_missing(reading, history, sessions)
        self._ready = True
        await self._async_publish()

    def _needs_charge_log(self) -> bool:
        """Not if the meter stood still or the same authorization is still active."""
        card, since = self._current()
        if self._meter is None:
            return True
        if self._reading() == self._meter:
            return False
        return card == NOT_ASSIGNED or self._permission != [card.key, since]

    def _book_missing(
        self, reading: float, history: list[tuple[datetime, float]], sessions: list[Session]
    ) -> None:
        """Books the range up to reading, hour by hour as far as history reaches."""
        card, since = self._current()
        start = self._meter
        if start is None:
            start = history[0][1] if history else reading
        if card != NOT_ASSIGNED:
            # The running session is not in the log yet. It began after the
            # last logged one, and not before its authorization.
            begin = max([start, *(session.end for session in sessions)])
            authorized = dt_util.parse_datetime(since) if since else None
            if authorized is not None:
                before = [
                    state for hour, state in history if hour + timedelta(hours=1) <= authorized
                ]
                begin = max([begin, *before])
            sessions = [*sessions, Session(card, begin, float("inf"))]

        now = _hour(dt_util.utcnow())
        for hour, state in [*history, (now, reading)]:
            if state > start:
                for owner, kwh in split_by_session(start, state, sessions).items():
                    self._book(owner, kwh, hour)
                start = state
            elif start - state > METER_RESET_KWH:
                start = state
        self._meter = reading
        self._permission = [card.key, since]

    # --- Statistics ----------------------------------------------------------------

    async def _async_on_hour(self, _now: datetime) -> None:
        if self._ready:
            await self._async_publish()
        else:
            self._start_catch_up()

    def statistic_id(self, key: str, kind: str) -> str:
        return f"{DOMAIN}:{self.entry.entry_id[-8:].lower()}_{key}_{kind}"

    async def _async_publish(self) -> None:
        """Writes all completed hours to the recorder."""
        await self._async_update_names()
        price = self.entry.options.get(CONF_PRICE_PER_KWH)
        async with self._lock:
            if price is not None:
                await self._async_rebuild_missing_costs(price)
            energy: dict[str, list[StatisticData]] = {}
            cost: dict[str, list[StatisticData]] = {}
            current = _hour(dt_util.utcnow())
            for hour in sorted(self._pending, key=datetime.fromisoformat):
                start = datetime.fromisoformat(hour)
                if start >= current:
                    continue
                for key, kwh in self._pending.pop(hour).items():
                    card = self._cards[key]
                    card["energy"] = round(card["energy"] + kwh, 6)
                    energy.setdefault(key, []).append(
                        StatisticData(start=start, state=round(kwh, 6), sum=card["energy"])
                    )
                    if price is None:
                        continue
                    card["cost"] = round((card["cost"] or 0.0) + kwh * price, 6)
                    cost.setdefault(key, []).append(
                        StatisticData(start=start, state=round(kwh * price, 6), sum=card["cost"])
                    )
            for key, rows in energy.items():
                self._add_statistics(key, "energy", rows)
            for key, rows in cost.items():
                self._add_statistics(key, "cost", rows)
            await self._store.async_save(self._as_dict())
            self._store.async_delay_save(self._as_dict, SAVE_DELAY_SECONDS)

    async def async_assign_unassigned(
        self, name: str, start: datetime | None = None, end: datetime | None = None
    ) -> dict[datetime, float]:
        """Moves charging booked to nobody to the card called `name`.

        For sessions missing in the wallbox's charge log. Standby consumption
        stays where it is. Returns the moved energy per hour.
        """
        source = NOT_ASSIGNED.key
        names = {key: card["name"] for key, card in self._cards.items() if key != source}
        targets = [key for key in names if names[key] == name]
        if len(targets) != 1:
            raise ServiceValidationError(
                f"Expected exactly one card called '{name}', found {len(targets)}. "
                f"Known cards: {', '.join(sorted(names.values())) or 'none'}"
            )
        target = targets[0]
        async with self._lock:
            await self._async_wait_for_recorder()
            moved = {
                hour: kwh
                for hour, kwh in await self._async_hourly(self.statistic_id(source, "energy"))
                if kwh >= CHARGING_KWH_PER_HOUR
                and (start is None or hour >= start)
                and (end is None or hour < end)
            }
            if not moved:
                return {}
            await self._async_move(source, target, "energy", set(moved))
            if None in (self._cards[source]["cost"], self._cards[target]["cost"]):
                # Not calculated yet, the next publish derives them from the energy.
                self._cards[source]["cost"] = self._cards[target]["cost"] = None
            else:
                await self._async_move(source, target, "cost", set(moved))
            await self._store.async_save(self._as_dict())
        return moved

    async def _async_move(self, source: str, target: str, kind: str, hours: set[datetime]) -> None:
        """Moves the given hours between two statistics and rewrites both."""
        source_rows = dict(await self._async_hourly(self.statistic_id(source, kind)))
        target_rows = dict(await self._async_hourly(self.statistic_id(target, kind)))
        for hour in hours & source_rows.keys():
            target_rows[hour] = target_rows.get(hour, 0.0) + source_rows[hour]
            source_rows[hour] = 0.0
        for key, values in ((source, source_rows), (target, target_rows)):
            total = 0.0
            rows = []
            for hour in sorted(values):
                total = round(total + values[hour], 6)
                rows.append(StatisticData(start=hour, state=round(values[hour], 6), sum=total))
            self._add_statistics(key, kind, rows)
            self._cards[key][kind] = total

    async def _async_update_names(self) -> None:
        """Takes over the current labels from the wallbox's card list."""
        try:
            rfid_list = await self.coordinator.client.async_get_rfid_list()
        except Exception:
            _LOGGER.debug("Could not read the RFID list, keeping the card names", exc_info=True)
            return
        for raw in rfid_list:
            card = card_from_authorization(raw)
            stored = self._cards.get(card.key)
            if stored is None or stored["name"] == card.name:
                continue
            stored["name"] = card.name
            # No new rows, this only renames the statistics that exist already.
            if stored["energy"] > 0:
                self._add_statistics(card.key, "energy", [])
            if stored["cost"] is not None:
                self._add_statistics(card.key, "cost", [])

    def _add_statistics(self, key: str, kind: str, rows: list[StatisticData]) -> None:
        is_energy = kind == "energy"
        name = f"Wallbox: {self._cards[key]['name']}"
        async_add_external_statistics(
            self.hass,
            StatisticMetaData(
                mean_type=StatisticMeanType.NONE,
                has_sum=True,
                name=name if is_energy else f"{name} (cost)",
                source=DOMAIN,
                statistic_id=self.statistic_id(key, kind),
                unit_class=EnergyConverter.UNIT_CLASS if is_energy else None,
                unit_of_measurement=(
                    UnitOfEnergy.KILO_WATT_HOUR if is_energy else self.hass.config.currency
                ),
            ),
            rows,
        )

    async def _async_rebuild_missing_costs(self, price: float) -> None:
        """Derives the costs of already published energy, e.g. after setting a price."""
        keys = [
            key for key, card in self._cards.items() if card["cost"] is None and card["energy"] > 0
        ]
        if not keys:
            return
        await self._async_wait_for_recorder()
        for key in keys:
            total = 0.0
            rows = []
            for start, kwh in await self._async_hourly(self.statistic_id(key, "energy")):
                total = round(total + kwh * price, 6)
                rows.append(StatisticData(start=start, state=round(kwh * price, 6), sum=total))
            if rows:
                self._add_statistics(key, "cost", rows)
            self._cards[key]["cost"] = total

    async def _async_wait_for_recorder(self) -> None:
        """Waits until all statistics queued so far can be read back."""
        done: asyncio.Future[None] = self.hass.loop.create_future()
        get_instance(self.hass).queue_task(SynchronizeTask(done))
        async with asyncio.timeout(RECORDER_WAIT_SECONDS):
            await done

    async def _async_meter_history(self) -> list[tuple[datetime, float]]:
        """Hourly meter readings Home Assistant has recorded so far."""
        entity_id = er.async_get(self.hass).async_get_entity_id(
            "sensor", DOMAIN, f"{self.entry.entry_id}_total_energy"
        )
        return await self._async_hourly(entity_id) if entity_id else []

    async def _async_hourly(self, statistic_id: str) -> list[tuple[datetime, float]]:
        result = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            _EPOCH,
            None,
            {statistic_id},
            "hour",
            {"energy": UnitOfEnergy.KILO_WATT_HOUR},
            {"state"},
        )
        return [
            (dt_util.utc_from_timestamp(row["start"]), row["state"])
            for row in result.get(statistic_id, [])
            if row.get("state") is not None
        ]
