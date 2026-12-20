"""Ready-lists recommendation engine (meta_v1 + neural merge hooks).

Only squads that are 100% legal under the current points/catalog are served.
Ranking is pure score/evidence with a deterministic tie-break (no MMR or
pilot-core bucket interleave; diversity interleave is loadout-only by owner
decision).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .canonicalize import (
    get_card_resolver,
    normalize_card_refs,
    normalize_faction,
)
from .config import RecommenderConfig, config_fingerprint, get_config
from .errors import RecommenderError, validate_source_request
from .legality import get_catalog, points_revision, squad_to_xws
from .schemas import ListProposal, ListsRequest, ListsResponse
from .scoring import evidence_dict, score_stats, zero_evidence
from .snapshot import RecommenderSnapshot, SquadRecord, StatsCounts, cache_bucket, get_snapshot


@dataclass
class ListCandidate:
    signature: str
    faction: str
    points: int
    card_set: frozenset[str]
    pilot_ids: frozenset[str]
    ship_ids: frozenset[str]
    stats: StatsCounts
    score: float
    xws: dict[str, Any] | None = None
    record: SquadRecord | None = None
    source: str = "meta_v1"
    neural_meta: dict[str, Any] | None = None
    evidence: dict[str, Any] | None = None

    def build_xws(self, catalog: dict[str, Any]) -> dict[str, Any]:
        if self.xws is not None:
            return self.xws
        if self.record is None:
            return {}
        normalized = {
            "faction": self.record.faction,
            "name": "",
            "pilots": self.record.pilots_as_dicts(),
            "obstacles": list(self.record.obstacles),
        }
        self.xws = squad_to_xws(normalized, catalog)
        return self.xws

    def build_evidence(self, cfg: RecommenderConfig) -> dict[str, Any]:
        if self.evidence is not None:
            return self.evidence
        self.evidence = evidence_dict(self.stats.as_dict(), cfg)
        return self.evidence


@dataclass(frozen=True)
class NormalizedListFilters:
    faction: str | None
    include_pilots: frozenset[str]
    include_ships: frozenset[str]
    include_cards: frozenset[str]
    include_mode: str
    exclude_cards: frozenset[str]
    exclude_mode: str
    min_points: int
    max_points: int


def _included_by_mode(card_set: frozenset[str], included: frozenset[str], mode: str) -> bool:
    if not included:
        return True
    if mode == "any":
        return bool(card_set & included)
    return included.issubset(card_set)


def excluded_by_mode(card_set: frozenset[str], excluded: frozenset[str], mode: str) -> bool:
    if not excluded:
        return False
    if mode == "all":
        return excluded.issubset(card_set)
    return bool(card_set & excluded)


def normalize_list_filters(
    request: ListsRequest,
    catalog: dict[str, Any],
) -> NormalizedListFilters:
    resolver = get_card_resolver(catalog)
    faction: str | None = None
    if request.faction is not None and str(request.faction).strip():
        faction = normalize_faction(request.faction)
        if not faction:
            raise RecommenderError(400, "invalid_faction", f"Unknown faction: {request.faction}")

    include_pilots: set[str] = set()
    for raw in request.include_pilots or []:
        value = str(raw or "").strip()
        if not value:
            continue
        include_pilots.add(resolver.resolve_pilot(value) or value)

    include_ships: set[str] = set()
    for raw in request.include_ships or []:
        value = str(raw or "").strip()
        if not value:
            continue
        include_ships.add(resolver.resolve_ship(value))

    include_cards = set(normalize_card_refs(list(request.include_cards or []), catalog))
    exclude_cards = set(normalize_card_refs(list(request.exclude_cards or []), catalog))

    return NormalizedListFilters(
        faction=faction,
        include_pilots=frozenset(include_pilots),
        include_ships=frozenset(include_ships),
        include_cards=frozenset(include_cards),
        include_mode=str(request.include_mode or "all"),
        exclude_cards=frozenset(exclude_cards),
        exclude_mode=str(request.exclude_mode or "any"),
        min_points=int(request.min_points),
        max_points=int(request.max_points),
    )


def candidate_matches_filters(
    candidate: ListCandidate,
    filters: NormalizedListFilters,
) -> bool:
    if filters.faction is not None and candidate.faction != filters.faction:
        return False
    if filters.include_pilots and not filters.include_pilots.issubset(candidate.pilot_ids):
        return False
    if filters.include_ships and not filters.include_ships.issubset(candidate.ship_ids):
        return False
    if filters.include_cards and not _included_by_mode(
        candidate.card_set, filters.include_cards, filters.include_mode
    ):
        return False
    if excluded_by_mode(candidate.card_set, filters.exclude_cards, filters.exclude_mode):
        return False
    if not (filters.min_points <= int(candidate.points) <= filters.max_points):
        return False
    return True


def _candidate_from_squad(
    squad: SquadRecord,
    cfg: RecommenderConfig,
) -> ListCandidate:
    stats_dict = squad.stats.as_dict()
    return ListCandidate(
        signature=squad.signature,
        faction=squad.faction,
        points=int(squad.points),
        card_set=squad.card_set,
        pilot_ids=frozenset(squad.pilot_ids),
        ship_ids=frozenset(squad.ship_ids),
        stats=squad.stats,
        score=score_stats(stats_dict, cfg),
        record=squad,
        evidence=evidence_dict(stats_dict, cfg),
    )


def _meta_list_candidates(
    snapshot: RecommenderSnapshot,
    cfg: RecommenderConfig,
) -> list[ListCandidate]:
    """Pre-scored, pre-sorted meta candidates cached on the snapshot."""
    key = config_fingerprint(cfg)
    bucket = cache_bucket(snapshot, "list_candidates", max_size=8)
    cached = bucket.get(key)
    if cached is None:
        cached = [_candidate_from_squad(squad, cfg) for squad in snapshot.squads]
        cached.sort(key=rank_key)
        bucket[key] = cached
    return cached


def rank_key(candidate: ListCandidate) -> tuple[Any, ...]:
    return (
        -float(candidate.score),
        -int(candidate.stats.games),
        -int(candidate.stats.lists),
        str(candidate.signature),
    )


def _neural_list_candidates(
    request: ListsRequest,
    snapshot: RecommenderSnapshot,
    catalog: dict[str, Any],
    cfg: RecommenderConfig,
    provider: Any,
) -> list[ListCandidate]:
    if provider is None:
        return []
    entries = provider.list_entries(catalog, snapshot)
    out: list[ListCandidate] = []
    for entry in entries:
        record = snapshot.squads[snapshot.squad_by_signature[entry.signature]] if entry.signature in snapshot.squad_by_signature else None
        stats = record.stats if record is not None else StatsCounts()
        evidence = evidence_dict(stats.as_dict(), cfg) if record is not None else zero_evidence()
        out.append(
            ListCandidate(
                signature=entry.signature,
                faction=entry.faction,
                points=int(entry.points),
                card_set=entry.card_set,
                pilot_ids=entry.pilot_ids,
                ship_ids=entry.ship_ids,
                stats=stats,
                score=float(entry.score),
                xws=entry.xws,
                source="neural_v2",
                neural_meta=entry.neural_meta,
                evidence=evidence,
            )
        )
    return out


def recommend_lists(
    request: ListsRequest,
    *,
    snapshot: RecommenderSnapshot | None = None,
    catalog: dict[str, Any] | None = None,
    config: RecommenderConfig | None = None,
    neural_provider: Any = None,
) -> ListsResponse:
    validate_source_request(request)
    cfg = config or get_config()
    catalog = catalog or get_catalog()
    filters = normalize_list_filters(request, catalog)
    if snapshot is None:
        try:
            snapshot = get_snapshot(config=cfg)
        except Exception as exc:
            raise RecommenderError(503, "snapshot_unavailable", "Recommender snapshot is unavailable.") from exc

    source_filter = request.source_filter or "all"
    include_neural = bool(request.include_experimental) and source_filter != "meta_v1"
    include_meta = source_filter != "neural_v2"

    candidates: list[ListCandidate] = []
    if include_meta:
        for candidate in _meta_list_candidates(snapshot, cfg):
            if candidate_matches_filters(candidate, filters):
                candidates.append(candidate)

    if include_neural and neural_provider is not None:
        meta_signatures = {c.signature for c in candidates} if source_filter != "neural_v2" else set()
        neural_added: list[ListCandidate] = []
        for candidate in _neural_list_candidates(request, snapshot, catalog, cfg, neural_provider):
            if source_filter != "neural_v2" and candidate.signature in meta_signatures:
                continue
            if candidate_matches_filters(candidate, filters):
                neural_added.append(candidate)
        if neural_added:
            candidates.extend(neural_added)
            candidates.sort(key=rank_key)
    elif not include_meta:
        candidates.sort(key=rank_key)
    total = len(candidates)
    page = candidates[int(request.offset) : int(request.offset) + int(request.limit)]

    proposals: list[ListProposal] = []
    for candidate in page:
        proposals.append(
            ListProposal(
                signature=candidate.signature,
                faction=candidate.faction,
                xws=candidate.build_xws(catalog),
                points=int(candidate.points),
                source="neural_v2" if candidate.source == "neural_v2" else "meta_v1",
                evidence=candidate.build_evidence(cfg),
                neural_meta=candidate.neural_meta if candidate.source == "neural_v2" else None,
            )
        )

    return ListsResponse(
        points_revision=points_revision(catalog),
        lists=proposals,
        total=total,
        limit=int(request.limit),
        offset=int(request.offset),
    )
