"""Env-gated JSON bundle loader for experimental neural_v2 proposals.

The web process never imports or executes PyTorch/ONNX code: it only reads a
precomputed JSON artifact from ``NEURAL_RECOMMENDER_BUNDLE_PATH`` and
live-revalidates every entry against the current catalog/legality rules.
Missing or invalid bundles are silently unavailable (one warning logged per
path/version) and default to disabled when the env variable is unset.
"""
from __future__ import annotations

import json
import logging
import math
import os
import threading
from dataclasses import dataclass, field
from typing import Any

from ..build.codec import _normalize_upgrades_for_pilot
from ..build.rules import _flatten_pilot_upgrades
from .canonicalize import (
    CardResolver,
    get_card_resolver,
    loadout_signature,
    normalize_faction,
    squad_card_set,
    squad_signature,
)
from .config import RecommenderConfig, get_config
from .legality import (
    default_obstacles,
    get_catalog,
    manifest_hash,
    points_revision,
    validate_fragment,
    validate_squad,
)
from .refitter import refit_loadout

logger = logging.getLogger(__name__)

BUNDLE_SCHEMA_VERSION = "m3ta.neural.bundle.v1"


@dataclass(frozen=True)
class NeuralLoadoutEntry:
    signature: str
    pilot_xws: str
    upgrades: dict[str, list[str]]
    loadout_spent: int
    adapted_for_points: bool
    score: float
    neural_meta: dict[str, Any]


@dataclass(frozen=True)
class NeuralListEntry:
    signature: str
    faction: str
    points: int
    xws: dict[str, Any]
    card_set: frozenset[str]
    pilot_ids: frozenset[str]
    ship_ids: frozenset[str]
    score: float
    neural_meta: dict[str, Any]


@dataclass(frozen=True)
class NeuralCompletionEntry:
    signature: str
    faction: str
    points: int
    xws: dict[str, Any]
    pilots: tuple[dict[str, Any], ...]
    obstacles: tuple[str, ...]
    score: float
    neural_meta: dict[str, Any]
    adapted_for_points: bool = False
    partial_pilots: tuple[str, ...] = ()


@dataclass
class NeuralProvider:
    model_version: str
    path: str
    loadouts_by_pilot: dict[str, tuple[NeuralLoadoutEntry, ...]] = field(default_factory=dict)
    lists: tuple[NeuralListEntry, ...] = ()
    completions: tuple[NeuralCompletionEntry, ...] = ()
    warnings: tuple[str, ...] = ()

    def loadout_entries(self, pilot_xws: str) -> tuple[NeuralLoadoutEntry, ...]:
        return self.loadouts_by_pilot.get(str(pilot_xws), ())

    def list_entries(
        self,
        catalog: dict[str, Any] | None = None,
        snapshot: Any = None,
    ) -> tuple[NeuralListEntry, ...]:
        return self.lists

    def completion_entries(
        self,
        catalog: dict[str, Any] | None = None,
        snapshot: Any = None,
    ) -> tuple[NeuralCompletionEntry, ...]:
        return self.completions


_cache_lock = threading.Lock()
_cache: dict[tuple[str, int, int, str, str], NeuralProvider | None] = {}
_warned: set[tuple[str, str]] = set()


def clear_neural_cache() -> None:
    """Clear the provider cache and warning suppression (tests/hot reload)."""
    with _cache_lock:
        _cache.clear()
        _warned.clear()


def _warn_once(key: tuple[str, str], message: str) -> None:
    with _cache_lock:
        if key in _warned:
            return
        _warned.add(key)
    logger.warning(message)


def _float_score(raw: Any) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return 0.5
    if not math.isfinite(value):
        return 0.5
    return value


def _normalize_neural_meta(raw: Any, default_model_version: str) -> dict[str, Any]:
    meta = raw if isinstance(raw, dict) else {}
    result: dict[str, Any] = {
        "model_version": str(meta.get("model_version") or default_model_version or "unknown"),
        "predicted_wr_vs_meta": None,
        "sim_wr_vs_meta": None,
        "sim_games": None,
        "novelty_score": None,
        "synergy_highlights": [],
    }
    for key in ("predicted_wr_vs_meta", "sim_wr_vs_meta", "novelty_score"):
        value = meta.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            result[key] = float(value)
    sim_games = meta.get("sim_games")
    if isinstance(sim_games, int) and not isinstance(sim_games, bool):
        result["sim_games"] = sim_games
    highlights = meta.get("synergy_highlights")
    if isinstance(highlights, list):
        result["synergy_highlights"] = [str(x) for x in highlights if isinstance(x, str)][:20]
    return result


