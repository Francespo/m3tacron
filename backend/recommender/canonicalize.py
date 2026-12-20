"""Canonicalization, tolerant historical alias resolution, and signatures.

Historical tournament ``list_json`` payloads come from several builders and
revisions.  The snapshot needs the same tolerant lookup behaviour as DeepWing's
``listbuilder/legality.py`` (exact XWS, normalised names, hyphen-prefix
variants, faction disambiguation, optional fuzzy repair of corrupted pilot
ids) while user API inputs keep the stricter build codec behaviour.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re
import threading
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any
from urllib.parse import unquote_plus

from ..build.codec import (
    _fallback_slot_key,
    _normalize_upgrades_for_pilot,
    normalize_squad,
    to_xws,
)
from ..build.rules import _flatten_pilot_upgrades
from ..build.slots import canonical_slot, slot_xws_key
from ..data_structures.factions import Faction
from ..utils.xwing_data.pilots import PACK_SUFFIXES
from ..utils.xwing_data.upgrades import canonical_upgrade_xws
from .legality import default_obstacles, get_catalog


@lru_cache(maxsize=8192)
def _norm_str(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())


def _norm(value: Any) -> str:
    return _norm_str(str(value or ""))


def _split_variants(value: str) -> list[str]:
    parts = str(value or "").split("-")
    return ["-".join(parts[:i]) for i in range(len(parts) - 1, 0, -1)]


def strip_pack_suffix(value: str) -> str:
    lower = str(value or "").lower()
    for suffix in PACK_SUFFIXES:
        if lower.endswith(suffix):
            return lower[: -len(suffix)]
    return lower


def normalize_faction(value: Any) -> str:
    """Normalize a faction label/XWS id, tolerating URL/malformed labels."""
    raw = str(value or "").strip()
    if not raw:
        return ""
    candidates = [raw]
    try:
        decoded = unquote_plus(raw)
        if decoded != raw:
            candidates.append(decoded)
    except Exception:
        pass
    # Legacy scrapes occasionally stored spaces as literal "20"
    # (e.g. "Scum20and20Villainy").
    if "20" in raw and " " not in raw:
        candidates.append(raw.replace("20", " "))
    if "%20" in raw:
        candidates.append(raw.replace("%20", " "))
    for candidate in candidates:
        parsed = Faction.from_xws(candidate)
        if parsed != Faction.UNKNOWN:
            return parsed.value
    for candidate in candidates:
        compact = re.sub(r"[^a-z0-9]", "", candidate.lower())
        for faction in Faction:
            if faction != Faction.UNKNOWN and faction.value == compact:
                return faction.value
    return ""


def _upgrade_factions(card: dict[str, Any]) -> set[str] | None:
    allowed: set[str] | None = None
    for restriction in card.get("restrictions") or []:
        if not isinstance(restriction, dict):
            continue
        if "factions" in restriction:
            values = {
                normalize_faction(f)
                for f in (restriction.get("factions") or [])
                if normalize_faction(f)
            }
            if values:
                allowed = values if allowed is None else (allowed & values)
    return allowed


class CardResolver:
    """Tolerant catalog lookup mirroring DeepWing's ``CardIndex`` resolution."""

    def __init__(self, catalog: dict[str, Any]):
        self.catalog = catalog
        self.pilots: dict[str, dict[str, Any]] = catalog.get("pilots") or {}
        self.upgrades: dict[str, dict[str, Any]] = catalog.get("upgrades") or {}
        self.ships: dict[str, dict[str, Any]] = catalog.get("ships") or {}
        self.repaired_pilots: set[str] = set()

        self._pilot_alias: dict[str, list[str]] = {}
        for pid, card in self.pilots.items():
            self._pilot_alias.setdefault(_norm(pid), []).append(pid)
            if card.get("name"):
                self._pilot_alias.setdefault(_norm(card["name"]), []).append(pid)
        for key in list(self._pilot_alias):
            self._pilot_alias[key] = sorted(set(self._pilot_alias[key]))

        self._upgrade_alias: dict[str, list[str]] = {}
        for uid, card in self.upgrades.items():
            self._upgrade_alias.setdefault(_norm(uid), []).append(uid)
            if card.get("name"):
                self._upgrade_alias.setdefault(_norm(card["name"]), []).append(uid)
        for key in list(self._upgrade_alias):
            self._upgrade_alias[key] = sorted(set(self._upgrade_alias[key]))

        self._ship_alias: dict[str, list[str]] = {}
        for sid, card in self.ships.items():
            self._ship_alias.setdefault(_norm(sid), []).append(sid)
            if isinstance(card, dict) and card.get("name"):
                self._ship_alias.setdefault(_norm(card["name"]), []).append(sid)
        for key in list(self._ship_alias):
            self._ship_alias[key] = sorted(set(self._ship_alias[key]))

    def _pick_pilot_faction(self, candidates: list[str], faction: str | None) -> str:
        if faction:
            for pid in candidates:
                card = self.pilots.get(pid) or {}
                if normalize_faction(card.get("faction")) == faction:
                    return pid
        return candidates[0]

    def resolve_pilot(self, raw: Any, faction: str | None = None) -> str | None:
        value = str(raw or "").strip()
        if not value:
            return None
        if value in self.pilots:
            return value
        lower = value.lower()
        if lower in self.pilots:
            return lower
        clean = strip_pack_suffix(lower)
        if clean in self.pilots:
            return clean
        key = _norm(value)
        candidates = self._pilot_alias.get(key)
        if candidates:
            return self._pick_pilot_faction(candidates, faction)
        for prefix in _split_variants(lower):
            candidates = self._pilot_alias.get(_norm(prefix))
            if candidates:
                return self._pick_pilot_faction(candidates, faction)
        matches = difflib.get_close_matches(key, self._pilot_alias.keys(), n=1, cutoff=0.86)
        if matches:
            candidates = self._pilot_alias[matches[0]]
            self.repaired_pilots.add(value)
            return self._pick_pilot_faction(candidates, faction)
        return None

    def resolve_upgrade(self, raw: Any, faction: str | None = None) -> str | None:
        value = str(raw or "").strip()
        if not value:
            return None
        if value in self.upgrades:
            return value
        lower = value.lower()
        if lower in self.upgrades:
            return lower
        clean = strip_pack_suffix(lower)
        if clean in self.upgrades:
            return clean
        for alias in (
            canonical_upgrade_xws(clean),
            canonical_upgrade_xws(value),
            canonical_upgrade_xws(lower),
        ):
            if alias in self.upgrades:
                return alias
        candidates = list(self._upgrade_alias.get(_norm(value)) or [])
        if not candidates:
            for prefix in _split_variants(lower):
                candidates.extend(self._upgrade_alias.get(_norm(prefix)) or [])
        if not candidates:
            return None
        return self._pick_upgrade(candidates, faction)

    def _pick_upgrade(self, candidates: list[str], faction: str | None) -> str:
        unique = sorted(set(candidates))
        if len(unique) == 1 or not faction:
            return unique[0]
        for uid in unique:
            card = self.upgrades.get(uid) or {}
            allowed = _upgrade_factions(card)
            if allowed is None or faction in allowed:
                return uid
        return unique[0]

    def resolve_ship(self, raw: Any, pilot_card: dict[str, Any] | None = None) -> str:
        value = str(raw or "").strip()
        if value:
            lower = value.lower()
            if lower in self.ships:
                return lower
            clean = strip_pack_suffix(lower)
            if clean in self.ships:
                return clean
            candidates = self._ship_alias.get(_norm(value))
            if candidates:
                return candidates[0]
        if pilot_card and pilot_card.get("ship"):
            return str(pilot_card["ship"])
        return value.lower() if value else ""


