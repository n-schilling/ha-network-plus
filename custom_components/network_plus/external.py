"""The data plan's usage as another entity reports it, for example read from the provider.

The console counts only the traffic of its own LTE device; a plan shared with
other devices (a phone, data passes) is counted by the provider alone. An
entity that reports the provider's value is taken while it is usable: a
number with a data size unit, reported recently enough and within the
current billing period. Otherwise the console's counter stands in.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import math

from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfInformation,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.util.unit_conversion import InformationConverter

from .model import (
    EXTERNAL_NO_TOTAL,
    EXTERNAL_NOT_A_NUMBER,
    EXTERNAL_NOT_FOUND,
    EXTERNAL_OLD_PERIOD,
    EXTERNAL_STALE,
    EXTERNAL_UNAVAILABLE,
    EXTERNAL_UNIT,
    ExternalUsage,
    Forecast,
)


def read_external(
    hass: HomeAssistant,
    usage_entity: str,
    total_entity: str | None,
    max_age: timedelta,
    period_start: datetime,
    now: datetime,
) -> ExternalUsage:
    """Return the usage the entity ``usage_entity`` reports, and the plan's size if one is set.

    The size is read only while the usage is usable, by the same rules.
    """
    used, reported_at, problem = _read(hass.states.get(usage_entity), max_age, period_start, now)
    total = None
    if used is not None and total_entity:
        total, _, _ = _read(hass.states.get(total_entity), max_age, period_start, now)
    return ExternalUsage(
        entity_id=usage_entity,
        used=used,
        total=total or None,
        reported_at=reported_at,
        problem=problem,
    )


def read_remaining(
    hass: HomeAssistant,
    remaining_entity: str,
    total_entity: str,
    max_age: timedelta,
    period_start: datetime,
    now: datetime,
) -> ExternalUsage:
    """Return the usage as the plan's size minus the data remaining, both read from entities.

    Both must be usable; the time is the remaining data's. Remaining data
    above the size (a pass the size does not show yet) counts as nothing used.
    """
    remaining, reported_at, problem = _read(
        hass.states.get(remaining_entity), max_age, period_start, now
    )
    if remaining is None:
        return ExternalUsage(remaining_entity, None, None, reported_at, problem)
    total, _, _ = _read(hass.states.get(total_entity), max_age, period_start, now)
    if not total:
        return ExternalUsage(remaining_entity, None, None, reported_at, EXTERNAL_NO_TOTAL)
    return ExternalUsage(remaining_entity, max(total - remaining, 0), total, reported_at)


def read_forecast(
    hass: HomeAssistant, entity_id: str, max_age: timedelta, now: datetime
) -> Forecast:
    """Return whether the binary sensor ``entity_id`` says the plan will not last (on)."""
    state = hass.states.get(entity_id)
    if state is None:
        return Forecast(entity_id, None, None, EXTERNAL_NOT_FOUND)
    reported_at = state.last_reported
    if state.state not in (STATE_ON, STATE_OFF):
        return Forecast(entity_id, None, reported_at, EXTERNAL_UNAVAILABLE)
    if now - reported_at > max_age:
        return Forecast(entity_id, None, reported_at, EXTERNAL_STALE)
    return Forecast(entity_id, state.state == STATE_ON, reported_at)


def _read(
    state: State | None, max_age: timedelta, period_start: datetime, now: datetime
) -> tuple[int | None, datetime | None, str | None]:
    """Return the bytes an entity reports, when it reported them, and why they are not usable.

    The time is ``last_reported``: an entity that writes the same value again
    counts as fresh, one that stopped writing does not.
    """
    if state is None:
        return None, None, EXTERNAL_NOT_FOUND
    reported_at = state.last_reported
    if state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
        return None, reported_at, EXTERNAL_UNAVAILABLE
    try:
        value = float(state.state)
    except ValueError:
        return None, reported_at, EXTERNAL_NOT_A_NUMBER
    if not math.isfinite(value) or value < 0:
        return None, reported_at, EXTERNAL_NOT_A_NUMBER
    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    if unit not in InformationConverter.VALID_UNITS:
        return None, reported_at, EXTERNAL_UNIT
    if now - reported_at > max_age:
        return None, reported_at, EXTERNAL_STALE
    if reported_at < period_start:
        # Still the last period's value: the provider has not been read since
        return None, reported_at, EXTERNAL_OLD_PERIOD
    used = InformationConverter.convert(value, unit, UnitOfInformation.BYTES)
    return round(used), reported_at, None
