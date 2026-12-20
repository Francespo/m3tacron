"""Ready-lists endpoint engine and contract tests (R3)."""
from __future__ import annotations

import json

import pytest

from backend.recommender.errors import RecommenderError
from backend.recommender.lists import recommend_lists
from backend.recommender.schemas import ListsRequest
from backend.recommender.snapshot import build_snapshot

from backend.tests.recommender_fixtures import seed_recommender_db, snapshot_catalog


def _seeded():
    session = seed_recommender_db()
    catalog = snapshot_catalog()
    snap = build_snapshot(session=session, catalog=catalog, as_of="2026-12-19", data_version="dv1")
    return snap, catalog


def test_lists_exact_contract_and_current_legality():
    snap, catalog = _seeded()
    response = recommend_lists(ListsRequest(), snapshot=snap, catalog=catalog)
    data = response.model_dump()
    assert set(data) == {
        "schema_version", "points_revision", "lists", "total", "limit", "offset",
    }
    assert data["schema_version"] == "m3ta-rec/v1"
    assert data["points_revision"] == "xwa-50p-2026-10-11"
    assert data["total"] == 2
    assert data["limit"] == 6 and data["offset"] == 0
    assert len(data["lists"]) == 2
    for item in data["lists"]:
        assert set(item) == {
            "signature", "faction", "xws", "points", "source", "evidence", "neural_meta",
        }
        assert item["signature"].startswith("sha1_") and len(item["signature"]) == 17
        assert item["faction"] == "rebelalliance"
        assert item["points"] == 48
        assert item["source"] == "meta_v1"
        assert item["neural_meta"] is None
        assert set(item["evidence"]) == {"games", "wins", "win_rate", "lists", "show_badge"}
        xws = item["xws"]
        assert xws["faction"] == "rebelalliance"
        assert xws["obstacles"] == ["obs1", "obs2", "obs3"]
        assert [p["id"] for p in xws["pilots"]] == ["p1", "p2", "p3"]
        # Every returned squad is currently 100% legal (no refit/substitution).
        from backend.recommender.legality import validate_squad

        assert validate_squad(xws, catalog)["legal"] is True
    # Over-loadout historical list D is not a ready list.
    signatures = {item["signature"] for item in data["lists"]}
    from backend.recommender.canonicalize import squad_signature

    list_d_sig = squad_signature(
        "rebelalliance",
        ["obs1", "obs2", "obs3"],
        [
            {"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"], "crew": ["crew"], "modification": ["expensive_mod"]}},
            {"id": "p2", "ship": "shipx", "upgrades": {}},
            {"id": "p3", "ship": "shipx", "upgrades": {}},
        ],
    )
    assert list_d_sig not in signatures
    raw = json.dumps(data).lower()
    banned_phrases = (
        bytes.fromhex("696e73756666696369656e742064617461").decode(),
        bytes.fromhex("706f636f2064617469").decode(),
        bytes.fromhex("706f6368652070617274697465").decode(),
        bytes.fromhex("6e6f7420656e6f7567682064617461").decode(),
    )
    for banned in banned_phrases:
        assert banned not in raw


