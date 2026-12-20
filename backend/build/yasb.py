"""YASB XWA 50P URL encoder.

YASB loads a squad from URL parameters:
    https://yasb.app/?f=<faction>&d=v10ZsZ50Z<serialized>&sn=<name>&obs=<ids>

The v10 serialized payload uses YASB's internal numeric card ids:
    v10 Z <game-type> Z <points> Z <ship1> Y <ship2> ...
where each ship is:
    <pilot-id> X <upgrade-id> W <upgrade-id> ...
Standard Loadout pilots carry their fixed upgrades implicitly in YASB, so only
the pilot id is emitted for them. Obstacles travel in the separate ``obs``
comma-separated parameter.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import quote

from .codec import normalize_squad
from .rules import _flatten_pilot_upgrades
from .yasb_ids import load_yasb_ids

YASB_BASE_URL = "https://yasb.app/"
YASB_SERIALIZATION_VERSION = 10
YASB_XWA_GAME_TYPE = "s"
YASB_POINTS = 50
YASB_UNNAMED_SQUAD = "Unnamed Squadron"


class YasbEncodeError(ValueError):
    """Raised when a squad cannot be represented as a YASB ?d= link."""


def _encode_uri_component(value: str) -> str:
    # Mirrors JavaScript encodeURIComponent's unescaped set.
    return quote(str(value), safe="-_.!~*'()")


def _encode_uri(value: str) -> str:
    # Mirrors JavaScript encodeURI for the simple values YASB places here.
    return quote(str(value), safe=";,/?:@&=+$-_.!~*'()#")


def _card_yasb_id(
    card: dict[str, Any],
    mapping: dict[str, int],
    kind: str,
) -> int:
    raw = card.get("yasb_id")
    if raw is not None:
        try:
            return int(raw)
        except (TypeError, ValueError):
            pass
    key = str(card.get("id") or card.get("xws") or "")
    mapped = mapping.get(key)
    if mapped is None:
        name = card.get("name") or key or "(unknown)"
        raise YasbEncodeError(
            f"YASB link is not available: no YASB {kind} id for {name}."
        )
    return int(mapped)


def _faction_display_name(raw_faction: str, catalog: dict[str, Any]) -> str:
    key = str(raw_faction or "").strip().lower()
    if not key:
        raise YasbEncodeError("Select a faction before opening this squad on YASB.")
    for faction in catalog.get("factions") or []:
        if not isinstance(faction, dict):
            continue
        xws = str(faction.get("xws") or "").strip().lower()
        if xws == key:
            return str(faction.get("name") or xws)
    # The normalized XWS id can be compared directly with the display name
    # stripped of non-alphanumerics.
    compact = "".join(ch for ch in key if ch.isalnum())
    for faction in catalog.get("factions") or []:
        if not isinstance(faction, dict):
            continue
        name = str(faction.get("name") or "")
        if "".join(ch for ch in name.lower() if ch.isalnum()) == compact:
            return name
    raise YasbEncodeError(f"Unknown faction for YASB link: {raw_faction}.")


def encode_yasb_d(
    squad: Any,
    catalog: dict[str, Any] | None = None,
) -> str:
    """Encode a SquadDocument as YASB's v10 XWA 50P ``d`` payload."""
    if catalog is None:
        from .catalog import get_catalog

        catalog = get_catalog()
    normalized = normalize_squad(squad, catalog)
    pilots = normalized.get("pilots") or []
    if not pilots:
        raise YasbEncodeError("Add at least one pilot before opening this squad on YASB.")

    pilots_catalog = catalog.get("pilots") or {}
    upgrades_catalog = catalog.get("upgrades") or {}
    yasb_map = load_yasb_ids()

    serialized_ships: list[str] = []
    for pilot in pilots:
        pid = str(pilot.get("id") or "")
        pilot_card = pilots_catalog.get(pid)
        if not pilot_card:
            raise YasbEncodeError(f"YASB link is not available: unknown pilot {pid or '(empty)'}.")
        pilot_yasb_id = _card_yasb_id(pilot_card, yasb_map["pilots"], "pilot")

        if pilot_card.get("is_standard_loadout"):
            # YASB equips Standard Loadout fixed upgrades when the pilot loads.
            serialized_ships.append(f"{pilot_yasb_id}X")
            continue

        upgrade_ids: list[str] = []
        for _slot_key, uid in _flatten_pilot_upgrades(pilot.get("upgrades")):
            card = upgrades_catalog.get(uid)
            if not card:
                raise YasbEncodeError(f"YASB link is not available: unknown upgrade {uid}.")
            upgrade_yasb_id = _card_yasb_id(card, yasb_map["upgrades"], "upgrade")
            upgrade_ids.append(str(upgrade_yasb_id))
        serialized_ships.append(f"{pilot_yasb_id}X" + "W".join(upgrade_ids))

    points = int((catalog.get("rules") or {}).get("points_budget") or YASB_POINTS)
    return (
        f"v{YASB_SERIALIZATION_VERSION}Z{YASB_XWA_GAME_TYPE}Z{points}Z"
        + "Y".join(serialized_ships)
    )


def build_yasb_url(
    squad: Any,
    catalog: dict[str, Any] | None = None,
) -> str:
    """Return the full clickable YASB URL for an XWA Standard squad."""
    if catalog is None:
        from .catalog import get_catalog

        catalog = get_catalog()
    normalized = normalize_squad(squad, catalog)
    faction_name = _faction_display_name(str(normalized.get("faction") or ""), catalog)
    d_payload = encode_yasb_d(normalized, catalog)
    name = str(normalized.get("name") or "").strip() or YASB_UNNAMED_SQUAD
    obstacles = [
        str(obstacle)
        for obstacle in (normalized.get("obstacles") or [])
        if str(obstacle).strip()
    ]
    obs = ",".join(obstacles)
    return (
        f"{YASB_BASE_URL}?f={_encode_uri(faction_name)}"
        f"&d={_encode_uri(d_payload)}"
        f"&sn={_encode_uri_component(name)}"
        f"&obs={_encode_uri(obs)}"
    )
