"""XWA Standard (50P) legality and points engine.

Pure functions over the server catalog: no database, no manifest reads.
The frontend mirrors these rules for instant feedback, while this module is
the backend authority used by POST /api/build/validate and future suggestion
providers.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from functools import lru_cache
from dataclasses import dataclass
from typing import Any

from ..data_structures.factions import Faction
from .slots import canonical_slot, slot_lookup_key, slot_xws_key

FORMAT_ID = "standard_xwa"
POINTS_BUDGET = 50
MIN_POINTS = 46
MIN_SHIPS = 3
MAX_SHIPS = 8


@dataclass
class _PilotContext:
    pilot: dict[str, Any]
    other_cards: list[dict[str, Any]]


def _as_int(value: Any, default: int = 0) -> int:
    try:
        if isinstance(value, dict):
            value = value.get("value", default)
        return int(value if value is not None else default)
    except (TypeError, ValueError):
        return default


def _pilot_stat(pilot: dict[str, Any], key: str) -> int:
    stats = pilot.get("stats")
    if isinstance(stats, dict) and key in stats:
        return _as_int(stats.get(key), 0)
    return _as_int(pilot.get(key), 0)


@lru_cache(maxsize=4096)
def _norm_name_str(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().casefold())


def _norm_name(name: Any) -> str:
    return _norm_name_str(str(name or ""))


@lru_cache(maxsize=4096)
def _norm_text_str(value: str) -> str:
    return value.strip().casefold()


def _norm_text(value: Any) -> str:
    return _norm_text_str(str(value or ""))


def _normalize_faction(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    parsed = Faction.from_xws(raw)
    if parsed != Faction.UNKNOWN:
        return parsed.value
    return raw.lower().replace(" ", "").replace("-", "").replace("_", "")


def _issue(
    code: str,
    message: str,
    path: str = "",
    pilot_index: int | None = None,
    card_id: str | None = None,
    requirements: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "code": code,
        "message": message,
        "path": path,
        "pilot_index": pilot_index,
        "card_id": card_id,
        "requirements": list(requirements or []),
    }


def _upgrade_options(card: dict[str, Any]) -> list[list[str]]:
    raw_options = card.get("slot_options") or []
    options: list[list[str]] = []
    seen: set[tuple[str, ...]] = set()
    for option in raw_options:
        if not isinstance(option, (list, tuple)):
            continue
        normalized = [canonical_slot(s) for s in option if s]
        if not normalized:
            continue
        key = tuple(normalized)
        if key in seen:
            continue
        seen.add(key)
        options.append(normalized)
    if not options and card.get("slots"):
        normalized = [canonical_slot(s) for s in (card.get("slots") or []) if s]
        if normalized:
            options.append(normalized)
    return options


def _slot_grants(card: dict[str, Any]) -> list[tuple[str, int]]:
    grants: list[tuple[str, int]] = []
    seen: set[tuple[str, int]] = set()
    for grant in card.get("slot_grants") or []:
        if not isinstance(grant, dict):
            continue
        slot = canonical_slot(grant.get("slot") or grant.get("value"))
        amount = _as_int(grant.get("amount", 1), 1)
        if not slot:
            continue
        key = (slot, amount)
        if key not in seen:
            seen.add(key)
            grants.append(key)
    return grants


def _upgrade_types(card: dict[str, Any]) -> set[str]:
    values: set[str] = set()
    if card.get("type"):
        values.add(slot_lookup_key(card.get("type")))
    for side in card.get("sides") or []:
        if isinstance(side, dict) and side.get("type"):
            values.add(slot_lookup_key(side.get("type")))
        for slot in (side.get("slots") or []) if isinstance(side, dict) else []:
            values.add(slot_lookup_key(slot))
    for slot in card.get("slots") or []:
        values.add(slot_lookup_key(slot))
    for option in card.get("slot_options") or []:
        for slot in option or []:
            values.add(slot_lookup_key(slot))
    return {v for v in values if v}


def _parse_threshold(expr: Any) -> tuple[str, int] | None:
    text = str(expr or "").strip().upper()
    match = re.match(r"^\s*(\d+)\s+OR\s+(MORE|HIGHER|LESS|LOWER)\s*$", text)
    if not match:
        return None
    number = int(match.group(1))
    op = ">=" if match.group(2) in ("MORE", "HIGHER") else "<="
    return op, number


_ACTION_DISPLAY_NAMES = {
    "lock": "Target Lock",
    "barrel roll": "Barrel Roll",
    "rotate arc": "Rotate Arc",
    "slam": "SLAM",
}


def _check_action_restriction(required: dict[str, Any], pilot: dict[str, Any]) -> bool:
    req_type = _norm_text(required.get("type"))
    req_difficulty = _norm_text(required.get("difficulty"))
    if not req_type:
        return True
    for action in pilot.get("ship_actions") or []:
        if not isinstance(action, dict):
            continue
        if _norm_text(action.get("type")) != req_type:
            continue
        if req_difficulty and _norm_text(action.get("difficulty")) != req_difficulty:
            continue
        return True
    return False


def _restriction_object_matches(restriction: dict[str, Any], ctx: _PilotContext) -> bool:
    pilot = ctx.pilot

    if "factions" in restriction:
        allowed = {_normalize_faction(f) for f in restriction.get("factions") or []}
        if _normalize_faction(pilot.get("faction")) not in allowed:
            return False

    if "ships" in restriction:
        allowed = {_norm_text(s) for s in restriction.get("ships") or []}
        if _norm_text(pilot.get("ship")) not in allowed:
            return False

    if "sizes" in restriction:
        allowed = {_norm_text(s) for s in restriction.get("sizes") or []}
        if _norm_text(pilot.get("ship_size")) not in allowed:
            return False

    if "keywords" in restriction:
        pilot_keywords = {_norm_text(k) for k in pilot.get("keywords") or []}
        allowed = {_norm_text(k) for k in restriction.get("keywords") or []}
        if not (pilot_keywords & allowed):
            return False

    if "names" in restriction:
        pilot_name = _norm_name(pilot.get("name"))
        allowed = {_norm_name(n) for n in restriction.get("names") or []}
        if pilot_name not in allowed:
            return False

    if "shipAbility" in restriction:
        ability = pilot.get("ship_ability") or {}
        ability_name = _norm_text(ability.get("name") if isinstance(ability, dict) else ability)
        allowed = {_norm_text(a) for a in restriction.get("shipAbility") or []}
        if ability_name not in allowed:
            return False

    if "force_side" in restriction:
        force = pilot.get("force") or {}
        sides = {_norm_text(s) for s in (force.get("side") if isinstance(force, dict) else []) or []}
        allowed = {_norm_text(s) for s in restriction.get("force_side") or []}
        if not (sides & allowed):
            return False

    if "action" in restriction:
        required = restriction.get("action") or {}
        if isinstance(required, dict) and not _check_action_restriction(required, pilot):
            return False

    if "arcs" in restriction:
        arcs = {_norm_text(k) for k, v in (pilot.get("arcs") or {}).items() if _as_int(v) > 0}
        allowed = {_norm_text(a) for a in restriction.get("arcs") or []}
        if not (arcs & allowed):
            return False

    if "shields" in restriction:
        shields = _pilot_stat(pilot, "shields")
        for expr in restriction.get("shields") or []:
            parsed = _parse_threshold(expr)
            if parsed:
                op, number = parsed
                if not (shields >= number if op == ">=" else shields <= number):
                    return False

    if "initiative" in restriction:
        initiative = _as_int(pilot.get("initiative"), 0)
        for expr in restriction.get("initiative") or []:
            parsed = _parse_threshold(expr)
            if parsed:
                op, number = parsed
                if not (initiative >= number if op == ">=" else initiative <= number):
                    return False

    if "energy" in restriction:
        energy = _pilot_stat(pilot, "energy")
        for expr in restriction.get("energy") or []:
            parsed = _parse_threshold(expr)
            if parsed:
                op, number = parsed
                if not (energy >= number if op == ">=" else energy <= number):
                    return False

    if "equipped" in restriction:
        wanted = {slot_lookup_key(v) for v in restriction.get("equipped") or []}
        matched = False
        for card in ctx.other_cards:
            if _upgrade_types(card) & wanted:
                matched = True
                break
        if not matched:
            return False

    if "non-limited" in restriction and restriction.get("non-limited") is True:
        if _as_int(pilot.get("limited"), 0) > 0:
            return False

    # "standardized" and "solitary" are cross-squad rules handled separately.
    # Unknown/future restriction keys are treated as satisfied rather than
    # marking a legal build invalid; the catalog still exposes them verbatim.
    return True


def _upgrade_restrictions_match(card: dict[str, Any], ctx: _PilotContext) -> bool:
    for restriction in card.get("restrictions") or []:
        if isinstance(restriction, dict) and not _restriction_object_matches(restriction, ctx):
            return False
    return True


def _title_text(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    return text.replace("_", " ").replace("-", " ").strip()


def _faction_display(value: Any, faction_names: dict[str, str] | None = None) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    if faction_names:
        known = faction_names.get(raw) or faction_names.get(raw.lower())
        if known:
            return str(known)
    parsed = Faction.from_xws(raw)
    if parsed != Faction.UNKNOWN:
        return parsed.label
    return _title_text(raw)


def _ship_display(value: Any, ship_names: dict[str, str] | None = None) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    if ship_names:
        known = ship_names.get(raw) or ship_names.get(raw.lower())
        if known:
            return str(known)
    return _title_text(raw)


def _action_display(required: Any) -> str:
    if not isinstance(required, dict):
        return ""
    req_type = str(required.get("type") or "").strip()
    if not req_type:
        return ""
    display = _ACTION_DISPLAY_NAMES.get(req_type.casefold(), req_type)
    difficulty = str(required.get("difficulty") or "").strip()
    if difficulty:
        return f"Needs {display} action ({difficulty})"
    return f"Needs {display} action"


def _threshold_display(expr: Any) -> str:
    text = str(expr or "").strip()
    match = re.match(r"^\s*(\d+)\s+OR\s+(MORE|HIGHER|LESS|LOWER)\s*$", text.upper())
    if match:
        return f"{match.group(1)} or {match.group(2).lower()}"
    return text


def _restriction_readable_labels(
    restriction: dict[str, Any],
    *,
    ship_names: dict[str, str] | None = None,
    faction_names: dict[str, str] | None = None,
) -> list[str]:
    labels: list[str] = []
    for key, value in restriction.items():
        if key == "factions":
            names = [
                _faction_display(v, faction_names)
                for v in (value or [])
                if str(v or "").strip()
            ]
            names = [n for n in names if n]
            if names:
                labels.append(f"{' or '.join(names)} faction")
        elif key == "ships":
            names = [
                _ship_display(v, ship_names)
                for v in (value or [])
                if str(v or "").strip()
            ]
            names = [n for n in names if n]
            if names:
                labels.append(f"{' or '.join(names)} only")
        elif key == "sizes":
            values = [str(v).strip() for v in (value or []) if str(v or "").strip()]
            if values:
                labels.append(f"{'/'.join(values)} ship")
        elif key == "keywords":
            values = [str(v).strip() for v in (value or []) if str(v or "").strip()]
            if values:
                labels.append(f"{' or '.join(values)} keyword")
        elif key == "names":
            values = [str(v).strip() for v in (value or []) if str(v or "").strip()]
            if values:
                labels.append(f"{' or '.join(values)} pilot")
        elif key == "shipAbility":
            values = [str(v).strip() for v in (value or []) if str(v or "").strip()]
            if values:
                labels.append(f"Requires {' or '.join(values)} ship ability")
        elif key == "force_side":
            values = [str(v).strip() for v in (value or []) if str(v or "").strip()]
            if values:
                labels.append(f"Requires {' or '.join(v.title() for v in values)} side Force")
        elif key == "action":
            label = _action_display(value)
            if label:
                labels.append(label)
        elif key == "arcs":
            values = [str(v).strip() for v in (value or []) if str(v or "").strip()]
            if values:
                labels.append(f"Requires {' or '.join(values)}")
        elif key in ("shields", "initiative", "energy"):
            values = [_threshold_display(v) for v in (value or []) if str(v or "").strip()]
            values = [v for v in values if v]
            if values:
                prefix = key.capitalize()
                labels.append(f"{prefix} {' or '.join(values)}")
        elif key == "equipped":
            values = [str(v).strip() for v in (value or []) if str(v or "").strip()]
            if values:
                labels.append(f"Requires {' or '.join(values)} equipped")
        elif key == "solitary":
            if value is True:
                labels.append("Solitary")
        elif key == "standardized":
            if value is True:
                labels.append("Standardized")
        elif key == "non-limited":
            if value is True:
                labels.append("Non-limited ship")
        else:
            if isinstance(value, list):
                labels.append(f"{key}: {' or '.join(str(v) for v in value)}")
            elif isinstance(value, dict):
                details = ", ".join(f"{k}={v}" for k, v in value.items())
                labels.append(f"{key}: {details}" if details else key)
            elif value not in (None, False):
                labels.append(f"{key}: {value}")
    return labels


def upgrade_requirement_labels(
    card: dict[str, Any],
    *,
    ship_names: dict[str, str] | None = None,
    faction_names: dict[str, str] | None = None,
) -> list[str]:
    """Return human-readable requirement labels for an upgrade card."""
    labels: list[str] = []
    seen: set[str] = set()
    for restriction in card.get("restrictions") or []:
        if not isinstance(restriction, dict):
            continue
        for label in _restriction_readable_labels(
            restriction,
            ship_names=ship_names,
            faction_names=faction_names,
        ):
            if label and label not in seen:
                seen.add(label)
                labels.append(label)
    return labels


def upgrade_requirement_failures(
    card: dict[str, Any],
    ctx: _PilotContext,
    *,
    ship_names: dict[str, str] | None = None,
    faction_names: dict[str, str] | None = None,
) -> list[str]:
    """Return readable requirement labels for the restrictions this card fails."""
    failures: list[str] = []
    seen: set[str] = set()
    for restriction in card.get("restrictions") or []:
        if not isinstance(restriction, dict):
            continue
        if _restriction_object_matches(restriction, ctx):
            continue
        labels = _restriction_readable_labels(
            restriction,
            ship_names=ship_names,
            faction_names=faction_names,
        )
        if not labels:
            labels = [str(restriction)]
        for label in labels:
            if label and label not in seen:
                seen.add(label)
                failures.append(label)
    return failures


def _has_standardized_restriction(card: dict[str, Any]) -> bool:
    return any(
        isinstance(r, dict) and r.get("standardized") is True
        for r in (card.get("restrictions") or [])
    )


def _card_is_solitary(card: dict[str, Any]) -> bool:
    return any(
        isinstance(r, dict) and r.get("solitary") is True
        for r in (card.get("restrictions") or [])
    )


def _standardized_ship_abilities(card: dict[str, Any]) -> set[str] | None:
    values: set[str] = set()
    found = False
    for restriction in card.get("restrictions") or []:
        if isinstance(restriction, dict) and "shipAbility" in restriction:
            found = True
            for ability in restriction.get("shipAbility") or []:
                values.add(_norm_text(ability))
    return values if found else None


def _flatten_pilot_upgrades(raw_upgrades: Any) -> list[tuple[str, str]]:
    """Return ordered (slot_key, upgrade_id) pairs from XWS-like upgrades."""
    out: list[tuple[str, str]] = []
    if isinstance(raw_upgrades, dict):
        for slot, items in raw_upgrades.items():
            if isinstance(items, (list, tuple)):
                for item in items:
                    if isinstance(item, dict):
                        uid = item.get("xws") or item.get("id") or item.get("name")
                    else:
                        uid = item
                    if uid:
                        out.append((str(slot or ""), str(uid)))
            elif isinstance(items, dict):
                uid = items.get("xws") or items.get("id") or items.get("name")
                if uid:
                    out.append((str(slot or ""), str(uid)))
            elif items:
                out.append((str(slot or ""), str(items)))
    elif isinstance(raw_upgrades, (list, tuple)):
        for item in raw_upgrades:
            if isinstance(item, dict):
                uid = item.get("xws") or item.get("id") or item.get("name")
            else:
                uid = item
            if uid:
                out.append(("", str(uid)))
    return out


def _slot_options_fit(required: list[str], available: Counter) -> bool:
    need = Counter(required)
    return all(available[s] >= count for s, count in need.items())


def _allocate_slots(
    requirements: list[list[list[str]]],
    available: Counter,
) -> bool:
    """Backtracking allocation of multi-slot upgrades to available slots."""
    if not requirements:
        return True

    # Order most constrained first (fewest options, then most slots).
    ordered = sorted(
        requirements,
        key=lambda opts: (len(opts), -max((len(o) for o in opts), default=0)),
    )

    def backtrack(index: int, remaining: Counter) -> bool:
        if index >= len(ordered):
            return True
        for option in ordered[index]:
            need = Counter(option)
            if all(remaining[s] >= c for s, c in need.items()):
                for s, c in need.items():
                    remaining[s] -= c
                if backtrack(index + 1, remaining):
                    return True
                for s, c in need.items():
                    remaining[s] += c
        return False

    return backtrack(0, Counter(available))


def _pilot_wildcard_specs(pilot_card: dict[str, Any]) -> list[tuple[str, frozenset[str]]]:
    """Return synthetic wildcard slot specs from the pilot's ship ability.

    xwing-data2 omits the YASB pseudo-slots ``HardpointShip`` / ``VersatileShip``
    used by ships whose ability grants a single weapon upgrade slot.  Without
    these wildcards every historical list with a Torpedo/Cannon/Missile on such
    a pilot is falsely rejected.
    """
    ability = pilot_card.get("ship_ability")
    if isinstance(ability, dict):
        name = _norm_text(ability.get("name"))
        text = _norm_text(ability.get("text"))
    else:
        name = _norm_text(ability)
        text = ""
    specs: list[tuple[str, frozenset[str]]] = []
    if "weapon hardpoint" in name or "weapon hardpoint" in text:
        specs.append(("__wildcard_hardpoint__", frozenset({"Cannon", "Torpedo", "Missile"})))
    if "versatile frame" in name or "versatile frame" in text:
        specs.append(("__wildcard_versatile__", frozenset({"Torpedo", "Missile"})))
    return specs


def _pilot_available_slots(pilot_card: dict[str, Any]) -> tuple[Counter, list[tuple[str, frozenset[str]]]]:
    """Effective upgrade-bar capacities: printed slots + Force value + wildcards."""
    slots = [canonical_slot(s) for s in (pilot_card.get("slots") or []) if s]
    available: Counter = Counter(slots)
    force = pilot_card.get("force")
    force_value = _as_int(force.get("value") if isinstance(force, dict) else force, 0)
    if force_value > available.get("Force Power", 0):
        available["Force Power"] += force_value - available.get("Force Power", 0)
    wildcards = _pilot_wildcard_specs(pilot_card)
    for wildcard_name, _allowed in wildcards:
        available[wildcard_name] += 1
    return available, wildcards


def _expand_options_with_wildcards(
    options: list[list[str]],
    wildcards: list[tuple[str, frozenset[str]]],
) -> list[list[str]]:
    """Add wildcard-token alternatives for options that can use a wildcard slot."""
    if not wildcards:
        return options
    expanded: list[list[str]] = []
    seen: set[tuple[str, ...]] = set()

    def add(option: list[str]) -> None:
        key = tuple(sorted(option))
        if key not in seen:
            seen.add(key)
            expanded.append(option)

    for option in options:
        add(list(option))
        for wildcard_name, allowed in wildcards:
            for index, slot in enumerate(option):
                if canonical_slot(slot) in allowed:
                    replacement = list(option)
                    replacement[index] = wildcard_name
                    add(replacement)
    return expanded


def _validate_pilot_entry(
    index: int,
    raw_pilot: Any,
    pilots_catalog: dict[str, dict[str, Any]],
    upgrades_catalog: dict[str, dict[str, Any]],
    faction_valid: bool,
    squad_faction: str,
    squad_faction_raw: str,
    faction_names: dict[str, str],
    ship_names: dict[str, str],
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], int]:
    """Validate one pilot entry; return (pilot_result, errors, warnings, limit_entries, points)."""
    if isinstance(raw_pilot, str):
        raw_pilot = {"id": raw_pilot, "upgrades": {}}
    if not isinstance(raw_pilot, dict):
        raw_pilot = {}
    pilot_id = str(raw_pilot.get("id") or raw_pilot.get("xws") or raw_pilot.get("name") or "")
    requested_ship = str(raw_pilot.get("ship") or "")
    pilot_card = pilots_catalog.get(pilot_id)
    is_standard_loadout = bool(pilot_card and pilot_card.get("is_standard_loadout"))

    pilot_result: dict[str, Any] = {
        "index": index,
        "pilot_id": pilot_id,
        "name": (pilot_card or {}).get("name") or pilot_id,
        "ship": (pilot_card or {}).get("ship") or requested_ship,
        "faction": (pilot_card or {}).get("faction") or "",
        "points": 0,
        "loadout_cap": 0,
        "loadout_spent": 0,
        "loadout_remaining": 0,
        "slots": list((pilot_card or {}).get("slots") or []),
        "upgrades": [],
        "errors": [],
        "warnings": [],
    }
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    limit_entries: list[dict[str, Any]] = []

    def add_error(
        code: str,
        message: str,
        path: str = "",
        pilot_index: int | None = None,
        card_id: str | None = None,
        requirements: list[str] | None = None,
    ) -> None:
        issue = _issue(code, message, path, pilot_index, card_id, requirements)
        errors.append(issue)
        if pilot_index == index:
            pilot_result["errors"].append(issue)

    base_path = f"pilots[{index}]"

    if not pilot_card:
        add_error(
            "unknown_pilot",
            f"Unknown pilot: {pilot_id or '(empty)'}",
            f"{base_path}.id",
            index,
            pilot_id or None,
        )
        return pilot_result, errors, warnings, limit_entries, 0

    pilot_points = _as_int(pilot_card.get("cost"), 0)
    pilot_result["points"] = pilot_points
    pilot_result["loadout_cap"] = _as_int(pilot_card.get("loadout"), 0)

    if not pilot_card.get("standard", False):
        add_error(
            "not_standard",
            f"{pilot_card.get('name') or pilot_id} is not legal in Standard.",
            f"{base_path}.id",
            index,
            pilot_id,
        )

    if faction_valid:
        card_faction = _normalize_faction(pilot_card.get("faction"))
        if card_faction != squad_faction:
            add_error(
                "faction_mismatch",
                f"{pilot_card.get('name') or pilot_id} is {card_faction}, not {squad_faction}.",
                f"{base_path}.faction",
                index,
                pilot_id,
            )
    elif not squad_faction_raw:
        add_error("faction_required", "Select a faction for the squad.", "faction", index)

    if requested_ship and requested_ship != pilot_card.get("ship"):
        add_error(
            "ship_mismatch",
            f"{pilot_card.get('name') or pilot_id} flies {pilot_card.get('ship')}, not {requested_ship}.",
            f"{base_path}.ship",
            index,
            pilot_id,
        )

    limit_entries.append({
        "name_key": _norm_name(pilot_card.get("name") or pilot_id),
        "name": pilot_card.get("name") or pilot_id,
        "limited": _as_int(pilot_card.get("limited"), 0),
        "restricted": _as_int(pilot_card.get("restricted"), 0),
        "pilot_index": index,
        "card_id": pilot_id,
        "is_pilot": True,
        "card": pilot_card,
    })

    # Resolve selected upgrades. Standard Loadout pilots carry fixed upgrades
    # implicitly; canonical codecs strip matching fixed ids, but tolerate them
    # here as well.
    raw_pairs = _flatten_pilot_upgrades(raw_pilot.get("upgrades"))
    fixed_ids = list(pilot_card.get("standard_loadout") or []) if is_standard_loadout else []
    fixed_set = set(fixed_ids)
    upgrade_entries: list[tuple[str, str, dict[str, Any] | None, bool]] = []
    for slot_key, uid in raw_pairs:
        if is_standard_loadout and uid in fixed_set:
            continue
        upgrade_entries.append((slot_key, uid, upgrades_catalog.get(uid), False))

    fixed_cards: list[dict[str, Any]] = []
    for uid in fixed_ids:
        card = upgrades_catalog.get(uid)
        if not card:
            continue
        fixed_cards.append(card)
        pilot_result["upgrades"].append({
            "id": uid,
            "slot": _slot_for_upgrade(card),
            "name": card.get("name") or uid,
            "type": card.get("type") or "",
            "cost": 0,
            "fixed": True,
            "image": card.get("image") or "",
            "limited": _as_int(card.get("limited"), 0),
            "restricted": _as_int(card.get("restricted"), 0),
        })
        limit_entries.append({
            "name_key": _norm_name(card.get("name") or uid),
            "name": card.get("name") or uid,
            "limited": _as_int(card.get("limited"), 0),
            "restricted": _as_int(card.get("restricted"), 0),
            "pilot_index": index,
            "card_id": uid,
            "is_pilot": False,
            "card": card,
        })

    selected_cards: list[dict[str, Any]] = []
    selected_upgrade_ids: list[str] = []
    selected_cards_with_slot: list[tuple[dict[str, Any], str, str]] = []
    loadout_spent = 0

    for up_index, (slot_key, uid, card, _) in enumerate(upgrade_entries):
        up_path = f"{base_path}.upgrades[{up_index}]"
        if not card:
            add_error(
                "unknown_upgrade",
                f"Unknown upgrade: {uid}",
                up_path,
                index,
                uid,
            )
            continue
        if not card.get("standard", False):
            add_error(
                "not_standard",
                f"{card.get('name') or uid} is not legal in Standard.",
                up_path,
                index,
                uid,
            )
        if card.get("standard_loadout_only", False):
            add_error(
                "standard_loadout_only",
                f"{card.get('name') or uid} is only available as part of a Standard Loadout.",
                up_path,
                index,
                uid,
            )
        if is_standard_loadout:
            add_error(
                "standard_loadout",
                "Standard Loadout pilots cannot equip additional upgrades.",
                up_path,
                index,
                uid,
            )
            continue

        cost = _as_int(card.get("cost"), 0)
        loadout_spent += cost
        selected_cards.append(card)
        selected_upgrade_ids.append(uid)
        selected_cards_with_slot.append((card, uid, slot_key))
        pilot_result["upgrades"].append({
            "id": uid,
            "slot": slot_xws_key_for_upgrade(card, slot_key),
            "name": card.get("name") or uid,
            "type": card.get("type") or "",
            "cost": cost,
            "fixed": False,
            "image": card.get("image") or "",
            "limited": _as_int(card.get("limited"), 0),
            "restricted": _as_int(card.get("restricted"), 0),
        })
        limit_entries.append({
            "name_key": _norm_name(card.get("name") or uid),
            "name": card.get("name") or uid,
            "limited": _as_int(card.get("limited"), 0),
            "restricted": _as_int(card.get("restricted"), 0),
            "pilot_index": index,
            "card_id": uid,
            "is_pilot": False,
            "card": card,
        })

    # Per-ship duplicate upgrade name rule.
    name_counts: dict[str, int] = defaultdict(int)
    for card in fixed_cards + selected_cards:
        name_counts[_norm_name(card.get("name"))] += 1
    for name_key, count in name_counts.items():
        if count > 1:
            card_name = next(
                (c.get("name") or c.get("xws") for c in fixed_cards + selected_cards if _norm_name(c.get("name")) == name_key),
                name_key,
            )
            add_error(
                "duplicate_upgrade",
                f"A ship cannot equip more than one copy of {card_name}.",
                f"{base_path}.upgrades",
                index,
            )

    # Slot requirements + slot grants for non-standard-loadout pilots.
    if not is_standard_loadout:
        available, wildcards = _pilot_available_slots(pilot_card)
        for card in selected_cards:
            for grant_slot, amount in _slot_grants(card):
                available[grant_slot] += amount
        negative = [slot for slot, count in available.items() if count < 0]
        if negative:
            add_error(
                "slot_capacity",
                f"Upgrade slot grants leave negative slots on {pilot_card.get('name') or pilot_id}: {', '.join(sorted(negative))}.",
                f"{base_path}.upgrades",
                index,
            )
            for slot in negative:
                available[slot] = 0

        option_lists: list[list[list[str]]] = []
        any_individual_failure = False
        for card in selected_cards:
            base_options = _upgrade_options(card)
            if not base_options:
                continue
            options = _expand_options_with_wildcards(base_options, wildcards)
            option_lists.append(options)
            if not any(_slot_options_fit(opt, available) for opt in options):
                any_individual_failure = True
                required = min(base_options, key=len)
                required_label = " + ".join(required)
                add_error(
                    "slot_requirement",
                    f"{card.get('name') or card.get('xws')} requires {required_label} slot(s).",
                    f"{base_path}.upgrades",
                    index,
                    card.get("xws") or card.get("id"),
                )
        if option_lists and not any_individual_failure:
            if not _allocate_slots(option_lists, available):
                add_error(
                    "slot_allocation",
                    f"Equipped upgrades on {pilot_card.get('name') or pilot_id} require overlapping slots.",
                    f"{base_path}.upgrades",
                    index,
                )

        # Upgrade restrictions (faction/ship/size/keywords/action/etc.)
        for sel_index, (card, uid, _slot_key) in enumerate(selected_cards_with_slot):
            other_cards = fixed_cards + selected_cards[:sel_index] + selected_cards[sel_index + 1:]
            ctx = _PilotContext(pilot=pilot_card, other_cards=other_cards)
            if not _upgrade_restrictions_match(card, ctx):
                failures = upgrade_requirement_failures(
                    card,
                    ctx,
                    ship_names=ship_names,
                    faction_names=faction_names,
                )
                detail = ", ".join(failures)
                suffix = f" ({detail})" if detail else ""
                add_error(
                    "upgrade_restriction",
                    f"{card.get('name') or uid} cannot be equipped on {pilot_card.get('name') or pilot_id}{suffix}.",
                    f"{base_path}.upgrades[{sel_index}]",
                    index,
                    uid,
                    failures,
                )

    pilot_result["loadout_spent"] = loadout_spent
    pilot_result["loadout_remaining"] = pilot_result["loadout_cap"] - loadout_spent
    if not is_standard_loadout and loadout_spent > pilot_result["loadout_cap"]:
        add_error(
            "loadout_exceeded",
            (
                f"{pilot_card.get('name') or pilot_id} spends {loadout_spent} loadout "
                f"(cap {pilot_result['loadout_cap']})."
            ),
            f"{base_path}.loadout",
            index,
            pilot_id,
        )

    # Save standardized info for cross-pilot check below.
    pilot_result["_standardized_upgrade_ids"] = set(selected_upgrade_ids)
    pilot_result["_standardized_cards"] = [
        (uid, card)
        for card, uid, _slot_key in selected_cards_with_slot
        if _has_standardized_restriction(card)
    ]
    pilot_result["_is_standard_loadout"] = is_standard_loadout
    pilot_result["_pilot_card"] = pilot_card
    return pilot_result, errors, warnings, limit_entries, pilot_points


def _apply_limited_restricted_solitary(
    limit_entries: list[dict[str, Any]],
    add_error,
) -> None:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for entry in limit_entries:
        grouped[entry["name_key"]].append(entry)

    for _name_key, group in grouped.items():
        display_name = group[0]["name"]
        limited_caps = [e["limited"] for e in group if e["limited"] > 0]
        if limited_caps:
            cap = min(limited_caps)
            if len(group) > cap:
                excess = group[cap]
                add_error(
                    "limited",
                    f"Limited {cap}: {display_name} can be included at most {cap} time(s) in a squad ({len(group)} included).",
                    "squad",
                    excess.get("pilot_index"),
                    excess.get("card_id"),
                )
        restricted_caps = [e["restricted"] for e in group if e["restricted"] > 0]
        if restricted_caps:
            cap = min(restricted_caps)
            if len(group) > cap:
                excess = group[cap]
                add_error(
                    "restricted",
                    f"Restricted {cap}: {display_name} can be included at most {cap} time(s) in a squad ({len(group)} included).",
                    "squad",
                    excess.get("pilot_index"),
                    excess.get("card_id"),
                )

    solitary_by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for entry in limit_entries:
        if entry.get("is_pilot"):
            continue
        card = entry.get("card") or {}
        if _card_is_solitary(card):
            upgrade_type = slot_lookup_key(card.get("type") or (card.get("slots") or [""])[0])
            solitary_by_type[upgrade_type].append(entry)
    for upgrade_type, entries in solitary_by_type.items():
        if len(entries) > 1:
            excess = entries[1]
            label = entries[0]["card"].get("type") or upgrade_type
            add_error(
                "solitary",
                f"Solitary: a squad can include only one {label} upgrade with the Solitary restriction.",
                "squad",
                excess.get("pilot_index"),
                excess.get("card_id"),
            )


def validate_squad(squad: dict[str, Any], catalog: dict[str, Any]) -> dict[str, Any]:
    """Validate a SquadDocument against the catalog and compute current points."""
    rules = catalog.get("rules") or {}
    budget = _as_int(rules.get("points_budget"), POINTS_BUDGET)
    min_points = _as_int(rules.get("min_points"), MIN_POINTS)
    min_ships = _as_int(rules.get("min_ships"), MIN_SHIPS)
    max_ships = _as_int(rules.get("max_ships"), MAX_SHIPS)

    pilots_catalog: dict[str, dict[str, Any]] = catalog.get("pilots") or {}
    upgrades_catalog: dict[str, dict[str, Any]] = catalog.get("upgrades") or {}
    obstacles_catalog: dict[str, dict[str, Any]] = {
        str(entry.get("id")): entry
        for entry in (catalog.get("obstacles") or [])
        if isinstance(entry, dict) and entry.get("id")
    }

    raw_pilots = squad.get("pilots") or []
    if not isinstance(raw_pilots, list):
        raw_pilots = []

    squad_faction_raw = squad.get("faction") or ""
    squad_faction = _normalize_faction(squad_faction_raw)
    faction_valid = bool(squad_faction_raw) and Faction.from_xws(str(squad_faction_raw)) != Faction.UNKNOWN

    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    pilot_results: list[dict[str, Any]] = []
    limit_entries: list[dict[str, Any]] = []

    def add_error(
        code: str,
        message: str,
        path: str = "",
        pilot_index: int | None = None,
        card_id: str | None = None,
        requirements: list[str] | None = None,
    ) -> None:
        issue = _issue(code, message, path, pilot_index, card_id, requirements)
        errors.append(issue)
        if pilot_index is not None and 0 <= pilot_index < len(pilot_results):
            pilot_results[pilot_index]["errors"].append(issue)

    faction_names = {
        str(entry.get("xws")): str(entry.get("name") or entry.get("xws") or "")
        for entry in (catalog.get("factions") or [])
        if isinstance(entry, dict) and entry.get("xws")
    }
    ship_names = {
        str(key): str(value.get("name") or key)
        for key, value in (catalog.get("ships") or {}).items()
        if isinstance(value, dict)
    }

    total_points = 0

    for index, raw_pilot in enumerate(raw_pilots):
        pilot_result, pilot_errors, pilot_warnings, pilot_limit_entries, pilot_points = _validate_pilot_entry(
            index,
            raw_pilot,
            pilots_catalog,
            upgrades_catalog,
            faction_valid,
            squad_faction,
            squad_faction_raw,
            faction_names,
            ship_names,
        )
        pilot_results.append(pilot_result)
        errors.extend(pilot_errors)
        warnings.extend(pilot_warnings)
        limit_entries.extend(pilot_limit_entries)
        total_points += pilot_points

    ship_count = len(raw_pilots)

    # Standard obstacle selection: exactly three unique obstacles from the
    # official non-Epic pool.
    required_obstacles = _as_int(rules.get("obstacles_required"), 3)
    raw_obstacles = squad.get("obstacles") or []
    if not isinstance(raw_obstacles, list):
        raw_obstacles = []
    obstacle_ids: list[str] = []
    for raw_obstacle in raw_obstacles:
        if isinstance(raw_obstacle, dict):
            raw_obstacle = raw_obstacle.get("id") or raw_obstacle.get("xws") or raw_obstacle.get("name") or ""
        obstacle_ids.append(str(raw_obstacle).strip())
    if len(obstacle_ids) != required_obstacles:
        add_error(
            "obstacles_count",
            f"Select exactly {required_obstacles} unique obstacles for Standard play ({len(obstacle_ids)} selected).",
            "obstacles",
        )
    seen_obstacles: set[str] = set()
    for obstacle_index, obstacle_id in enumerate(obstacle_ids):
        obstacle_path = f"obstacles[{obstacle_index}]"
        if not obstacle_id:
            add_error(
                "unknown_obstacle",
                "Obstacle selection contains an empty id.",
                obstacle_path,
            )
            continue
        obstacle_card = obstacles_catalog.get(obstacle_id)
        if not obstacle_card:
            add_error(
                "unknown_obstacle",
                f"Unknown obstacle: {obstacle_id}",
                obstacle_path,
                card_id=obstacle_id,
            )
            continue
        if not obstacle_card.get("standard", True):
            add_error(
                "obstacle_not_standard",
                f"{obstacle_card.get('name') or obstacle_id} is not legal in Standard.",
                obstacle_path,
                card_id=obstacle_id,
            )
        key = obstacle_id.casefold()
        if key in seen_obstacles:
            add_error(
                "duplicate_obstacle",
                f"A player may not select two of the same obstacle: {obstacle_card.get('name') or obstacle_id}.",
                obstacle_path,
                card_id=obstacle_id,
            )
        else:
            seen_obstacles.add(key)

    # Squad-level faction presence (only when there is something to validate).
    if raw_pilots and not faction_valid:
        if squad_faction_raw:
            add_error(
                "faction_invalid",
                f"Unknown faction: {squad_faction_raw}",
                "faction",
            )
        # Missing faction already reported per pilot above.

    _apply_limited_restricted_solitary(limit_entries, add_error)

    # Standardized: if a non-standard-loadout ship equips a standardized
    # upgrade, every other ship of the same type with the referenced ship
    # ability must equip a copy too (standard loadouts ignore this rule).
    for i, p_res in enumerate(pilot_results):
        pilot_card = p_res.get("_pilot_card")
        if not pilot_card or p_res.get("_is_standard_loadout"):
            continue
        for uid, std_card in p_res.get("_standardized_cards") or []:
            required_abilities = _standardized_ship_abilities(std_card)
            for j, other in enumerate(pilot_results):
                if i == j:
                    continue
                other_card = other.get("_pilot_card")
                if not other_card or other.get("_is_standard_loadout"):
                    continue
                if other_card.get("ship") != pilot_card.get("ship"):
                    continue
                if required_abilities is not None:
                    other_ability = (other_card.get("ship_ability") or {})
                    other_ability_name = _norm_text(
                        other_ability.get("name") if isinstance(other_ability, dict) else other_ability
                    )
                    if other_ability_name not in required_abilities:
                        continue
                if uid not in (other.get("_standardized_upgrade_ids") or set()):
                    add_error(
                        "standardized",
                        (
                            f"Standardized: {other_card.get('name')} ({other_card.get('ship')}) "
                            f"must also equip {std_card.get('name') or uid}."
                        ),
                        f"pilots[{j}].upgrades",
                        j,
                        uid,
                    )

    # Squad budget and Standard 50P ship-count / minimum-point rules.
    if ship_count > max_ships:
        add_error(
            "max_ships",
            f"Squads can include at most {max_ships} ships ({ship_count} included).",
            "squad",
        )
    if ship_count < min_ships:
        add_error(
            "min_ships",
            f"Squads must include at least {min_ships} ships ({ship_count} included).",
            "squad",
        )
    if total_points > budget:
        add_error(
            "over_budget",
            f"Squad is {total_points} points; the maximum is {budget}.",
            "squad",
        )
    if total_points < min_points:
        add_error(
            "min_points",
            f"Squad is {total_points} points; Standard squads must be worth at least {min_points} points.",
            "squad",
        )

    # Strip internal helper keys before returning.
    for p_res in pilot_results:
        for key in list(p_res.keys()):
            if key.startswith("_"):
                p_res.pop(key, None)

    return {
        "legal": len(errors) == 0,
        "format": FORMAT_ID,
        "points": total_points,
        "budget": budget,
        "min_points": min_points,
        "remaining_points": budget - total_points,
        "ship_count": ship_count,
        "min_ships": min_ships,
        "max_ships": max_ships,
        "pilots": pilot_results,
        "errors": errors,
        "warnings": warnings,
    }


def validate_pilot_loadout(
    pilot: str | dict[str, Any],
    upgrades: Any,
    catalog: dict[str, Any],
    *,
    faction: str | None = None,
) -> dict[str, Any]:
    """Validate a single pilot's upgrades against current catalog rules.

    Skips squad-level rules (ship count, points total, obstacles, cross-ship
    standardized/limited checks) so suggestion engines can validate a loadout
    fragment in isolation.  Callers that have a surrounding squad should still
    validate the merged full squad with ``validate_squad``.
    """
    pilots_catalog: dict[str, dict[str, Any]] = catalog.get("pilots") or {}
    upgrades_catalog: dict[str, dict[str, Any]] = catalog.get("upgrades") or {}
    if isinstance(pilot, dict):
        pilot_card = pilot
        pilot_id = str(pilot.get("id") or pilot.get("xws") or "")
    else:
        pilot_id = str(pilot or "")
        pilot_card = pilots_catalog.get(pilot_id)

    squad_faction_raw = str(faction or (pilot_card or {}).get("faction") or "")
    squad_faction = _normalize_faction(squad_faction_raw)
    faction_valid = bool(squad_faction_raw) and Faction.from_xws(squad_faction_raw) != Faction.UNKNOWN
    faction_names = {
        str(entry.get("xws")): str(entry.get("name") or entry.get("xws") or "")
        for entry in (catalog.get("factions") or [])
        if isinstance(entry, dict) and entry.get("xws")
    }
    ship_names = {
        str(key): str(value.get("name") or key)
        for key, value in (catalog.get("ships") or {}).items()
        if isinstance(value, dict)
    }
    raw_pilot = {
        "id": pilot_id,
        "ship": (pilot_card or {}).get("ship") or "",
        "upgrades": upgrades,
    }
    pilot_result, errors, warnings, limit_entries, pilot_points = _validate_pilot_entry(
        0,
        raw_pilot,
        pilots_catalog,
        upgrades_catalog,
        faction_valid,
        squad_faction,
        squad_faction_raw,
        faction_names,
        ship_names,
    )
    _apply_limited_restricted_solitary(limit_entries, lambda *args, **kwargs: errors.append(_issue(*args, **kwargs)))
    for key in list(pilot_result.keys()):
        if key.startswith("_"):
            pilot_result.pop(key, None)
    return {
        "legal": len(errors) == 0,
        "pilot_id": pilot_id,
        "points": pilot_points,
        "loadout_cap": pilot_result["loadout_cap"],
        "loadout_spent": pilot_result["loadout_spent"],
        "loadout_remaining": pilot_result["loadout_remaining"],
        "slots": pilot_result["slots"],
        "upgrades": pilot_result["upgrades"],
        "errors": errors,
        "warnings": warnings,
    }

def _slot_for_upgrade(card: dict[str, Any]) -> str:
    options = _upgrade_options(card)
    if options:
        primary = options[0]
        if primary:
            return slot_xws_key(primary[0])
    return slot_xws_key(card.get("slot_category")) if card.get("slot_category") else "unknown"


def slot_xws_key_for_upgrade(card: dict[str, Any], fallback_key: str = "") -> str:
    """Return the canonical XWS key used when displaying/exporting a card."""
    options = _upgrade_options(card)
    if options and options[0]:
        return slot_xws_key(options[0][0])
    if fallback_key:
        return slot_xws_key(fallback_key)
    if card.get("type"):
        return slot_xws_key(card.get("type"))
    return _slot_for_upgrade(card)
