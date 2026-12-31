# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions follow [Semantic Versioning](https://semver.org/).

## [1.0.0b13] - 2026-12-31

Pre-release, offered only with pre-releases switched on for Network Plus in the Marketplace.

### Fixed

- With several glass-break sensors, the sensors and the state of the alarm are read again before each further glass break is acknowledged. While UniFi Protect took its time with the first one, the alarm could be armed and a new glass break come in unnoticed.

## [1.0.0b12] - 2026-12-31

Pre-release, offered only with pre-releases switched on for Network Plus in the Marketplace.

### Fixed

- Glass breaks acknowledged automatically showed as "Unclear" in the activity log, with a warning in the log of Home Assistant, when UniFi Protect acknowledged them but did not answer the request in time. Network Plus now looks at the sensor afterwards.
- A glass break that comes in while the one before is being acknowledged is no longer dropped with it.

## [1.0.0b11] - 2026-12-30

Pre-release, offered only with pre-releases switched on for Network Plus in the Marketplace.

### Changed

- The automation the page offers for the test of the alarm gateway, and the examples in the README, clear their notifications once the reason is over.

### Fixed

- Repair issues whose reason ended while Network Plus was reloaded stayed until the next restart of Home Assistant: the console not reachable, the LTE limit, a line without a recent test. They now go with the next fetch.
- The repair issue about missing admin rights goes once a change or a speed test works again, and when the admin features are turned off.

## [1.0.0b10] - 2026-12-29

Pre-release, offered only with pre-releases switched on for Network Plus in the Marketplace.

### Added

- **Settings › Activity log**: everything Network Plus changed or started on the console, with what triggered it (a person, an automation, Network Plus by itself, the setup) and how it ended, including failures and requests the console did not answer. Repeats of the same automatic action are one line per day. It starts with this version and is kept as long as the history.

## [1.0.0b9] - 2026-12-27

Pre-release, offered only with pre-releases switched on for Network Plus in the Marketplace.

### Added

- **Mark "Multiple Internet Disconnections" as read**, a switch under Settings › Lines, off by default: the notice on the dashboard of UniFi Network goes within about a minute; its entry stays in the log there. While another critical notice is unread, nothing is marked, since UniFi Network can only mark all at once. Needs the admin features.
- The page shows a triggered alarm of UniFi Protect.

### Changed

- The state of the alarm on the page comes from UniFi Protect's official API (7.4 or later), as it does for acknowledging glass breaks, no longer from the event log. It needs the API key; without one the page says so and still lists the last changes.
- Setup and Reconfigure ask for that key in a step of its own, also without the admin features: enter your own, let Network Plus create one once, or go on without. No key is created without that choice.
- After the console refused the admin user, glass breaks and the outage notice are left alone for an hour instead of being tried every minute.
- Uplinks › Status has one card per uplink: the LTE device and the uplink it carries are one, with latency, availability and outages in the same rows as the cable's, then the signal and the SIM card's plan. Port, connection type and addresses (these are under Addresses), model, RSSI beside RSRP, the console's own count, and the source while the entity set for the usage counts are gone; "Plan lasts" has no colour.

### Fixed

- The hints under Settings that name a missing requirement stood at the edge of their card.

## [1.0.0b8] - 2026-12-26

Pre-release, offered only with pre-releases switched on for Network Plus in the Marketplace.

### Fixed

- Reconfigure keeps a stored API key of UniFi Protect only for the same address and the same certificate settings; otherwise it has to be entered again, like the passwords. Before, a changed address would have received the stored key.

## [1.0.0b7] - 2026-12-26

Pre-release, offered only with pre-releases switched on for Network Plus in the Marketplace.

### Added

- **Acknowledge glass breaks automatically while disarmed**, a switch per glass-break sensor under Settings › Protect, off by default: a glass break that came in while UniFi Protect's alarm was disarmed is acknowledged there within about a minute, so dishes no longer leave "Glass Break Detected" behind. One from while the alarm was armed or arming stays open, as does every one while the alarm's state cannot be read. Needs the admin features and, in the same step of Reconfigure, an API key of UniFi Protect (7.4 or later), which tells the state of the alarm.

### Fixed

- A glass break acknowledged in Protect could show as a new one after a restart, if the time in Protect's event log differed slightly from the sensor's.

## [1.0.0b6] - 2026-12-24

