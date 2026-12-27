"""The state of UniFi Protect's alarm, and who armed and disarmed it.

The state comes from the alarm profiles of Protect's official API alone. The
event log is only a history: it names the user of every change.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.util import dt as dt_util

from .air import _text
from .model import _dict, _timestamp_ms

ARMING = "arming"  # the exit delay runs
ARMED = "armed"
DISARMED = "disarmed"
ARM_EVENTS = (ARMING, ARMED, DISARMED)
UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ArmProfile:
    """A profile of the alarm with its present state."""

    ident: str | None
    name: str | None
    state: str  # as Protect names it: one of ``ARM_EVENTS``, "breaching" or "breached"
    since: datetime | None


@dataclass(frozen=True, slots=True)
class ArmChange:
    """A change of one profile of the alarm."""

    ident: str
    at: datetime
    state: str  # one of ``ARM_EVENTS``
    profile_id: str | None
    profile: str | None
    user: str | None  # as Protect names it; None: it names nobody


def parse_arm_changes(events: Iterable[dict[str, Any]]) -> dict[str, ArmChange]:
    """Return the changes in Protect's event log by the ID of their event."""
    changes = {}
    for event in events:
        ident, state = _text(event.get("id")), event.get("type")
        at = _timestamp_ms(event.get("start"))
        if ident is None or at is None or state not in ARM_EVENTS:
            continue
        metadata = _dict(event.get("metadata"))
        changes[ident] = ArmChange(
            ident=ident,
            at=at,
            state=state,
            profile_id=_text(metadata.get("armProfileId")),
            profile=_text(metadata.get("armProfileName")),
            user=_text(metadata.get("userName")),
        )
    return changes


def join_arm_changes(
    known: Iterable[ArmChange], new: dict[str, ArmChange], keep: int
) -> list[ArmChange]:
    """Return the known and the new changes, newest first."""
    joined = {change.ident: change for change in known} | new
    return sorted(joined.values(), key=lambda change: change.at, reverse=True)[:keep]


def parse_arm_profiles(profiles: Iterable[dict[str, Any]]) -> list[ArmProfile]:
    """Return the profiles of Protect's official API; one without a state is unknown."""
    parsed = []
    for raw in profiles:
        since = dt_util.parse_datetime(str(raw.get("state_set_at")))
        parsed.append(
            ArmProfile(
                ident=_text(raw.get("id")),
                name=_text(raw.get("title")),
                state=_text(raw.get("state")) or UNKNOWN,
                since=since if since and since.tzinfo else None,
            )
        )
    return parsed


def disarmed_since(profiles: list[ArmProfile]) -> datetime | None:
    """Return since when every profile is disarmed.

    None: one is not, or it is not known. No profile and a profile without a
    time count as not known.
    """
    since = []
    for profile in profiles:
        if profile.state != DISARMED or profile.since is None:
            return None
        since.append(profile.since)
    return max(since, default=None)


def last_change(profile: ArmProfile, changes: list[ArmChange]) -> ArmChange | None:
    """Return the change that led to the profile's state, from the event log, newest first.

    None if the log does not know it: its last change of the profile must agree.
    """
    change = next((c for c in changes if c.profile_id == profile.ident), None)
    if change is None or (change.state == DISARMED) != (profile.state == DISARMED):
        return None
    return change


def without_exit_delays(changes: list[ArmChange]) -> list[ArmChange]:
    """Return the changes without an "arming" that became "armed": one act, not two."""
    after: dict[str | None, str] = {}
    shown = []
    for change in changes:
        if change.state != ARMING or after.get(change.profile_id) != ARMED:
            shown.append(change)
        after[change.profile_id] = change.state
    return shown
