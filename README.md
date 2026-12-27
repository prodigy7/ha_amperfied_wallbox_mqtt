# Home Assistant Integration: Amperfied Wallbox (MQTT Integration)

Native Home Assistant integration for Amperfied/Heidelberg connect.solar and connect.home wallboxes
(HDM-SMART-CONNECT series), connected via the wallbox's reverse-engineered
MQTT5-over-WebSocket API (no Modbus needed, web UI features remain usable).

## Installation

**Via HACS:**

1. In HACS, add this repository as a custom repository:
   `https://github.com/prodigy7/ha_amperfied_wallbox_mqtt`, category "Integration".
2. Install "Amperfied Wallbox (MQTT Integration)" from HACS, then restart Home Assistant.
3. Continue with step 3 below ("Add Integration").

**Manual install:**

1. Copy `custom_components/amperfied_wallbox/` into your Home Assistant config directory, so
   you end up with `<config>/custom_components/amperfied_wallbox/`.
2. Restart Home Assistant.
3. Go to **Settings → Devices & Services → Add Integration**, search for "Amperfied Wallbox",
   and enter:
   - **IP address or hostname** of the wallbox (e.g. `192.168.1.50`)
   - **Username** (`admin` by default)
   - **Password**
4. That's it -- the device prefix (mDNS hostname suffix) is auto-discovered, no need to look it
   up yourself. If the wallbox is unreachable or the credentials are wrong, the form shows an
   error and nothing is saved.

Once set up, all entities, the manual charge-authorization/pause/resume buttons, the Boost
switch, and the `get_charge_log` service become available immediately; no further configuration
is needed (optional: a price per kWh, see "Energy and costs per RFID card"). See "Robustness"
below for what happens if the wallbox is temporarily unreachable or the password changes later.

## Status

Core functionality is implemented and verified live against a real wallbox: connect/login,
`api/cmd/user/refreshAuth`-based token refresh (password only needed once), auto-discovery of
the device prefix, 24 sensors (charging power/energy, per-phase power/voltage/current, PCB
temperature, EV/wallbox/energy-manager state, limit reason, phase switch state, charge
authorization source, solar surplus/grid/house power, last charge session), 2 binary sensors
(EV connected, using default password), 3 buttons (manual charge authorization, pause charging,
resume charging), a Boost switch (forces the charging current, bypassing PV-surplus/load-
management strategy -- see issue #1), energy and cost statistics per RFID card with a dashboard card
(see below), a
`get_charge_log` service, RFID/device-detail
diagnostics, and device info (firmware/hardware version, serial, MAC addresses) on the HA
device page.

This integration is deliberately **read-primary**. Setting the charging power limit, phase
switching, PV surplus charging toggle, and RFID card management are intentionally *not*
implemented, even though their command topics are documented -- misconfiguring wallbox
hardware/firmware settings via Home Assistant carries a real risk of hardware damage. The Boost
switch is a deliberate, narrow exception: the current it requests always comes from the
wallbox's own installer-configured `hwCurrentLimit`, never a value entered in Home Assistant,
see `CLAUDE.md` point 8. See `PROTOCOL.md` for the full protocol
documentation and `CLAUDE.md` for the project brief.

### Status values

The status sensors show readable, translated texts (English and German) in the UI, e.g. "Plugged
in, not charging" instead of `B2`. Automations and templates use the untranslated state key:

| Sensor | State keys |
|---|---|
| EV state | `a1`/`a2` no vehicle, `b1` waiting for authorization, `b2` plugged in but not charging, `c2` charging |
| Wallbox state | `available`, `preparing`, `charging`, `suspended_ev` (paused by the vehicle), `suspended_evse` (paused by the wallbox) |
| Energy manager state | `available`, `car_pluged_in`, `limit_current`, `limit_reset`, `pause`, `force_current` |

**Breaking change in 0.2.0:** Home Assistant only translates lowercase state keys, so the states
changed from the wallbox's raw spelling (`B2` -> `b2`, `Charging` -> `charging`, `SuspendedEV` ->
`suspended_ev`). Adjust automations and templates that compare against the old values.

### Energy and costs per RFID card

The integration books every increase of the wallbox's energy meter to whoever authorized the
charging session, and publishes the result as hourly long-term statistics:

