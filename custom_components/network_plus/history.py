"""The history the page shows: switches, outages, speed tests, drills, remote sessions, writes.

Kept in a store of its own per console instead of the recorder: the page
needs a handful of entries a day, the recorder would need sensors for them.
Entries older than the option "Keep history" are dropped; drills are few
and stay.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .actions import AUTOMATIC
from .const import (
    ACTIONS_KEPT,
    EVENT_DRILL,
    EVENT_SPEEDTEST,
    HISTORY_SAVE_DELAY,
    HISTORY_STORAGE_KEY,
)
from .coordinator import NetworkCoordinator
from .model import (
    EVENT_BRIEF_FAILOVER,
    EVENT_FAILOVER,
    EVENT_INTERNET_LOST,
    EVENT_INTERNET_RESTORED,
    EVENT_PUBLIC_IP_CHANGED,
    EVENT_RESTORED,
    EVENT_STATUS_STALE,
    EVENT_UPLINK_DOWN,
    EVENT_UPLINK_STABLE,
    EVENT_UPLINK_UNSTABLE,
    EVENT_UPLINK_UP,
    UplinkEvent,
    VpnClient,
)

STORAGE_VERSION = 1
# 2: every remote session carries the key of its client (since 0.14.0)
STORAGE_MINOR_VERSION = 2
# What a remote session holds; one without them is not kept
SESSION_FIELDS = frozenset({"until", "type", "name", "key"})

# What an event of the "Internet" entity keeps in the history. A changed public
# IP keeps the old and the new address: the page lists them for troubleshooting
# (when which address changed to which). They stay in this store, for
# administrators; the event entity keeps them out of the recorder.
EVENT_FIELDS: dict[str, tuple[str, ...]] = {
    EVENT_FAILOVER: ("from_uplink", "from_uplink_name", "to_uplink", "to_uplink_name"),
    EVENT_RESTORED: ("from_uplink", "from_uplink_name", "to_uplink", "to_uplink_name"),
    EVENT_BRIEF_FAILOVER: (),
    EVENT_UPLINK_DOWN: ("uplink", "uplink_name"),
    EVENT_UPLINK_UP: ("uplink", "uplink_name"),
    EVENT_PUBLIC_IP_CHANGED: ("uplink", "uplink_name", "family", "previous", "address"),
    EVENT_STATUS_STALE: ("uplink", "uplink_name", "evidence"),
    EVENT_UPLINK_UNSTABLE: ("uplink", "uplink_name", "outages", "window_minutes", "since"),
    EVENT_UPLINK_STABLE: ("uplink", "uplink_name", "outages", "unstable_minutes"),
    EVENT_INTERNET_LOST: ("since",),
    EVENT_INTERNET_RESTORED: ("since", "seconds"),
}
SPEEDTEST_FIELDS = ("uplink", "uplink_name", "download", "upload", "ping")
# A drill keeps its steps with their times, and the result of a speed test over the backup
DRILL_FIELDS = (
    "failover_seconds",
    "restore_seconds",
    "data_used_bytes",
    "on_backup_at",
    "switched_back_at",
    "back_at",
    "speedtest",
    "result_at",
    "download",
    "upload",
    "ping",
    "error",
)

# Writes to the console that agree in these are the same one again
ACTION_FIELDS = ("action", "target", "setting", "value", "origin", "result", "error")


def storage_key(entry_id: str) -> str:
    """Return the key of the store of the console with ``entry_id``."""
    return HISTORY_STORAGE_KEY.format(entry_id=entry_id)


class HistoryStore(Store[dict[str, Any]]):
    """The store of one console, with the migration from the minor version before."""

    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: dict[str, Any]
    ) -> dict[str, Any]:
        if old_major_version == 1 and old_minor_version < 2:
            # Sessions knew only the type and the name of their client. One that
            # ended keeps its place in the history. One still open cannot be told
            # from another client of the same name: it goes, and a client that is
            # still connected gets its session anew, from the start the console tells
            sessions = old_data.get("sessions")
            old_data["sessions"] = [
                session if "key" in session else {**session, "key": ""}
                for session in (sessions if isinstance(sessions, list) else [])
                if isinstance(session, dict)
                and ("key" in session or session.get("until") is not None)
            ]
        return old_data


class History:
    """Switches, speed tests, drills, remote sessions and writes of one console."""

    def __init__(self, hass: HomeAssistant, entry_id: str, days: int) -> None:
        """Initialize the history; ``days`` is how long entries are kept."""
        self.hass = hass
        self.entry_id = entry_id
        self.days = days
        self._store = HistoryStore(
            hass, STORAGE_VERSION, storage_key(entry_id), minor_version=STORAGE_MINOR_VERSION
        )
        self.events: list[dict[str, Any]] = []
        self.speedtests: list[dict[str, Any]] = []
        self.drills: list[dict[str, Any]] = []
        self.sessions: list[dict[str, Any]] = []
        # What was written to the console, by the time of the last one of each line
        self.actions: list[dict[str, Any]] = []
        self._closed = False
        self._dirty = False
        # Byte counts of open sessions changed since the last write: they change
        # every minute, so they are written with the next change or at unload
        self._bytes_pending = False

    async def async_load(self) -> None:
        """Read the stored history; an unreadable part starts empty."""
        data = await self._store.async_load() or {}
        for name in ("events", "speedtests", "drills", "sessions", "actions"):
            value = data.get(name)
            items = [item for item in value if _valid(item)] if isinstance(value, list) else []
            setattr(self, name, items)
        self.sessions = [s for s in self.sessions if s.keys() >= SESSION_FIELDS]
        self._prune()

    @callback
    def attach(self, coordinator: NetworkCoordinator) -> Callable[[], None]:
        """Follow the console's events, speed tests, drills and remote clients.

        Returns the function that stops it.
        """
        removers = [
            coordinator.async_add_event_listener(self.add_event),
            coordinator.async_add_listener(lambda: self.note_remote(coordinator)),
            self.hass.bus.async_listen(EVENT_SPEEDTEST, self._on_speedtest),
            self.hass.bus.async_listen(EVENT_DRILL, self._on_drill),
        ]
        self.note_remote(coordinator)

        @callback
        def _detach() -> None:
            for remove in removers:
                remove()

        return _detach

    @callback
    def add_event(self, event: UplinkEvent) -> None:
        """Keep a switch, an uplink going down or up, or a changed public IP."""
        fields = EVENT_FIELDS.get(event.type)
        if fields is None:
            return
        at = event.attributes.get("at") if event.type == EVENT_BRIEF_FAILOVER else None
        item = {"at": at or _now(), "type": event.type}
        item.update({key: event.attributes.get(key) for key in fields})
        self.events.append(item)
        self._changed()

    @callback
    def _on_speedtest(self, event: Event[dict[str, Any]]) -> None:
        data = event.data
        at = data.get("last_run")
        if data.get("entry_id") != self.entry_id or not isinstance(at, str):
            return
        if any(item["at"] == at for item in self.speedtests):
            return
        self.speedtests.append({"at": at, **{key: data.get(key) for key in SPEEDTEST_FIELDS}})
        self._changed()

    @callback
    def _on_drill(self, event: Event[dict[str, Any]]) -> None:
        data = event.data
        at = data.get("started_at")
        if data.get("entry_id") != self.entry_id or not isinstance(at, str):
            return
        if any(item["at"] == at for item in self.drills):
            return
        self.drills.append({"at": at, **{key: data.get(key) for key in DRILL_FIELDS}})
        self._changed()

    @callback
    def add_action(self, item: dict[str, Any]) -> None:
        """Keep a write to the console.

        What Network Plus does by itself again and again with the same outcome
        is one line per day, with how often and when last: a console that does
        not answer is asked every minute.
        """
        if self._closed:
            # A write cut off by the unload: the store belongs to the next setup by now
            return
        same = next(
            (
                kept
                for kept in reversed(self.actions)
                if (kept.get("action"), kept.get("target")) == (item["action"], item["target"])
            ),
            None,
        )
        if (
            same is not None
            and item["origin"] == {"kind": AUTOMATIC}
            and all(same.get(field) == item[field] for field in ACTION_FIELDS)
            and _local_day(same) == _local_day(item)
        ):
            self.actions.remove(same)
            item = {**same, "count": same.get("count", 1) + 1, "last_at": item["at"]}
        self.actions.append(item)
        self._changed()

    @callback
    def note_remote(self, coordinator: NetworkCoordinator) -> None:
        """Open a session for a remote client that appeared, close those that left.

        Nothing changes while the console does not tell its clients.
        """
        state = coordinator.data
        clients = state.vpn_clients if state is not None else None
        if clients is None:
            return
        now = _now()
        current = {client.key: client for client in clients}
        changed = False
        for session in self.sessions:
            if session["until"] is not None:
                continue
            if (key := session["key"]) in current:
                self._note_bytes(session, current[key])
            else:
                session["until"] = now
                changed = True
        open_keys = {s["key"] for s in self.sessions if s["until"] is None}
        for key, client in current.items():
            if key not in open_keys:
                since = client.since.isoformat() if client.since else now
                session = {
                    "at": since,
                    "until": None,
                    "type": client.type,
                    "name": client.name,
                    "key": key,
                }
                self._note_bytes(session, client)
                self.sessions.append(session)
                changed = True
        if changed:
            self._changed()

    def _note_bytes(self, session: dict[str, Any], client: VpnClient) -> None:
        """Keep the bytes of an open session; the last ones before it ends are its volume."""
        for field, value in (("down_bytes", client.down_bytes), ("up_bytes", client.up_bytes)):
            if value is not None and session.get(field) != value:
                session[field] = value
                self._bytes_pending = True

    def as_dict(self) -> dict[str, Any]:
        """Return the history for the page, oldest first."""
        return {
            "days": self.days,
            "events": sorted(self.events, key=event_time),
            "speedtests": sorted(self.speedtests, key=event_time),
            "drills": sorted(self.drills, key=event_time),
            # The key only tells sessions apart; the page has no use for it
            "sessions": [
                {k: v for k, v in session.items() if k != "key"}
                for session in sorted(self.sessions, key=event_time)
            ],
            "actions": self.actions,
        }

    @callback
    def set_days(self, days: int) -> None:
        """Keep entries for ``days`` from now on; older ones go at once."""
        if days != self.days:
            self.days = days
            self._changed()

    async def async_flush(self) -> None:
        """Write what is not written yet; on unload, so a reload does not lose it."""
        self._closed = True
        if self._dirty or self._bytes_pending:
            await self._store.async_save(self._data())
            self._dirty = False
            self._bytes_pending = False

    async def async_remove(self) -> None:
        """Delete the stored history, with the console's entry."""
        await self._store.async_remove()

    @callback
    def _changed(self) -> None:
        self._prune()
        self._dirty = True
        self._store.async_delay_save(self._saved, HISTORY_SAVE_DELAY)

    @callback
    def _saved(self) -> dict[str, Any]:
        self._dirty = False
        self._bytes_pending = False
        return self._data()

    def _data(self) -> dict[str, Any]:
        return {
            "events": self.events,
            "speedtests": self.speedtests,
            "drills": self.drills,
            "sessions": self.sessions,
            "actions": self.actions,
        }

    def _prune(self) -> None:
        """Drop entries older than the kept days; open sessions and drills stay."""
        limit = dt_util.utcnow() - timedelta(days=self.days)

        def keep(item: dict[str, Any], key: str = "at") -> bool:
            moment = parse_time(item.get(key))
            return moment is None or moment >= limit

        self.events = [item for item in self.events if keep(item)]
        self.speedtests = [item for item in self.speedtests if keep(item)]
        self.sessions = [
            item for item in self.sessions if item.get("until") is None or keep(item, "until")
        ]
        self.actions = [
            item for item in self.actions if keep(item, "last_at" if "last_at" in item else "at")
        ][-ACTIONS_KEPT:]


def _valid(item: Any) -> bool:
    return isinstance(item, dict) and parse_time(item.get("at")) is not None


def parse_time(value: Any) -> datetime | None:
    """Return the time an entry keeps as ISO text; None if it is none."""
    return dt_util.parse_datetime(value) if isinstance(value, str) else None


def event_time(item: dict[str, Any]) -> datetime:
    """Return when an entry happened; entries without a time sort first."""
    return parse_time(item.get("at")) or dt_util.utc_from_timestamp(0)


def _local_day(item: dict[str, Any]) -> date:
    return dt_util.as_local(event_time(item)).date()


def _now() -> str:
    return dt_util.utcnow().isoformat()
