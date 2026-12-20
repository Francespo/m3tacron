"""Loadout recommendation engine (meta_v1 + MMR + budget refitter)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..build.codec import parse_squad_input
from ..build.rules import slot_xws_key_for_upgrade
from .canonicalize import (
    canonical_upgrade_ids,
    get_card_resolver,
    loadout_signature,
    normalize_card_refs,
    normalize_faction,
)
from .config import RecommenderConfig, config_fingerprint, get_config
from .diversity import select_mmr
from .errors import RecommenderError, validate_source_request
from .legality import (
    default_obstacles,
    get_catalog,
    points_revision,
    validate_fragment,
    validate_squad,
)
from .refitter import refit_loadout
from .schemas import LoadoutProposal, LoadoutRequest, LoadoutResponse
from .scoring import eb_win_rate, evidence_dict, score_stats, zero_evidence
from .snapshot import LoadoutRecord, RecommenderSnapshot, StatsCounts, cache_bucket, get_snapshot

INCOMPLETE_CONTEXT_CODES = {
    "min_ships",
    "min_points",
    "obstacles_count",
    "unknown_obstacle",
    "duplicate_obstacle",
    "obstacle_not_standard",
}


@dataclass
class LoadoutCandidate:
    signature: str
    source_signature: str
    pilot_xws: str
    upgrades: dict[str, list[str]]
    loadout_spent: int
    adapted_for_points: bool
    stats: Any
    score: float
    upgrade_set: frozenset[str]
    card_set: frozenset[str]
    evidence: dict[str, Any]
    source: str = "meta_v1"
    neural_meta: dict[str, Any] | None = None


def _flatten_ids(upgrades: dict[str, list[str]]) -> tuple[str, ...]:
    ids: list[str] = []
    for uids in upgrades.values():
        for uid in uids or []:
            if uid:
                ids.append(str(uid))
    return tuple(sorted(ids))


def _error_key(err: dict[str, Any]) -> tuple[Any, ...]:
    return (
        err.get("code"),
        err.get("card_id") or "",
        err.get("pilot_index"),
        err.get("path") or "",
    )


def _parse_context_squad(
    raw: Any,
    pilot_xws: str,
    pilot_faction: str,
    catalog: dict[str, Any],
) -> tuple[list[dict[str, Any]], str] | None:
    """Normalize current_squad_xws and remove the target pilot occurrence."""
    if raw is None:
        return None
    try:
        normalized = parse_squad_input(raw, catalog)
    except Exception as exc:
        raise RecommenderError(400, "invalid_current_squad", f"Could not parse current squad: {exc}") from exc
    faction = normalize_faction(normalized.get("faction")) or pilot_faction
    if faction and pilot_faction and faction != pilot_faction:
        raise RecommenderError(
            400,
            "faction_mismatch",
            f"Pilot {pilot_xws} is {pilot_faction}, squad is {faction}.",
        )
    pilots = [
        {
            "id": str(p.get("id") or ""),
            "ship": str(p.get("ship") or ""),
            "upgrades": {
                str(slot): [str(u) for u in (uids or []) if u]
                for slot, uids in (p.get("upgrades") or {}).items()
            },
        }
        for p in (normalized.get("pilots") or [])
    ]
    removed = False
    context_pilots: list[dict[str, Any]] = []
    for pilot in pilots:
        if not removed and pilot["id"] == pilot_xws:
            removed = True
            continue
        context_pilots.append(pilot)
    return context_pilots, faction


def _context_key(context_pilots: list[dict[str, Any]], faction: str) -> tuple[Any, ...]:
    return (
        str(faction or ""),
        tuple(
            (
                str(pilot.get("id") or ""),
                str(pilot.get("ship") or ""),
                tuple(
                    (str(slot), tuple(str(u) for u in (uids or []) if u))
                    for slot, uids in sorted((pilot.get("upgrades") or {}).items())
                ),
            )
            for pilot in context_pilots
        ),
    )


def _excluded_by_mode(card_set: frozenset[str], excluded: set[str], mode: str) -> bool:
    if not excluded:
        return False
    if mode == "all":
        return excluded.issubset(card_set)
    return bool(card_set & excluded)


def _build_candidate(
    *,
    pilot_xws: str,
    upgrades: dict[str, list[str]],
    loadout_spent: int,
    adapted_for_points: bool,
    signature: str,
    source_signature: str,
    stats: StatsCounts,
    cfg: RecommenderConfig,
) -> LoadoutCandidate:
    ids = _flatten_ids(upgrades)
    card_set = frozenset({pilot_xws, *ids})
    stats_dict = stats.as_dict()
    return LoadoutCandidate(
        signature=signature,
        source_signature=source_signature,
        pilot_xws=pilot_xws,
        upgrades=upgrades,
        loadout_spent=loadout_spent,
        adapted_for_points=adapted_for_points,
        stats=stats,
        score=score_stats(stats_dict, cfg),
        upgrade_set=frozenset(ids),
        card_set=card_set,
        evidence=evidence_dict(stats_dict, cfg),
    )


def _legal_candidates_for_pilot(
    pilot_xws: str,
    records: tuple[LoadoutRecord, ...],
    snapshot: RecommenderSnapshot,
    catalog: dict[str, Any],
    cfg: RecommenderConfig,
) -> dict[str, LoadoutCandidate]:
    key = (pilot_xws, config_fingerprint(cfg), id(catalog))
    bucket = cache_bucket(snapshot, "loadout_legal", max_size=512)
    mapping = bucket.get(key)
    if mapping is None:
        mapping = {}
        for record in records:
            if not record.fragment_legal:
                continue
            mapping[record.signature] = _build_candidate(
                pilot_xws=pilot_xws,
                upgrades=record.upgrades_dict(),
                loadout_spent=record.loadout_spent,
                adapted_for_points=False,
                signature=record.signature,
                source_signature=record.signature,
                stats=record.stats,
                cfg=cfg,
            )
        bucket[key] = mapping
    return mapping


def _refit_candidate(
    record: LoadoutRecord,
    pilot_xws: str,
    snapshot: RecommenderSnapshot,
    catalog: dict[str, Any],
    cfg: RecommenderConfig,
    forbidden: set[str],
    records_by_signature: dict[str, LoadoutRecord],
) -> LoadoutCandidate | None:
    key = (
        pilot_xws,
        record.signature,
        tuple(sorted(forbidden)),
        config_fingerprint(cfg),
        id(catalog),
    )
    bucket = cache_bucket(snapshot, "loadout_refit", max_size=100000)
    if key in bucket:
        return bucket[key]
    refit = refit_loadout(
        pilot_xws,
        record,
        catalog,
        snapshot,
        exclude_cards=forbidden,
        config=cfg,
    )
    if refit is None:
        bucket[key] = None
        return None
    exact = records_by_signature.get(refit.signature)
    stats = exact.stats if exact is not None else record.stats
    candidate = _build_candidate(
        pilot_xws=pilot_xws,
        upgrades=refit.upgrades,
        loadout_spent=refit.loadout_spent,
        adapted_for_points=True,
        signature=refit.signature,
        source_signature=record.signature,
        stats=stats,
        cfg=cfg,
    )
    bucket[key] = candidate
    return candidate


def _standard_loadout_candidate(
    pilot_xws: str,
    pilot_card: dict[str, Any],
    snapshot: RecommenderSnapshot,
    catalog: dict[str, Any],
    cfg: RecommenderConfig,
) -> LoadoutCandidate:
    cards = catalog.get("upgrades") or {}
    grouped: dict[str, list[str]] = {}
    for uid in pilot_card.get("standard_loadout") or []:
        card = cards.get(uid)
        if not card:
            continue
        slot_key = slot_xws_key_for_upgrade(card)
        grouped.setdefault(slot_key, []).append(str(uid))
    ids = _flatten_ids(grouped)
    signature = loadout_signature(pilot_xws, grouped)
    records = snapshot.loadouts_by_pilot.get(pilot_xws, ())
    existing = next(
        (
            r
            for r in records
            if r.signature == signature
            or (r.fragment_legal and not r.upgrade_ids)
        ),
        None,
    )
    stats = existing.stats if existing is not None else StatsCounts()
    stats_dict = stats.as_dict()
    return LoadoutCandidate(
        signature=signature,
        source_signature=signature,
        pilot_xws=pilot_xws,
        upgrades=grouped,
        loadout_spent=0,
        adapted_for_points=False,
        stats=stats,
        score=score_stats(stats_dict, cfg),
        upgrade_set=frozenset(ids),
        card_set=frozenset({pilot_xws, *ids}),
        evidence=evidence_dict(stats_dict, cfg),
    )


def recommend_loadouts(
    request: LoadoutRequest,
    *,
    snapshot: RecommenderSnapshot | None = None,
    catalog: dict[str, Any] | None = None,
    config: RecommenderConfig | None = None,
    neural_provider: Any = None,
) -> LoadoutResponse:
    validate_source_request(request)
    cfg = config or get_config()
    catalog = catalog or get_catalog()
    resolver = get_card_resolver(catalog)
    pilot_xws = resolver.resolve_pilot(request.pilot_xws)
    if not pilot_xws or pilot_xws not in (catalog.get("pilots") or {}):
        raise RecommenderError(400, "unknown_pilot", f"Unknown Standard pilot: {request.pilot_xws}")
    pilot_card = catalog["pilots"][pilot_xws]
    pilot_faction = normalize_faction(pilot_card.get("faction"))
    if request.faction is not None:
        requested_faction = normalize_faction(request.faction)
        if not requested_faction:
            raise RecommenderError(400, "invalid_faction", f"Unknown faction: {request.faction}")
        if requested_faction != pilot_faction:
            raise RecommenderError(
                400,
                "faction_mismatch",
                f"Pilot {pilot_xws} is {pilot_faction}, not {requested_faction}.",
            )

    if snapshot is None:
        try:
            snapshot = get_snapshot(config=cfg)
        except Exception as exc:
            raise RecommenderError(503, "snapshot_unavailable", "Recommender snapshot is unavailable.") from exc

    context = _parse_context_squad(
        request.current_squad_xws,
        pilot_xws,
        pilot_faction,
        catalog,
    )
    context_pilots, context_faction = context if context is not None else ([], pilot_faction)
    context_key = _context_key(context_pilots, context_faction) if context_pilots else None
    context_allows_cache = cache_bucket(snapshot, "context_allows", max_size=200000)
    context_baseline_cache = cache_bucket(snapshot, "context_baseline", max_size=4096)
    context_obstacles = default_obstacles(catalog) if context_pilots else []

    def context_allows(upgrades: dict[str, list[str]], sig: str) -> bool:
        if not context_pilots:
            return True
        cache_key = (context_key, pilot_xws, sig)
        cached = context_allows_cache.get(cache_key)
        if cached is not None:
            return cached
        baseline_keys = context_baseline_cache.get(context_key)
        if baseline_keys is None:
            baseline = validate_squad(
                {
                    "faction": context_faction,
                    "pilots": context_pilots,
                    "obstacles": context_obstacles,
                },
                catalog,
            )
            baseline_keys = frozenset(
                _error_key(e) for e in baseline.get("errors") or []
            )
            context_baseline_cache[context_key] = baseline_keys
        candidate_squad = {
            "faction": context_faction,
            "pilots": list(context_pilots)
            + [
                {
                    "id": pilot_xws,
                    "ship": str(pilot_card.get("ship") or ""),
                    "upgrades": upgrades,
                }
            ],
            "obstacles": context_obstacles,
        }
        candidate = validate_squad(candidate_squad, catalog)
        allowed = True
        for err in candidate.get("errors") or []:
            code = err.get("code")
            if code in INCOMPLETE_CONTEXT_CODES:
                continue
            if _error_key(err) in baseline_keys:
                continue
            allowed = False
            break
        context_allows_cache[cache_key] = allowed
        return allowed

    excluded = set(normalize_card_refs(request.exclude_cards, catalog))
    exclude_mode = request.exclude_mode or "any"
    forbidden = set(excluded)
    exclude_signatures = {str(s) for s in request.exclude_signatures if str(s)}

    source_filter = request.source_filter or "all"
    include_meta = source_filter != "neural_v2"
    include_neural = bool(request.include_experimental) and source_filter != "meta_v1" and neural_provider is not None

    records = snapshot.loadouts_by_pilot.get(pilot_xws, ())
    records_by_signature = {r.signature: r for r in records}
    candidates_by_signature: dict[str, LoadoutCandidate] = {}

    if include_meta:
        if pilot_card.get("is_standard_loadout"):
            fixed_candidate = _standard_loadout_candidate(
                pilot_xws, pilot_card, snapshot, catalog, cfg
            )
            if fixed_candidate.signature not in exclude_signatures and not _excluded_by_mode(
                fixed_candidate.card_set, excluded, exclude_mode
            ):
                candidates_by_signature[fixed_candidate.signature] = fixed_candidate
            # Historical Standard Loadout rows whose fixed set drifted or that
            # carried extra illegal upgrades are rescued by the refitter and
            # reported with adapted_for_points=true.
            for record in records:
                if record.fragment_legal and not record.upgrade_ids:
                    continue
                if record.fragment_legal and record.signature == fixed_candidate.signature:
                    continue
                record_card_set = frozenset({pilot_xws, *record.upgrade_ids})
                if _excluded_by_mode(record_card_set, excluded, exclude_mode):
                    continue
                candidate = _refit_candidate(
                    record,
                    pilot_xws,
                    snapshot,
                    catalog,
                    cfg,
                    forbidden,
                    records_by_signature,
                )
                if candidate is None:
                    continue
                if candidate.signature in exclude_signatures:
                    continue
                if _excluded_by_mode(candidate.card_set, excluded, exclude_mode):
                    continue
                if not context_allows(candidate.upgrades, candidate.signature):
                    continue
                existing = candidates_by_signature.get(candidate.signature)
                if existing is None or candidate.score > existing.score or (
                    candidate.score == existing.score
                    and candidate.stats.games > existing.stats.games
                ):
                    candidates_by_signature[candidate.signature] = candidate
        else:
            legal_candidates = _legal_candidates_for_pilot(
                pilot_xws, records, snapshot, catalog, cfg
            )
            for record in records:
                record_card_set = frozenset({pilot_xws, *record.upgrade_ids})
                if _excluded_by_mode(record_card_set, excluded, exclude_mode):
                    continue
                if record.fragment_legal:
                    candidate = legal_candidates.get(record.signature)
                    if candidate is None:
                        continue
                else:
                    candidate = _refit_candidate(
                        record,
                        pilot_xws,
                        snapshot,
                        catalog,
                        cfg,
                        forbidden,
                        records_by_signature,
                    )
                    if candidate is None:
                        continue
                if candidate.signature in exclude_signatures:
                    continue
                if _excluded_by_mode(candidate.card_set, excluded, exclude_mode):
                    continue
                if not context_allows(candidate.upgrades, candidate.signature):
                    continue
                existing = candidates_by_signature.get(candidate.signature)
                if existing is None or candidate.score > existing.score or (
                    candidate.score == existing.score
                    and candidate.stats.games > existing.stats.games
                ):
                    candidates_by_signature[candidate.signature] = candidate

    if include_neural:
        for entry in neural_provider.loadout_entries(pilot_xws):
            if entry.signature in exclude_signatures:
                continue
            upgrades = {
                str(slot): [str(u) for u in (uids or []) if u]
                for slot, uids in sorted(entry.upgrades.items())
            }
            ids = _flatten_ids(upgrades)
            card_set = frozenset({pilot_xws, *ids})
            if _excluded_by_mode(card_set, excluded, exclude_mode):
                continue
            if not context_allows(upgrades, entry.signature):
                continue
            existing = candidates_by_signature.get(entry.signature)
            if existing is not None and source_filter != "neural_v2":
                continue
            exact = records_by_signature.get(entry.signature)
            stats = exact.stats if exact is not None else StatsCounts()
            evidence = evidence_dict(stats.as_dict(), cfg) if exact is not None else zero_evidence()
            candidate = LoadoutCandidate(
                signature=entry.signature,
                source_signature=entry.signature,
                pilot_xws=pilot_xws,
                upgrades=upgrades,
                loadout_spent=int(entry.loadout_spent),
                adapted_for_points=bool(entry.adapted_for_points),
                stats=stats,
                score=float(entry.score),
                upgrade_set=frozenset(ids),
                card_set=card_set,
                evidence=evidence,
                source="neural_v2",
                neural_meta=entry.neural_meta,
            )
            if existing is None or candidate.score > existing.score or (
                candidate.score == existing.score
                and candidate.stats.games > existing.stats.games
            ):
                candidates_by_signature[candidate.signature] = candidate

    candidates = list(candidates_by_signature.values())
    # Deterministic pre-order; MMR handles final selection.
    candidates.sort(key=lambda c: (-round(c.score, 12), c.signature))

    selected = select_mmr(
        candidates,
        count=request.count,
        score_fn=lambda c: c.score,
        set_fn=lambda c: c.upgrade_set,
        signature_fn=lambda c: c.signature,
        lambda_=cfg.mmr_lambda,
        tag_threshold=cfg.diversity_tag_jaccard,
        seed=int(request.seed or 0),
        extra_tie_fn=lambda c: (-c.stats.games, -c.stats.lists),
    )

    proposals: list[LoadoutProposal] = []
    for candidate, tag, _norm in selected:
        proposals.append(
            LoadoutProposal(
                signature=candidate.signature,
                source="neural_v2" if candidate.source == "neural_v2" else "meta_v1",
                upgrades={slot: list(uids) for slot, uids in sorted(candidate.upgrades.items())},
                loadout_spent=int(candidate.loadout_spent),
                adapted_for_points=bool(candidate.adapted_for_points),
                score=round(float(candidate.score), 4),
                diversity_tag=tag,
                evidence=candidate.evidence,
                neural_meta=candidate.neural_meta if candidate.source == "neural_v2" else None,
            )
        )

    return LoadoutResponse(
        points_revision=points_revision(catalog),
        pilot_xws=pilot_xws,
        loadout_budget=int(pilot_card.get("loadout") or 0),
        proposals=proposals,
    )
