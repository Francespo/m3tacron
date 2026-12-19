"""Squad document codec: tolerant XWS import, plain XWS export, share links."""
from __future__ import annotations

import base64
import json
import re
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from ..data_structures.data_source import DataSource
from ..data_structures.factions import Faction
from ..utils.xwing_data.pilots import PACK_SUFFIXES
from ..utils.xwing_data.upgrades import canonical_upgrade_xws
from .catalog import get_catalog
from .rules import _as_int, _flatten_pilot_upgrades, _upgrade_options
from .schemas import BUILD_FORMAT_STANDARD_XWA, SQUAD_SCHEMA
from .slots import canonical_slot, slot_xws_key


class SquadCodecError(ValueError):
    """Raised when a share link, token, or squad document cannot be decoded."""


def _normalize_faction(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    parsed = Faction.from_xws(raw)
    if parsed != Faction.UNKNOWN:
        return parsed.value
    return raw.lower().replace(" ", "").replace("-", "").replace("_", "")


def _strip_pack_suffix(value: str) -> str:
    for suffix in PACK_SUFFIXES:
        if value.endswith(suffix):
            return value[: -len(suffix)]
    return value


def _resolve_pilot_id(raw_id: str, catalog: dict[str, Any]) -> str:
    pilots = catalog.get("pilots") or {}
    if raw_id in pilots:
        return raw_id
    lowered = raw_id.lower()
    if lowered in pilots:
        return lowered
    clean = _strip_pack_suffix(lowered)
    if clean in pilots:
        return clean
    return raw_id


def _resolve_ship(raw_ship: str, pilot_card: dict[str, Any] | None, catalog: dict[str, Any]) -> str:
    ships = catalog.get("ships") or {}
    if raw_ship:
        candidate = raw_ship.strip().lower()
        if candidate in ships:
            return candidate
        clean = _strip_pack_suffix(candidate)
        if clean in ships:
            return clean
    if pilot_card and pilot_card.get("ship"):
        return str(pilot_card.get("ship"))
    return raw_ship.strip().lower() if raw_ship else ""


def _resolve_upgrade_id(raw_id: str, catalog: dict[str, Any]) -> str:
    upgrades = catalog.get("upgrades") or {}
    candidate = raw_id.strip()
    if candidate in upgrades:
        return candidate
    lowered = candidate.lower()
    if lowered in upgrades:
        return lowered
    clean = _strip_pack_suffix(lowered)
    if clean in upgrades:
        return clean
    canonical = canonical_upgrade_xws(clean, DataSource.XWA)
    if canonical in upgrades:
        return canonical
    canonical_raw = canonical_upgrade_xws(candidate, DataSource.XWA)
    if canonical_raw in upgrades:
        return canonical_raw
    # Preserve the canonical alias spelling even when unknown so validation
    # reports a useful unknown-upgrade error instead of silently dropping it.
    return canonical_raw


def _upgrade_id_from_item(item: Any) -> str:
    if isinstance(item, dict):
        for key in ("xws", "id", "name"):
            if item.get(key):
                return str(item[key])
        return ""
    if item is None:
        return ""
    return str(item)


def _fallback_slot_key(card: dict[str, Any] | None, raw_slot: str = "") -> str:
    if card:
        options = _upgrade_options(card)
        if options and options[0]:
            return slot_xws_key(options[0][0])
        if card.get("type"):
            return slot_xws_key(card.get("type"))
    if raw_slot:
        return slot_xws_key(raw_slot)
    return "unknown"


def _normalize_upgrades_for_pilot(
    raw_upgrades: Any,
    pilot_card: dict[str, Any] | None,
    catalog: dict[str, Any],
) -> dict[str, list[str]]:
    upgrades_catalog = catalog.get("upgrades") or {}
    fixed_set: set[str] = set()
    if pilot_card and pilot_card.get("is_standard_loadout"):
        fixed_set = {str(x) for x in (pilot_card.get("standard_loadout") or [])}

    raw_pairs = _flatten_pilot_upgrades(raw_upgrades)
    grouped: dict[str, list[str]] = {}
    for raw_slot, raw_uid in raw_pairs:
        uid = _resolve_upgrade_id(str(raw_uid), catalog)
        if uid in fixed_set:
            # Fixed Standard Loadout upgrades are implicit in the pilot card.
            continue
        card = upgrades_catalog.get(uid)
        original_key = slot_xws_key(raw_slot) if raw_slot else ""
        slot_key = ""
        if original_key and original_key != "unknown":
            if card:
                option_slots = {
                    canonical_slot(s)
                    for option in _upgrade_options(card)
                    for s in option
                }
                card_types = {canonical_slot(card.get("type"))}
                if canonical_slot(raw_slot) in option_slots | card_types:
                    slot_key = original_key
            else:
                slot_key = original_key
        if not slot_key:
            slot_key = _fallback_slot_key(card, raw_slot)
        grouped.setdefault(slot_key, []).append(uid)
    return grouped


def _normalize_obstacles(raw: Any, catalog: dict[str, Any]) -> list[str]:
    """Normalize XWS obstacle ids/objects against the Standard obstacle catalog."""
    if raw is None:
        return []
    items: list[Any]
    if isinstance(raw, str):
        items = [part for part in raw.split(",")]
    elif isinstance(raw, (list, tuple)):
        items = list(raw)
    else:
        return []
    lookup: dict[str, str] = {}
    for entry in catalog.get("obstacles") or []:
        if not isinstance(entry, dict):
            continue
        oid = str(entry.get("id") or "").strip()
        if not oid:
            continue
        lookup[oid] = oid
        lookup[oid.lower()] = oid
        name = str(entry.get("name") or "").strip()
        if name:
            lookup[name.casefold()] = oid
    resolved: list[str] = []
    for item in items:
        if isinstance(item, dict):
            item = item.get("xws") or item.get("id") or item.get("name") or ""
        value = str(item or "").strip()
        if not value:
            continue
        resolved.append(lookup.get(value) or lookup.get(value.lower()) or lookup.get(value.casefold()) or value)
    return resolved


def normalize_squad(raw: Any, catalog: dict[str, Any] | None = None) -> dict[str, Any]:
    """Normalize any XWS-like squad payload into m3tacron.squad.v1."""
    if hasattr(raw, "model_dump"):
        raw = raw.model_dump()
    if not isinstance(raw, dict):
        raise SquadCodecError("Squad document must be a JSON object.")
    if catalog is None:
        catalog = get_catalog()

    pilots_catalog = catalog.get("pilots") or {}
    raw_pilots = raw.get("pilots") or []
    if not isinstance(raw_pilots, list):
        raw_pilots = []

    pilots: list[dict[str, Any]] = []
    for raw_pilot in raw_pilots:
        if isinstance(raw_pilot, str):
            raw_pilot = {"id": raw_pilot, "upgrades": {}}
        if not isinstance(raw_pilot, dict):
            continue
        raw_id = str(
            raw_pilot.get("id")
            or raw_pilot.get("xws")
            or raw_pilot.get("name")
            or ""
        )
        pilot_id = _resolve_pilot_id(raw_id, catalog)
        pilot_card = pilots_catalog.get(pilot_id)
        ship = _resolve_ship(str(raw_pilot.get("ship") or ""), pilot_card, catalog)
        upgrades = _normalize_upgrades_for_pilot(
            raw_pilot.get("upgrades"), pilot_card, catalog
        )
        pilots.append({
            "id": pilot_id,
            "ship": ship,
            "upgrades": upgrades,
        })

    faction = _normalize_faction(raw.get("faction"))
    if not faction and pilots:
        first_card = pilots_catalog.get(pilots[0]["id"])
        if first_card:
            faction = str(first_card.get("faction") or "")

    vendor_raw = raw.get("vendor")
    vendor: dict[str, Any] = dict(vendor_raw) if isinstance(vendor_raw, dict) else {}
    m3_meta = vendor.get("m3tacron")
    if not isinstance(m3_meta, dict):
        vendor["m3tacron"] = {"version": 1}
    else:
        m3_meta = dict(m3_meta)
        m3_meta.setdefault("version", 1)
        vendor["m3tacron"] = m3_meta

    name = raw.get("name")
    if name is None:
        name = raw.get("sn") or raw.get("squad_name") or ""

    return {
        "schema": SQUAD_SCHEMA,
        "format": BUILD_FORMAT_STANDARD_XWA,
        "faction": faction,
        "name": str(name or ""),
        "pilots": pilots,
        "obstacles": _normalize_obstacles(raw.get("obstacles"), catalog),
        "vendor": vendor,
    }


def to_xws(
    squad: Any,
    catalog: dict[str, Any] | None = None,
    include_fixed_upgrades: bool = True,
) -> dict[str, Any]:
    """Export a plain XWS 2.x document (card identities, no point totals)."""
    if catalog is None:
        catalog = get_catalog()
    normalized = normalize_squad(squad, catalog)
    pilots_catalog = catalog.get("pilots") or {}
    upgrades_catalog = catalog.get("upgrades") or {}

    xws_pilots: list[dict[str, Any]] = []
    for pilot in normalized["pilots"]:
        pid = pilot["id"]
        pilot_card = pilots_catalog.get(pid) or {}
        upgrades_out: dict[str, list[str]] = {
            slot: list(items) for slot, items in (pilot.get("upgrades") or {}).items()
        }
        if include_fixed_upgrades and pilot_card.get("is_standard_loadout"):
            for uid in pilot_card.get("standard_loadout") or []:
                card = upgrades_catalog.get(uid)
                slot_key = _fallback_slot_key(card)
                bucket = upgrades_out.setdefault(slot_key, [])
                if uid not in bucket:
                    bucket.append(uid)
        xws_pilots.append({
            "id": pid,
            "ship": pilot.get("ship") or pilot_card.get("ship") or "",
            "upgrades": upgrades_out,
        })

    vendor = dict(normalized.get("vendor") or {})
    m3_meta = dict(vendor.get("m3tacron") or {})
    m3_meta.update({"version": 1, "schema": SQUAD_SCHEMA, "format": BUILD_FORMAT_STANDARD_XWA})
    vendor["m3tacron"] = m3_meta

    xws: dict[str, Any] = {
        "name": normalized.get("name") or "",
        "faction": normalized.get("faction") or "",
        "pilots": xws_pilots,
    }
    if normalized.get("obstacles"):
        xws["obstacles"] = list(normalized.get("obstacles") or [])
    xws["vendor"] = vendor
    return xws


def encode_share_d(squad: Any, catalog: dict[str, Any] | None = None) -> str:
    """Encode a compact squad document as base64url for /build?d=..."""
    normalized = normalize_squad(squad, catalog)
    compact = {
        "schema": SQUAD_SCHEMA,
        "format": BUILD_FORMAT_STANDARD_XWA,
        "faction": normalized.get("faction") or "",
        "name": normalized.get("name") or "",
        "pilots": normalized.get("pilots") or [],
        "obstacles": normalized.get("obstacles") or [],
    }
    raw = json.dumps(compact, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_share_d(token: Any, catalog: dict[str, Any] | None = None) -> dict[str, Any]:
    """Decode a base64url token or /build?d=... link into a SquadDocument."""
    if not isinstance(token, str) or not token.strip():
        raise SquadCodecError("Share link is missing its squad data.")
    value = token.strip()
    if "d=" in value or "/build" in value or value.startswith("http") or "?" in value:
        parsed = urlparse(value)
        params = parse_qs(parsed.query)
        d_values = params.get("d")
        if not d_values:
            raise SquadCodecError("Link does not contain a squad document (?d=...).")
        value = unquote(d_values[0]).strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", value):
        raise SquadCodecError("Invalid share-link squad data.")
    padded = value + "=" * ((4 - len(value) % 4) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        payload = json.loads(raw)
    except Exception as exc:
        raise SquadCodecError(f"Could not decode share link: {exc}") from exc
    if not isinstance(payload, dict):
        raise SquadCodecError("Share link did not contain a squad document.")
    return normalize_squad(payload, catalog)


def build_share_path(squad: Any, catalog: dict[str, Any] | None = None) -> str:
    return f"/build?d={encode_share_d(squad, catalog)}"


def parse_squad_input(value: Any, catalog: dict[str, Any] | None = None) -> dict[str, Any]:
    """Tolerantly parse XWS JSON, a squad dict, or a /build?d=... link."""
    if isinstance(value, dict) or hasattr(value, "model_dump"):
        return normalize_squad(value, catalog)
    if not isinstance(value, str):
        raise SquadCodecError("Paste XWS JSON or a m3tacron share link.")
    text = value.strip()
    if not text:
        raise SquadCodecError("Paste XWS JSON or a m3tacron share link.")

    lower = text.lower()
    if "yasb.app" in lower or "launchbaynext.app" in lower:
        raise SquadCodecError(
            "YASB/Launch Bay Next links cannot be decoded here. Export XWS from that builder and paste it instead."
        )

    if text.startswith("{") or text.startswith("["):
        try:
            parsed = json.loads(text)
        except Exception as exc:
            raise SquadCodecError(f"Invalid XWS JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise SquadCodecError("XWS JSON must be an object.")
        return normalize_squad(parsed, catalog)

    if "d=" in text or "/build" in text or text.startswith("http"):
        return decode_share_d(text, catalog)

    # Maybe a bare base64url share token.
    try:
        return decode_share_d(text, catalog)
    except SquadCodecError:
        raise SquadCodecError("Paste XWS JSON or a m3tacron /build?d= share link.")


def format_squad_text(
    squad: Any,
    catalog: dict[str, Any] | None = None,
    validation: dict[str, Any] | None = None,
) -> str:
    """Render a readable text list (using current catalog names/costs)."""
    if catalog is None:
        catalog = get_catalog()
    normalized = normalize_squad(squad, catalog)
    pilots_catalog = catalog.get("pilots") or {}
    upgrades_catalog = catalog.get("upgrades") or {}
    obstacles_catalog = {
        str(entry.get("id")): entry
        for entry in (catalog.get("obstacles") or [])
        if isinstance(entry, dict) and entry.get("id")
    }

    if validation is None:
        from .rules import validate_squad

        validation = validate_squad(normalized, catalog)

    lines: list[str] = []
    name = normalized.get("name") or "Untitled squad"
    faction = normalized.get("faction") or ""
    lines.append(f"{name} ({faction}) - {validation.get('points', 0)}/{validation.get('budget', 50)} pts")
    lines.append("")
    for index, pilot in enumerate(normalized.get("pilots") or []):
        p_card = pilots_catalog.get(pilot.get("id")) or {}
        p_res = validation["pilots"][index] if index < len(validation.get("pilots") or []) else {}
        ship_name = (catalog.get("ships") or {}).get(pilot.get("ship"), {}).get("name") or p_card.get("ship_name") or pilot.get("ship") or ""
        lines.append(
            f"- {p_card.get('name') or pilot.get('id')} ({ship_name}) - {p_card.get('cost', 0)} pts, "
            f"loadout {p_res.get('loadout_spent', 0)}/{p_res.get('loadout_cap', 0)}"
        )
        if p_card.get("is_standard_loadout"):
            fixed_names = [
                (upgrades_catalog.get(uid) or {}).get("name") or uid
                for uid in (p_card.get("standard_loadout") or [])
            ]
            if fixed_names:
                lines.append(f"  Standard loadout: {', '.join(fixed_names)}")
            continue
        for slot, items in (pilot.get("upgrades") or {}).items():
            for uid in items:
                card = upgrades_catalog.get(uid) or {}
                lines.append(
                    f"  {slot}: {card.get('name') or uid} ({card.get('cost', 0)})"
                )
    obstacle_names = [
        (obstacles_catalog.get(oid) or {}).get("name") or oid
        for oid in (normalized.get("obstacles") or [])
    ]
    lines.append("")
    lines.append(
        f"Obstacles: {', '.join(obstacle_names)}" if obstacle_names else "Obstacles: none"
    )
    return "\n".join(lines).rstrip() + "\n"
