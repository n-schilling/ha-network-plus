"""The log of the page: what Network Plus changed or started on the console, and for whom.

Every write to the console goes through ``ActionLog.write``, which keeps how
it ended in the console's history. What Network Plus refuses by itself, before
anything is sent, is no write and is not kept.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, Literal

from aiohttp import ServerDisconnectedError

from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .api import NetworkWriteUnknownError
from .const import DOMAIN

if TYPE_CHECKING:
    from .arm_origin import ArmOrigins
    from .history import History

ENFORCE_BACKUP: Final = "enforce_backup"
RELEASE_BACKUP: Final = "release_backup"
START_SPEEDTEST: Final = "start_speedtest"
TEST_GATEWAY: Final = "test_gateway"
CLEAR_GLASS_BREAK: Final = "clear_glass_break"
CLEAR_OUTAGE_NOTICE: Final = "clear_outage_notice"
CHANGE_SENSOR: Final = "change_sensor"
CREATE_API_KEY: Final = "create_api_key"

DONE: Final = "done"
FAILED: Final = "failed"
# The request went out, but the console's answer did not come: it may have taken it
UNKNOWN: Final = "unknown"

# Network Plus itself, without anybody in Home Assistant asking for it
AUTOMATIC: Final = "automatic"
BY_SETUP: Final = "setup"
# Who a write is for: the context of an action, or Network Plus itself; None: not known
type Cause = Context | Literal["automatic"] | None

# Writes of the setup, by the console's MAC, until its entry is loaded and keeps them
DATA_SETUP_ACTIONS: HassKey[dict[str, list[dict[str, Any]]]] = HassKey(f"{DOMAIN}_setup_actions")


@dataclass(slots=True)
class Action:
    """A write in progress; the setting and its value may be told while it runs."""

    setting: str | None = None
    value: bool | float | str | None = None


def outcome(err: BaseException) -> str:
    """Return whether a write failed, or whether that is not known."""
    cause: BaseException | None = err
    while cause is not None:
        if isinstance(cause, NetworkWriteUnknownError | TimeoutError | ServerDisconnectedError):
            return UNKNOWN
        cause = cause.__cause__
    return FAILED


@callback
def note_setup_action(hass: HomeAssistant, mac: str, action: str, err: Exception | None) -> None:
    """Keep a write of the setup until the console's entry is loaded."""
    hass.data.setdefault(DATA_SETUP_ACTIONS, {}).setdefault(mac, []).append(
        {
            "at": dt_util.utcnow().isoformat(),
            "action": action,
            "target": None,
            "setting": None,
            "value": None,
            "origin": {"kind": BY_SETUP},
            "result": outcome(err) if err else DONE,
            "error": str(err) if err else None,
        }
    )


class ActionLog:
    """Keeps the writes to one console."""

    def __init__(self, history: History, origins: ArmOrigins) -> None:
        """Initialize the log; ``origins`` tells who is behind a context."""
        self._history = history
        self._origins = origins

    @callback
    def take_setup_actions(self, hass: HomeAssistant, mac: str) -> None:
        """Take over what the setup wrote before the entry was loaded."""
        for item in hass.data.get(DATA_SETUP_ACTIONS, {}).pop(mac, []):
            self._history.add_action(item)

    @asynccontextmanager
    async def write(
        self, action: str, by: Cause, target: str | None = None
    ) -> AsyncIterator[Action]:
        """Keep the write made inside, however it ends; its error passes on."""
        started = dt_util.utcnow().isoformat()
        origin = await self._origin(by)
        details = Action()

        @callback
        def note(result: str, error: str | None = None) -> None:
            self._history.add_action(
                {
                    "at": started,
                    "action": action,
                    "target": target,
                    "setting": details.setting,
                    "value": details.value,
                    "origin": origin,
                    "result": result,
                    "error": error,
                }
            )

        try:
            yield details
        except asyncio.CancelledError:
            note(UNKNOWN)
            raise
        except Exception as err:
            note(outcome(err), str(err))
            raise
        note(DONE)

    async def _origin(self, by: Cause) -> dict[str, str] | None:
        if by == AUTOMATIC:
            return {"kind": AUTOMATIC}
        origin = await self._origins.async_of(by) if isinstance(by, Context) else None
        return origin.as_dict() if origin else None