Pre-release, offered only with pre-releases switched on for Network Plus in the Marketplace.

### Changed

- A sensor's page shows its state large at the top; an air quality sensor names the readings outside their safe zone, with value and limit.

## [1.0.0b5] - 2026-12-24

Pre-release, offered only with pre-releases switched on for Network Plus in the Marketplace.

### Changed

- **A calmer page.** States are flat and in their own colour everywhere, without the border or shadow of a card.
- Protect › Overview shows the alarm and the devices side by side and the last changes below; a device's row opens its page.
- The test of the SuperLink gateway is a plain button at the foot of its card, and the automation to copy opens over the page.

## [1.0.0b4] - 2026-12-24

Pre-release, offered only with pre-releases switched on for Network Plus in the Marketplace.

### Added

- **The state of UniFi Protect's alarm on the page:** whether it is armed, with which profile, since when and by whom, and the last five changes. It comes from Protect's event log. If Home Assistant did it, the person or the automation behind it shows instead of the user it logs in to Protect with.
- **How long a glass break shows is a setting:** 1 to 1440 minutes, five by default.

### Changed

- The settings page "Air quality" is now "Protect" (`/settings/protect`) and also has the time a glass break shows.
- **Protect has three pages:** Overview with the alarm and the devices that need a look, SuperLink with the gateway and its test, and Sensors. A sensor's own page moved from `/protect/overview/<id>` to `/protect/sensors/<id>`.

## [1.0.0b3] - 2026-12-24

Pre-release, offered only with pre-releases switched on for Network Plus in the Marketplace.

### Added

- **Test of the SuperLink gateway.** With the admin features the button "Run test" tests its battery and modem, as "Run Test" in UniFi Protect does. "Test result" tells how the last one ended, with Protect's reasons as attributes, and "Last test" when it was. The page has the button, the result and an automation to copy that tests every seven days and reports only a failure.
- **The last glass breaks.** The page shows the last three in the list and the last 20 on the sensor's own page, also after they were acknowledged in UniFi Protect. Those Protect logged in the 90 days before are taken over at the start.
- **Every sensor of UniFi Protect is on the page**, also those whose entities come from Home Assistant's own integration. A row opens the sensor's details.

### Changed

- The air quality sensors are in the list of sensors; their readings are on the sensor's own page instead of a card each.
- The attribute `last_break` of "Glass break" stays after the glass break was acknowledged in UniFi Protect.

### Fixed

- A full battery of the SuperLink gateway no longer shows as charging.

## [1.0.0b2] - 2026-12-23

Pre-release, offered only with pre-releases switched on for Network Plus in the Marketplace.

### Changed

- The units of the air quality sensors come from Home Assistant's current constants; the old ones logged a deprecation warning.

### Removed

- "Internet over LTE" of the SuperLink gateway, on the page, in the diagnostics and as attribute `internet` of "LTE signal". What Protect's value stands for is not known, so a "no" could be wrong.

## [1.0.0b1] - 2026-12-23

Pre-release, offered only with pre-releases switched on for Network Plus in the Marketplace.

### Added

- **Alarm gateway and glass-break sensors.** On a console with UniFi Protect, a SuperLink gateway gets the sensors "Battery" (with charging and power source) and "LTE signal", and a SuperLink glass-break sensor the binary sensor "Glass break", on for five minutes after a glass break came in. The user needs read access to UniFi Protect; without it, or without Protect, nothing changes.
- **The page has an area "Protect".** It shows the SuperLink gateway (reachable, battery, power source, LTE signal, internet over LTE, firmware) and below it the glass-break sensors with their connection, state and last glass break.
- **Air quality sensors.** The UP-AirQuality sensors of UniFi Protect get a sensor per reading with Protect's rating, "Vape detected", a binary sensor per safe zone, and their firmware. Changes are pushed; a reading takes a new value at most once a minute (*Settings › Air quality*). With the admin features their LEDs, night mode, vape sensitivity, events and thresholds can be controlled, switched on in the same place.
- **"Protect connection"** on the gateway tells whether UniFi Protect answers.

## [0.23.0] - 2026-12-21

### Added

- **Discovery.** Home Assistant finds a Dream Machine (Dream Machine, Pro, SE, Pro Max) in the network by itself and offers it under **Settings › Devices & services** as *Discovered*; adding it opens the usual form with the address filled in. A console already set up is not offered again. If it was set up at an IP address and announces a new one, the entry takes the new address only after the console there passed the entry's certificate check (trusted or pinned) and showed the same gateway; without a certificate check the passwords never go to an announced address, and a host name stays as it is.

