// Network Plus panel: the page in the sidebar where administrators see the
// uplinks of their consoles now, the switches between them, the speed tests,
// the backup drills, the remote sessions and the alarm's devices. Everything comes from the
// integration over the WebSocket API.
//
// The page is built as STANDARD.md §7 describes it (reference: BLE Floorplan):
// Home Assistant's frame for pages with tabs (hass-tabs-subpage), with the
// page's five areas (Uplinks, Tests, Remote, Protect, Settings) as tabs in the
// header, at the bottom on a narrow screen; the pages of an area
// as Home Assistant's tabs (ha-tab-group) below it. At the
// end of the header: the stamp, refresh and the button to Home Assistant's page
// of the integration. Explanations sit behind an (i) (ha-icon-button with
// ha-tooltip), errors read one line by their kind, numbers follow the number
// format of the user's profile. Colours, fonts and spacing only through Home
// Assistant's variables. The area Settings holds the settings of the console as
// Home Assistant's rows, one save button for all (STANDARD.md §7 "Settings").
// The setup itself is Home Assistant's (add, reconfigure), so the first page of
// Settings is the setup overview: the version line sits at its bottom only.

const DOMAIN = "network_plus";
const PANEL_PATH = "/network-plus";
// Home Assistant's own page of the integration, behind the button at the end of the header
const INTEGRATION_PATH = `/config/integrations/integration/${DOMAIN}`;
// The page asks again this often while it is open (ms)
const REFRESH = 30000;

