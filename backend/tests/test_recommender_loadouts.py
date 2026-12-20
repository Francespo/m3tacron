"""MMR diversity, loadout endpoint engine, and response contract tests."""
from __future__ import annotations

import copy
from dataclasses import replace
from datetime import date

import pytest

from backend.recommender.config import get_config
from backend.recommender.diversity import jaccard, normalize_scores, select_mmr
from backend.recommender.errors import RecommenderError
from backend.recommender.loadouts import recommend_loadouts
from backend.recommender.schemas import LoadoutRequest
from backend.recommender.snapshot import build_snapshot

from backend.tests.build_fixtures import fake_catalog
from backend.tests.recommender_fixtures import (
    add_list_row,
    add_standing,
    add_tournament,
    new_session,
    seed_recommender_db,
    snapshot_catalog,
)


def test_jaccard_and_normalize_scores():
    assert jaccard(frozenset(), frozenset()) == 1.0
    assert jaccard(frozenset({"a"}), frozenset()) == 0.0
    assert jaccard(frozenset({"a", "b"}), frozenset({"b", "c"})) == pytest.approx(1 / 3)
    assert normalize_scores([5.0, 5.0]) == [1.0, 1.0]
    assert normalize_scores([0.0, 10.0]) == [0.0, 1.0]


def _item(name, score, ids):
    return {"name": name, "score": score, "ids": frozenset(ids), "signature": f"sha1_{name}"}


def test_mmr_selection_and_diversity_tags():
    items = [
        _item("aaa", 1.0, {"a"}),
        _item("bbb", 0.99, {"a"}),
        _item("ccc", 0.5, {"b"}),
    ]
    selected = select_mmr(
        items,
        count=3,
        score_fn=lambda x: x["score"],
        set_fn=lambda x: x["ids"],
        signature_fn=lambda x: x["signature"],
        lambda_=0.72,
        tag_threshold=0.5,
        seed=0,
    )
    names = [x[0]["name"] for x in selected]
    tags = [x[1] for x in selected]
    assert names == ["aaa", "bbb", "ccc"]
    assert tags == ["primary", "variant", "alternative"]
    # First two are highly similar; third is distinct.
    assert selected[0][2] == pytest.approx(1.0)
    assert selected[2][2] == pytest.approx(0.0)


def test_mmr_lambda_controls_redundancy_and_seed_is_deterministic():
    items = [
        _item("aaa", 1.0, {"a"}),
        _item("bbb", 0.95, {"a"}),
        _item("ccc", 0.8, {"b"}),
    ]
    high_lambda = select_mmr(
        items, count=2, score_fn=lambda x: x["score"], set_fn=lambda x: x["ids"],
        signature_fn=lambda x: x["signature"], lambda_=0.95, seed=0,
    )
    low_lambda = select_mmr(
        items, count=2, score_fn=lambda x: x["score"], set_fn=lambda x: x["ids"],
        signature_fn=lambda x: x["signature"], lambda_=0.2, seed=0,
    )
    assert high_lambda[1][0]["name"] == "bbb"
    assert low_lambda[1][0]["name"] == "ccc"
    again = select_mmr(
        items, count=2, score_fn=lambda x: x["score"], set_fn=lambda x: x["ids"],
        signature_fn=lambda x: x["signature"], lambda_=0.72, seed=42,
    )
    again2 = select_mmr(
        items, count=2, score_fn=lambda x: x["score"], set_fn=lambda x: x["ids"],
        signature_fn=lambda x: x["signature"], lambda_=0.72, seed=42,
    )
    assert [x[0]["name"] for x in again] == [x[0]["name"] for x in again2]


def _seeded_snapshot_and_catalog():
    session = seed_recommender_db()
    catalog = snapshot_catalog()
    snap = build_snapshot(session=session, catalog=catalog, as_of="2026-12-19", data_version="dv1")
    return snap, catalog


