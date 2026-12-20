"""Partial squad completion engine (meta_v1 + neural merge hooks).

Primary path is historical superset lookup over currently-legal snapshot
squads.  When fewer than ``count`` proposals are available, a bounded
synthesized completion fills the remainder (upgrade-complete partial pilots
from snapshot loadouts, then beam search for additional pilots).  Synthesized
squads carry zero evidence unless their canonical signature exactly exists in
the snapshot.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

from ..build.codec import parse_squad_input
from ..build.rules import slot_xws_key_for_upgrade
from .canonicalize import (
    canonical_squad_key,
    loadout_signature,
    normalize_card_refs,
    normalize_faction,
    squad_signature,
)
from .config import RecommenderConfig, config_fingerprint, get_config
from .errors import RecommenderError, validate_source_request
from .legality import (
    default_obstacles,
    get_catalog,
    points_revision,
    squad_to_xws,
    validate_fragment,
    validate_squad,
)
from .lists import excluded_by_mode
from .refitter import refit_loadout
from .schemas import (
    AddedDelta,
    AddedPilot,
    AddedUpgrade,
    CompleteRequest,
    CompleteResponse,
    CompletionProposal,
)
from .scoring import evidence_dict, score_stats, zero_evidence
from .snapshot import PilotLoadout, RecommenderSnapshot, StatsCounts, cache_bucket, get_snapshot

IGNORED_PARTIAL_CODES = {"min_ships", "min_points"}


@dataclass
class PartialState:
    faction: str
    pilots: list[dict[str, Any]]
    obstacles: list[str]
    obstacles_defaulted: bool
    adapted_for_points: bool
    points: int
    uncompletable: bool = False


def _upgrade_counter(upgrades: dict[str, list[str]] | None) -> Counter[str]:
    counter: Counter[str] = Counter()
    for uids in (upgrades or {}).values():
        for uid in uids or []:
            if uid:
                counter[str(uid)] += 1
    return counter


def _upgrade_card_set(upgrades: dict[str, list[str]] | None) -> frozenset[str]:
    return frozenset(_upgrade_counter(upgrades))


def _full_pilots_from_record(record: Any) -> list[dict[str, Any]]:
    pilots: list[dict[str, Any]] = []
    for pilot in record.pilots:
        if isinstance(pilot, PilotLoadout):
            pilots.append({"id": pilot.id, "ship": pilot.ship, "upgrades": pilot.upgrades_dict()})
        else:
            pilots.append(
                {
                    "id": str(pilot.get("id") or ""),
                    "ship": str(pilot.get("ship") or ""),
                    "upgrades": {
                        str(slot): [str(u) for u in (uids or []) if u]
                        for slot, uids in (pilot.get("upgrades") or {}).items()
                    },
                }
            )
    return pilots


def match_occurrences(
    partial_pilots: list[dict[str, Any]],
    full_pilots: list[dict[str, Any]],
) -> list[tuple[int, int]] | None:
    """Match partial pilot occurrences to full squad occurrences.

    Each partial occurrence must match a distinct full pilot with the same
    canonical id whose upgrades contain the partial upgrades (multiplicity
    aware).  Returns ``[(partial_idx, full_idx), ...]`` or None.
    """
    full_counters = [_upgrade_counter(p.get("upgrades")) for p in full_pilots]
    options: list[list[int]] = []
    for partial in partial_pilots:
        pinned = _upgrade_counter(partial.get("upgrades"))
        pid = str(partial.get("id") or "")
        opts = [
            idx
            for idx, full in enumerate(full_pilots)
            if str(full.get("id") or "") == pid and pinned <= full_counters[idx]
        ]
        if not opts:
            return None
        options.append(opts)
    order = sorted(range(len(partial_pilots)), key=lambda i: (len(options[i]), i))
    used: set[int] = set()
    assignment: dict[int, int] = {}

    def backtrack(position: int) -> bool:
        if position == len(order):
            return True
        partial_idx = order[position]
        for full_idx in options[partial_idx]:
            if full_idx in used:
                continue
            used.add(full_idx)
            assignment[partial_idx] = full_idx
            if backtrack(position + 1):
                return True
            used.remove(full_idx)
            del assignment[partial_idx]
        return False

    if not backtrack(0):
        return None
    return [(i, assignment[i]) for i in range(len(partial_pilots))]


def compute_added_delta(
    partial_pilots: list[dict[str, Any]],
    full_pilots: list[dict[str, Any]],
    matches: list[tuple[int, int]],
    *,
    obstacles_defaulted: bool,
) -> AddedDelta:
    matched_full = {full_idx for _partial_idx, full_idx in matches}
    added_pilots = [
        AddedPilot(id=str(full.get("id") or ""), ship=str(full.get("ship") or ""))
        for idx, full in enumerate(full_pilots)
        if idx not in matched_full
    ]
    match_by_full = {full_idx: partial_idx for partial_idx, full_idx in matches}
    added_upgrades: list[AddedUpgrade] = []
    for full_idx, full in enumerate(full_pilots):
        partial_idx = match_by_full.get(full_idx)
        remaining: Counter[tuple[str, str]] = Counter()
        if partial_idx is not None:
            partial = partial_pilots[partial_idx]
            for slot, uids in (partial.get("upgrades") or {}).items():
                for uid in uids or []:
                    remaining[(str(slot), str(uid))] += 1
        for slot in sorted((full.get("upgrades") or {}).keys()):
            for uid in (full.get("upgrades") or {}).get(slot) or []:
                key = (str(slot), str(uid))
                if remaining[key] > 0:
                    remaining[key] -= 1
                else:
                    added_upgrades.append(
                        AddedUpgrade(
                            pilot_id=str(full.get("id") or ""),
                            slot=str(slot),
                            upgrade_xws=str(uid),
                        )
                    )
    return AddedDelta(
        pilots=added_pilots,
        upgrades=added_upgrades,
        obstacles_defaulted=obstacles_defaulted,
    )


def _added_card_set(delta: AddedDelta) -> frozenset[str]:
    ids: set[str] = set()
    for pilot in delta.pilots:
        if pilot.id:
            ids.add(pilot.id)
    for upgrade in delta.upgrades:
        if upgrade.upgrade_xws:
            ids.add(upgrade.upgrade_xws)
    return frozenset(ids)


def _parse_partial(
    request: CompleteRequest,
    catalog: dict[str, Any],
    snapshot: RecommenderSnapshot,
    cfg: RecommenderConfig,
) -> PartialState:
    try:
        normalized = parse_squad_input(request.partial_squad_xws, catalog)
    except Exception as exc:
        raise RecommenderError(
            400,
            "invalid_partial_squad",
            f"Could not parse partial squad: {exc}",
        ) from exc

    pilots_catalog = catalog.get("pilots") or {}
    upgrades_catalog = catalog.get("upgrades") or {}
    obstacles_catalog = {
        str(entry.get("id")): entry
        for entry in (catalog.get("obstacles") or [])
        if isinstance(entry, dict) and entry.get("id")
    }

    errors: list[str] = []
    raw_pilots = normalized.get("pilots") or []
    if not isinstance(raw_pilots, list):
        raw_pilots = []
    if len(raw_pilots) > 8:
        return PartialState(
            faction=normalize_faction(normalized.get("faction")) or "",
            pilots=[],
            obstacles=[],
            obstacles_defaulted=False,
            adapted_for_points=False,
            points=0,
            uncompletable=True,
        )

    pilots: list[dict[str, Any]] = []
    pilot_factions: set[str] = set()
    total_points = 0
    for pilot in raw_pilots:
        pid = str(pilot.get("id") or "")
        card = pilots_catalog.get(pid)
        if not card or not card.get("standard", False):
            errors.append(f"unknown_or_nonstandard_pilot:{pid}")
            continue
        ship = str(pilot.get("ship") or card.get("ship") or "")
        if not ship:
            ship = str(card.get("ship") or "")
        if ship != str(card.get("ship") or ""):
            errors.append(f"ship_mismatch:{pid}")
            continue
        if ship not in (catalog.get("ships") or {}):
            errors.append(f"unknown_ship:{ship}")
            continue
        upgrades = {
            str(slot): [str(u) for u in (uids or []) if u]
            for slot, uids in (pilot.get("upgrades") or {}).items()
        }
        for uids in upgrades.values():
            for uid in uids:
                up_card = upgrades_catalog.get(uid)
                if not up_card or not up_card.get("standard", False):
                    errors.append(f"unknown_or_nonstandard_upgrade:{uid}")
        card_faction = normalize_faction(card.get("faction"))
        if card_faction:
            pilot_factions.add(card_faction)
        total_points += int(card.get("cost") or 0)
        pilots.append({"id": pid, "ship": ship, "upgrades": upgrades})

    raw_faction = str(normalized.get("faction") or "").strip()
    faction = normalize_faction(raw_faction)
    if raw_faction and not faction:
        errors.append(f"invalid_faction:{raw_faction}")
    if faction and pilot_factions and any(f != faction for f in pilot_factions):
        errors.append("faction_mismatch")
    if not faction:
        if len(pilot_factions) == 1:
            faction = next(iter(pilot_factions))
        elif len(pilot_factions) > 1:
            errors.append("mixed_faction")
        elif not pilots:
            errors.append("faction_required")

    raw_obstacles = normalized.get("obstacles") or []
    obstacles_defaulted = False
    obstacles: list[str]
    if not raw_obstacles:
        obstacles = default_obstacles(catalog)
        obstacles_defaulted = True
    else:
        obstacles = [str(o) for o in raw_obstacles]
        if len(obstacles) != 3 or len(set(obstacles)) != 3:
            errors.append("invalid_obstacles")
        else:
            for obstacle in obstacles:
                card = obstacles_catalog.get(obstacle)
                if not card or not card.get("standard", True):
                    errors.append(f"invalid_obstacle:{obstacle}")

    if errors:
        raise RecommenderError(
            400,
            "invalid_partial_squad",
            "Partial squad has invalid cards: " + ", ".join(sorted(set(errors))),
        )

    if len(pilots) > 8 or total_points > int(request.max_points):
        return PartialState(
            faction=faction,
            pilots=pilots,
            obstacles=obstacles,
            obstacles_defaulted=obstacles_defaulted,
            adapted_for_points=False,
            points=total_points,
            uncompletable=True,
        )

    adapted = False
    repaired: list[dict[str, Any]] = []
    for pilot in pilots:
        pid = pilot["id"]
        card = pilots_catalog.get(pid) or {}
        fragment = validate_fragment(pid, pilot["upgrades"], catalog, faction=faction)
        if fragment.get("legal"):
            repaired.append(pilot)
            continue
        refit = refit_loadout(
            pid,
            pilot["upgrades"],
            catalog,
            snapshot,
            exclude_cards=set(),
            config=cfg,
        )
        if refit is None:
            raise RecommenderError(
                400,
                "invalid_partial_squad",
                f"Could not repair loadout for {pid}: "
                + ", ".join(sorted({e.get("code") or "error" for e in fragment.get("errors") or []})),
            )
        adapted = True
        repaired.append(
            {
                "id": pid,
                "ship": pilot["ship"],
                "upgrades": {
                    str(slot): [str(u) for u in (uids or []) if u]
                    for slot, uids in (refit.upgrades or {}).items()
                },
            }
        )

    return PartialState(
        faction=faction,
        pilots=repaired,
        obstacles=obstacles,
        obstacles_defaulted=obstacles_defaulted,
        adapted_for_points=adapted,
        points=total_points,
    )


@dataclass
class _MetaCandidate:
    proposal: CompletionProposal
    score: float
    added_count: int
    preferred: bool
    xws_input: dict[str, Any] | None = None


def _materialize_proposals(chosen: list[_MetaCandidate], catalog: dict[str, Any]) -> None:
    """Build XWS only for proposals that actually made the response page."""
    for candidate in chosen:
        if candidate.xws_input is not None:
            candidate.proposal.xws = squad_to_xws(candidate.xws_input, catalog)


@dataclass
class _HistoricalFinal:
    squad_idx: int
    full_pilots: list[dict[str, Any]]
    matches: list[tuple[int, int]]
    signature: str
    added_count: int
    preferred: bool
    score: float


def _historical_candidates(
    partial: PartialState,
    request: CompleteRequest,
    snapshot: RecommenderSnapshot,
    catalog: dict[str, Any],
    cfg: RecommenderConfig,
    excluded: frozenset[str],
    exclude_mode: str,
    *,
    max_results: int | None = None,
) -> list[_MetaCandidate]:
    partial_key = _fast_squad_key(partial.faction, partial.obstacles, partial.pilots)
    cache_key = (
        partial_key,
        bool(partial.obstacles_defaulted),
        int(request.max_points),
        tuple(sorted(excluded)),
        str(exclude_mode),
        config_fingerprint(cfg),
        id(catalog),
    )
    ranked_bucket = cache_bucket(snapshot, "historical_finals", max_size=64)
    ranked = ranked_bucket.get(cache_key)
    if ranked is None:
        partial_pilots = partial.pilots
        distinct_pids = {p["id"] for p in partial_pilots}
        if distinct_pids:
            candidate_indices: set[int] | None = None
            for pid in sorted(distinct_pids):
                postings = snapshot.squads_by_pilot.get(pid)
                if not postings:
                    candidate_indices = set()
                    break
                postings_set = set(postings)
                candidate_indices = postings_set if candidate_indices is None else (candidate_indices & postings_set)
                if not candidate_indices:
                    break
        else:
            candidate_indices = None

        if candidate_indices is not None and not candidate_indices:
            ranked = []
        else:
            faction_indices = set(snapshot.squads_by_faction.get(partial.faction, ()))
            if candidate_indices is None:
                candidate_indices = faction_indices
            else:
                candidate_indices &= faction_indices
            if not candidate_indices:
                ranked = []
            else:
                matches_bucket = cache_bucket(snapshot, "match_occurrences", max_size=200000)
                summary_bucket = cache_bucket(snapshot, "delta_summary", max_size=200000)
                signature_bucket = cache_bucket(snapshot, "squad_signature", max_size=200000)
                out_finals: list[_HistoricalFinal] = []
                for idx in sorted(candidate_indices)[: max(1, cfg.complete_max_candidates * 10)]:
                    squad = snapshot.squads[idx]
                    if squad.faction != partial.faction:
                        continue
                    if not (46 <= int(squad.points) <= int(request.max_points)):
                        continue
                    full_pilots = _full_pilots_from_record(squad)
                    match_key = (partial_key, "hist", squad.signature)
                    if match_key in matches_bucket:
                        matches = matches_bucket[match_key]
                    else:
                        matches = match_occurrences(partial_pilots, full_pilots)
                        matches_bucket[match_key] = matches
                    if matches is None:
                        continue
                    summary = summary_bucket.get(match_key)
                    if summary is None:
                        added_count, added_cards = _delta_summary(partial_pilots, full_pilots, matches)
                        summary = (added_count, added_cards)
                        summary_bucket[match_key] = summary
                    else:
                        added_count, added_cards = summary
                    if excluded_by_mode(added_cards, excluded, exclude_mode):
                        continue
                    output_obstacles = list(partial.obstacles if partial.obstacles else squad.obstacles)
                    sig_key = ("hist", squad.signature, tuple(output_obstacles))
                    signature = signature_bucket.get(sig_key)
                    if signature is None:
                        signature = squad_signature(squad.faction, output_obstacles, full_pilots)
                        signature_bucket[sig_key] = signature
                    score = score_stats(squad.stats.as_dict(), cfg)
                    out_finals.append(
                        _HistoricalFinal(
                            squad_idx=idx,
                            full_pilots=full_pilots,
                            matches=matches,
                            signature=signature,
                            added_count=added_count,
                            preferred=int(squad.points) >= cfg.complete_min_points,
                            score=float(score),
                        )
                    )
                out_finals.sort(
                    key=lambda c: (-round(c.score, 12), c.added_count, c.signature)
                )
                ranked = out_finals
        ranked_bucket[cache_key] = ranked

    preferred = [f for f in ranked if f.preferred]
    fallback = [f for f in ranked if not f.preferred]
    limit = int(max_results) if max_results is not None else 10**9
    seen_signatures: set[str] = set()
    out: list[_MetaCandidate] = []
    for final in preferred + fallback:
        if final.signature in seen_signatures:
            continue
        seen_signatures.add(final.signature)
        squad = snapshot.squads[final.squad_idx]
        delta = compute_added_delta(
            partial.pilots,
            final.full_pilots,
            final.matches,
            obstacles_defaulted=partial.obstacles_defaulted,
        )
        stats_dict = squad.stats.as_dict()
        score = score_stats(stats_dict, cfg)
        evidence = evidence_dict(stats_dict, cfg)
        output_obstacles = list(partial.obstacles if partial.obstacles else squad.obstacles)
        xws_input = {
            "faction": squad.faction,
            "name": "",
            "pilots": final.full_pilots,
            "obstacles": output_obstacles,
        }
        proposal = CompletionProposal(
            signature=final.signature,
            source="meta_v1",
            xws={},
            points=int(squad.points),
            added=delta,
            adapted_for_points=bool(partial.adapted_for_points),
            evidence=evidence,
            neural_meta=None,
        )
        out.append(
            _MetaCandidate(
                proposal=proposal,
                score=final.score,
                added_count=final.added_count,
                preferred=final.preferred,
                xws_input=xws_input,
            )
        )
        if len(out) >= limit:
            break
    return out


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


def _ranked_loadouts(
    pid: str,
    snapshot: RecommenderSnapshot,
    cfg: RecommenderConfig,
) -> list[tuple[Any, float]]:
    key = (pid, config_fingerprint(cfg))
    bucket = cache_bucket(snapshot, "ranked_loadouts", max_size=1024)
    cached = bucket.get(key)
    if cached is None:
        records = snapshot.loadouts_by_pilot.get(pid, ())
        cached = sorted(
            (
                (record, float(score_stats(record.stats.as_dict(), cfg)))
                for record in records
            ),
            key=lambda item: (-round(item[1], 12), item[0].signature),
        )
        bucket[key] = cached
    return cached


def _loadout_options_for_pilot(
    pid: str,
    faction: str,
    snapshot: RecommenderSnapshot,
    catalog: dict[str, Any],
    cfg: RecommenderConfig,
    excluded: frozenset[str],
    exclude_mode: str,
) -> list[tuple[dict[str, list[str]], float, str]]:
    pilot_card = (catalog.get("pilots") or {}).get(pid) or {}
    options: list[tuple[dict[str, list[str]], float, str]] = []
    seen: set[str] = set()
    if pilot_card.get("is_standard_loadout"):
        fixed = _standard_loadout_map(pilot_card, catalog)
        sig = loadout_signature(pid, fixed)
        if validate_fragment(pid, fixed, catalog, faction=faction).get("legal"):
            options.append((fixed, 0.5, sig))
        return options

    for record, record_score in _ranked_loadouts(pid, snapshot, cfg):
        if not record.fragment_legal:
            continue
        if exclude_mode == "any" and excluded and set(record.upgrade_ids) & excluded:
            continue
        if record.signature in seen:
            continue
        seen.add(record.signature)
        options.append((record.upgrades_dict(), record_score, record.signature))
        if len(options) >= 4:
            break
    empty_key = (pid, faction, id(catalog))
    empty_bucket = cache_bucket(snapshot, "empty_fragment_legal", max_size=2048)
    empty_ok = empty_bucket.get(empty_key)
    if empty_ok is None:
        empty_ok = bool(validate_fragment(pid, {}, catalog, faction=faction).get("legal"))
        empty_bucket[empty_key] = empty_ok
    if empty_ok:
        sig = loadout_signature(pid, {})
        if sig not in seen:
            options.append(({}, score_stats(StatsCounts().as_dict(), cfg), sig))
    return options


def _pilot_score_map(
    faction: str,
    snapshot: RecommenderSnapshot,
    cfg: RecommenderConfig,
) -> dict[str, float]:
    key = (faction, config_fingerprint(cfg))
    bucket = cache_bucket(snapshot, "pilot_score_map", max_size=32)
    cached = bucket.get(key)
    if cached is not None:
        return cached
    stats_by_pilot: dict[str, StatsCounts] = {}
    for idx in snapshot.squads_by_faction.get(faction, ()):
        squad = snapshot.squads[idx]
        for pid in set(squad.pilot_ids):
            existing = stats_by_pilot.get(pid)
            stats_by_pilot[pid] = squad.stats if existing is None else existing + squad.stats
    result = {
        pid: float(score_stats(stats.as_dict(), cfg))
        for pid, stats in stats_by_pilot.items()
    }
    bucket[key] = result
    return result


@dataclass
class _SynthesizedState:
    pilots: list[dict[str, Any]]
    points: int
    pilot_score: float
    added_pilots: int
    key: tuple[Any, ...]


def _fast_squad_key(
    faction: str,
    obstacles: list[str],
    pilots: list[dict[str, Any]],
) -> tuple[Any, ...]:
    entries = []
    for pilot in pilots:
        upgrades = tuple(
            sorted(
                (str(slot), tuple(str(u) for u in (uids or []) if u))
                for slot, uids in (pilot.get("upgrades") or {}).items()
                if uids
            )
        )
        entries.append((str(pilot.get("id") or ""), str(pilot.get("ship") or ""), upgrades))
    entries.sort()
    return (str(faction or ""), tuple(str(o) for o in obstacles), tuple(entries))


def _validate_squad_cached(
    snapshot: RecommenderSnapshot,
    catalog: dict[str, Any],
    squad: dict[str, Any],
    key: tuple[Any, ...],
) -> tuple[bool, tuple[str, ...]]:
    """Cache ``(legal, non-ignored error codes)`` for synthesized squads."""
    cache_key = (id(catalog), key)
    bucket = cache_bucket(snapshot, "squad_validation", max_size=200000)
    cached = bucket.get(cache_key)
    if cached is not None:
        return cached
    validation = validate_squad(squad, catalog)
    bad_codes = tuple(
        sorted(
            {
                str(err.get("code") or "error")
                for err in validation.get("errors") or []
                if err.get("code") not in IGNORED_PARTIAL_CODES
            }
        )
    )
    result = (bool(validation.get("legal")), bad_codes)
    bucket[cache_key] = result
    return result


@dataclass
class _SynthFinal:
    state: _SynthesizedState
    full_pilots: list[dict[str, Any]]
    matches: list[tuple[int, int]]
    signature: str
    added_count: int
    preferred: bool
    average_score: float


def _delta_summary(
    partial_pilots: list[dict[str, Any]],
    full_pilots: list[dict[str, Any]],
    matches: list[tuple[int, int]],
) -> tuple[int, frozenset[str]]:
    """Lightweight delta count/card-set without building Pydantic models."""
    matched_full = {full_idx for _partial_idx, full_idx in matches}
    added_pilot_ids = [
        str(full.get("id") or "")
        for idx, full in enumerate(full_pilots)
        if idx not in matched_full
    ]
    match_by_full = {full_idx: partial_idx for partial_idx, full_idx in matches}
    added_cards: set[str] = {pid for pid in added_pilot_ids if pid}
    added_upgrades = 0
    for full_idx, full in enumerate(full_pilots):
        partial_idx = match_by_full.get(full_idx)
        remaining: Counter[tuple[str, str]] = Counter()
        if partial_idx is not None:
            partial = partial_pilots[partial_idx]
            for slot, uids in (partial.get("upgrades") or {}).items():
                for uid in uids or []:
                    remaining[(str(slot), str(uid))] += 1
        for slot in sorted((full.get("upgrades") or {}).keys()):
            for uid in (full.get("upgrades") or {}).get(slot) or []:
                key = (str(slot), str(uid))
                if remaining[key] > 0:
                    remaining[key] -= 1
                else:
                    added_upgrades += 1
                    if uid:
                        added_cards.add(str(uid))
    return len(added_pilot_ids) + added_upgrades, frozenset(added_cards)


def _compute_synthesized_finals(
    partial: PartialState,
    request: CompleteRequest,
    snapshot: RecommenderSnapshot,
    catalog: dict[str, Any],
    cfg: RecommenderConfig,
    excluded: frozenset[str],
    exclude_mode: str,
    partial_key: tuple[Any, ...],
) -> list[_SynthFinal]:
    pilots_catalog = catalog.get("pilots") or {}
    pilot_scores = _pilot_score_map(partial.faction, snapshot, cfg)
    base_pilot_score = sum(float(pilot_scores.get(p["id"], 0.5)) for p in partial.pilots)

    # Upgrade-complete existing partial pilots with legal snapshot configs
    # that are supersets of the pinned partial upgrades.
    base_variants: list[tuple[list[dict[str, Any]], float]] = [(partial.pilots, base_pilot_score)]
    for idx, pilot in enumerate(partial.pilots):
        pid = pilot["id"]
        pinned = _upgrade_counter(pilot["upgrades"])
        if not pinned:
            continue
        alternatives: list[tuple[float, str, dict[str, list[str]]]] = []
        for record, record_score in _ranked_loadouts(pid, snapshot, cfg):
            if not record.fragment_legal:
                continue
            if not (pinned <= Counter(record.upgrade_ids)):
                continue
            upgrades = record.upgrades_dict()
            if upgrades == pilot["upgrades"]:
                continue
            added_upgrades = frozenset(set(record.upgrade_ids) - set(pinned.elements()))
            if excluded_by_mode(added_upgrades, excluded, exclude_mode):
                continue
            alternatives.append((record_score, record.signature, upgrades))
        for _score, _sig, upgrades in alternatives[:2]:
            variant = [dict(p, upgrades={s: list(u) for s, u in p["upgrades"].items()}) for p in partial.pilots]
            variant[idx] = {"id": pid, "ship": pilot["ship"], "upgrades": upgrades}
            base_variants.append((variant, base_pilot_score))

    # Candidate pilot occurrences for this faction, ranked by aggregated pilot score.
    candidate_options: list[tuple[float, str, str, list[tuple[dict[str, list[str]], float, str]]]] = []
    for pid, score in pilot_scores.items():
        card = pilots_catalog.get(pid)
        if not card or not card.get("standard", False):
            continue
        if normalize_faction(card.get("faction")) != partial.faction:
            continue
        if exclude_mode == "any" and excluded and pid in excluded:
            continue
        options = _loadout_options_for_pilot(
            pid, partial.faction, snapshot, catalog, cfg, excluded, exclude_mode
        )
        if not options:
            continue
        candidate_options.append((float(score), pid, str(card.get("ship") or ""), options))
    candidate_options.sort(key=lambda item: (-round(item[0], 12), item[1]))
    candidate_options = candidate_options[:24]

    def make_key(pilots: list[dict[str, Any]]) -> tuple[Any, ...]:
        return _fast_squad_key(partial.faction, partial.obstacles, pilots)

    finals: dict[tuple[Any, ...], _SynthesizedState] = {}
    beam: dict[tuple[Any, ...], _SynthesizedState] = {}

    def maybe_record(state: _SynthesizedState) -> None:
        if len(state.pilots) < 3:
            return
        if not (46 <= state.points <= int(request.max_points)):
            return
        legal, _bad = _validate_squad_cached(
            snapshot,
            catalog,
            {"faction": partial.faction, "pilots": state.pilots, "obstacles": partial.obstacles},
            state.key,
        )
        if not legal:
            return
        existing = finals.get(state.key)
        if existing is None or (-round(state.pilot_score, 12), state.added_pilots, state.key) > (
            -round(existing.pilot_score, 12),
            existing.added_pilots,
            existing.key,
        ):
            finals[state.key] = state

    for variant_pilots, variant_score in base_variants[:12]:
        points = sum(int((pilots_catalog.get(p["id"]) or {}).get("cost") or 0) for p in variant_pilots)
        if points > int(request.max_points):
            continue
        state = _SynthesizedState(
            pilots=variant_pilots,
            points=points,
            pilot_score=variant_score,
            added_pilots=0,
            key=make_key(variant_pilots),
        )
        if state.key not in beam:
            beam[state.key] = state
        maybe_record(state)

    beam_width = 12
    expansions = 0
    max_expansions = 2500
    while beam and expansions < max_expansions:
        next_beam: dict[tuple[Any, ...], _SynthesizedState] = {}
        progressed = False
        for state in sorted(beam.values(), key=lambda s: (-round(s.pilot_score, 12), s.added_pilots, s.key)):
            if len(state.pilots) >= 8:
                continue
            for pilot_score, pid, ship, loadout_options in candidate_options:
                expansions += 1
                if expansions > max_expansions:
                    break
                card = pilots_catalog.get(pid) or {}
                cost = int(card.get("cost") or 0)
                if state.points + cost > int(request.max_points):
                    continue
                chosen = None
                chosen_key: tuple[Any, ...] | None = None
                for upgrades, _loadout_score, _sig in loadout_options[:4]:
                    new_pilots = state.pilots + [{"id": pid, "ship": ship, "upgrades": upgrades}]
                    key = make_key(new_pilots)
                    _legal, bad_codes = _validate_squad_cached(
                        snapshot,
                        catalog,
                        {
                            "faction": partial.faction,
                            "pilots": new_pilots,
                            "obstacles": partial.obstacles,
                        },
                        key,
                    )
                    if bad_codes:
                        continue
                    chosen = new_pilots
                    chosen_key = key
                    break
                if chosen is None or chosen_key is None:
                    continue
                progressed = True
                key = chosen_key
                candidate_state = _SynthesizedState(
                    pilots=chosen,
                    points=state.points + cost,
                    pilot_score=state.pilot_score + pilot_score,
                    added_pilots=state.added_pilots + 1,
                    key=key,
                )
                existing = next_beam.get(key)
                if existing is None or (-round(candidate_state.pilot_score, 12), candidate_state.added_pilots, key) > (
                    -round(existing.pilot_score, 12),
                    existing.added_pilots,
                    existing.key,
                ):
                    next_beam[key] = candidate_state
                maybe_record(candidate_state)
            if expansions > max_expansions:
                break
        if not progressed:
            break
        ordered = sorted(
            next_beam.values(),
            key=lambda s: (-round(s.pilot_score, 12), s.added_pilots, s.key),
        )
        beam = {s.key: s for s in ordered[:beam_width]}

    signature_bucket = cache_bucket(snapshot, "squad_signature", max_size=200000)
    matches_bucket = cache_bucket(snapshot, "match_occurrences", max_size=200000)
    summary_bucket = cache_bucket(snapshot, "delta_summary", max_size=200000)
    out: list[_SynthFinal] = []
    for state in finals.values():
        full_pilots = state.pilots
        match_key = (partial_key, state.key)
        if match_key in matches_bucket:
            matches = matches_bucket[match_key]
        else:
            matches = match_occurrences(partial.pilots, full_pilots)
            matches_bucket[match_key] = matches
        if matches is None:
            continue
        summary = summary_bucket.get(match_key)
        if summary is None:
            added_count, added_cards = _delta_summary(partial.pilots, full_pilots, matches)
            summary = (added_count, added_cards)
            summary_bucket[match_key] = summary
        else:
            added_count, added_cards = summary
        if excluded_by_mode(added_cards, excluded, exclude_mode):
            continue
        signature = signature_bucket.get(state.key)
        if signature is None:
            signature = squad_signature(partial.faction, partial.obstacles, full_pilots)
            signature_bucket[state.key] = signature
        average_score = float(state.pilot_score) / max(1, len(full_pilots))
        out.append(
            _SynthFinal(
                state=state,
                full_pilots=full_pilots,
                matches=matches,
                signature=signature,
                added_count=added_count,
                preferred=int(state.points) >= cfg.complete_min_points,
                average_score=average_score,
            )
        )
    out.sort(key=lambda c: (-round(c.average_score, 12), c.added_count, c.signature))
    return out


def _synthesized_candidates(
    partial: PartialState,
    request: CompleteRequest,
    snapshot: RecommenderSnapshot,
    catalog: dict[str, Any],
    cfg: RecommenderConfig,
    excluded: frozenset[str],
    exclude_mode: str,
    *,
    existing_signatures: set[str] | None = None,
    max_results: int | None = None,
) -> list[_MetaCandidate]:
    if int(request.max_points) < 46:
        return []
    partial_key = _fast_squad_key(partial.faction, partial.obstacles, partial.pilots)
    cache_key = (
        partial_key,
        int(request.max_points),
        tuple(sorted(excluded)),
        str(exclude_mode),
        config_fingerprint(cfg),
        id(catalog),
    )
    ranked_bucket = cache_bucket(snapshot, "synthesized_finals", max_size=64)
    ranked = ranked_bucket.get(cache_key)
    if ranked is None:
        ranked = _compute_synthesized_finals(
            partial, request, snapshot, catalog, cfg, excluded, exclude_mode, partial_key
        )
        ranked_bucket[cache_key] = ranked

    existing = existing_signatures or set()
    limit = int(max_results) if max_results is not None else 10**9
    preferred = [f for f in ranked if f.preferred]
    fallback = [f for f in ranked if not f.preferred]
    out: list[_MetaCandidate] = []
    for final in preferred + fallback:
        if final.signature in existing:
            continue
        delta = compute_added_delta(
            partial.pilots,
            final.full_pilots,
            final.matches,
            obstacles_defaulted=partial.obstacles_defaulted,
        )
        snapshot_idx = snapshot.squad_by_signature.get(final.signature)
        if snapshot_idx is not None:
            evidence = evidence_dict(snapshot.squads[snapshot_idx].stats.as_dict(), cfg)
        else:
            evidence = zero_evidence()
        xws_input = {
            "faction": partial.faction,
            "name": "",
            "pilots": final.full_pilots,
            "obstacles": list(partial.obstacles),
        }
        proposal = CompletionProposal(
            signature=final.signature,
            source="meta_v1",
            xws={},
            points=int(final.state.points),
            added=delta,
            adapted_for_points=bool(partial.adapted_for_points),
            evidence=evidence,
            neural_meta=None,
        )
        out.append(
            _MetaCandidate(
                proposal=proposal,
                score=final.average_score,
                added_count=final.added_count,
                preferred=final.preferred,
                xws_input=xws_input,
            )
        )
        if len(out) >= limit:
            break
    return out


def _neural_completion_candidates(
    partial: PartialState,
    request: CompleteRequest,
    snapshot: RecommenderSnapshot,
    catalog: dict[str, Any],
    cfg: RecommenderConfig,
    excluded: frozenset[str],
    exclude_mode: str,
    provider: Any,
) -> list[_MetaCandidate]:
    if provider is None:
        return []
    out: list[_MetaCandidate] = []
    for entry in provider.completion_entries(catalog, snapshot):
        full_pilots = _full_pilots_from_record(entry)
        if entry.faction != partial.faction:
            continue
        matches = match_occurrences(partial.pilots, full_pilots)
        if matches is None:
            continue
        output_squad = {
            "faction": partial.faction,
            "name": "",
            "pilots": full_pilots,
            "obstacles": list(partial.obstacles),
        }
        validation = validate_squad(output_squad, catalog)
        if not validation.get("legal"):
            continue
        points = int(validation.get("points") or 0)
        if not (46 <= points <= int(request.max_points)):
            continue
        delta = compute_added_delta(
            partial.pilots,
            full_pilots,
            matches,
            obstacles_defaulted=partial.obstacles_defaulted,
        )
        added_cards = _added_card_set(delta)
        if excluded_by_mode(added_cards, excluded, exclude_mode):
            continue
        signature = squad_signature(partial.faction, list(partial.obstacles), full_pilots)
        snapshot_idx = snapshot.squad_by_signature.get(signature)
        if snapshot_idx is not None:
            evidence = evidence_dict(snapshot.squads[snapshot_idx].stats.as_dict(), cfg)
        else:
            evidence = zero_evidence()
        proposal = CompletionProposal(
            signature=signature,
            source="neural_v2",
            xws=squad_to_xws(output_squad, catalog),
            points=points,
            added=delta,
            adapted_for_points=bool(partial.adapted_for_points or entry.adapted_for_points),
            evidence=evidence,
            neural_meta=entry.neural_meta,
        )
        out.append(
            _MetaCandidate(
                proposal=proposal,
                score=float(entry.score),
                added_count=len(delta.pilots) + len(delta.upgrades),
                preferred=int(entry.points) >= cfg.complete_min_points,
            )
        )
    out.sort(key=lambda c: (-round(c.score, 12), c.added_count, c.proposal.signature))
    return out


def complete_squad(
    request: CompleteRequest,
    *,
    snapshot: RecommenderSnapshot | None = None,
    catalog: dict[str, Any] | None = None,
    config: RecommenderConfig | None = None,
    neural_provider: Any = None,
) -> CompleteResponse:
    validate_source_request(request)
    cfg = config or get_config()
    catalog = catalog or get_catalog()
    if snapshot is None:
        try:
            snapshot = get_snapshot(config=cfg)
        except Exception as exc:
            raise RecommenderError(503, "snapshot_unavailable", "Recommender snapshot is unavailable.") from exc

    partial = _parse_partial(request, catalog, snapshot, cfg)
    if partial.uncompletable:
        return CompleteResponse(points_revision=points_revision(catalog), proposals=[])

    excluded = frozenset(normalize_card_refs(list(request.exclude_cards or []), catalog))
    exclude_mode = str(request.exclude_mode or "any")
    source_filter = request.source_filter or "all"
    include_meta = source_filter != "neural_v2"
    include_neural = bool(request.include_experimental) and source_filter != "meta_v1"

    meta_candidates: list[_MetaCandidate] = []
    if include_meta:
        historical = _historical_candidates(
            partial,
            request,
            snapshot,
            catalog,
            cfg,
            excluded,
            exclude_mode,
            max_results=int(request.count),
        )
        preferred = [c for c in historical if c.preferred]
        fallback = [c for c in historical if not c.preferred]
        selected: list[_MetaCandidate] = []
        seen: set[str] = set()
        for candidate in preferred + fallback:
            if candidate.proposal.signature in seen:
                continue
            seen.add(candidate.proposal.signature)
            selected.append(candidate)
            if len(selected) >= int(request.count):
                break
        meta_candidates = selected
        if len(meta_candidates) < int(request.count):
            needed = int(request.count) - len(meta_candidates)
            seen = {c.proposal.signature for c in meta_candidates}
            synthesized = _synthesized_candidates(
                partial,
                request,
                snapshot,
                catalog,
                cfg,
                excluded,
                exclude_mode,
                existing_signatures=seen,
                max_results=needed,
            )
            meta_candidates.extend(synthesized[:needed])

    neural_candidates: list[_MetaCandidate] = []
    if include_neural and neural_provider is not None:
        neural_candidates = _neural_completion_candidates(
            partial, request, snapshot, catalog, cfg, excluded, exclude_mode, neural_provider
        )

    if source_filter == "neural_v2":
        chosen = neural_candidates[: int(request.count)]
    elif neural_candidates:
        meta_sigs = {c.proposal.signature for c in meta_candidates}
        combined = list(meta_candidates)
        for candidate in neural_candidates:
            if candidate.proposal.signature in meta_sigs:
                continue
            combined.append(candidate)
        combined.sort(
            key=lambda c: (
                -round(c.score, 12),
                c.added_count,
                c.proposal.signature,
            )
        )
        chosen = combined[: int(request.count)]
    else:
        chosen = meta_candidates[: int(request.count)]

    _materialize_proposals(chosen, catalog)
    return CompleteResponse(
        points_revision=points_revision(catalog),
        proposals=[c.proposal for c in chosen],
    )