_resolver_lock = threading.Lock()
_resolver_cache: dict[int, tuple[dict[str, Any], "CardResolver"]] = {}


def get_card_resolver(catalog: dict[str, Any]) -> CardResolver:
    """Return a cached ``CardResolver`` for an immutable catalog mapping.

    The catalog is normally a process-wide singleton, so rebuilding alias maps
    on every request is wasted work.  The cache keeps a strong reference to the
    catalog to prevent ``id()`` reuse; it is capped so test-created catalogs do
    not accumulate.
    """
    key = id(catalog)
    with _resolver_lock:
        cached = _resolver_cache.get(key)
        if cached is not None and cached[0] is catalog:
            return cached[1]
    resolver = CardResolver(catalog)
    with _resolver_lock:
        if len(_resolver_cache) >= 16:
            _resolver_cache.clear()
        _resolver_cache[key] = (catalog, resolver)
    return resolver


@dataclass
class CanonicalListRecord:
    faction: str
    pilots: list[dict[str, Any]]
    errors: list[dict[str, str]] = field(default_factory=list)
    warnings: list[dict[str, str]] = field(default_factory=list)
    repaired: list[str] = field(default_factory=list)
    raw_version: str | None = None
    faction_raw: str = ""

    @property
    def cards(self) -> frozenset[str]:
        ids: set[str] = set()
        for pilot in self.pilots:
            ids.add(str(pilot.get("id") or ""))
            for _slot, uids in (pilot.get("upgrades") or {}).items():
                for uid in uids or []:
                    ids.add(str(uid))
        ids.discard("")
        return frozenset(ids)

    @property
    def pilot_ids(self) -> tuple[str, ...]:
        return tuple(str(p.get("id") or "") for p in self.pilots)

    @property
    def ship_ids(self) -> tuple[str, ...]:
        return tuple(str(p.get("ship") or "") for p in self.pilots)


