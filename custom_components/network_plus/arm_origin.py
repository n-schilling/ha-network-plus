"""Who or what in Home Assistant armed UniFi Protect's alarm.

Protect logs the user its caller logs in with. For Home Assistant that is
always the one of its UniFi Protect integration. Home Assistant itself knows
more: every action carries a context, and an automation's context names the
one that triggered it. So the chain is followed from the profile's alarm
panel back to a person or to the first automation.

Another application may arm the alarm as well, even with the same user. An
origin therefore counts only for a change Home Assistant made itself, to the
same profile, at the same time and with the user it logs in with.
"""

from __future__ import annotations

from collections import OrderedDict, deque
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.const import EVENT_CALL_SERVICE, EVENT_STATE_CHANGED
from homeassistant.core import (
    CALLBACK_TYPE,
    Context,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.helpers import entity_registry as er

from .air import _text
from .arming import ARMED, ARMING, DISARMED, ArmChange
from .model import _dict

PROTECT_DOMAIN = "unifiprotect"
PANELS = "alarm_control_panel."
# In the unique ID of the panel of a profile, before the profile's ID
PROFILE_KEY = "_arm_profile_"
EVENT_AUTOMATION_TRIGGERED = "automation_triggered"
# A tap on a button of a notification
EVENT_NOTIFICATION_ACTION = "mobile_app_notification_action"

PANEL_STATES = {"arming": ARMING, "armed_away": ARMED, "disarmed": DISARMED}

# How far the clocks of the console and of Home Assistant may be apart
MAX_APART = timedelta(seconds=30)
CONTEXTS_KEPT = 1000
CHANGES_KEPT = 50

BY_USER = "user"
BY_AUTOMATION = "automation"


@dataclass(frozen=True, slots=True)
class ArmOrigin:
    """A person or an automation in Home Assistant."""

    kind: str  # ``BY_USER`` or ``BY_AUTOMATION``
    name: str

    def as_dict(self) -> dict[str, str]:
        """Return the origin for the config entry and the page."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Any) -> ArmOrigin | None:
        """Return the origin kept in the config entry; None if it is none."""
        kept = _dict(data)
        kind, name = kept.get("kind"), _text(kept.get("name"))
        return cls(kind, name) if kind in (BY_USER, BY_AUTOMATION) and name else None


@dataclass(frozen=True, slots=True)
class _Cause:
    """What is known of a context."""

    user_id: str | None
    automation: str | None
    parent_id: str | None


@dataclass(frozen=True, slots=True)
class _PanelChange:
    """A change of a profile that Home Assistant made."""

    at: datetime
    state: str
    profile_id: str
    login: str | None  # the user Home Assistant logs in to Protect with
    user_id: str | None
    automation: str | None


class ArmOrigins:
    """Remembers what Home Assistant did to the panels of UniFi Protect's profiles."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize without anything known."""
        self._hass = hass
        self._causes: OrderedDict[str, _Cause] = OrderedDict()
        self._changes: deque[_PanelChange] = deque(maxlen=CHANGES_KEPT)

    @callback
    def attach(self) -> CALLBACK_TYPE:
        """Listen from now on; return what ends it."""
        bus = self._hass.bus
        ends = [
            bus.async_listen(EVENT_CALL_SERVICE, self._on_action),
            bus.async_listen(EVENT_NOTIFICATION_ACTION, self._on_action),
            bus.async_listen(EVENT_AUTOMATION_TRIGGERED, self._on_automation),
            bus.async_listen(EVENT_STATE_CHANGED, self._on_state, event_filter=_is_panel),
        ]

        @callback
        def detach() -> None:
            for end in ends:
                end()

        return detach

    @callback
    def _on_action(self, event: Event[Any]) -> None:
        if event.context.user_id:
            self._note(event.context, None)

    @callback
    def _on_automation(self, event: Event[Any]) -> None:
        self._note(event.context, _text(event.data.get("name")))

    def _note(self, context: Context, automation: str | None) -> None:
        # The first word on a context stays: the automation that has it calls actions with it
        self._causes.setdefault(context.id, _Cause(context.user_id, automation, context.parent_id))
        while len(self._causes) > CONTEXTS_KEPT:
            self._causes.popitem(last=False)

    @callback
    def _on_state(self, event: Event[EventStateChangedData]) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if new is None or (old is not None and old.state == new.state):
            return
        state = PANEL_STATES.get(new.state)
        entity = er.async_get(self._hass).async_get(new.entity_id)
        if state is None or entity is None or entity.platform != PROTECT_DOMAIN:
            return
        _, found, profile_id = entity.unique_id.partition(PROFILE_KEY)
        user_id, automation = self._cause(new.context)
        if not found or not (user_id or automation):
            return
        entry = self._hass.config_entries.async_get_entry(entity.config_entry_id or "")
        login = _text(entry.data.get("username")) if entry else None
        self._changes.append(
            _PanelChange(new.last_changed, state, profile_id, login, user_id, automation)
        )

    def _cause(self, context: Context) -> tuple[str | None, str | None]:
        """Follow a context back to a user or to the first automation."""
        user_id, automation, ident = context.user_id, None, context.id
        parent_id = context.parent_id
        seen: set[str] = set()
        while user_id is None and ident not in seen:
            seen.add(ident)
            if cause := self._causes.get(ident):
                user_id = cause.user_id
                automation = cause.automation or automation
                parent_id = cause.parent_id
            if parent_id is None:
                break
            ident = parent_id
        return user_id, automation

    async def async_find(self, change: ArmChange) -> ArmOrigin | None:
        """Return who in Home Assistant made a change of Protect's log; None if nobody did."""
        if change.user is None:
            return None
        near = [
            made
            for made in self._changes
            if (made.state, made.profile_id) == (change.state, change.profile_id)
            and made.login is not None
            and made.login.casefold() == change.user.casefold()
            and abs(made.at - change.at) <= MAX_APART
        ]
        if not near:
            return None
        made = min(near, key=lambda made: abs(made.at - change.at))
        return await self._origin(made.user_id, made.automation)

    async def async_of(self, context: Context) -> ArmOrigin | None:
        """Return who or what is behind an action's context; None if that is not known."""
        return await self._origin(*self._cause(context))

    async def _origin(self, user_id: str | None, automation: str | None) -> ArmOrigin | None:
        if user_id is None:
            return ArmOrigin(BY_AUTOMATION, automation) if automation else None
        name = await self._user_name(user_id)
        return ArmOrigin(BY_USER, name) if name else None

    async def _user_name(self, user_id: str) -> str | None:
        """Return the name of a user's person, else the user's own."""
        for person in self._hass.states.async_all("person"):
            if person.attributes.get("user_id") == user_id:
                return person.name
        user = await self._hass.auth.async_get_user(user_id)
        return user.name if user else None


@callback
def _is_panel(data: EventStateChangedData) -> bool:
    return data["entity_id"].startswith(PANELS)


def follow_exit_delays(
    changes: Iterable[ArmChange], origins: dict[str, ArmOrigin]
) -> dict[str, ArmOrigin]:
    """Return the origins with that of "arming" also for the "armed" it became.

    Nobody acts when the exit delay is over. ``changes`` are newest first.
    """
    found = dict(origins)
    before: dict[str | None, ArmChange] = {}
    for change in reversed(list(changes)):
        last = before.get(change.profile_id)
        if (
            change.state == ARMED
            and last is not None
            and last.state == ARMING
            and last.user == change.user
            and last.ident in found
        ):
            found.setdefault(change.ident, found[last.ident])
        before[change.profile_id] = change
    return found
