"""Empirical-Bayes scoring, recency weighting, and evidence formatting."""
from __future__ import annotations

import math
from typing import Any, Mapping

from .config import RecommenderConfig, get_config

STAT_KEYS = (
    "games",
    "wins",
    "lists",
    "recent_games",
    "recent_wins",
    "recent_lists",
)


def _count(stats: Mapping[str, Any], key: str) -> int:
    try:
        return max(0, int(stats.get(key) or 0))
    except (TypeError, ValueError):
        return 0


def effective_counts(
    stats: Mapping[str, Any],
    cfg: RecommenderConfig | None = None,
) -> tuple[float, float, float]:
    """Return (games_eff, wins_eff, lists_eff) with the gated recency weight."""
    cfg = cfg or get_config()
    games = _count(stats, "games")
    wins = min(games, _count(stats, "wins"))
    lists = _count(stats, "lists")
    recent_games = min(games, _count(stats, "recent_games"))
    recent_wins = min(recent_games, min(wins, _count(stats, "recent_wins")))
    recent_lists = min(lists, _count(stats, "recent_lists"))
    recent_gate = recent_games >= cfg.recency_min_recent_games and recent_games > 0
    weight = cfg.recency_weight if recent_gate else 1.0
    games_eff = (games - recent_games) + weight * recent_games
    wins_eff = (wins - recent_wins) + weight * recent_wins
    lists_eff = (lists - recent_lists) + weight * recent_lists
    return games_eff, wins_eff, lists_eff


def eb_win_rate(
    stats: Mapping[str, Any],
    cfg: RecommenderConfig | None = None,
) -> float:
    cfg = cfg or get_config()
    games_eff, wins_eff, _lists_eff = effective_counts(stats, cfg)
    return (wins_eff + cfg.eb_alpha) / (games_eff + cfg.eb_alpha + cfg.eb_beta)


def score_stats(
    stats: Mapping[str, Any],
    cfg: RecommenderConfig | None = None,
) -> float:
    """Composite score: Beta-Binomial EB win rate + 0.04 * log1p(lists_eff)."""
    cfg = cfg or get_config()
    games_eff, wins_eff, lists_eff = effective_counts(stats, cfg)
    eb_wr = (wins_eff + cfg.eb_alpha) / (games_eff + cfg.eb_alpha + cfg.eb_beta)
    return eb_wr + cfg.lists_log_weight * math.log1p(max(0.0, lists_eff))


def win_rate(games: int, wins: int) -> float:
    if games <= 0:
        return 0.0
    return round(max(0, min(games, wins)) / games, 3)


def show_badge(games: int, lists: int, cfg: RecommenderConfig | None = None) -> bool:
    cfg = cfg or get_config()
    return (int(games) >= cfg.badge_min_games) or (int(lists) >= cfg.badge_min_lists)


def evidence_dict(
    stats: Mapping[str, Any],
    cfg: RecommenderConfig | None = None,
) -> dict[str, Any]:
    cfg = cfg or get_config()
    games = _count(stats, "games")
    wins = min(games, _count(stats, "wins"))
    lists = _count(stats, "lists")
    return {
        "games": games,
        "wins": wins,
        "win_rate": win_rate(games, wins),
        "lists": lists,
        "show_badge": show_badge(games, lists, cfg),
    }


def zero_evidence() -> dict[str, Any]:
    return {
        "games": 0,
        "wins": 0,
        "win_rate": 0.0,
        "lists": 0,
        "show_badge": False,
    }