- **Delete an LTE device that is gone.** An LTE device the console no longer reports can be deleted on its device page; the gateway and every device the console reports cannot, nor anything while the console could not be read. Its repair issue goes with it, and if the console reports it again it comes back with new entities.

### Fixed

- `quality_scale.yaml` is valid YAML again and names every rule up to Platinum; a test checks it.

## [0.22.1] - 2026-12-19

### Changed

- The LTE card shows the forecast as "Plan lasts: Yes / No" and the source as "External sensor" with the time of its last report (or "UniFi console" and why the sensor does not count), each without entity IDs; which entities are set shows under Settings.

## [0.22.0] - 2026-12-19

### Added

- **Switch-over by forecast.** Under **Settings › Backup & LTE** a binary sensor can be picked that is on while the data plan will not last until the period's end, for example from the provider's integration. While it reports, "Enforce backup uplink" and the speed test over the backup go by it instead of the share of the plan, and need at least the data set in *At least left* (default 1000 MB); the console's own data limit still counts by share. Unknown, unavailable or older than *Valid for*: the share counts as before. The page shows the forecast below the data used.

## [0.21.0] - 2026-12-18

### Added

- **LTE usage from another source.** Under **Settings › Backup & LTE** a sensor can be picked that reports the data plan's usage, for example read from the provider, and optionally one with the plan's size; or, instead of the usage, one with the data remaining beside one with the size (usage = size − remaining). The provider counts every device on the plan and data passes, the console only its own traffic. Any data size unit is converted. The value counts while it is a number, was reported within the hours set (*Valid for*, default 25) and in the current billing period; otherwise the console's counter counts as before. "LTE data this month", "LTE data used" and "LTE data limit" follow it and carry the attribute `source` (`external` or `unifi`); "LTE data this month" also `console_bytes`, `external_reported_at` and `external_problem`, and then has state class `total` with the period's start as `last_reset`. The page shows the source below the data used.

### Changed

- "Enforce backup uplink" refuses by the highest share of the data plan: the other entity's, if set, and the console's for the billing period and the calendar month.

## [0.20.2] - 2026-12-15

### Fixed

- **LTE data this month**: the sensor no longer steps back by a few kilobytes, and Home Assistant's warning "has state class total_increasing, but its state is not strictly increasing" is gone. On a failover the console sometimes sends the LTE device several times within a second, one of them with counters slightly behind; a drop of at most 1 % (at least 1 MiB) within the month keeps the last value. The console's monthly reset is taken as before. The same holds for the billing period's value with a billing day other than the 1st.

## [0.20.1] - 2026-12-13

### Changed

- **Tests › Drills**: a drill's steps no longer carry an "All drills" button; the tab **Drills** leads back to the list.

### Fixed

- **Tests › Backup test**: the line "No test since Home Assistant started" is indented like the text of every other card.

## [0.20.0] - 2026-12-13

### Added

- **Tests › Backup test**: the page starts the speed test over the backup uplink (after a question, with the admin opt-in) and shows every step while it runs: the switch to the backup, the speed test, the switch back and the gateway back on the preferred uplink, each with its time, then the result with download, upload, ping, LTE data and duration. A step that does not happen in time is named. The page reads the console every 2 seconds while the test runs. New WebSocket command `network_plus/start_backup_speedtest`; the overview carries the test as `backup_test`.
- **Every drill keeps its steps**: the switch to the backup, the speed test if it was one, the switch back and the return, with their times and the result, in the drill itself: the event `drill_completed` and the bus event `network_plus_drill` carry `on_backup_at`, `switched_back_at`, `back_at` and, for a speed test over the backup, `speedtest`, `result_at`, `download`, `upload`, `ping` and `error`. A tap on a drill under **Tests › Drills** opens them; drills from before show their durations only.

### Changed

- The speed test over the backup uplink now ends once the gateway routes over the preferred uplink again (at most five minutes after the switch-back), not right after the switch-back; the button's attribute `in_progress` stays true that long.

## [0.19.0] - 2026-12-12

### Added

