"""Server-authoritative Standard (XWA 50P) catalog for the squad builder.

Built from the vendored xwing-data2 dataset (same source used by the rest of
the backend) and served with a manifest hash + points date so clients and
later suggestion providers can detect point/card changes.
"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from typing import Any

from ..data_structures.data_source import DataSource
from ..points_history import load_points_history
from ..utils.xwing_data.core import load_factions
from ..utils.xwing_data.pilots import load_all_pilots
from ..utils.xwing_data.ships import load_all_ships
from ..utils.xwing_data.upgrades import load_all_upgrades
from .obstacles import default_standard_obstacles, standard_obstacle_catalog
from .schemas import (
    BUILD_FORMAT_STANDARD_XWA,
    BuildCatalogResponse,
    BuildFormatInfo,
    BuildRules,
    CatalogFaction,
    CatalogObstacle,
    CatalogPilot,
    CatalogShip,
    CatalogUpgrade,
    CatalogUpgradeSide,
)
from .rules import upgrade_requirement_labels
from .slots import canonical_slot
from .yasb_ids import load_yasb_ids


def _int_or_zero(value: Any) -> int:
    try:
        if isinstance(value, dict):
            value = value.get("value", 0)
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _canonical_side_slots(side: dict[str, Any]) -> list[str]:
    return [canonical_slot(s) for s in (side.get("slots") or []) if s]


def _unique_slot_options(sides: list[dict[str, Any]]) -> list[list[str]]:
    options: list[list[str]] = []
    seen: set[tuple[str, ...]] = set()
    for side in sides:
        slots = _canonical_side_slots(side)
        key = tuple(slots)
        if not slots or key in seen:
            continue
        seen.add(key)
        options.append(slots)
    return options


def _slot_grants(sides: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grants: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for side in sides:
        for grant in side.get("grants") or []:
            if not isinstance(grant, dict) or grant.get("type") != "slot":
                continue
            slot = canonical_slot(str(grant.get("value", "")))
            amount = _int_or_zero(grant.get("amount", 1))
            if not slot:
                continue
            key = (slot, amount)
            if key in seen:
                continue
            seen.add(key)
            grants.append({"slot": slot, "amount": amount})
    return grants


def _points_metadata() -> tuple[str, str]:
    history = load_points_history("xwa") or {}
    latest_date = str(history.get("latest_date") or "")
    version = ""
    for update in history.get("updates") or []:
        if isinstance(update, dict) and str(update.get("date") or "") == latest_date:
            version = str(update.get("version") or "")
            break
    if not version and history.get("updates"):
        first = history["updates"][0]
        if isinstance(first, dict):
            version = str(first.get("version") or "")
    return latest_date, version


def _build_catalog() -> dict[str, Any]:
    ds = DataSource.XWA
    raw_pilots = load_all_pilots(ds)
    raw_upgrades = load_all_upgrades(ds)
    raw_ships = load_all_ships(ds)
    raw_factions = load_factions()

    yasb_ids = load_yasb_ids()
    yasb_pilot_ids = yasb_ids["pilots"]
    yasb_upgrade_ids = yasb_ids["upgrades"]
    faction_names = {
        str(xws): str((info or {}).get("name") or xws)
        for xws, info in raw_factions.items()
        if xws
    }
    ship_names = {
        str(xws): str((ship or {}).get("name") or xws)
        for xws, ship in raw_ships.items()
        if xws
    }

    standard_pilots: dict[str, dict[str, Any]] = {}
    used_ships: dict[str, set[str]] = {}

    for pid, p in raw_pilots.items():
        if not p.get("standard"):
            continue
        ship_xws = p.get("ship_xws") or ""
        faction = p.get("faction") or ""
        slots = [canonical_slot(s) for s in (p.get("slots_canonical") or p.get("slots") or []) if s]
        fixed = p.get("standard_loadout")
        is_standard_loadout = fixed is not None
        pilot = CatalogPilot(
            id=pid,
            xws=pid,
            name=p.get("name") or pid,
            caption=p.get("caption") or "",
            ship=ship_xws,
            ship_name=p.get("ship") or "",
            ship_size=p.get("size") or "Small",
            ship_icon=p.get("ship_icon") or "",
            faction=faction,
            initiative=int(p.get("initiative") or 0),
            limited=int(p.get("limited") or 0),
            restricted=int(p.get("restricted") or 0),
            cost=_int_or_zero(p.get("cost")),
            loadout=_int_or_zero(p.get("loadout")),
            slots=slots,
            keywords=[str(k) for k in (p.get("keywords") or []) if k],
            charges=p.get("charges") if isinstance(p.get("charges"), dict) else None,
            force=p.get("force") if isinstance(p.get("force"), dict) else None,
            ability=p.get("ability") or "",
            text=p.get("text") or "",
            ship_ability=p.get("ship_ability") if isinstance(p.get("ship_ability"), dict) else None,
            ship_actions=[
                a for a in (p.get("ship_actions") or []) if isinstance(a, dict)
            ],
            arcs={str(k): _int_or_zero(v) for k, v in (p.get("ship_arcs") or {}).items()},
            stats={
                key: _int_or_zero(p.get(key))
                for key in ("hull", "shields", "agility", "attack")
                if p.get(key) is not None
            },
            image=p.get("image") or "",
            artwork=p.get("artwork") or "",
            standard=bool(p.get("standard", False)),
            extended=bool(p.get("extended", False)),
            standard_loadout=list(fixed) if isinstance(fixed, list) else None,
            is_standard_loadout=is_standard_loadout,
            yasb_id=yasb_pilot_ids.get(pid),
        )
        standard_pilots[pid] = pilot.model_dump()
        if ship_xws:
            used_ships.setdefault(ship_xws, set()).add(faction)

    # Upgrade ids referenced by standard-loadout pilots are needed even if the
    # card itself is marked standardLoadoutOnly (or otherwise not selectable).
    fixed_upgrade_ids: set[str] = set()
    for p in standard_pilots.values():
        for uid in p.get("standard_loadout") or []:
            fixed_upgrade_ids.add(str(uid))

    standard_upgrades: dict[str, dict[str, Any]] = {}
    for uid, u in raw_upgrades.items():
        if not u.get("standard") and uid not in fixed_upgrade_ids:
            continue
        sides_raw = [s for s in (u.get("sides") or []) if isinstance(s, dict)]
        sides: list[dict[str, Any]] = []
        for side in sides_raw:
            sides.append({
                "title": side.get("title") or u.get("name") or uid,
                "type": side.get("type") or "",
                "ability": side.get("ability") or "",
                "slots": _canonical_side_slots(side),
                "image": side.get("image") or "",
                "artwork": side.get("artwork") or "",
                "grants": [g for g in (side.get("grants") or []) if isinstance(g, dict)],
            })
        slot_options = _unique_slot_options(sides_raw)
        primary_slots = slot_options[0] if slot_options else []
        upgrade_type = (sides_raw[0].get("type") if sides_raw else "") or (
            (u.get("slot_category") or "").replace("-", " ").title()
        )
        upgrade = CatalogUpgrade(
            id=uid,
            xws=uid,
            name=u.get("name") or uid,
            limited=int(u.get("limited") or 0),
            restricted=int(u.get("restricted") or 0),
            cost=_int_or_zero(u.get("cost")),
            type=upgrade_type,
            slot_category=u.get("slot_category") or "",
            slots=primary_slots,
            slot_options=slot_options,
            slot_grants=_slot_grants(sides_raw),
            restrictions=[r for r in (u.get("restrictions") or []) if isinstance(r, dict)],
            requirements=upgrade_requirement_labels(
                u,
                ship_names=ship_names,
                faction_names=faction_names,
            ),
            sides=[CatalogUpgradeSide(**s).model_dump() for s in sides],
            standard=bool(u.get("standard", False)),
            extended=bool(u.get("extended", False)),
            standard_loadout_only=bool(u.get("standard_loadout_only", False)),
            image=u.get("image") or "",
            artwork=u.get("artwork") or "",
            yasb_id=yasb_upgrade_ids.get(uid),
        )
        standard_upgrades[uid] = upgrade.model_dump()

    ships: dict[str, dict[str, Any]] = {}
    for ship_xws, factions in used_ships.items():
        ship = raw_ships.get(ship_xws) or {}
        if not ship:
            # A pilot can exist without a chassis entry only in malformed data;
            # still expose a minimal ship row so cards remain usable.
            ship = {"name": ship_xws, "xws": ship_xws, "size": "Small", "icon": "", "stats": [], "actions": []}
        ships[ship_xws] = CatalogShip(
            xws=ship_xws,
            name=ship.get("name") or ship_xws,
            size=ship.get("size") or "Small",
            icon=ship.get("icon") or "",
            stats=[s for s in (ship.get("stats") or []) if isinstance(s, dict)],
            actions=[a for a in (ship.get("actions") or []) if isinstance(a, dict)],
            factions=sorted(f for f in factions if f),
            has_standard_pilots=True,
        ).model_dump()

    factions: list[dict[str, Any]] = []
    pilot_factions = {p.get("faction") for p in standard_pilots.values() if p.get("faction")}
    for f_xws, f_info in raw_factions.items():
        if f_xws not in pilot_factions:
            continue
        factions.append(CatalogFaction(
            xws=f_xws,
            name=(f_info or {}).get("name") or f_xws,
            icon=(f_info or {}).get("icon") or "",
        ).model_dump())
    # Include a fallback entry if a standard pilot references a faction that
    # is missing from factions.json.
    listed = {f["xws"] for f in factions}
    for f_xws in sorted(pilot_factions - listed):
        factions.append(CatalogFaction(xws=f_xws, name=f_xws).model_dump())

    obstacles = [
        CatalogObstacle(**entry).model_dump()
        for entry in standard_obstacle_catalog()
    ]

    points_date, points_version = _points_metadata()
    rules = BuildRules()
    format_info = BuildFormatInfo()

    payload: dict[str, Any] = {
        "schema_version": "m3tacron.build.catalog.v1",
        "format": BUILD_FORMAT_STANDARD_XWA,
        "game": "xwa",
        "ruleset": "standard",
        "points_system": rules.points_system,
        "version": points_version,
        "points_date": points_date,
        "rules": rules.model_dump(),
        "factions": factions,
        "ships": ships,
        "pilots": standard_pilots,
        "upgrades": standard_upgrades,
        "obstacles": obstacles,
        "default_obstacles": default_standard_obstacles(),
    }
    digest = hashlib.sha256(
        json.dumps(
            {
                **payload,
                "format_info": format_info.model_dump(),
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()
    payload["manifest_hash"] = digest
    return payload


@lru_cache(maxsize=1)
def get_catalog_cached() -> dict[str, Any]:
    return _build_catalog()


def get_catalog() -> dict[str, Any]:
    """Return the cached Standard catalog dictionary."""
    return get_catalog_cached()


def get_catalog_response() -> BuildCatalogResponse:
    return BuildCatalogResponse(**get_catalog())


def clear_catalog_cache() -> None:
    get_catalog_cached.cache_clear()
