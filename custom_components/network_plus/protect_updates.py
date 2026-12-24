"""The updates UniFi Protect pushes over its websocket.

A packet has two frames, the action and the changed fields. Each frame starts
with a header: its type, the format of its content, whether that is deflated,
and its size.
"""

from __future__ import annotations

import json
import struct
from typing import Any
import zlib

HEADER = struct.Struct(">BBBxI")
FORMAT_JSON = 1
# No update comes near this; it bounds what a broken packet can inflate to
MAX_INFLATED = 1024 * 1024

MODEL_SENSOR = "sensor"
MODEL_EVENT = "event"


def decode_update(data: bytes) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Return the action and the changes of a sensor's update or a new event; None for the rest.

    Raises ``ValueError`` for a packet that cannot be read. The changes of
    anything else are not even inflated.
    """
    payload, kind, offset = _frame(data, 0)
    action = json.loads(payload) if kind == FORMAT_JSON else None
    if not isinstance(action, dict):
        return None
    model = action.get("modelKey")
    if model != MODEL_SENSOR and not (model == MODEL_EVENT and action.get("action") == "add"):
        return None
    payload, kind, _ = _frame(data, offset)
    changes = json.loads(payload) if kind == FORMAT_JSON else None
    return action, changes if isinstance(changes, dict) else {}


def _frame(data: bytes, offset: int) -> tuple[bytes, int, int]:
    """Return the content, the format and the end of the frame at ``offset``."""
    start = offset + HEADER.size
    if start > len(data):
        raise ValueError("truncated header")
    _, kind, deflated, size = HEADER.unpack_from(data, offset)
    end = start + size
    if end > len(data):
        raise ValueError("truncated frame")
    payload = data[start:end]
    if deflated:
        inflater = zlib.decompressobj()
        try:
            payload = inflater.decompress(payload, MAX_INFLATED)
        except zlib.error as err:
            raise ValueError(f"does not inflate: {err}") from err
        if inflater.unconsumed_tail:
            raise ValueError("inflates beyond the limit")
    return payload, kind, end


def merge(base: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """Return ``base`` with the changes, field by field; ``base`` stays as it is."""
    merged = dict(base)
    for field, value in changes.items():
        current = merged.get(field)
        merged[field] = (
            merge(current, value)
            if isinstance(value, dict) and isinstance(current, dict)
            else value
        )
    return merged