- **Unstable uplink.** An uplink that goes down again and again (by default 3 outages within 30 minutes) is unstable: the event `uplink_unstable` fires once, with `uplink`, `uplink_name`, `outages`, `window_minutes` and `since`, and the uplink's binary sensor gets the attribute `unstable`. After 60 minutes without another outage `uplink_stable` fires with `outages` and `unstable_minutes`. A brief failover counts as an outage of the preferred uplink, a backup drill does not. The page shows the badge "Unstable" with the outages, the history keeps both, and every uplink shows its outages in the last 24 hours and 7 days.
- **Internet lost.** When every uplink is offline for 3 minutes, `internet_lost` fires with `since`, and the sensor "Active uplink" gets the attribute `internet_lost`; once one uplink is back, `internet_restored` fires with `since` and `seconds`. A cellular backup whose status is stuck does not count as offline. The page shows a line at the top while the internet is lost.
- The card shows a line for every connection that is unstable, for example "Main line keeps dropping out".
- Both survive a restart of Home Assistant: they are taken up again from the page's history, and what ended meanwhile is announced at the start.
- **Settings on the page.** A new area "Settings" holds every setting as Home Assistant's rows with their explanation and one save button: the detection of an unstable uplink (outages, period, quiet time; 0 outages switches it off), when the internet counts as lost, after how long a backup's status counts as stuck (was fixed at 30 minutes) and the console as unreachable (was fixed at 15 polls), and the settings that were options before. They apply at once; only a changed expected link speed loads the console anew. New WebSocket commands `network_plus/settings` and `network_plus/save_settings`.
- **Uplinks › Addresses**: the public addresses now and every change with its time, the uplink, the old and the new address, for troubleshooting. The page's history keeps the two addresses of a change from now on; changes kept before name neither.

### Changed

- The options dialog is gone; the settings are on the page. Existing values stay.
- The column "Internet now" of the networks shows the same marks as the other columns, also in dark mode.
- The version line is on the first page of the settings only, the setup overview, no longer on every page.

### Fixed

- Choosing another console on the page showed it only with the next refresh, up to 30 seconds later; it now loads at once.

## [0.18.0] - 2026-12-12

### Added

- A console can get stuck reporting its cellular backup offline although it works. It does so after the backup's data limit was reached, also once the limit was raised, and only a restart of the console clears it. The integration recognises that: the backup's device registered, ready, without SIM problem and below its data limit for 30 minutes, or the gateway routing over the backup for two minutes. It then raises the repair issue "Status of <uplink> stuck", which recommends a restart of the console, fires the event `status_stale` (attributes `uplink`, `uplink_name`, `evidence`) and sets the attribute `status_stale` of the uplink's binary sensor. The page shows "Status stuck" with the hint instead of "Offline" and keeps the event in the history; the card reads "Works – restart the router". The sensor's state stays what the console reports. A wired uplink is left out: its status and the active uplink change a few seconds apart in every outage.

## [0.17.0] - 2026-12-02

### Changed

- Requires Home Assistant 2026.12 or later

### Fixed

- Home Assistant 2026.12 logged a deprecation warning at setup, "calls `DeviceInfo.keys()` or unpacks it", which would stop the setup from Home Assistant 2027.12 on: the gateway's device is now registered from its device info as Home Assistant 2026.12 expects

## [0.16.0] - 2026-11-26

### Fixed

- The card's editor showed every part that is on by default as off until it was switched once, because Home Assistant's own editor only knows what is written in the configuration. The card now brings its own editor, which shows what the card does and writes only what differs from the defaults.

### Changed

- The stored history has a format version (1.2) and is migrated when it is loaded, instead of code that took care of older entries on every poll. A remote session from before 0.14.0 that had ended stays in the history. One that was still open is dropped: without the client's key it cannot be told from another client of the same name, and a client that is still connected gets its session anew, from the start the console tells. An earlier version of the integration still reads the migrated store.
- The manifest names the integration's categories (routers and network, monitoring) and how it reaches the console (network), the fields Home Assistant and the Marketplace sort integrations by.
- Removing the last console stops loading the card's script on the pages of Home Assistant at once, no longer only after the next restart. A page that is open keeps the card it loaded.
- The card takes its font sizes and weights from Home Assistant's own variables instead of fixed pixels, so it follows a theme or a font scale set there.
- Home Assistant's classes and constants are imported from where it publishes them, not from its inner modules, and the page no longer sets a size variable Home Assistant's buttons stopped reading. Nothing changes in what the integration does or shows.

