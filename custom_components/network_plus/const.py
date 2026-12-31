"""Constants for Network Plus."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from typing import Any, Final

DOMAIN: Final = "network_plus"

# The UniFi Network site; consoles with one site call it "default".
SITE: Final = "default"

# The websocket pushes the gateway about once a second. Polling only catches
# what the websocket missed (reconnects, restarts) and refreshes the uplink names.
UPDATE_INTERVAL: Final = timedelta(seconds=60)

# The console's client history lists every client it ever saw; read for the
# known remote clients, which change rarely, so not with every poll
CLIENT_HISTORY_INTERVAL: Final = timedelta(minutes=15)

# UniFi Protect is polled like the uplinks: its last answer counts for this long
# when a read fails. A console that never handed anything out (no Protect, or a
# user who may not read it) is asked again only after the longer time.
PROTECT_MAX_AGE: Final = timedelta(minutes=3)
PROTECT_RETRY_INTERVAL: Final = timedelta(minutes=5)
# The longest wait before Protect's websocket connects again, in seconds
PROTECT_RECONNECT_MAX: Final = 60.0
# The pause after a write to Protect, in seconds
PROTECT_WRITE_GAP: Final = 1.0

# In front of the MAC in the identifier of a device read from UniFi Protect
PROTECT_PREFIX: Final = "protect_"

# Waiting time before the websocket connects again, doubled per failure.
RECONNECT_MIN: Final = 5.0
RECONNECT_MAX: Final = 300.0

# Optional: the SHA-256 fingerprint of the console's own certificate, as hex,
# pinned once an administrator entered it. With it only that certificate is
# taken; without it the certificate check (on by default) decides. The form
# asks with "pin_certificate", which is not stored.
CONF_CERT_FINGERPRINT: Final = "certificate_fingerprint"
CONF_PIN_CERTIFICATE: Final = "pin_certificate"

# Admin features: an explicit opt-in with its own credentials, kept apart
# from the read-only ones. Without them the integration never writes.
CONF_USE_ADMIN: Final = "use_admin"
CONF_ADMIN_USERNAME: Final = "admin_username"
CONF_ADMIN_PASSWORD: Final = "admin_password"
# A key of UniFi Protect's official API, only to read whether its alarm is armed
CONF_PROTECT_API_KEY: Final = "protect_api_key"
# Whether that key was created as the admin user: then it goes with the admin features
CONF_PROTECT_KEY_ADMIN: Final = "protect_api_key_admin"

# While the backup is enforced: the WAN type to restore and when it started
CONF_ENFORCED_WAN_TYPE: Final = "enforced_wan_type"
CONF_ENFORCED_AT: Final = "enforced_at"

# Options of the "Enforce backup" switch
CONF_AUTO_OFF_MINUTES: Final = "auto_off_minutes"
CONF_LTE_LIMIT_PERCENT: Final = "lte_limit_percent"
DEFAULT_AUTO_OFF_MINUTES: Final = 15
DEFAULT_LTE_LIMIT_PERCENT: Final = 80

# Option: the day of the month on which the mobile plan starts a new data
# period. On the 1st the console's monthly counter fits; on another day the
# integration adds up the console's daily reports.
CONF_LTE_BILLING_DAY: Final = "lte_billing_day"
DEFAULT_LTE_BILLING_DAY: Final = 1
# How long the daily reports are taken as read: closed days do not change,
# but the console rolls up the last hours of a day a while after midnight
LTE_REPORTS_MAX_AGE: Final = timedelta(hours=1)

# Settings: another entity that reports the data plan's usage (for example
# read from the provider), or one with the data remaining, and one with the
# plan's size (optional beside the usage, needed beside the remaining data:
# used = size - remaining). The provider counts every device on the plan,
# the console only its own traffic. The usage is taken while the values are
# numbers with a data size unit, reported within the hours of the last
# setting and in the current billing period; otherwise the console's counter
# stands in.
CONF_LTE_USAGE_ENTITY: Final = "lte_usage_entity"
CONF_LTE_REMAINING_ENTITY: Final = "lte_remaining_entity"
CONF_LTE_TOTAL_ENTITY: Final = "lte_total_entity"
CONF_LTE_EXTERNAL_MAX_HOURS: Final = "lte_external_max_hours"
DEFAULT_LTE_EXTERNAL_MAX_HOURS: Final = 25
# Settings: a binary sensor that is on while the data plan will not last
# until the period's end (a forecast, for example from the provider's data).
# While it is set and usable, it replaces the share of the plan in the guard
# of "Enforce backup uplink"; a switch-over then also needs this much data
# left (MB, 0: no minimum). The console's own data limit still counts by
# share: the console cuts the backup off at it, whatever the plan says.
CONF_LTE_FORECAST_ENTITY: Final = "lte_forecast_entity"
CONF_LTE_MIN_REMAINING_MB: Final = "lte_min_remaining_mb"
DEFAULT_LTE_MIN_REMAINING_MB: Final = 1000
ENTITY_SETTINGS: Final = (
    CONF_LTE_USAGE_ENTITY,
    CONF_LTE_REMAINING_ENTITY,
    CONF_LTE_TOTAL_ENTITY,
    CONF_LTE_FORECAST_ENTITY,
)
# The domain each entity setting takes; the others take a sensor
ENTITY_SETTING_DOMAINS: Final = {CONF_LTE_FORECAST_ENTITY: "binary_sensor"}

# The WAN type the console uses for an uplink that is switched off
WAN_TYPE_DISABLED: Final = "disabled"

# Waiting times of the speed test over the backup uplink, in seconds: live,
# the failover took about 15 s and a speed test well under a minute
FAILOVER_TIMEOUT: Final = 90.0
RESULT_TIMEOUT: Final = 180.0

# The last backup drill (the preferred uplink switched off on purpose), kept
# in the entry so a restart neither forgets it nor loses a running one
CONF_DRILL: Final = "drill"

# The uplink the last speed test ran over, by the test's run time, kept in the
# entry: the gateway names the interface only for a while after the test
CONF_SPEEDTEST_UPLINK: Final = "speedtest_uplink"

# The last test of each alarm gateway by MAC, kept in the entry: Protect tells
# the result once, in its answer, and keeps no time
CONF_GATEWAY_TESTS: Final = "gateway_tests"

# The last glass breaks of each sensor by MAC, oldest first, kept in the entry:
# Protect has only the last one, and drops it when it is acknowledged there
CONF_GLASS_BREAKS: Final = "glass_breaks"
GLASS_BREAKS_KEPT: Final = 20
# How far back Protect's event log is asked for them, once per start
GLASS_BREAKS_LOOK_BACK: Final = timedelta(days=90)

# How far back Protect's event log is asked for who armed the alarm at the start.
# After that only from the last read on, with an overlap for clocks that differ
ARM_LOOK_BACK: Final = timedelta(days=90)
ARM_OVERLAP: Final = timedelta(hours=1)
ARM_CHANGES_KEPT: Final = 500
ARM_CHANGES_SHOWN: Final = 5
# Who in Home Assistant made the newest of these changes, by the ID of their event,
# kept in the entry: Protect knows only the user Home Assistant logs in with
CONF_ARM_ORIGINS: Final = "arm_origins"
ARM_ORIGINS_KEPT: Final = 50

# After the switch turned the preferred uplink on again, the gateway takes up to
# two minutes to route over it (live: 15 to 100 s). That long the backup still
# counts as switched on on purpose; a backup that carries on after it does not
DRILL_RETURN_GRACE: Final = timedelta(minutes=5)

# Events on the bus for every finished speed test and every completed backup
# drill; the logbook describes them, the page keeps them in its history
EVENT_SPEEDTEST: Final = "network_plus_speedtest"
EVENT_DRILL: Final = "network_plus_drill"

# The history of the page: one store per console, saved this many seconds
# after a change; entries older than the option are dropped
HISTORY_STORAGE_KEY: Final = "network_plus.history.{entry_id}"
HISTORY_SAVE_DELAY: Final = 10
CONF_HISTORY_DAYS: Final = "history_days"
DEFAULT_HISTORY_DAYS: Final = 365
# The log of the writes to the console keeps no more than this many lines
ACTIONS_KEPT: Final = 1000

# The page in the sidebar, for administrators
PANEL_URL_PATH: Final = "network-plus"
PANEL_ELEMENT: Final = "network-plus-panel"
PANEL_ICON: Final = "mdi:wan"
PANEL_TITLE: Final = "Network Plus"
FRONTEND_URL_BASE: Final = "/network_plus"
PANEL_FILENAME: Final = "network-plus-panel.js"

# The dashboard card, for every user
CARD_FILENAME: Final = "network-plus-card.js"

# Options: the link speed a WAN port should negotiate, in Mbit/s, by network group
EXPECTED_SPEED_OPTIONS: Final[dict[str, str]] = {
    "WAN": "expected_speed_wan",
    "WAN2": "expected_speed_wan2",
    "WAN3": "expected_speed_wan3",
    "WAN4": "expected_speed_wan4",
}
MAX_EXPECTED_SPEED: Final = 100_000

# A server error of the console (5xx; seen live: a 502 of the Network
# application for a minute at night) keeps the last state: the poll is
# repeated up to SERVER_ERROR_RETRIES times, waiting SERVER_ERROR_DELAY longer
# each time (1, 2, 3, 4, 5 minutes), before the entities become unavailable
SERVER_ERROR_RETRIES: Final = 5
SERVER_ERROR_DELAY: Final = timedelta(minutes=1)

# Setting: minutes of failed polls after which a repair issue says the console
# is unreachable; a poll runs every UPDATE_INTERVAL
CONF_UNREACHABLE_MINUTES: Final = "unreachable_minutes"
DEFAULT_UNREACHABLE_MINUTES: Final = 15

# Consecutive polls with a rejected login before the password is asked for: a
# console in maintenance or a session edge case rejects a login once in a while
AUTH_FAILURES_FOR_REAUTH: Final = 3

# How long a cellular backup the gateway reports offline must look working
# before the integration calls the gateway's status stuck: by its device
# alone, or while the gateway routes over it. The status and the active
# uplink change a few seconds apart when a backup really fails.
# The first is a setting, in minutes.
CONF_STALE_STATUS_MINUTES: Final = "stale_status_minutes"
DEFAULT_STALE_STATUS_MINUTES: Final = 30
STALE_CARRIED_DELAY: Final = timedelta(minutes=2)

# Settings of the detection of an unstable uplink: this many outages within
# the window make it unstable (0: no detection), and it is stable again after
# the quiet time without an outage
CONF_UNSTABLE_OUTAGES: Final = "unstable_outages"
DEFAULT_UNSTABLE_OUTAGES: Final = 3
CONF_UNSTABLE_WINDOW_MINUTES: Final = "unstable_window_minutes"
DEFAULT_UNSTABLE_WINDOW_MINUTES: Final = 30
CONF_STABLE_AFTER_MINUTES: Final = "stable_after_minutes"
DEFAULT_STABLE_AFTER_MINUTES: Final = 60

# Setting: minutes every uplink must be offline before the internet counts as lost
CONF_INTERNET_LOST_MINUTES: Final = "internet_lost_minutes"
DEFAULT_INTERNET_LOST_MINUTES: Final = 3

# Setting: minutes a glass break shows. Protect has only its time, no state that ends
CONF_GLASS_BREAK_MINUTES: Final = "glass_break_minutes"
DEFAULT_GLASS_BREAK_MINUTES: Final = 5

# Seconds to wait before each look whether Protect took an acknowledgement it did not answer
CLEAR_CHECK_DELAYS: Final = (0, 5, 5)

# Setting per glass-break sensor, by its MAC: acknowledge a glass break in Protect
# by itself if the alarm was disarmed; needs the admin features on top
CLEAR_GLASS_BREAK_PREFIX: Final = "clear_glass_break_"

# Setting: seconds between two values of an air quality reading (0: every
# change); the newest value follows once they have passed
CONF_AIR_INTERVAL: Final = "air_interval_seconds"
DEFAULT_AIR_INTERVAL: Final = 60

# Setting: add the controls of the air quality sensors (LEDs, night mode,
# thresholds); needs the admin features on top
CONF_AIR_CONTROLS: Final = "air_controls"

# Setting: mark UniFi Network's notice about repeated outages as read by itself;
# needs the admin features on top
CONF_CLEAR_OUTAGE_NOTICE: Final = "clear_outage_notice"
OUTAGE_NOTICE_EVENT: Final = "NETWORK_WAN_FAILED_MULTIPLE_TIMES"
SWITCH_SETTINGS: Final = (CONF_AIR_CONTROLS, CONF_CLEAR_OUTAGE_NOTICE)
# How long nothing is acknowledged by itself after the console refused the admin
# user: a rejected login counts towards the console's limit
REFUSED_PAUSE: Final = timedelta(hours=1)

# The settings of the page with their default and their limits (minimum,
# maximum); the expected link speeds per WAN port come on top. A setting with
# a minimum above 0 that also takes 0 (off) is listed in SETTINGS_ZERO_OFF.
SETTINGS: Final[dict[str, tuple[int, int, int]]] = {
    CONF_UNSTABLE_OUTAGES: (DEFAULT_UNSTABLE_OUTAGES, 2, 20),
    CONF_UNSTABLE_WINDOW_MINUTES: (DEFAULT_UNSTABLE_WINDOW_MINUTES, 5, 1440),
    CONF_STABLE_AFTER_MINUTES: (DEFAULT_STABLE_AFTER_MINUTES, 5, 1440),
    CONF_INTERNET_LOST_MINUTES: (DEFAULT_INTERNET_LOST_MINUTES, 0, 60),
    CONF_STALE_STATUS_MINUTES: (DEFAULT_STALE_STATUS_MINUTES, 5, 1440),
    CONF_UNREACHABLE_MINUTES: (DEFAULT_UNREACHABLE_MINUTES, 5, 1440),
    CONF_AUTO_OFF_MINUTES: (DEFAULT_AUTO_OFF_MINUTES, 1, 1440),
    CONF_LTE_LIMIT_PERCENT: (DEFAULT_LTE_LIMIT_PERCENT, 1, 100),
    CONF_LTE_BILLING_DAY: (DEFAULT_LTE_BILLING_DAY, 1, 28),
    CONF_LTE_EXTERNAL_MAX_HOURS: (DEFAULT_LTE_EXTERNAL_MAX_HOURS, 1, 168),
    CONF_LTE_MIN_REMAINING_MB: (DEFAULT_LTE_MIN_REMAINING_MB, 0, 100_000),
    CONF_HISTORY_DAYS: (DEFAULT_HISTORY_DAYS, 1, 3650),
    CONF_GLASS_BREAK_MINUTES: (DEFAULT_GLASS_BREAK_MINUTES, 1, 1440),
    CONF_AIR_INTERVAL: (DEFAULT_AIR_INTERVAL, 0, 3600),
}
SETTINGS_ZERO_OFF: Final = frozenset({CONF_UNSTABLE_OUTAGES})


def setting(options: Mapping[str, Any], key: str) -> int:
    """Return the setting ``key`` from the entry's options, else its default."""
    return int(options.get(key, SETTINGS[key][0]))


# Repair issues
ISSUE_UNREACHABLE: Final = "console_unreachable"
ISSUE_LTE_LIMIT: Final = "lte_limit_disabled"
ISSUE_ADMIN: Final = "admin_not_allowed"
ISSUE_STATUS_STALE: Final = "uplink_status_stale"
