"""Scoring, recency gate, and evidence/badge tests."""
from __future__ import annotations

import math

import pytest

from backend.recommender.config import RecommenderConfig, get_config
from backend.recommender.scoring import (
    eb_win_rate,
    effective_counts,
    evidence_dict,
    score_stats,
    show_badge,
    win_rate,
)


def _cfg(**overrides):
    base = dict(
        pool_date_from="2025-11-01",
        points_min=46,
        points_max=50,
        recency_days=90,
        recency_weight=1.25,
        recency_min_recent_games=20,
        eb_alpha=10.0,
        eb_beta=10.0,
        lists_log_weight=0.04,
        badge_min_games=30,
        badge_min_lists=15,
        mmr_lambda=0.72,
        diversity_tag_jaccard=0.5,
        cooc_alpha=5.0,
        complete_min_points=47,
        complete_max_candidates=200,
        loadout_count_max=10,
        lists_limit_max=50,
        neural_bundle_path=None,
        neural_enabled=False,
    )
    base.update(overrides)
    return RecommenderConfig(**base)


def test_eb_formula_exact_and_lists_term():
    cfg = _cfg()
    stats = {"games": 80, "wins": 48, "lists": 3, "recent_games": 0, "recent_wins": 0, "recent_lists": 0}
    expected_eb = (48 + 10) / (80 + 20)
    expected = expected_eb + 0.04 * math.log1p(3)
    assert eb_win_rate(stats, cfg) == pytest.approx(expected_eb)
    assert score_stats(stats, cfg) == pytest.approx(expected)


def test_zero_games_prior_is_half():
    cfg = _cfg()
    stats = {"games": 0, "wins": 0, "lists": 0}
    assert eb_win_rate(stats, cfg) == pytest.approx(0.5)
    assert score_stats(stats, cfg) == pytest.approx(0.5)


def test_recency_gate_boundary_19_vs_20():
    cfg = _cfg()
    base = {"games": 100, "wins": 50, "lists": 10, "recent_wins": 10, "recent_lists": 2}
    below = {**base, "recent_games": 19}
    at = {**base, "recent_games": 20}
    g1, w1, l1 = effective_counts(below, cfg)
    assert (g1, w1, l1) == (100.0, 50.0, 10.0)
    g2, w2, l2 = effective_counts(at, cfg)
    # old = 80/40/8; recent weighted by 1.25
    assert (g2, w2, l2) == pytest.approx((80 + 25, 40 + 12.5, 8 + 2.5))
    assert score_stats(at, cfg) > score_stats(below, cfg)


def test_recency_weight_disabled_or_custom():
    cfg = _cfg(recency_weight=1.0)
    stats = {"games": 100, "wins": 50, "lists": 10, "recent_games": 50, "recent_wins": 30, "recent_lists": 5}
    assert effective_counts(stats, cfg) == (100.0, 50.0, 10.0)
    cfg2 = _cfg(recency_weight=1.5, recency_min_recent_games=10)
    assert effective_counts(stats, cfg2) == pytest.approx((50 + 75, 20 + 45, 5 + 7.5))


def test_draws_and_negative_clamping():
    cfg = _cfg()
    stats = {"games": 10, "wins": 4, "lists": 2}
    assert win_rate(10, 4) == 0.4
    assert win_rate(0, 0) == 0.0
    clamped = {"games": -5, "wins": 99, "lists": -2}
    # games clamped to 0, wins clamped to <= games
    assert eb_win_rate(clamped, cfg) == pytest.approx(0.5)
    assert evidence_dict(clamped, cfg)["games"] == 0
    assert evidence_dict(clamped, cfg)["wins"] == 0


def test_badge_threshold_boundaries():
    cfg = _cfg()
    assert show_badge(29, 14, cfg) is False
    assert show_badge(30, 0, cfg) is True
    assert show_badge(0, 15, cfg) is True
    assert show_badge(29, 15, cfg) is True
    ev = evidence_dict({"games": 30, "wins": 18, "lists": 15}, cfg)
    assert ev == {
        "games": 30,
        "wins": 18,
        "win_rate": 0.6,
        "lists": 15,
        "show_badge": True,
    }
    assert set(ev) == {"games", "wins", "win_rate", "lists", "show_badge"}


def test_env_config_override_and_badge_no_rebuild(monkeypatch):
    monkeypatch.setenv("RECOMMENDER_BADGE_MIN_GAMES", "10")
    monkeypatch.setenv("RECOMMENDER_BADGE_MIN_LISTS", "3")
    monkeypatch.setenv("RECOMMENDER_MMR_LAMBDA", "0.8")
    cfg = get_config()
    assert cfg.badge_min_games == 10
    assert cfg.badge_min_lists == 3
    assert cfg.mmr_lambda == pytest.approx(0.8)
    assert show_badge(10, 0, cfg) is True
    assert show_badge(9, 2, cfg) is False