## [0.15.1] - 2026-11-26

### Fixed

- The card showed a warning ("Running on mobile data") for up to two minutes after a drill: the switch was off again, the gateway not yet back on the preferred uplink. The binary sensor "Backup uplink active" now has the attribute `drill`, true from the switch turning the preferred uplink off until the gateway routes over it again, and the card reads "Test: running on mobile data" without a colour that long. A backup that carries on more than five minutes after the switch-back counts as an outage.

## [0.15.0] - 2026-11-26

### Added

- **A dashboard card for every user**: "Network Plus" in the card picker shows whether the internet works, over which connection, which networks are cut off, the connections and the mobile data used, in the words of a resident ("Main line", "Mobile backup") rather than the names in UniFi Network; those names, the response time and the last change can be switched on. It only reads entities and changes nothing; every part can be switched on or off, and the card draws itself large, medium or small by the space it gets. Home Assistant loads it by itself and keeps it in the dashboard resources. See the README, section "The card".
- Sensor **"Active uplink since"**: when the active uplink took over. Unlike "last changed" of the active uplink, it survives a restart of Home Assistant.
- The sensor "Active uplink" lists the uplinks and the local networks with the entity of each in the attributes `uplinks` and `networks`, for cards and dashboards. Both are not recorded.

### Changed

- README, Dashboard: the example showed "last changed" as the time the uplink has carried the traffic, which starts anew with every restart of Home Assistant; it now uses the new sensor.

## [0.14.1] - 2026-11-23

### Changed

- The repository passes the HACS validation without a skipped check: the brand images in the integration's `brand` folder are enough. Nothing changes in the integration itself.

## [0.14.0] - 2026-11-18

### Added

- **Remote › Connected now** shows per remote client the network it lands in and its download and upload since it connected, as the device sees them.
- **Remote › Sessions** keeps the download and upload of every session: the last values read before it ended, so up to a minute may be missing. Sessions from before this version have none.
- **Remote › Known devices**, a page of its own: every remote client the console knows, connected now or before, with its network and when it was last connected, so a forgotten device stands out. Read from the console's client history every 15 minutes.

### Changed

- The diagnostics count the known remote clients.

## [0.13.1] - 2026-11-18

### Changed

- The networks on Uplinks › Status have a column "Failover" instead of the badge "no backup" beside the name: a check when a second uplink carries the network, an orange exclamation mark when only one does, whatever is online now; "–" for a network without internet access.

## [0.13.0] - 2026-11-18

### Added

- **"<network> Internet" per local network**: a connectivity sensor that says whether the network reaches the internet over the uplink that carries it now. A wired uplink carries every network (two wired uplinks keep every network online); a cellular backup (LTE, 5G) only the networks assigned to it in UniFi Network, so a guest network that is not assigned turns off during a failover. A traffic route with kill switch for all internet traffic binds a network to its target uplink. Unknown while that cannot be told. The attribute `uplinks` lists the uplinks that would carry the network.
- The page shows the networks on Uplinks › Status: whether each reaches the internet now, a mark per uplink and the clients connected in it. A network that only one uplink carries, whatever is online now, has the badge "no backup".
- The diagnostics list per network what it reaches, without names.

### Changed

- The poll reads the network configuration and the traffic routes as well; a failed read keeps the last one, a console without traffic routes has none.

## [0.12.1] - 2026-11-17

### Fixed

- On a phone with a notch or rounded corners (iPhone) the page's header was too high and the bar at the bottom ran off the screen.

## [0.12.0] - 2026-11-17

### Changed