def _parse_loadouts(
    raw_loadouts: Any,
    resolver: CardResolver,
    catalog: dict[str, Any],
    model_version: str,
) -> dict[str, tuple[NeuralLoadoutEntry, ...]]:
    items: list[tuple[Any, Any]] = []
    if isinstance(raw_loadouts, dict):
        for pilot_key, entries in raw_loadouts.items():
            if isinstance(entries, list):
                items.extend((pilot_key, entry) for entry in entries)
            elif isinstance(entries, dict):
                items.append((pilot_key, entries))
    elif isinstance(raw_loadouts, list):
        for entry in raw_loadouts:
            if isinstance(entry, dict):
                pilot_key = entry.get("pilot_xws") or entry.get("pilot") or entry.get("pilot_id")
                items.append((pilot_key, entry))

    pilots_catalog = catalog.get("pilots") or {}
    upgrades_catalog = catalog.get("upgrades") or {}
    grouped: dict[str, dict[str, NeuralLoadoutEntry]] = {}
    for pilot_raw, entry in items:
        if not isinstance(entry, dict) or pilot_raw is None:
            continue
        pilot_xws = resolver.resolve_pilot(str(pilot_raw))
        if not pilot_xws:
            continue
        pilot_card = pilots_catalog.get(pilot_xws) or {}
        if not pilot_card or not pilot_card.get("standard", False):
            continue
        faction = normalize_faction(pilot_card.get("faction"))
        raw_upgrades = entry.get("upgrades")
        if not isinstance(raw_upgrades, dict):
            raw_upgrades = {}
        raw_map: dict[str, list[str]] = {}
        valid = True
        for slot, raw_uid in _flatten_pilot_upgrades(raw_upgrades):
            if not raw_uid:
                continue
            uid = resolver.resolve_upgrade(raw_uid, faction or None)
            card = upgrades_catalog.get(uid) if uid else None
            if not uid or not card or not card.get("standard", False):
                valid = False
                break
            raw_map.setdefault(str(slot), []).append(str(uid))
        if not valid:
            continue
        upgrades = _normalize_upgrades_for_pilot(raw_map, pilot_card, catalog)
        fragment = validate_fragment(pilot_xws, upgrades, catalog, faction=faction)
        if fragment.get("legal"):
            adapted = False
            spent = int(fragment.get("loadout_spent") or 0)
        else:
            refit = refit_loadout(pilot_xws, upgrades, catalog, None, exclude_cards=set())
            if refit is None:
                continue
            upgrades = {
                str(slot): [str(u) for u in (uids or []) if u]
                for slot, uids in (refit.upgrades or {}).items()
            }
            adapted = True
            spent = int(refit.loadout_spent)
        signature = loadout_signature(pilot_xws, upgrades)
        candidate = NeuralLoadoutEntry(
            signature=signature,
            pilot_xws=pilot_xws,
            upgrades={slot: list(uids) for slot, uids in sorted(upgrades.items())},
            loadout_spent=spent,
            adapted_for_points=adapted,
            score=_float_score(entry.get("score")),
            neural_meta=_normalize_neural_meta(entry.get("neural_meta"), model_version),
        )
        existing = grouped.setdefault(pilot_xws, {}).get(signature)
        if existing is None or candidate.score > existing.score:
            grouped[pilot_xws][signature] = candidate

    out: dict[str, tuple[NeuralLoadoutEntry, ...]] = {}
    for pilot_xws, entries in grouped.items():
        ordered = sorted(entries.values(), key=lambda e: (-round(e.score, 12), e.signature))
        out[pilot_xws] = tuple(ordered)
    return out


