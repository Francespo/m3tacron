"""Loadout budget refitter and conditional-probability tests."""
from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from backend.recommender import refitter as refitter_mod
from backend.recommender.refitter import conditional_probability, refit_loadout
from backend.recommender.snapshot import (
    PilotConfigIndex,
    RecommenderSnapshot,
    SnapshotMeta,
    build_snapshot,
)
from backend.recommender.config import get_config

from backend.tests.build_fixtures import fake_catalog
from backend.tests.recommender_fixtures import seed_recommender_db, snapshot_catalog


def _snapshot_index(configs, prior=None):
    postings = {}
    upgrade_counts = {}
    pair_counts = {}
    for idx, (ids, weight) in enumerate(configs):
        unique_ids = sorted(set(ids))
        for uid in unique_ids:
            postings.setdefault(uid, []).append(idx)
            upgrade_counts[uid] = upgrade_counts.get(uid, 0) + weight
        for i in range(len(unique_ids)):
            for j in range(i + 1, len(unique_ids)):
                pair = (unique_ids[i], unique_ids[j])
                pair_counts[pair] = pair_counts.get(pair, 0) + weight
    index = PilotConfigIndex(
        configs=tuple(configs),
        postings={uid: tuple(v) for uid, v in postings.items()},
        upgrade_counts=upgrade_counts,
        pair_counts=pair_counts,
        total_weight=sum(w for _, w in configs),
    )
    return SimpleNamespace(
        pilot_configs={"p1": index},
        global_upgrade_prior=prior or {},
    )


def test_conditional_probability_exact_context_and_smoothing():
    snap = _snapshot_index(
        [(("a", "b"), 4), (("a",), 2), (("b",), 3)],
        prior={"b": 0.2},
    )
    cfg = get_config()
    # context a matches configs 0 (w4) and 1 (w2): d=6, n_b=4
    p = conditional_probability("p1", "b", {"a"}, snap, cfg)
    assert p == pytest.approx((4 + 5 * 0.2) / (6 + 5))
    # no context: all configs d=9, n_b=7
    p_all = conditional_probability("p1", "b", set(), snap, cfg)
    assert p_all == pytest.approx((7 + 5 * 0.2) / (9 + 5))


def test_conditional_probability_pairwise_fallback_and_remove():
    index = PilotConfigIndex(
        configs=((("a", "b"), 4),),
        postings={"a": (0,), "b": (0,)},
        upgrade_counts={"a": 4, "b": 4},
        pair_counts={("a", "b"): 4},
        total_weight=4,
    )
    snap = SimpleNamespace(
        pilot_configs={"p1": index},
        global_upgrade_prior={"b": 0.25},
    )
    cfg = get_config()
    # context x has no posting -> pairwise fallback with pair (b,x)=0, den=0 -> prior
    assert conditional_probability("p1", "b", {"x"}, snap, cfg) == pytest.approx(0.25)
    # REMOVE a with context b: only config contains a -> lacking=0
    p_remove = conditional_probability("p1", None, {"b"}, snap, cfg, removed_uid="a")
    assert p_remove == pytest.approx((0 + 5 * 0.5) / (4 + 5))


def _seeded_snapshot_and_catalog():
    session = seed_recommender_db()
    catalog = snapshot_catalog()
    snap = build_snapshot(session=session, catalog=catalog, as_of="2026-12-19", data_version="dv1")
    return snap, catalog


def test_refit_legal_returns_unchanged_not_adapted():
    snap, catalog = _seeded_snapshot_and_catalog()
    result = refit_loadout(
        "p1",
        {"talent": ["talent"], "crew": ["crew"]},
        catalog,
        snap,
    )
    assert result is not None
    assert result.adapted_for_points is False
    assert result.upgrades == {"talent": ["talent"], "crew": ["crew"]}
    assert result.loadout_spent == 5


