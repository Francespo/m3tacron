"""Loadout Budget Refitter.

Rescues strong historical loadouts that became illegal after a points/card
update (loadout cap drop, slot loss, cost increase, restriction change,
removed/non-standard card) by finding the closest currently legal variation
using historical conditional probabilities ``P(upgrade | pilot, other_upgrades)``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..build.codec import _fallback_slot_key
from ..build.rules import _flatten_pilot_upgrades, slot_xws_key_for_upgrade
from .canonicalize import canonical_config_key, loadout_signature
from .config import RecommenderConfig, get_config
from .legality import get_catalog, validate_fragment
from .snapshot import LoadoutRecord, PilotConfigIndex, RecommenderSnapshot


@dataclass(frozen=True)
class RefitResult:
    upgrades: dict[str, list[str]]
    loadout_spent: int
    adapted_for_points: bool
    signature: str


def _pairs_from_map(upgrades: dict[str, list[str]] | tuple[tuple[str, tuple[str, ...]], ...]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    if isinstance(upgrades, dict):
        for slot, uids in upgrades.items():
            for uid in uids or []:
                if uid:
                    pairs.append((str(slot), str(uid)))
    else:
        for slot, uids in upgrades:
            for uid in uids:
                if uid:
                    pairs.append((str(slot), str(uid)))
    return pairs


def _map_from_pairs(pairs: list[tuple[str, str]]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for slot, uid in pairs:
        grouped.setdefault(slot or "unknown", []).append(uid)
    return grouped


def _spent(upgrades: dict[str, list[str]], catalog: dict[str, Any]) -> int:
    cards = catalog.get("upgrades") or {}
    total = 0
    for uids in upgrades.values():
        for uid in uids or []:
            total += int((cards.get(uid) or {}).get("cost") or 0)
    return total


def _config_contains(config_ids: tuple[str, ...], required: set[str]) -> bool:
    if not required:
        return True
    return required.issubset(set(config_ids))


def conditional_probability(
    pilot_xws: str,
    candidate_uid: str | None,
    context_ids: set[str],
    snapshot: RecommenderSnapshot | None,
    cfg: RecommenderConfig | None = None,
    *,
    removed_uid: str | None = None,
) -> float:
    """P(candidate | pilot, context) from the snapshot co-occurrence index.

    ``candidate_uid=None`` estimates the probability of leaving the slot empty
    (removing ``removed_uid``).
    """
    cfg = cfg or get_config()
    alpha = cfg.cooc_alpha
    index: PilotConfigIndex | None = (snapshot.pilot_configs.get(pilot_xws) if snapshot else None)
    prior_map = snapshot.global_upgrade_prior if snapshot else {}
    if candidate_uid:
        default_prior = 0.05 if prior_map else 0.5
        prior = float(prior_map.get(candidate_uid, default_prior))
    else:
        prior = 0.5
    prior = max(0.001, min(1.0, prior))

    if index is None or not index.configs:
        return prior

    # Determine matching config indices for context.
    if context_ids:
        posting_lists: list[tuple[int, ...]] = []
        missing = False
        for uid in context_ids:
            posting = index.postings.get(uid)
            if not posting:
                missing = True
                break
            posting_lists.append(posting)
        if missing:
            indices: list[int] = []
        else:
            posting_lists.sort(key=len)
            indices = list(posting_lists[0])
            for other in posting_lists[1:]:
                other_set = set(other)
                indices = [i for i in indices if i in other_set]
    else:
        indices = list(range(len(index.configs)))

    d = sum(index.configs[i][1] for i in indices)
    if d > 0:
        if candidate_uid is None:
            lacking = 0
            for i in indices:
                if removed_uid not in index.configs[i][0]:
                    lacking += index.configs[i][1]
            return (lacking + alpha * 0.5) / (d + alpha)
        n = 0
        for i in indices:
            if candidate_uid in index.configs[i][0]:
                n += index.configs[i][1]
        return (n + alpha * prior) / (d + alpha)

    # Sparse-context fallback via pairwise co-occurrence matrix.
    if context_ids:
        if candidate_uid is None:
            total = sum(index.upgrade_counts.get(o, 0) for o in context_ids)
            if total <= 0:
                return 0.5
            with_removed = sum(
                index.pair_counts.get((min(o, removed_uid), max(o, removed_uid)), 0)
                for o in context_ids
            ) if removed_uid else 0
            return max(0.0, (total - with_removed + alpha * 0.5) / (total + alpha))
        numerator = sum(
            index.pair_counts.get((min(candidate_uid, o), max(candidate_uid, o)), 0)
            for o in context_ids
        )
        denominator = sum(index.upgrade_counts.get(o, 0) for o in context_ids)
        return (numerator + alpha * prior) / (denominator + alpha)
    if candidate_uid is None:
        return 0.5
    total = max(1, index.total_weight)
    return (index.upgrade_counts.get(candidate_uid, 0) + alpha * prior) / (total + alpha)


def _standard_loadout_map(pilot_card: dict[str, Any], catalog: dict[str, Any]) -> dict[str, list[str]]:
    cards = catalog.get("upgrades") or {}
    grouped: dict[str, list[str]] = {}
    for uid in pilot_card.get("standard_loadout") or []:
        card = cards.get(uid)
        if not card:
            continue
        slot_key = slot_xws_key_for_upgrade(card)
        grouped.setdefault(slot_key, []).append(str(uid))
    return grouped


def _allowed_upgrades(
    pilot_card: dict[str, Any],
    catalog: dict[str, Any],
    forbidden: set[str],
    used_ids: set[str],
) -> list[tuple[str, dict[str, Any]]]:
    out: list[tuple[str, dict[str, Any]]] = []
    for uid, card in (catalog.get("upgrades") or {}).items():
        if not card.get("standard", False):
            continue
        if card.get("standard_loadout_only", False):
            continue
        if uid in forbidden or uid in used_ids:
            continue
        out.append((str(uid), card))
    return out


def refit_loadout(
    pilot_xws: str,
    original_upgrades: dict[str, list[str]] | tuple[tuple[str, tuple[str, ...]], ...] | LoadoutRecord,
    catalog: dict[str, Any] | None = None,
    snapshot: RecommenderSnapshot | None = None,
    *,
    exclude_cards: set[str] | None = None,
    config: RecommenderConfig | None = None,
    max_depth: int = 2,
    node_budget: int = 80,
) -> RefitResult | None:
    """Return the closest currently-legal loadout variation, or None.

    ``adapted_for_points`` is True when the returned loadout differs from the
    original (including Standard Loadout fixed-set drift).
    """
    catalog = catalog or get_catalog()
    cfg = config or get_config()
    forbidden = {str(x) for x in (exclude_cards or set())}
    pilots = catalog.get("pilots") or {}
    upgrades_catalog = catalog.get("upgrades") or {}
    pilot_card = pilots.get(str(pilot_xws))
    if not pilot_card or not pilot_card.get("standard", False):
        return None
    faction = str(pilot_card.get("faction") or "")

    if isinstance(original_upgrades, LoadoutRecord):
        original_map = original_upgrades.upgrades_dict()
    else:
        original_map = _map_from_pairs(_pairs_from_map(original_upgrades))

    if pilot_card.get("is_standard_loadout"):
        fixed_map = _standard_loadout_map(pilot_card, catalog)
        fixed_ids = {uid for uids in fixed_map.values() for uid in uids}
        original_ids = {uid for uids in original_map.values() for uid in uids}
        validation = validate_fragment(pilot_xws, fixed_map, catalog, faction=faction)
        if not validation.get("legal"):
            return None
        return RefitResult(
            upgrades=fixed_map,
            loadout_spent=0,
            adapted_for_points=fixed_ids != original_ids,
            signature=loadout_signature(pilot_xws, fixed_map),
        )

    baseline = validate_fragment(pilot_xws, original_map, catalog, faction=faction)
    if baseline.get("legal"):
        return RefitResult(
            upgrades=original_map,
            loadout_spent=int(baseline.get("loadout_spent") or _spent(original_map, catalog)),
            adapted_for_points=False,
            signature=loadout_signature(pilot_xws, original_map),
        )

    # Sanitize unknown / non-standard / SL-only / forbidden / duplicate names.
    pairs = _pairs_from_map(original_map)
    sanitized: list[tuple[str, str]] = []
    seen_names: set[str] = set()
    for slot, uid in pairs:
        card = upgrades_catalog.get(uid)
        if not card or not card.get("standard", False):
            continue
        if card.get("standard_loadout_only", False):
            continue
        if uid in forbidden:
            continue
        name_key = str(card.get("name") or uid).strip().casefold()
        if name_key in seen_names:
            continue
        seen_names.add(name_key)
        sanitized.append((slot, uid))

    sanitized_map = _map_from_pairs(sanitized)
    validation = validate_fragment(pilot_xws, sanitized_map, catalog, faction=faction)
    if validation.get("legal"):
        return RefitResult(
            upgrades=sanitized_map,
            loadout_spent=int(validation.get("loadout_spent") or _spent(sanitized_map, catalog)),
            adapted_for_points=True,
            signature=loadout_signature(pilot_xws, sanitized_map),
        )

    original_ids = [uid for _slot, uid in sanitized]
    original_id_set = set(original_ids)

    def is_legal(pairs_state: list[tuple[str, str]]) -> tuple[bool, dict[str, Any]]:
        state_map = _map_from_pairs(pairs_state)
        result = validate_fragment(pilot_xws, state_map, catalog, faction=faction)
        return bool(result.get("legal")), result

    def candidate_ops(
        pairs_state: list[tuple[str, str]],
    ) -> list[tuple[tuple[Any, ...], list[tuple[str, str]], float]]:
        used_ids = {uid for _slot, uid in pairs_state}
        allowed = _allowed_upgrades(pilot_card, catalog, forbidden, used_ids)
        ops: list[tuple[tuple[Any, ...], list[tuple[str, str]], float]] = []
        for index in range(len(pairs_state)):
            slot, removed_uid = pairs_state[index]
            others = pairs_state[:index] + pairs_state[index + 1 :]
            context = {uid for _s, uid in others}
            # Removal operation
            removal_p = conditional_probability(
                pilot_xws,
                None,
                context,
                snapshot,
                cfg,
                removed_uid=removed_uid,
            )
            ops.append(((removal_p, "~remove", removed_uid, index), others, removal_p))
            # Replacement operations (bounded by top conditional probability)
            scored: list[tuple[float, str, str, dict[str, Any]]] = []
            for cand_uid, card in allowed:
                if cand_uid == removed_uid:
                    continue
                p = conditional_probability(pilot_xws, cand_uid, context, snapshot, cfg)
                scored.append((p, cand_uid, slot, card))
            scored.sort(key=lambda item: (-item[0], item[1]))
            for p, cand_uid, _old_slot, card in scored[:24]:
                new_slot = _fallback_slot_key(card, slot)
                new_pairs = list(pairs_state)
                new_pairs[index] = (new_slot, cand_uid)
                ops.append(((p, cand_uid, removed_uid, index), new_pairs, p))
        ops.sort(key=lambda item: (-item[0][0], str(item[0][1]), str(item[0][2]), item[0][3]))
        return ops

    budget = [max(1, node_budget)]
    found: list[tuple[list[tuple[str, str]], dict[str, Any], float]] = []

    def search(pairs_state: list[tuple[str, str]], depth: int, last_prob: float) -> None:
        legal, result = is_legal(pairs_state)
        if legal:
            found.append((list(pairs_state), result, last_prob))
            return
        if depth <= 0 or budget[0] <= 0:
            return
        for _sort_key, new_pairs, prob in candidate_ops(pairs_state):
            if budget[0] <= 0:
                break
            budget[0] -= 1
            search(new_pairs, depth - 1, prob)
            if found:
                return

    search(sanitized, max_depth, 0.0)

    if not found:
        # Deterministic legal fallback: drop least-supported upgrades one by one.
        state = list(sanitized)
        while state:
            legal, result = is_legal(state)
            if legal:
                found.append((state, result, 0.0))
                break
            # choose removal with highest removal probability (most likely omitted)
            best_idx = 0
            best_key: tuple[Any, ...] | None = None
            for idx in range(len(state)):
                others = state[:idx] + state[idx + 1 :]
                context = {uid for _s, uid in others}
                p = conditional_probability(
                    pilot_xws,
                    None,
                    context,
                    snapshot,
                    cfg,
                    removed_uid=state[idx][1],
                )
                key = (round(p, 12), -idx)
                if best_key is None or key > best_key:
                    best_key = key
                    best_idx = idx
            state.pop(best_idx)
        if not found:
            legal, result = is_legal([])
            if legal:
                found.append(([], result, 0.0))
            else:
                return None

    best_pairs, best_result, _prob = found[0]
    best_map = _map_from_pairs(best_pairs)
    spent = int(best_result.get("loadout_spent") or _spent(best_map, catalog))
    return RefitResult(
        upgrades=best_map,
        loadout_spent=spent,
        adapted_for_points=True,
        signature=loadout_signature(pilot_xws, best_map),
    )
