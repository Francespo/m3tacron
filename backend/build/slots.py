"""Slot normalization shared by the builder catalog, codec, and rules engine."""
from __future__ import annotations

import re

# Canonical display names used in the builder catalog. XWA data uses "Payload"
# on pilot upgrade bars while upgrade cards still list the older "Device" name,
# so both normalize to the same slot type.
_CANONICAL_SLOTS: dict[str, str] = {
    "astromech": "Astromech",
    "cannon": "Cannon",
    "cargo": "Cargo",
    "command": "Command",
    "configuration": "Configuration",
    "config": "Configuration",
    "crew": "Crew",
    "device": "Payload",
    "payload": "Payload",
    "forcepower": "Force Power",
    "force-power": "Force Power",
    "force power": "Force Power",
    "gunner": "Gunner",
    "hardpoint": "Hardpoint",
    "hyperdrive": "Hyperdrive",
    "illicit": "Illicit",
    "missile": "Missile",
    "modification": "Modification",
    "sensor": "Sensor",
    "tacticalrelay": "Tactical Relay",
    "tactical-relay": "Tactical Relay",
    "tactical relay": "Tactical Relay",
    "talent": "Talent",
    "team": "Team",
    "tech": "Tech",
    "title": "Title",
    "torpedo": "Torpedo",
    "turret": "Turret",
}

# Canonical XWS upgrade map keys used for export.
SLOT_XWS_KEYS: dict[str, str] = {
    "Astromech": "astromech",
    "Cannon": "cannon",
    "Cargo": "cargo",
    "Command": "command",
    "Configuration": "configuration",
    "Crew": "crew",
    "Payload": "device",
    "Force Power": "force-power",
    "Gunner": "gunner",
    "Hardpoint": "hardpoint",
    "Hyperdrive": "hyperdrive",
    "Illicit": "illicit",
    "Missile": "missile",
    "Modification": "modification",
    "Sensor": "sensor",
    "Tactical Relay": "tactical-relay",
    "Talent": "talent",
    "Team": "team",
    "Tech": "tech",
    "Title": "title",
    "Torpedo": "torpedo",
    "Turret": "turret",
}


def _compact_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").strip().lower())


def canonical_slot(slot: str | None) -> str:
    """Return the canonical display slot name for an XWS/data slot value."""
    if not slot:
        return ""
    raw = str(slot).strip()
    if raw in _CANONICAL_SLOTS.values():
        return raw
    compact = _compact_key(raw)
    for key, canonical in _CANONICAL_SLOTS.items():
        if _compact_key(key) == compact:
            return canonical
    return raw[:1].upper() + raw[1:] if raw else ""


def slot_xws_key(slot: str | None) -> str:
    """Return the canonical XWS upgrades-map key for a slot."""
    canonical = canonical_slot(slot)
    if canonical in SLOT_XWS_KEYS:
        return SLOT_XWS_KEYS[canonical]
    return _compact_key(canonical) or "unknown"


def slot_lookup_key(slot: str | None) -> str:
    """Normalized comparison key for tolerant import/restriction checks."""
    return _compact_key(canonical_slot(slot))
