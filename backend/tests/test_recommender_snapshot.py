"""Snapshot build, aggregation, pool filtering, and cache-key tests."""
from __future__ import annotations

import copy
from datetime import date

import pytest

from backend.recommender import snapshot as snapshot_mod
from backend.recommender.snapshot import (
    SNAPSHOT_SCHEMA_VERSION,
    build_snapshot,
    snapshot_key,
)

from backend.tests.recommender_fixtures import seed_recommender_db, snapshot_catalog


def _build(as_of="2026-12-19"):
    session = seed_recommender_db()
    catalog = snapshot_catalog()
    snap = build_snapshot(
        session=session,
        catalog=catalog,
        as_of=as_of,
        data_version="dv1",
    )
    return snap, catalog


def test_snapshot_pool_filtering_and_submission_stats():
    snap, _catalog = _build()
    diag = snap.diagnostics
    assert diag["submissions_total"] == 12
    assert diag["submissions_qualifying"] == 9
    # Pre-50P, legacy, team placeholder, zero-game and bad-points rows excluded.
    assert diag["ready_squads_dropped_by_code"] == {"loadout_exceeded": 1}
    assert len(snap.squads) == 2
    assert diag["ready_squads_merged"] == 1

    by_stats = {s.stats.games: s for s in snap.squads}
    # Canonical squad A+B+team member: games 5+5+5 + 6 + 5 = 26; wins 3+3+1+4+2=13;
    # submissions 3+1+1=5; recent games 10+6+5=21; recent wins 6+4+2=12; recent lists 4.
    squad_main = by_stats[26]
    assert squad_main.points == 48
    assert squad_main.faction == "rebelalliance"
    assert squad_main.stats.wins == 13
    assert squad_main.stats.lists == 5
    assert squad_main.stats.recent_games == 21
    assert squad_main.stats.recent_wins == 12
    assert squad_main.stats.recent_lists == 4
    assert squad_main.obstacles == ("obs1", "obs2", "obs3")
    # Squad C: 15 games, 10 wins, 2 submissions, recent 10/8/1.
    squad_c = by_stats[15]
    assert squad_c.stats.lists == 2
    assert squad_c.stats.recent_games == 10
    assert squad_c.stats.recent_wins == 8
    assert squad_c.stats.recent_lists == 1

    # Indexes are deterministic and consistent.
    assert snap.squad_by_signature[squad_main.signature] in snap.squads_by_faction["rebelalliance"]
    assert len(snap.squads_by_pilot["p1"]) == 2
    assert len(snap.squads_by_ship["shipx"]) == 2
    assert all(s.signature.startswith("sha1_") for s in snap.squads)


def test_loadout_configs_include_illegal_fragment_with_stats_and_flags():
    snap, _catalog = _build()
    records = {tuple(r.upgrade_ids): r for r in snap.loadouts_by_pilot["p1"]}
    assert ("talent",) in records
    assert ("crew", "talent") in records
    assert ("crew", "expensive_mod", "talent") in records

    illegal = records[("crew", "expensive_mod", "talent")]
    assert illegal.fragment_legal is False
    assert "loadout_exceeded" in illegal.fragment_error_codes
    assert illegal.loadout_spent == 14
    assert illegal.stats.games == 16
    assert illegal.stats.wins == 9
    assert illegal.stats.lists == 2
    assert illegal.stats.recent_games == 16

    legal = records[("crew", "talent")]
    assert legal.fragment_legal is True
    assert legal.loadout_spent == 5
    assert legal.stats.games == 15
    assert legal.stats.wins == 10
    assert legal.stats.lists == 2