def canonicalize_historical_list(
    raw: Any,
    catalog: dict[str, Any] | None = None,
    resolver: CardResolver | None = None,
) -> CanonicalListRecord | None:
    """Canonicalize a historical ``list_json`` payload into catalog identities."""
    if not isinstance(raw, dict):
        return None
    catalog = catalog or get_catalog()
    resolver = resolver or get_card_resolver(catalog)
    raw_pilots = raw.get("pilots")
    if not isinstance(raw_pilots, list) or not raw_pilots:
        return None

    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    repaired_before = set(resolver.repaired_pilots)

    faction_raw = str(raw.get("faction") or "")
    faction = normalize_faction(faction_raw)
    if not faction and faction_raw:
        warnings.append({"code": "FACTION_NORMALIZED", "detail": f"unrecognised faction {faction_raw!r}"})

    canonical_pilots: list[dict[str, Any]] = []
    pilot_factions: list[str] = []
    for raw_pilot in raw_pilots:
        if not isinstance(raw_pilot, dict):
            errors.append({"code": "MALFORMED_PILOT", "detail": "pilot entry is not an object"})
            continue
        raw_id = raw_pilot.get("id") or raw_pilot.get("xws") or raw_pilot.get("name") or ""
        pid = resolver.resolve_pilot(raw_id, faction or None)
        if pid is None:
            errors.append({"code": "UNKNOWN_PILOT", "detail": f"pilot {raw_id!r} not in card data"})
            continue
        pilot_card = (catalog.get("pilots") or {}).get(pid) or {}
        if not pilot_card.get("standard", False):
            errors.append({"code": "NOT_STANDARD", "detail": f"pilot {pid!r} is not Standard"})
        card_faction = normalize_faction(pilot_card.get("faction"))
        if card_faction:
            pilot_factions.append(card_faction)

        raw_upgrades = raw_pilot.get("upgrades") or {}
        resolved_pairs: list[tuple[str, str]] = []
        for slot_key, raw_uid in _flatten_pilot_upgrades(raw_upgrades):
            if not raw_uid:
                warnings.append({"code": "MALFORMED_DATA", "detail": f"{pid}: empty upgrade entry"})
                continue
            uid = resolver.resolve_upgrade(raw_uid, card_faction or faction or None)
            if uid is None:
                errors.append({"code": "UNKNOWN_UPGRADE", "detail": f"{pid}: upgrade {raw_uid!r} not in card data"})
                continue
            upgrade_card = (catalog.get("upgrades") or {}).get(uid) or {}
            if not upgrade_card.get("standard", False):
                errors.append({"code": "NOT_STANDARD", "detail": f"{pid}: upgrade {uid!r} is not Standard"})
            resolved_pairs.append((slot_key, uid))

        # Reuse the build codec's slot-aware upgrade map normalizer (strips
        # implicit Standard Loadout fixed ids and maps slots canonically).
        raw_map: dict[str, list[str]] = {}
        for slot_key, uid in resolved_pairs:
            raw_map.setdefault(slot_key, []).append(uid)
        upgrades_map = _normalize_upgrades_for_pilot(raw_map, pilot_card, catalog)
        ship = resolver.resolve_ship(raw_pilot.get("ship"), pilot_card)
        canonical_pilots.append({
            "id": pid,
            "ship": ship,
            "upgrades": upgrades_map,
        })

    if not canonical_pilots:
        errors.append({"code": "EMPTY_LIST", "detail": "no resolvable pilots"})
        return CanonicalListRecord(
            faction=faction,
            pilots=[],
            errors=errors,
            warnings=warnings,
            repaired=sorted(resolver.repaired_pilots - repaired_before),
            raw_version=str(raw.get("version")) if raw.get("version") is not None else None,
            faction_raw=faction_raw,
        )

    if not faction:
        unique_pilot_factions = sorted(set(pilot_factions))
        if len(unique_pilot_factions) == 1:
            faction = unique_pilot_factions[0]
        elif unique_pilot_factions:
            errors.append({
                "code": "FACTION",
                "detail": "mixed/unresolved factions: " + ", ".join(unique_pilot_factions),
            })
    if faction:
        for pid in [p["id"] for p in canonical_pilots]:
            card_faction = normalize_faction((catalog.get("pilots") or {}).get(pid, {}).get("faction"))
            if card_faction and card_faction != faction:
                errors.append({
                    "code": "FACTION",
                    "detail": f"{pid} is {card_faction}, list is {faction}",
                })

    return CanonicalListRecord(
        faction=faction,
        pilots=canonical_pilots,
        errors=errors,
        warnings=warnings,
        repaired=sorted(resolver.repaired_pilots - repaired_before),
        raw_version=str(raw.get("version")) if raw.get("version") is not None else None,
        faction_raw=faction_raw,
    )


