"""HTTP contract tests for /api/recommender/* (R0-R5)."""
from __future__ import annotations

from fastapi.testclient import TestClient

from backend.main import app
from backend.recommender import completion as completion_mod
from backend.recommender import lists as lists_mod
from backend.recommender import loadouts as loadouts_mod
from backend.recommender import service as service_mod
from backend.recommender.snapshot import build_snapshot

from backend.tests.recommender_fixtures import seed_recommender_db, snapshot_catalog

client = TestClient(app)


def _fixture(monkeypatch):
    session = seed_recommender_db()
    catalog = snapshot_catalog()
    snap = build_snapshot(session=session, catalog=catalog, as_of="2026-12-19", data_version="dv1")
    monkeypatch.setattr(loadouts_mod, "get_catalog", lambda: catalog)
    monkeypatch.setattr(loadouts_mod, "get_snapshot", lambda **kwargs: snap)
    monkeypatch.setattr(lists_mod, "get_catalog", lambda: catalog)
    monkeypatch.setattr(lists_mod, "get_snapshot", lambda **kwargs: snap)
    monkeypatch.setattr(completion_mod, "get_catalog", lambda: catalog)
    monkeypatch.setattr(completion_mod, "get_snapshot", lambda **kwargs: snap)
    monkeypatch.setattr(service_mod, "get_catalog", lambda: catalog)
    return snap, catalog


