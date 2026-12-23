"""What every device of UniFi Protect has."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.helpers.device_registry import format_mac

# The value of ``state`` of a device Protect reaches
CONNECTED = "CONNECTED"


@dataclass(frozen=True, slots=True)
class ProtectDevice:
    """A device of UniFi Protect."""

    mac: str
    name: str
    model: str
    version: str | None
    online: bool  # Protect reaches it


def device_fields(raw: dict[str, Any], fallback: str) -> dict[str, Any]:
    """Return the fields of ``ProtectDevice``; Protect sends a MAC without separators."""
    model = str(raw.get("marketName") or raw.get("type") or fallback)
    return {
        "mac": format_mac(str(raw["mac"])),
        "name": str(raw.get("name") or model),
        "model": model,
        "version": str(raw["firmwareVersion"]) if raw.get("firmwareVersion") else None,
        "online": raw.get("state") == CONNECTED,
    }