def _parse_full_squad_entry(
    raw_entry: dict[str, Any],
    resolver: CardResolver,
    catalog: dict[str, Any],
) -> dict[str, Any] | None:
    doc = raw_entry.get("xws") if isinstance(raw_entry.get("xws"), dict) else raw_entry
    if not isinstance(doc, dict):
        return None
    pilots_catalog = catalog.get("pilots") or {}
    upgrades_catalog = catalog.get("upgrades") or {}
    raw_pilots = doc.get("pilots")
    if not isinstance(raw_pilots, list) or not raw_pilots:
        return None

    canonical_pilots: list[dict[str, Any]] = []
    for raw_pilot in raw_pilots:
        if not isinstance(raw_pilot, dict):
            return None
        raw_id = raw_pilot.get("id") or raw_pilot.get("xws") or raw_pilot.get("name") or ""
        pid = resolver.resolve_pilot(raw_id)
        card = pilots_catalog.get(pid) if pid else None
        if not pid or not card or not card.get("standard", False):
            return None
        faction = normalize_faction(card.get("faction"))
        ship = resolver.resolve_ship(raw_pilot.get("ship"), card)
        if not ship or ship != str(card.get("ship") or ""):
            return None
        raw_upgrades = raw_pilot.get("upgrades") or {}
        raw_map: dict[str, list[str]] = {}
        for slot, raw_uid in _flatten_pilot_upgrades(raw_upgrades):
            if not raw_uid:
                continue
            uid = resolver.resolve_upgrade(raw_uid, faction or None)
            up_card = upgrades_catalog.get(uid) if uid else None
            if not uid or not up_card or not up_card.get("standard", False):
                return None
            raw_map.setdefault(str(slot), []).append(str(uid))
        upgrades = _normalize_upgrades_for_pilot(raw_map, card, catalog)
        canonical_pilots.append({"id": pid, "ship": ship, "upgrades": upgrades})

    faction = normalize_faction(doc.get("faction"))
    if not faction:
        pilot_factions = {
            normalize_faction((pilots_catalog.get(p["id"]) or {}).get("faction"))
            for p in canonical_pilots
        }
        pilot_factions.discard("")
        if len(pilot_factions) == 1:
            faction = next(iter(pilot_factions))
    if not faction:
        return None
    raw_obstacles = doc.get("obstacles") or []
    obstacles: list[str] = []
    if isinstance(raw_obstacles, list):
        obstacles = [str(o) for o in raw_obstacles if str(o or "").strip()]
    elif isinstance(raw_obstacles, str):
        obstacles = [part for part in raw_obstacles.split(",") if part.strip()]
    if not obstacles:
        obstacles = default_obstacles(catalog)
    squad = {
        "faction": faction,
        "name": str(doc.get("name") or ""),
        "pilots": canonical_pilots,
        "obstacles": obstacles,
    }
    validation = validate_squad(squad, catalog)
    if not validation.get("legal"):
        return None
    return {
        "faction": faction,
        "pilots": canonical_pilots,
        "obstacles": obstacles,
        "points": int(validation.get("points") or 0),
        "squad": squad,
    }


def _parse_lists(
    raw_lists: Any,
    resolver: CardResolver,
    catalog: dict[str, Any],
    model_version: str,
) -> tuple[NeuralListEntry, ...]:
    if not isinstance(raw_lists, list):
        return ()
    by_signature: dict[str, NeuralListEntry] = {}
    for raw_entry in raw_lists:
        if not isinstance(raw_entry, dict):
            continue
        parsed = _parse_full_squad_entry(raw_entry, resolver, catalog)
        if parsed is None:
            continue
        signature = squad_signature(parsed["faction"], parsed["obstacles"], parsed["pilots"])
        from ..build.codec import to_xws

        xws = to_xws(parsed["squad"], catalog)
        entry = NeuralListEntry(
            signature=signature,
            faction=parsed["faction"],
            points=parsed["points"],
            xws=xws,
            card_set=squad_card_set(parsed["pilots"]),
            pilot_ids=frozenset(str(p.get("id") or "") for p in parsed["pilots"]),
            ship_ids=frozenset(str(p.get("ship") or "") for p in parsed["pilots"]),
            score=_float_score(raw_entry.get("score")),
            neural_meta=_normalize_neural_meta(raw_entry.get("neural_meta"), model_version),
        )
        existing = by_signature.get(signature)
        if existing is None or entry.score > existing.score:
            by_signature[signature] = entry
    ordered = sorted(by_signature.values(), key=lambda e: (-round(e.score, 12), e.signature))
    return tuple(ordered)


