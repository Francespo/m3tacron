"""Completion endpoint engine and contract tests (R4)."""
from __future__ import annotations

import copy
import json
from datetime import date

import pytest

from backend.recommender.completion import complete_squad
from backend.recommender.errors import RecommenderError
from backend.recommender.schemas import CompleteRequest
from backend.recommender.snapshot import build_snapshot

from backend.tests.recommender_fixtures import (
    add_list_row,
    add_standing,
    add_tournament,
    new_session,
    seed_recommender_db,
    snapshot_catalog,
)


def _seeded():
    session = seed_recommender_db()
    catalog = snapshot_catalog()
    snap = build_snapshot(session=session, catalog=catalog, as_of="2026-12-19", data_version="dv1")
    return snap, catalog


def _partial(pilots, faction="rebelalliance", obstacles=None):
    doc = {"faction": faction, "pilots": pilots}
    if obstacles is not None:
        doc["obstacles"] = obstacles
    return doc


def test_complete_historical_superset_contract_and_delta():
    snap, catalog = _seeded()
    req = CompleteRequest(
        partial_squad_xws=_partial(
            [{"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"]}}]
        )
    )
    response = complete_squad(req, snapshot=snap, catalog=catalog)
    data = response.model_dump()
    assert set(data) == {"schema_version", "points_revision", "proposals"}
    assert data["schema_version"] == "m3ta-rec/v1"
    assert data["points_revision"] == "xwa-50p-2026-10-11"
    assert len(data["proposals"]) == 2
    by_sig = {p["signature"]: p for p in data["proposals"]}
    for proposal in data["proposals"]:
        assert set(proposal) == {
            "signature", "source", "xws", "points", "added",
            "adapted_for_points", "evidence", "neural_meta",
        }
        assert proposal["source"] == "meta_v1"
        assert proposal["neural_meta"] is None
        assert proposal["adapted_for_points"] is False
        assert proposal["points"] == 48
        assert proposal["xws"]["faction"] == "rebelalliance"
        assert proposal["xws"]["obstacles"] == ["obs1", "obs2", "obs3"]
        assert set(proposal["added"]) == {"pilots", "upgrades", "obstacles_defaulted"}
        assert proposal["added"]["obstacles_defaulted"] is True
        assert {p["id"] for p in proposal["added"]["pilots"]} == {"p2", "p3"}
        assert set(proposal["evidence"]) == {"games", "wins", "win_rate", "lists", "show_badge"}
        from backend.recommender.legality import validate_squad

        assert validate_squad(proposal["xws"], catalog)["legal"] is True

    # Ranking: the higher-EB squad (C: p1 talent+crew) comes first and its
    # added delta includes the upgrade added to the pinned partial pilot.
    first = data["proposals"][0]
    assert first["evidence"]["games"] == 15
    assert first["evidence"]["wins"] == 10
    assert first["added"]["upgrades"] == [
        {"pilot_id": "p1", "slot": "crew", "upgrade_xws": "crew"}
    ]
    second = data["proposals"][1]
    assert second["evidence"]["games"] == 26
    assert second["added"]["upgrades"] == []
    assert len(by_sig) == 2

    raw = json.dumps(data).lower()
    banned_phrases = (
        bytes.fromhex("696e73756666696369656e742064617461").decode(),
        bytes.fromhex("706f636f2064617469").decode(),
        bytes.fromhex("706f6368652070617274697465").decode(),
        bytes.fromhex("6e6f7420656e6f7567682064617461").decode(),
    )
    for banned in banned_phrases:
        assert banned not in raw


def test_complete_pinned_upgrades_filters_and_excludes():
    snap, catalog = _seeded()

    crew_pinned = complete_squad(
        CompleteRequest(
            partial_squad_xws=_partial(
                [{"id": "p1", "ship": "shipx", "upgrades": {"crew": ["crew"]}}]
            ),
            count=1,
        ),
        snapshot=snap,
        catalog=catalog,
    )
    assert len(crew_pinned.proposals) == 1
    assert crew_pinned.proposals[0].evidence.games == 15
    assert [
        (u.pilot_id, u.slot, u.upgrade_xws)
        for u in crew_pinned.proposals[0].added.upgrades
    ] == [("p1", "talent", "talent")]

    excluded = complete_squad(
        CompleteRequest(
            partial_squad_xws=_partial(
                [{"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"]}}]
            ),
            exclude_cards=["crew"],
            count=3,
        ),
        snapshot=snap,
        catalog=catalog,
    )
    assert len(excluded.proposals) == 1
    for proposal in excluded.proposals:
        for pilot in proposal.xws["pilots"]:
            for uids in pilot["upgrades"].values():
                assert "crew" not in uids

    # Excluding an added pilot leaves no legal completion in this small pool.
    none = complete_squad(
        CompleteRequest(
            partial_squad_xws=_partial(
                [{"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"]}}]
            ),
            exclude_cards=["p2"],
        ),
        snapshot=snap,
        catalog=catalog,
    )
    assert none.proposals == []

    # exclude_mode=all only drops when all excluded cards are among additions.
    all_mode = complete_squad(
        CompleteRequest(
            partial_squad_xws=_partial(
                [{"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"]}}]
            ),
            exclude_cards=["p2", "doesnotexist"],
            exclude_mode="all",
        ),
        snapshot=snap,
        catalog=catalog,
    )
    assert len(all_mode.proposals) == 2

    # owned_card_ids is accepted but ignored (no-op).
    owned = complete_squad(
        CompleteRequest(
            partial_squad_xws=_partial(
                [{"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"]}}]
            ),
            owned_card_ids=[],
        ),
        snapshot=snap,
        catalog=catalog,
    )
    assert len(owned.proposals) == 2


