"""Who armed and disarmed UniFi Protect's alarm, from Protect's event log.

The profiles themselves are open to the console's owner only. The event log
names the profile and the user of every change, so the last change of each
profile is its present state.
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


def active_profiles(changes: list[ArmChange]) -> list[ArmChange]:
    """Return the last change of every profile that is armed or about to be."""
    last: dict[str | None, ArmChange] = {}
    for change in changes:
        last.setdefault(change.profile_id, change)
    return [change for change in last.values() if change.state != DISARMED]


def disarmed_since(profiles: list[dict[str, Any]]) -> datetime | None:
    """Return since when every profile of Protect's official API is disarmed.

    None: one is not, or it is not known. No profile and a profile without a
    time count as not known.
    """
    since = []
    for profile in profiles:
        at = dt_util.parse_datetime(str(profile.get("state_set_at")))
        if profile.get("state") != DISARMED or at is None or at.tzinfo is None:
            return None
        since.append(at)
    return max(since, default=None)


def without_exit_delays(changes: list[ArmChange]) -> list[ArmChange]:
    """Return the changes without an "arming" that became "armed": one act, not two."""
    after: dict[str | None, str] = {}
    shown = []
    for change in changes:
        if change.state != ARMING or after.get(change.profile_id) != ARMED:
            shown.append(change)
        after[change.profile_id] = change.state
    return shown
