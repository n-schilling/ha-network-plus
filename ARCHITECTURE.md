# Architecture

How Network Plus is built, which decisions were taken on purpose, and what is
not verified yet. Written for a reviewer; the README says what the integration
does for its users.

## Scope

One config entry is one UniFi OS console with its UniFi Network application.
The integration reads. The exceptions exist only with the admin opt-in
(separate admin credentials): the switch "Enforce backup uplink" changes
exactly one thing, the WAN type of the preferred uplink; the button "Run
speed test" sends one command to the gateway; the button "Run speed test
over backup uplink" combines the two. It complements the UniFi integration
that ships with Home Assistant and does not touch its entities or devices.

## Data sources

All endpoints are the ones the console's own web interface uses; none is a
published API. Every request goes through `NetworkClient._request` in
`api.py`, so a changed interface fails in one place.

| Source | Used for | How often |
|---|---|---|
| `POST /api/auth/login` | Session cookie; a 401 later logs in again once | On demand |
| `GET …/stat/device` | Runtime objects of all devices: the gateway (uplink status, addresses, speed test progress, result and interface in `speedtest-status`, the result once more in `uplink`, monitors, the WAN ports' `ifname`, `speed`, `full_duplex` and `up`) and the LTE device (data usage, limits, signal, SIM flags `lte_is_sim_pin_required`, `lte_is_sim_pin_verified`, `lte_sim_pin_tries_left`) | Every 60 s |
| `GET …/v2/api/site/<site>/wan/enriched-configuration` | Names and failover priorities of the uplinks | Every 60 s |
| `GET …/v2/api/site/<site>/clients/active?includeTeleport=true` | Remote clients (Teleport, VPN): name, `assoc_time`, `last_seen`, `network_id`, `tx_bytes` (what the console sent: the client's download) and `rx_bytes` (upload) since it connected; `ip` is the tunnel address. No public address of the client | Every 60 s |
| `GET …/v2/api/site/<site>/clients/history?onlyNonBlocked=true&includeTrafficUsage=false&withinHours=0` | Every client the console saw; the remote ones (type other than `WIRED`/`WIRELESS`) with name, `last_seen`, `network_id` and `status`, no bytes. The known remote clients | Every 15 min |
| `GET …/rest/networkconf` | The local networks (`purpose` `corporate` or `guest`, `enabled`): name, `internet_access_enabled` and `lte_lan_enabled` (may use the cellular backup). Only these fields are taken over; the objects of uplinks and VPNs hold secrets (PPPoE passwords, VPN keys). Active clients carry `network_id` for the count per network | Every 60 s |
| `GET …/v2/api/site/<site>/trafficroutes` | Routes with `enabled`, `kill_switch_enabled`, `matching_target` `INTERNET` and `target_devices` of type `NETWORK` or `ALL_CLIENTS` bind those networks to `network_id`, an uplink or a VPN client. 404 on a console without routes: none | Every 60 s |
| `wss://…/wss/s/<site>/events?clients=v2` | `device:sync` messages with the same runtime objects, about once a second | Continuous |
| `GET /proxy/protect/api/linkstations`, `GET /proxy/protect/api/sensors` | UniFi Protect: the SuperLink gateway's `power.battery`, `power.powerSource.activeSource`, `cellular.signalPercent` and `signalRsrp`; of sensors whose `featureFlags.alarmTypes` holds `glassBreak`: `glassBreakTriggeredAt` (ms, empty again once it is acknowledged) and `glassBreakSettings.isEnabled`; of every sensor, for the page only, `mountType`, `isOpened`, `openStatusChangedAt`, `batteryStatus`, `isMotionDetected`, `motionDetectedAt`, `leakDetectedAt`, `tamperingDetectedAt` and `alarmTriggeredAt`. A gateway's object holds the modem's IMEI and SIM card numbers; only these fields are taken over | Every 60 s; every 5 min until it was readable once |
| `sensors` of `type` `UP-AirQuality` in the same list | `airQuality.<reading>.{value,status}`, `airQualitySettings` (`<reading>Settings.{isEnabled,lowThreshold,highThreshold}`, `vapeSensitivitySettings`, `ringLed*`, `nightMode*`), `ledSettings.isEnabled`, `isConnected`, `latestFirmwareVersion`, `fwUpdateState` | Every 60 s |
| `GET /proxy/protect/api/bootstrap` | Only `lastUpdateId`, the start for the updates; the object also holds secrets of the console | Per websocket connection |
| `wss://…/proxy/protect/ws/updates?lastUpdateId=…` | Binary packets of two frames (header `>BBBxI`: type, format, deflated, size): the action (`action`, `modelKey`, `id`) and the changed fields | Continuous, once Protect has a sensor |
| `PATCH /proxy/protect/api/sensors/<id>` | Changed settings of an air quality sensor, with the admin user | On demand, with the controls |
| `POST /proxy/protect/api/linkstations/<id>/backup-test` | "Run Test" of a SuperLink gateway, with the admin user: `passed`, `battery.reason`, `lte.reason`, `lte.networkState`; Protect keeps no time of it | On pressing |
| `POST /proxy/protect/api/sensors/<id>/glass-break/clear` | Acknowledges the glass break of a sensor, as "Clear Event" in Protect; no body. Protect then drops `glassBreakTriggeredAt`; its event log keeps the glass break. The answer may not come within 15 s although Protect took it (seen live) | With the poll, for a sensor whose switch is on (admin user) |
| `GET /proxy/protect/integration/v1/external/arm-profiles` | Protect's official API, with the header `X-API-KEY` and no session: per alarm profile `id`, `title`, `state` (`disarmed`, `arming`, `armed`, `breaching`, `breached`) and `state_set_at` (ISO 8601). Protect 7.4 or later. Fields as in the library of Home Assistant's UniFi Protect integration | With the poll, once the key was given; config flow |
| `POST /proxy/users/api/v2/user/self/keys` `{"name"}` | Creates an API key for the user who is logged in, as Home Assistant's UniFi Protect integration does; `data.full_api_key`, shown this once | Config flow only, when chosen there |
| `GET /proxy/protect/api/events?types=sensorAlarm&start&end` | Protect's event log: `start` (ms), `metadata.sensorId.text`, `metadata.alarmType.text` `glassBreak`. The glass breaks before the start | Once per start, with a glass-break sensor |
| `GET /proxy/protect/api/events?types=arming&types=armed&types=disarmed&start&end` | The same log: `id`, `type`, `start` (ms), `metadata.armProfileId`, `metadata.armProfileName` and `metadata.userName`. Who armed and disarmed the alarm | Every 60 s; the last 90 days at first, then from an hour before the last read |
| `GET …/stat/sysinfo` | The console's time zone (`timezone`), which the days of its reports are in. Falls back to Home Assistant's | Once, with a billing day |
| `POST …/stat/report/{daily,monthly}.ap` `{"attrs": ["lte_rxbytes", "lte_txbytes", "time"], "macs": [...], "start", "end"}` | The LTE bytes per day and per month, for a billing day other than the 1st. Rows carry `ap` (MAC) and `time` (ms, midnight in the console's time zone); bytes are floats. Retention by default: daily 90 days, monthly a year (`data_retention_time_in_hours_for_*` in `stat/sysinfo`) | Hourly and on a new day, with a billing day |
| `POST …/v2/api/site/<site>/system-log/critical` | The unread critical notices: `event`, `status`. Read as a list or under `data` | With the poll, with the switch `clear_outage_notice` on (admin user) |
| `PUT …/v2/api/site/<site>/system-log/critical/mark-all-as-read` | Marks all critical notices as read, as opening the log does; no body, answer 204. There is no call known for a single one | Only if every unread one is `NETWORK_WAN_FAILED_MULTIPLE_TIMES` |
| `GET /api/users/self` | Whether the admin user may change the Network configuration (`permissions["network.management"]` holds `admin`) | Config flow |
| `GET` + `PUT …/rest/networkconf/<id>` | The switch "Enforce backup uplink": read the uplink network, write it back with `wan_type` `disabled` or the previous type. Needs the CSRF token the console hands out at login and with answers | On switching |
| `POST …/cmd/devmgr` `{"mac": <gateway>, "cmd": "speedtest"}` | The button "Run speed test". The console answers at once with `meta.rc`; progress and result arrive in the gateway's runtime object. (`"cmd": "speedtest-status"` returns the same `speedtest-status` block on demand; not needed with the push.) | On pressing |

The LTE data usage is `rx_bytes + tx_bytes` of the LTE device's runtime object.
On the console this was developed against, that sum equals the sum of the
daily values of the console's monthly report to the byte, also across a
reboot of the device, so it is the usage in the current calendar month.
The monthly report's row equals the counter as well, and today's daily row
is rolled up within minutes.

## Data flow

```
websocket ──device:sync──▶ NetworkCoordinator.handle_message ──▶ parse_state ──┐
                                                                               ├─▶ essentials changed? ──▶ async_set_updated_data + events
poll (60 s) ─────────────▶ NetworkCoordinator._async_update_data ──▶ parse_state ──▶ always ──────────────▶ coordinator data + events
```

- `model.py` turns raw objects into frozen dataclasses (`NetworkState`,
  `Uplink`, `Speedtest`, `LteBackup`, `VpnClient`). Only named fields are
  taken over; raw objects never leave the coordinator.
- The events of the event entity are derived from state changes:
  `detect_online_events`, `detect_active_events` and `detect_address_events`
  compare against the last known status, active uplink or address, so a
  change that passes through an unknown state in between (PPPoE reconnect,
  outage, an unmapped status value) still fires.
- A grown transition timestamp while the active uplink stays the preferred
  one is only a candidate for a brief failover: the gateway may report the
  timestamp a push before the switch itself. The candidate is reported once
  `SWITCH_TOLERANCE` (30 s) passed without a switch, and dropped when a
  switch follows.
- **Push gate:** the websocket sends the gateway about once a second with
  latency values that differ nearly every time. A push updates the state only
  when `essentials()` changed: an uplink's online state or address, the active
  uplink, the transition timestamp, the LTE connected/in-use flags, or a
  speed test that started or finished (`running`, `last_run`). All other
  numbers (latency, data usage, remote clients) come from the 60-second
  poll. This keeps failovers and speed test results immediate and the
  recorder quiet.
- `device:sync` carries whole objects and replaces what is known;
  `device:update` carries only the changed fields (seen live: a single key)
  and is merged into the known object.
- The poll's five requests (devices, uplink configuration, active clients,
  networks, traffic routes) run in parallel; the first two must succeed,
  the others keep their last answer or are unknown. A device pushed while the poll
  is in flight keeps its pushed object, which is newer than the poll's
  snapshot; otherwise a snapshot from before a failover would turn it back
  and fire a false `restored`. Devices not pushed meanwhile take the poll's
  object, and the poll decides which LTE devices exist.
- The websocket listener survives anything a push can contain: parsing
  tolerates Infinity, NaN, timestamps beyond any clock and odd field types,
  and an unexpected exception is logged, not fatal. A rejected login is
  retried only after the longest delay (5 min): wrong credentials go through
  the poll's reauth flow and a reload, while a console that is starting up
  rejects logins for a while and then works again.
- The console answers wrong credentials with 403 and an `AUTHENTICATION_FAILED…`
  error code; a 400 or 403 without that code (a console still starting, a
  blocked request) is a network error, not a reason for reauthentication.
- A push that changes the state sets the coordinator's data and notifies the
  listeners directly, so the poll timer stays untouched; `async_set_updated_data`
  would reschedule the poll and a flapping uplink could postpone it for good.
- The reconnect delay resets only after a connection that delivered a
  message; connections the console closes at once back off like failures.
- Uplink names are part of entity names (translation placeholders). When a
  poll finds an uplink renamed in UniFi Network, the entry is reloaded. Only
  names from the uplink configuration count; an uplink missing from one
  incomplete answer falls back to its key, which is no rename.
- Parsing a push costs about 20 µs on a desktop CPU (measured), a few times
  that on a Raspberry Pi; at one push per second that is not worth a cache.
- Concurrent requests that find the session rejected share one new login:
  each request remembers the login generation it was sent with, and a 401
  only marks the session expired if nobody logged in since.
- **Session lifetime:** the console's session token (cookie `TOKEN`, a JWT)
  lives exactly two hours (seen live); afterwards every request answers
  401 and the client logs in again. Every 401 carries a `Set-Cookie` that
  deletes `TOKEN`; a poll's parallel requests come back one by one, and a
  late 401 after the new login deleted the fresh token from a cookie jar, so
  the repeat failed and the poll's entities went unavailable for a minute
  every two hours. The client therefore keeps the token itself and sends it
  as a `Cookie` header; a login carries no token. A rejected
  login asks for the password only after `AUTH_FAILURES_FOR_REAUTH` (3)
  polls in a row: a reauthentication flow needs a person, and the console
  may reject a login once in a while (maintenance). The console's lockout after too many attempts
  (`AUTHENTICATION_FAILED_LIMIT_REACHED`) is a temporary error, not wrong
  credentials.
- The active-client list is fetched whole every minute (the console offers
  no filter for remote clients); on a LAN with a few dozen clients that is a
  few kilobytes.
- A failed poll makes the entities unavailable (`UpdateFailed`); the next
  poll that succeeds brings them back. A server error (`NetworkServerError`,
  HTTP 5xx; seen live: a 502 of the Network application for a minute at
  night) keeps the last state instead: the poll is repeated up to
  `SERVER_ERROR_RETRIES` (5) times, the interval one `SERVER_ERROR_DELAY`
  (1 min) longer each time, then it fails. Only a healthy poll starts the
  repeats: while the poll fails, or without a first state, a server error
  fails at once. Kept polls do not count toward the repair issue. Pushes are ignored while the last poll
  failed: the poll decides whether the console is healthy, so a failing poll
  is not hidden behind push data. A rejected login starts the reauth flow. A
  missing clients endpoint only makes the remote clients unknown.
- **UniFi Protect** is an application of its own and has its own coordinator
  (`ProtectCoordinator`), so its updates every few seconds do not wake the
  uplinks' entities, and a restart of one application leaves the other's alone.
  A failed read is no failed update and never asks for the password: 404 is a
  console without it, 401 or 403 a user without access, 5xx a restart. The last
  answer counts for `PROTECT_MAX_AGE` (3 min), then Protect's entities are
  unavailable: old values must not make an alarm look fine. A console that
  never handed anything out is asked every `PROTECT_RETRY_INTERVAL` (5 min).
- A 401 from Protect costs a new login only if Protect accepted the present
  session before, which has then expired. Otherwise it says something about
  the user's access, and the session UniFi Network accepts stays.
- **Protect's updates** (`protect_updates.py`) are merged into the sensors' raw
  objects field by field. After each connection everything is read once, so
  there is no gap; an update that comes while a read is on its way is merged
  into its answer again. An update never makes a Protect readable that the poll
  could not read. A new air quality sensor or the end of a known one asks for a
  read, as does a new event of the alarm being armed or disarmed. The websocket connects again after 5 s, doubled up to 60 s, after a
  rejected login after 5 min.
- The websocket is reconnected with a delay that doubles per failed attempt
  (5 s to 5 min) and resets as soon as a connection stood, however it ended.

## Entities and devices

- The gateway's device is created in `async_setup_entry` so its registry ID is
  known; every LTE device (keyed by MAC) hangs below it through
  `via_device_id` (`via_device` is deprecated since Home Assistant 2026.10).
  All carry their MAC as connection, like the devices of the built-in UniFi
  integration; since 2026.10 a device belongs to one integration, so they are
  separate devices.
- Uplink entities exist for every uplink the gateway monitors
  (`last_wan_status`), not for every configured WAN port. Uplinks and the LTE
  device that appear later get their entities without a reload
  (`add_dynamic_entities` in `entity.py`).
- A device can be deleted by hand only if it is an LTE device the console no
  longer reports (`async_remove_config_entry_device`): the gateway, a device
  the console reports and anything while the last poll failed or the device
  list is unknown are refused, since "not reported" then does not mean
  gone. Deleting drops its data-limit repair issue and its held counters,
  and every `add_dynamic_entities` forgets its MAC (`forget_device`), so a
  device that comes back gets new entities without a reload.
- Protect's devices carry `protect_<MAC>` as identifier, so deleting one is
  checked against Protect's lists and not the LTE devices.
- `add_protect_entities` compares the entities a state calls for (by unique ID)
  with those added. New ones are added; one of an air quality sensor that is no
  longer called for (safe zone removed, controls off) leaves the registry.
- `follow_protect_devices` keeps name and version of Protect's devices current
  and removes an air quality sensor that two successful reads in a row lack. A
  device of the alarm is never removed by itself: a missing one should be
  noticed.
- An air quality entity writes its state only when its sensor changed.
  `AirReadingSensor` starts a pause with every value it takes and takes the
  newest one when the pause is over; everything else is not held back.
- Writes to Protect go through `ProtectCoordinator.async_change_sensor`: one at
  a time, `PROTECT_WRITE_GAP` apart, and of several waiting values for one
  control only the newest. Hence no `PARALLEL_UPDATES` limit for numbers and
  the select, which would keep the newer values from it.
- **Glass break:** Protect has a time and no state that ends, so the binary
  sensor is on for the setting `glass_break_minutes` (5) from the read that first saw a
  changed time (`notice_breaks`). So neither a gap in reading nor a console
  clock that differs hides or stretches it. The first read of a sensor after a
  start has nothing to compare with; there the time's age decides. While it is
  on, the sensor stays available even if Protect lost the device.
- **Glass break history:** the last `GLASS_BREAKS_KEPT` of each sensor are kept
  in the config entry, since the sensor has only the last one until it is
  acknowledged. `logged_breaks` adds those of Protect's event log at the start;
  times within `SAME_BREAK` are one glass break.
- **State of the alarm** (`arming.py`): `ProtectCoordinator.arm_profiles`, read with
  every poll from Protect's official API, is the one source for the page and for
  acknowledging glass breaks. Without the key or an answer it is unknown, never
  the last one and never guessed from the event log. The log only tells who made
  the last changes; `last_change` names somebody only if the log agrees with the
  profile. A new event that Protect pushes asks for a read. An exit delay that
  ended armed is not listed as a change of its own. The console's own list of
  profiles (`/api/v2/alarms/profiles`) is open to its owner only.
- **The API key** is given or created in the config flow (`async_step_alarm`) and
  nowhere else: only an administrator's choice in that form creates one, once per
  user and flow. It is created as the read-only user; the admin user is a choice of
  its own, offered only after that failed, and its key (`protect_api_key_admin`)
  leaves the entry with the admin features. A rejected key makes the state unknown and is never replaced by itself.
- **Acknowledging glass breaks** (`_clear_breaks`): part of the poll, with an option
  per sensor (`clear_glass_break_<mac>`). The open ones are noted before the
  alarm's state is read, so that state is never older than the glass break. A
  glass break is acknowledged only if every profile has been disarmed since
  before it (`disarmed_since`): disarming after a real alarm must not hide it. The
  state of the sensors is built before, since Protect drops the time. After a
  request that ended without a clear answer, the sensor is read again
  (`CLEAR_CHECK_DELAYS`): without the time, Protect took it. Before each
  further sensor of the same poll the sensors and then the alarm are read again
  (`_look_again`), since a write may take a while. After the
  console refused the admin user it is left for `REFUSED_PAUSE`, as is the
  outage notice.
- **Gateway test:** `ProtectCoordinator.async_test_gateway` serves the button and
  the page. The last result is kept in the config entry, as Protect has none. An
  answer without `passed` is an error, not a failed test.
- **Who in Home Assistant armed it** (`arm_origin.py`): `ArmOrigins` notes the
  contexts of actions by a user and of triggered automations, and every change
  of a profile's `alarm_control_panel` of the UniFi Protect integration. An
  automation's context names its trigger's as parent, so the chain leads back to
  a user or to its first automation. A change in Protect's log gets that origin
  only if the user is the integration's login, the profile and the state are the
  same and the times are within `MAX_APART` (30 s). The origins are kept in the
  config entry, since contexts do not outlast a restart. "Armed" takes over the
  origin of its exit delay. The diagnostics leave them out.
- `ProtectState.listed` holds every sensor for the page; only `devices` get
  devices and entities, the others have them in Home Assistant's integration.
- An uplink entity is unavailable while the gateway stops reporting that
  uplink; "offline" is reported only when the gateway says so.
- Entities are what automations and dashboards need. Details (latency and
  availability per uplink, addresses, link speed) and history (switches,
  speed tests, drills, remote sessions) are on the page, not in sensors: the
  recorder would keep a state per poll for values nobody charts. The LTE
  signal stays a sensor, disabled by default, because its statistics are
  what a "signal got worse" helper needs.
- **Link speed:** what a port (`wan1`, `wan2`, …; the LTE backup has none)
  negotiated is on the page. The expected speed is a setting of the page per
  network group (`expected_speed_wan`, … `_wan4`); the page shows only the
  ports the gateway reports, and a value stored for another port stays. The
  problem sensor "link slower than expected" exists only for ports with an
  expectation and goes with it: saving a changed speed reloads the entry,
  and setup removes sensors without one. A link that is down is unknown
  there, not slow. Speed and duplex are part of
  `essentials()`, so a renegotiated link shows through the websocket.
- **SIM problem:** PIN required but not verified, or no PIN tries left. The
  console's `lte_state` is an attribute, not interpreted: only the healthy
  values were seen live.
- **Speed test result:** `speedtest-status` is the gateway's status block.
  While a test runs it carries `status_summary` 1 and no result (`rundate`
  0, throughputs 0, no interface; the sub-statuses go 0 → 1 → 2); finished,
  it carries 2, `rundate`, the throughputs, `latency` and the interface. The
  `uplink` object (`speedtest_lastrun`, `xput_down`, …) follows about 40 s
  later (seen live). A finished status block that is at least as new as the
  uplink object is therefore the result; otherwise the uplink object is, so
  the last result stays visible while a test runs.
- **Speed test uplink:** the status block names the interface the test ran
  over (`interface_name`, also `source_interface` as `if!<name>`), but only
  for a while: live it was there right after the test and hours later, and
  empty in between. A WAN port's `ifname` (`wan1.ifname` and so on) maps it
  to that port's uplink; any other interface is the uplink without a port,
  the LTE backup, which routes over a tunnel (`gre1` live). The coordinator
  notes the uplink when it first sees a run time (`_place_speedtest`): from
  the interface if named, else the uplink that carries the traffic at that
  moment, which the backup recipe keeps active until the result arrived. It
  is kept in the entry's data (`speedtest_uplink`), so a restart does not
  reassign a result to whatever uplink is active then; an interface the
  gateway names later wins, so values measured over the backup do not pass
  for the main line's.
- **Speed tests and drills in the activity:** a result that arrives while
  the integration watches (not the one found at setup or after a restart)
  fires the bus event `network_plus_speedtest` with the numbers and the
  uplink; a completed drill fires `network_plus_drill`. `logbook.py`
  describes both; the result is in the entry's *name*, because the activity
  details render only the name of a cause, not its message.

## The page

- `frontend.py` serves `frontend/` under `/network_plus` once per run and
  registers the panel `network-plus` (`panel_custom`, `require_admin`,
  module URL with a hash of the file, so every changed page is fetched anew).
  It stays through a reload, so an open page is not thrown out while the
  entry reloads, and goes in `async_remove_entry` with the last console.
- Five WebSocket commands, admin only (addresses, remote client names and
  writes): `network_plus/overview`, the consoles, and for the one asked for
  (else the first) the state now and the history; `network_plus/about`, the
  integration's version from `manifest.json` for the version line, apart
  from the overview so the line stays when the overview fails;
  `network_plus/settings` and `network_plus/save_settings`, the settings of
  the area Settings with their defaults and limits; and
  `network_plus/start_backup_speedtest`, the speed test over the backup as
  its button starts it. The page asks every
  30 s while it is open and visible; a push channel would add code for a page
  that shows minutes-old history. Only the answer to the latest request
  counts, so a console chosen while a request runs is not switched back.
- `history.py` keeps one `Store` per console
  (`network_plus.history.<entry_id>`): the coordinator's events (failover,
  restored, brief failover, uplink down/up, public IP changed with the old
  and the new address, status stuck, uplink unstable/stable, internet
  lost/restored), speed tests and drills from their bus events (deduplicated by
  run or start time), and remote sessions from the client list on every
  coordinator update (a client that appears opens a session, one that leaves
  closes it; an unknown list changes nothing). Sessions are told apart by a
  hash of the console's client ID (by name if there is none), stored with
  the session but not handed to the page. The store has a version (1.2);
  a store of before keys were kept (1.1) is migrated when it is loaded:
  ended sessions stay, open ones without a key go. A store without the
  activity log loads with an empty one. Saved 10 s after a change and
  on unload; entries older than the setting *Keep history* (365 days) go,
  drills and open sessions stay.
- `actions.py` is the activity log: every write to the console runs inside
  `ActionLog.write`, which keeps the action, its target, who it was for, how it
  ended and the console's error in the history. The origin is resolved from the
  context of the action by `ArmOrigins`, as for the alarm; `automatic` is
  Network Plus itself. A timeout or a lost answer is `unknown`, not `failed`:
  the console may have taken the write. Refusals before a request are no writes
  and are not kept. Automatic writes with the same outcome are one line per
  local day with a count; at most 1,000 lines. The history is therefore loaded
  before the first refresh, which may already write. The setup has no history
  yet: a key it creates is noted in `hass.data` by the console's MAC and taken
  over when the entry loads (lost if Home Assistant restarts before that).
- The page is plain JavaScript without a build step, one file, built as
  STANDARD.md §7 of the repository template describes it, from Home
  Assistant's own elements, which the frontend has loaded already; colours
  come from the theme. The frame is `hass-tabs-subpage` with five areas (as
  many as the bar at the bottom holds) as its tabs (in the header on a wide
  screen, at the bottom on a narrow one): Uplinks
  (`/network-plus/uplinks/status`, `/uplinks/history`, `/uplinks/addresses`),
  Tests (`/tests/speedtests`, `/tests/drills`, `/tests/backuptest`), Remote
  (`/remote/now`, `/remote/sessions`, `/remote/devices`), Protect
  (`/protect/overview`, `/protect/superlink`, `/protect/sensors`) and Settings (`/settings/lines`, `/settings/backup`,
  `/settings/protect`, `/settings/keep`, `/settings/log`); the pages of an area are an `ha-tab-group` below the
  header. Protect's overview has the alarm beside the devices, of the sensors
  only those that need a look, and the last changes below; SuperLink a card per gateway, Sensors one table for all sensors, each
  with a page of its own (`/protect/sensors/<id>`), as a drill has; values of a device Protect does not
  reach are left out, as its entities are unavailable, except a glass break
  that just came in. The addresses of before
  go to their new place by `history.replaceState` (`/events`, `/speedtests`,
  `/drills`; `/uplinks` and `/remote` are areas and open their first page).
  The chosen console is in the address (`?console=<entry_id>`), chosen with
  `ha-select`, and stays when another area is opened; a change of the query
  alone (back, a link) is read on `location-changed` and `popstate`, since
  Home Assistant passes a new route only when the path changes. A console the
  address names that is not there reads as one error line, not another console
  in its place. The header ends with the stamp, refresh (the same WebSocket
  request again, no page reload) and the button to Home Assistant's page of
  the integration (in-app navigation). Explanations sit behind an (i)
  (`ha-icon-button` with `ha-tooltip`), states and errors are one line
  (`ha-alert`), numbers follow the number format of the user's profile, states
  shown by colour also have a word (badges, the kinds in the history, the LTE
  bar, the chart). The version line sits at the bottom of the first page of
  Settings (`/settings/lines`), also when the overview could not be read. The
  page holds no version of its own.

## The admin opt-in, the switch "Enforce backup uplink" and the speed test buttons

- Admin features are an explicit choice at setup: a checkbox, and only then
  a second dialog for separate admin credentials. The read-only user stays
  what it is; the admin user gets its own client and session and is used
  for nothing but the writes. Without the opt-in neither the switch nor the
  buttons exist, and entities from an earlier opt-in are removed from the
  registry at setup. All writes share one path in the coordinator
  (`_admin_write`) that turns a rejected login, missing rights (also raising
  the repair issue) and other errors of the console into translated errors.
- The mechanics of enforcing the backup live in the coordinator
  (`async_enforce_backup`, `async_release_backup`, the auto-off timer, the
  guards), shared by the switch and the backup speed test; the switch is a
  thin entity over them. A switch-back the console refuses leaves the timer
  armed, so the uplink still comes back later.
- Order of enforcing: the type to restore, the start, the drill and the
  timer are in place before the write. `set_wan_type` tells a refused write
  (403, rejected login, `meta.rc` not "ok", the console kept another type)
  from one of unknown outcome (timeout, network or server error on the PUT,
  or on the read after it: `NetworkWriteUnknownError`). A refused write
  takes everything back; an unknown one leaves it, and the next poll or the
  timer finds out. The switch-back writes the remembered type whenever a
  start is remembered, whatever the last known state says, because after a
  write of unknown outcome that state may be old. Without a start nothing is
  written: an uplink switched off in the console is refused (its connection
  type is known only there; a guessed DHCP would cut a PPPoE line), and
  switching on refuses an uplink that is off already for the same reason.
- A poll that shows the preferred uplink on, while no write and no backup
  measurement is going on, forgets the remembered start: someone switched it
  on in the console, or the console never took the write. A later restart
  therefore never switches the uplink on against what was set in the console.
- Reconfigure refuses to withdraw the admin opt-in while a start is
  remembered: without the admin user nothing could switch the uplink on again.
- Only administrators of Home Assistant may use the switch and the buttons
  (`async_require_admin` on the entity, from the service call's context);
  calls without a user (automations, scripts) pass. Home Assistant's entity
  permissions alone would let every user control them, and they write with
  the console's admin credentials.
- The switch's state is read, not assumed: on means the preferred uplink's
  `wan_type` is `disabled` in the console's configuration. Switching on
  remembers the previous type and the start in the entry's data, so a
  restart neither forgets what to restore nor when.
- Guards: it refuses while the backup already carries the traffic and from a
  configurable share of the LTE data plan on (`guard_percent`: also while the
  console's data limit is off, by the plan size the console still reports); it switches back by itself
  after a configurable time (default 15 min), also after a restart, and
  retries a failed switch-back every minute. Live, a provoked failover ran
  about 60 MB per minute over LTE.
- Verified live: setting `wan_type` to `disabled` fails the gateway over
  within about 15 s and the integration reports `failover`; restoring the
  previous type brings it back as fast and reports `restored`. The port's
  link stays up during that, unlike with a pulled cable.
- **Drill protocol:** the switch tells the coordinator when it switched the
  uplink off (`start_drill`) and when it switches it on again (`end_drill`,
  before the write, undone if the write fails). The coordinator advances the
  drill from the `failover` and `restored` events it detects anyway
  (`drill_progress` in `model.py`): the first failover marks the switch to
  the backup, the return completes the drill with the LTE usage of that
  moment. Times are Home Assistant's clock, so drills compare. A return
  before the switch-back (someone switched the uplink on in the console)
  completes the drill without a restore time. The drill is stored in the
  entry's data, so a restart in the middle of one does not lose it; the
  entry's data is otherwise the switch's own store already.
- **Speed test:** the button sends the device manager command the console's
  own interface uses. The test runs over the uplink that carries the traffic;
  the console offers no way to pick one. The button refuses while
  `speedtest-status.status_summary` says a test is in progress. Verified
  live over the cable: the command is accepted with `meta.rc` "ok", the
  status block shows the run within a few seconds, and the result with the
  interface about 15 s after the start.
- **Speed test over the backup uplink:** a capability of the gateway that
  the console does not offer as one command, so the integration composes
  it (`async_start_backup_speedtest`): the guards of the switch and of the
  test are checked at the press, then a background task of the entry
  enforces the backup, waits for `backup_active` (`FAILOVER_TIMEOUT`, 90 s;
  live about 15 s), starts the test, waits for a new run time
  (`RESULT_TIMEOUT`, 3 min; live well under one), and releases the backup
  in a `finally`, so the uplink comes back whatever happened. Waiting uses
  the coordinator's own listeners (`_async_wait`), not Home Assistant's
  state machine. A timeout or a refused command is a warning in the log; the
  drill protocol and the speed test event report what did happen. The
  policy, when to measure and whom to tell, stays in automations. On an
  unload (reload, a changed setting, stop) `async_unload_entry` cancels the task and
  waits for it before Home Assistant detaches the sessions, so its `finally`
  switches the uplink on over the admin session that still stands. If that
  fails, the auto-off timer, re-armed from the entry's data at the next
  setup, does it. The task starts eagerly; a refusal before the first request
  ends it before it is stored, so it is kept only while it runs.

## Discovery

- The manifest's `ssdp` matchers are the ones Home Assistant's own
  `unifi_discovery` uses for the Dream Machines (manufacturer "Ubiquiti
  Networks", model description "UniFi Dream Machine", "… Pro", "… SE",
  "… Pro Max"). `unifi_discovery` itself hands its finds only to the core
  integrations it names, so a custom integration cannot join it. DHCP is not
  used: Ubiquiti's MAC prefixes would offer every access point and switch.
- A Dream Machine announces its MAC as UPnP serial number; `format_mac` of it
  is the unique ID the config flow sets from the gateway's MAC, so an entry
  or an ignored find is not offered again. The flow then shows the usual
  form with the announced address filled in.
- Anyone in the network can announce a console's MAC. An entry set up at an
  IP address therefore takes a new announced address only if it checks the
  certificate (trusted chain or pinned) and a login at the new address,
  with that check, finds the same gateway (`_async_moved_to`). The check
  runs in the TLS handshake, before any password is sent; without a
  certificate check nothing is sent and nothing changes. A host name stays.

## Repair issues

Four conditions need a person and get an issue in Settings → Repairs, none
fixable from Home Assistant. Issue IDs end with the entry ID, so two consoles
do not share them, and `async_remove_entry` drops them with the entry.

- **Console not reachable:** after failed polls for the minutes of the
  setting *Console unreachable after* (default 15, one poll a minute),
  deleted with the next successful one. Fewer failures are
  normal (a reboot of the console) and only make the entities unavailable.
- **LTE data limit turned off:** per LTE device, from the poll; the console
  keeps the old limit value, so the sensors do not use it; only the guard of
  "Enforce backup uplink" still goes by it, rather than by nothing.
- **Admin user cannot write:** checked once per setup with
  `can_manage_network()` (lacking role, or login rejected), and raised at
  once when a write of the switch or a button comes back with 403. A console
  that does not answer the check leaves the issue as it is.
- **Status of an uplink stuck:** the console reports its cellular backup
  offline although it works: the gateway routed over it for
  `STALE_CARRIED_DELAY` (2 min), or its device looked working for the
  setting *Status stuck after* (default 30 min). Deleted once the console
  reports the uplink online again or the evidence is gone.

## Decisions taken on purpose

- **Own client, not `aiounifi`.** The built-in UniFi integration pins
  `aiounifi`; a second requirement on it could conflict, and this integration
  needs only a login, a handful of requests and the websocket.
- **Own aiohttp session** via `async_create_clientsession` with
  `DummyCookieJar()`: the client sends the session token itself (see
  above), so the session keeps no cookies; that also works for consoles
  addressed by IP, which the default jar would reject. Home Assistant
  detaches a session created during entry setup when the entry unloads, also
  after a failed setup; the entry registers the detach as well so it is
  visible, and the config flow detaches its own after each check.
- **Certificate: checked by default, pinning optional.** The option
  *Verify the certificate* (on by default) decides with the system's trusted
  certificates; a console with a publicly trusted certificate (Let's Encrypt
  for its host name, renewed every 90 days) is verified like any web server.
  Pinning is an opt-in for a console's self-made certificate: the config
  flow reads the SHA-256 fingerprint by connecting with a fingerprint that
  cannot match (aiohttp's `ServerFingerprintMismatch` carries the real one;
  nothing is sent), an administrator enters it, compared with the console,
  and every request, the login and the websocket then go with
  `ssl=Fingerprint(...)`. A pinned certificate that changes is a
  `NetworkCertificateError` with the new fingerprint: the poll raises
  `ConfigEntryAuthFailed` at once and logs it; the reauth flow asks for the
  certificate first and for the password only if the login then fails. A
  certificate the check rejects without a pin is a connection error. Pinning
  is never set up by itself, also not on an update: a renewed public
  certificate would then break the entry. Off without a pin takes any
  certificate; the option text says what that means.
- **No thresholds in code.** "Internet latency" is one series across
  failovers; a threshold helper or an automation decides what is slow. The
  integration sends no notifications.
- **No service actions.** The two writes are entities (the switch, the
  button), so they appear on the gateway's device, carry its availability and
  work with the usual tiles and automations. The command takes no uplink: a
  test over a chosen one is not offered (see "Not verified yet").
- **Events are derived from state**, not read from the console's event log:
  the log is polled, states arrive by push. Event types the log knows and the
  state does not (packet loss, "failed multiple times") are therefore not
  offered yet.
- **Addresses** are the uplink port's addresses: what the provider assigned,
  or a private address behind another router (double NAT); only link-local,
  unspecified, loopback and multicast are left out. They live in the
  `public_ip_changed` event of the entity "Internet", whose `address` and
  `previous` are unrecorded attributes: automations get them, the recorder
  and logbook do not. The page's history keeps the old and the new address
  in its own store, for administrators (troubleshooting); diagnostics never
  show them. An address that appears or vanishes is no change event.
- **Brief failover tolerance:** a transition timestamp within 30 s of a seen
  switch belongs to that switch. This compares the console's clock with Home
  Assistant's; both are expected to run on NTP.
- **Active uplink fallback:** without `uplink.comment` the first uplink in
  failover order that is online counts, but an uplink of unknown status before
  it leaves the active uplink unknown rather than reporting a false failover.
- **LTE usage** is the console's monthly counter, reported with state class
  `total_increasing`: the statistics take the console's monthly drop as the
  reset, whatever its time zone. The console sometimes sends the LTE device's
  object several times within a second, one of them with counters a few
  kilobytes behind the one before (seen on failovers). Within a calendar
  month (billing period for the period's value) a drop of at most 1 % of the
  value, at least 1 MiB, therefore keeps the last value (`model.hold_lte_counters`);
  a larger drop or a new month is taken as the console reports it.
- **Billing day** (setting, 1 to 28; 1 is the calendar month the console
  counts itself): the period's usage is the console's
  counter minus the reported days of the month before the billing day, or,
  before the billing day, the counter plus the previous month's total minus
  its days before the billing day (`model.period_usage`). Only closed days
  come from the reports, today from the counter. Subtracting the days that do
  not count, instead of adding the ones that do, makes a missing day count as
  used: a warning comes early, never late. Without the previous month's total
  its reported days since the billing day are added instead. Within the first
  hour of the 1st a counter that is still at least last month's total has not
  been reset yet and is not added twice. The sensor then has state class
  `total` with the period's start (midnight in the console's time zone) as
  `last_reset`; a value that drops a little within the period keeps its last
  value, as above. Reports of an earlier day give
  unknown, not a guess. The console's own limits still reset on the 1st, so
  the switch refuses by the higher of the two shares. The share of the data plan is
  unknown while the limit is turned off in UniFi Network, even if the console
  keeps the old limit value.
- **Usage from another entity** (`external.py`, settings `lte_usage_entity`
  or `lte_remaining_entity`, `lte_total_entity`, `lte_external_max_hours`;
  with the remaining data the usage is size minus remaining, and the save
  refuses it without the size or beside the usage): read from Home Assistant's
  state machine on every build of the state, after the console's counters are
  held (the provider's value may step back on purpose), and rebuilt on each
  state change of the entities. Freshness goes by `last_reported`, so a
  source that writes the same value again stays valid; a value reported
  before the current billing period's start is the last period's and does
  not count. With more than one LTE device the value is not taken: one
  figure for a plan cannot be split. The switch's guard takes the maximum of
  the entity's share and the console's shares, since the provider lags; the
  stuck-status evidence keeps the console's counter, which is what the
  console's own data limit acts on. With an entity set the usage sensor is
  `total` with `last_reset`, so a switch of source is a change of the value,
  not a reset of the statistics.
- **Forecast** (`read_forecast`, settings `lte_forecast_entity`,
  `lte_min_remaining_mb`): a binary sensor, on while the plan will not last.
  Read at the guard and into the state like the usage (same freshness by
  `last_reported`, no billing-period check: a forecast is about now). While
  usable it replaces the plan's share in the guard; the console's own shares
  (`console_guard_percent`) still count, since the console cuts the backup
  off at its own limit, and the data left (`plan_remaining`) must reach the
  minimum, since the forecast does not know the test's own cost.
- **Diagnostics** hold no address, user, password, MAC, uplink or client name
  and no times; tests assert it. The LTE runtime object contains the SIM PIN,
  APN credentials, IMEI and ICCID, which is why only named fields are parsed.
- **Fixtures use placeholder data only** (192.0.2.x, 198.51.100.x, 2001:db8::,
  02:… MACs, neutral model names).

## Verified against a provoked outage

The WAN cable of the development console was pulled for about three minutes
while the websocket was recorded. Observed:

- `last_wan_status` goes `online` → `offline` → `online`; the monitors of the
  down uplink keep `availability: 0` each, the summary values disappear.
- `uplink.comment` names `WAN_LTE_FAILOVER` while the gateway routes over
  LTE (interface `gre1`), and `WAN` again afterwards. `uplink.latency` does
  not describe the LTE path then (32 ms next to 156 ms from the monitor), so
  the monitor's value of the active uplink is used and `uplink.latency` is
  only a fallback.
- The LTE device's `lte_failover` flips to `true` with the failover and back
  to `false` about 100 s after the return; it is not exposed as an entity.
- `last_wan_interfaces.<group>.alive` lags and even flips while the port
  comes back; it is not used. Its address stays during the outage, which is
  what change detection across an outage needs. The port's own IPv4 and
  global IPv6 vanish while down and return unchanged, so no address event.
- The state over the websocket showed the failover about 25 s after the
  console logged it, and the return at the same second.
- The console's event log entries also arrive over the websocket as
  `events` messages (for example the WAN interface transitions); a later
  version could use them for event types the state does not carry.

## Not verified yet

- Whether a local API key would work instead of a user; developed and tested
  with user name and password.
- What `speedtest-status` shows for a failed test; live, 1 (running) and 2
  (finished) were seen. The gateway also carries a list
  `speedtest-pending-interfaces` (empty live), which hints at tests per
  interface in a later console version.
- The SIM flags in a fault: live, only a healthy SIM was seen (PIN required
  and verified, three tries left). What the console reports with a wrong PIN
  or a missing SIM, and which `lte_state` values exist, is unknown.
- The metadata of a glass break in Protect's event log: the event was seen, its
  `metadata` is taken from the library Home Assistant uses.
- What Protect's event log says when the alarm is triggered, and whether
  Protect pushes the events of arming; the poll finds them within a minute.
- A failed test of a SuperLink gateway: its reasons, and the value of
  `activeSource` on battery power (`battery` is assumed).
- The fields of door, window, leak and motion sensors, taken from that library.
- What `failover.backup.checks.hasInternet` of a SuperLink gateway stands for,
  and whether it is checked while the modem is idle; hence it is not read.
- What Protect answers a user without access to it, or an admin user without
  write access to its sensors (403 is expected).
- The integration's own connection to Protect's updates.
- The port fields on consoles other than the development one; there, the
  2.5G WAN port reported `speed` 2500, `full_duplex` true, `max_speed` 10000.
- Clients of VPN servers (WireGuard, OpenVPN, L2TP): only Teleport was
  available for a live check; types other than `WIRED`/`WIRELESS` are counted.
- Discovery against a real console: from the development machine no SSDP
  answer came, so the announcement fields (serial number as MAC, model
  description) are taken from Home Assistant's own matchers and its earlier
  UniFi discovery, not seen live.

## Tests

`tests/conftest.py` simulates the console (`FakeConsole`) and provides the
runtime objects (`gateway()`, `lte_device()`, `teleport_client()`). The tests
cover the client against a fake aiohttp session, the model, the config flow,
the entities with websocket pushes and polls, the switch, the button, the
repair issues and the diagnostics; `tests/test_certificate.py` checks the
pinning against a real TLS server on 127.0.0.1, `tests/test_discovery.py` the
SSDP discovery, `tests/test_images.py` the pictures and brand icons and
`tests/test_quality_scale.py` `quality_scale.yaml`. The page checks
(`scripts/panel/check_panel.py`) run Home Assistant with two made-up consoles
(`scripts/panel/fake_console.py`, HTTPS with their own certificates) and a
browser; they are run by hand, not in CI. CI runs ruff, the changelog,
translation and link checks, mypy in strict mode, hassfest, the HACS check
and pytest with a coverage floor of 100 %; `scripts/check.sh` runs the same
locally, plus the page checks when their environment exists.