def _parse_completions(
    raw_completions: Any,
    resolver: CardResolver,
    catalog: dict[str, Any],
    model_version: str,
) -> tuple[NeuralCompletionEntry, ...]:
    if not isinstance(raw_completions, list):
        return ()
    by_signature: dict[str, NeuralCompletionEntry] = {}
    for raw_entry in raw_completions:
        if not isinstance(raw_entry, dict):
            continue
        parsed = _parse_full_squad_entry(raw_entry, resolver, catalog)
        if parsed is None:
            continue
        signature = squad_signature(parsed["faction"], parsed["obstacles"], parsed["pilots"])
        from ..build.codec import to_xws

        xws = to_xws(parsed["squad"], catalog)
        raw_partial = raw_entry.get("partial_pilots")
        partial_pilots: tuple[str, ...] = ()
        if isinstance(raw_partial, list):
            partial_pilots = tuple(str(x) for x in raw_partial if x)
        entry = NeuralCompletionEntry(
            signature=signature,
            faction=parsed["faction"],
            points=parsed["points"],
            xws=xws,
            pilots=tuple(parsed["pilots"]),
            obstacles=tuple(parsed["obstacles"]),
            score=_float_score(raw_entry.get("score")),
            neural_meta=_normalize_neural_meta(raw_entry.get("neural_meta"), model_version),
            adapted_for_points=False,
            partial_pilots=partial_pilots,
        )
        existing = by_signature.get(signature)
        if existing is None or entry.score > existing.score:
            by_signature[signature] = entry
    ordered = sorted(by_signature.values(), key=lambda e: (-round(e.score, 12), e.signature))
    return tuple(ordered)


def _build_provider(
    path: str,
    bundle: dict[str, Any],
    catalog: dict[str, Any],
    cfg: RecommenderConfig,
) -> NeuralProvider:
    warnings: list[str] = []
    schema_version = str(bundle.get("schema_version") or "")
    if schema_version and schema_version != BUNDLE_SCHEMA_VERSION:
        warnings.append(f"unexpected bundle schema_version {schema_version!r}")
    current_revision = points_revision(catalog)
    bundle_revision = str(bundle.get("points_revision") or "")
    if bundle_revision and bundle_revision != current_revision:
        warnings.append(f"bundle points_revision {bundle_revision!r} != {current_revision!r}")
    bundle_manifest = str(bundle.get("manifest_hash") or "")
    current_manifest = manifest_hash(catalog)
    if bundle_manifest and current_manifest and bundle_manifest != current_manifest:
        warnings.append("bundle manifest_hash differs from current catalog")
    model_version = str(bundle.get("model_version") or "unknown")
    resolver = get_card_resolver(catalog)
    loadouts = _parse_loadouts(bundle.get("loadouts"), resolver, catalog, model_version)
    lists = _parse_lists(bundle.get("lists"), resolver, catalog, model_version)
    completions = _parse_completions(bundle.get("completions"), resolver, catalog, model_version)
    return NeuralProvider(
        model_version=model_version,
        path=path,
        loadouts_by_pilot=loadouts,
        lists=lists,
        completions=completions,
        warnings=tuple(warnings),
    )


def get_neural_provider(
    config: RecommenderConfig | None = None,
    catalog: dict[str, Any] | None = None,
) -> NeuralProvider | None:
    """Return the cached provider if configured/loadable, else None.

    Never raises: missing/malformed bundles log once and are unavailable.
    """
    cfg = config or get_config()
    if not cfg.neural_bundle_path or not cfg.neural_enabled:
        return None
    path = str(cfg.neural_bundle_path)
    try:
        stat = os.stat(path)
    except OSError:
        _warn_once((path, "missing"), "Neural recommender bundle not found; neural_v2 disabled.")
        return None
    catalog = catalog or get_catalog()
    key = (
        path,
        int(stat.st_mtime_ns),
        int(stat.st_size),
        manifest_hash(catalog),
        points_revision(catalog),
    )
    with _cache_lock:
        if key in _cache:
            return _cache[key]
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
        if not isinstance(raw, dict):
            raise ValueError("bundle root must be a JSON object")
        provider = _build_provider(path, raw, catalog, cfg)
        for warning in provider.warnings:
            _warn_once(
                (path, f"warn:{stat.st_mtime_ns}:{stat.st_size}:{warning}"),
                f"Neural recommender bundle warning: {warning}",
            )
    except Exception as exc:
        _warn_once(
            (path, f"{stat.st_mtime_ns}:{stat.st_size}"),
            f"Neural recommender bundle is invalid ({exc}); neural_v2 disabled.",
        )
        provider = None
    with _cache_lock:
        _cache[key] = provider
    return provider
