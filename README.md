# Network Plus

[![Marketplace: default](https://img.shields.io/badge/Marketplace-default-41BDF5.svg)](#installation)

A Home Assistant integration that adds what the UniFi integration shipped with Home Assistant does not show: uplink status and failover, latency, buttons to run a speed test, also over the backup uplink, the LTE data plan and a page of its own with the uplinks' details and the history of failovers, speed tests, backup drills and remote sessions. It complements that integration, it does not replace it. This project is not affiliated with or endorsed by Ubiquiti.

What it is for, for example:

- a push when the gateway fails over to LTE, and an all clear when it is back;
- a latency alarm that knows a mobile backup is slower than the cable;
- a warning before the LTE data plan is used up, also with a billing day other than the 1st;
- a monthly drill: switch the cable off, measure the backup, switch it on again, all by itself;
- a dashboard that shows which uplink carries the traffic and since when.

## Screenshots

The card for every user, in the three sizes its space allows (one, three and six rows of a sections view):

<img src="docs/screenshots/card.png" alt="The card in three sizes: one row with the state, three rows with the connections, six rows with the networks and the mobile data used" width="400">

While the cellular backup carries the traffic, with the guest network that is not assigned to it:

<img src="docs/screenshots/card-backup.png" alt="The card on the backup: running on mobile data with the time it began, the main line disconnected, the mobile backup in use, the guest network disconnected" width="400">

While the main line keeps dropping out:

<img src="docs/screenshots/card-unstable.png" alt="The card with internet working and the line: main line keeps dropping out" width="400">

The page, made up for these pictures: the uplinks with the gateway's summary, the cable, the LTE uplink and the LTE backup's data plan:

<img src="docs/screenshots/uplinks.png" alt="Uplinks, Status: the gateway's summary, the main uplink, the LTE uplink and the LTE backup's data plan" width="700">

An unstable uplink, with its outages:

<img src="docs/screenshots/uplink-unstable.png" alt="The uplink WAN online and unstable: down 4 times since a time, stable again after an hour without an outage; outages in 24 hours and 7 days" width="350">

The history of failovers, returns, outages, unstable uplinks, the internet lost and new public addresses, by day:

<img src="docs/screenshots/history.png" alt="Uplinks, History: failovers to LTE and back with their duration, the uplink down and up again, new public addresses with the old and the new one, an uplink unstable and stable again" width="700">

The public addresses now and every change:

<img src="docs/screenshots/addresses.png" alt="Uplinks, Addresses: the public IPv4 and IPv6 now, and every change with time, uplink, family, old and new address" width="700">

The speed tests per uplink over two months, and every result:

<img src="docs/screenshots/speedtests.png" alt="Tests, Speed tests: download over time, one line per uplink, and the results" width="700">

Every backup drill with failover time, return time, LTE data and the averages:

<img src="docs/screenshots/drills.png" alt="Tests, Drills: three drills with failover time, return time, LTE data and the averages" width="700">

A speed test over the backup uplink, started on the page and followed to the end:

<img src="docs/screenshots/backup-test.png" alt="Tests, Backup test: the start button, the steps switch to the backup, speed test, switch back and back on the preferred uplink with their times, and the result" width="700">

Every drill keeps its steps; a tap in the list of drills opens them:

<img src="docs/screenshots/drill-detail.png" alt="Tests, Drills, one drill: its start, the kind (speed test over the backup), the steps with their times and the result" width="700">

The settings, with their explanations behind the (i):

<img src="docs/screenshots/settings.png" alt="Settings, Uplinks: outages until unstable, the period, stable again after, internet counts as lost after" width="700">

The alarm in UniFi Protect, and the devices that need a look:

<img src="docs/screenshots/protect.png" alt="Protect, Overview: whether the alarm is armed, with which profile and by whom, beside it the SuperLink gateway and the sensors that need a look, below the last changes" width="700">

Every sensor of UniFi Protect:

<img src="docs/screenshots/protect-sensors.png" alt="Protect, Sensors: every sensor with model, connection, state, battery and last events" width="700">

A sensor's own page, here an air quality sensor with UniFi Protect's rating and the safe zones:

<img src="docs/screenshots/protect-air.png" alt="Protect: an UP-AirQuality sensor with its readings, their rating and the safe zone of CO2, which the value is outside of" width="700">

On a phone, in dark mode:

<img src="docs/screenshots/phone-dark.png" alt="Uplinks, Status on a phone in dark mode, the areas at the bottom" width="300">

## Design

### Overview

```mermaid
flowchart LR
    subgraph console["UniFi OS console"]
        api["Network application<br/>local API"]
        wss["Websocket<br/>about once a second"]
    end
    subgraph np["Network Plus"]
        client["Client<br/>read-only user, certificate checked"]
        admin["Admin client<br/>opt-in, own user"]
        coordinator["Coordinator<br/>push + 60 s poll"]
        history[("History store<br/>per console")]
        page["Page<br/>administrators only"]
    end
    api -->|"devices, uplinks, networks, clients"| client
    wss --> client
    client --> coordinator
    coordinator --> history
    coordinator --> entities["Entities<br/>uplinks, latency, LTE"]
    coordinator --> events["Event Internet<br/>bus events"]
    history --> page
    admin -->|"switch uplink, speed test"| api
    entities --> automations["Your automations"]
    events --> automations
    automations --> notify["Notifications, dashboards"]
```

Network Plus reads the console with a local read-only user and pushes what changes into Home Assistant: uplink states and failovers from the websocket at once, numbers from a poll every minute. It reports states and events; who is told, and how, is up to your automations. It writes to the console only with the admin opt-in, through a second user, and only the things described under [Admin features](#admin-features-opt-in).

### Uplinks and failover

Which internet uplink of the gateway is online, which one carries the traffic, and an event whenever the gateway fails over to its backup (for example LTE) or returns.

The built-in UniFi integration reports latency, but not whether an uplink is down or which one is active. A failover that lasts a few seconds is easy to miss by polling, so this integration listens to the console's websocket, which sends the gateway's state about once a second. Numbers (latency, data usage, remote clients) are sampled every 60 seconds instead, so the recorder is not flooded; a speed test that starts or finishes shows at once.

Entities are kept to what automations and dashboards need. The details (link speed, addresses, the gateway's own latency and availability per uplink) and the history (switches, speed tests, drills, remote sessions) are on [the page](#the-page).

A port that negotiated 1000 Mbit/s on a 2.5G line is a bad cable or a bad port, and nobody notices without looking. Set the speed each WAN port should negotiate on the page under [Settings](#settings) (one field per WAN port the gateway reports, for example 2500); the problem sensor exists only for ports with a value. The page shows the negotiated speed of every port.

Only uplinks the gateway monitors get entities; a configured but unused WAN port has none. An uplink is reported offline only when the gateway says so. If the console cannot be reached, the entities become unavailable instead. A console can get stuck reporting its cellular backup offline although it works; the integration recognises that, says so on the page and in the card, and raises a [repair issue](#repair-issues) that recommends a restart of the console.

`brief_failover` fires when the gateway switched to the backup and back between two states the integration saw, for example while Home Assistant restarted.

**Unstable uplink.** An uplink that goes down again and again is unstable: by default 3 outages within 30 minutes. The event `uplink_unstable` fires once, with `uplink`, `uplink_name`, `outages`, `window_minutes` and `since` (the first outage of the window), and the uplink's binary sensor gets the attribute `unstable`. After 60 minutes without another outage it is stable again: `uplink_stable` fires with `outages` (all of the unstable time) and `unstable_minutes`. An outage is the gateway reporting the uplink offline; a brief failover counts as one of the preferred uplink, a backup drill does not. Every uplink is followed, the backup too. The numbers are [settings](#settings); 0 outages switches the detection off.

**Internet lost.** When every uplink is offline for 3 minutes (a setting; 0: at once), `internet_lost` fires with `since`, and the sensor "Active uplink" gets the attribute `internet_lost`. As soon as one uplink is back, `internet_restored` fires with `since` and `seconds`. A cellular backup whose status is stuck (see above) works and does not count as offline.

Both are kept in the page's history, so after a restart of Home Assistant an unstable uplink stays unstable and a lost internet stays lost; what ended meanwhile is announced at the start.

### Internet per network

UniFi Network assigns local networks to a cellular backup one by one (LTE, 5G: the setting per network that it may use the backup). A network that is not assigned has no internet while the backup carries the traffic, and its clients only notice that something is wrong. Every local network (LAN, VLAN, guest network; not a VLAN-only network, which has no gateway interface) gets a connectivity sensor **"<network> Internet"** that says whether it reaches the internet now:

- A wired uplink carries every network, so with two wired uplinks and no cellular backup the second one keeps every network online. UniFi Network has no assignment per network for a wired uplink.
- A cellular backup carries only the networks assigned to it.
- A traffic route with kill switch that takes all internet traffic of a network (or of all clients) binds it to the route's target: the network has internet while that uplink is online, whatever uplink is active. Routes for single clients, domains, addresses or regions leave the rest of the network's traffic alone and do not count. Whether a VPN client as target is up is not known, so the sensor is unknown then.
- A network with internet access turned off is always off; with every uplink down every network is off.
- The sensor is unknown while that cannot be told: the active uplink is unknown, the console does not say whether a network may use the backup, or the traffic routes could not be read yet.

The attribute `uplinks` lists the uplinks that would carry the network. The networks and the traffic routes are read with every poll; a failed read keeps the last configuration, a console without traffic routes has none. The page shows every network against every uplink, with the clients connected in it now; the column "Failover" has a check when a second uplink carries the network and an orange exclamation mark ("no backup") when only one does, whatever is online now. There is no entity for that, as it changes only with the configuration: `{{ state_attr('binary_sensor.gateway_guest_internet', 'uplinks') | length < 2 }}` tells the same, while the sensor is not unknown.

### Speed test

The results of the gateway's speed tests are read; tests run in UniFi Network, by hand or on its schedule. With admin features, the button **"Run speed test"** starts one from Home Assistant (see [Admin features](#admin-features-opt-in)). A test that starts or finishes shows at once, not only with the next poll.

Every finished test is an entry of its own in the activity (the logbook), named with the result, for example `Gateway · ↓ 940 Mbit/s · ↑ 50 Mbit/s · 18 ms · WAN`, and a line in the page's speed test history. The uplink is the one the test ran over: the gateway names the test's interface only for a while after the test, so the integration notes the uplink when it first sees a result (from the interface, or the uplink that carries the traffic at that moment) and keeps it, also across restarts. A test that ran over the backup therefore does not pass for a measurement of the main line.

For automations the integration fires the event `network_plus_speedtest` with `download`, `upload` (Mbit/s), `ping` (ms), `last_run`, `uplink`, `uplink_name`, `gateway` and `entry_id`.

### Public addresses

The event `public_ip_changed` fires when an address of an uplink's port changes, with `family`, `address` and `previous`, so DynDNS or similar can follow. The two addresses reach automations but not the recorder, so Home Assistant's history and logbook do not keep them. The page keeps them in its own history, for administrators: **Uplinks › Addresses** lists every change with its time, the uplink, the old and the new address, which helps troubleshooting. An address that appears or vanishes, for example while an uplink is down, is no change. Behind another router this is a private address. The page shows the current addresses.

### LTE backup

If the console has an LTE backup device, it gets a device of its own below the gateway, with sensors for the data plan, the signal and the SIM (see [Interface](#interface)). An LTE device the console no longer reports (replaced or removed in UniFi Network) stays with its entities unavailable until you delete it: **Settings → Devices & services → Network Plus → the device → ⋮ → Delete**. That works only while the last read of the console succeeded and it does not report the device; the gateway and every device it reports cannot be deleted. The device's repair issue goes with it. If the console reports it again, it comes back by itself with new entities.

**Billing day.** The console counts LTE data per calendar month and resets on the 1st. If your mobile plan starts a new period on another day, set that day under [Settings](#settings) (*Billing day*, 1 to 28). The integration then adds up the console's daily reports: the console's counter for the month, minus the days of the month before the billing day, or, before the billing day, plus the previous month's days since it. Closed days come from the reports, today from the counter, so the value stays current. The reports are read once an hour.

- "LTE data this month" then holds the bytes of the billing period, with the period's start as `last_reset`; the statistics reset on the billing day. The attribute `month_bytes` is the console's own monthly counter.
- "LTE data used" is the share of the billing period; the attribute `month_percent` is the share the console counts for the calendar month.
- The console's own warning and data limits keep resetting on the 1st; the integration cannot change that. "Enforce backup uplink" refuses as soon as either share reaches its limit; while the data limit is turned off in UniFi Network, it still goes by the plan size set there, if the console reports one.
- A day missing from the reports counts as used, so a warning comes early rather than late. If the reports cannot be read (the user needs read access to the statistics), the two sensors are unknown and the log says why.
- The console keeps the daily reports for 90 days by default, enough for any billing period.

**Usage from another source.** The console counts only the traffic of its own LTE device. If other devices share the plan (a phone with the same contract, a second SIM) or a data pass raises it, only the provider knows the plan's usage. If you have a sensor with that value, for example read from the provider's website, pick it under [Settings](#settings) › *Backup & LTE* (*Usage from entity*), and optionally one with the plan's size (*Plan size from entity*). If the provider shows the data remaining instead, pick that sensor (*Or remaining data from entity*) together with the plan's size: the usage is then the size minus the remaining data. Only one of the two can be set. Any sensor with a data size unit works (bit to GB, KiB to GiB and beyond); the integration converts it.

- The entity's value (with the remaining data: both values) counts while it is a number with a data size unit, was reported within the hours set (*Valid for*, by default 25, measured from the entity's last report, so a value written again unchanged stays valid) and in the current billing period (after the billing day). Otherwise, and when the console has more than one LTE device, the console's counter counts as before. The entity's value is taken as it changes; that it got too old shows with the next poll.
- "LTE data this month" and "LTE data used" then hold the entity's value and its share of the plan's size (the entity's size, else the data limit set in UniFi Network); "LTE data limit" is that size, its `warning_bytes` the console's warning share of it. Their attribute `source` says `external` or `unifi`; "LTE data this month" also carries `console_bytes` (what the console counts), `external_reported_at` and `external_problem` (why the entity's value does not count: `not_found`, `unavailable`, `not_a_number`, `unit`, `stale`, `old_period`, `several_devices`, or `no_total` when the size beside the remaining data does not count). The sensor then has state class `total` with the period's start as `last_reset`, since switching between the two sources may step back.
- "Enforce backup uplink" refuses by the highest share: the entity's, and the console's for the billing period and the calendar month. The console counts at once, a provider usually hours later.
- **Switch-over by forecast.** Instead of a fixed share, a binary sensor can decide whether the plan allows a switch-over: one that is on while the plan will not last until the period's end at the current use (for example the provider integration's "data runs short"). Pick it under *Settings* › *Backup & LTE* (*Forecast from entity*). While it is on or off and was reported within *Valid for*, "Enforce backup uplink" and the speed test over the backup refuse while it is on, and also when less than *At least left* (default 1000 MB, 0: no minimum) of the plan is left, since a forecast does not know what the test itself costs. The console's own data limit still counts by share (*Refuse from an LTE usage of*): the console cuts the backup off at that limit whatever the plan says, and then holds it offline. While the forecast is unknown, unavailable or too old, the share counts as without it. The page shows the forecast below the data used.
- Whether the console holds the LTE backup offline goes by its own counter and data limit, so the [stuck status](#repair-issues) and the LTE data of a drill still go by the console.
- The page shows the source below the data used: the entity with the time of its last report, or the console and why the entity's value does not count.

### Alarm gateway and glass-break sensors

If the console runs UniFi Protect with a SuperLink gateway that has a battery or a cellular modem, or with SuperLink glass-break sensors, each of them gets a device below the console's gateway (see [Interface](#interface)). The UniFi Protect integration shipped with Home Assistant shows whether they are connected and arms the alarm, but not the gateway's battery and signal, nor a glass break.

- A glass break shows with Protect's own update or the next poll, up to a minute later. It is there to be displayed and recorded; the alarm itself is UniFi Protect's and does not wait for it.
- Protect keeps only the time of the last glass break in the sensor, and drops it when it is acknowledged there. The integration keeps the last 20 of each sensor; at the start it adds those of the last 90 days in Protect's event log. "Glass break" is on for five minutes (setting *Show a glass break for*, 1 to 1440 minutes) after the integration learned of a new one, also when it happened while Protect could not be read, and unknown while the detection is off in Protect. After a restart of Home Assistant only a glass break from within that time counts, by the clocks of the console and Home Assistant.
- **Acknowledge glass breaks automatically while disarmed** (opt-in, a [setting](#settings) per sensor): a sensor that also hears dishes leaves "Glass Break Detected" in Protect until somebody clears it. With the setting the integration does that within about a minute, if every alarm profile in Protect has been disarmed since before the glass broke. A glass break from while the alarm was armed or arming stays open, and so does every one while the state cannot be read. The glass break stays in the history here and in Protect's event log, and "Glass break" stays on for its time. It needs the [admin features](#admin-features-opt-in), whose user then needs write access to UniFi Protect, and the [API key](#api-key-of-unifi-protect), which tells the state of the alarm.
- With the [admin features](#admin-features-opt-in) the gateway's battery and modem can be tested from here, see [Testing the alarm gateway](#testing-the-alarm-gateway).
- The page shows them together in the area [Protect](#the-page), for administrators. The state of the alarm there needs the [API key](#api-key-of-unifi-protect).
- The entities are unavailable while Protect does not reach the device ("Glass break" only after that time, since a sensor may be torn down right after the glass broke), and three minutes after Protect itself could last be read. The uplinks do not depend on it, nor Protect's devices on the uplinks: each application may restart without the other's entities.
- The user needs read access to UniFi Protect. A console without Protect, or a user without that access, has no such devices; the integration asks again every five minutes, and with every poll once Protect was readable. "Protect connection" on the console's gateway tells whether Protect answers.
- A device Protect no longer reports can be deleted like an [LTE device](#lte-backup) that is gone.

### Air quality sensors

If the console runs UniFi Protect with UP-AirQuality sensors, each of them gets a device below the console's gateway with one sensor per reading it reports: AQI, CO2, PM1.0, PM2.5, PM4.0, PM10, TVOC, VOC, NOx and vape index, temperature and humidity. Their attribute `status` holds Protect's rating (for example `good`).

- Protect pushes every change. A reading takes a new value at most once a minute, so the history stays small, and the newest value follows when the minute has passed; the time is a [setting](#settings) (0: every change). "Vape detected", "… outside safe zone", the ratings and the connection always show at once. If the push connection fails, a poll every minute stands in.
- For a reading with a safe zone in Protect (*Add Safe Zone*) there is a binary sensor that is on while the value is outside of it. It comes and goes with the safe zone.
- A reading whose events are switched off in Protect (*Events to Capture*) has no value any more and is unknown.
- **Controls** (opt-in): LED brightness and metric, status light, night mode and its brightness, vape sensitivity, the events of each reading and its two thresholds (deactivated at first). They need the [admin features](#admin-features-opt-in), whose user then needs write access to UniFi Protect, and *Settings › Air quality › Add the controls*. Only administrators and automations can use them. The writes go out one after another, at most one per second.
- Two sensors with the same name in Protect get the end of their MAC address behind it.
- A sensor removed from Protect takes its device and entities along once two reads in a row lack it.

### The page

**Network Plus** in the sidebar, for administrators. It shows one console at a time (a choice above the cards when there are several; the chosen one is in the address, `?console=…`) and reads it again every 30 seconds while it is open. The page is Home Assistant's own frame with five areas as tabs, each with its pages below the header; at the end of the header the time the page last got its data ("As of 14:02:37", hidden on a phone), **Refresh** (reads the data again at once) and **Integration in Home Assistant** (Home Assistant's page of the integration):

- **Uplinks › Status** (`/network-plus/uplinks/status`): the active uplink, latency, last switch, last speed test and last drill; every local network, whether it reaches the internet now, over which uplinks, whether a second uplink carries it, and its clients; one card per uplink, comparable row by row: its state, latency, availability and outages, then the negotiated link speed against the expected one, or for the LTE backup the signal and the SIM card's plan: data used and, with a forecast entity, whether it lasts. The public addresses are under Addresses. Where the usage comes from is named only while the entity set for it does not count.
- **Uplinks › History** (`/uplinks/history`): what happened in the network: failovers and returns with how long the backup carried the traffic, brief failovers, uplinks going down and up with how long they were gone, an uplink unstable and stable again, the internet lost and back, new public addresses. On the status page an unstable uplink has the badge "Unstable" with its outages, a lost internet a line at the top, and every uplink its outages in the last 24 hours and 7 days.
- **Uplinks › Addresses** (`/uplinks/addresses`): the current public addresses per uplink and every change, newest first, with the old and the new address.
- **Tests › Speed tests** (`/tests/speedtests`): download over time per uplink, and every result with upload and ping.
- **Tests › Drills** (`/tests/drills`): every backup drill with failover time, return time and LTE data, and the averages. A tap on a drill opens its steps (`/tests/drills/<start>`): the switch to the backup, the speed test if it was one, the switch back and the return, with their times, and the result; a drill from before 0.20.0 shows its durations only.
- **Tests › Backup test** (`/tests/backuptest`, with the admin opt-in): starts the speed test over the backup uplink after a question, and shows its steps while it runs (switch to the backup, the speed test, switch back, back on the preferred uplink) with their times, then the result: download, upload, ping, LTE data and duration. If a step does not happen in time, the line says which. The last test stays on this page until the next one or a restart of Home Assistant; its steps are kept with its drill under **Tests › Drills**.
- **Remote › Connected now** and **Remote › Sessions** (`/remote/now`, `/remote/sessions`): the Teleport and VPN clients connected now with the network they land in and their download and upload, and the finished sessions with their volume (the last values read before the session ended, so up to a minute may be missing).
- **Remote › Known devices** (`/remote/devices`): every remote client the console knows, connected now or before, with its network and when it was last connected, from the console's client history (read every 15 minutes). The console does not report a remote client's public address, so the page cannot show where it connects from.
- **Protect › Overview** (`/protect/overview`): the state of UniFi Protect's alarm: armed, arming, disarmed or triggered, the profile, since when and by whom; it needs the [API key](#api-key-of-unifi-protect). Beside it whether Protect reaches each gateway, how many sensors are online, and a row for every sensor that needs a look: out of reach, a low battery, open, or an alarm of its own; a row opens its page. Below both the last five changes of the alarm. Without UniFi Protect, or while it cannot be read, a line says so.
- **Protect › SuperLink** (`/protect/superlink`): each [SuperLink gateway](#alarm-gateway-and-glass-break-sensors): whether Protect reaches it, battery and whether it charges, power source, LTE signal, model and firmware; with the admin features also the last test with its result, a button that starts one, and an [automation](#testing-the-alarm-gateway) to copy, which opens over the page.
- **Protect › Sensors** (`/protect/sensors`): every sensor Protect lists, also those whose entities come from Home Assistant's own integration: model, whether Protect reaches it, state, battery and the last events (of a glass-break sensor the last three glass breaks). A row opens the sensor's own page (`/protect/sensors/<id>`) with everything it reports: the last 20 glass breaks, or of an [air quality sensor](#air-quality-sensors) every reading with its value, Protect's rating and the safe zone, and whether a firmware update is available. While Protect does not reach a device, its values show as "–", except a glass break that just came in and the times of the last ones.
- **Settings › Activity log** (`/settings/log`): everything Network Plus changed or started on the console, newest first: the backup enforced and released, speed tests, gateway tests, glass breaks acknowledged, the outage notice marked as read, settings of the air quality sensors, an API key created (never the key itself). Each with what triggered it (a person, an automation, Network Plus by itself, the setup) and how it ended: successful, failed, or unclear when the console did not answer. What Network Plus repeats by itself with the same result is one line per day with a count. Requests Network Plus refuses before sending anything are not listed.
- **Settings › Uplinks**, **Settings › Backup & LTE**, **Settings › Protect**, **Settings › History** (`/settings/lines`, `/settings/backup`, `/settings/protect`, `/settings/keep`): the [settings](#settings).

The addresses of before (`/network-plus/events`, `/speedtests`, `/drills`, `/uplinks`, `/remote`) lead to the page that took their place. Explanations, such as how long something is kept, sit behind an (i) in a card's title.

The history is kept by the integration in a store of its own (`.storage/network_plus.history.<entry>`), not in the recorder, for 365 days (setting *Keep history*, 1 to 3650 days); backup drills stay, and the activity log has at most the last 1,000 entries. It starts with the installation: nothing from before is shown. Removing the console removes its history.

At the bottom of **Settings › Uplinks**, the first page of the settings, the page shows the version of the integration, also when the data could not be read. The page is built from Home Assistant's own elements and follows its theme, its language (English or German) and the number format of the user's profile, dark mode and phone width. On a narrow screen (Home Assistant's own "narrow", below 870 px, phones and small tablets) the areas move to Home Assistant's bar at the bottom.

### The card

**Network Plus** in the card picker (`custom:network-plus-card`), for every user of the home: whether the internet works, over which connection, and which network is cut off. The page is where administrators look things up; the card is what everybody else sees, in the words of a resident: the uplinks are called by what they are for ("Main line", "Mobile backup", "Second line"), not by their names in UniFi Network. It only reads entities, so it shows nothing a user could not see anyway and has nothing that changes anything; a tap on a row opens Home Assistant's own dialog of that entity. It works without any configuration.

Its parts, from most to least important; each can be switched on or off in the editor:

| Part | What it shows | Default |
|---|---|---|
| Overall state | "Internet is working", "Running on mobile data" (or "on the second line") with the time it began, "No internet" while every uplink is down; below it a line for every connection that is [unstable](#uplinks-and-failover) ("Main line keeps dropping out") | on |
| Networks | The networks that lost their internet ("Guest without internet"); the large card lists every network | on |
| Connections | Every uplink with its state, the one in use marked | on |
| Names from UniFi Network | The uplinks by their names in UniFi Network instead of "Main line" and "Mobile backup" | off |
| Mobile data used | The share of the cellular backup's data plan used and the plan, with a bar | on |
| Response time | The latency on the active uplink | off |
| Last change | When the active uplink took over | off |
| Problems | "SIM problem" and "link slower than expected", while they are on | off |

Only what needs someone has a colour: the backup carrying the traffic, an uplink that is down or unstable, a network that lost its uplink, the data plan from the console's own warning limit on, no internet. A backup switched on by hand reads "Test: running on mobile data" without a colour, until the preferred uplink carries the traffic again, and a network that no uplink would ever carry is not a warning.

The size follows the space. Without rows (a masonry view, or a sections view that leaves the height to the card) the card is as high as what it shows. Given fewer rows, it draws itself large, then medium (state, networks cut off, connections, and the mobile data while the backup carries the traffic, which is the first to go when the room is short), then small (one row: the name and one line, which gives up its end before it is cut off). *Size* fixes one. With more than one console, *Gateway* chooses whose internet the card shows; otherwise it is the first.

Home Assistant loads the card by itself and keeps it in the dashboard resources (created with the first console, removed with the last); resources kept in YAML are left alone, add `/network_plus/network-plus-card.js` as a module there.

### Admin features (opt-in)

The integration reads by default and never writes. If you tick **Use admin features** during setup, a second dialog asks for **separate admin credentials**: a local user with the admin role for the Network application, stored apart from the read-only user. Only then the gateway gets the entities below, and the [air quality sensors](#air-quality-sensors) can get their controls; for those and for the test of a [SuperLink gateway](#testing-the-alarm-gateway) the user also needs write access to UniFi Protect.

The switch **"Enforce backup uplink"**: on switches the preferred uplink off in the console (its WAN type becomes `disabled`), so the gateway fails over to its backup; off switches it on again. That is a way to test the failover without pulling a cable.

The switch guards itself:

- it switches back by itself after **15 minutes** (setting *Switch back after*, 1 to 1440 minutes), also after a restart of Home Assistant;
- it refuses while the backup already carries the traffic, and from **80 %** of the LTE data plan on (setting *Refuse from an LTE usage of*);
- errors of the console come back as readable messages;
- only administrators of Home Assistant may use the switch and the buttons; automations and scripts may as well. A user without administrator rights gets an error, like for the page.

Everything that brings the uplink back is in place before the write: the type to restore, the start and the timer. If the console refuses the write, they go again. If its outcome is not known (a timeout, a server error after the write went out), they stay, and the switch shows within a minute what the console did; the timer switches the uplink on in any case. A start the console no longer shows (someone switched the uplink on in UniFi Network) is forgotten, so a later restart never touches a setting made in the console. An uplink switched off in UniFi Network, not here, is not switched on by Home Assistant: its connection type is known only to the console, and a guessed one (DHCP on a PPPoE line) would cut the line; the switch refuses and says so. Withdrawing the admin features (Reconfigure) is refused while the backup is enforced.

Mind the data: in a test, about 60 MB per minute ran over LTE while the backup was enforced. The attributes `enforced_since` and `auto_off_at` show what is going on.

**Drill protocol.** Every use of the switch is a drill of the failover. The integration times it, also across restarts: the seconds from switching the uplink off until the gateway routed over the backup, the seconds from switching it on again until the gateway routed over it (none if the uplink was switched on by hand in the console), and the LTE data it cost, from the console's monthly counter. Once the gateway is back, the drill is an entry in the activity, for example `Gateway · ⇄ · → 20 s · ← 12 s · 25 MB`, a line on the page, and the event "Internet" fires `drill_completed` with `started_at`, `failover_seconds`, `restore_seconds` and `data_used_bytes`. The bus event `network_plus_drill` carries the same with `gateway` and `entry_id`. Times come from Home Assistant's clock, so drills compare with each other.

The button **"Run speed test"** starts a speed test on the gateway, the same one UniFi Network runs on its schedule. It runs over the uplink that carries the traffic at that moment and takes well under a minute; the result arrives as soon as the gateway reports it. The button refuses while a test is running.

The button **"Run speed test over backup uplink"** measures the backup: it switches the preferred uplink off (the switch turns on, the drill begins), waits for the gateway to fail over, runs the speed test, waits for the result, switches the preferred uplink on again, whatever happened in between, and waits until the gateway routes over it again (at most five minutes). The press returns at once; the attribute `in_progress` says that the measurement is going on, until the gateway is back. The page starts the same test under **Tests › Backup test** and shows every step until the end. The result arrives like any other, with the backup as uplink, and the drill protocol records the data it cost. The button refuses what the switch refuses, a running test and a second measurement. If the gateway does not fail over within 90 seconds or reports no result within 3 minutes, the uplink comes back and a warning goes to the log. See [A speed test over the backup uplink](#a-speed-test-over-the-backup-uplink) for the data cost.

```mermaid
stateDiagram-v2
    [*] --> Off
    Off --> Enforced: switch on (admin), console takes the write
    Off --> Off: refused (backup active, data plan, console refuses)
    Off --> Unknown: write of unknown outcome
    Unknown --> Enforced: next poll shows the uplink off
    Unknown --> Off: next poll shows it on
    Enforced --> Off: switch off, timer (15 min), or switched on in the console
```

```mermaid
sequenceDiagram
    participant B as Button
    participant NP as Network Plus
    participant C as Console
    B->>NP: press (administrator or automation)
    NP->>NP: check backup, data plan, running test
    NP->>C: WAN type of the preferred uplink = disabled
    C-->>NP: failover to the backup (websocket)
    NP->>C: start speed test
    C-->>NP: result over the backup
    NP->>C: restore the WAN type
    Note over NP,C: on a timeout, error or reload the uplink is restored all the same
```

### API key of UniFi Protect

UniFi Protect tells the state of its alarm (version 7.4 or later) only through its official API, which takes an API key and no login. The page shows that state, and [glass breaks](#alarm-gateway-and-glass-break-sensors) are acknowledged automatically only by it. If the console runs UniFi Protect, the setup dialog and *Reconfigure* ask for the key, and you choose:

- **Enter my own key**: create it in the console, under Integrations.
- **Let Network Plus create a key once**: right then, as the read-only user. Only if the console refuses that, and the admin features are on, the dialog also offers the admin user; a key of that user can do more than reading and is dropped here once you switch the admin features off (delete it in the console then). The key is named "Network Plus (<name of your home>)" and has that user's rights. It stays valid until you delete it in the console, also after the integration is removed.
- **Without a key**: everything else works; the page then says that the state needs the key.

The integration never creates a key without that choice, nor a new one if the console rejects the stored one; the page then says that the state cannot be read. The key is stored in Home Assistant like the passwords and used only to read the alarm profiles. *Reconfigure* offers to keep it, unless the address or the certificate settings change.

### Certificate

The console's certificate is checked by default (*Verify the certificate*): it needs a chain the system trusts. A publicly trusted certificate, for example one from Let's Encrypt for the console's host name, or one of your own CA in Home Assistant's trust store, is verified like that and needs nothing else; renewals do not matter. Enter the host name the certificate is for, not the IP address.

**Pinning** is optional and off by default. It fits a console with a certificate it made itself (self-signed, as UniFi OS does out of the box), which no system trusts. With *Pin the certificate*, a second step shows the certificate's SHA-256 fingerprint; compare it with the one the console shows (for example in a browser on the console's address: the lock or warning icon → certificate details) and enter it. From then on only that certificate is accepted. If it changes, for example after a reset of the console, the entities become unavailable, the log names the new fingerprint and Home Assistant asks again (Settings → Repairs or the integration's page); nothing is accepted by itself. Do not pin a certificate that is renewed regularly: a Let's Encrypt certificate changes every 90 days, and every renewal would ask again.

Turning the check off without a pin accepts any certificate: the connection is encrypted, but any device in the network could pose as the console and would get the passwords, the admin password too. Pin the console's own certificate instead.

Updating keeps the certificate settings of an existing entry as they are; nothing is pinned by itself.

### How the data is updated

The console's websocket pushes the gateway's state about once a second; the integration applies a push at once when an uplink, the active uplink, an address or the LTE state changed, or a speed test started or finished. Numbers (latency, data usage, remote clients) are read every 60 seconds. If the console cannot be reached, the entities become unavailable until the next successful read. A server error of the console (HTTP 5xx, for example while UniFi Network restarts) keeps the last state instead: the read is repeated up to five times, after 1, 2, 3, 4 and 5 minutes, and pushes still update the entities meanwhile; only when the fifth repeat fails do they become unavailable.

### Repair issues

Four things need a hand and get a repair issue under Settings → Repairs; each goes away by itself once the cause is gone:

| Issue | When | Gone when |
|---|---|---|
| Console not reachable | Polls failed for 15 minutes in a row (setting *Console unreachable after*; with server errors about 15 minutes more, the first quarter of an hour keeps the last state); the entities are unavailable meanwhile | The next poll succeeds |
| LTE data limit turned off | An LTE device has no data limit in UniFi Network, so "LTE data used" stays unknown; the switch still goes by the plan size, if the console reports one | The limit is turned on |
| Admin user cannot write | At setup the admin user lacks the admin role or its login is rejected, or the console refused a write of the switch or a button | A later setup finds the user working |
| Status of an uplink stuck | The console reports its cellular backup offline although it works: for 30 minutes (setting *Status stuck after*) the backup's device was registered, ready, without SIM problem and below its data limit, or for two minutes the gateway routed over the backup. The console does this after the data limit was reached, also once the limit was raised; a restart of the console clears it. The event `status_stale` fires once | The console reports the backup online again, or the evidence is gone (for example the device reached its limit) |

## Examples

The integration reports states and events; it sends no notifications. What counts as slow, when you want to be told and what a dashboard shows is yours to set, and Home Assistant's own building blocks are enough for it. The examples use the entity IDs of a gateway named "Gateway" with uplinks named "WAN" and "LTE Failover WAN" (the names UniFi Network gives them) and an LTE device named "LTE backup"; yours will differ.

### A helper that knows which uplink is active

A fixed latency threshold does not work across a failover: a mobile backup is normally several times slower than a wired line, and that alone is no problem. Create a [template helper](https://www.home-assistant.io/integrations/template/) (Settings → Devices & services → Helpers → Create helper → Template → Binary sensor) with a threshold per uplink. Look at a week of the latency sensor's history on each uplink and take about three times the usual value:

```jinja
# State template
{% set uplink = states('sensor.gateway_active_uplink') %}
{% set latency = states('sensor.gateway_internet_latency') | float(0) %}
{{ (uplink == 'wan' and latency > 50) or (uplink == 'wan_lte_failover' and latency > 250) }}

# Availability template
{{ has_value('sensor.gateway_active_uplink') and has_value('sensor.gateway_internet_latency') }}
```

Give it the device class "Problem". The availability template keeps the helper from reporting a problem while the console is unreachable. Leave the helper's own delays empty and put the duration into the automation, where it is visible.

### Automations

**Slow for a while, and all clear again.** With the Companion app, a `tag` makes a new message replace the old one instead of stacking, and `clear_notification` with the same tag removes it once the problem is over. The start of Home Assistant catches up on what changed meanwhile; `unavailable` clears nothing:

```yaml
mode: restart
triggers:
  - trigger: state
    entity_id: binary_sensor.internet_slow
    to:
      - "on"
      - "off"
    for: "00:05:00"
  - trigger: homeassistant
    event: start
    id: start
actions:
  - if:
      - condition: trigger
        id: start
    then:
      - delay: "00:05:00"
  - choose:
      - conditions:
          - condition: state
            entity_id: binary_sensor.internet_slow
            state: "on"
        sequence:
          - action: notify.mobile_app_phone
            data:
              title: Internet is slow
              message: >-
                {{ states('sensor.gateway_internet_latency') }} ms for 5 minutes
                over {{ state_attr('sensor.gateway_active_uplink', 'uplink_name') }}.
              data:
                tag: internet-slow
      - conditions:
          - condition: state
            entity_id: binary_sensor.internet_slow
            state: "off"
        sequence:
          - action: notify.mobile_app_phone
            data:
              message: clear_notification
              data:
                tag: internet-slow
```

**No internet at all.** The active uplink is `unknown` while no uplink is online. A push would reach the phone only once the internet is back, so this message stays in Home Assistant:

```yaml
mode: restart
triggers:
  - trigger: state
    entity_id: sensor.gateway_active_uplink
    to: unknown
    for: "00:03:00"
  - trigger: state
    entity_id: sensor.gateway_active_uplink
    not_to:
      - unknown
      - unavailable
  - trigger: homeassistant
    event: start
    id: start
actions:
  - if:
      - condition: trigger
        id: start
    then:
      - delay: "00:03:00"
  - choose:
      - conditions:
          - condition: state
            entity_id: sensor.gateway_active_uplink
            state: unknown
        sequence:
          - action: persistent_notification.create
            data:
              notification_id: no_internet
              title: No internet
              message: No uplink is online.
      - conditions: "{{ has_value('sensor.gateway_active_uplink') }}"
        sequence:
          - action: persistent_notification.dismiss
            data:
              notification_id: no_internet
```

**Data plan nearly used up.** A `numeric_state` trigger fires once when the value crosses the line, and when the sensor comes back from `unavailable`; the `tag` then replaces the message. After the monthly reset it goes:

```yaml
triggers:
  - trigger: numeric_state
    entity_id: sensor.lte_backup_lte_data_used
    above: 80
  - trigger: numeric_state
    entity_id: sensor.lte_backup_lte_data_used
    below: 80
  - trigger: homeassistant
    event: start
actions:
  - choose:
      - conditions:
          - condition: numeric_state
            entity_id: sensor.lte_backup_lte_data_used
            above: 80
        sequence:
          - action: notify.mobile_app_phone
            data:
              message: "LTE backup: {{ states('sensor.lte_backup_lte_data_used') | round(0) }} % of the data plan used."
              data:
                tag: lte-data-plan
      - conditions:
          - condition: numeric_state
            entity_id: sensor.lte_backup_lte_data_used
            below: 80
        sequence:
          - action: notify.mobile_app_phone
            data:
              message: clear_notification
              data:
                tag: lte-data-plan
```

### LTE signal getting worse

Enable the sensor "LTE signal" (disabled by default; RSSI in dBm, closer to zero is better). An absolute threshold needs knowledge of the site; a comparison with the device's own history does not. A [statistics helper](https://www.home-assistant.io/integrations/statistics/) with the characteristic *mean* over the last 7 days gives the usual value, and a template helper says when the current one is clearly below it. Ten dB below the weekly mean is a different situation (an antenna moved, a mast off), not weather:

```jinja
# State template of a binary sensor "LTE signal degraded", device class Problem
{{ states('sensor.lte_backup_lte_signal') | float(0)
   < states('sensor.lte_signal_weekly_mean') | float(0) - 10 }}

# Availability template
{{ has_value('sensor.lte_backup_lte_signal') and has_value('sensor.lte_signal_weekly_mean') }}
```

```yaml
mode: restart
triggers:
  - trigger: state
    entity_id: binary_sensor.lte_signal_degraded
    to:
      - "on"
      - "off"
    for: "00:30:00"
  - trigger: homeassistant
    event: start
    id: start
actions:
  - if:
      - condition: trigger
        id: start
    then:
      - delay: "00:30:00"
  - choose:
      - conditions:
          - condition: state
            entity_id: binary_sensor.lte_signal_degraded
            state: "on"
        sequence:
          - action: notify.mobile_app_phone
            data:
              title: LTE signal weaker than usual
              message: >-
                {{ states('sensor.lte_backup_lte_signal') }} dBm, usually
                {{ states('sensor.lte_signal_weekly_mean') | round(0) }} dBm.
              data:
                tag: lte-signal
      - conditions:
          - condition: state
            entity_id: binary_sensor.lte_signal_degraded
            state: "off"
        sequence:
          - action: notify.mobile_app_phone
            data:
              message: clear_notification
              data:
                tag: lte-signal
```

The binary sensor "SIM problem" is the other thing worth an automation: it is the one LTE failure a reboot does not fix.

### Testing the alarm gateway

Whether the SuperLink gateway's battery and modem would hold shows only in a test. This one runs every seven days and tells you only about a failure, until a test passes again; the page offers it with your entities filled in (*Protect › SuperLink*, *As automation*):

```yaml
alias: Test the alarm gateway every 7 days
triggers:
  - trigger: time
    at: "10:00:00"
    id: daily
  - trigger: state
    entity_id:
      - sensor.alarm_gateway_last_test
      - sensor.alarm_gateway_test_result
  - trigger: homeassistant
    event: start
actions:
  # A passed test clears the message, whoever started it
  - if:
      - condition: template
        value_template: >-
          {% set last = states('sensor.alarm_gateway_last_test') | as_datetime(none) %}
          {{ is_state('sensor.alarm_gateway_test_result', 'passed')
             and last is not none and now() - last < timedelta(days=6, hours=12) }}
    then:
      - action: notify.mobile_app_phone
        data:
          message: clear_notification
          data:
            tag: alarm-gateway-test
  - condition: trigger
    id: daily
  - condition: template
    value_template: >-
      {% set last = states('sensor.alarm_gateway_last_test') | as_datetime(none) %}
      {{ last is none or now() - last > timedelta(days=6, hours=12) }}
  - condition: template
    value_template: "{{ not is_state_attr('sensor.alarm_gateway_battery', 'power_source', 'battery') }}"
  - action: button.press
    target:
      entity_id: button.alarm_gateway_run_test
    continue_on_error: true
  - condition: template
    value_template: >-
      {% set last = states('sensor.alarm_gateway_last_test') | as_datetime(none) %}
      {{ not is_state('sensor.alarm_gateway_test_result', 'passed')
         or last is none or now() - last > timedelta(minutes=5) }}
  - action: notify.mobile_app_phone
    data:
      title: "Alarm gateway: test failed"
      message: >-
        Battery: {{ state_attr('sensor.alarm_gateway_test_result', 'battery_reason') or '–' }},
        LTE: {{ state_attr('sensor.alarm_gateway_test_result', 'lte_reason') or '–' }}
      data:
        tag: alarm-gateway-test
mode: queued
```

It asks every day, so a day Home Assistant was off is made up for the next one. A test without a result counts as a failure too.

### A speed test over the backup uplink

Speed tests normally describe the main line: the gateway runs its scheduled tests over whatever uplink is active, and that is the preferred one nearly all the time. To know what the backup delivers, press **"Run speed test over backup uplink"**, by hand or on a schedule:

```yaml
alias: Measure the backup uplink monthly
triggers:
  - trigger: time
    at: "04:30:00"
conditions:
  - condition: template
    value_template: "{{ now().day == 1 }}"
actions:
  - action: button.press
    target:
      entity_id: button.gateway_run_speed_test_over_backup_uplink
mode: single
```

The result arrives a minute or two later, with the backup as uplink, in the activity and on the page. An automation that wants to tell you listens to the event and checks the uplink:

```yaml
triggers:
  - trigger: event
    event_type: network_plus_speedtest
    event_data:
      uplink: wan_lte_failover
actions:
  - action: notify.mobile_app_phone
    data:
      title: Backup uplink measured
      message: >-
        {{ trigger.event.data.download | round(0) }} Mbit/s down,
        {{ trigger.event.data.upload | round(0) }} Mbit/s up,
        {{ trigger.event.data.ping }} ms.
      data:
        # The next result replaces this one
        tag: backup-speedtest
```

**Mind the data.** A speed test moves data at full speed for some seconds in each direction. Over a mobile backup that is a noticeable share of a data plan, typically some tens to a few hundred megabytes, on top of what the drill itself costs; the drill on the page shows the sum afterwards. The button refuses from the configured share of the data plan on, and the drill ends by itself after the configured time (*switch back after*) even if Home Assistant restarts in the middle.

### Dashboard

[The card](#the-card) shows the state at a glance. For more, native cards do: the tile for the active uplink shows the uplink's name from UniFi Network, the one below since when it carries the traffic. The conditional card appears only while the backup is active. The gauge uses the same limits as the automation. The history graph is what the latency sensor is for: one line across failovers, with the uplinks' online state underneath.

```yaml
- type: tile
  entity: sensor.gateway_active_uplink
  state_content:
    - uplink_name
- type: tile
  entity: sensor.gateway_active_uplink_since
- type: tile
  entity: sensor.gateway_internet_latency
- type: conditional
  conditions:
    - condition: state
      entity: binary_sensor.gateway_backup_uplink_active
      state: "on"
  card:
    type: tile
    entity: sensor.lte_backup_lte_data_used
    name: Backup uplink active – data plan used
    color: orange
- type: gauge
  entity: sensor.lte_backup_lte_data_used
  needle: true
  severity:
    green: 0
    yellow: 80
    red: 95
- type: history-graph
  hours_to_show: 24
  entities:
    - entity: sensor.gateway_internet_latency
    - entity: binary_sensor.gateway_wan
    - entity: binary_sensor.gateway_lte_failover_wan
- type: tile
  entity: event.gateway_internet
  state_content:
    - event_type
    - state
```

With admin features, the switch and the buttons ask before they act:

```yaml
- type: tile
  entity: switch.gateway_enforce_backup_uplink
  tap_action:
    action: toggle
    confirmation:
      text: Switch the preferred uplink off in the console?
- type: tile
  entity: button.gateway_run_speed_test
  tap_action:
    action: perform-action
    perform_action: button.press
    target:
      entity_id: button.gateway_run_speed_test
    confirmation:
      text: Start a speed test on the gateway?
- type: tile
  entity: button.gateway_run_speed_test_over_backup_uplink
  tap_action:
    action: perform-action
    perform_action: button.press
    target:
      entity_id: button.gateway_run_speed_test_over_backup_uplink
    confirmation:
      text: Switch to the backup uplink and measure it? This costs mobile data.
```

### Settings

On the page, area **Settings**; each setting is a row with its explanation behind the (i), and one save button shows while something differs from what is saved. Settings apply at once; only a changed expected link speed or entity loads the console anew, since it adds or removes a sensor or changes what the console follows.

| Setting | Default | Meaning |
|---|---|---|
| Outages until unstable | 3 | outages within the period that make an uplink unstable; 0 switches the detection off (2 to 20) |
| within | 30 min | the period in which they count (5 to 1440) |
| Stable again after | 60 min | without another outage (5 to 1440) |
| Internet counts as lost after | 3 min | every uplink offline that long (0 to 60; 0: at once) |
| Status stuck after | 30 min | how long a cellular backup reported offline must look working by its device (5 to 1440); the evidence of the gateway routing over it stays two minutes |
| Console unreachable after | 15 min | failed polls before the repair issue (5 to 1440) |
| Expected link speed, per WAN port | none | what the port should negotiate, in Mbit/s; empty or 0: not checked. Only ports the gateway reports now; one set for another port stays |
| Switch back after | 15 min | of "Enforce backup uplink" (1 to 1440) |
| Refuse from an LTE usage of | 80 % | of the data plan (1 to 100) |
| Billing day | 1 | of the LTE data plan (1 to 28) |
| Usage from entity | none | a sensor with the plan's usage this period, for example the provider's (see [LTE backup](#lte-backup)) |
| Or remaining data from entity | none | instead of the usage: a sensor with the data remaining; needs the plan's size |
| Plan size from entity | none | a sensor with the plan's size; none: the data limit set in UniFi Network (needed with the remaining data) |
| Valid for | 25 h | how long after its last report the entity's value counts (1 to 168) |
| Forecast from entity | none | a binary sensor that is on while the plan will not last; while usable it replaces the share of the plan (see [LTE backup](#lte-backup)) |
| At least left | 1000 MB | with a forecast: data the plan must still have for a switch-over (0 to 100000; 0: no minimum) |
| Show a glass break for | 5 min | how long "Glass break" stays on after one came in (1 to 1440); a sensor that is gone shows as unavailable only after it |
| New value at most every | 60 s | for each reading of an [air quality sensor](#air-quality-sensors) (0 to 3600; 0: every change) |
| Acknowledge glass breaks automatically while disarmed | off | one switch per glass-break sensor; only for glass breaks while UniFi Protect's alarm is disarmed; needs the [admin features](#admin-features-opt-in) and the [API key](#api-key-of-unifi-protect) |
| Mark "Multiple Internet Disconnections" as read | off | the notice on the dashboard of UniFi Network, within about a minute; its entry stays in the log there. Needs the [admin features](#admin-features-opt-in) |
| Add the controls | off | of the air quality sensors; needs the [admin features](#admin-features-opt-in) |
| Keep history | 365 days | of the page (1 to 3650) |

## Known limitations

- Only uplinks the gateway monitors get entities; a configured but unused WAN port has none.
- The page shows the uplink port's address. Behind another router this is a private address.
- The page's history starts with the installation and is kept per console in Home Assistant's storage, not in the recorder; a backup of Home Assistant contains it.
- The only writes are the switch "Enforce backup uplink", the two speed test buttons, the test of the SuperLink gateway and, if switched on, the controls of the air quality sensors, the acknowledgement of glass breaks and the marking of the outage notice, and only with the admin opt-in; besides them the API key of UniFi Protect, once, if you choose that in the setup dialog. A speed test runs over the active uplink; the console offers no way to pick one, which is why the backup is measured by switching the preferred uplink off.
- UniFi Protect is read only from the console that is also the gateway. If it runs on another one, for example a UniFi NVR, its devices and its alarm are missing; everything else works as without Protect. An NVR cannot be added as a console of its own, since the setup needs a gateway.
- The state of the alarm comes from UniFi Protect's official API, which does not tell who changed it. That and the last changes come from the last 90 days of Protect's event log, which names the user of UniFi Protect that made the change. If that is the one Home Assistant's UniFi Protect integration logs in with, and Home Assistant switched the same profile within 30 seconds of it, the page shows the person behind it instead, or the first automation of the chain. Otherwise the user stays, since another application may have done it. So it stays also for changes from before this version or while the integration was not running, and if the API key of the UniFi Protect integration belongs to another user than its login.
- UniFi Protect keeps no time of a gateway's test, so "Last test" and "Test result" know only the tests started from Home Assistant. The reasons of a failure are Protect's own words; none has been seen yet.
- UniFi Network marks only all critical notices as read at once. So the outage notice stays while another critical one is unread. One that arrives in the moment between reading and marking is marked with it, as is one of a category the integration does not ask for; both stay in the log.
- An air quality sensor's threshold can be changed but not removed from Home Assistant; that is done in UniFi Protect.
- Remote clients are those the console lists as connected; of VPN servers only Teleport was tested.
- Discovery covers the Dream Machines only (SSDP, in Home Assistant's network segment) and has not been tried against a real console yet; other consoles are added by their address.
- Events are derived from state changes, not from the console's event log; packet loss and "failed multiple times" are not reported.
- "<network> Internet" follows the console's configuration, it does not test the network. Tested against a console with one wired uplink and an LTE backup; two wired uplinks, a 5G backup and traffic routes with kill switch follow the configuration as UniFi Network documents it, not a test.

## Troubleshooting

- **"The console does not answer"**: check the address.
- **"The console's certificate is not trusted"**: for a certificate the console made itself, tick *Pin the certificate*; for a publicly trusted one, enter the host name it is for (see [Certificate](#certificate)).
- **The fingerprint does not match**: compare once more with the console's certificate. If it really differs, another device answers at this address; do not go on.
- **"The console rejected the username or the password"**: the user must be a local user of the console, not a UI.com account.
- **Home Assistant asks for the password although it did not change**: the console rejected the login three polls in a row. The log says why (`login rejected (401)`, a code of the console, or `session not accepted after a new login`). A single rejection, for example when the console's two-hour session expires during maintenance, is retried without asking.
- **Entities unavailable**: the console was not reachable at the last read; look at Settings → System → Logs for `network_plus`. A warning `answered with a server error … repeat 1 of 5` means the console answered with HTTP 5xx and the last state is kept for now.
- **`Cannot connect … DNS` after the console restarted, although it answers again**: the console's host name exists only in its local DNS. While the console restarts, the DNS plugin of Home Assistant OS falls back to a public resolver, which answers that the name does not exist, and Home Assistant keeps that answer for up to the zone's negative TTL (often 30 minutes or more). Restarting Home Assistant clears it; restarting the DNS plugin does not. To avoid it, enter the console's IP address as host (Reconfigure), or turn the fallback off with `ha dns options --fallback=false`.
- The diagnostics (⋮ on the integration's page → Download diagnostics) hold no address, user, password, MAC, uplink names or times and can be attached to an issue.

## Interface

### Entities

Of the gateway:

| Entity | What it shows |
|---|---|
| Binary sensor per uplink, named like the uplink in UniFi Network | Online or offline, as the gateway sees it. The attribute `status_stale` is true while the gateway reports a cellular backup offline although it works (see [Repair issues](#repair-issues)); the state stays what the gateway says. The attribute `unstable` is true while the uplink is [unstable](#uplinks-and-failover) |
| Binary sensor "Backup uplink active" | On while another uplink than the preferred one carries the traffic. The attribute `drill` is true while that is on purpose: from "Enforce backup uplink" switching the preferred uplink off until the gateway routes over it again, also while the uplink is on its way back (at most five minutes after the switch-back) |
| Sensor "Active uplink" | `wan`, `wan2`, `wan_lte_failover`, …; the attribute `uplink_name` holds the name set in UniFi Network. The attributes `uplinks` (`key`, `name`, `entity_id` of the uplink's binary sensor, `preferred`, `cellular`) and `networks` (`name`, `entity_id` of the network's binary sensor) list what a dashboard would show; an `entity_id` is empty while that sensor is disabled or removed. Both are not recorded. The attribute `internet_lost` is true while the [internet is lost](#uplinks-and-failover) |
| Sensor "Active uplink since" | When the active uplink took over: the last failover or return in the history, or a later switch to or from a cellular backup as the gateway reports it. Unknown while neither knows one. Unlike "last changed", it survives a restart of Home Assistant |
| Sensor "Internet latency" | Latency on the uplink that carries the traffic, one series across failovers; attribute `uplink` (the key of that uplink) |
| Event "Internet" | `failover`, `restored`, `brief_failover`, `uplink_down`, `uplink_up`, `public_ip_changed`, `drill_completed`, `status_stale`, `uplink_unstable`, `uplink_stable`, `internet_lost`, `internet_restored` |
| Binary sensor "<network> Internet", per local network | On while the network reaches the internet over the uplink that carries it now, see [Internet per network](#internet-per-network); attribute `uplinks` |
| Binary sensor "<uplink> link slower than expected" | Only with an expected link speed in the settings: on while the port negotiated less than that, or half duplex. A link that is down is not slow; the sensor is unknown then. Attributes `link_speed`, `expected_speed` (Mbit/s) and `full_duplex` |

With the admin opt-in, for administrators and automations only:

| Entity | What it does |
|---|---|
| Switch "Enforce backup uplink" | On switches the preferred uplink off in the console; attributes `enforced_since` and `auto_off_at` while on |
| Binary sensor "Protect connection" (diagnostic) | Whether UniFi Protect answers; only on a console where it was readable once. A rejected login leaves it as it was |
| Button "Run speed test" | Starts a speed test over the active uplink |
| Button "Run speed test over backup uplink" | Measures the backup; attribute `in_progress` |
| Button "Run test", of a SuperLink gateway | Tests its battery and modem, as "Run Test" in UniFi Protect; the press returns with the result. Refuses while Protect does not reach the gateway, while it runs on its battery and while a test is running |
| Sensor "Test result", of a SuperLink gateway | `passed` or `failed`, of the last test from here; attributes `battery_reason`, `lte_reason` and `lte_state`, as Protect names them |
| Sensor "Last test", of a SuperLink gateway | When that test ended |

Of an LTE backup device:

| Entity | What it shows |
|---|---|
| Sensor "LTE data used" | Share of the data plan used this month (or billing period, see below), in percent. Unknown while the limit is turned off and no entity reports the plan's size. With a billing day: attribute `month_percent` (the console's share of the calendar month). With an entity for the usage: attribute `source` |
| Sensor "LTE data this month" | Bytes used this month, as the console counts them; the monthly drop is the reset. With a billing day: the bytes of the billing period, attribute `month_bytes` (the console's monthly counter). With an entity for the usage: its value while it counts, attributes `source`, `console_bytes`, `external_reported_at`, `external_problem` (see [LTE backup](#lte-backup)) |
| Sensor "LTE data limit" (diagnostic) | The data plan set in UniFi Network, or the size an entity reports; attribute `warning_bytes` is the warning limit. Unknown while the limit is turned off and no entity reports the size. With an entity for the usage: attribute `source` |
| Sensor "LTE signal" (diagnostic, disabled) | RSSI in dBm; attribute `rsrp` |
| Binary sensor "SIM problem" | On while the SIM keeps the device from connecting: a PIN the device could not verify, or no PIN tries left (the SIM wants its PUK). Attributes `state` and `pin_tries_left` |

Of a SuperLink gateway in UniFi Protect:

| Entity | What it shows |
|---|---|
| Sensor "Battery" (diagnostic) | Charge in percent; attributes `charging` and `power_source` (as Protect names it, for example `poe`) |
| Sensor "LTE signal" (diagnostic) | RSRP in dBm, closer to zero is better; attribute `percent` |

Of a SuperLink glass-break sensor in UniFi Protect:

| Entity | What it shows |
|---|---|
| Binary sensor "Glass break" | On for five minutes (setting *Show a glass break for*) after a glass break came in; attribute `last_break`, which stays after it was acknowledged in Protect |

Of an UP-AirQuality sensor in UniFi Protect, as far as it reports them:

| Entity | What it shows |
|---|---|
| Sensors "AQI", "CO2", "PM1.0", "PM2.5", "PM4.0", "PM10", "TVOC index", "VOC index", "NOx index", "Vape index", "Temperature", "Humidity" | The reading; attribute `status` (Protect's rating) |
| Binary sensor "Vape detected" | On while Protect detects vaping |
| Binary sensors "<reading> outside safe zone" | On while the reading is outside the safe zone set in Protect; attributes `low` and `high` |
| Sensor "Firmware version", binary sensor "Firmware update available" (diagnostic) | The installed firmware, and whether Protect has a newer one |
| Numbers "LED brightness", "Night mode brightness", "Vape sensitivity", "<reading> low threshold", "<reading> high threshold" (thresholds disabled) | With the controls: 0 to 100, the thresholds within what the sensor measures |
| Select "LED metric" | With the controls: what the LED ring shows, air quality or CO2 |
| Switches "Status light", "Night mode", "<reading> events" | With the controls |

### Events

| Event | Data |
|---|---|
| Event entity "Internet" | `failover`, `restored` (`from_uplink`, `to_uplink` and their names), `brief_failover` (`at`), `uplink_down`, `uplink_up` (`uplink`, `uplink_name`), `public_ip_changed` (`uplink`, `uplink_name`, `family`, `address`, `previous`; the last two not recorded), `drill_completed` (`started_at`, `failover_seconds`, `restore_seconds`, `data_used_bytes`, the step times `on_backup_at`, `switched_back_at`, `back_at`, and for a speed test over the backup `speedtest` true with `result_at`, `download`, `upload`, `ping` and `error`), `status_stale` (`uplink`, `uplink_name`, `evidence`: `carried` or `device`), `uplink_unstable` (`uplink`, `uplink_name`, `outages`, `window_minutes`, `since`), `uplink_stable` (`uplink`, `uplink_name`, `outages`, `unstable_minutes`), `internet_lost` (`since`), `internet_restored` (`since`, `seconds`) |
| Bus event `network_plus_speedtest` | `download`, `upload` (Mbit/s), `ping` (ms), `last_run`, `uplink`, `uplink_name`, `gateway`, `entry_id` |
| Bus event `network_plus_drill` | as `drill_completed`, with `gateway` and `entry_id` |

### WebSocket command

`network_plus/overview` (administrators only), optional `entry_id`: the consoles, the chosen one's uplinks, LTE backup, remote clients, the devices in UniFi Protect (`protect`, null without Protect or while it cannot be read) and history. The page reads it every 30 seconds while it is open. `network_plus/about` (administrators only): the integration's `version`, for the line at the bottom of the page. `network_plus/settings` (administrators only), `entry_id`: every setting with `value`, `default`, `min`, `max`, the expected link speed per WAN port, and `entities` (the entity settings, an entity ID or none). `network_plus/start_backup_speedtest` (administrators only), `entry_id`: starts the speed test over the backup uplink as its button does; a refusal comes back as error `refused` with the button's message. `network_plus/test_gateway` (administrators only), `entry_id`, `gateway` (its `id` in `protect`): tests a SuperLink gateway as its button does and answers when it is done, or with error `refused`. The overview carries the running or last test as `backup_test`: the attributes of its drill (below), `started_at`, `ended_at` (none while it runs), `error` (`no_failover`, `no_result`, `no_return`, `cancelled` or `error`) and `message`. `network_plus/save_settings` (administrators only), `entry_id`, `settings` (name → number, or a sensor's entity ID for an entity setting; a speed of 0 or none, or an empty entity, removes it): checks every value against its limits and keeps them; a changed expected link speed or entity loads the console anew. The overview's LTE backup carries `source`, `console_bytes` and `external` (`entity_id`, `reported_at`, `problem`, `total`; none without an entity set).

## Installation

Network Plus is part of the official catalog of the [Home Assistant Marketplace](https://www.home-assistant.io/integrations/marketplace/): you find it there by its name, with nothing to add first. There are three ways to install it, and each one is complete in itself. All need Home Assistant 2026.12 or later.

You need a UniFi OS console with a gateway (Dream Machine, Cloud Gateway, UXG) and UniFi Network 10, and a local user of the console; the read-only role is enough. Accounts of UI.com do not work. Developed against a Dream Machine SE with UniFi Network 10.

### Easy installation

Through the search in the Marketplace, the way for almost everyone.

1. Open **Settings → Marketplace** and search for **Network Plus**.
2. Install it and restart Home Assistant.
3. **Settings → Devices & services → Add integration → Network Plus.**

### Alternative installation

By the link of the repository, if the search does not show Network Plus.

1. Open **Settings → Marketplace → Add from link** (top right), enter `https://github.com/n-schilling/ha-network-plus` as GitHub link and add it. This asks you to connect GitHub once.
2. Install **Network Plus** and restart Home Assistant.
3. **Settings → Devices & services → Add integration → Network Plus.**

### Pre-releases

A version like `1.0.0b1` is there to be tried out and is not offered by itself. To get it as an update, enable and switch on the entity **Pre-release** of Network Plus under **Settings → Devices & services → Marketplace**; switched off again, only finished releases are offered.

### Fully manual installation

Without the Marketplace, by copying the files yourself. Home Assistant then does not tell you about new versions: to update, repeat steps 1 to 4 with the newer release.

1. Open the [latest release](https://github.com/n-schilling/ha-network-plus/releases/latest) and download **Source code (zip)**.
2. Unpack it. Inside is the folder `custom_components/network_plus`.
3. Copy the folder `network_plus` into the `custom_components` folder of your configuration directory, the one that holds `configuration.yaml`, so that it ends up as `custom_components/network_plus`. Create `custom_components` if it does not exist yet.
4. Restart Home Assistant.
5. **Settings → Devices & services → Add integration → Network Plus.**

### Discovery

A Dream Machine (Dream Machine, Pro, SE, Pro Max) announces itself in the network, and Home Assistant offers it under **Settings → Devices & services** as *Discovered* once Network Plus is installed. **Add** opens the same form as above with the address filled in. A console already set up is not offered again. If it was set up at an IP address and announces another one, the entry takes the new address by itself, but only when the entry checks the certificate (*Verify the certificate* with a trusted certificate, or *Pin the certificate*) and the console at the new address passes that check and has the same gateway: any device in the network could announce itself as the console, and the passwords never go to an address that was not checked. Without a certificate check, and for a host name (the certificate is for it), the entry stays as it is; change the address with Reconfigure. Other consoles (Cloud Gateway, UXG) and consoles in another network segment than Home Assistant are added by their address as above. The discovery follows the announcements Home Assistant's own UniFi discovery matches for these models; it has not been tried against a real console yet.

### Installation parameters

| Parameter | Description |
|---|---|
| Host | IP address or host name of the console, for example 192.168.1.1. |
| Username | A local user of the console. Create one under UniFi OS → Admins & Users with local access only and the read-only role for the Network application, and for Protect if you want the [alarm gateway](#alarm-gateway-and-glass-break-sensors) or the [air quality sensors](#air-quality-sensors); accounts of UI.com do not work. |
| Password | The password of that user. |
| Verify the certificate | On by default: the certificate needs a chain the system trusts. Off accepts any certificate; see [Certificate](#certificate). |
| Pin the certificate | Off by default. For a console with a certificate of its own: a second step asks for its fingerprint, and only that certificate is accepted. Not for a certificate that is renewed regularly. |
| Use admin features | Off by default. On, a second dialog asks for the admin credentials for the switch "Enforce backup uplink" and the two speed test buttons, and for the controls of the air quality sensors if they are switched on; see [Admin features](#admin-features-opt-in). |
| API key | Asked only if the console runs UniFi Protect: your own key, one Network Plus creates once, or none; see [API key of UniFi Protect](#api-key-of-unifi-protect). |

The entry is named after the gateway. Reconfigure changes the address, the user, the certificate settings, the admin opt-in or the API key; when the read-only password changes, Home Assistant asks for the new one. Everything else is set on the page under [Settings](#settings); the integration has no options dialog.

### Removal

**Settings → Devices & services → Network Plus → ⋮ → Delete** removes the console, its devices and entities and its history; the page goes with the last console. Then remove the integration in the Marketplace and restart. After a fully manual installation, delete the folder `custom_components/network_plus` instead and restart. An API key Network Plus created stays valid until you delete it in the console under Integrations. Nothing else is left on the console: without the admin opt-in the integration never writes to it, and with it the switch only changes the WAN type of the preferred uplink, which it restores when switched off, and the controls of the air quality sensors change the settings you set with them, which stay.

## Development

```bash
uv venv --python 3.14 && uv pip install -r requirements_test.txt \
  -c "https://raw.githubusercontent.com/home-assistant/core/$(sed -n 's/^pytest-homeassistant==//p' requirements_test.txt)/homeassistant/package_constraints.txt"
scripts/check.sh
```

`scripts/check.sh` runs what CI runs: ruff, the changelog check, the translation checks (English as `strings.json`, every language with every text), the link check of the documents, mypy, the tests with their coverage threshold (100 %), the page checks and hassfest in Docker. CI also runs the HACS check. The page check is not part of CI: run `scripts/check.sh` before a release that changes the page.

The page checks start two made-up consoles (HTTPS on 127.0.0.1 with their own certificates) and a throwaway Home Assistant, reachable from this machine only, add the consoles through the config flow (one pinned, one with the check off), and drive the page in a headless browser (every page in Home Assistant's frame with its four areas, the page's own tab, stamp, refresh and the integration button; old addresses, the console in the address and a change of the query alone; every (i); an unknown console as one error line; a console not loaded; numbers with a decimal comma and in German; refresh; the version line on the first page of the settings; the settings saved, kept and refused out of their limits; phone width, dark mode; no page and no admin writes for non-administrators), then stop Home Assistant again. They need their own environment:

```bash
uv venv --python 3.14 .venv-panel && uv pip install --python .venv-panel/bin/python -r requirements_panel.txt \
  -c "https://raw.githubusercontent.com/home-assistant/core/$(sed -n 's/^homeassistant==//p' requirements_panel.txt)/homeassistant/package_constraints.txt"
```

They use an installed Google Chrome, otherwise Playwright's Chromium (`.venv-panel/bin/python -m playwright install chromium`). The same run opens a dashboard with the card as a user without administrator rights. The pictures in this README come from it:

```bash
.venv-panel/bin/python -I scripts/panel/check_panel.py --screenshots docs/screenshots
```

A full run takes about two minutes; each check prints its time. While working on one part, `--only` runs just the checks whose name holds a text (repeatable), for example `--only Settings`. The wait for a stuck backup status is shortened to a few seconds for these checks (two minutes live).

[ARCHITECTURE.md](ARCHITECTURE.md) explains the data sources, the push/poll design, the decisions taken on purpose and what is not verified yet.

Releases: CI runs on `dev`; once it is green, push that commit to `main`. CI does not run again there: the release workflow checks that CI passed for the commit, then tags the version from `manifest.json` and publishes a GitHub release with its CHANGELOG section; the Marketplace offers it as an update. A pre-release has a version like `1.0.0b1` and comes from `dev`: once CI is green, run the workflow **Release** by hand on `dev`.

## License

[Apache 2.0](LICENSE)
