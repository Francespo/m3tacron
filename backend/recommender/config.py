"""Env-driven configuration for the recommender v1 engine.

All values are read on demand so tests can monkeypatch the environment and
badge/score tuning does not require a code change or snapshot rebuild (except
for snapshot-time pool/recency window settings, which are part of the cache
key).
"""
from __future__ import annotations

import os
from dataclasses import dataclass


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw.strip())
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_str(name: str, default: str | None = None) -> str | None:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip()


@dataclass(frozen=True)
class RecommenderConfig:
    pool_date_from: str
    points_min: int
    points_max: int
    recency_days: int
    recency_weight: float
    recency_min_recent_games: int
    eb_alpha: float
    eb_beta: float
    lists_log_weight: float
    badge_min_games: int
    badge_min_lists: int
    mmr_lambda: float
    diversity_tag_jaccard: float
    cooc_alpha: float
    complete_min_points: int
    complete_max_candidates: int
    loadout_count_max: int
    lists_limit_max: int
    neural_bundle_path: str | None
    neural_enabled: bool
    scoring_version: str = "v1"
    pool_version: str = "v1"


def get_config() -> RecommenderConfig:
    neural_path = _env_str("NEURAL_RECOMMENDER_BUNDLE_PATH")
    return RecommenderConfig(
        pool_date_from=_env_str("RECOMMENDER_POOL_DATE_FROM", "2025-11-01") or "2025-11-01",
        points_min=_env_int("RECOMMENDER_POINTS_MIN", 46),
        points_max=_env_int("RECOMMENDER_POINTS_MAX", 50),
        recency_days=_env_int("RECOMMENDER_RECENCY_DAYS", 90),
        recency_weight=_env_float("RECOMMENDER_RECENCY_WEIGHT", 1.25),
        recency_min_recent_games=_env_int("RECOMMENDER_RECENCY_MIN_RECENT_GAMES", 20),
        eb_alpha=_env_float("RECOMMENDER_EB_ALPHA", 10.0),
        eb_beta=_env_float("RECOMMENDER_EB_BETA", 10.0),
        lists_log_weight=_env_float("RECOMMENDER_LISTS_LOG_WEIGHT", 0.04),
        badge_min_games=_env_int("RECOMMENDER_BADGE_MIN_GAMES", 30),
        badge_min_lists=_env_int("RECOMMENDER_BADGE_MIN_LISTS", 15),
        mmr_lambda=_env_float("RECOMMENDER_MMR_LAMBDA", 0.72),
        diversity_tag_jaccard=_env_float("RECOMMENDER_DIVERSITY_TAG_JACCARD", 0.5),
        cooc_alpha=_env_float("RECOMMENDER_COOC_ALPHA", 5.0),
        complete_min_points=_env_int("RECOMMENDER_COMPLETE_MIN_POINTS", 47),
        complete_max_candidates=_env_int("RECOMMENDER_COMPLETE_MAX_CANDIDATES", 200),
        loadout_count_max=_env_int("RECOMMENDER_LOADOUT_COUNT_MAX", 10),
        lists_limit_max=_env_int("RECOMMENDER_LISTS_LIMIT_MAX", 50),
        neural_bundle_path=neural_path,
        neural_enabled=_env_bool("RECOMMENDER_NEURAL_ENABLED", bool(neural_path)),
    )


def config_fingerprint(cfg: RecommenderConfig | None = None) -> tuple:
    """Hashable key for per-snapshot derived caches sensitive to config."""
    cfg = cfg or get_config()
    return tuple(getattr(cfg, name) for name in cfg.__dataclass_fields__)


def config_to_dict(cfg: RecommenderConfig | None = None) -> dict:
    cfg = cfg or get_config()
    return {
        "badge_thresholds": {
            "min_games": cfg.badge_min_games,
            "min_lists": cfg.badge_min_lists,
        },
        "recency": {
            "days": cfg.recency_days,
            "min_recent_games": cfg.recency_min_recent_games,
            "weight": cfg.recency_weight,
        },
        "diversity": {"mmr_lambda": cfg.mmr_lambda},
        "scoring": {
            "alpha": cfg.eb_alpha,
            "beta": cfg.eb_beta,
            "lists_log_weight": cfg.lists_log_weight,
            "version": cfg.scoring_version,
        },
        "pool": {
            "date_from": cfg.pool_date_from,
            "points_min": cfg.points_min,
            "points_max": cfg.points_max,
            "version": cfg.pool_version,
        },
        "neural_enabled": cfg.neural_enabled,
        "neural_bundle_configured": bool(cfg.neural_bundle_path),
    }
