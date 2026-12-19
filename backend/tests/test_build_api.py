"""API contract tests for /api/build/* endpoints."""
from __future__ import annotations

from fastapi.testclient import TestClient

from backend.main import app

client = TestClient(app)


def test_build_catalog_endpoint_and_format_validation():
    response = client.get("/api/build/catalog?format=standard_xwa")
    assert response.status_code == 200
    data = response.json()
    assert data["format"] == "standard_xwa"
    assert data["points_date"] == "2026-10-11"
    assert len(data["manifest_hash"]) == 64
    assert data["rules"]["points_budget"] == 50
    assert data["rules"]["min_ships"] == 3
    assert data["rules"]["max_ships"] == 8
    assert data["pilots"]["lukeskywalker"]["slots"]
    assert data["upgrades"]["deathtroopers"]["slot_options"] == [["Crew", "Crew"]]
    assert "supremeleadersnoke" not in data["upgrades"]
    assert len(data["obstacles"]) == 30
    assert len(data["default_obstacles"]) == 3
    assert data["pilots"]["lukeskywalker"]["yasb_id"] == 4

    # Default format is Standard XWA.
    assert client.get("/api/build/catalog").status_code == 200
    bad = client.get("/api/build/catalog?format=legacy_x2po")
    assert bad.status_code == 400


def test_build_config_default_discovery_off_and_env_flag(monkeypatch):
    monkeypatch.delenv("BUILD_DISCOVERY_ENABLED", raising=False)
    monkeypatch.delenv("BUILD_SUGGESTIONS_ENABLED", raising=False)
    monkeypatch.delenv("BUILD_PROOF_MIN_LISTS", raising=False)
    response = client.get("/api/build/config")
    assert response.status_code == 200
    data = response.json()
    assert data["format"] == "standard_xwa"
    assert data["features"]["discovery"] is False
    assert data["discovery_enabled"] is False
    assert data["proof_thresholds"] == {"min_lists": 10, "min_games": 20}
    assert len(data["default_obstacles"]) == 3
    assert data["manifest_hash"]

    monkeypatch.setenv("BUILD_DISCOVERY_ENABLED", "true")
    monkeypatch.setenv("BUILD_PROOF_MIN_LISTS", "25")
    monkeypatch.setenv("BUILD_PROOF_MIN_GAMES", "50")
    enabled = client.get("/api/build/config").json()
    assert enabled["features"]["discovery"] is True
    assert enabled["discovery_enabled"] is True
    assert enabled["proof_thresholds"] == {"min_lists": 25, "min_games": 50}


def test_build_validate_endpoint_legal_and_illegal_squads():
    legal_squad = {
        "schema": "m3tacron.squad.v1",
        "format": "standard_xwa",
        "faction": "rebelalliance",
        "name": "API Squad",
        "obstacles": ["coreasteroid2", "coreasteroid4", "coreasteroid5"],
        "pilots": [
            {"id": "hansolo-modifiedyt1300lightfreighter", "upgrades": {}},
            {"id": "lukeskywalker", "upgrades": {}},
            {"id": "wedgeantilles", "upgrades": {}},
        ],
    }
    response = client.post("/api/build/validate", json={"squad": legal_squad})
    assert response.status_code == 200
    data = response.json()
    assert data["format"] == "standard_xwa"
    assert data["squad"]["schema"] == "m3tacron.squad.v1"
    assert data["squad"]["obstacles"] == ["coreasteroid2", "coreasteroid4", "coreasteroid5"]
    result = data["result"]
    assert result["legal"] is True
    assert result["points"] == 49
    assert result["remaining_points"] == 1
    assert len(result["pilots"]) == 3
    assert all("loadout_spent" in p and "loadout_cap" in p for p in result["pilots"])

    illegal_squad = {
        "faction": "rebelalliance",
        "pilots": [{"id": "lukeskywalker", "upgrades": {}}],
    }
    bad = client.post("/api/build/validate", json={"squad": illegal_squad})
    assert bad.status_code == 200
    bad_result = bad.json()["result"]
    assert bad_result["legal"] is False
    codes = [e["code"] for e in bad_result["errors"]]
    assert "min_ships" in codes
    assert "min_points" in codes


def test_build_validate_rejects_unsupported_format_and_bad_body():
    squad = {"faction": "rebelalliance", "pilots": []}
    bad_format = client.post("/api/build/validate", json={"squad": squad, "format": "legacy_x2po"})
    assert bad_format.status_code == 400
    bad_body = client.post("/api/build/validate", json={"nope": True})
    assert bad_body.status_code == 422

    # A raw XWS-like squad body (no {"squad": ...} wrapper) is accepted and normalized.
    raw_body = client.post(
        "/api/build/validate",
        json={
            "faction": "Rebel Alliance",
            "obstacles": ["coreasteroid2", "coreasteroid4", "coreasteroid5"],
            "pilots": [
                {"id": "hansolo-modifiedyt1300lightfreighter", "upgrades": []},
                {"id": "lukeskywalker", "upgrades": {}},
                {"id": "wedgeantilles", "upgrades": {}},
            ],
        },
    )
    assert raw_body.status_code == 200
    assert raw_body.json()["squad"]["schema"] == "m3tacron.squad.v1"
    assert raw_body.json()["squad"]["obstacles"] == ["coreasteroid2", "coreasteroid4", "coreasteroid5"]
    assert raw_body.json()["result"]["points"] == 49
    assert raw_body.json()["result"]["legal"] is True

    # Missing obstacles are reported as a Standard legality error.
    no_obstacles = client.post(
        "/api/build/validate",
        json={
            "faction": "rebelalliance",
            "pilots": [
                {"id": "hansolo-modifiedyt1300lightfreighter", "upgrades": []},
                {"id": "lukeskywalker", "upgrades": {}},
                {"id": "wedgeantilles", "upgrades": {}},
            ],
        },
    )
    assert no_obstacles.status_code == 200
    assert "obstacles_count" in [e["code"] for e in no_obstacles.json()["result"]["errors"]]


def test_build_validate_normalizes_aliases_on_input():
    squad = {
        "faction": "Rebel Alliance",
        "obstacles": ["coreasteroid2", "coreasteroid4", "coreasteroid5"],
        "pilots": [
            {"id": "hansolo-modifiedyt1300lightfreighter", "upgrades": {"crew": ["garsaxon"]}},
            {"id": "lukeskywalker", "upgrades": {}},
            {"id": "wedgeantilles", "upgrades": {}},
        ],
    }
    response = client.post("/api/build/validate", json={"squad": squad})
    assert response.status_code == 200
    data = response.json()
    assert data["squad"]["faction"] == "rebelalliance"
    assert data["squad"]["pilots"][0]["upgrades"].get("crew") == ["garsaxon-crew"]
    assert data["result"]["points"] == 49