if (!customElements.get("network-plus-panel")) {
  const MDI = {
    refresh: "M17.65,6.35C16.2,4.9 14.21,4 12,4A8,8 0 0,0 4,12A8,8 0 0,0 12,20C15.73,20 18.84,17.45 19.73,14H17.65C16.83,16.33 14.61,18 12,18A6,6 0 0,1 6,12A6,6 0 0,1 12,6C13.66,6 15.14,6.69 16.22,7.78L13,11H20V4L17.65,6.35Z",
    // mdi:cog-outline
    integration: "M12,8A4,4 0 0,1 16,12A4,4 0 0,1 12,16A4,4 0 0,1 8,12A4,4 0 0,1 12,8M12,10A2,2 0 0,0 10,12A2,2 0 0,0 12,14A2,2 0 0,0 14,12A2,2 0 0,0 12,10M10,22C9.75,22 9.54,21.82 9.5,21.58L9.13,18.93C8.5,18.68 7.96,18.34 7.44,17.94L4.95,18.95C4.73,19.03 4.46,18.95 4.34,18.73L2.34,15.27C2.21,15.05 2.27,14.78 2.46,14.63L4.57,12.97L4.5,12L4.57,11L2.46,9.37C2.27,9.22 2.21,8.95 2.34,8.73L4.34,5.27C4.46,5.05 4.73,4.96 4.95,5.05L7.44,6.05C7.96,5.66 8.5,5.32 9.13,5.07L9.5,2.42C9.54,2.18 9.75,2 10,2H14C14.25,2 14.46,2.18 14.5,2.42L14.87,5.07C15.5,5.32 16.04,5.66 16.56,6.05L19.05,5.05C19.27,4.96 19.54,5.05 19.66,5.27L21.66,8.73C21.79,8.95 21.73,9.22 21.54,9.37L19.43,11L19.5,12L19.43,13L21.54,14.63C21.73,14.78 21.79,15.05 21.66,15.27L19.66,18.73C19.54,18.95 19.27,19.04 19.05,18.95L16.56,17.95C16.04,18.34 15.5,18.68 14.87,18.93L14.5,21.58C14.46,21.82 14.25,22 14,22H10M11.25,4L10.88,6.61C9.68,6.86 8.62,7.5 7.85,8.39L5.44,7.35L4.69,8.65L6.8,10.2C6.4,11.37 6.4,12.64 6.8,13.8L4.68,15.36L5.43,16.66L7.86,15.62C8.63,16.5 9.68,17.14 10.87,17.38L11.24,20H12.76L13.13,17.39C14.32,17.14 15.37,16.5 16.14,15.62L18.57,16.66L19.32,15.36L17.2,13.81C17.6,12.64 17.6,11.37 17.2,10.2L19.31,8.65L18.56,7.35L16.15,8.39C15.38,7.5 14.32,6.86 13.12,6.62L12.75,4H11.25Z",
    // mdi:information-outline, the (i)
    info: "M11,9H13V7H11M12,20C7.59,20 4,16.41 4,12C4,7.59 7.59,4 12,4C16.41,4 20,7.59 20,12C20,16.41 16.41,20 12,20M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2M11,17H13V11H11V17Z",
    // The areas: mdi:wan, mdi:speedometer, mdi:remote-desktop, mdi:shield-home, mdi:cog
    cog: "M12,15.5A3.5,3.5 0 0,1 8.5,12A3.5,3.5 0 0,1 12,8.5A3.5,3.5 0 0,1 15.5,12A3.5,3.5 0 0,1 12,15.5M19.43,12.97C19.47,12.65 19.5,12.33 19.5,12C19.5,11.67 19.47,11.34 19.43,11L21.54,9.37C21.73,9.22 21.78,8.95 21.66,8.73L19.66,5.27C19.54,5.05 19.27,4.96 19.05,5.05L16.56,6.05C16.04,5.66 15.5,5.32 14.87,5.07L14.5,2.42C14.46,2.18 14.25,2 14,2H10C9.75,2 9.54,2.18 9.5,2.42L9.13,5.07C8.5,5.32 7.96,5.66 7.44,6.05L4.95,5.05C4.73,4.96 4.46,5.05 4.34,5.27L2.34,8.73C2.21,8.95 2.27,9.22 2.46,9.37L4.57,11C4.53,11.34 4.5,11.67 4.5,12C4.5,12.33 4.53,12.65 4.57,12.97L2.46,14.63C2.27,14.78 2.21,15.05 2.34,15.27L4.34,18.73C4.46,18.95 4.73,19.03 4.95,18.95L7.44,17.94C7.96,18.34 8.5,18.68 9.13,18.93L9.5,21.58C9.54,21.82 9.75,22 10,22H14C14.25,22 14.46,21.82 14.5,21.58L14.87,18.93C15.5,18.67 16.04,18.34 16.56,17.94L19.05,18.95C19.27,19.03 19.54,18.95 19.66,18.73L21.66,15.27C21.78,15.05 21.73,14.78 21.54,14.63L19.43,12.97Z",
    // mdi:arrow-left, back to the list
    back: "M20,11V13H8L13.5,18.5L12.08,19.92L4.16,12L12.08,4.08L13.5,5.5L8,11H20Z",
    // mdi:chevron-right, a row that opens its page
    next: "M8.59,16.58L13.17,12L8.59,7.41L10,6L16,12L10,18L8.59,16.58Z",
    // mdi:content-save, the save button
    save: "M15,9H5V5H15M12,19A3,3 0 0,1 9,16A3,3 0 0,1 12,13A3,3 0 0,1 15,16A3,3 0 0,1 12,19M17,3H5C3.89,3 3,3.9 3,5V19A2,2 0 0,0 5,21H19A2,2 0 0,0 21,19V7L17,3Z",
    wan: "M12,2A8,8 0 0,0 4,10C4,14.03 7,17.42 11,17.93V19H10A1,1 0 0,0 9,20H2V22H9A1,1 0 0,0 10,23H14A1,1 0 0,0 15,22H22V20H15A1,1 0 0,0 14,19H13V17.93C17,17.43 20,14.03 20,10A8,8 0 0,0 12,2M12,4C12,4 12.74,5.28 13.26,7H10.74C11.26,5.28 12,4 12,4M9.77,4.43C9.5,4.93 9.09,5.84 8.74,7H6.81C7.5,5.84 8.5,4.93 9.77,4.43M14.23,4.44C15.5,4.94 16.5,5.84 17.19,7H15.26C14.91,5.84 14.5,4.93 14.23,4.44M6.09,9H8.32C8.28,9.33 8.25,9.66 8.25,10C8.25,10.34 8.28,10.67 8.32,11H6.09C6.03,10.67 6,10.34 6,10C6,9.66 6.03,9.33 6.09,9M10.32,9H13.68C13.72,9.33 13.75,9.66 13.75,10C13.75,10.34 13.72,10.67 13.68,11H10.32C10.28,10.67 10.25,10.34 10.25,10C10.25,9.66 10.28,9.33 10.32,9M15.68,9H17.91C17.97,9.33 18,9.66 18,10C18,10.34 17.97,10.67 17.91,11H15.68C15.72,10.67 15.75,10.34 15.75,10C15.75,9.66 15.72,9.33 15.68,9M6.81,13H8.74C9.09,14.16 9.5,15.07 9.77,15.56C8.5,15.06 7.5,14.16 6.81,13M10.74,13H13.26C12.74,14.72 12,16 12,16C12,16 11.26,14.72 10.74,13M15.26,13H17.19C16.5,14.16 15.5,15.07 14.23,15.57C14.5,15.07 14.91,14.16 15.26,13Z",
    shield: "M11,13H13V16H16V11H18L12,6L6,11H8V16H11V13M12,1L21,5V11C21,16.55 17.16,21.74 12,23C6.84,21.74 3,16.55 3,11V5L12,1Z",
    speedometer: "M12,16A3,3 0 0,1 9,13C9,11.88 9.61,10.9 10.5,10.39L20.21,4.77L14.68,14.35C14.18,15.33 13.17,16 12,16M12,3C13.81,3 15.5,3.5 16.97,4.32L14.87,5.53C14,5.19 13,5 12,5A8,8 0 0,0 4,13C4,15.21 4.89,17.21 6.34,18.65H6.35C6.74,19.04 6.74,19.67 6.35,20.06C5.96,20.45 5.32,20.45 4.93,20.07V20.07C3.12,18.26 2,15.76 2,13A10,10 0 0,1 12,3M22,13C22,15.76 20.88,18.26 19.07,20.07V20.07C18.68,20.45 18.05,20.45 17.66,20.06C17.27,19.67 17.27,19.04 17.66,18.65V18.65C19.11,17.2 20,15.21 20,13C20,12 19.81,11 19.46,10.1L20.67,8C21.5,9.5 22,11.18 22,13Z",
    remote: "M3,2A2,2 0 0,0 1,4V16C1,17.11 1.9,18 3,18H10V20H8V22H16V20H14V18H21A2,2 0 0,0 23,16V4A2,2 0 0,0 21,2M3,4H21V16H3M15,5L11.5,8.5L15,12L16.4,10.6L14.3,8.5L16.4,6.4M9,8L7.6,9.4L9.7,11.5L7.6,13.6L9,15L12.5,11.5",
    // States, each with its own shape besides its colour: mdi:check-circle,
    // mdi:close-circle, mdi:help-circle, mdi:swap-horizontal, mdi:ip-network
    ok: "M12 2C6.5 2 2 6.5 2 12S6.5 22 12 22 22 17.5 22 12 17.5 2 12 2M10 17L5 12L6.41 10.59L10 14.17L17.59 6.58L19 8L10 17Z",
    err: "M12,2C17.53,2 22,6.47 22,12C22,17.53 17.53,22 12,22C6.47,22 2,17.53 2,12C2,6.47 6.47,2 12,2M15.59,7L12,10.59L8.41,7L7,8.41L10.59,12L7,15.59L8.41,17L12,13.41L15.59,17L17,15.59L13.41,12L17,8.41L15.59,7Z",
    unknown: "M15.07,11.25L14.17,12.17C13.45,12.89 13,13.5 13,15H11V14.5C11,13.39 11.45,12.39 12.17,11.67L13.41,10.41C13.78,10.05 14,9.55 14,9C14,7.89 13.1,7 12,7A2,2 0 0,0 10,9H8A4,4 0 0,1 12,5A4,4 0 0,1 16,9C16,9.88 15.64,10.67 15.07,11.25M13,19H11V17H13M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12C22,6.47 17.5,2 12,2Z",
    warn: "M21,9L17,5V8H10V10H17V13M7,11L3,15L7,19V16H14V14H7V11Z",
    // mdi:alert-circle, a network that only one uplink carries
    alert: "M13,13H11V7H13M13,17H11V15H13M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2Z",
    ip: "M15,9H13V7H15V9M22,20V22H15A1,1 0 0,1 14,23H10A1,1 0 0,1 9,22H2V20H9A1,1 0 0,1 10,19H11V17H7A2,2 0 0,1 5,15V5A2,2 0 0,1 7,3H17A2,2 0 0,1 19,5V15A2,2 0 0,1 17,17H13V19H14A1,1 0 0,1 15,20H22M9,5H7V15H9V5M11,15H13V11H15A2,2 0 0,0 17,9V7A2,2 0 0,0 15,5H11V15Z",
  };

  // The five areas (no more fit the bar at the bottom) and their pages: area, icon,
  // text, pages (page, text); a page alone in its area shows no tab and has no text
  const AREAS = [
    ["uplinks", "wan", "tabUplinks", [["status", "subStatus"], ["history", "subHistory"], ["addresses", "subAddresses"]]],
    ["tests", "speedometer", "tabTests", [["speedtests", "subSpeedtests"], ["drills", "subDrills"], ["backuptest", "subBackupTest"]]],
    ["remote", "remote", "tabRemote", [["now", "subNow"], ["sessions", "subSessions"], ["devices", "subDevices"]]],
    ["protect", "shield", "tabProtect", [["overview", "subOverview"], ["superlink", "subSuperlink"], ["sensors", "sensors"]]],
    ["settings", "cog", "tabSettings", [["lines", "subLines"], ["backup", "subBackup"], ["protect", "tabProtect"], ["keep", "subKeep"], ["log", "subLog"]]],
  ];
  // The page with the version line at its bottom: the first of Settings
  const VERSION_PAGE = "lines";
  // The settings of each page of the area Settings, in cards: card title, its (i), the settings
  // (name, unit, "entity" for an entity picker, "switch" for on or off) or the name of a list the console gives: the expected link speeds
  // per WAN port, a switch per glass-break sensor; last what the card needs: the features of the
  // "admin", or the "key" of UniFi Protect as well
  const SETTING_PAGES = {
    lines: [
      ["cardUnstable", "cardUnstableHelp", [["unstable_outages", ""], ["unstable_window_minutes", "min"], ["stable_after_minutes", "min"]]],
      ["cardLost", "", [["internet_lost_minutes", "min"]]],
      ["cardConsole", "", [["stale_status_minutes", "min"], ["unreachable_minutes", "min"]]],
      ["cardNotices", "", [["clear_outage_notice", "", "switch"]], "admin"],
      ["ports", "cardPortsHelp", "speeds"],
    ],
    backup: [
      ["cardDrill", "", [["auto_off_minutes", "min"], ["lte_limit_percent", "%"]]],
      ["cardPlan", "", [["lte_billing_day", ""]]],
      ["cardExternal", "cardExternalHelp", [["lte_usage_entity", "", "entity"], ["lte_remaining_entity", "", "entity"], ["lte_total_entity", "", "entity"], ["lte_external_max_hours", "h"]]],
      ["cardForecast", "cardForecastHelp", [["lte_forecast_entity", "", "entity"], ["lte_min_remaining_mb", "MB"]]],
    ],
    protect: [["glassBreaks", "", [["glass_break_minutes", "min"]]], ["clearBreaks", "clearBreaksHelp", "clear_glass_breaks", "key"], ["cardAirQuality", "", [["air_interval_seconds", "s"]]], ["cardAirControls", "cardAirControlsHelp", [["air_controls", "", "switch"]], "admin"]],
    keep: [["cardKeep", "", [["history_days", "d"]]]],
  };
  // What each entity picker offers: data sizes, or a binary sensor for the forecast
  const ENTITY_FILTERS = {
    lte_forecast_entity: { domain: "binary_sensor" },
  };
  const DATA_SIZE = { domain: "sensor", device_class: "data_size" };
  // Numbers go into the fields as text in the number format, and come back as numbers
  const numOrNull = (v) => {
    const n = parseFloat(String(v).replace(",", "."));
    return Number.isFinite(n) ? n : null;
  };
  // The addresses of the pages before the areas, as bookmarks still have them;
  // /uplinks and /remote are areas now and lead to their first page
  const OLD_PAGES = { events: "uplinks/history", speedtests: "tests/speedtests", drills: "tests/drills" };
  const areaOf = (page) => AREAS.find((a) => a[3].some(([p]) => p === page)) || AREAS[0];

  const TEXTS = {
    en: {
      title: "Network Plus", tabUplinks: "Uplinks", tabTests: "Tests", tabRemote: "Remote", subStatus: "Status",
      subHistory: "History", subSpeedtests: "Speed tests", subDrills: "Drills", subNow: "Connected now", subSessions: "Sessions",
      refresh: "Refresh", integration: "Integration in Home Assistant", info: "Explanation", asOf: "As of {t}",
      about: "Network Plus {version}", errDetail: "Message", e_not_loaded: "This console is not loaded at the moment.",
      e_not_found: "This console is not set up (any more).", e_invalid_format: "The input does not fit.",
      e_unauthorized: "This needs an administrator.", e_other: "That did not work. Please try again.", console: "Console",
      loading: "Loading …", noConsole: "No console is set up.", noConsoleWhy: "Add one under Settings → Devices & services.",
      notLoaded: "This console is not loaded at the moment.",
      notLoadedWhy: "Home Assistant tries again by itself; its page of the integration says what went wrong.",
      active: "active", preferred: "preferred", backup: "backup", online: "Online", offline: "Offline", unknown: "Unknown",
      activeUplink: "Active uplink", latency: "Latency", availability: "Availability", linkSpeed: "Link speed",
      expected: "expected", slow: "slower than expected", halfDuplex: "half duplex", fullDuplex: "full duplex",
      ipv6: "Public IPv6", backupEnforced: "Backup uplink enforced",
      yes: "yes", no: "no", lastSwitch: "Last switch", lastSpeedtest: "Last speed test", lastDrill: "Last drill",
      never: "none yet", state: "State", model: "Model", used: "Data used", signal: "Signal", since: "since",
      lteUsed: "{p} % of the data plan used", lteWarn: "{p} % of the data plan used, warning at {w} %",
      failover: "Switched to {to}", failoverFrom: "from {from}", restored: "Back on {to}", after: "after {d}",
      brief: "Brief failover", briefNote: "the console switched for a moment", down: "{u} down", up: "{u} up again",
      ip: "New public {f} address", ipOf: "on {u}", evSwitch: "Switch", evBack: "Back", evDown: "Outage", evChange: "Change", evStale: "Stuck",
      stale: "Status stuck", staleNote: "The console reports this uplink offline although it works. A restart of the console clears that.", staleEvent: "Status of {u} stuck", staleEventNote: "the console reports it offline although it works; restart the console",
      noEvents: "Nothing happened in the kept period.", kept: "Kept for {n} days.",
      keptHistory: "Kept for {n} days.",
      subAddresses: "Addresses", addressesNow: "Public addresses now", addressChanges: "Changes", family: "Family",
      addressBefore: "Before", addressAfter: "After", noAddresses: "The console reports no public address.",
      noAddressChanges: "No address changed in the kept period.",
      addressesHelp: "The address of each uplink's port. Behind another router this is a private address.",
      keptAddresses: "Every change of a public address, with the old and the new one, kept for {n} days. A change recorded before this version names neither.",
      keptDrills: "Drills are kept for good.", download: "Download", upload: "Upload", ping: "Ping", uplink: "Uplink",
      time: "Time", results: "Results", chart: "Download in Mbit/s over time, one line per uplink: {names}",
      noSpeedtests: "No speed test in the kept period.", running: "A speed test is running.", average: "Average",
      drillStart: "Started", failoverTime: "To the backup", restoreTime: "Back", data: "LTE data",
      noDrills: "No backup drill yet.", noDrillsHow: "The switch “Enforce backup uplink” starts one.",
      noAdmin: "No drills without the admin features.",
      noAdminWhy: "A drill switches the preferred uplink off and on again, which needs the admin opt-in: turn on “Use admin features” when reconfiguring the console in Home Assistant.",
      noRemote: "No remote client is connected.", remoteUnknown: "The console does not tell its remote clients.",
      name: "Name", kind: "Kind", from: "From", until: "Until", duration: "Duration",
      noSessions: "No finished session in the kept period.",
      subDevices: "Known devices", lastConnected: "Last connected", connectedNow: "connected",
      noKnown: "The console knows no remote client.", knownUnknown: "The console does not tell which remote clients it knows.",
      knownHelp: "Every remote client the console knows, connected now or before, as the console's client history lists it (read every 15 minutes). A device that should not connect any more is withdrawn in UniFi Network.",
      volumeHelp: "Download and upload as the device sees them. A finished session keeps the last values read before it ended, so up to a minute may be missing.",
      networks: "Networks", network: "Network", internet: "Internet now", clients: "Clients",
      carries: "carries it", notCarries: "does not carry it", noBackup: "no backup", withBackup: "with backup", redundancy: "Failover",
      networksHelp: "Whether each local network reaches the internet, now and over each uplink. A wired uplink carries every network; a cellular backup only the networks assigned to it in UniFi Network. A traffic route with kill switch binds a network to its target uplink. Failover: whether a second uplink carries the network, whatever is online now; an exclamation mark if only one does. Clients: connected now.",
      unstable: "Unstable", unstableNote: "Down {n} times since {t}. It counts as stable again after {q} without an outage.",
      lost: "Internet lost since {t}: every uplink is offline.", outages: "Outages", outagesCount: "{d} in 24 h · {w} in 7 days",
      unstableEvent: "{u} unstable", unstableEventNote: "{n} outages within {w} min", stableEvent: "{u} stable again",
      stableEventNote: "after {d}, {n} outages", lostEvent: "Internet lost", lostEventNote: "every uplink offline",
      restoredEvent: "Internet back", evUnstable: "Unstable", evLost: "Internet lost",
      tabSettings: "Settings", subLines: "Uplinks", subBackup: "Backup & LTE", subKeep: "History", save: "Save",
      saved: "Saved.",
      cardUnstable: "Unstable uplink", cardUnstableHelp: "An uplink that goes down again and again: the event “Uplink unstable” fires, the uplink's sensor gets the attribute unstable, and this page shows it. It ends with “Uplink stable again” after the quiet time without an outage.",
      cardLost: "Internet lost", cardConsole: "Console", ports: "Expected link speed",
      cardPortsHelp: "What each WAN port should negotiate. With a value, a binary sensor turns on while the port negotiated less or half duplex. Empty or 0: not checked.",
      cardDrill: "Enforce backup uplink", cardPlan: "LTE data plan", cardKeep: "History",
      cardForecast: "Switch-over by forecast", cardForecastHelp: "Instead of a fixed share, a forecast can decide whether \"Enforce backup uplink\" and the speed test over the backup may switch over: whether the plan lasts at the current use.",
      forecast: "Plan lasts", forecastOk: "Yes", forecastShort: "No", forecastUnknown: "Unknown",
      cardExternal: "Usage from another source", cardExternalHelp: "The console counts only its own traffic. If other devices share the plan, a sensor with the provider's value is more accurate. The guard of \"Enforce backup uplink\" takes the higher share of the two; whether the console holds the backup offline goes by its own counter.",
      source: "Source", sourceUnifi: "UniFi console", sourceWhy: "External sensor: {why}",
      ep_not_found: "not found", ep_unavailable: "unavailable", ep_not_a_number: "not a number", ep_unit: "no data size unit",
      ep_stale: "too old ({t})", ep_old_period: "from the last period ({t})", ep_several_devices: "more than one LTE device", ep_no_total: "no plan size",
      field_unstable_outages: "Outages until unstable",
      help_unstable_outages: "How many outages within the period make an uplink unstable. 0 switches the detection off. Default 3.",
      field_unstable_window_minutes: "within", help_unstable_window_minutes: "The period in which the outages count. Default 30 minutes.",
      field_stable_after_minutes: "Stable again after",
      help_stable_after_minutes: "How long without an outage until an unstable uplink counts as stable again. Default 60 minutes.",
      field_internet_lost_minutes: "Internet counts as lost after",
      help_internet_lost_minutes: "How long every uplink must be offline before the event “Internet lost” fires. 0: at once. Default 3 minutes.",
      field_stale_status_minutes: "Status stuck after",
      help_stale_status_minutes: "How long a cellular backup the console reports offline must look working by its device before the integration calls the status stuck. Default 30 minutes.",
      field_unreachable_minutes: "Console unreachable after",
      help_unreachable_minutes: "How long the console may not answer before a repair issue says so. Default 15 minutes.",
      field_auto_off_minutes: "Switch back after",
      help_auto_off_minutes: "Minutes after which the preferred uplink is switched on again by itself. In a test, about 60 MB per minute ran over LTE. Default 15.",
      field_lte_limit_percent: "Refuse from an LTE usage of",
      help_lte_limit_percent: "Percent of the LTE data plan from which the switch refuses to switch on. With an entity for the usage, the higher of its share and the console's counts. Default 80.",
      field_lte_billing_day: "Billing day",
      help_lte_billing_day: "Day of the month on which the mobile plan starts a new data period. 1: the console's monthly counter. Another day: the integration adds up the console's daily reports from that day on. The console's own warning and data limits still reset on the 1st. Default 1.",
      field_lte_usage_entity: "Usage from entity",
      help_lte_usage_entity: "A sensor with the data used this period, for example read from the provider. Its unit is converted. Empty: the console's counter.",
      field_lte_remaining_entity: "Or remaining data from entity",
      help_lte_remaining_entity: "Instead of the usage: a sensor with the data remaining this period; then the usage is the plan's size minus it, and the plan's size is needed. Only one of the two.",
      field_lte_total_entity: "Plan size from entity",
      help_lte_total_entity: "A sensor with the plan's size, which a data pass raises. Needed with the remaining data; beside the usage optional (empty: the data limit set in UniFi Network).",
      field_lte_external_max_hours: "Valid for",
      help_lte_external_max_hours: "Hours after its last report in which the entity's value counts. Older, unknown, or from before the current period: the console's counter counts. Default 25.",
      field_lte_forecast_entity: "Forecast from entity",
      help_lte_forecast_entity: "A binary sensor that is on while the data plan will not last until the period's end. While it reports, the switch goes by it instead of the share of the plan; the console's own data limit still counts by share. Empty, unknown or older than the hours above: the share counts.",
      field_lte_min_remaining_mb: "At least left",
      help_lte_min_remaining_mb: "With a forecast: the data the plan must still have for a switch-over, since a forecast does not know what the test itself costs (a backup test about 100 MB, a forced backup up to some 60 MB a minute). 0: no minimum. Default 1000 MB.",
      field_history_days: "Keep history", help_history_days: "How long switches, outages, speed tests and the activity log stay on this page. Drills stay for good. Default 365 days.",
      subLog: "Activity log", logIntro: "Everything Network Plus changed or started on the console.",
      logAction: "Action", logBy: "Triggered by", logResult: "Result", logEmpty: "Nothing in the kept period.",
      logHelp: "Kept for {n} days, the last 1,000 entries at most. What Network Plus repeats by itself with the same result is one line per day.",
      logCount: "{n} times since {t}", logChange: "{s}: {v}", on: "on", off: "off",
      act_enforce_backup: "Switch {x} off, enforce the backup", act_release_backup: "Switch {x} on again",
      act_start_speedtest: "Start a speed test", act_test_gateway: "Test {x}", act_clear_glass_break: "Acknowledge the glass break of {x}",
      act_clear_outage_notice: "Mark the notice about repeated outages as read", act_change_sensor: "Change the air sensor {x}", act_create_api_key: "Create an API key for UniFi Protect",
      by_automatic: "Automatic", by_setup: "Setup", res_done: "Successful", res_failed: "Failed", res_unknown: "Unclear",
      logUnclear: "The console did not answer. It may have carried this out all the same.",
      field_speed: "{u}", help_speed: "In Mbit/s, for example 2500 for a 2.5G port. Empty or 0: not checked.",
      subBackupTest: "Backup test", backupTitle: "Speed test over the backup uplink",
      backupHelp: "Switches {main} off, waits until {backup} carries the traffic, runs a speed test over it, switches {main} on again and waits until the gateway is back on it. The page shows every step until the end. The test costs mobile data, usually some 100 MB; {main} comes back by itself after the time set under Settings at the latest.",
      backupStart: "Start test", backupConfirm: "{main} is switched off for the test and the household runs over {backup} meanwhile. The speed test uses mobile data. Start now?",
      backupCancel: "Cancel", backupRunning: "The test is running. The page follows it.", backupNone: "No test since Home Assistant started.",
      backupSteps: "Steps", backupResult: "Result", backupStepSwitch: "Switch to {backup}", backupStepTest: "Speed test over {backup}",
      backupStepBack: "Switch {main} on again", backupStepHome: "Back on {main}", backupAfter: "after {d}",
      backupWaiting: "waiting", backupNow: "now", backupTotal: "Duration", backupData: "Mobile data", backupStarted: "Started",
      backupDone: "The test is finished; the gateway is back on {main}.",
      be_no_failover: "The gateway did not switch to the backup in time. {main} was switched on again.",
      be_no_result: "The gateway reported no result in time. {main} was switched on again.",
      be_no_return: "The gateway is not back on {main} yet. It is switched on; check the uplinks.",
      be_cancelled: "The test was stopped (Home Assistant restarted or the console was reloaded).",
      be_error: "The test did not finish.", e_refused: "The test cannot start now.",
      drillOpen: "Tap a drill for its steps.", drillKindTest: "speed test over the backup",
      drillKindSwitch: "switched by hand", drillNoSteps: "From before the steps were kept: only the durations are known.",
      drillMissing: "This drill is not in the kept history.",
      tabProtect: "Protect", subOverview: "Overview", subSuperlink: "SuperLink", protectDevices: "Devices",
      protectDevicesHelp: "Whether UniFi Protect reaches its gateways and sensors. A sensor has a row of its own only while it needs a look: out of reach, a low battery, open, or an alarm of its own.",
      sensorsOnline: "{n} of {all} online", protectUnknown: "UniFi Protect is not readable.",
      protectUnknownWhy: "The console runs no UniFi Protect, it does not answer at the moment, or the user of the integration has no read access to it. It is asked again every five minutes.",
      alarm: "Alarm", alarmHelp: "The alarm of UniFi Protect: its state comes from the official API, who made a change from the event log. By: the user of UniFi Protect that made the change; if Home Assistant did it, the person or the automation there, as far as that is known.",
      alarmUnknown: "The state of the alarm cannot be read from UniFi Protect at the moment. If this stays so, check the API key with Reconfigure.", alarmNever: "UniFi Protect has no alarm profile.",
      alarmNeedsKey: "The state shows with an API key of UniFi Protect: give one, or have it created, with Reconfigure.",
      arm_arming: "Arming", arm_armed: "Armed", arm_disarmed: "Disarmed", arm_breaching: "About to trigger", arm_breached: "Triggered", arm_unknown: "Unknown", profile: "Profile", lastProfile: "Last profile",
      alarmSince: "Since", armedBy: "Armed by", disarmedBy: "Disarmed by", by: "By", byAutomation: "Automation “{name}”", armChanges: "Last changes",
      noAlarmGateway: "UniFi Protect knows no SuperLink gateway.",
      alarmGatewayHelp: "The gateway of the alarm's sensors as UniFi Protect reports it. LTE signal: RSRP, closer to zero is better. The alarm itself is armed and set up in UniFi Protect.",
      battery: "Battery", charging: "charging", powerSource: "Power source", power_poe: "PoE", power_battery: "Battery",
      lteSignal: "LTE signal", notReached: "UniFi Protect does not reach this gateway, so its values are unknown.",
      sensorNotReached: "UniFi Protect does not reach this sensor, so its values are unknown.",
      sensors: "Sensors", sensorsHelp: "Every sensor UniFi Protect lists, also those whose entities come from Home Assistant's own integration. How long a glass break shows as state is a setting; its time stays here, also after it was acknowledged in UniFi Protect.",
      noSensors: "UniFi Protect lists no sensor.", connection: "Connection",
      glassBreak: "Glass break", noGlassBreak: "No glass break", noBreakYet: "none yet", detectionOff: "Detection off",
      gwTest: "Run test", gwTesting: "The test is running …", gwLastTest: "Last test", gwPassed: "Passed", gwFailed: "Failed",
      gwNever: "none from here yet", gwNeedsAdmin: "The test needs the admin features (Reconfigure).",
      gwTestHelp: "The same test of the battery and the modem as “Run Test” in UniFi Protect. Protect keeps no time of it, so only tests started from Home Assistant count here. It cannot run on battery power.",
      gwOnBattery: "On battery power UniFi Protect offers no test.",
      gwAutomation: "As automation", gwAutomationHelp: "Tests the gateway every 7 days and reports only a failure. Paste it into a new automation (Edit in YAML) and change the notification actions to your own. A passed test clears the message.",
      gwAutoAlias: "Test the alarm gateway every 7 days", gwAutoTitle: "Alarm gateway: test failed",
      copy: "Copy", copied: "Copied", close: "Close", backToSensors: "All sensors", sensorMissing: "UniFi Protect does not list this sensor.",
      lastEvents: "Last events", glassBreaks: "Glass breaks", glassBreaksHelp: "The last 20 glass breaks that came in here. UniFi Protect itself has only the last one, until it is acknowledged there.", closed: "Closed", opened: "Open", sinceOpened: "Last opened or closed", motion: "Motion", lastMotion: "Last motion",
      leak: "Water", dry: "Dry", lastLeak: "Water since", tampered: "Tampered", tamperedSince: "Tampered since", lastAlarm: "Last alarm",
      vaping: "Vaping detected", batteryLow: "low", mount: "Mounted on", mount_door: "Door", mount_window: "Window", mount_garage: "Garage door", mount_leak: "Floor (water)", openSensor: "Tap a sensor for its details.",
      field_glass_break_minutes: "Show a glass break for",
      help_glass_break_minutes: "How long “Glass break” stays on after one came in, also when it is acknowledged in UniFi Protect meanwhile. Protect keeps only the time and no state that ends. Default 5 minutes.",
      cardNotices: "Notices in UniFi Network",
      field_clear_outage_notice: "Mark “Multiple Internet Disconnections” as read",
      help_clear_outage_notice: "Within about a minute; the entry stays in the log of UniFi Network. UniFi Network can only mark all critical notices at once, so nothing is marked while another one is unread. Writes with the admin user.",
      clearBreaks: "Acknowledge glass breaks automatically while disarmed",
      clearBreaksHelp: "For sensors that also hear dishes, for example. A glass break that came in while the alarm in UniFi Protect was disarmed is acknowledged there within about a minute (“Clear Event”); it stays in the history here and in Protect. One from while the alarm was armed or arming stays open, and so does every one while the state cannot be read. Reads the state with the API key of UniFi Protect and writes with the admin user, who needs write access to UniFi Protect.",
      cardAir: "Readings", cardAirQuality: "Air quality",
      field_air_interval_seconds: "New value at most every",
      help_air_interval_seconds: "Seconds between two values of a reading in Home Assistant; the newest value follows once they have passed. Some readings change every few seconds and would fill the history. Vape detection, the safe zones and the ratings always show at once. 0: every change. Default 60.",
      cardAirControls: "Controls",
      cardAirControlsHelp: "Switches, numbers and a select on each air quality sensor for what is otherwise set in UniFi Protect. They write with the admin user, who needs write access to UniFi Protect.",
      field_air_controls: "Add the controls",
      help_air_controls: "LED brightness and metric, status light, night mode, vape sensitivity, the events of each reading and its thresholds (deactivated at first). Off: those entities are removed.",
      clearNeedsKey: "Only with the API key of UniFi Protect: give one, or have it created, with Reconfigure.",
      airNeedsAdmin: "Only with the admin features: switch them on with Reconfigure.",
      airHelp: "The readings as UniFi Protect reports and rates them. A safe zone is set in UniFi Protect.",
      airReading: "Reading",
      airValue: "Value",
      airRating: "Rating",
      safeZone: "Safe zone",
      outsideZone: "Outside safe zone", outsideHead: "Outside the safe zone",
      airUpdate: "Update available",
      noReadings: "The sensor reports no readings.",
      rating_good: "Good",
      rating_moderate: "Moderate",
      rating_poor: "Poor",
      rating_neutral: "Neutral",
      rating_safe: "Clear",
      rating_detected: "Detected",
      air_aqi: "AQI",
      air_co2: "CO2",
      air_pm1p0: "PM1.0",
      air_pm2p5: "PM2.5",
      air_pm4p0: "PM4.0",
      air_pm10p0: "PM10",
      air_tvoc: "TVOC index",
      air_voc: "VOC index",
      air_nox: "NOx index",
      air_vape: "Vape index",
      air_temperature: "Temperature",
      air_humidity: "Humidity",
    },
    de: {
      title: "Network Plus", tabUplinks: "Leitungen", tabTests: "Tests", tabRemote: "Fernzugriff", subStatus: "Status",
      subHistory: "Verlauf", subSpeedtests: "Speedtests", subDrills: "Übungen", subNow: "Gerade verbunden", subSessions: "Sitzungen",
      refresh: "Aktualisieren", integration: "Integration in Home Assistant", info: "Erklärung", asOf: "Stand {t}",
      about: "Network Plus {version}", errDetail: "Meldung", e_not_loaded: "Diese Konsole ist gerade nicht geladen.",
      e_not_found: "Diese Konsole ist nicht (mehr) eingerichtet.", e_invalid_format: "Die Eingabe passt nicht.",
      e_unauthorized: "Dafür braucht es einen Administrator.", e_other: "Das hat nicht geklappt. Bitte erneut versuchen.",
      console: "Konsole", loading: "Lädt …", noConsole: "Keine Konsole eingerichtet.",
      noConsoleWhy: "Unter Einstellungen → Geräte & Dienste hinzufügen.", notLoaded: "Diese Konsole ist gerade nicht geladen.",
      notLoadedWhy: "Home Assistant versucht es selbst erneut; seine Seite der Integration sagt, was schiefging.",
      active: "aktiv", preferred: "bevorzugt", backup: "Backup", online: "Verbunden", offline: "Getrennt", unknown: "Unbekannt",
      activeUplink: "Aktive Leitung", latency: "Latenz", availability: "Verfügbarkeit", linkSpeed: "Link-Geschwindigkeit",
      expected: "erwartet", slow: "langsamer als erwartet", halfDuplex: "Halbduplex", fullDuplex: "Vollduplex",
      ipv6: "Öffentliche IPv6", backupEnforced: "Backup-Leitung erzwungen",
      yes: "ja", no: "nein", lastSwitch: "Letzte Umschaltung", lastSpeedtest: "Letzter Speedtest", lastDrill: "Letzte Übung",
      never: "noch keine", state: "Zustand", model: "Modell", used: "Verbraucht", signal: "Signal", since: "seit",
      lteUsed: "{p} % des Datenplans verbraucht", lteWarn: "{p} % des Datenplans verbraucht, Warnung bei {w} %",
      failover: "Umgeschaltet auf {to}", failoverFrom: "von {from}", restored: "Zurück auf {to}", after: "nach {d}",
      brief: "Kurze Umschaltung", briefNote: "die Konsole hat kurz umgeschaltet", down: "{u} getrennt", up: "{u} wieder verbunden",
      ip: "Neue öffentliche {f}-Adresse", ipOf: "an {u}", evSwitch: "Umschaltung", evBack: "Zurück", evDown: "Ausfall", evStale: "Hängt",
      stale: "Status hängt", staleNote: "Die Konsole meldet diese Leitung als getrennt, obwohl sie funktioniert. Ein Neustart der Konsole behebt das.", staleEvent: "Status von {u} hängt", staleEventNote: "die Konsole meldet sie als getrennt, obwohl sie funktioniert; Konsole neu starten",
      evChange: "Änderung", noEvents: "Im aufbewahrten Zeitraum ist nichts passiert.", kept: "Aufbewahrt für {n} Tage.",
      keptHistory: "Aufbewahrt für {n} Tage.",
      subAddresses: "Adressen", addressesNow: "Öffentliche Adressen jetzt", addressChanges: "Wechsel", family: "Familie",
      addressBefore: "Vorher", addressAfter: "Nachher", noAddresses: "Die Konsole meldet keine öffentliche Adresse.",
      noAddressChanges: "Im aufbewahrten Zeitraum hat sich keine Adresse geändert.",
      addressesHelp: "Die Adresse am Port jeder Leitung. Hinter einem anderen Router ist das eine private Adresse.",
      keptAddresses: "Jeder Wechsel einer öffentlichen Adresse mit alter und neuer Adresse, aufbewahrt für {n} Tage. Ein Wechsel aus der Zeit vor dieser Version nennt keine.",
      keptDrills: "Übungen bleiben dauerhaft.", download: "Download", upload: "Upload", ping: "Ping", uplink: "Leitung",
      time: "Zeit", results: "Ergebnisse", chart: "Download in Mbit/s über die Zeit, eine Linie je Leitung: {names}",
      noSpeedtests: "Kein Speedtest im aufbewahrten Zeitraum.", running: "Ein Speedtest läuft gerade.", average: "Mittel",
      drillStart: "Beginn", failoverTime: "Umschaltung", restoreTime: "Rückkehr", data: "LTE-Daten",
      noDrills: "Noch keine Backup-Übung.", noDrillsHow: "Der Schalter „Backup-Leitung erzwingen“ startet eine.",
      noAdmin: "Keine Übungen ohne die Admin-Funktionen.",
      noAdminWhy: "Eine Übung schaltet die bevorzugte Leitung aus und wieder ein, dafür braucht es den Admin-Zugang: beim Neukonfigurieren der Konsole in Home Assistant „Admin-Funktionen verwenden“ einschalten.",
      noRemote: "Kein Fernzugriff verbunden.", remoteUnknown: "Die Konsole meldet ihre Fernzugriffe nicht.",
      name: "Name", kind: "Art", from: "Von", until: "Bis", duration: "Dauer",
      noSessions: "Keine beendete Sitzung im aufbewahrten Zeitraum.",
      subDevices: "Bekannte Geräte", lastConnected: "Zuletzt verbunden", connectedNow: "verbunden",
      noKnown: "Die Konsole kennt keinen Fernzugriff.", knownUnknown: "Die Konsole meldet nicht, welche Fernzugriffe sie kennt.",
      knownHelp: "Jeder Fernzugriff, den die Konsole kennt, jetzt oder früher verbunden, wie ihre Client-Historie ihn führt (alle 15 Minuten gelesen). Ein Gerät, das sich nicht mehr verbinden soll, wird in UniFi Network entzogen.",
      volumeHelp: "Download und Upload aus Sicht des Geräts. Eine beendete Sitzung behält die letzten Werte vor ihrem Ende, es kann also bis zu einer Minute fehlen.",
      networks: "Netze", network: "Netz", internet: "Internet jetzt", clients: "Clients",
      carries: "versorgt es", notCarries: "versorgt es nicht", noBackup: "ohne Reserve", withBackup: "mit Reserve", redundancy: "Ausfallsicherheit",
      networksHelp: "Ob jedes lokale Netz ins Internet kommt, jetzt und über jede Leitung. Eine Kabel-Leitung versorgt alle Netze, eine Mobilfunk-Reserve nur die Netze, die ihr in UniFi Network zugewiesen sind. Eine Traffic Route mit Kill Switch bindet ein Netz an ihre Ziel-Leitung. Ausfallsicherheit: ob eine zweite Leitung das Netz versorgt, egal was gerade online ist; ein Ausrufezeichen, wenn nur eine es tut. Clients: gerade verbunden.",
      unstable: "Instabil", unstableNote: "Seit {t} {n}-mal ausgefallen. Sie gilt nach {q} ohne Ausfall wieder als stabil.",
      lost: "Internet weg seit {t}: alle Leitungen sind getrennt.", outages: "Ausfälle", outagesCount: "{d} in 24 h · {w} in 7 Tagen",
      unstableEvent: "{u} instabil", unstableEventNote: "{n} Ausfälle in {w} min", stableEvent: "{u} wieder stabil",
      stableEventNote: "nach {d}, {n} Ausfälle", lostEvent: "Internet weg", lostEventNote: "alle Leitungen getrennt",
      restoredEvent: "Internet wieder da", evUnstable: "Instabil", evLost: "Internet weg",
      tabSettings: "Einstellungen", subLines: "Leitungen", subBackup: "Backup & LTE", subKeep: "Verlauf", save: "Speichern",
      saved: "Gespeichert.",
      cardUnstable: "Instabile Leitung", cardUnstableHelp: "Eine Leitung, die immer wieder ausfällt: Das Ereignis „Leitung instabil“ kommt, der Sensor der Leitung bekommt das Attribut unstable, und diese Seite zeigt es. Es endet mit „Leitung wieder stabil“ nach der Ruhezeit ohne Ausfall.",
      cardLost: "Internet weg", cardConsole: "Konsole", ports: "Erwartete Link-Geschwindigkeit",
      cardPortsHelp: "Was jeder WAN-Port aushandeln soll. Mit einem Wert schaltet ein Binärsensor ein, solange der Port weniger oder Halbduplex ausgehandelt hat. Leer oder 0: nicht geprüft.",
      cardDrill: "Backup-Leitung erzwingen", cardPlan: "LTE-Datenplan", cardKeep: "Verlauf",
      cardForecast: "Umschalten nach Prognose", cardForecastHelp: "Statt eines festen Anteils kann eine Prognose entscheiden, ob „Backup-Leitung erzwingen“ und der Speedtest über das Backup umschalten dürfen: ob das Volumen beim jetzigen Verbrauch reicht.",
      forecast: "Volumen reicht", forecastOk: "Ja", forecastShort: "Nein", forecastUnknown: "Unbekannt",
      cardExternal: "Verbrauch aus anderer Quelle", cardExternalHelp: "Die Konsole zählt nur ihren eigenen Verkehr. Teilen sich weitere Geräte den Tarif, ist ein Sensor mit dem Wert des Anbieters genauer. Die Sperre von „Backup-Leitung erzwingen“ nimmt den höheren Anteil von beiden; ob die Konsole das Backup offline hält, richtet sich nach ihrem eigenen Zähler.",
      source: "Quelle", sourceUnifi: "UniFi-Konsole", sourceWhy: "Externer Sensor: {why}",
      ep_not_found: "nicht gefunden", ep_unavailable: "nicht verfügbar", ep_not_a_number: "keine Zahl", ep_unit: "keine Datengrößen-Einheit",
      ep_stale: "zu alt ({t})", ep_old_period: "aus dem vorigen Zeitraum ({t})", ep_several_devices: "mehr als ein LTE-Gerät", ep_no_total: "kein Datenvolumen",
      field_unstable_outages: "Ausfälle bis instabil",
      help_unstable_outages: "Wie viele Ausfälle im Zeitraum eine Leitung instabil machen. 0 schaltet die Erkennung aus. Standard 3.",
      field_unstable_window_minutes: "im Zeitraum von", help_unstable_window_minutes: "Der Zeitraum, in dem die Ausfälle zählen. Standard 30 Minuten.",
      field_stable_after_minutes: "Wieder stabil nach",
      help_stable_after_minutes: "Wie lange ohne Ausfall, bis eine instabile Leitung wieder als stabil gilt. Standard 60 Minuten.",
      field_internet_lost_minutes: "Internet gilt als weg nach",
      help_internet_lost_minutes: "Wie lange alle Leitungen getrennt sein müssen, bis das Ereignis „Internet weg“ kommt. 0: sofort. Standard 3 Minuten.",
      field_stale_status_minutes: "Status hängt nach",
      help_stale_status_minutes: "Wie lange ein Mobilfunk-Backup, das die Konsole als getrennt meldet, an seinem Gerät funktionieren muss, bis die Integration den Status als hängend meldet. Standard 30 Minuten.",
      field_unreachable_minutes: "Konsole nicht erreichbar nach",
      help_unreachable_minutes: "Wie lange die Konsole nicht antworten darf, bis eine Reparaturmeldung das sagt. Standard 15 Minuten.",
      field_auto_off_minutes: "Zurückschalten nach",
      help_auto_off_minutes: "Minuten, nach denen die bevorzugte Leitung von selbst wieder eingeschaltet wird. Im Test liefen etwa 60 MB pro Minute über LTE. Standard 15.",
      field_lte_limit_percent: "Ablehnen ab LTE-Verbrauch",
      help_lte_limit_percent: "Prozent des LTE-Datenplans, ab denen der Schalter das Einschalten ablehnt. Mit einer Entität für den Verbrauch zählt der höhere Anteil von ihr und der Konsole. Standard 80.",
      field_lte_billing_day: "Abrechnungstag",
      help_lte_billing_day: "Tag im Monat, an dem der Mobilfunktarif einen neuen Zeitraum beginnt. 1: der Monatszähler der Konsole. Ein anderer Tag: Die Integration addiert ab diesem Tag die Tagesberichte der Konsole. Die eigenen Warn- und Datengrenzen der Konsole beginnen weiter am 1. Standard 1.",
      field_lte_usage_entity: "Verbrauch aus Entität",
      help_lte_usage_entity: "Ein Sensor mit dem Verbrauch dieses Zeitraums, zum Beispiel vom Anbieter abgelesen. Seine Einheit wird umgerechnet. Leer: der Zähler der Konsole.",
      field_lte_remaining_entity: "Oder Restvolumen aus Entität",
      help_lte_remaining_entity: "Statt des Verbrauchs: ein Sensor mit dem in diesem Zeitraum noch verfügbaren Volumen; der Verbrauch ist dann das Datenvolumen minus dieser Rest, das Datenvolumen ist dafür nötig. Nur eins von beiden.",
      field_lte_total_entity: "Datenvolumen aus Entität",
      help_lte_total_entity: "Ein Sensor mit dem gesamten Datenvolumen, das ein Datenpass erhöht. Mit dem Restvolumen nötig, neben dem Verbrauch optional (leer: das in UniFi Network gesetzte Datenlimit).",
      field_lte_external_max_hours: "Gültig für",
      help_lte_external_max_hours: "Stunden nach der letzten Meldung, in denen der Wert der Entität zählt. Älter, unbekannt oder aus dem vorigen Zeitraum: Es zählt der Zähler der Konsole. Standard 25.",
      field_lte_forecast_entity: "Prognose aus Entität",
      help_lte_forecast_entity: "Ein Binärsensor, der an ist, solange das Datenvolumen nicht bis zum Periodenende reicht. Solange er meldet, richtet sich der Schalter nach ihm statt nach dem Anteil am Datenvolumen; das eigene Datenlimit der Konsole zählt weiter nach Anteil. Leer, unbekannt oder älter als die Stunden oben: Es zählt der Anteil.",
      field_lte_min_remaining_mb: "Mindestens übrig",
      help_lte_min_remaining_mb: "Mit Prognose: so viel Volumen muss für ein Umschalten noch übrig sein, denn die Prognose kennt die Kosten des Tests selbst nicht (ein Backup-Test etwa 100 MB, ein erzwungenes Backup bis etwa 60 MB pro Minute). 0: kein Minimum. Standard 1000 MB.",
      field_history_days: "Verlauf aufbewahren", help_history_days: "Wie lange Umschaltungen, Ausfälle, Speedtests und das Protokoll auf dieser Seite bleiben. Übungen bleiben dauerhaft. Standard 365 Tage.",
      subLog: "Protokoll", logIntro: "Alles, was Network Plus an der Konsole geändert oder ausgelöst hat.",
      logAction: "Aktion", logBy: "Auslöser", logResult: "Ergebnis", logEmpty: "Nichts im aufbewahrten Zeitraum.",
      logHelp: "{n} Tage aufbewahrt, höchstens die letzten 1.000 Einträge. Was Network Plus von selbst mit gleichem Ergebnis wiederholt, ist eine Zeile pro Tag.",
      logCount: "{n}-mal seit {t}", logChange: "{s}: {v}", on: "an", off: "aus",
      act_enforce_backup: "{x} abschalten, Backup erzwingen", act_release_backup: "{x} wieder einschalten",
      act_start_speedtest: "Speedtest starten", act_test_gateway: "{x} testen", act_clear_glass_break: "Glasbruch {x} bestätigen",
      act_clear_outage_notice: "Hinweis auf wiederholte Ausfälle als gelesen markieren", act_change_sensor: "Luftsensor {x} einstellen", act_create_api_key: "API-Key für UniFi Protect anlegen",
      by_automatic: "Automatisch", by_setup: "Einrichtung", res_done: "Erfolgreich", res_failed: "Fehlgeschlagen", res_unknown: "Unklar",
      logUnclear: "Die Konsole hat nicht geantwortet. Vielleicht hat sie es trotzdem ausgeführt.",
      field_speed: "{u}", help_speed: "In Mbit/s, zum Beispiel 2500 für einen 2,5G-Port. Leer oder 0: nicht geprüft.",
      subBackupTest: "Backup-Test", backupTitle: "Speedtest über die Backup-Leitung",
      backupHelp: "Schaltet {main} ab, wartet, bis {backup} den Verkehr trägt, misst darüber die Geschwindigkeit, schaltet {main} wieder ein und wartet, bis das Gateway zurück ist. Die Seite zeigt jeden Schritt bis zum Ende. Der Test kostet Mobilfunk-Daten, meist rund 100 MB; {main} kommt spätestens nach der unter Einstellungen gesetzten Zeit von selbst zurück.",
      backupStart: "Test starten", backupConfirm: "{main} wird für den Test abgeschaltet, der Haushalt läuft so lange über {backup}. Der Speedtest verbraucht Mobilfunk-Daten. Jetzt starten?",
      backupCancel: "Abbrechen", backupRunning: "Der Test läuft. Die Seite verfolgt ihn.", backupNone: "Kein Test seit dem Start von Home Assistant.",
      backupSteps: "Ablauf", backupResult: "Ergebnis", backupStepSwitch: "Auf {backup} umschalten", backupStepTest: "Speedtest über {backup}",
      backupStepBack: "{main} wieder einschalten", backupStepHome: "Zurück auf {main}", backupAfter: "nach {d}",
      backupWaiting: "wartet", backupNow: "läuft", backupTotal: "Dauer", backupData: "Mobilfunk-Daten", backupStarted: "Gestartet",
      backupDone: "Der Test ist fertig, das Gateway ist zurück auf {main}.",
      be_no_failover: "Das Gateway hat nicht rechtzeitig auf das Backup umgeschaltet. {main} wurde wieder eingeschaltet.",
      be_no_result: "Das Gateway hat kein Ergebnis rechtzeitig gemeldet. {main} wurde wieder eingeschaltet.",
      be_no_return: "Das Gateway ist noch nicht zurück auf {main}. Sie ist eingeschaltet; bitte die Leitungen prüfen.",
      be_cancelled: "Der Test wurde angehalten (Home Assistant neu gestartet oder die Konsole neu geladen).",
      be_error: "Der Test ist nicht fertig geworden.", e_refused: "Der Test kann gerade nicht starten.",
      drillOpen: "Eine Übung antippen für ihre Schritte.", drillKindTest: "Speedtest über das Backup",
      drillKindSwitch: "per Schalter", drillNoSteps: "Aus der Zeit, bevor die Schritte gespeichert wurden: nur die Dauern sind bekannt.",
      drillMissing: "Diese Übung ist nicht im aufbewahrten Verlauf.",
      tabProtect: "Protect", subOverview: "Übersicht", subSuperlink: "SuperLink", protectDevices: "Geräte",
      protectDevicesHelp: "Ob UniFi Protect seine Gateways und Sensoren erreicht. Ein Sensor hat nur dann eine eigene Zeile, wenn man nach ihm sehen sollte: nicht erreichbar, Batterie schwach, offen oder selbst mit einem Alarm.",
      sensorsOnline: "{n} von {all} online", protectUnknown: "UniFi Protect ist nicht lesbar.",
      protectUnknownWhy: "Auf der Konsole läuft kein UniFi Protect, es antwortet gerade nicht, oder der Benutzer der Integration darf es nicht lesen. Es wird alle fünf Minuten erneut gefragt.",
      alarm: "Alarmanlage", alarmHelp: "Die Alarmanlage von UniFi Protect: der Zustand kommt aus der offiziellen API, wer geschaltet hat, aus dem Ereignisprotokoll. Von: der Benutzer in UniFi Protect, der geschaltet hat; hat Home Assistant geschaltet, die Person oder die Automation dort, soweit das bekannt ist.",
      alarmUnknown: "Der Zustand der Alarmanlage ist gerade nicht aus UniFi Protect lesbar. Bleibt das so, den API-Key über „Neu konfigurieren“ prüfen.", alarmNever: "UniFi Protect hat kein Alarmprofil.",
      alarmNeedsKey: "Den Zustand gibt es mit einem API-Key von UniFi Protect: über „Neu konfigurieren“ eintragen oder anlegen lassen.",
      arm_arming: "Wird scharf", arm_armed: "Scharf", arm_disarmed: "Unscharf", arm_breaching: "Löst gleich aus", arm_breached: "Ausgelöst", arm_unknown: "Unbekannt", profile: "Profil", lastProfile: "Letztes Profil",
      alarmSince: "Seit", armedBy: "Scharf geschaltet von", disarmedBy: "Unscharf geschaltet von", by: "Von", byAutomation: "Automation „{name}“", armChanges: "Letzte Änderungen",
      noAlarmGateway: "UniFi Protect kennt kein SuperLink-Gateway.",
      alarmGatewayHelp: "Das Gateway der Alarmsensoren, wie UniFi Protect es meldet. LTE-Empfang: RSRP, näher an null ist besser. Scharfgeschaltet und eingerichtet wird der Alarm in UniFi Protect.",
      battery: "Akku", charging: "lädt", powerSource: "Stromquelle", power_poe: "PoE", power_battery: "Akku",
      lteSignal: "LTE-Empfang", notReached: "UniFi Protect erreicht dieses Gateway nicht, seine Werte sind deshalb unbekannt.",
      sensorNotReached: "UniFi Protect erreicht diesen Sensor nicht, seine Werte sind deshalb unbekannt.",
      sensors: "Sensoren", sensorsHelp: "Alle Sensoren, die UniFi Protect führt, auch die, deren Entitäten aus der eigenen Integration von Home Assistant kommen. Wie lange ein Glasbruch als Zustand steht, ist eine Einstellung; seine Zeit bleibt hier, auch wenn er in UniFi Protect bestätigt wurde.",
      noSensors: "UniFi Protect führt keinen Sensor.", connection: "Verbindung",
      glassBreak: "Glasbruch", noGlassBreak: "Kein Glasbruch", noBreakYet: "noch keiner", detectionOff: "Erkennung aus",
      gwTest: "Test starten", gwTesting: "Der Test läuft …", gwLastTest: "Letzter Test", gwPassed: "Bestanden", gwFailed: "Fehlgeschlagen",
      gwNever: "von hier noch keiner", gwNeedsAdmin: "Der Test braucht die Admin-Funktionen (Neu konfigurieren).",
      gwTestHelp: "Derselbe Test von Akku und Modem wie „Run Test“ in UniFi Protect. Protect merkt sich keine Zeit dazu, deshalb zählen hier nur Tests, die aus Home Assistant gestartet wurden. Im Akkubetrieb geht er nicht.",
      gwOnBattery: "Im Akkubetrieb bietet UniFi Protect keinen Test an.",
      gwAutomation: "Als Automation", gwAutomationHelp: "Testet das Gateway alle 7 Tage und meldet nur einen Fehler. In eine neue Automation einfügen (In YAML bearbeiten) und die Benachrichtigungs-Aktionen durch die eigenen ersetzen. Ein bestandener Test räumt die Meldung ab.",
      gwAutoAlias: "Alarm-Gateway alle 7 Tage testen", gwAutoTitle: "Alarm-Gateway: Test fehlgeschlagen",
      copy: "Kopieren", copied: "Kopiert", close: "Schließen", backToSensors: "Alle Sensoren", sensorMissing: "UniFi Protect führt diesen Sensor nicht.",
      lastEvents: "Letzte Ereignisse", glassBreaks: "Glasbrüche", glassBreaksHelp: "Die letzten 20 Glasbrüche, die hier angekommen sind. UniFi Protect selbst hat nur den letzten, bis er dort bestätigt wird.", closed: "Geschlossen", opened: "Offen", sinceOpened: "Zuletzt geöffnet oder geschlossen", motion: "Bewegung", lastMotion: "Letzte Bewegung",
      leak: "Wasser", dry: "Trocken", lastLeak: "Wasser seit", tampered: "Manipulation", tamperedSince: "Manipulation seit", lastAlarm: "Letzter Alarm",
      vaping: "Vapen erkannt", batteryLow: "schwach", mount: "Montiert an", mount_door: "Tür", mount_window: "Fenster", mount_garage: "Garagentor", mount_leak: "Boden (Wasser)", openSensor: "Einen Sensor antippen für seine Details.",
      field_glass_break_minutes: "Glasbruch anzeigen für",
      help_glass_break_minutes: "Wie lange „Glasbruch“ nach einem Glasbruch an bleibt, auch wenn er inzwischen in UniFi Protect bestätigt wurde. Protect merkt sich nur die Zeit und keinen Zustand, der endet. Standard 5 Minuten.",
      cardNotices: "Meldungen in UniFi Network",
      field_clear_outage_notice: "„Multiple Internet Disconnections“ als gelesen markieren",
      help_clear_outage_notice: "Innerhalb von etwa einer Minute; der Eintrag bleibt im Protokoll von UniFi Network. UniFi Network kann nur alle kritischen Meldungen auf einmal markieren, deshalb bleibt alles offen, solange eine andere ungelesen ist. Schreibt mit dem Admin-Benutzer.",
      clearBreaks: "Glasbrüche automatisch bestätigen, wenn unscharf",
      clearBreaksHelp: "Zum Beispiel für Sensoren, die auch Geschirr hören. Ein Glasbruch, der bei unscharfem Alarm in UniFi Protect ankam, wird dort innerhalb von etwa einer Minute bestätigt („Clear Event“); im Verlauf hier und in Protect bleibt er stehen. Einer bei scharfem oder gerade scharf werdendem Alarm bleibt offen, ebenso jeder, solange der Zustand nicht lesbar ist. Liest den Zustand mit dem API-Key von UniFi Protect und schreibt mit dem Admin-Benutzer, der dafür Schreibrechte in UniFi Protect braucht.",
      cardAir: "Messwerte", cardAirQuality: "Luftqualität",
      field_air_interval_seconds: "Neuer Wert höchstens alle",
      help_air_interval_seconds: "Sekunden zwischen zwei Werten eines Messwerts in Home Assistant; der neueste folgt, sobald sie vorbei sind. Manche Messwerte ändern sich alle paar Sekunden und würden den Verlauf füllen. Vape-Erkennung, Zielbereiche und Bewertungen erscheinen immer sofort. 0: jede Änderung. Standard 60.",
      cardAirControls: "Bedienelemente",
      cardAirControlsHelp: "Schalter, Zahlen und eine Auswahl an jedem Luftqualitätssensor für das, was sonst in UniFi Protect eingestellt wird. Sie schreiben mit dem Admin-Benutzer, der dafür Schreibrechte in UniFi Protect braucht.",
      field_air_controls: "Bedienelemente anlegen",
      help_air_controls: "LED-Helligkeit und -Messwert, Statusleuchte, Nachtmodus, Vape-Empfindlichkeit, die Ereignisse je Messwert und seine Grenzen (zunächst deaktiviert). Aus: Diese Entitäten werden entfernt.",
      clearNeedsKey: "Nur mit dem API-Key von UniFi Protect: über „Neu konfigurieren“ eintragen oder anlegen lassen.",
      airNeedsAdmin: "Nur mit den Admin-Funktionen: über „Neu konfigurieren“ einschalten.",
      airHelp: "Die Messwerte, wie UniFi Protect sie meldet und bewertet. Einen Zielbereich legt man in UniFi Protect fest.",
      airReading: "Messwert",
      airValue: "Wert",
      airRating: "Bewertung",
      safeZone: "Zielbereich",
      outsideZone: "Außerhalb", outsideHead: "Außerhalb des Zielbereichs",
      airUpdate: "Update verfügbar",
      noReadings: "Der Sensor meldet keine Messwerte.",
      rating_good: "Gut",
      rating_moderate: "Mäßig",
      rating_poor: "Schlecht",
      rating_neutral: "Neutral",
      rating_safe: "Unauffällig",
      rating_detected: "Erkannt",
      air_aqi: "AQI",
      air_co2: "CO2",
      air_pm1p0: "PM1.0",
      air_pm2p5: "PM2.5",
      air_pm4p0: "PM4.0",
      air_pm10p0: "PM10",
      air_tvoc: "TVOC-Index",
      air_voc: "VOC-Index",
      air_nox: "NOx-Index",
      air_vape: "Vape-Index",
      air_temperature: "Temperatur",
      air_humidity: "Luftfeuchtigkeit",
    },
  };

  // Colours of the uplinks in the chart: the theme's, in failover order
  const SERIES = ["var(--primary-color)", "var(--orange-color, #ff9800)", "var(--green-color, #4caf50)", "var(--purple-color, #9c27b0)"];
  // The colour of each state, besides its icon and its word
  const STATE_COLOR = {
    ok: "var(--success-color, #43a047)", err: "var(--error-color, #db4437)", warn: "var(--warning-color, #ffa600)",
    on: "var(--primary-color)", unknown: "var(--secondary-text-color)", ip: "var(--secondary-text-color)",
    alert: "var(--warning-color, #ffa600)",
  };
  // Each kind of history entry: its icon, its colour (a state above) and its word
  const KIND = {
    warn: ["warn", "warn", "evSwitch"], ok: ["ok", "ok", "evBack"], err: ["err", "err", "evDown"],
    ip: ["ip", "ip", "evChange"], alert: ["alert", "alert", "evStale"],
    unstable: ["alert", "alert", "evUnstable"], lost: ["err", "err", "evLost"],
  };

  const esc = (text) =>
    String(text ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const time = (iso) => (iso ? Date.parse(iso) : NaN);

  // Numbers as Home Assistant writes them: the number format of the user's profile
  const numberLocale = (hass) => {
    const format = hass?.locale?.number_format;
    if (format === "system") return undefined;
    return { comma_decimal: "en-US", decimal_comma: "de", space_comma: "fr", none: "en-US" }[format] ||
      hass?.locale?.language || hass?.language || "en";
  };
  // A number for reading, with d decimals
  const formatNumber = (hass, v, d = 1) => (Number.isFinite(v)
    ? v.toLocaleString(numberLocale(hass), { minimumFractionDigits: d, maximumFractionDigits: d, useGrouping: hass?.locale?.number_format !== "none" })
    : "–");

  // A number for a field: the profile's decimal sign, no grouping, "" for none
  const formatInput = (hass, v) => (Number.isFinite(v)
    ? v.toLocaleString(numberLocale(hass), { useGrouping: false, maximumFractionDigits: 3 })
    : "");

  // In-app navigation like Home Assistant's own links, no page reload
  const navigate = (url, replace = false) => {
    if (replace) window.history.replaceState(null, "", url);
    else window.history.pushState(null, "", url);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace } }));
  };

  class NetworkPlusPanel extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: "open" });
      this._tab = AREAS[0][3][0][0];
      // The console chosen (?console=<entry_id>); without one the first is shown
      this._chosen = null;
      this._data = null;
      this._consoles = [];
      // An error of the last request: {text, detail}
      this._note = null;
      // Shown at the bottom: {version}, asked for apart from the data, so it stays on an error
      this._about = null;
      this._frameKey = null;
      // Counts the requests: only the answer to the latest one counts
      this._request = 0;
      // Requests on their way (the refresh button spins) and when the data last came
      this._pending = 0;
      this._loadedAt = null;
      this._hid = 0;
      // The settings of the console shown, as saved ({entry_id, settings, speeds}),
      // the changes not saved yet by name, and the line after saving
      this._settings = null;
      this._edits = {};
      this._saveNote = null;
      this._saving = false;
      // Outages per uplink in the last 24 hours and 7 days, counted once per answer
      this._outageCounts = {};
      this._bindOnce();
    }

    set hass(hass) {
      const first = !this._hass;
      this._hass = hass;
      for (const el of this.shadowRoot.querySelectorAll("hass-tabs-subpage")) el.hass = hass;
      if (first) this._load();
      this._render();
    }

    set narrow(narrow) {
      this._narrow = narrow;
      this._render();
    }

    // The address: /<area>/<page>?console=<entry_id>; an old address goes to its new
    // place, an area alone to its first page, nothing to Uplinks
    set route(route) {
      const parts = (route?.path || "").split("/").filter(Boolean);
      const search = window.location.search;
      if (OLD_PAGES[parts[0]]) {
        navigate(`${PANEL_PATH}/${OLD_PAGES[parts[0]]}${search}`, true);
        return;
      }
      const area = AREAS.find((a) => a[0] === parts[0]);
      if (!area) {
        navigate(`${PANEL_PATH}/${AREAS[0][0]}/${AREAS[0][3][0][0]}${search}`, true);
        return;
      }
      if (!area[3].some(([p]) => p === parts[1])) {
        navigate(`${PANEL_PATH}/${area[0]}/${area[3][0][0]}${search}`, true);
        return;
      }
      const wanted = new URLSearchParams(search).get("console");
      // Another area chosen in the header (its address has no query): the console stays
      if (!wanted && this._chosen) {
        window.history.replaceState(null, "", `${window.location.pathname}?console=${encodeURIComponent(this._chosen)}`);
      }
      const href = window.location.pathname + window.location.search;
      // The same address again (Home Assistant after the query was read): nothing to do
      if (href === this._href && this._tab === parts[1]) return;
      this._href = href;
      this._route = { prefix: PANEL_PATH, path: `/${area[0]}/${parts[1]}` };
      this._tab = parts[1];
      // A drill's steps: /tests/drills/<start of the drill>; a sensor: /protect/sensors/<ID>
      this._detail = (parts[1] === "drills" || parts[1] === "sensors") && parts[2] ? decodeURIComponent(parts[2]) : null;
      if (wanted && wanted !== this._chosen) {
        this._chosen = wanted;
        this._data = null;
        this._note = null;
        this._forgetSettings();
        this._load();
      }
      this._render();
    }

    set panel(panel) {
      this._panelInfo = panel;
    }

    connectedCallback() {
      this._timer = window.setInterval(() => this._load(), REFRESH);
      this._onVisible = () => document.visibilityState === "visible" && this._load();
      document.addEventListener("visibilitychange", this._onVisible);
      // Home Assistant passes a new route only when the path changes: an address
      // that changes only its query (another console) is read here
      this._onLocation = () => {
        const { pathname, search } = window.location;
        if (!pathname.startsWith(`${PANEL_PATH}/`) || pathname + search === this._href) return;
        this.route = { prefix: PANEL_PATH, path: pathname.slice(PANEL_PATH.length) };
      };
      window.addEventListener("location-changed", this._onLocation);
      window.addEventListener("popstate", this._onLocation);
      if (this._hass) this._load();
    }

    disconnectedCallback() {
      window.clearInterval(this._timer);
      window.clearTimeout(this._fast);
      document.removeEventListener("visibilitychange", this._onVisible);
      window.removeEventListener("location-changed", this._onLocation);
      window.removeEventListener("popstate", this._onLocation);
    }

    get _lang() {
      return this._hass?.language || "en";
    }

    get _texts() {
      return TEXTS[this._lang.split("-")[0]] || TEXTS.en;
    }

    _t(key, values = {}) {
      const text = this._texts[key] ?? TEXTS.en[key];
      return text.replace(/\{(\w+)\}/g, (_, name) => values[name] ?? "");
    }

    // The address of a page, with the console chosen
    _path(area, page, console = this._chosen) {
      return `${PANEL_PATH}/${area}/${page}${console ? `?console=${encodeURIComponent(console)}` : ""}`;
    }

    // One drill: its start in the address, so back and reload keep it
    _openDrill(at) {
      navigate(this._path("tests", `drills/${encodeURIComponent(at)}`));
    }

    // The row of a table that opens its details
    _openRow(e) {
      const row = e.target.closest?.(".link")?.dataset;
      if (row?.drill) this._openDrill(row.drill);
      if (row?.sensor) this._openSensor(row.sensor);
      if (row?.page) navigate(this._path("protect", row.page));
    }

    // One sensor of UniFi Protect, by its ID; none: back to the list
    _openSensor(id) {
      navigate(this._path("protect", id ? `sensors/${encodeURIComponent(id)}` : "sensors"));
    }

    // Fetches the page's data over the WebSocket; refresh calls it again. An answer
    // that arrives after a newer request was sent (another console chosen
    // meanwhile) is dropped, so it cannot bring back the old console.
    async _load() {
      if (!this._hass || document.visibilityState === "hidden") return;
      const request = ++this._request;
      const wanted = this._chosen;
      const msg = { type: `${DOMAIN}/overview` };
      if (wanted) msg.entry_id = wanted;
      if (!this._about) {
        // The version comes from manifest.json at run time (async_get_integration)
        this._hass.callWS({ type: `${DOMAIN}/about` })
          .then((about) => { this._about = about; this._render(); })
          .catch(() => {});
      }
      this._pending += 1;
      this._busy();
      try {
        const data = await this._hass.callWS(msg);
        if (request !== this._request) return;
        this._data = data;
        this._outageCounts = this._countOutages(data.console);
        this._consoles = data.consoles;
        this._note = null;
        this._loadedAt = Date.now();
      } catch (err) {
        if (request !== this._request) return;
        this._data = null;
        this._note = this._error(err);
        // A console the address asks for that is not there: the line says so, and
        // the choice offers the others (not one of them silently in its place)
        if (err?.code === "not_found" && wanted) {
          try {
            const all = await this._hass.callWS({ type: `${DOMAIN}/overview` });
            if (request === this._request) this._consoles = all.consoles;
          } catch {
            // The line above already says that it did not work
          }
        }
      } finally {
        this._pending -= 1;
        this._busy();
      }
      if (request === this._request) this._render();
      // While a speed test over the backup runs and its page is open, every 2 s instead of every 30
      window.clearTimeout(this._fast);
      const running = this._tab === "backuptest" && this._data?.console?.backup_test && !this._data.console.backup_test.ended_at;
      if (running && request === this._request) this._fast = window.setTimeout(() => this._load(), 2000);
    }

    // ---- Building blocks ----

    // The (i): Home Assistant's icon button with its tooltip; a tap or Enter shows it, as hovering does
    _help(text) {
      if (!text) return "";
      const id = `help${++this._hid}`;
      return `<ha-icon-button class="help" id="${id}" path="${MDI.info}" label="${esc(this._t("info"))}"></ha-icon-button>` +
        `<ha-tooltip for="${id}" placement="top" trigger="hover click">${esc(text)}</ha-tooltip>`;
    }

    // A card, its title with an (i) when it has something to explain; the title is HTML
    _card(title, body, help = "", cls = "", actions = "") {
      const head = title ? `<h1 class="card-header">${title}${this._help(help)}</h1>` : "";
      const content = body ? `<div class="card-content${title ? "" : " top"}">${body}</div>` : "";
      return `<ha-card${cls ? ` class="${cls}"` : ""}>${head}${content}${actions ? `<div class="card-actions">${actions}</div>` : ""}</ha-card>`;
    }

    // One line of state, the why behind its (i)
    _alert(kind, text, help = "") {
      const end = help ? `<span slot="action" class="alertact">${this._help(help)}</span>` : "";
      return `<ha-alert alert-type="${kind}">${esc(text)}${end}</ha-alert>`;
    }

    // An error of a call: one line by its kind, what Home Assistant said behind the (i)
    _error(err) {
      const text = (err?.code && this._texts[`e_${err.code}`]) || this._t("e_other");
      const said = err?.message || (typeof err === "string" ? err : "");
      return { text, detail: said && said !== text ? `${this._t("errDetail")}: ${said}` : "" };
    }

    // A state as Home Assistant's badge: icon, word and colour
    _badge(text, kind = "", icon = "") {
      const color = STATE_COLOR[kind] || "var(--secondary-text-color)";
      return `<ha-badge style="--badge-color:${color}">${icon ? `<ha-svg-icon slot="icon" path="${MDI[icon]}"></ha-svg-icon>` : ""}${esc(text)}</ha-badge>`;
    }

    // The refresh button spins while a request is on its way
    _busy() {
      this.shadowRoot.getElementById("refresh")?.classList.toggle("spin", this._pending > 0);
    }

    // One listener each on the shadow root: the content under it is redrawn
    _bindOnce() {
      const root = this.shadowRoot;
      root.addEventListener("click", (e) => {
        const act = e.target.closest?.("[data-act]")?.dataset.act;
        if (act === "refresh") {
          // Unsaved changes stay; without any the settings are read again too
          if (!this._dirty) this._settings = null;
          this._load();
        }
        if (act === "integration") navigate(INTEGRATION_PATH);
        if (act === "save") this._saveSettings();
        if (act === "backup-ask") { this._backupAsk = true; this._backupNote = null; this._render(); }
        if (act === "backup-cancel") { this._backupAsk = false; this._render(); }
        if (act === "backup-start") this._startBackupTest();
        // The tab of the page open again: from a drill's steps back to every drill
        if (this._detail && e.target.closest?.("ha-tab-group-tab")?.getAttribute("panel") === this._tab) {
          navigate(this._path("tests", this._tab));
        }
        if (act === "gateway-test") this._testGateway(e.target.closest("[data-id]").dataset.id);
        if (act === "automation") this._openAutomation(e.target.closest("[data-id]").dataset.id);
        // Its button, or a click beside it, which the dialog itself gets
        if (act === "overlay-close" || e.target.id === "overlay") root.getElementById("overlay").close();
        if (act === "sensors") this._openSensor();
        if (act === "copy") this._copy(e.target.closest("[data-act]"));
        this._openRow(e);
      });
      root.addEventListener("keydown", (e) => {
        if (e.key === "Enter") this._openRow(e);
      });
      // Home Assistant's tabs of the pages of an area
      root.addEventListener("wa-tab-show", (e) => {
        const page = e.detail?.name;
        if (e.target?.id === "subtabs" && page && page !== this._tab) navigate(this._path(areaOf(page)[0], page));
      });
      // Another console: into the address, so reload and back keep it
      root.addEventListener("selected", (e) => {
        if (e.target?.id !== "console") return;
        const value = e.detail?.value;
        if (!value || value === this._shownConsole) return;
        // The address chooses it: the route then loads the console at once
        navigate(this._path(areaOf(this._tab)[0], this._tab, value));
      });
    }

    // ---- Drawing ----

    get _shownConsole() {
      return this._chosen || this._data?.console?.entry_id || this._consoles[0]?.entry_id || null;
    }

    _render() {
      if (!this._hass) return;
      const key = [this._tab, !!this._narrow, this._lang].join("|");
      if (key !== this._frameKey) {
        this._frameKey = key;
        this._frame();
      }
      this._choice();
      this._hid = 0;
      const html = (this._note ? this._alert("error", this._note.text, this._note.detail) : "") + this._content();
      const sheet = this.shadowRoot.getElementById("sheet");
      // Drawn anew only when it changed, so an open (i) stays open through a refresh,
      // and not while a field has the focus, so the input is not lost
      if (html !== this._sheetHtml && !this._typing()) {
        this._sheetHtml = html;
        sheet.innerHTML = html;
        this._hydrate(sheet);
      }
      this._fab();
      // The version line: only on the first page of Settings, also when the data failed
      const about = this.shadowRoot.getElementById("about");
      about.hidden = this._tab !== VERSION_PAGE;
      about.textContent = this._about?.version && !about.hidden
        ? this._t("about", { version: this._about.version })
        : "";
      // When the page last got its data
      this.shadowRoot.getElementById("stamp").textContent = this._loadedAt
        ? this._t("asOf", { t: new Date(this._loadedAt).toLocaleTimeString(this._lang, { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" }) })
        : "";
      this._busy();
    }

    // The parts that stay while the page is open: Home Assistant's frame with the
    // areas as tabs, the pages of the area, the console choice, the sheet and the version line
    _frame() {
      const area = areaOf(this._tab);
      const pages = area[3].length < 2 ? "" : `<ha-tab-group id="subtabs" class="subtabs">${area[3].map(([page, label]) =>
        `<ha-tab-group-tab slot="nav" panel="${page}"${page === this._tab ? " active" : ""}>${esc(this._t(label))}</ha-tab-group-tab>`).join("")}</ha-tab-group>`;
      this.shadowRoot.innerHTML = `
        <style>${STYLE}</style>
        <hass-tabs-subpage id="frame" main-page>
          <div slot="toolbar-icon" class="actions"><span class="stamp" id="stamp"></span>
            <ha-icon-button id="refresh" data-act="refresh" label="${esc(this._t("refresh"))}" path="${MDI.refresh}"></ha-icon-button>
            <ha-icon-button id="integration" data-act="integration" label="${esc(this._t("integration"))}" path="${MDI.integration}"></ha-icon-button></div>
          <div class="page${this._narrow ? " narrow" : ""}">${pages}
            <div class="sheet"><div class="choice" id="choice" hidden></div><div class="body" id="sheet"></div></div>
            <div class="about" id="about"></div></div>
          <dialog id="overlay" aria-labelledby="overlay-title"></dialog>
          <ha-button slot="fab" id="save" size="l" data-act="save" hidden><ha-svg-icon slot="start" path="${MDI.save}"></ha-svg-icon>${esc(this._t("save"))}</ha-button>
        </hass-tabs-subpage>`;
      const frame = this.shadowRoot.getElementById("frame");
      frame.hass = this._hass;
      frame.tabs = AREAS.map(([id, ic, label]) => ({ path: `${PANEL_PATH}/${id}`, name: this._t(label), iconPath: MDI[ic] }));
      frame.route = this._route || { prefix: PANEL_PATH, path: `/${area[0]}/${this._tab}` };
      this._sheetHtml = null;
    }

    // The console choice, Home Assistant's select, with more than one console
    _choice() {
      const box = this.shadowRoot.getElementById("choice");
      const consoles = this._consoles;
      box.hidden = consoles.length < 2;
      if (box.hidden) return;
      let select = box.querySelector("ha-select");
      if (!select) {
        select = document.createElement("ha-select");
        select.id = "console";
        box.appendChild(select);
      }
      select.label = this._t("console");
      const options = consoles.map((c) => ({ value: c.entry_id, label: c.title }));
      if (JSON.stringify(options) !== JSON.stringify(select.options)) select.options = options;
      // A console the address asks for that is not there is shown as nothing chosen
      const shown = consoles.some((c) => c.entry_id === this._shownConsole) ? this._shownConsole : undefined;
      if (select.value !== shown) select.value = shown;
    }

    _content() {
      if (this._note) return "";
      if (!this._data) return `<div class="muted">${esc(this._t("loading"))}</div>`;
      if (!this._data.consoles.length) return this._alert("info", this._t("noConsole"), this._t("noConsoleWhy"));
      const c = this._data.console;
      if (!c) {
        const known = this._data.consoles.find((x) => x.entry_id === this._shownConsole);
        return known && !known.loaded
          ? this._alert("warning", this._t("notLoaded"), this._t("notLoadedWhy"))
          : `<div class="muted">${esc(this._t("loading"))}</div>`;
      }
      switch (this._tab) {
        case "history": return this._history(c);
        case "addresses": return this._addresses(c);
        case "speedtests": return this._speedtests(c);
        case "drills": return this._drills(c);
        case "backuptest": return this._backupTest(c);
        case "now": return this._remoteNow(c);
        case "sessions": return this._sessions(c);
        case "devices": return this._known(c);
        case "overview":
        case "superlink":
        case "sensors": return this._protect(c);
        case "lines":
        case "backup":
        case "protect":
        case "keep": return this._settingsPage(c);
        case "log": return this._log(c);
        default: return this._status(c);
      }
    }

    // Formatting in the number format and language of Home Assistant
    _num(v, d = 0) {
      return formatNumber(this._hass, v, d);
    }

    _when(iso) {
      const ms = time(iso);
      if (!Number.isFinite(ms)) return "–";
      return new Date(ms).toLocaleString(this._lang, { dateStyle: "medium", timeStyle: "short" });
    }

    _clock(iso) {
      const ms = time(iso);
      return Number.isFinite(ms) ? new Date(ms).toLocaleTimeString(this._lang, { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "–";
    }

    _day(iso) {
      return new Date(time(iso)).toLocaleDateString(this._lang, { weekday: "long", day: "numeric", month: "long", year: "numeric" });
    }

    _duration(seconds) {
      if (!Number.isFinite(seconds) || seconds < 0) return "–";
      const s = Math.round(seconds);
      if (s < 60) return `${s} s`;
      const m = Math.floor(s / 60);
      if (m < 60) return `${m} min${s % 60 ? ` ${s % 60} s` : ""}`;
      const h = Math.floor(m / 60);
      if (h < 48) return `${h} h${m % 60 ? ` ${m % 60} min` : ""}`;
      return `${Math.floor(h / 24)} d${h % 24 ? ` ${h % 24} h` : ""}`;
    }

    _bytes(b) {
      if (!Number.isFinite(b)) return "–";
      return b >= 1e9 ? `${this._num(b / 1e9, 2)} GB` : `${this._num(b / 1e6, 0)} MB`;
    }

    _name(c, key) {
      return c.uplinks.find((u) => u.key === key)?.name || key || "–";
    }

    _kv(rows) {
      return `<table class="kv">${this._kvRows(rows)}</table>`;
    }

    _kvRows(rows) {
      return rows.filter(Boolean).map(([k, v]) => `<tr><th>${esc(k)}</th><td>${v}</td></tr>`).join("");
    }

    // Rows that belong together, with a line only between the groups
    _kvGroups(...groups) {
      return `<table class="kv groups">${groups.filter((rows) => rows.length).map((rows) => `<tbody>${this._kvRows(rows)}</tbody>`).join("")}</table>`;
    }

    _online(state) {
      return state === true ? this._badge(this._t("online"), "ok", "ok")
        : state === false ? this._badge(this._t("offline"), "err", "err")
          : this._badge(this._t("unknown"), "unknown", "unknown");
    }

    // Uplinks › Status: the console's summary, every uplink, the LTE backup
    _status(c) {
      const h = c.history;
      const lastSwitch = [...h.events].reverse().find((e) => e.type === "failover" || e.type === "restored");
      const lastTest = h.speedtests[h.speedtests.length - 1];
      const lastDrill = h.drills[h.drills.length - 1];
      const summary = this._kv([
        [this._t("activeUplink"), `${esc(this._name(c, c.active))}${c.active && c.active !== c.primary ? ` ${this._badge(this._t("backup"), "warn")}` : ""}`],
        [this._t("latency"), Number.isFinite(c.latency) ? `${this._num(c.latency)} ms` : "–"],
        c.admin && [this._t("backupEnforced"), c.backup_enforced == null ? "–" : esc(this._t(c.backup_enforced ? "yes" : "no"))],
        [this._t("lastSwitch"), lastSwitch ? `${esc(this._when(lastSwitch.at))} · ${esc(this._t(lastSwitch.type === "failover" ? "failover" : "restored", { to: lastSwitch.to_uplink_name || this._name(c, lastSwitch.to_uplink) }))}` : esc(this._t("never"))],
        [this._t("lastSpeedtest"), lastTest ? `${esc(this._when(lastTest.at))} · ${this._speeds(lastTest)}` : esc(this._t("never"))],
        [this._t("lastDrill"), lastDrill ? `${esc(this._when(lastDrill.at))} · → ${esc(this._duration(lastDrill.failover_seconds))} · ← ${esc(this._duration(lastDrill.restore_seconds))}` : esc(this._t("never"))],
      ]);
      const model = [c.gateway.model, c.gateway.version].filter(Boolean).join(" · ");
      let html = c.internet_lost_since ? this._alert("error", this._t("lost", { t: this._when(c.internet_lost_since) })) : "";
      html += this._card(`<span>${esc(c.title)}</span> <span class="muted head-note">${esc(model)}</span>`, summary);
      html += this._networks(c);
      // The LTE device and the uplink it carries (the one without a port) are one card,
      // as long as it is clear that they belong together
      const mobile = c.uplinks.filter((u) => !u.port);
      const joined = c.lte.length === 1 && mobile.length === 1;
      html += `<div class="grid wide">`;
      for (const u of c.uplinks) html += this._uplinkCard(c, u, joined && !u.port ? c.lte[0] : null);
      if (!joined) for (const l of c.lte) html += this._card(`<span>${esc(l.name)}</span><span class="badges">${this._online(l.connected)}</span>`, this._kvGroups(this._lteDevice(l), this._ltePlan(l)));
      return html + `</div>`;
    }

    // An uplink: first what every uplink has, in the same order on each card so that
    // they compare side by side, then its port or its LTE device with the SIM card's plan
    _uplinkCard(c, u, lte) {
      const badges = [
        u.status_stale ? this._badge(this._t("stale"), "alert", "alert") : this._online(u.online),
        u.unstable ? this._badge(this._t("unstable"), "alert", "alert") : "",
        u.key === c.active ? this._badge(this._t("active"), "on") : "",
        u.key === c.primary ? this._badge(this._t("preferred")) : "",
      ].join("");
      const slow = Number.isFinite(u.expected_speed) && Number.isFinite(u.link_speed) && (u.link_speed < u.expected_speed || u.full_duplex === false);
      const speed = u.port
        ? `${Number.isFinite(u.link_speed) ? `${this._num(u.link_speed)} Mbit/s · ${esc(this._t(u.full_duplex === false ? "halfDuplex" : "fullDuplex"))}` : "–"}` +
          `${Number.isFinite(u.expected_speed) ? ` <span class="${slow ? "bad" : "muted"}">(${esc(this._t("expected"))} ${this._num(u.expected_speed)}${slow ? `, ${esc(this._t("slow"))}` : ""})</span>` : ""}`
        : null;
      const alerts = (u.status_stale ? this._alert("warning", this._t("staleNote")) : "") + (u.unstable
        ? this._alert("warning", this._t("unstableNote", { n: this._num(u.unstable.outages), t: this._when(u.unstable.since), q: this._duration(60 * c.stable_after_minutes) }))
        : "");
      const [day, week] = this._outageCounts[u.key] || [0, 0];
      return this._card(`<span>${esc(u.name)}</span><span class="badges">${badges}</span>`, alerts + this._kvGroups(
        [
          [this._t("latency"), this._unit(u.latency, "ms") || "–"],
          [this._t("availability"), Number.isFinite(u.availability) ? `${this._num(u.availability, 1)} %` : "–"],
          [this._t("outages"), esc(this._t("outagesCount", { d: this._num(day), w: this._num(week) }))],
        ],
        speed ? [[this._t("linkSpeed"), speed]] : [],
        lte ? this._lteDevice(lte) : [],
        lte ? this._ltePlan(lte) : [],
      ));
    }

    // The LTE device: its signal, and its state only while it is not connected and ready
    _lteDevice(l) {
      return [
        [this._t("signal"), this._unit(Number.isFinite(l.rsrp) ? l.rsrp : l.rssi, "dBm") || "–"],
        (l.connected === false || (l.state && l.state !== "ready")) &&
          [this._t("state"), [l.connected === false && this._t("offline"), l.state].filter(Boolean).map(esc).join(" · ")],
      ];
    }

    // The plan of its SIM card
    _ltePlan(l) {
      const share = Number.isFinite(l.used_percent) ? l.used_percent : null;
      const warnAt = Number.isFinite(l.warning_bytes) && l.limit_bytes ? (100 * l.warning_bytes) / l.limit_bytes : null;
      // The bar and its warning mark say in words what they show
      const label = share == null ? "" : warnAt == null
        ? this._t("lteUsed", { p: this._num(share, 1) })
        : this._t("lteWarn", { p: this._num(share, 1), w: this._num(warnAt, 0) });
      const bar = share == null ? "" :
        `<div class="bar" role="img" aria-label="${esc(label)}"><div style="width:${Math.min(share, 100)}%"></div>${warnAt == null ? "" : `<i style="left:${warnAt.toFixed(1)}%"></i>`}</div>`;
      return [
        [this._t("used"), `${this._bytes(l.used_bytes)}${Number.isFinite(l.limit_bytes) ? ` / ${this._bytes(l.limit_bytes)} <span class="nowrap">(${this._num(share, 1)} %)</span>` : ""}${bar}`],
        l.period_start && [this._t("since"), esc(this._when(l.period_start))],
        this._lteForecast(l),
        this._lteSource(l),
      ];
    }

    // With a forecast entity set: whether the plan lasts, by that entity
    // Which entity it is stays in the settings: the page names no entity IDs
    _lteForecast(l) {
      const f = l.forecast;
      if (!f) return null;
      if (f.short != null) return [this._t("forecast"), esc(this._t(f.short ? "forecastShort" : "forecastOk"))];
      const at = f.reported_at ? this._when(f.reported_at) : "–";
      return [this._t("forecast"), this._twoLines(esc(this._t("forecastUnknown")), this._t(`ep_${f.problem}`, { t: at }))];
    }

    // A value with a quieter second line below it
    _twoLines(first, second) {
      return `${first}<div class="muted">${esc(second)}</div>`;
    }

    // Only while the entity set for the usage does not count: then the console's counter does, and why
    _lteSource(l) {
      const ext = l.external;
      if (!ext || l.source === "external") return null;
      const at = ext.reported_at ? this._when(ext.reported_at) : "–";
      return [this._t("source"), this._twoLines(esc(this._t("sourceUnifi")), this._t("sourceWhy", { why: this._t(`ep_${ext.problem}`, { t: at }) }))];
    }

    // Outages per uplink in the last day and week, in one pass over the history:
    // the page draws far more often than it gets new data
    _countOutages(c) {
      const counts = {};
      const now = Date.now();
      for (const e of c?.history.events || []) {
        if (e.type !== "uplink_down") continue;
        const age = now - time(e.at);
        if (!(age <= 7 * 864e5)) continue;
        const count = (counts[e.uplink] ||= [0, 0]);
        if (age <= 864e5) count[0] += 1;
        count[1] += 1;
      }
      return counts;
    }

    // ---- Settings ----

    get _dirty() {
      return Object.keys(this._edits).length > 0;
    }

    _forgetSettings() {
      this._settings = null;
      this._edits = {};
      this._saveNote = null;
    }

    async _loadSettings(entryId) {
      if (this._settingsLoading === entryId) return;
      this._settingsLoading = entryId;
      try {
        const result = await this._hass.callWS({ type: `${DOMAIN}/settings`, entry_id: entryId });
        if (entryId === this._shownConsole) this._settings = { ...result, entry_id: entryId };
      } catch (err) {
        // Read again with refresh, not with every redraw
        if (entryId === this._shownConsole) this._settings = { entry_id: entryId, failed: this._error(err) };
      } finally {
        this._settingsLoading = null;
      }
      this._render();
    }

    // Settings › a page: the settings of its topic, in cards, as Home Assistant's rows
    _settingsPage(c) {
      const st = this._settings?.entry_id === c.entry_id ? this._settings : null;
      if (!st) {
        this._loadSettings(c.entry_id);
        return `<div class="muted">${esc(this._t("loading"))}</div>`;
      }
      if (st.failed) return this._alert("error", st.failed.text, st.failed.detail);
      let html = this._saveNote ? this._alert(this._saveNote.kind, this._saveNote.text, this._saveNote.detail) : "";
      for (const [title, help, fields, needs] of SETTING_PAGES[this._tab] || []) {
        const rows = fields === "speeds"
          ? st.speeds.map((f) => this._row(f.key, this._t("field_speed", { u: f.name }), f.value, "Mbit/s", this._t("help_speed")))
          : fields === "clear_glass_breaks"
          ? st.clear_glass_breaks.map((f) => this._row(f.key, f.name, f.value, "", "", "switch"))
          : fields.map(([name, unit, kind]) => this._row(name, this._t(`field_${name}`),
            kind === "entity" ? st.entities?.[name] : kind === "switch" ? st.switches?.[name] : st.settings[name]?.value, unit, this._t(`help_${name}`), kind));
        if (!rows.length) continue;
        // Both write to the console, which only the admin features do
        const missing = needs && !c.admin ? "airNeedsAdmin" : needs === "key" && !st.protect_api_key ? "clearNeedsKey" : "";
        const body = missing ? `<div class="muted note">${esc(this._t(missing))}</div>` : rows.join("");
        html += this._card(esc(this._t(title)), body, help ? this._t(help) : "", "settings");
      }
      return html;
    }

    // A setting: Home Assistant's row with its name and (i), the field at the end
    // The slot carries what its field needs: name, saved value, unit and label
    _row(name, label, value, unit, help, kind = "") {
      return `<ha-settings-row${this._narrow ? " narrow" : ""} wrap-heading>` +
        `<span slot="heading" class="heading">${esc(label)}${this._help(help)}</span>` +
        `<div class="haform${kind ? ` ${esc(kind)}` : ""}" data-form="${esc(name)}" data-kind="${esc(kind)}" data-v="${esc(String(value ?? ""))}" data-unit="${esc(unit)}" data-label="${esc(label)}"></div></ha-settings-row>`;
    }

    // The fields, Home Assistant's form with a text field in the number format, made
    // once the HTML is in the page; a change is kept until saved
    _hydrate(root) {
      for (const slot of root.querySelectorAll("[data-form]")) {
        const { form: name, kind, unit, label, v } = slot.dataset;
        // An entity picker keeps the entity ID, a switch true or false, every other field a number
        const entity = kind === "entity", toggle = kind === "switch";
        const saved = toggle ? v === "true" : v === "" ? null : entity ? v : Number(v);
        const form = document.createElement("ha-form");
        form.hass = this._hass;
        form.schema = [{
          name, label: "",
          selector: entity ? { entity: { filter: ENTITY_FILTERS[name] || DATA_SIZE } } : toggle ? { boolean: {} } : { text: unit ? { suffix: unit } : {} },
        }];
        form.computeLabel = () => "";
        const shown = name in this._edits ? this._edits[name] : saved;
        form.data = { [name]: toggle ? shown : entity ? shown ?? undefined : formatInput(this._hass, shown) };
        this._ariaName(form, label);
        form.addEventListener("value-changed", (e) => {
          form.data = e.detail.value;
          const raw = e.detail.value[name];
          const value = toggle ? raw === true : raw === "" || raw == null ? null : entity ? String(raw) : numOrNull(raw);
          if (value === saved) delete this._edits[name];
          else this._edits[name] = value;
          this._saveNote = null;
          this._fab();
        });
        slot.append(form);
      }
    }

    // The input deep in Home Assistant's field gets the name the row shows beside it
    async _ariaName(form, name, tries = 10) {
      await form.updateComplete;
      const find = (root) => {
        for (const el of root.querySelectorAll("*")) {
          if (el.tagName === "INPUT") return el;
          const deep = el.shadowRoot && find(el.shadowRoot);
          if (deep) return deep;
        }
        return null;
      };
      const input = form.shadowRoot && find(form.shadowRoot);
      if (input) input.setAttribute("aria-label", name);
      else if (tries > 0) setTimeout(() => this._ariaName(form, name, tries - 1), 100);
    }

    // A redraw while a field has the focus would lose the input
    _typing() {
      return this.shadowRoot.activeElement?.tagName === "HA-FORM";
    }

    // The save button: only on the settings pages and while something differs from what is saved
    _fab() {
      const fab = this.shadowRoot.getElementById("save");
      if (!fab) return;
      const show = areaOf(this._tab)[0] === "settings" && this._dirty;
      fab.hidden = !show;
      fab.disabled = this._saving;
      this.shadowRoot.getElementById("frame").hasFab = show;
    }

    async _saveSettings() {
      const entryId = this._settings?.entry_id;
      if (!entryId || !this._dirty || this._saving) return;
      const sent = { ...this._edits };
      this._saving = true;
      this._fab();
      try {
        const result = await this._hass.callWS({ type: `${DOMAIN}/save_settings`, entry_id: entryId, settings: sent });
        this._settings = { ...result, entry_id: entryId };
        for (const name of Object.keys(sent)) if (this._edits[name] === sent[name]) delete this._edits[name];
        this._saveNote = { kind: "success", text: this._t("saved"), detail: "" };
      } catch (err) {
        this._saveNote = { kind: "error", ...this._error(err) };
      } finally {
        this._saving = false;
      }
      this._sheetHtml = null;
      this._render();
      this._load();
    }

    // Uplinks › Status: every local network, whether it reaches the internet now and over which uplink
    _networks(c) {
      if (!c.networks?.length) return "";
      // Each state with its own shape, word and colour; a cell's word is its label
      const mark = (value, yes, no) => {
        const [kind, word] = value === true ? ["ok", yes] : value === false ? ["err", no] : ["unknown", this._t("unknown")];
        return `<ha-svg-icon class="kind" style="color:${STATE_COLOR[kind]}" path="${MDI[kind]}" role="img" aria-label="${esc(word)}" title="${esc(word)}"></ha-svg-icon>`;
      };
      const head = `<tr><th>${esc(this._t("network"))}</th><th>${esc(this._t("internet"))}</th>` +
        c.uplinks.map((u) => `<th>${esc(u.name)}</th>`).join("") +
        `<th>${esc(this._t("redundancy"))}</th><th class="n">${esc(this._t("clients"))}</th></tr>`;
      // By the configuration: a second uplink carries the network (check), only one
      // (exclamation mark, a warning rather than an error), none (no internet access: –);
      // an unknown mark leaves it open
      const redundancy = (n) => {
        const marks = c.uplinks.map((u) => n.uplinks[u.key]);
        if (marks.includes(null) || marks.includes(undefined)) return mark(null);
        const carrying = marks.filter((v) => v === true).length;
        if (!carrying) return "–";
        const [kind, icon, word] = carrying > 1 ? ["ok", "ok", this._t("withBackup")] : ["warn", "alert", this._t("noBackup")];
        return `<ha-svg-icon class="kind" style="color:${STATE_COLOR[kind]}" path="${MDI[icon]}" role="img" aria-label="${esc(word)}" title="${esc(word)}"></ha-svg-icon>`;
      };
      const rows = c.networks.map((n) => `<tr><td>${esc(n.name)}</td><td>${mark(n.internet, `${this._t("internet")}: ${this._t("online")}`, `${this._t("internet")}: ${this._t("offline")}`)}</td>` +
        c.uplinks.map((u) => `<td>${mark(n.uplinks[u.key], `${u.name}: ${this._t("carries")}`, `${u.name}: ${this._t("notCarries")}`)}</td>`).join("") +
        `<td>${redundancy(n)}</td>` +
        `<td class="n">${Number.isFinite(n.clients) ? this._num(n.clients) : "–"}</td></tr>`).join("");
      return this._card(esc(this._t("networks")), `<div class="scroll"><table class="data">${head}${rows}</table></div>`, this._t("networksHelp"));
    }

    // A state as an icon with its word for the reader, in a state's colour
    _mark(icon, color, word) {
      return `<ha-svg-icon class="kind" style="color:${STATE_COLOR[color]}" path="${MDI[icon]}" role="img" aria-label="${esc(word)}"></ha-svg-icon>`;
    }

    // One line of a list: its mark (HTML), the time, a headline and a note
    _item(mark, at, title, note = "") {
      return `<div class="item">${mark}<span class="clock">${at ? esc(this._clock(at)) : ""}</span>` +
        `<div class="text"><span class="headline">${esc(title)}</span>${note ? `<span class="supporting">${esc(note)}</span>` : ""}</div></div>`;
    }

    // A number with its unit, or a dash
    _unit(v, unit) {
      return Number.isFinite(v) ? `${this._num(v)} ${unit}` : "–";
    }

    _speeds(s) {
      const parts = [];
      if (Number.isFinite(s.download)) parts.push(`↓ ${this._num(s.download)}`);
      if (Number.isFinite(s.upload)) parts.push(`↑ ${this._num(s.upload)} Mbit/s`);
      if (Number.isFinite(s.ping)) parts.push(`${this._num(s.ping)} ms`);
      if (s.uplink_name) parts.push(esc(s.uplink_name));
      return parts.join(" · ");
    }

    // Uplinks › History, newest first and by day; a return names how long the backup carried
    _history(c) {
      const h = c.history;
      const rows = [];
      const lastAt = {};
      for (const e of h.events) {
        const u = e.uplink_name || this._name(c, e.uplink);
        let title = "";
        let note = "";
        let kind = "";
        if (e.type === "failover") {
          title = this._t("failover", { to: e.to_uplink_name || this._name(c, e.to_uplink) });
          note = this._t("failoverFrom", { from: e.from_uplink_name || this._name(c, e.from_uplink) });
          kind = "warn";
          lastAt.failover = e.at;
        } else if (e.type === "restored") {
          title = this._t("restored", { to: e.to_uplink_name || this._name(c, e.to_uplink) });
          if (lastAt.failover) note = this._t("after", { d: this._duration((time(e.at) - time(lastAt.failover)) / 1000) });
          lastAt.failover = null;
          kind = "ok";
        } else if (e.type === "brief_failover") {
          title = this._t("brief");
          note = this._t("briefNote");
          kind = "warn";
        } else if (e.type === "uplink_down") {
          title = this._t("down", { u: u });
          kind = "err";
          lastAt[`down:${e.uplink}`] = e.at;
        } else if (e.type === "uplink_up") {
          title = this._t("up", { u: u });
          const down = lastAt[`down:${e.uplink}`];
          if (down) note = this._t("after", { d: this._duration((time(e.at) - time(down)) / 1000) });
          lastAt[`down:${e.uplink}`] = null;
          kind = "ok";
        } else if (e.type === "status_stale") {
          title = this._t("staleEvent", { u: u });
          note = this._t("staleEventNote");
          kind = "alert";
        } else if (e.type === "uplink_unstable") {
          title = this._t("unstableEvent", { u: u });
          note = this._t("unstableEventNote", { n: this._num(e.outages), w: this._num(e.window_minutes) });
          kind = "unstable";
        } else if (e.type === "uplink_stable") {
          title = this._t("stableEvent", { u: u });
          note = this._t("stableEventNote", { d: this._duration(60 * e.unstable_minutes), n: this._num(e.outages) });
          kind = "ok";
        } else if (e.type === "internet_lost") {
          title = this._t("lostEvent");
          note = this._t("lostEventNote");
          kind = "lost";
        } else if (e.type === "internet_restored") {
          title = this._t("restoredEvent");
          note = this._t("after", { d: this._duration(e.seconds) });
          kind = "ok";
        } else if (e.type === "public_ip_changed") {
          title = this._t("ip", { f: e.family === "ipv6" ? "IPv6" : "IPv4" });
          note = this._t("ipOf", { u: u }) +
            (e.address ? ` · ${e.previous || "–"} → ${e.address}` : "");
          kind = "ip";
        } else continue;
        rows.push({ at: e.at, title, note, kind });
      }
      const help = this._t("keptHistory", { n: this._num(h.days) });
      if (!rows.length) return this._card(esc(this._t("subHistory")), `<div class="muted">${esc(this._t("noEvents"))}</div>`, help);
      // The kind of each entry: its icon and its word, besides the colour
      let items = "";
      let day = null;
      for (const r of rows.reverse()) {
        const d = this._day(r.at);
        if (d !== day) {
          day = d;
          items += `<h2 class="day">${esc(d)}</h2>`;
        }
        const [icon, color, word] = KIND[r.kind];
        items += this._item(this._mark(icon, color, this._t(word)), r.at, r.title, r.note);
      }
      return this._card(esc(this._t("subHistory")), items, help, "list");
    }

    // Settings › Activity log: every write to the console, who it was for and how it ended
    _log(c) {
      const h = c.history;
      const rows = [...h.actions].reverse().map((a) => {
        const values = { x: a.target || "UniFi Protect" };
        const text = TEXTS.en[`act_${a.action}`] ? this._t(`act_${a.action}`, values) : a.action;
        const value = typeof a.value === "boolean" ? this._t(a.value ? "on" : "off")
          : Number.isFinite(a.value) ? this._num(a.value, Number.isInteger(a.value) ? 0 : 1) : a.value;
        const by = !a.origin ? this._t("unknown")
          : a.origin.kind === "automation" ? this._t("byAutomation", { name: a.origin.name })
            : a.origin.name || this._t(`by_${a.origin.kind}`);
        const when = this._when(a.last_at || a.at);
        // On a phone the time and the trigger go below the action, so the result stays in sight
        const notes = [
          this._narrow && `${when} · ${by}`,
          a.setting && this._t("logChange", { s: a.setting, v: value ?? "–" }),
          a.count > 1 && this._t("logCount", { n: this._num(a.count), t: this._clock(a.at) }),
        ].filter(Boolean).join(" · ");
        // The gateway's test ran; what it found is its result
        const failedTest = a.action === "test_gateway" && a.value === "failed";
        const result = a.result === "failed" || failedTest ? this._badge(this._t("res_failed"), "err", "err")
          : a.result === "unknown" ? this._badge(this._t("res_unknown"), "unknown", "unknown")
            : this._badge(this._t("res_done"), "ok", "ok");
        const why = [a.result === "unknown" && this._t("logUnclear"), a.error].filter(Boolean).join(" ");
        return `<tr>${this._narrow ? "" : `<td>${esc(when)}</td>`}` +
          `<td class="wrap">${notes ? this._twoLines(esc(text), notes) : esc(text)}</td>${this._narrow ? "" : `<td class="wrap">${esc(by)}</td>`}` +
          `<td><span class="result">${result}${why ? this._help(why) : ""}</span></td></tr>`;
      }).join("");
      const body = `<div class="muted intro">${esc(this._t("logIntro"))}</div>` + (rows
        ? `<div class="scroll"><table class="data"><tr>${this._narrow ? "" : `<th>${esc(this._t("time"))}</th>`}<th>${esc(this._t("logAction"))}</th>` +
          `${this._narrow ? "" : `<th>${esc(this._t("logBy"))}</th>`}<th>${esc(this._t("logResult"))}</th></tr>${rows}</table></div>`
        : `<div class="muted">${esc(this._t("logEmpty"))}</div>`);
      return this._card(esc(this._t("subLog")), body, this._t("logHelp", { n: this._num(h.days) }));
    }

    // Uplinks › Addresses: the public addresses now, and every change with the old and the new one
    _addresses(c) {
      const now = c.uplinks.filter((u) => u.ipv4 || u.ipv6).map((u) =>
        `<tr><td>${esc(u.name)}</td><td class="mono">${esc(u.ipv4 || "–")}</td><td class="mono">${esc(u.ipv6 || "–")}</td></tr>`).join("");
      let html = this._card(esc(this._t("addressesNow")),
        now ? `<div class="scroll"><table class="data"><tr><th>${esc(this._t("uplink"))}</th><th>IPv4</th><th>IPv6</th></tr>${now}</table></div>`
          : `<div class="muted">${esc(this._t("noAddresses"))}</div>`, this._t("addressesHelp"));
      const changes = c.history.events.filter((e) => e.type === "public_ip_changed").reverse();
      const help = this._t("keptAddresses", { n: this._num(c.history.days) });
      const rows = changes.map((e) =>
        `<tr><td>${esc(this._when(e.at))}</td><td>${esc(e.uplink_name || this._name(c, e.uplink))}</td>` +
        `<td>${e.family === "ipv6" ? "IPv6" : "IPv4"}</td><td class="mono">${esc(e.previous || "–")}</td><td class="mono">${esc(e.address || "–")}</td></tr>`).join("");
      html += this._card(esc(this._t("addressChanges")), rows
        ? `<div class="scroll"><table class="data"><tr><th>${esc(this._t("time"))}</th><th>${esc(this._t("uplink"))}</th><th>${esc(this._t("family"))}</th>` +
          `<th>${esc(this._t("addressBefore"))}</th><th>${esc(this._t("addressAfter"))}</th></tr>${rows}</table></div>`
        : `<div class="muted">${esc(this._t("noAddressChanges"))}</div>`, help);
      return html;
    }

    // Tests › Speed tests: download over time per uplink, and every result
    _speedtests(c) {
      const tests = c.history.speedtests;
      const running = c.speedtest_running ? this._alert("info", this._t("running")) : "";
      const help = this._t("kept", { n: this._num(c.history.days) });
      if (!tests.length) return running + this._card(esc(this._t("results")), `<div class="muted">${esc(this._t("noSpeedtests"))}</div>`, help);
      const keys = [...new Set(tests.map((s) => s.uplink || ""))];
      const order = c.uplinks.map((u) => u.key.toLowerCase());
      keys.sort((a, b) => (order.indexOf(a) + 99) % 99 - (order.indexOf(b) + 99) % 99);
      const color = (k) => SERIES[keys.indexOf(k) % SERIES.length];
      const nameOf = (k) => tests.find((s) => (s.uplink || "") === k)?.uplink_name || k || "–";
      const chart = tests.length > 1 ? this._chart(tests, keys, color, keys.map(nameOf).join(", ")) : "";
      const legend = keys.map((k) => `<span class="legend"><i style="background:${color(k)}"></i>${esc(nameOf(k))}</span>`).join("");
      const rows = [...tests].reverse().map((s) =>
        `<tr><td>${esc(this._when(s.at))}</td><td><span class="legend"><i style="background:${color(s.uplink || "")}"></i>${esc(s.uplink_name || "–")}</span></td>` +
        `<td class="n">${this._num(s.download)}</td><td class="n">${this._num(s.upload)}</td><td class="n">${this._num(s.ping)}</td></tr>`).join("");
      const table = `<div class="scroll"><table class="data"><tr><th>${esc(this._t("time"))}</th><th>${esc(this._t("uplink"))}</th>` +
        `<th class="n">${esc(this._t("download"))} Mbit/s</th><th class="n">${esc(this._t("upload"))} Mbit/s</th><th class="n">${esc(this._t("ping"))} ms</th></tr>${rows}</table></div>`;
      return running + (chart ? this._card(esc(this._t("download")), `${chart}<div class="legends">${legend}</div>`) : "") +
        this._card(esc(this._t("results")), table, help);
    }

    // Download over time, one line per uplink; the axis starts at 0
    _chart(tests, keys, color, names) {
      const W = 800, H = 220, L = 48, R = 12, T = 12, B = 28;
      const xs = tests.map((s) => time(s.at));
      const x0 = Math.min(...xs), x1 = Math.max(...xs);
      const top = Math.max(...tests.map((s) => s.download || 0)) || 1;
      const step = [1, 2, 5, 10, 20, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000].find((v) => top / v <= 5) || 10000;
      const yMax = Math.ceil(top / step) * step;
      const px = (ms) => L + (x1 === x0 ? (W - L - R) / 2 : ((ms - x0) / (x1 - x0)) * (W - L - R));
      const py = (v) => T + (1 - v / yMax) * (H - T - B);
      let grid = "";
      for (let v = 0; v <= yMax; v += step) {
        grid += `<line x1="${L}" x2="${W - R}" y1="${py(v)}" y2="${py(v)}" class="grid"/>` +
          `<text x="${L - 6}" y="${py(v) + 4}" text-anchor="end">${esc(this._num(v))}</text>`;
      }
      const labels = [x0, (x0 + x1) / 2, x1].map((ms, i) =>
        `<text x="${px(ms)}" y="${H - 8}" text-anchor="${["start", "middle", "end"][i]}">${esc(new Date(ms).toLocaleDateString(this._lang, { day: "numeric", month: "short" }))}</text>`).join("");
      let lines = "";
      for (const k of keys) {
        const pts = tests.filter((s) => (s.uplink || "") === k && Number.isFinite(s.download)).map((s) => [px(time(s.at)), py(s.download)]);
        if (pts.length > 1) lines += `<polyline points="${pts.map((p) => p.map((n) => n.toFixed(1)).join(",")).join(" ")}" style="stroke:${color(k)}"/>`;
        lines += pts.map(([x, y]) => `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3" style="fill:${color(k)}"/>`).join("");
      }
      return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(this._t("chart", { names }))}">${grid}${labels}${lines}</svg>`;
    }

    // The names for the texts of the backup test: the preferred uplink and the backup
    _backupNames(c) {
      const main = c.uplinks.find((u) => u.key === c.primary);
      const backup = c.uplinks.find((u) => u.key !== c.primary);
      return { main: main?.name || "WAN", backup: backup?.name || "Backup" };
    }

    async _startBackupTest() {
      const entryId = this._data?.console?.entry_id;
      this._backupAsk = false;
      if (!entryId) return;
      try {
        await this._hass.callWS({ type: `${DOMAIN}/start_backup_speedtest`, entry_id: entryId });
        this._backupNote = null;
      } catch (err) {
        this._backupNote = this._error(err);
      }
      this._load();
    }

    // Tests › Backup test: start the speed test over the backup, follow it step by step
    _backupTest(c) {
      const names = this._backupNames(c);
      if (!c.admin) return this._alert("info", this._t("noAdmin"), this._t("noAdminWhy"));
      const t = c.backup_test;
      const running = t && !t.ended_at;
      let body = "";
      if (this._backupNote) body += this._alert("error", this._backupNote.text, this._backupNote.detail);
      if (running) body += this._alert("info", this._t("backupRunning"));
      else if (this._backupAsk) {
        body += `<ha-alert alert-type="warning">${esc(this._t("backupConfirm", names))}` +
          `<ha-button slot="action" appearance="plain" data-act="backup-cancel">${esc(this._t("backupCancel"))}</ha-button>` +
          `<ha-button slot="action" data-act="backup-start">${esc(this._t("backupStart"))}</ha-button></ha-alert>`;
      } else {
        body += `<ha-button data-act="backup-ask">${esc(this._t("backupStart"))}</ha-button>`;
      }
      let html = this._card(esc(this._t("backupTitle")), body, this._t("backupHelp", names));
      if (!t) return html + this._card(esc(this._t("backupSteps")), `<div class="muted">${esc(this._t("backupNone"))}</div>`);
      return html + this._testView(t, names, { running });
    }

    // The steps of a speed test over the backup or of a drill, with their times, how it
    // ended and the result. complete: a drill from the history, whose every step
    // happened even where no time was kept
    _testView(t, names, { running = false, complete = false } = {}) {
      const withTest = !!t.speedtest;
      const steps = [
        ["backupStepSwitch", t.on_backup_at, t.failover_seconds],
        withTest && ["backupStepTest", t.result_at, null],
        ["backupStepBack", t.switched_back_at, null],
        ["backupStepHome", t.back_at, t.restore_seconds],
      ].filter(Boolean);
      const done = ([, at, seconds]) => !!at || Number.isFinite(seconds) || complete;
      const current = steps.findIndex((step) => !done(step));
      let items = this._item(this._mark("speedometer", "on", this._t("backupStarted")), t.started_at || t.at, this._t("backupStarted"));
      steps.forEach((step, i) => {
        const [key, at, seconds] = step;
        let mark, note;
        if (done(step)) {
          mark = this._mark("ok", "ok", this._t("online"));
          note = key === "backupStepTest" ? this._speeds(t)
            : Number.isFinite(seconds) ? this._t("backupAfter", { d: this._duration(seconds) }) : "";
        } else if (i === current && running) {
          mark = `<ha-spinner class="kind" size="tiny" aria-label="${esc(this._t("backupNow"))}"></ha-spinner>`;
          note = this._t("backupNow");
        } else if (i === current && t.error) {
          mark = this._mark("err", "err", this._t("evDown"));
          note = "";
        } else {
          mark = this._mark("unknown", "unknown", this._t("backupWaiting"));
          note = this._t("backupWaiting");
        }
        items += this._item(mark, at, this._t(key, names), note);
      });
      let html = this._card(esc(this._t("backupSteps")), items, "", "list");
      if (t.error) {
        html += this._alert("error", this._t(`be_${t.error}`, names), t.message ? `${this._t("errDetail")}: ${t.message}` : "");
      } else if (t.ended_at) {
        html += this._alert("success", this._t("backupDone", names));
      }
      const end = t.ended_at || t.back_at;
      if (t.result_at || !withTest) {
        html += this._card(esc(this._t("backupResult")), this._kv([
          withTest && [this._t("download"), this._unit(t.download, "Mbit/s")],
          withTest && [this._t("upload"), this._unit(t.upload, "Mbit/s")],
          withTest && [this._t("ping"), this._unit(t.ping, "ms")],
          [this._t("backupData"), esc(this._bytes(t.data_used_bytes))],
          end && [this._t("backupTotal"), esc(this._duration((time(end) - time(t.started_at || t.at)) / 1000))],
        ]));
      }
      return html;
    }

    // Tests › Drills › one drill: what the history knows of its steps, with the
    // speed test if it was one; a drill from before the steps were kept shows its durations
    _drillDetail(c, at) {
      const names = this._backupNames(c);
      const t = c.history.drills.find((d) => d.at === at);
      if (!t) return this._alert("warning", this._t("drillMissing"));
      // A drill from before the steps were kept has its durations only
      const kept = "back_at" in t;
      const kind = t.speedtest ? this._t("drillKindTest") : this._t("drillKindSwitch");
      const head = this._card(`<span>${esc(this._when(at))}</span> <span class="muted head-note">${esc(kind)}</span>`,
        kept ? "" : `<div class="muted">${esc(this._t("drillNoSteps"))}</div>`);
      // A drill in the history has come back: every step happened, also where no time was kept
      return head + this._testView(t, names, { complete: !t.error });
    }

    // Tests › Drills: every drill with failover time, return time and LTE data
    _drills(c) {
      if (this._detail) return this._drillDetail(c, this._detail);
      const drills = c.history.drills;
      const hint = c.admin ? "" : this._alert("info", this._t("noAdmin"), this._t("noAdminWhy"));
      if (!drills.length) {
        return hint + this._card(esc(this._t("subDrills")), `<div class="muted">${esc(this._t("noDrills"))}</div>`,
          `${this._t("noDrillsHow")} ${this._t("keptDrills")}`);
      }
      const avg = (key) => {
        const v = drills.map((d) => d[key]).filter(Number.isFinite);
        return v.length ? v.reduce((a, b) => a + b, 0) / v.length : NaN;
      };
      // Every drill opens its steps
      const rows = [...drills].reverse().map((d) =>
        `<tr class="link" data-drill="${esc(d.at)}" tabindex="0" role="link"><td>${esc(this._when(d.at))}</td><td class="n">${esc(this._duration(d.failover_seconds))}</td>` +
        `<td class="n">${esc(this._duration(d.restore_seconds))}</td><td class="n">${esc(this._bytes(d.data_used_bytes))}</td></tr>`).join("");
      const mean = drills.length > 1
        ? `<tr class="sum"><td>${esc(this._t("average"))}</td><td class="n">${esc(this._duration(avg("failover_seconds")))}</td>` +
          `<td class="n">${esc(this._duration(avg("restore_seconds")))}</td><td class="n">${esc(this._bytes(avg("data_used_bytes")))}</td></tr>`
        : "";
      const table = `<div class="scroll"><table class="data"><tr><th>${esc(this._t("drillStart"))}</th><th class="n">${esc(this._t("failoverTime"))}</th>` +
        `<th class="n">${esc(this._t("restoreTime"))}</th><th class="n">${esc(this._t("data"))}</th></tr>${rows}${mean}</table></div>`;
      return hint + this._card(esc(this._t("subDrills")), table, `${this._t("keptDrills")} ${this._t("drillOpen")}`);
    }

    // Remote › Connected now
    _remoteNow(c) {
      const now = Date.now();
      let current;
      if (c.remote == null) current = `<div class="muted">${esc(this._t("remoteUnknown"))}</div>`;
      else if (!c.remote.length) current = `<div class="muted">${esc(this._t("noRemote"))}</div>`;
      else {
        current = `<div class="scroll"><table class="data"><tr><th>${esc(this._t("name"))}</th><th>${esc(this._t("kind"))}</th><th>${esc(this._t("network"))}</th><th>${esc(this._t("from"))}</th><th class="n">${esc(this._t("duration"))}</th>` +
          `<th class="n">↓ ${esc(this._t("download"))}</th><th class="n">↑ ${esc(this._t("upload"))}</th></tr>` +
          c.remote.map((r) => `<tr><td>${esc(r.name)}</td><td>${esc(r.type)}</td><td>${esc(r.network || "–")}</td><td>${esc(this._when(r.since))}</td>` +
            `<td class="n">${esc(this._duration((now - time(r.since)) / 1000))}</td>` +
            `<td class="n">${this._bytes(r.down_bytes)}</td><td class="n">${this._bytes(r.up_bytes)}</td></tr>`).join("") + `</table></div>`;
      }
      return this._card(esc(this._t("subNow")), current, c.remote?.length ? this._t("volumeHelp") : "");
    }

    // Remote › Sessions: the finished ones
    _sessions(c) {
      const closed = c.history.sessions.filter((s) => s.until).reverse();
      const sessions = closed.length
        ? `<div class="scroll"><table class="data"><tr><th>${esc(this._t("name"))}</th><th>${esc(this._t("kind"))}</th><th>${esc(this._t("from"))}</th><th>${esc(this._t("until"))}</th><th class="n">${esc(this._t("duration"))}</th>` +
          `<th class="n">↓ ${esc(this._t("download"))}</th><th class="n">↑ ${esc(this._t("upload"))}</th></tr>` +
          closed.map((s) => `<tr><td>${esc(s.name)}</td><td>${esc(s.type)}</td><td>${esc(this._when(s.at))}</td><td>${esc(this._when(s.until))}</td>` +
            `<td class="n">${esc(this._duration((time(s.until) - time(s.at)) / 1000))}</td>` +
            `<td class="n">${this._bytes(s.down_bytes)}</td><td class="n">${this._bytes(s.up_bytes)}</td></tr>`).join("") + `</table></div>`
        : `<div class="muted">${esc(this._t("noSessions"))}</div>`;
      const help = `${this._t("kept", { n: this._num(c.history.days) })} ${this._t("volumeHelp")}`;
      return this._card(esc(this._t("subSessions")), sessions, help);
    }

    // Remote › Known devices: every remote client the console knows, connected ones first
    _known(c) {
      let body;
      if (c.known_remote == null) body = `<div class="muted">${esc(this._t("knownUnknown"))}</div>`;
      else if (!c.known_remote.length) body = `<div class="muted">${esc(this._t("noKnown"))}</div>`;
      else {
        body = `<div class="scroll"><table class="data"><tr><th>${esc(this._t("name"))}</th><th>${esc(this._t("kind"))}</th><th>${esc(this._t("network"))}</th><th>${esc(this._t("lastConnected"))}</th></tr>` +
          c.known_remote.map((k) => `<tr><td>${esc(k.name)}</td><td>${esc(k.type)}</td><td>${esc(k.network || "–")}</td>` +
            `<td>${k.connected ? this._badge(this._t("connectedNow"), "ok", "ok") : esc(k.last_seen ? this._when(k.last_seen) : "–")}</td></tr>`).join("") + `</table></div>`;
      }
      return this._card(esc(this._t("subDevices")), body, this._t("knownHelp"));
    }

    // Protect: the alarm and what needs a look, the SuperLink gateways, or the sensors and one's details
    _protect(c) {
      const p = c.protect;
      if (!p) return this._alert("info", this._t("protectUnknown"), this._t("protectUnknownWhy"));
      if (this._tab === "overview") {
        return `<div class="grid wide">${this._alarm(p)}${this._protectDevices(p)}</div>${this._armChanges(p)}`;
      }
      if (this._tab === "superlink") {
        return p.gateways.length
          ? p.gateways.map((g) => this._alarmGateway(g, c.admin)).join("")
          : this._card("SuperLink", `<div class="muted">${esc(this._t("noAlarmGateway"))}</div>`);
      }
      return this._detail ? this._sensorDetail(p.sensors.find((s) => s.id === this._detail)) : this._sensorList(p.sensors);
    }

    // The gateways and the sensors in a row each, which opens their page, and one per sensor that needs a look
    _protectDevices(p) {
      const row = (page, name, supporting, end, sensor = "") =>
        `<div class="item link" ${sensor ? `data-sensor="${esc(sensor)}"` : `data-page="${page}"`} tabindex="0" role="link"><div class="text"><span class="headline">${esc(name)}</span>` +
        `${supporting ? `<span class="supporting">${esc(supporting)}</span>` : ""}</div><span class="badges">${end}</span>` +
        `<ha-svg-icon class="next" path="${MDI.next}"></ha-svg-icon></div>`;
      const gateways = p.gateways.map((g) => row("superlink", g.name, g.online ? [
        Number.isFinite(g.battery) && `${this._t("battery")} ${this._num(g.battery)} %`,
        Number.isFinite(g.signal) && `LTE ${this._num(g.signal)} %`,
      ].filter(Boolean).join(" · ") : "", [
        this._online(g.online),
        g.test && !g.test.passed && this._badge(`${this._t("gwLastTest")}: ${this._t("gwFailed")}`, "err", "alert"),
      ].filter(Boolean).join("")));
      const looks = p.sensors.map((s) => {
        const look = this._sensorLook(s);
        const badges = [
          !s.online && this._online(s.online),
          ["warn", "err"].includes(look?.[1]) && look[0] !== "motion" && this._sensorState(s),
          s.online && s.battery_low && this._badge(this._t("batteryLow"), "warn", "alert"),
        ].filter(Boolean);
        return badges.length ? row("sensors", s.name, "", badges.join(""), s.id) : "";
      });
      const online = p.sensors.filter((s) => s.online).length;
      const sensors = row("sensors", this._t("sensors"), p.sensors.length
        ? this._t("sensorsOnline", { n: this._num(online), all: this._num(p.sensors.length) }) : this._t("noSensors"), "");
      return this._card(esc(this._t("protectDevices")), [...gateways, sensors, ...looks].join(""), this._t("protectDevicesHelp"), "list");
    }

    // Who in Home Assistant did it, else the user Protect names
    _armBy(a) {
      if (a.origin) return a.origin.kind === "automation" ? this._t("byAutomation", { name: a.origin.name }) : a.origin.name;
      return a.user || "–";
    }

    // The state a card is about, large: icon, word and what there is to say about it
    _hero(color, icon, word, supporting = "") {
      return `<div class="hero" style="--hero-color:${color}"><span class="disc"><ha-svg-icon path="${MDI[icon]}"></ha-svg-icon></span>` +
        `<div class="text"><span class="word">${esc(word)}</span>${supporting ? `<span class="supporting">${esc(supporting)}</span>` : ""}</div></div>`;
    }

    // Whether the alarm is armed, with which profile, since when and by whom
    _alarm(p) {
      const card = (body) => this._card(esc(this._t("alarm")), body, this._t("alarmHelp"), "alarm");
      const { has_key: hasKey, profiles, changes } = p.alarm;
      // A console with sensors but no use of the alarm gets no card
      if (!profiles?.length && !changes.length && !p.gateways.length) return "";
      if (!hasKey) return card(this._alert("info", this._t("alarmNeedsKey")));
      if (!profiles) return card(this._alert("info", this._t("alarmUnknown")));
      if (!profiles.length) return card(`<div class="muted">${esc(this._t("alarmNever"))}</div>`);
      const active = profiles.filter((a) => a.state !== "disarmed");
      const last = [...profiles].sort((a, b) => (time(b.at) || 0) - (time(a.at) || 0)).slice(0, 1);
      return card((active.length ? active : last).map((a) => {
        const color = STATE_COLOR[{ armed: "ok", arming: "warn", breaching: "warn", breached: "err" }[a.state] || "unknown"];
        return this._hero(color, "shield", this._armState(a.state), a.at ? `${this._t("alarmSince")} ${this._when(a.at)}` : "") +
          this._kv([
            [this._t(active.length ? "profile" : "lastProfile"), esc(a.profile || "–")],
            [this._t(active.length ? "armedBy" : "disarmedBy"), esc(this._armBy(a))],
          ]);
      }).join(""));
    }

    // Protect's own word for a state without a text here
    _armState(state) {
      return this._texts[`arm_${state}`] || state;
    }

    // The last changes of the alarm
    _armChanges(p) {
      const { changes } = p.alarm;
      if (!changes.length) return "";
      return this._card(esc(this._t("armChanges")), `<div class="scroll"><table class="data"><tr>${["time", "state", "profile", "by"].map((key) => `<th>${esc(this._t(key))}</th>`).join("")}</tr>` +
        changes.map((a) => `<tr><td>${esc(this._when(a.at))}</td><td>${esc(this._armState(a.state))}</td><td>${esc(a.profile || "–")}</td><td>${esc(this._armBy(a))}</td></tr>`).join("") + "</table></div>", "", "changes");
    }

    // What Protect last heard of a gateway it does not reach is no value of now: –
    _alarmGateway(g, admin) {
      const battery = g.online && Number.isFinite(g.battery)
        ? `${this._num(g.battery)} %${g.charging ? ` · ${esc(this._t("charging"))}` : ""}` : "–";
      // Protect's own word for a source without a text here
      const source = g.online && g.power_source
        ? esc(this._texts[`power_${g.power_source}`] || g.power_source) : "–";
      const signal = g.online
        ? [this._unit(g.rsrp, "dBm"), Number.isFinite(g.signal) && `${this._num(g.signal)} %`].filter(Boolean).join(" · ") : "–";
      const model = [g.model, g.version].filter(Boolean).join(" · ");
      return this._card(
        `<span>${esc(g.name)}</span> <span class="muted head-note">${esc(model)}</span><span class="badges">${this._online(g.online)}</span>`,
        (g.online ? "" : this._alert("warning", this._t("notReached"))) + this._testAlert(g) + this._kv([
          g.has_battery && [this._t("battery"), battery],
          [this._t("powerSource"), source],
          g.has_lte && [this._t("lteSignal"), signal],
          g.id && [this._t("gwLastTest"), admin ? this._testResult(g.test) : `<span class="muted">${esc(this._t("gwNeedsAdmin"))}</span>`],
        ]), this._t("alarmGatewayHelp"), "", g.id && admin ? this._testActions(g) : "");
    }

    // When the last test was, how it ended and, if it failed, why in Protect's own words
    _testResult(test) {
      if (!test) return esc(this._t("gwNever")) + this._help(this._t("gwTestHelp"));
      const why = test.passed ? [] : [
        test.battery_reason && `${this._t("battery")}: ${test.battery_reason}`,
        test.lte_reason && `LTE: ${test.lte_reason}`,
        test.lte_state && `LTE: ${test.lte_state}`,
      ].filter(Boolean);
      return `${this._badge(this._t(test.passed ? "gwPassed" : "gwFailed"), test.passed ? "ok" : "err", test.passed ? "ok" : "alert")} ` +
        `${esc(this._when(test.at))}${this._help(this._t("gwTestHelp"))}${why.length ? `<div class="supporting">${esc([...new Set(why)].join(" · "))}</div>` : ""}`;
    }

    // Why the test did not start
    _testAlert(g) {
      return this._testNote?.id === g.id ? this._alert("error", this._testNote.text, this._testNote.detail) : "";
    }

    // At the foot of the card: the test, and the same as an automation, which opens over the page
    _testActions(g) {
      const running = g.testing || this._testing === g.id;
      const onBattery = g.online && g.power_source === "battery";
      const e = g.entities;
      return `<ha-button appearance="plain" size="s" data-act="gateway-test" data-id="${esc(g.id)}"${running || onBattery || !g.online ? " disabled" : ""}>` +
        `${esc(this._t(running ? "gwTesting" : "gwTest"))}</ha-button>` +
        (onBattery ? `<span class="muted">${esc(this._t("gwOnBattery"))}</span>` : "") +
        (e.run_test && e.test_result && e.last_test
          ? `<ha-button class="end" appearance="plain" size="s" data-act="automation" data-id="${esc(g.id)}">${esc(this._t("gwAutomation"))}</ha-button>` : "");
    }

    // The browser's own dialog: it keeps the focus and closes with Escape
    _openAutomation(id) {
      const gateway = this._data?.console?.protect?.gateways.find((g) => g.id === id);
      const overlay = this.shadowRoot.getElementById("overlay");
      if (!gateway || !overlay) return;
      overlay.innerHTML = `<h1 id="overlay-title">${esc(this._t("gwAutoAlias"))}</h1><p>${esc(this._t("gwAutomationHelp"))}</p>` +
        `<pre class="code" tabindex="0">${esc(this._testAutomation(gateway.entities))}</pre>` +
        `<div class="buttons"><ha-button appearance="plain" size="s" data-act="overlay-close">${esc(this._t("close"))}</ha-button>` +
        `<ha-button size="s" data-act="copy">${esc(this._t("copy"))}</ha-button></div>`;
      overlay.showModal();
    }

    // Asks every day, so a day Home Assistant was off is made up for the next one.
    // A passed test clears the message, whoever started it; one message per gateway
    _testAutomation(e) {
      const message = e.test_result.split(".")[1];
      const onMains = e.battery ? [
        "  - condition: template",
        `    value_template: "{{ not is_state_attr('${e.battery}', 'power_source', 'battery') }}"`,
      ] : [];
      return [
        `alias: "${this._t("gwAutoAlias")}"`,
        "triggers:",
        "  - trigger: time",
        '    at: "10:00:00"',
        "    id: daily",
        "  - trigger: state",
        "    entity_id:",
        `      - ${e.last_test}`,
        `      - ${e.test_result}`,
        "  - trigger: homeassistant",
        "    event: start",
        "actions:",
        "  - if:",
        "      - condition: template",
        "        value_template: >-",
        `          {% set last = states('${e.last_test}') | as_datetime(none) %}`,
        `          {{ is_state('${e.test_result}', 'passed')`,
        "             and last is not none and now() - last < timedelta(days=6, hours=12) }}",
        "    then:",
        "      - action: persistent_notification.dismiss",
        "        data:",
        `          notification_id: ${message}`,
        "  - condition: trigger",
        "    id: daily",
        "  - condition: template",
        "    value_template: >-",
        `      {% set last = states('${e.last_test}') | as_datetime(none) %}`,
        "      {{ last is none or now() - last > timedelta(days=6, hours=12) }}",
        ...onMains,
        "  - action: button.press",
        "    target:",
        `      entity_id: ${e.run_test}`,
        "    continue_on_error: true",
        "  - condition: template",
        "    value_template: >-",
        `      {% set last = states('${e.last_test}') | as_datetime(none) %}`,
        `      {{ not is_state('${e.test_result}', 'passed')`,
        "         or last is none or now() - last > timedelta(minutes=5) }}",
        "  - action: persistent_notification.create",
        "    data:",
        `      notification_id: ${message}`,
        `      title: "${this._t("gwAutoTitle")}"`,
        "      message: >-",
        `        ${this._t("battery")}: {{ state_attr('${e.test_result}', 'battery_reason') or '–' }},`,
        `        LTE: {{ state_attr('${e.test_result}', 'lte_reason') or '–' }}`,
        "mode: queued",
      ].join("\n");
    }

    async _testGateway(id) {
      const entryId = this._data?.console?.entry_id;
      if (!entryId || this._testing) return;
      this._testing = id;
      this._testNote = null;
      this._render();
      try {
        await this._hass.callWS({ type: `${DOMAIN}/test_gateway`, entry_id: entryId, gateway: id });
      } catch (err) {
        this._testNote = { id, ...this._error(err) };
      }
      this._testing = null;
      this._load();
    }

    // Without the clipboard (Home Assistant without TLS) the text is selected to be copied by hand
    async _copy(button) {
      const code = button.closest("dialog").querySelector(".code");
      try {
        await navigator.clipboard.writeText(code.textContent);
        button.textContent = this._t("copied");
      } catch {
        window.getSelection().selectAllChildren(code);
      }
    }

    // A sensor's state: its text, kind and icon; one Protect does not reach has none
    _sensorLook(s) {
      // Also of a sensor that is gone right after it: torn down, or its link lost
      if (s.glass_break?.detected) return ["glassBreak", "err", "alert"];
      if (!s.online) return null;
      if (s.tampered_at) return ["tampered", "err", "alert"];
      if (s.leak_at) return ["leak", "err", "alert"];
      switch (s.kind) {
        case "glass_break":
          return s.glass_break.detected == null ? ["detectionOff", "unknown", "unknown"] : ["noGlassBreak", "ok", "ok"];
        case "air":
          if (s.air.vape_detected) return ["vaping", "err", "alert"];
          return s.air.readings.some((r) => r.outside) ? ["outsideZone", "warn", "alert"] : ["rating_safe", "ok", "ok"];
        case "contact":
          if (s.opened == null) return null;
          return s.opened ? ["opened", "warn", "alert"] : ["closed", "ok", "ok"];
        case "leak": return ["dry", "ok", "ok"];
        default: return s.motion ? ["motion", "warn", "alert"] : null;
      }
    }

    _sensorState(s) {
      const look = this._sensorLook(s);
      return look ? this._badge(this._t(look[0]), look[1], look[2]) : "–";
    }

    // When what the sensor is there for last happened; of glass breaks the last three
    _sensorEvents(s) {
      if (s.kind === "glass_break") {
        const breaks = s.glass_break.breaks;
        return breaks.length ? breaks.slice(0, 3).map((at) => this._when(at)) : [this._t("noBreakYet")];
      }
      const at = { air: null, contact: s.opened_at, leak: s.leak_at }[s.kind];
      return [this._when(at === undefined ? s.alarm_at || s.motion_at : at)];
    }

    _sensorBattery(s) {
      if (!s.online || (s.battery == null && !s.battery_low)) return "–";
      return [s.battery != null && `${this._num(s.battery)} %`, s.battery_low && this._t("batteryLow")].filter(Boolean).join(" · ");
    }

    // One row per sensor, which opens its details
    _sensorList(sensors) {
      const body = sensors.length
        ? `<div class="scroll"><table class="data"><tr>${["name", "model", "connection", "state", "battery", "lastEvents"].map((key) => `<th>${esc(this._t(key))}</th>`).join("")}</tr>` +
          sensors.map((s) => `<tr class="link" data-sensor="${esc(s.id)}" tabindex="0" role="link"><td>${esc(s.name)}</td><td>${esc(s.model)}</td><td>${this._online(s.online)}</td>` +
            `<td>${this._sensorState(s)}</td><td>${esc(this._sensorBattery(s))}</td><td>${this._sensorEvents(s).map(esc).join("<br>")}</td></tr>`).join("") + `</table></div>`
        : `<div class="muted">${esc(this._t("noSensors"))}</div>`;
      return this._card(esc(this._t("sensors")), body, `${this._t("sensorsHelp")} ${this._t("openSensor")}`);
    }

    // Protect › one sensor: what it reports, and the readings of an air quality sensor
    _sensorDetail(s) {
      const back = `<div><ha-button appearance="plain" data-act="sensors"><ha-svg-icon slot="start" path="${MDI.back}"></ha-svg-icon>${esc(this._t("backToSensors"))}</ha-button></div>`;
      if (!s) return back + this._alert("warning", this._t("sensorMissing"));
      const at = (key, iso) => iso && [this._t(key), esc(this._when(iso))];
      // Often the name already says the model
      const head = `<span>${esc(s.name)}</span> <span class="muted head-note">${esc([!s.name.includes(s.model) && s.model, s.version].filter(Boolean).join(" · "))}</span>` +
        `<span class="badges end">${s.air?.update_available ? this._badge(this._t("airUpdate"), "warn") : ""}${this._online(s.online)}</span>`;
      const battery = this._sensorBattery(s);
      const look = this._sensorLook(s);
      const outside = look?.[0] === "outsideZone";
      const hero = look ? this._hero(STATE_COLOR[look[1]], look[2], this._t(outside ? "outsideHead" : look[0]), outside ? this._outside(s) : "")
        : s.online ? "" : this._alert("warning", this._t("sensorNotReached"));
      const rows = [
        battery !== "–" && [this._t("battery"), esc(battery)],
        // Protect's own word for a mount without a text here
        s.mount && s.mount !== "none" && [this._t("mount"), esc(this._texts[`mount_${s.mount}`] || s.mount)],
        s.kind === "contact" && at("sinceOpened", s.opened_at),
        at("lastMotion", s.motion_at),
        at("lastLeak", s.leak_at),
        at("tamperedSince", s.tampered_at),
        at("lastAlarm", s.alarm_at),
      ].filter(Boolean);
      const card = this._card(head, hero + (rows.length || !hero ? this._kv(rows.length ? rows : [[this._t("state"), "–"]]) : ""), "", "sensor");
      const breaks = s.glass_break && this._card(esc(this._t("glassBreaks")), s.glass_break.breaks.length
        ? s.glass_break.breaks.map((at) => this._item(this._mark("alert", "alert", this._t("glassBreak")), null, this._when(at))).join("")
        : `<div class="muted">${esc(this._t("noBreakYet"))}</div>`, this._t("glassBreaksHelp"), s.glass_break.breaks.length ? "list" : "");
      return back + card + (breaks || "") + (s.air ? this._airReadings(s) : "");
    }

    _airValue(r) {
      return `${this._num(r.value, Number.isInteger(r.value) ? 0 : 1)}${r.unit && r.unit !== "idx" ? ` ${r.unit}` : ""}`;
    }

    _airZone(r) {
      return r.low == null && r.high == null ? "–"
        : r.low == null ? `≤ ${this._num(r.high)}` : r.high == null ? `≥ ${this._num(r.low)}` : `${this._num(r.low)} – ${this._num(r.high)}`;
    }

    // Which readings are outside, each with its value and safe zone
    _outside(s) {
      return s.air.readings.filter((r) => r.outside)
        .map((r) => `${this._t(`air_${r.key}`)} ${Number.isFinite(r.value) ? this._airValue(r) : "–"} (${this._t("safeZone")} ${this._airZone(r)})`).join(" · ");
    }

    // A reading per row, with Protect's rating and the safe zone where one is set
    _airReadings(s) {
      const a = s.air;
      const value = (r) => (s.online && Number.isFinite(r.value) ? esc(this._airValue(r)) : "–");
      const rating = (r) => {
        if (!s.online) return "–";
        if (r.outside) return this._badge(this._t("outsideZone"), "warn", "alert");
        if (!r.status || r.status === "unknown") return "–";
        // Protect's own word for a rating without a text or colour here
        const kind = { good: "ok", safe: "ok", moderate: "warn", poor: "err", detected: "err" }[r.status] || "";
        return this._badge(this._texts[`rating_${r.status}`] || r.status, kind, { ok: "ok", warn: "alert", err: "alert" }[kind]);
      };
      const zones = a.readings.some((r) => r.low != null || r.high != null);
      const body = a.readings.length
        ? `<div class="scroll"><table class="data"><tr><th>${esc(this._t("airReading"))}</th><th class="n">${esc(this._t("airValue"))}</th><th>${esc(this._t("airRating"))}</th>${zones ? `<th>${esc(this._t("safeZone"))}</th>` : ""}</tr>` +
          a.readings.map((r) => `<tr><td>${esc(this._t(`air_${r.key}`))}</td><td class="n">${value(r)}</td><td>${rating(r)}</td>${zones ? `<td>${this._airZone(r)}</td>` : ""}</tr>`).join("") + `</table></div>`
        : `<div class="muted">${esc(this._t("noReadings"))}</div>`;
      return this._card(esc(this._t("cardAir")), body, this._t("airHelp"));
    }
  }

  const STYLE = `
    /* The panel's own container has no height of its own: the page takes the window */
    :host { display: block; height: 100vh; height: 100dvh; background: var(--primary-background-color);
      color: var(--primary-text-color); font-family: var(--ha-font-family-body, Roboto, Noto, sans-serif);
      font-size: var(--ha-font-size-m, 14px); line-height: 1.5; -webkit-font-smoothing: antialiased; }
    * { box-sizing: border-box; }
    hass-tabs-subpage { height: 100%; }
    .actions { display: flex; align-items: center; }
    .stamp { color: var(--secondary-text-color); font-size: var(--ha-font-size-m, 14px); white-space: nowrap; margin-inline-end: 4px; font-variant-numeric: tabular-nums; }
    @media (max-width: 600px) { .stamp { display: none; } }
    #refresh.spin { animation: spin 1s linear infinite; }
    @keyframes spin { to { transform: rotate(360deg); } }
    .page { display: flex; flex-direction: column; min-height: 100%; }
    .subtabs { flex: none; padding: 0 16px; }
    .sheet { width: 100%; max-width: 1040px; margin: 0 auto; padding: 16px; display: flex; flex-direction: column; gap: 16px; }
    .narrow .sheet { padding: 8px; gap: 8px; }
    .body { display: flex; flex-direction: column; gap: 16px; }
    .narrow .body { gap: 8px; }
    .choice[hidden] { display: none; }
    .choice ha-select { display: block; max-width: 360px; }
    /* The title of a card as Home Assistant draws it, with room for the (i) at its end */
    .card-header { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; margin: 0; padding: 12px 8px 12px 16px; min-height: 48px;
      color: var(--ha-card-header-color, var(--primary-text-color)); font-size: var(--ha-card-header-font-size, var(--ha-font-size-2xl, 24px));
      font-weight: var(--ha-font-weight-normal, 400); line-height: var(--ha-line-height-condensed, 1.2); }
    .card-header ha-icon-button.help { margin-inline-start: auto; }
    .card-content { padding: 0 16px 16px; }
    .card-content.top { padding-top: 16px; }
    ha-icon-button.help { --mdc-icon-size: 18px; --ha-icon-button-size: 32px; color: var(--secondary-text-color); flex: none; }
    ha-tooltip { --max-width: min(360px, 90vw); }
    .alertact { display: flex; align-items: center; gap: 4px; }
    /* Name and version at the bottom, centred */
    .about[hidden] { display: none; }
    .about { text-align: center; color: var(--secondary-text-color); font-size: var(--ha-font-size-s, 12px); padding: 8px 0 24px; margin-top: auto; }
    .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 16px; }
    .grid.wide { grid-template-columns: repeat(auto-fit, minmax(min(400px, 100%), 1fr)); }
    .narrow .grid { grid-template-columns: 1fr; gap: 8px; }
    ha-card { display: block; overflow: hidden; }
    ha-card.list .card-content { padding: 0 0 8px; }
    ha-card.settings .card-content { padding: 0 0 8px; }
    ha-card.settings .note { padding: 0 16px 8px; }
    tr.link { cursor: pointer; }
    tr.link:hover td, tr.link:focus-visible td { background: color-mix(in srgb, var(--primary-color) 8%, transparent); }
    tr.link:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
    ha-settings-row { --settings-row-content-width: 100%; padding: 0 16px; }
    ha-settings-row + ha-settings-row:not([narrow]) { border-top: 1px solid var(--divider-color); }
    ha-settings-row .heading { display: inline-flex; align-items: center; gap: 2px; }
    ha-settings-row .haform { width: 180px; max-width: 100%; }
    ha-settings-row .haform.entity { width: 320px; }
    /* Home Assistant's switch sits at the top of a 56 px high field: down to the middle of the row */
    ha-settings-row:not([narrow]) .haform.switch { position: relative; top: 16px; }
    ha-settings-row[narrow] .haform { width: 100%; }
    .head-note { font-size: var(--ha-font-size-m, 14px); }
    .badges { display: inline-flex; gap: 4px; flex-wrap: wrap; }
    .badges.end { margin-inline-start: auto; padding-inline-end: 8px; }
    /* Flat and in the colour of its state: a card's border and shadow belong to the cards */
    ha-badge { --ha-badge-size: 26px; --ha-badge-icon-size: 16px; vertical-align: middle; --ha-card-border-width: 0px; --ha-card-box-shadow: none;
      --ha-card-backdrop-filter: none; --ha-card-background: color-mix(in srgb, var(--badge-color) 14%, transparent); }
    /* As wide as its word, not as its column */
    table.data ha-badge, table.kv ha-badge { display: inline-block; margin-block: -2px; }
    table.kv ha-icon-button.help { margin-block: -8px; vertical-align: middle; }
    .bad { color: var(--error-color, #db4437); }
    .day { margin: 0; padding: 12px 16px 4px; font-size: var(--ha-font-size-s, 12px); font-weight: var(--ha-font-weight-medium, 500);
      color: var(--secondary-text-color); }
    .hero { --mdc-icon-size: 28px; display: flex; align-items: center; gap: 16px; padding: 4px 0 12px; }
    .hero .disc { flex: none; display: grid; place-items: center; width: 52px; height: 52px; border-radius: 50%; color: var(--hero-color);
      background: color-mix(in srgb, var(--hero-color) 14%, transparent); }
    .hero .word { font-size: var(--ha-font-size-xl, 20px); font-weight: var(--ha-font-weight-medium, 500); line-height: 1.2; }
    table.kv + .hero { padding-top: 16px; }
    .hero:last-child { padding-bottom: 0; }
    .item.link { cursor: pointer; }
    .item.link:hover { background: color-mix(in srgb, var(--primary-color) 8%, transparent); }
    .item.link:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
    .item .badges { justify-content: flex-end; }
    .next { --mdc-icon-size: 20px; flex: none; margin-inline-start: -4px; color: var(--secondary-text-color); }
    .card-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; padding: 6px 4px; border-top: 1px solid var(--divider-color); }
    .card-actions .end { margin-inline-start: auto; }
    dialog { width: min(560px, calc(100vw - 32px)); max-height: calc(100dvh - 64px); padding: 24px; overflow: auto; border: none;
      border-radius: var(--ha-dialog-border-radius, 24px); color: var(--primary-text-color);
      background: var(--ha-dialog-surface-background, var(--card-background-color, #fff)); box-shadow: 0 8px 32px rgb(0 0 0 / 30%); }
    dialog::backdrop { background: rgb(0 0 0 / 40%); }
    dialog h1 { margin: 0; font-size: var(--ha-font-size-xl, 20px); font-weight: var(--ha-font-weight-normal, 400); }
    dialog p { margin: 8px 0 0; color: var(--secondary-text-color); }
    dialog .buttons { display: flex; justify-content: flex-end; gap: 8px; }
    .item { display: flex; align-items: center; gap: 12px; min-height: 52px; padding: 6px 16px; }
    .item + .item { border-top: 1px solid var(--divider-color); }
    .kind { flex: none; --mdc-icon-size: 18px; width: 18px; height: 18px; }
    .clock { font-variant-numeric: tabular-nums; color: var(--secondary-text-color); flex: none; min-width: 72px; }
    .text { display: flex; flex: 1; flex-direction: column; min-width: 0; }
    .headline { line-height: 20px; }
    .supporting { font-size: var(--ha-font-size-s, 12px); line-height: 16px; color: var(--secondary-text-color); margin-top: 2px; }
    .code { margin: 8px 0; padding: 12px; overflow-x: auto; border-radius: var(--ha-border-radius-md, 8px); background: var(--secondary-background-color);
      font-family: var(--ha-font-family-code, monospace); font-size: var(--ha-font-size-s, 12px); }
    .muted { color: var(--secondary-text-color); }
    .mono { font-family: var(--ha-font-family-code, monospace); font-size: 13px; word-break: break-all; }
    table { border-collapse: collapse; width: 100%; }
    table.kv th { width: 40%; text-align: left; font-weight: 400; color: var(--secondary-text-color); padding: 8px 16px 8px 0; vertical-align: top; }
    table.kv td { padding: 8px 0; }
    table.kv tr + tr th, table.kv tr + tr td { border-top: 1px solid var(--divider-color); }
    table.kv.groups tr + tr th, table.kv.groups tr + tr td { border-top: 0; }
    table.kv.groups tbody + tbody tr:first-child > * { border-top: 1px solid var(--divider-color); }
    .nowrap { white-space: nowrap; }
    table.data th { text-align: left; font-size: var(--ha-font-size-s, 12px); font-weight: 500; padding: 8px 12px 8px 0; white-space: nowrap; }
    table.data td { padding: 6px 12px 6px 0; border-top: 1px solid var(--divider-color); white-space: nowrap; }
    table.data td:last-child, table.data th:last-child { padding-right: 0; }
    table.data td.wrap { white-space: normal; min-width: 120px; }
    .intro { margin-bottom: 8px; }
    .result { display: inline-flex; align-items: center; }
    table.data .n { text-align: right; font-variant-numeric: tabular-nums; }
    table.data tr.sum td { font-weight: 500; border-top: 2px solid var(--divider-color); }
    .scroll { overflow-x: auto; }
    .bar { position: relative; height: 6px; margin-top: 6px; border-radius: 3px; background: color-mix(in srgb, var(--primary-text-color) 10%, transparent); }
    .bar div { height: 100%; border-radius: 3px; background: var(--primary-color); }
    .bar i { position: absolute; top: -2px; bottom: -2px; width: 2px; background: var(--warning-color, #ffa600); }
    .chart { width: 100%; height: auto; display: block; }
    .chart .grid { stroke: var(--divider-color); stroke-width: 1; vector-effect: non-scaling-stroke; }
    .chart text { fill: var(--secondary-text-color); font-size: 12px; }
    .chart polyline { fill: none; stroke-width: 2; vector-effect: non-scaling-stroke; }
    .legends { display: flex; gap: 16px; flex-wrap: wrap; margin-top: 8px; }
    .legend { display: inline-flex; align-items: center; gap: 6px; }
    .legend i { width: 10px; height: 10px; border-radius: 50%; display: inline-block; }
  `;

  customElements.define("network-plus-panel", NetworkPlusPanel);
}