def canonical_upgrade_ids(upgrades: dict[str, list[str]] | None) -> tuple[str, ...]:
    ids: list[str] = []
    for uids in (upgrades or {}).values():
        for uid in uids or []:
            if uid:
                ids.append(str(uid))
    return tuple(sorted(ids))


def canonical_config_key(pilot_xws: str, upgrades: dict[str, list[str]] | None) -> tuple[str, tuple[str, ...]]:
    return (str(pilot_xws), canonical_upgrade_ids(upgrades))


def loadout_signature(pilot_xws: str, upgrades: dict[str, list[str]] | None) -> str:
    pairs: list[tuple[str, str]] = []
    for slot_key, uids in sorted((upgrades or {}).items()):
        for uid in uids or []:
            if uid:
                pairs.append((str(slot_key), str(uid)))
    pairs.sort()
    payload = "v1|loadout|" + str(pilot_xws) + "|" + json.dumps(pairs, separators=(",", ":"))
    return "sha1_" + hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]


def _squad_identity_payload(
    faction: str,
    obstacles: list[str] | None,
    pilots: list[dict[str, Any]],
) -> dict[str, Any]:
    pilot_entries = []
    for pilot in pilots:
        pairs: list[tuple[str, str]] = []
        for slot_key, uids in sorted((pilot.get("upgrades") or {}).items()):
            for uid in uids or []:
                if uid:
                    pairs.append((str(slot_key), str(uid)))
        pairs.sort()
        pilot_entries.append({
            "id": str(pilot.get("id") or ""),
            "ship": str(pilot.get("ship") or ""),
            "upgrades": pairs,
        })
    pilot_entries.sort(key=lambda p: (p["id"], p["ship"], json.dumps(p["upgrades"], separators=(",", ":"))))
    return {
        "v": 1,
        "faction": str(faction or ""),
        "obstacles": sorted(str(o) for o in (obstacles or [])),
        "pilots": pilot_entries,
    }