def test_cooccurrence_and_postings_index():
    snap, _catalog = _build()
    index = snap.pilot_configs["p1"]
    # Config weights are submission counts: talent 5, crew+talent 2, illegal 2.
    assert index.upgrade_counts["talent"] == 9
    assert index.upgrade_counts["crew"] == 4
    assert index.upgrade_counts["expensive_mod"] == 2
    assert index.pair_counts[("crew", "talent")] == 4
    assert index.pair_counts[("crew", "expensive_mod")] == 2
    assert index.total_weight == 9
    assert set(index.postings["expensive_mod"]) == {2}
    assert len(index.postings["talent"]) == 3
    assert snap.global_upgrade_prior["talent"] > 0
    assert "p2" in snap.pilot_configs


def test_recency_window_as_of_injection():
    session = seed_recommender_db()
    catalog = snapshot_catalog()
    # as_of 2026-11-20 -> cutoff 2026-08-22, so the 2026-09-01 event is recent too.
    snap = build_snapshot(
        session=session,
        catalog=catalog,
        as_of="2026-11-20",
        data_version="dv1",
    )
    squad_c = next(s for s in snap.squads if s.stats.games == 15)
    # C had 10 recent games at 12-01 (future relative to as_of, not recent) and
    # 5 old games on 09-01 (now inside the window).
    assert squad_c.stats.recent_games == 5
    assert squad_c.stats.recent_wins == 2
    assert squad_c.stats.recent_lists == 1
    # As_of is recorded in metadata.
    assert snap.meta.recency_as_of == "2026-11-20"


def test_snapshot_key_includes_all_version_components(monkeypatch):
    catalog = snapshot_catalog()
    base = snapshot_key(catalog=catalog, data_version="dv1")
    assert base.startswith("recommender_snapshot|schema=")
    assert "points=xwa-50p-2026-10-11" in base
    assert "manifest=fixturehash" in base
    assert "data=dv1" in base

    assert snapshot_key(catalog=catalog, data_version="dv2") != base
    catalog2 = copy.deepcopy(catalog)
    catalog2["manifest_hash"] = "otherhash"
    assert snapshot_key(catalog=catalog2, data_version="dv1") != base
    catalog3 = copy.deepcopy(catalog)
    catalog3["points_date"] = "2026-11-11"
    assert snapshot_key(catalog=catalog3, data_version="dv1") != base
    assert snapshot_key(catalog=catalog, data_version="dv1", code_fingerprint="abc") != base
    monkeypatch.setenv("RECOMMENDER_POOL_DATE_FROM", "2025-10-24")
    assert snapshot_key(catalog=catalog, data_version="dv1") != base
    monkeypatch.delenv("RECOMMENDER_POOL_DATE_FROM")
    assert snapshot_key(catalog=catalog, data_version="dv1", as_of="2026-12-19") != base
    assert snapshot_mod.SNAPSHOT_SCHEMA_VERSION == SNAPSHOT_SCHEMA_VERSION


def test_snapshot_memo_and_force_refresh(monkeypatch):
    session = seed_recommender_db()
    catalog = snapshot_catalog()
    built = build_snapshot(session=session, catalog=catalog, as_of="2026-12-19", data_version="dv1")
    calls = {"n": 0}

    def fake_build(**kwargs):
        calls["n"] += 1
        return built

    monkeypatch.setattr(snapshot_mod, "get_catalog", lambda: catalog)
    monkeypatch.setattr(snapshot_mod, "current_version", lambda: "dv1")
    monkeypatch.setattr(snapshot_mod, "build_snapshot", fake_build)
    snapshot_mod.clear_snapshot_memo()
    s1 = snapshot_mod.get_snapshot(as_of="2026-12-20")
    s2 = snapshot_mod.get_snapshot(as_of="2026-12-20")
    assert s1 is s2
    assert calls["n"] == 1
    snapshot_mod.get_snapshot(as_of="2026-12-20", force_refresh=True)
    assert calls["n"] == 2
    monkeypatch.setattr(snapshot_mod, "current_version", lambda: "dv2")
    snapshot_mod.get_snapshot(as_of="2026-12-20")
    assert calls["n"] == 3
    snapshot_mod.clear_snapshot_memo()
