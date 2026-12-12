"""Unstable uplinks and a lost internet, from the outages the gateway reports.

An uplink is unstable once it went down as often as the setting says within
its window, and stable again after the quiet time without another outage.
The internet counts as lost once every uplink was offline for the delay set.

Both live in the history of the page: after a restart, an unstable uplink
and a lost internet that were announced are taken up again from there, and
the outages that count come from there too, so nothing runs only in memory.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util

from .const import (
    CONF_INTERNET_LOST_MINUTES,
    CONF_STABLE_AFTER_MINUTES,
    CONF_UNSTABLE_OUTAGES,
    CONF_UNSTABLE_WINDOW_MINUTES,
    DEFAULT_INTERNET_LOST_MINUTES,
    DEFAULT_STABLE_AFTER_MINUTES,
    DEFAULT_UNSTABLE_OUTAGES,
    DEFAULT_UNSTABLE_WINDOW_MINUTES,
)
from .coordinator import NetworkCoordinator
from .history import History
from .model import (
    EVENT_BRIEF_FAILOVER,
    EVENT_INTERNET_LOST,
    EVENT_INTERNET_RESTORED,
    EVENT_UPLINK_DOWN,
    EVENT_UPLINK_STABLE,
    EVENT_UPLINK_UNSTABLE,
    UplinkEvent,
)


@dataclass(slots=True)
class Phase:
    """The time an uplink is unstable."""

    since: datetime  # the first outage of the window that made it unstable
    outages: int  # outages from ``since`` on
    last: datetime  # the latest outage


class Stability:
    """Follow the outages of one console's uplinks and whether the internet is there."""

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: NetworkCoordinator,
        history: History,
        options: Mapping[str, Any],
    ) -> None:
        """Initialize with the settings in ``options``."""
        self.hass = hass
        self.coordinator = coordinator
        self.history = history
        self.outages_needed = int(options.get(CONF_UNSTABLE_OUTAGES, DEFAULT_UNSTABLE_OUTAGES))
        self.window = timedelta(
            minutes=int(options.get(CONF_UNSTABLE_WINDOW_MINUTES, DEFAULT_UNSTABLE_WINDOW_MINUTES))
        )
        self.quiet = timedelta(
            minutes=int(options.get(CONF_STABLE_AFTER_MINUTES, DEFAULT_STABLE_AFTER_MINUTES))
        )
        self.lost_delay = timedelta(
            minutes=int(options.get(CONF_INTERNET_LOST_MINUTES, DEFAULT_INTERNET_LOST_MINUTES))
        )
        # Outages within the window, per uplink key
        self._outages: dict[str, list[datetime]] = {}
        # Unstable uplinks by key
        self.unstable: dict[str, Phase] = {}
        # Since when every uplink is offline, and since when that counts as
        # the internet lost (the same moment, once the delay passed)
        self._offline_since: datetime | None = None
        self.lost_since: datetime | None = None
        self._unsub_stable: dict[str, CALLBACK_TYPE] = {}
        self._unsub_lost: CALLBACK_TYPE | None = None

    @property
    def enabled(self) -> bool:
        """Return whether unstable uplinks are detected at all."""
        return self.outages_needed > 0

    @property
    def internet_lost(self) -> bool:
        """Return whether every uplink is offline for longer than the delay."""
        return self.lost_since is not None

    @callback
    def attach(self) -> Callable[[], None]:
        """Take up the state from the history and follow the console.

        Returns the function that stops it.
        """
        self._seed()
        removers = [
            self.coordinator.async_add_event_listener(self._on_event),
            self.coordinator.async_add_listener(self._check_lost),
        ]
        self._check_lost()
        # The entities were added before: they show what the history brought back
        self.coordinator.async_update_listeners()

        @callback
        def _detach() -> None:
            for remove in removers:
                remove()
            for unsub in self._unsub_stable.values():
                unsub()
            self._unsub_stable.clear()
            self._cancel_lost()

        return _detach

    # ---- Unstable uplinks ----

    def _seed(self) -> None:
        """Rebuild the outages, the unstable uplinks and a lost internet from the history."""
        now = dt_util.utcnow()
        primary = self.coordinator.data.primary if self.coordinator.data else None
        outages: dict[str, list[datetime]] = {}
        announced: dict[str, datetime | None] = {}
        lost: datetime | None = None
        # The history keeps only entries with a valid time
        for item in sorted(self.history.events, key=_at):
            at = _at(item)
            kind = item.get("type")
            key = item.get("uplink")
            if kind == EVENT_UPLINK_DOWN and isinstance(key, str):
                outages.setdefault(key, []).append(at)
            elif kind == EVENT_BRIEF_FAILOVER and primary is not None:
                outages.setdefault(primary, []).append(at)
            elif kind == EVENT_UPLINK_UNSTABLE and isinstance(key, str):
                announced[key] = _parse(item.get("since")) or at
            elif kind == EVENT_UPLINK_STABLE and isinstance(key, str):
                announced[key] = None
            elif kind == EVENT_INTERNET_LOST:
                lost = _parse(item.get("since")) or at
            elif kind == EVENT_INTERNET_RESTORED:
                lost = None
        for key, since in announced.items():
            if since is None:
                continue
            times = [t for t in outages.get(key, []) if t >= since]
            phase = Phase(since=since, outages=max(len(times), 1), last=max(times, default=since))
            self.unstable[key] = phase
            if not self.enabled or now - phase.last >= self.quiet:
                # It became stable while Home Assistant was not running, or the
                # detection was switched off since
                self._end_phase(key)
            else:
                self._schedule_stable(key)
        for key, times in outages.items():
            recent = [t for t in times if now - t < self.window]
            if recent:
                self._outages[key] = recent
        self.lost_since = lost
        self._offline_since = lost

    @callback
    def _on_event(self, event: UplinkEvent) -> None:
        """Count an uplink going down, and a brief failover as one of the preferred uplink."""
        if not self.enabled:
            return
        state = self.coordinator.data
        if event.type == EVENT_UPLINK_DOWN:
            key = event.attributes.get("uplink")
            at = dt_util.utcnow()
        elif event.type == EVENT_BRIEF_FAILOVER:
            key = state.primary if state is not None else None
            at = _parse(event.attributes.get("at")) or dt_util.utcnow()
        else:
            return
        if not isinstance(key, str):
            return
        if state is not None and key == state.primary and self.coordinator.drill_running:
            # Switched off on purpose
            return
        self._outage(key, at)

    @callback
    def _outage(self, key: str, at: datetime) -> None:
        now = dt_util.utcnow()
        times = sorted([*self._outages.get(key, []), at])
        times = [t for t in times if now - t < self.window]
        self._outages[key] = times
        phase = self.unstable.get(key)
        if phase is not None:
            phase.outages += 1
            phase.last = max(phase.last, at)
            self._schedule_stable(key)
            return
        if len(times) < self.outages_needed:
            return
        phase = Phase(since=times[0], outages=len(times), last=times[-1])
        self.unstable[key] = phase
        self._schedule_stable(key)
        self._emit(
            UplinkEvent(
                EVENT_UPLINK_UNSTABLE,
                {
                    "uplink": key,
                    "uplink_name": self._name(key),
                    "outages": phase.outages,
                    "window_minutes": int(self.window.total_seconds() // 60),
                    "since": phase.since.isoformat(),
                },
            )
        )

    @callback
    def _schedule_stable(self, key: str) -> None:
        if (unsub := self._unsub_stable.pop(key, None)) is not None:
            unsub()
        phase = self.unstable[key]

        @callback
        def _quiet(_now: datetime) -> None:
            self._unsub_stable.pop(key, None)
            current = self.unstable.get(key)
            if current is not None and dt_util.utcnow() - current.last >= self.quiet:
                self._end_phase(key)

        self._unsub_stable[key] = async_track_point_in_utc_time(
            self.hass, _quiet, phase.last + self.quiet
        )

    @callback
    def _end_phase(self, key: str) -> None:
        """End the unstable time of ``key``; its timer has run or was never set."""
        phase = self.unstable.pop(key)
        # Stable since the quiet time after the last outage passed, also when
        # that is announced only now, after a start
        ended = min(dt_util.utcnow(), phase.last + self.quiet)
        minutes = (ended - phase.since).total_seconds() / 60
        self._emit(
            UplinkEvent(
                EVENT_UPLINK_STABLE,
                {
                    "uplink": key,
                    "uplink_name": self._name(key),
                    "outages": phase.outages,
                    "unstable_minutes": round(minutes),
                },
            )
        )

    # ---- Lost internet ----

    @callback
    def _check_lost(self) -> None:
        """Note every uplink offline, or one back; announce the internet lost or back.

        An uplink whose status the gateway got stuck on works, so it does not count as offline.
        """
        state = self.coordinator.data
        if state is None or not self.coordinator.last_update_success:
            return
        offline = bool(state.uplinks) and all(
            uplink.online is False and key not in self.coordinator.stale
            for key, uplink in state.uplinks.items()
        )
        now = dt_util.utcnow()
        if offline:
            if self._offline_since is None:
                self._offline_since = now
                if self.lost_delay:
                    self._unsub_lost = async_track_point_in_utc_time(
                        self.hass, self._lost, now + self.lost_delay
                    )
                else:
                    self._lost(now)
            return
        self._offline_since = None
        self._cancel_lost()
        if self.lost_since is not None:
            since = self.lost_since
            self.lost_since = None
            self._emit(
                UplinkEvent(
                    EVENT_INTERNET_RESTORED,
                    {"since": since.isoformat(), "seconds": round((now - since).total_seconds())},
                )
            )

    @callback
    def _lost(self, now: datetime) -> None:
        """Announce the internet lost; the timer goes whenever an uplink comes back."""
        self._unsub_lost = None
        self.lost_since = self._offline_since or now
        self._emit(UplinkEvent(EVENT_INTERNET_LOST, {"since": self.lost_since.isoformat()}))

    @callback
    def _cancel_lost(self) -> None:
        if self._unsub_lost is not None:
            self._unsub_lost()
            self._unsub_lost = None

    # ---- Helpers ----

    @callback
    def _emit(self, event: UplinkEvent) -> None:
        """Pass the event on and let the entities show the new state."""
        self.coordinator.emit([event])
        self.coordinator.async_update_listeners()

    def _name(self, key: str) -> str | None:
        state = self.coordinator.data
        uplink = state.uplinks.get(key) if state is not None else None
        return uplink.name if uplink is not None else None


def _parse(value: Any) -> datetime | None:
    return dt_util.parse_datetime(value) if isinstance(value, str) else None


def _at(item: dict[str, Any]) -> datetime:
    return _parse(item.get("at")) or dt_util.utc_from_timestamp(0)