| Statistic | Meaning |
|---|---|
| `Wallbox: <card label>` | Energy charged with this RFID card (cards without a label: `RFID card <code>`) |
| `Wallbox: Web interface`, `Wallbox: App` | Sessions authorized without a card. The "Authorize charging" button counts as web interface |
| `Wallbox: Not assigned` | Standby consumption, and sessions missing in the wallbox's charge log |
| `... (cost)` | The same as costs, if an energy price is configured |

All energy statistics together add up to the wallbox's own meter. They are statistics, not
entities, so they show up in the Energy dashboard and in statistics cards, but not in the entity
list. New values appear shortly after each full hour.

**The past:** on the first start, the statistics are filled retroactively from the wallbox's
charge log, as far back as Home Assistant has recorded the "Total energy" sensor. Times when Home
Assistant was not running or not connected are filled in the same way.

**Costs:** enter your price per kWh in **Settings → Devices & Services → Amperfied Wallbox →
Configure**. The first price also applies to the past. Later changes only apply from then on,
unless you select "Recalculate all past costs". It is a fixed price: dynamic tariffs and free
solar power are not considered.

**Correcting "Not assigned":** some sessions may be missing in the wallbox's charge log, so nobody
knows which card they belong to. If you do, the `assign_usage` action (**Developer tools →
Actions**) moves them to a card, including the costs. Standby consumption stays unassigned. Without
`start` and `end` it moves everything so far, and it can't be undone:

```yaml
action: amperfied_wallbox.assign_usage
data:
  card: Family car              # the name shown in the statistics
  start: "2026-12-04 00:00:00"  # optional
  end: "2026-12-05 00:00:00"    # optional
```

**Energy dashboard:** add the energy statistics under **Settings → Dashboards → Energy →
Individual devices**. If the wallbox itself is already listed there, select it as the upstream
device of each card, otherwise the energy is counted twice. The dashboard shows no costs for
individual devices, the card below does.

#### Dashboard card

The integration brings its own card for this: consumption and costs per RFID card, with buttons to
switch between day, week, month and year. It finds all statistics by itself and also follows
renamed and new cards. It is available in English and German, and uses the colors of your theme.

Edit your dashboard, choose **Add card** and search for "Wallbox usage per card", or in YAML:

```yaml
type: custom:amperfied-wallbox-usage-card
period: month        # preselected: day, week, month (default) or year
```

There is nothing else to install. If the card is missing after an update, restart Home Assistant and
reload the page in your browser (in the app: "Reset frontend cache" in its settings).

For a chart of your own, use a "Statistics graph" card and pick the statistics by their name. In YAML
you need their IDs, which are listed in the **Statistics** tab of **Tools** ("Developer Tools"
before Home Assistant 2026.8), search for "Wallbox":

```yaml
type: statistics-graph
title: Charging costs per card
chart_type: bar
period: month        # or day, week, year
days_to_show: 365
stat_types:
  - change
entities:            # your own IDs; the ones ending in _energy show the consumption
  - amperfied_wallbox:abcd1234_card_0a1b2c3d_cost
  - amperfied_wallbox:abcd1234_unassigned_cost
```

Don't set a `name` for the entries if you want the chart to follow a renamed RFID card.

**Good to know:** a card is recognized by its ID, so it keeps its statistics when you rename it on
the wallbox. The new name appears after the next full hour. The ID itself is only used as a hash.
The wallbox knows cards, not cars: to tell cars apart, use a separate card for each.

### Usage examples

Entity IDs below assume the default device name ("Amperfied Wallbox") and are only
illustrative -- check **Settings → Devices & Services → Amperfied Wallbox → Entities** for
your actual IDs (they get a different suffix if you rename the device or run more than one
wallbox).

**Notify when the EV is plugged in:**

```yaml
automation:
  - alias: "Notify when EV is plugged in"
    trigger:
      - trigger: state
        entity_id: binary_sensor.amperfied_wallbox_ev_connected
        to: "on"
    action:
      - action: notify.notify
        data:
          message: "EV plugged in at the wallbox."
```

**Automatically authorize charging overnight** (using the button entity from an automation,
not just the dashboard):

```yaml
automation:
  - alias: "Authorize wallbox charging after 22:00"
    trigger:
      - trigger: state
        entity_id: binary_sensor.amperfied_wallbox_ev_connected
        to: "on"
    condition:
      - condition: time
        after: "22:00:00"
        before: "06:00:00"
    action:
      - action: button.press
        target:
          entity_id: button.amperfied_wallbox_authorize_charging
```