def test_complete_partial_loadout_refit_sets_adapted_for_points():
    snap, catalog = _seeded()
    req = CompleteRequest(
        partial_squad_xws=_partial(
            [
                {
                    "id": "p1",
                    "ship": "shipx",
                    "upgrades": {
                        "talent": ["talent"],
                        "crew": ["crew"],
                        "modification": ["expensive_mod"],
                    },
                }
            ]
        )
    )
    response = complete_squad(req, snapshot=snap, catalog=catalog)
    assert len(response.proposals) == 1
    proposal = response.proposals[0]
    assert proposal.adapted_for_points is True
    p1 = next(p for p in proposal.xws["pilots"] if p["id"] == "p1")
    assert "expensive_mod" not in [u for uids in p1["upgrades"].values() for u in uids]
    assert proposal.evidence.games == 15


def test_complete_max_points_and_impossible_partials():
    snap, catalog = _seeded()
    partial = _partial([{"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"]}}])
    too_low = complete_squad(
        CompleteRequest(partial_squad_xws=partial, max_points=47),
        snapshot=snap,
        catalog=catalog,
    )
    assert too_low.proposals == []

    too_many = _partial([{"id": "p1", "ship": "shipx", "upgrades": {}} for _ in range(9)])
    assert complete_squad(
        CompleteRequest(partial_squad_xws=too_many), snapshot=snap, catalog=catalog
    ).proposals == []

    over_budget = _partial(
        [
            {"id": "p1", "ship": "shipx", "upgrades": {}},
            {"id": "p2", "ship": "shipx", "upgrades": {}},
            {"id": "p3", "ship": "shipx", "upgrades": {}},
            {"id": "p_other_ship", "ship": "shipy", "upgrades": {}},
        ]
    )
    assert complete_squad(
        CompleteRequest(partial_squad_xws=over_budget), snapshot=snap, catalog=catalog
    ).proposals == []

    for bad in (
        _partial([{"id": "unknown_pilot", "upgrades": {}}]),
        _partial([{"id": "p1", "ship": "shipx", "upgrades": {"talent": ["unknown_up"]}}]),
        _partial([{"id": "p_empire", "ship": "shipx", "upgrades": {}}], faction="rebelalliance"),
        _partial([{"id": "p_nonstd", "ship": "shipx", "upgrades": {}}]),
        _partial([{"id": "p1", "ship": "shipx", "upgrades": {}}], faction="not_a_faction"),
        _partial([{"id": "p1", "ship": "shipx", "upgrades": {}}], obstacles=["obs1", "obs1", "obs2"]),
    ):
        with pytest.raises(RecommenderError) as exc:
            complete_squad(CompleteRequest(partial_squad_xws=bad), snapshot=snap, catalog=catalog)
        assert exc.value.status_code == 400
        assert exc.value.code == "invalid_partial_squad"

    with pytest.raises(RecommenderError) as exc:
        complete_squad(
            CompleteRequest(partial_squad_xws="{not json"),
            snapshot=snap,
            catalog=catalog,
        )
    assert exc.value.status_code == 400 and exc.value.code == "invalid_partial_squad"


def test_complete_preserves_obstacles_and_accepts_json_string():
    snap, catalog = _seeded()
    partial = _partial(
        [{"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"]}}],
        obstacles=["obs4", "obs2", "obs3"],
    )
    response = complete_squad(
        CompleteRequest(partial_squad_xws=json.dumps(partial)),
        snapshot=snap,
        catalog=catalog,
    )
    assert len(response.proposals) == 2
    for proposal in response.proposals:
        assert proposal.xws["obstacles"] == ["obs4", "obs2", "obs3"]
        assert proposal.added.obstacles_defaulted is False