def test_refit_cap_drop_replaces_or_removes_legally():
    snap, catalog = _seeded_snapshot_and_catalog()
    catalog = copy.deepcopy(catalog)
    catalog["pilots"]["p1"]["loadout"] = 3
    result = refit_loadout(
        "p1",
        {"talent": ["talent"], "crew": ["crew"]},
        catalog,
        snap,
    )
    assert result is not None
    assert result.adapted_for_points is True
    assert result.loadout_spent <= 3
    # Only talent (cost 3) or crew (cost 2) can remain; co-occurrence favors removing crew.
    assert result.upgrades == {"talent": ["talent"]}
    assert result.signature.startswith("sha1_")


def test_refit_cost_increase_and_slot_loss():
    snap, catalog = _seeded_snapshot_and_catalog()
    # Cost increase makes the original over cap.
    cost_catalog = copy.deepcopy(catalog)
    cost_catalog["upgrades"]["talent"]["cost"] = 9
    res_cost = refit_loadout(
        "p1",
        {"talent": ["talent"], "crew": ["crew"]},
        cost_catalog,
        snap,
    )
    assert res_cost is not None and res_cost.adapted_for_points
    assert res_cost.loadout_spent <= 10
    # Slot loss: remove the Crew slot; crew must disappear or be replaced.
    slot_catalog = copy.deepcopy(catalog)
    slot_catalog["pilots"]["p1"]["slots"] = ["Talent", "Modification"]
    res_slot = refit_loadout(
        "p1",
        {"talent": ["talent"], "crew": ["crew"]},
        slot_catalog,
        snap,
    )
    assert res_slot is not None and res_slot.adapted_for_points
    all_uids = [u for uids in res_slot.upgrades.values() for u in uids]
    assert "crew" not in all_uids


def test_refit_restriction_change_removes_upgrade():
    snap, catalog = _seeded_snapshot_and_catalog()
    restricted_catalog = copy.deepcopy(catalog)
    restricted_catalog["upgrades"]["crew"]["restrictions"] = [{"factions": ["galacticempire"]}]
    result = refit_loadout(
        "p1",
        {"talent": ["talent"], "crew": ["crew"]},
        restricted_catalog,
        snap,
    )
    assert result is not None and result.adapted_for_points
    all_uids = [u for uids in result.upgrades.values() for u in uids]
    assert "crew" not in all_uids
    assert "talent" in all_uids


def test_refit_standard_loadout_fixed_change():
    snap, catalog = _seeded_snapshot_and_catalog()
    result = refit_loadout(
        "p_std",
        {"astromech": ["fixed_normal"]},
        catalog,
        snap,
    )
    assert result is not None
    assert result.adapted_for_points is True
    assert result.loadout_spent == 0
    all_uids = {u for uids in result.upgrades.values() for u in uids}
    assert all_uids == {"fixed_normal", "fixed_only"}


def test_refit_never_adds_forbidden_and_falls_back_to_empty():
    snap, catalog = _seeded_snapshot_and_catalog()
    catalog = copy.deepcopy(catalog)
    catalog["pilots"]["p1"]["loadout"] = 0
    result = refit_loadout(
        "p1",
        {"talent": ["talent"], "crew": ["crew"], "modification": ["expensive_mod"]},
        catalog,
        snap,
        exclude_cards={"cheap_mod", "talent", "crew", "expensive_mod", "mod_grant"},
    )
    assert result is not None
    assert result.adapted_for_points is True
    assert result.loadout_spent == 0
    assert result.upgrades == {}


def test_refit_unknown_pilot_or_nonstandard_returns_none():
    snap, catalog = _seeded_snapshot_and_catalog()
    assert refit_loadout("missing", {}, catalog, snap) is None
    nonstd = copy.deepcopy(catalog)
    nonstd["pilots"]["p1"]["standard"] = False
    assert refit_loadout("p1", {"talent": ["talent"]}, nonstd, snap) is None