- **The page in Home Assistant's own frame, in three areas** (the page standard of these integrations): Uplinks (Status, History), Tests (Speed tests, Drills) and Remote (Connected now, Sessions) are Home Assistant's tabs in the header, at the bottom on a phone; the two pages of an area are Home Assistant's tabs below it. Addresses are `/network-plus/<area>/<page>`; the old ones (`/events`, `/speedtests`, `/drills`, `/uplinks`, `/remote`) lead to the page that took their place. Remote is split into the clients connected now and the finished sessions.
- The chosen console is in the address (`?console=<entry>`), so reload, back and a link keep it, also across areas; the choice is Home Assistant's select. A console the address names that is not there reads as one error line instead of the first console in its place.
- The button at the end of the header is labelled "Integration in Home Assistant", so it is not taken for settings of the page.
- Explanations sit behind an (i) in a card's title or at the end of a line: how long the history, speed tests and sessions are kept, how a drill starts, why drills need the admin features, why a console is not loaded. States are one line each; an error reads one line by its kind with Home Assistant's message behind the (i).
- States shown by a colour also have a word: Home Assistant's badges for online, active, preferred, backup and in use, an icon and a word for each kind in the history, "slower than expected" beside a slow link, a text for the LTE bar and its warning mark and for the speed test chart.
- Numbers follow the number format of the user's profile (for example a decimal comma with English texts), not only the language.
- The version line at the bottom comes from a command of its own (`network_plus/about`), so it stays when the data cannot be read; the overview no longer carries the version.
- The page check tests what the page standard lists: the frame with its areas and the page's own tab on every page, old addresses, the console in the address and a change of the query alone, every (i), an error line, a console not loaded, numbers with a decimal comma and in German. A test makes sure both languages have the same text keys, none twice.

## [0.11.0] - 2026-11-11

### Added

