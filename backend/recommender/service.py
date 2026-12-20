"""Request orchestration shared by the recommender API router."""
from __future__ import annotations

from typing import Any

from .config import config_to_dict, get_config
from .errors import validate_source_request
from .legality import get_catalog, points_revision
from .neural_provider import get_neural_provider
from .completion import complete_squad
from .lists import recommend_lists
from .loadouts import recommend_loadouts
from .schemas import (
    CompleteRequest,
    CompleteResponse,
    ListsRequest,
    ListsResponse,
    LoadoutRequest,
    LoadoutResponse,
    RecommenderConfigResponse,
)
from .snapshot import peek_snapshot


def get_config_response() -> RecommenderConfigResponse:
    cfg = get_config()
    catalog = get_catalog()
    snapshot = peek_snapshot()
    data = config_to_dict(cfg)
    totals: dict[str, Any] = {}
    snapshot_version = ""
    built_at: str | None = None
    if snapshot is not None:
        snapshot_version = snapshot.version_key
        built_at = snapshot.meta.built_at
        totals = {
            "squads": len(snapshot.squads),
            "loadout_configs": sum(len(v) for v in snapshot.loadouts_by_pilot.values()),
            "pilots_with_loadouts": len(snapshot.loadouts_by_pilot),
            "points_revision": snapshot.meta.points_revision,
        }
    provider = get_neural_provider(cfg, catalog)
    neural_available = provider is not None
    return RecommenderConfigResponse(
        points_revision=points_revision(catalog),
        badge_thresholds=data["badge_thresholds"],
        recency=data["recency"],
        diversity=data["diversity"],
        scoring=data["scoring"],
        pool=data["pool"],
        neural_available=neural_available,
        neural_enabled=cfg.neural_enabled,
        neural_bundle_configured=bool(cfg.neural_bundle_path),
        experimental_enabled=neural_available,
        snapshot_version=snapshot_version,
        built_at=built_at,
        totals=totals,
    )


def _neural_provider_for(request: Any, cfg: Any, catalog: dict[str, Any]) -> Any:
    validate_source_request(request)
    if not bool(getattr(request, "include_experimental", False)):
        return None
    if getattr(request, "source_filter", None) == "meta_v1":
        return None
    return get_neural_provider(cfg, catalog)


def get_loadouts(request: LoadoutRequest) -> LoadoutResponse:
    validate_source_request(request)
    cfg = get_config()
    catalog = get_catalog()
    provider = _neural_provider_for(request, cfg, catalog)
    return recommend_loadouts(request, catalog=catalog, config=cfg, neural_provider=provider)


def get_lists(request: ListsRequest) -> ListsResponse:
    validate_source_request(request)
    cfg = get_config()
    catalog = get_catalog()
    provider = _neural_provider_for(request, cfg, catalog)
    return recommend_lists(request, catalog=catalog, config=cfg, neural_provider=provider)


def get_complete(request: CompleteRequest) -> CompleteResponse:
    validate_source_request(request)
    cfg = get_config()
    catalog = get_catalog()
    provider = _neural_provider_for(request, cfg, catalog)
    return complete_squad(request, catalog=catalog, config=cfg, neural_provider=provider)