def test_lists_filters_include_exclude_all_any():
    snap, catalog = _seeded()

    def ids(**kwargs):
        req = ListsRequest(**kwargs)
        res = recommend_lists(req, snapshot=snap, catalog=catalog)
        return [item.signature for item in res.lists]

    all_ids = ids()
    assert len(all_ids) == 2

    # Faction filters.
    assert ids(faction="rebelalliance") == all_ids
    assert ids(faction="galacticempire") == []
    with pytest.raises(RecommenderError) as exc:
        ids(faction="not_a_faction")
    assert exc.value.status_code == 400 and exc.value.code == "invalid_faction"

    # include_pilots / include_ships are AND compat constraints.
    assert ids(include_pilots=["p1", "p2"]) == all_ids
    assert ids(include_ships=["shipx"]) == all_ids
    assert ids(include_ships=["shipy"]) == []
    assert ids(include_ships=["doesnotexist"]) == []
    assert ids(include_pilots=["doesnotexist"]) == []

    # include_cards across pilot + upgrade ids, all vs any.
    crew_only = ids(include_cards=["crew"])
    assert len(crew_only) == 1 and crew_only[0] in all_ids
    assert ids(include_cards=["p1"]) == all_ids
    assert ids(include_cards=["p1", "crew"], include_mode="all") == crew_only
    assert ids(include_cards=["p1", "crew"], include_mode="any") == all_ids
    assert ids(include_cards=["p2", "doesnotexist"], include_mode="any") == all_ids
    assert ids(include_cards=["doesnotexist"], include_mode="any") == []
    assert ids(include_cards=["doesnotexist"], include_mode="all") == []

    # exclude_cards any vs all.
    no_crew = ids(exclude_cards=["crew"])
    assert len(no_crew) == 1 and no_crew[0] != crew_only[0]
    assert ids(exclude_cards=["talent", "crew"], exclude_mode="any") == []
    assert ids(exclude_cards=["talent", "crew"], exclude_mode="all") == no_crew
    assert ids(exclude_cards=["crew", "doesnotexist"], exclude_mode="all") == all_ids
    assert ids(exclude_cards=["crew", "doesnotexist"], exclude_mode="any") == no_crew

    # owned_card_ids is accepted but ignored (no-op).
    assert ids(owned_card_ids=[]) == all_ids
    assert ids(owned_card_ids=["talent"]) == all_ids
    assert ids(owned_card_ids=["unrelated"]) == all_ids


def test_lists_points_bounds_and_bounds_validation():
    snap, catalog = _seeded()
    assert len(recommend_lists(ListsRequest(min_points=48, max_points=48), snapshot=snap, catalog=catalog).lists) == 2
    assert recommend_lists(ListsRequest(min_points=49, max_points=50), snapshot=snap, catalog=catalog).lists == []
    assert recommend_lists(ListsRequest(min_points=47, max_points=47), snapshot=snap, catalog=catalog).lists == []
    with pytest.raises(Exception):
        ListsRequest(min_points=50, max_points=47)
    with pytest.raises(Exception):
        ListsRequest(limit=0)
    with pytest.raises(Exception):
        ListsRequest(limit=51)


def test_lists_ranking_deterministic_pagination_no_gaps_or_dups():
    snap, catalog = _seeded()
    full = recommend_lists(ListsRequest(), snapshot=snap, catalog=catalog)
    assert full.total == 2
    first = recommend_lists(ListsRequest(limit=1, offset=0), snapshot=snap, catalog=catalog)
    second = recommend_lists(ListsRequest(limit=1, offset=1), snapshot=snap, catalog=catalog)
    third = recommend_lists(ListsRequest(limit=1, offset=2), snapshot=snap, catalog=catalog)
    assert first.total == second.total == third.total == 2
    assert first.lists[0].signature == full.lists[0].signature
    assert second.lists[0].signature == full.lists[1].signature
    assert third.lists == []
    # Same request/offset is stable.
    again = recommend_lists(ListsRequest(limit=1, offset=0), snapshot=snap, catalog=catalog)
    assert again.model_dump() == first.model_dump()
    # Pure score/evidence ordering: no bucket interleave or MMR applied.
    from backend.recommender.config import get_config
    from backend.recommender.scoring import score_stats

    scores = []
    for item in full.lists:
        squad = snap.squads[snap.squad_by_signature[item.signature]]
        scores.append(score_stats(squad.stats.as_dict(), get_config()))
    assert scores == sorted(scores, reverse=True)


def test_lists_source_filter_requires_experimental_and_meta_only_default():
    snap, catalog = _seeded()
    with pytest.raises(RecommenderError) as exc:
        recommend_lists(ListsRequest(source_filter="neural_v2"), snapshot=snap, catalog=catalog)
    assert exc.value.status_code == 400 and exc.value.code == "experimental_required"
    # Experimental without a provider still serves meta_v1 only.
    res = recommend_lists(
        ListsRequest(include_experimental=True, source_filter="all"),
        snapshot=snap,
        catalog=catalog,
    )
    assert len(res.lists) == 2
    assert all(item.source == "meta_v1" for item in res.lists)