def canonical_squad_key(
    faction: str,
    obstacles: list[str] | None,
    pilots: list[dict[str, Any]],
) -> str:
    payload = _squad_identity_payload(faction, obstacles, pilots)
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def squad_signature(
    faction: str,
    obstacles: list[str] | None,
    pilots: list[dict[str, Any]],
) -> str:
    payload = _squad_identity_payload(faction, obstacles, pilots)
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha1_" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def build_squad_from_record(
    record: CanonicalListRecord | dict[str, Any],
    catalog: dict[str, Any] | None = None,
    *,
    obstacles: list[str] | None = None,
) -> dict[str, Any]:
    """Build a normalized full squad document from a canonical record."""
    catalog = catalog or get_catalog()
    if isinstance(record, CanonicalListRecord):
        faction = record.faction
        pilots = record.pilots
    else:
        faction = str(record.get("faction") or "")
        pilots = list(record.get("pilots") or [])
    return normalize_squad(
        {
            "faction": faction,
            "pilots": pilots,
            "obstacles": list(obstacles) if obstacles is not None else default_obstacles(catalog),
        },
        catalog,
    )


def canonical_xws(
    faction: str,
    pilots: list[dict[str, Any]],
    catalog: dict[str, Any] | None = None,
    *,
    obstacles: list[str] | None = None,
) -> dict[str, Any]:
    catalog = catalog or get_catalog()
    normalized = normalize_squad(
        {
            "faction": faction,
            "pilots": pilots,
            "obstacles": list(obstacles) if obstacles is not None else default_obstacles(catalog),
        },
        catalog,
    )
    return to_xws(normalized, catalog)


def squad_card_set(pilots: list[dict[str, Any]]) -> frozenset[str]:
    ids: set[str] = set()
    for pilot in pilots:
        pid = str(pilot.get("id") or "")
        if pid:
            ids.add(pid)
        for uids in (pilot.get("upgrades") or {}).values():
            for uid in uids or []:
                if uid:
                    ids.add(str(uid))
    return frozenset(ids)


def squad_pilot_set(pilots: list[dict[str, Any]]) -> frozenset[str]:
    return frozenset(str(p.get("id") or "") for p in pilots if p.get("id"))


def squad_ship_set(pilots: list[dict[str, Any]]) -> frozenset[str]:
    return frozenset(str(p.get("ship") or "") for p in pilots if p.get("ship"))


def normalize_card_refs(values: list[str], catalog: dict[str, Any] | None = None) -> list[str]:
    """Canonicalize a list of pilot/upgrade ids; unknown ids stay as given."""
    catalog = catalog or get_catalog()
    resolver = get_card_resolver(catalog)
    out: list[str] = []
    seen: set[str] = set()
    for raw in values or []:
        value = str(raw or "").strip()
        if not value:
            continue
        resolved = resolver.resolve_pilot(value) or resolver.resolve_upgrade(value) or value
        if resolved not in seen:
            seen.add(resolved)
            out.append(resolved)
    return out