def test_loadout_response_contract_and_evidence():
    snap, catalog = _seeded_snapshot_and_catalog()
    response = recommend_loadouts(
        LoadoutRequest(pilot_xws="p1", count=3),
        snapshot=snap,
        catalog=catalog,
    )
    data = response.model_dump()
    assert set(data) == {
        "schema_version", "points_revision", "pilot_xws", "loadout_budget", "proposals"
    }
    assert data["schema_version"] == "m3ta-rec/v1"
    assert data["points_revision"] == "xwa-50p-2026-10-11"
    assert data["pilot_xws"] == "p1"
    assert data["loadout_budget"] == 10
    assert len(data["proposals"]) == 2
    for proposal in data["proposals"]:
        assert set(proposal) == {
            "signature", "source", "upgrades", "loadout_spent", "adapted_for_points",
            "score", "diversity_tag", "evidence", "neural_meta",
        }
        assert proposal["source"] == "meta_v1"
        assert proposal["signature"].startswith("sha1_") and len(proposal["signature"]) == 17
        assert proposal["neural_meta"] is None
        assert proposal["diversity_tag"] in {"primary", "variant", "alternative"}
        assert set(proposal["evidence"]) == {"games", "wins", "win_rate", "lists", "show_badge"}
        assert proposal["adapted_for_points"] is False
    assert [p["diversity_tag"] for p in data["proposals"]] == ["primary", "alternative"]


def test_loadout_excludes_signatures_and_exclude_cards_modes():
    snap, catalog = _seeded_snapshot_and_catalog()
    first = recommend_loadouts(LoadoutRequest(pilot_xws="p1", count=3), snapshot=snap, catalog=catalog)
    assert first.proposals
    first_sig = first.proposals[0].signature
    second = recommend_loadouts(
        LoadoutRequest(pilot_xws="p1", count=3, exclude_signatures=[first_sig]),
        snapshot=snap,
        catalog=catalog,
    )
    assert all(p.signature != first_sig for p in second.proposals)
    assert len(second.proposals) == len(first.proposals) - 1

    excluded = recommend_loadouts(
        LoadoutRequest(pilot_xws="p1", exclude_cards=["crew"], count=3),
        snapshot=snap,
        catalog=catalog,
    )
    assert [p.upgrades for p in excluded.proposals] == [{"talent": ["talent"]}]

    # exclude_mode=all only drops configs containing all excluded cards.
    mode_all = recommend_loadouts(
        LoadoutRequest(pilot_xws="p1", exclude_cards=["crew", "talent"], exclude_mode="all", count=3),
        snapshot=snap,
        catalog=catalog,
    )
    assert [p.upgrades for p in mode_all.proposals] == [{"talent": ["talent"]}]


def test_loadout_refit_sets_adapted_for_points():
    snap, catalog = _seeded_snapshot_and_catalog()
    records = snap.loadouts_by_pilot["p1"]
    illegal = next(r for r in records if not r.fragment_legal)
    only_illegal = replace(snap, loadouts_by_pilot={**snap.loadouts_by_pilot, "p1": (illegal,)})
    response = recommend_loadouts(
        LoadoutRequest(pilot_xws="p1", count=1),
        snapshot=only_illegal,
        catalog=catalog,
    )
    assert len(response.proposals) == 1
    proposal = response.proposals[0]
    assert proposal.adapted_for_points is True
    assert proposal.loadout_spent <= 10
    assert "expensive_mod" not in [u for uids in proposal.upgrades.values() for u in uids]
    assert proposal.evidence.games == 16


def test_loadout_standard_loadout_pilot_returns_fixed_proposal():
    snap, catalog = _seeded_snapshot_and_catalog()
    response = recommend_loadouts(
        LoadoutRequest(pilot_xws="p_std", count=3),
        snapshot=snap,
        catalog=catalog,
    )
    assert len(response.proposals) == 1
    p = response.proposals[0]
    assert response.loadout_budget == 0
    all_uids = {u for uids in p.upgrades.values() for u in uids}
    assert all_uids == {"fixed_normal", "fixed_only"}
    assert p.evidence.games == 0 and p.evidence.show_badge is False