def test_complete_synthesized_fallback_zero_evidence_and_determinism():
    snap, catalog = _seeded()
    partial = _partial([{"id": "p_astromech", "ship": "shipx", "upgrades": {}}])
    first = complete_squad(
        CompleteRequest(partial_squad_xws=partial, count=3),
        snapshot=snap,
        catalog=catalog,
    )
    second = complete_squad(
        CompleteRequest(partial_squad_xws=partial, count=3),
        snapshot=snap,
        catalog=catalog,
    )
    assert first.model_dump() == second.model_dump()
    assert len(first.proposals) == 3
    signatures = [p.signature for p in first.proposals]
    assert len(set(signatures)) == 3
    for proposal in first.proposals:
        assert proposal.source == "meta_v1"
        assert proposal.neural_meta is None
        assert proposal.adapted_for_points is False
        # Synthesized squads not present in the snapshot carry zero evidence.
        assert proposal.evidence.games == 0
        assert proposal.evidence.wins == 0
        assert proposal.evidence.lists == 0
        assert proposal.evidence.show_badge is False
        assert proposal.points == 48
        assert len(proposal.xws["pilots"]) == 3
        assert any(p.id == "p_astromech" for p in proposal.added.pilots) is False
        assert proposal.xws["obstacles"] == ["obs1", "obs2", "obs3"]
        assert proposal.added.obstacles_defaulted is True
        from backend.recommender.legality import validate_squad

        assert validate_squad(proposal.xws, catalog)["legal"] is True


def test_complete_synthesized_respects_excludes():
    snap, catalog = _seeded()
    partial = _partial([{"id": "p_astromech", "ship": "shipx", "upgrades": {}}])
    response = complete_squad(
        CompleteRequest(
            partial_squad_xws=partial,
            exclude_cards=["p1"],
            count=3,
        ),
        snapshot=snap,
        catalog=catalog,
    )
    assert response.proposals
    for proposal in response.proposals:
        assert all(p["id"] != "p1" for p in proposal.xws["pilots"])
        assert all(p.id != "p1" for p in proposal.added.pilots)


def test_complete_duplicate_generic_pilot_multiplicity():
    catalog = copy.deepcopy(snapshot_catalog())
    catalog["pilots"]["p_restricted"]["cost"] = 16
    session = new_session()
    t = add_tournament(session, day=date(2026, 12, 1), name="Dup")
    dup = add_list_row(
        session,
        canonical_signature="sig_dup",
        faction="rebelalliance",
        points=48,
        pilots=[
            {"id": "p_restricted", "ship": "shipx", "upgrades": {}},
            {"id": "p_restricted", "ship": "shipx", "upgrades": {}},
            {"id": "p1", "ship": "shipx", "upgrades": {}},
        ],
    )
    single = add_list_row(
        session,
        canonical_signature="sig_single",
        faction="rebelalliance",
        points=48,
        pilots=[
            {"id": "p_restricted", "ship": "shipx", "upgrades": {}},
            {"id": "p2", "ship": "shipx", "upgrades": {}},
            {"id": "p3", "ship": "shipx", "upgrades": {}},
        ],
    )
    add_standing(session, tournament_id=t, list_id=dup, player_name="A", swiss_wins=4, swiss_losses=1)
    add_standing(session, tournament_id=t, list_id=single, player_name="B", swiss_wins=3, swiss_losses=2)
    snap = build_snapshot(session=session, catalog=catalog, as_of="2026-12-19", data_version="dv1")

    one = complete_squad(
        CompleteRequest(
            partial_squad_xws=_partial([{"id": "p_restricted", "ship": "shipx", "upgrades": {}}]),
            count=2,
        ),
        snapshot=snap,
        catalog=catalog,
    )
    assert len(one.proposals) == 2
    assert all(p.evidence.games > 0 for p in one.proposals)
    two = complete_squad(
        CompleteRequest(
            partial_squad_xws=_partial(
                [
                    {"id": "p_restricted", "ship": "shipx", "upgrades": {}},
                    {"id": "p_restricted", "ship": "shipx", "upgrades": {}},
                ]
            ),
            count=1,
        ),
        snapshot=snap,
        catalog=catalog,
    )
    assert len(two.proposals) == 1
    assert [p["id"] for p in two.proposals[0].xws["pilots"]].count("p_restricted") == 2
    assert two.proposals[0].added.pilots == [
        p for p in two.proposals[0].added.pilots if p.id == "p1"
    ]


def test_complete_source_filter_requires_experimental():
    snap, catalog = _seeded()
    partial = _partial([{"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"]}}])
    with pytest.raises(RecommenderError) as exc:
        complete_squad(
            CompleteRequest(partial_squad_xws=partial, source_filter="neural_v2"),
            snapshot=snap,
            catalog=catalog,
        )
    assert exc.value.status_code == 400 and exc.value.code == "experimental_required"
    res = complete_squad(
        CompleteRequest(partial_squad_xws=partial, include_experimental=True, source_filter="all"),
        snapshot=snap,
        catalog=catalog,
    )
    assert len(res.proposals) == 2


def test_complete_accepts_share_token_input():
    from backend.build.codec import encode_share_d

    snap, catalog = _seeded()
    token = encode_share_d(
        _partial([{"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"]}}]),
        catalog,
    )
    response = complete_squad(
        CompleteRequest(partial_squad_xws=token),
        snapshot=snap,
        catalog=catalog,
    )
    assert len(response.proposals) == 2
    assert all(p.xws["obstacles"] == ["obs1", "obs2", "obs3"] for p in response.proposals)
