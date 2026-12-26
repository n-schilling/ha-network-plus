"""Tests for marking UniFi Network's notice about repeated outages as read."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.network_plus.api import (
    NOTICES_PAGE,
    NetworkError,
    NetworkPermissionError,
    NetworkServerError,
)
from custom_components.network_plus.const import CONF_CLEAR_OUTAGE_NOTICE, OUTAGE_NOTICE_EVENT

from .conftest import FakeConsole
from .test_api import FakeResponse, FakeSession, _client

OUTAGE = {"event": OUTAGE_NOTICE_EVENT, "status": "NEW"}
OTHER = {"event": "THREAT_BLOCKED", "status": "NEW"}
CRITICAL = "/proxy/network/v2/api/site/default/system-log/critical"


async def _start(hass: HomeAssistant, entry: MockConfigEntry, *, on: bool = True) -> None:
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, options={CONF_CLEAR_OUTAGE_NOTICE: on})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("notices", "marks"),
    [
        ([OUTAGE], 1),
        ([OUTAGE, OUTAGE], 1),
        ([], 0),
        # Marking takes all of them, so another one keeps everything unread
        ([OUTAGE, OTHER], 0),
        ([OUTAGE, {}], 0),
        # A full page: there may be more
        ([OUTAGE] * NOTICES_PAGE, 0),
    ],
)
async def test_only_the_outage_notice(
    hass: HomeAssistant,
    console: FakeConsole,
    admin_entry: MockConfigEntry,
    notices: list[dict[str, Any]],
    marks: int,
) -> None:
    """Only if nothing else is unread, the notice is marked, once."""
    console.notices = notices
    await _start(hass, admin_entry)
    await admin_entry.runtime_data.coordinator.async_refresh()
    assert console.notice_marks == marks


async def test_one_that_comes_in_meanwhile(
    hass: HomeAssistant, console: FakeConsole, admin_entry: MockConfigEntry
) -> None:
    """The second read sees it, also if the console's clock is fast."""
    console.notices = [OUTAGE]
    console.late_notice = OTHER
    await _start(hass, admin_entry)
    assert console.notice_marks == 0
    assert console.notices_until is not None
    assert console.notices_until > dt_util.utcnow() + timedelta(hours=1)


async def test_off_by_default(
    hass: HomeAssistant, console: FakeConsole, admin_entry: MockConfigEntry
) -> None:
    """Without the switch the log is not even read."""
    console.notices = [OUTAGE]
    await _start(hass, admin_entry, on=False)
    assert (console.notice_reads, console.notice_marks) == (0, 0)


async def test_not_without_the_admin_features(
    hass: HomeAssistant, console: FakeConsole, config_entry: MockConfigEntry
) -> None:
    """The read-only user never writes."""
    console.notices = [OUTAGE]
    await _start(hass, config_entry)
    assert (console.notice_reads, console.notice_marks) == (0, 0)


@pytest.mark.parametrize("failing", ["notices_error", "notices_mark_error"])
@pytest.mark.parametrize("error", [NetworkServerError("HTTP 500"), NetworkPermissionError("403")])
async def test_failure(
    hass: HomeAssistant,
    console: FakeConsole,
    admin_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
    failing: str,
    error: NetworkError,
) -> None:
    """A failure is warned about once and never fails the poll; the next poll tries again."""
    console.notices = [OUTAGE]
    setattr(console, failing, error)
    await _start(hass, admin_entry)
    coordinator = admin_entry.runtime_data.coordinator
    await coordinator.async_refresh()
    assert coordinator.last_update_success
    assert caplog.text.count("could not be marked as read") == 1
    setattr(console, failing, None)
    await coordinator.async_refresh()
    assert console.notices == []


async def test_requests() -> None:
    """The log answers with a list or an envelope; marking has no body and an empty answer."""
    session = FakeSession()
    session.login = [FakeResponse(200)]
    session.puts[CRITICAL] = [
        FakeResponse(200, [OUTAGE]),
        FakeResponse(200, {"data": [OUTAGE]}),
        FakeResponse(200, {"error": "x"}),
        FakeResponse(200, ["x"]),
    ]
    session.puts[f"{CRITICAL}/mark-all-as-read"] = [FakeResponse(204, None)]
    client = _client(session)
    start, end = datetime(2024, 1, 1, tzinfo=UTC), datetime(2024, 1, 2, tzinfo=UTC)
    assert await client.get_critical_notices(start, end) == [OUTAGE]
    assert await client.get_critical_notices(start, end) == [OUTAGE]
    for _ in range(2):
        with pytest.raises(NetworkError, match="unexpected answer"):
            await client.get_critical_notices(start, end)
    assert session.writes[0][2]["timestampFrom"] == 1_704_067_200_000
    await client.mark_critical_notices_read()
    assert session.writes[-1][0] == "PUT"
    assert session.writes[-1][2] is None