def test_loadout_errors_and_current_squad_context():
    snap, catalog = _seeded_snapshot_and_catalog()
    with pytest.raises(RecommenderError) as exc:
        recommend_loadouts(LoadoutRequest(pilot_xws="nope"), snapshot=snap, catalog=catalog)
    assert exc.value.status_code == 400 and exc.value.code == "unknown_pilot"

    with pytest.raises(RecommenderError) as exc:
        recommend_loadouts(
            LoadoutRequest(pilot_xws="p1", faction="galacticempire"),
            snapshot=snap,
            catalog=catalog,
        )
    assert exc.value.status_code == 400 and exc.value.code == "faction_mismatch"

    with pytest.raises(RecommenderError) as exc:
        recommend_loadouts(
            LoadoutRequest(pilot_xws="p1", current_squad_xws="{not json"),
            snapshot=snap,
            catalog=catalog,
        )
    assert exc.value.status_code == 400 and exc.value.code == "invalid_current_squad"

    current = {
        "schema": "m3tacron.squad.v1",
        "format": "standard_xwa",
        "faction": "rebelalliance",
        "name": "",
        "obstacles": ["obs1", "obs2", "obs3"],
        "pilots": [
            {"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"]}},
            {"id": "p2", "ship": "shipx", "upgrades": {}},
            {"id": "p3", "ship": "shipx", "upgrades": {}},
        ],
    }
    response = recommend_loadouts(
        LoadoutRequest(pilot_xws="p1", current_squad_xws=current, count=2),
        snapshot=snap,
        catalog=catalog,
    )
    assert response.proposals
    assert response.pilot_xws == "p1"

    wrong_faction = copy.deepcopy(current)
    wrong_faction["faction"] = "galacticempire"
    wrong_faction["pilots"] = [{"id": "p_empire", "ship": "shipx", "upgrades": {}}]
    with pytest.raises(RecommenderError) as exc:
        recommend_loadouts(
            LoadoutRequest(pilot_xws="p1", current_squad_xws=wrong_faction),
            snapshot=snap,
            catalog=catalog,
        )
    assert exc.value.status_code == 400 and exc.value.code == "faction_mismatch"


def test_loadout_request_path_does_not_open_db(monkeypatch):
    session = seed_recommender_db()
    catalog = snapshot_catalog()
    snap = build_snapshot(session=session, catalog=catalog, as_of="2026-12-19", data_version="dv1")

    def boom(*args, **kwargs):
        raise AssertionError("database accessed on request path")

    monkeypatch.setattr("backend.recommender.snapshot.engine", type("E", (), {"connect": boom})())
    response = recommend_loadouts(
        LoadoutRequest(pilot_xws="p1", count=2),
        snapshot=snap,
        catalog=catalog,
    )
    assert response.pilot_xws == "p1"
    assert len(response.proposals) == 2


def _standard_loadout_snapshot(*, drift: bool):
    session = new_session()
    catalog = snapshot_catalog()
    tournament_id = add_tournament(session, day=date(2026, 12, 1))
    upgrades = {"talent": ["talent"]} if drift else {"talent": ["fixed_normal", "fixed_only"]}
    list_id = add_list_row(
        session,
        canonical_signature="sl_row",
        faction="rebelalliance",
        points=48,
        pilots=[
            {"id": "p_std", "ship": "shipx", "upgrades": upgrades},
            {"id": "p2", "ship": "shipx", "upgrades": {}},
            {"id": "p3", "ship": "shipx", "upgrades": {}},
        ],
    )
    add_standing(
        session,
        tournament_id=tournament_id,
        list_id=list_id,
        player_name="SL Player",
        swiss_wins=5,
        swiss_losses=3,
    )
    snap = build_snapshot(session=session, catalog=catalog, as_of="2026-12-19", data_version="dv1")
    return snap, catalog


def test_standard_loadout_attaches_historical_evidence_and_marks_drift():
    snap, catalog = _standard_loadout_snapshot(drift=False)
    response = recommend_loadouts(
        LoadoutRequest(pilot_xws="p_std", count=1), snapshot=snap, catalog=catalog
    )
    assert len(response.proposals) == 1
    proposal = response.proposals[0]
    assert proposal.adapted_for_points is False
    assert proposal.evidence.games == 8
    assert proposal.evidence.wins == 5

    drifted_snap, drifted_catalog = _standard_loadout_snapshot(drift=True)
    drifted = recommend_loadouts(
        LoadoutRequest(pilot_xws="p_std", count=1),
        snapshot=drifted_snap,
        catalog=drifted_catalog,
    )
    assert len(drifted.proposals) == 1
    assert drifted.proposals[0].adapted_for_points is True
    assert drifted.proposals[0].signature == proposal.signature
    assert drifted.proposals[0].evidence.games == 8