- **The integration's icon in the header**, left of the name, the same one as in the Marketplace and on Home Assistant's integration page (from the integration's own brand folder; the dark variant in a dark theme). The header is now the one every page of these integrations and apps follows: icon, name, tabs in the same row, then time, Refresh and Settings.

### Changed

- On a narrow screen the name in the header is shortened before it would push Refresh or Settings out; the tabs stay in the bar at the bottom.
- The page check (CI job Page) tests the header on every tab: the icon loads, the tabs sit in the same row as the name on a wide screen, and on a phone the icon, name, Refresh and Settings fit in the header with the tabs at the bottom.

## [0.10.0] - 2026-11-11

### Added

- **The same header as on every page of these integrations and apps**: the toolbar of the page ends with the time the page last got its data ("As of 14:02:37", hidden on a phone), *Refresh* and *Settings*. Refresh reads the data again over the WebSocket without reloading the page, spins while it loads and moves the time; Settings opens Home Assistant's page of the integration (Settings → Devices & services → Network Plus) inside the app. Both on every tab.

### Changed

- The choice of the console (with more than one) moved from the toolbar to the top of the page, above the cards.
- The page check (CI job Page) tests the header on every tab: the order stamp, refresh, settings; that refresh sends the request again, shows the changed data and a new time; that settings opens the integration's page without reloading; the stamp hidden on a phone.
- CI job Page uses the runner's Google Chrome, like Crash Guard, and installs Playwright's Chromium with its apt packages only where there is none, so an unreachable Ubuntu mirror no longer fails it.

## [0.9.1] - 2026-11-11

### Fixed

- Tests: the config flow tests that end with a reauth or reconfigure wait for the reload it starts in the background, so the websocket listener no longer starts during teardown now and then (flaky failure "Lingering task … network_plus websocket"). No change to the integration.

## [0.9.0] - 2026-11-10

### Changed

- **Optional certificate pinning** for a console with a certificate of its own (self-signed): *Pin the certificate* shows its SHA-256 fingerprint in a second step and asks to enter it, compared with the console. From then on only that certificate is accepted; a changed one is never taken by itself: the entities become unavailable, the log names the new fingerprint and Home Assistant asks again. Off by default, and not for a certificate that is renewed regularly (Let's Encrypt every 90 days). *Verify the certificate* stays as it was (on by default) and now says what turning it off means. Existing entries keep their settings; nothing is pinned on the update.
- The switch "Enforce backup uplink" and the two speed test buttons are for administrators of Home Assistant only, like the page; automations and scripts may still use them. A user without administrator rights gets an error.
- The addresses of the event `public_ip_changed` (`address`, `previous`) reach automations but are no longer kept by the recorder, the logbook or backups.
- "Enforce backup uplink" refuses near the data plan also while the console's data limit is turned off, by the plan size the console still reports.
- The page is built from Home Assistant's own elements (cards, alerts, icon buttons) and shows the version of the integration at the bottom; its address carries a hash of the file, so a browser never shows an old page after an update.
- Requires Home Assistant 2026.11. Installation through the Marketplace.

### Fixed

- The uplink could stay off when the console took "Enforce backup uplink" but its answer or the check after it failed (a timeout, a server error): the timer to switch back is now armed before the write, and the speed test over the backup switches back in that case too.
- At the end of the set time the uplink stayed off when its state was not known at that moment; it is now switched on all the same.
- An uplink switched off in UniFi Network, not by Network Plus, was switched on again with a guessed connection type (DHCP) when the switch was turned off in Home Assistant, which cut a PPPoE line. The switch now refuses and says to switch it on in UniFi Network; switching on refuses an uplink that is off already for the same reason.
- Withdrawing the admin features while the backup was enforced left the uplink off for good; Reconfigure now refuses that until the switch is off.
- An attempt the console refused, or an uplink switched on again in UniFi Network, left the start behind: the switch showed old times, and a later restart could switch the uplink on against a setting made in the console. The start is now forgotten in both cases, and the switch shows its times only while on.
- A reload during a speed test over the backup switches the uplink on before the sessions close, instead of failing and waiting for the timer.
- A drill begins before the write, so a fast failover is not missed; an attempt the console refused keeps the last real drill.
- After a refusal before the first request, the button "Run speed test over backup uplink" no longer stays in progress.
- Choosing another console on the page while it was loading went back to the first one.
- Two remote clients of the same name were one session on the page; sessions now follow the client.

## [0.8.0] - 2026-11-02

### Added

- A page of its own, **Network Plus** in the sidebar, for administrators: the uplinks with their state, latency, availability, negotiated link speed against the expected one and public addresses, the LTE backup with its data plan and signal, the history of failovers, returns, brief failovers, uplinks going down and up and new public addresses, the speed tests per uplink with a chart, every backup drill with its times and data, and the remote sessions. It reads a WebSocket command `network_plus/overview` every 30 seconds while open.
- The history is kept per console in a store of its own, not in the recorder, for 365 days (new option *Keep history*); backup drills stay. It starts with this version.
- A completed backup drill is an entry in the activity, like a speed test, and fires the bus event `network_plus_drill`.

### Removed

- The sensors for the speed test (download, upload, ping, last speed test), the backup drill (last drill, failover time, restore time, data used), the last LTE failover, the VPN clients, the link speed per uplink, and the disabled sensors for latency, availability, IPv4 and IPv6 per uplink. Their values are on the page; the speed test result is also in the event `network_plus_speedtest`, the drill in `drill_completed`. Remove the leftover entities under Settings → Entities (they show as "not provided").

### Fixed

- Saving the options while the console could not be reached deleted the expected link speeds, because the form could not show them; they are now kept.

## [0.7.2] - 2026-10-24

### Changed

- A server error of the console (HTTP 5xx, for example while UniFi Network restarts) no longer makes the entities unavailable at once. The last state is kept and the read repeated up to five times, after 1, 2, 3, 4 and 5 minutes; pushes from the websocket still update the entities meanwhile. Only when the fifth repeat fails do they become unavailable. Seen live: a 502 of the Network application for a minute at night.

## [0.7.1] - 2026-10-23

### Fixed

- The entities no longer go unavailable for a minute every two hours. When the console's session token expired, a poll's parallel requests were rejected one by one; a rejection that arrived after the new login deleted the fresh token (the console deletes the cookie with every 401), so the repeated request failed as well. The client now keeps the token itself and sends it with every request and the websocket.

## [0.7.0] - 2026-10-18

### Added

- Option "LTE data plan: billing day" (1 to 28, default 1) for mobile plans that start a new data period on another day than the 1st ([#2](https://github.com/n-schilling/ha-network-plus/issues/2)). With another day, "LTE data this month" and "LTE data used" count the billing period, summed up from the console's daily reports; the usage sensor gets state class `total` with the period's start as `last_reset`, and the attributes `month_bytes` and `month_percent` keep the console's calendar-month count. The console's own limits still reset on the 1st, so "Enforce backup uplink" refuses as soon as either share reaches its limit. With the default nothing changes.

## [0.6.1] - 2026-10-17

### Fixed

- A single rejected login no longer asks for the password: the console's session token lives two hours, and a login that is rejected once (an expired session, maintenance) is retried; the reauthentication starts after three rejected polls in a row. The reason is in the log and in the message.
- A login carries no old session cookie, so the console judges the credentials, not a stale token.
- The console's lockout after too many login attempts is treated as a temporary error, not as wrong credentials.

## [0.6.0] - 2026-10-16

### Added

- Button "Run speed test over backup uplink" (admin features only): switches the preferred uplink off, waits for the failover, runs the speed test, waits for the result and switches the uplink on again, whatever happened in between. The press returns at once; the attribute `in_progress` shows the measurement. Refuses what the switch refuses, a running test and a second measurement. The README's script recipe is replaced by this button and an automation example.

### Changed

- The mechanics of "Enforce backup uplink" (switching, the restore type, the automatic switch-back, the drill) moved from the switch into the coordinator, shared with the new button. Behaviour of the switch is unchanged.

### Fixed

- A switch-back the console refused used to cancel the automatic switch-back; the timer now stays armed and brings the preferred uplink back later.

## [0.5.0] - 2026-10-16

### Added

- Every finished speed test is an entry in the activity (logbook) of its own, named with the result: gateway, download, upload, ping and the uplink. The four speed test sensors write the new result in that entry's context, so "What happened" in the activity details of a sensor names the test with its numbers.

## [0.4.0] - 2026-10-16

### Added

- Button "Run speed test" (admin features only): starts the gateway's speed test, the same one UniFi Network runs on its schedule, over the uplink that carries the traffic. Refuses while a test is running. With the switch "Enforce backup uplink" this measures the backup; the README has the recipe and the data warning.
- Attributes `uplink` and `uplink_name` on the four speed test sensors: the uplink the last test ran over, from the interface the gateway names or the uplink active when the result was first seen, kept across restarts. Values measured over the backup no longer pass for the main line's.
- Attribute `running` on "Last speed test".

### Changed

- A speed test that starts or finishes is applied from the websocket at once, and the result is taken from the gateway's status block, which is ahead of its uplink object; it no longer waits for the next poll.

## [0.3.0] - 2026-10-16

### Added

- Sensor "<uplink> link speed" per WAN port (diagnostic): what the port negotiated, in Mbit/s, with `full_duplex` as attribute.
- Option "Expected link speed of WAN 1…4" and, for ports with a value, the binary sensor "<uplink> link slower than expected": on while the port negotiated less, or half duplex.
- Binary sensor "SIM problem" of the LTE device: a PIN the device could not verify, or no PIN tries left.
- Drill protocol of the switch "Enforce backup uplink": sensors "Last backup drill", "Backup drill failover time", "Backup drill restore time", "Backup drill data used", and the event type `drill_completed`. Kept across restarts.
- Repair issues: console not reachable for 15 polls, LTE data limit turned off, admin user cannot write.

### Changed

- README: new section "Using the data" with a latency helper that knows the active uplink, three automations, an LTE signal comparison against the weekly mean, and dashboard cards. It replaces the two examples; the threshold-helper example would have alarmed on every failover to a slower backup.

## [0.2.1] - 2026-10-16

### Changed

- The switch is named "Enforce backup uplink" (German "Backup-Leitung erzwingen"), so nobody takes it for a data backup. Entity IDs stay as they are.

## [0.2.0] - 2026-10-16

### Added

- Admin features as an opt-in at setup, with a separate dialog for admin credentials kept apart from the read-only user.
- Switch "Enforce backup uplink" (admin features only): switches the preferred uplink off in the console so the gateway fails over, and on again. Switches back by itself after a configurable time (default 15 min), refuses while the backup is active or from a configurable LTE usage on (default 80 %).
- Options for the two limits of the switch.

## [0.1.1] - 2026-10-16

### Added

- Brand icon (a globe with a plus badge) for the integration page and HACS.

## [0.1.0] - 2026-10-16

### Added

- Config flow for a UniFi OS console with a local user; reauthentication and reconfiguration.
- Uplink status from the console's websocket, checked by polling every 60 s while nothing changes.
- Binary sensor per uplink (online), "Backup uplink active", sensor "Active uplink", "Last LTE failover".
- Sensor "Internet latency": latency on the uplink that carries the traffic, sampled every 60 s.
- Speed test: download, upload, ping and the time of the last run.
- Public IPv4 and IPv6 per uplink (diagnostic, disabled by default) and the event `public_ip_changed`.
- LTE backup device with data used this month, share of the data plan, the limit and the signal.
- Sensor "VPN clients": connected Teleport and VPN clients with their names.
- Latency and availability per uplink (diagnostic, disabled by default).
- Event entity "Internet": failover, restored, brief failover, uplink down, uplink up, public address changed.
- Diagnostics without addresses, user, password, MAC, uplink or client names or failover times.