def test_loadouts_endpoint_exact_contract(monkeypatch):
    _fixture(monkeypatch)
    response = client.post(
        "/api/recommender/loadouts",
        json={
            "pilot_xws": "p1",
            "faction": "rebelalliance",
            "current_squad_xws": None,
            "exclude_cards": [],
            "owned_card_ids": None,
            "exclude_signatures": [],
            "count": 3,
            "seed": 0,
            "include_experimental": False,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["schema_version"] == "m3ta-rec/v1"
    assert data["points_revision"] == "xwa-50p-2026-10-11"
    assert data["pilot_xws"] == "p1"
    assert data["loadout_budget"] == 10
    assert data["proposals"]
    for proposal in data["proposals"]:
        assert set(proposal) == {
            "signature", "source", "upgrades", "loadout_spent", "adapted_for_points",
            "score", "diversity_tag", "evidence", "neural_meta",
        }
        assert proposal["source"] == "meta_v1"
        assert proposal["neural_meta"] is None
        assert set(proposal["evidence"]) == {"games", "wins", "win_rate", "lists", "show_badge"}
    # owned_card_ids is accepted as a forward-compat no-op.
    noop = client.post(
        "/api/recommender/loadouts",
        json={"pilot_xws": "p1", "owned_card_ids": ["talent"], "count": 3},
    )
    assert noop.status_code == 200
    assert noop.json()["proposals"]


def test_loadouts_endpoint_error_statuses(monkeypatch):
    _fixture(monkeypatch)
    unknown = client.post("/api/recommender/loadouts", json={"pilot_xws": "missing"})
    assert unknown.status_code == 400
    assert unknown.json()["detail"]["code"] == "unknown_pilot"

    bad_faction = client.post(
        "/api/recommender/loadouts",
        json={"pilot_xws": "p1", "faction": "galacticempire"},
    )
    assert bad_faction.status_code == 400
    assert bad_faction.json()["detail"]["code"] == "faction_mismatch"

    bad_count = client.post("/api/recommender/loadouts", json={"pilot_xws": "p1", "count": 0})
    assert bad_count.status_code == 422

    bad_current = client.post(
        "/api/recommender/loadouts",
        json={"pilot_xws": "p1", "current_squad_xws": "{bad"},
    )
    assert bad_current.status_code == 400
    assert bad_current.json()["detail"]["code"] == "invalid_current_squad"


def test_config_endpoint_and_openapi_paths(monkeypatch):
    _fixture(monkeypatch)
    response = client.get("/api/recommender/config")
    assert response.status_code == 200
    data = response.json()
    assert data["schema_version"] == "m3ta-rec/v1"
    assert data["points_revision"] == "xwa-50p-2026-10-11"
    assert data["badge_thresholds"] == {"min_games": 30, "min_lists": 15}
    assert data["recency"]["days"] == 90
    assert data["recency"]["min_recent_games"] == 20
    assert data["recency"]["weight"] == 1.25
    assert data["diversity"]["mmr_lambda"] == 0.72
    assert data["neural_available"] is False
    assert data["experimental_enabled"] is False

    schema = client.get("/openapi.json").json()
    assert "/api/recommender/loadouts" in schema["paths"]
    assert "/api/recommender/config" in schema["paths"]
    assert "/api/recommender/lists" in schema["paths"]
    assert "/api/recommender/complete" in schema["paths"]


def test_forward_compatible_request_schemas():
    from pydantic import ValidationError
    import pytest
    from backend.recommender.schemas import CompleteRequest, ListsRequest

    lists = ListsRequest(
        faction="rebelalliance",
        include_pilots=["lukeskywalker"],
        include_ships=["t65xwing"],
        include_cards=["lukeskywalker", "instinctiveaim"],
        include_mode="any",
        exclude_cards=["protontorpedoes"],
        exclude_mode="all",
        owned_card_ids=["instinctiveaim"],  # accepted no-op
        limit=6,
        offset=0,
    )
    assert lists.include_mode == "any"
    assert lists.exclude_mode == "all"
    assert lists.owned_card_ids == ["instinctiveaim"]
    with pytest.raises(ValidationError):
        ListsRequest(min_points=50, max_points=47)
    complete = CompleteRequest(partial_squad_xws={"faction": "rebelalliance", "pilots": []})
    assert complete.max_points == 50
    assert complete.count == 3


def test_lists_endpoint_contract_and_errors(monkeypatch):
    _fixture(monkeypatch)
    response = client.post("/api/recommender/lists", json={})
    assert response.status_code == 200
    data = response.json()
    assert data["schema_version"] == "m3ta-rec/v1"
    assert data["points_revision"] == "xwa-50p-2026-10-11"
    assert data["total"] == 2
    assert len(data["lists"]) == 2
    for item in data["lists"]:
        assert set(item) == {
            "signature", "faction", "xws", "points", "source", "evidence", "neural_meta",
        }
        assert item["xws"]["obstacles"] == ["obs1", "obs2", "obs3"]
        assert item["neural_meta"] is None
    bad_faction = client.post("/api/recommender/lists", json={"faction": "nope"})
    assert bad_faction.status_code == 400
    assert bad_faction.json()["detail"]["code"] == "invalid_faction"
    bad_bounds = client.post("/api/recommender/lists", json={"min_points": 50, "max_points": 47})
    assert bad_bounds.status_code == 422
    experimental_required = client.post(
        "/api/recommender/lists",
        json={"source_filter": "neural_v2"},
    )
    assert experimental_required.status_code == 400
    assert experimental_required.json()["detail"]["code"] == "experimental_required"


def test_complete_endpoint_contract_and_errors(monkeypatch):
    _fixture(monkeypatch)
    partial = {
        "faction": "rebelalliance",
        "pilots": [{"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"]}}],
    }
    response = client.post(
        "/api/recommender/complete",
        json={"partial_squad_xws": partial, "max_points": 50, "count": 3},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["schema_version"] == "m3ta-rec/v1"
    assert data["points_revision"] == "xwa-50p-2026-10-11"
    assert len(data["proposals"]) == 2
    for proposal in data["proposals"]:
        assert set(proposal) == {
            "signature", "source", "xws", "points", "added",
            "adapted_for_points", "evidence", "neural_meta",
        }
        assert set(proposal["added"]) == {"pilots", "upgrades", "obstacles_defaulted"}
        assert proposal["xws"]["obstacles"] == ["obs1", "obs2", "obs3"]
        assert proposal["neural_meta"] is None
    bad = client.post(
        "/api/recommender/complete",
        json={"partial_squad_xws": {"faction": "rebelalliance", "pilots": [{"id": "nope"}]}},
    )
    assert bad.status_code == 400
    assert bad.json()["detail"]["code"] == "invalid_partial_squad"
    bad_shape = client.post("/api/recommender/complete", json={"max_points": 50})
    assert bad_shape.status_code == 422
    experimental_required = client.post(
        "/api/recommender/complete",
        json={"partial_squad_xws": partial, "source_filter": "neural_v2"},
    )
    assert experimental_required.status_code == 400
    assert experimental_required.json()["detail"]["code"] == "experimental_required"