**Summarize last week's charging sessions** (calling the `get_charge_log` service and using
its response data -- note the filter times must be *local* wall-clock time, not UTC, see
PROTOCOL.md's `clog/get` notes; `now()` in HA templates already is local time):

```yaml
script:
  wallbox_weekly_summary:
    sequence:
      - action: amperfied_wallbox.get_charge_log
        data:
          filter_after: "{{ (now() - timedelta(days=7)).strftime('%Y-%m-%dT%H:%M:%S%z') }}"
          filter_before: "{{ now().strftime('%Y-%m-%dT%H:%M:%S%z') }}"
        response_variable: charge_log
      - action: notify.notify
        data:
          message: >
            {{ charge_log.value | length }} charging session(s) in the last 7 days,
            {{ charge_log.value | map(attribute='energy') | sum | round(2) }} kWh total.
```

(For just the *most recent* session, `sensor.amperfied_wallbox_last_charge_session_energy`
already covers that -- its `begin`/`end`/`source`/`label` attributes -- without needing to
call the service at all.)

**Pause charging during a peak grid tariff window, then resume automatically** (`button.pause_charging`/
`button.resume_charging` act on an already-authorized, already-charging session -- see
PROTOCOL.md's "Observed pause/resume cycle" for how this differs from stopping via the RFID fob):

```yaml
automation:
  - alias: "Pause wallbox charging during peak tariff"
    trigger:
      - trigger: time
        at: "17:00:00"
    condition:
      - condition: state
        entity_id: sensor.amperfied_wallbox_wallbox_state
        state: "charging"
    action:
      - action: button.press
        target:
          entity_id: button.amperfied_wallbox_pause_charging

  - alias: "Resume wallbox charging after peak tariff"
    trigger:
      - trigger: time
        at: "20:00:00"
    action:
      - action: button.press
        target:
          entity_id: button.amperfied_wallbox_resume_charging
```

**Attribute costs per driver/RFID card for billing** (as a notification; for charts see "Energy
and costs per RFID card" above. The wallbox itself doesn't know prices,
and it can't recognize *which car* is plugged in -- there's no vehicle-level communication over
the charging pilot signal, no VIN/ISO-15118 exchange. What it does know is *which RFID card*
authorized each session, via `authentication.label`/`authentication.source` in the charge log.
If each household member/car has their own dedicated card, grouping by that label gives you a
practical per-driver cost breakdown):

```yaml
script:
  wallbox_billing_by_driver:
    alias: "Wallbox: cost breakdown by RFID card this month"
    sequence:
      - action: amperfied_wallbox.get_charge_log
        data:
          filter_after: "{{ now().replace(day=1, hour=0, minute=0, second=0).strftime('%Y-%m-%dT%H:%M:%S%z') }}"
          filter_before: "{{ now().strftime('%Y-%m-%dT%H:%M:%S%z') }}"
        response_variable: charge_log
      - action: notify.notify
        data:
          message: >-
            {%- set price_per_kwh = 0.32 -%}
            {% for label, sessions in charge_log.value | groupby("authentication.label") -%}
            {%- set driver = label if label else (sessions[0].authentication.source ~ " (no card)") -%}
            {%- set total_kwh = sessions | map(attribute="energy") | sum -%}
            {{ driver }}: {{ total_kwh | round(2) }} kWh (~{{ (total_kwh * price_per_kwh) | round(2) }} €)
            {% endfor -%}
```

Adjust `price_per_kwh` to your actual electricity rate (or pull it from a `sensor`/`input_number`
instead of hardcoding it). Sessions with no RFID card (authorized via the button/dashboard) get
grouped under their `source` instead, e.g. "web (no card)".

### Database growth from high-frequency sensors

The wallbox pushes `power/sensor` (per-phase voltage/current) very frequently, and real grid
voltage jitters continuously at sub-volt precision -- an unrounded per-phase voltage sensor alone
can generate hundreds of thousands of recorder rows a day. The per-phase voltage sensors
(`sensor.*_voltage_phase_*`) are rounded to whole volts to cut down on this noise, since
sub-volt history isn't practically useful for a home dashboard anyway, and are **disabled by
default** (opt in via **Settings → Devices & Services → Amperfied Wallbox → Entities**) since
even rounded, they're rarely-needed detail values for most setups. This default only applies to
newly-added entities -- if you already have them enabled from before, disable them manually the
same way; Home Assistant doesn't retroactively change existing entities' enabled state.

Per-phase current and power (`sensor.*_current_phase_*`, `sensor.*_power_phase_*`,
`sensor.*_charging_power`) share the same underlying high-frequency topics and can still produce
a lot of history rows during long charging sessions (current/power actually vary meaningfully
while charging, so they aren't rounded away the same way). If your recorder database grows
faster than you'd like, consider excluding the per-phase diagnostic sensors from history
entirely -- they remain fully usable live (current value, automations) either way, just without
long-term history:

```yaml
recorder:
  exclude:
    entities:
      - sensor.amperfied_wallbox_voltage_phase_1
      - sensor.amperfied_wallbox_voltage_phase_2
      - sensor.amperfied_wallbox_voltage_phase_3
      - sensor.amperfied_wallbox_current_phase_1
      - sensor.amperfied_wallbox_current_phase_2
      - sensor.amperfied_wallbox_current_phase_3
      - sensor.amperfied_wallbox_power_phase_1
      - sensor.amperfied_wallbox_power_phase_2
      - sensor.amperfied_wallbox_power_phase_3
```

Lowering `recorder.purge_keep_days` (default 10) also bounds total database size, though it
doesn't reduce the write rate itself.

### Robustness

Live-verified (forced disconnects/wrong credentials against the real wallbox, see
`scripts/` history in the repo's development log):
- **Wallbox unreachable when HA starts** (e.g. after a power outage): raises
  `ConfigEntryNotReady`, so HA retries setup automatically with backoff instead of failing
  permanently.
- **Connection lost during normal operation**: automatic reconnect with exponential backoff
  (1s up to 60s), plus entities are marked "unavailable" for the duration instead of silently
  showing stale values, and recover automatically once telemetry resumes.
- **Password changed on the wallbox after setup**: detected on the next reconnect attempt and
  triggers Home Assistant's standard reauth flow (a notification leading to a small "enter new
  password" form) instead of retrying forever with credentials that will never work again.
- **Multiple *independent* wallboxes** (separate devices, separate circuits): supported by
  design (no `single_config_entry` restriction, each gets its own config entry/unique
  ID/entities, and the `get_charge_log` service has a `config_entry_id` field to pick between
  them) -- but only verified by code review, not against two real physical wallboxes
  simultaneously (only one was available for testing).

### Known limitation: untested with a wallbox grid (leader/follower)

**Everything in this repo has only ever been tested against a single, standalone wallbox that
is not electrically/logically grouped with other wallboxes.** PROTOCOL.md's device info shows
the tested unit runs in `"mode": "leader"`, and the frontend JS references
`wallboxgrid/follower/*` topics for multi-wallbox load-balancing setups (several wallboxes on
one circuit, coordinating who gets how much current) -- but no such grid was available to test
against. If your wallbox is part of a grid, be aware that:
- Device-prefix auto-discovery (subscribing to bare `#`) might see multiple prefixes if
  follower topics are bridged onto the same broker; it picks the most frequently seen one, but
  this hasn't been validated against a real grid.
- `loadbalancer/grid/monitor/leader`'s `connectors` array may contain more than one entry in a
  grid (one per physical wallbox); the `surplus_power`/`grid_power`/`house_power` sensors and
  the `evState`/`wbState`/etc. topics all currently assume a single connector/wallbox and would
  likely need rework to correctly represent a multi-wallbox grid.
- If you *do* run a grid setup, proceed cautiously and please report back what you find --
  PROTOCOL.md's "process for filling gaps" section describes how to capture and document new
  findings.

### Debugging

Standard Home Assistant debug logging works out of the box (Settings → Devices & Services →
this integration → "..." → *Enable debug logging*, or via `logger:` in `configuration.yaml`
for `custom_components.amperfied_wallbox`). This traces the connection/login lifecycle,
request/response cycles (topic names only -- payloads containing passwords/tokens are never
logged), reconnects, and charge-session refreshes.

## For developers

Working on the integration itself (project structure, local/full-stack testing, validation
before PRs)? See [DEVELOPMENT.md](DEVELOPMENT.md).

## License

MIT, see [LICENSE](LICENSE).
