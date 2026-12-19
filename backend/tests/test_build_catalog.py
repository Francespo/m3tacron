"""Catalog data-fix tests against the real vendored XWA dataset/manifest."""
from __future__ import annotations

import json
from pathlib import Path

from backend.build.catalog import get_catalog, get_catalog_response

from backend.build.rules import validate_squad
from backend.data_structures.data_source import DataSource
from backend.utils.xwing_data.pilots import load_all_pilots
from backend.utils.xwing_data.upgrades import load_all_upgrades

ROOT = Path(__file__).resolve().parents[2]


def test_catalog_meta_and_standard_only_contents():
    catalog = get_catalog()
    response = get_catalog_response()
    assert response.format == "standard_xwa"
    assert response.points_date == "2026-10-11"
    assert response.version
    assert len(response.manifest_hash) == 64
    # Stable across calls.
    assert get_catalog()["manifest_hash"] == catalog["manifest_hash"]

    assert len(catalog["factions"]) == 7
    assert len(catalog["pilots"]) > 500
    assert len(catalog["upgrades"]) > 400
    assert all(p["standard"] is True for p in catalog["pilots"].values())
    fixed_refs = {
        uid
        for p in catalog["pilots"].values()
        for uid in (p.get("standard_loadout") or [])
    }
    assert all(
        u["standard"] is True or uid in fixed_refs
        for uid, u in catalog["upgrades"].items()
    )

    # Extended-only cards (standard=false) are excluded from the Standard catalog.
    assert "supremeleadersnoke" not in catalog["upgrades"]
    assert "lieutenantdormitz" not in catalog["pilots"]
    # A real Standard card is present with normalized integer cost.
    assert catalog["upgrades"]["deathtroopers"]["cost"] == 10
    assert isinstance(catalog["upgrades"]["deathtroopers"]["cost"], int)
    # Standard obstacle catalog + default set.
    assert len(catalog["obstacles"]) == 30
    assert {o["category"] for o in catalog["obstacles"]} == {"asteroid", "debris", "gas"}
    assert all(o["standard"] is True for o in catalog["obstacles"])
    assert catalog["rules"]["obstacles_required"] == 3
    assert len(catalog["default_obstacles"]) == 3
    obstacle_ids = {o["id"] for o in catalog["obstacles"]}
    assert set(catalog["default_obstacles"]) <= obstacle_ids
    assert "gascloud4" in obstacle_ids
    assert "pomasteroid1" in obstacle_ids
    assert len(response.obstacles) == 30
    assert response.default_obstacles == catalog["default_obstacles"]


def test_catalog_pilot_slots_and_standard_loadout_metadata():
    catalog = get_catalog()
    luke = catalog["pilots"]["lukeskywalker"]
    assert luke["slots"] == [
        "Astromech",
        "Modification",
        "Torpedo",
        "Configuration",
        "Force Power",
        "Force Power",
    ]
    assert luke["is_standard_loadout"] is False
    assert luke["cost"] == 14
    assert luke["loadout"] == 10
    assert luke["stats"]["shields"] == 2

    std_pilot = catalog["pilots"]["lieutenantlehuse-evacuationofdqar"]
    assert std_pilot["is_standard_loadout"] is True
    assert "concussionmissiles" in (std_pilot["standard_loadout"] or [])
    assert std_pilot["loadout"] == 0


def test_catalog_multislot_and_slot_grant_shape():
    catalog = get_catalog()
    deathtroopers = catalog["upgrades"]["deathtroopers"]
    assert deathtroopers["slot_options"] == [["Crew", "Crew"]]

    # Two-sided cards with the same slot on both sides need one slot, not two.
    c110p = catalog["upgrades"]["c110p"]
    assert c110p["slot_options"] == [["Astromech"]]

    # A card that can be equipped in either of two slot types exposes both options.
    l337 = catalog["upgrades"]["l337"]
    assert l337["slot_options"] == [["Crew"], ["Configuration"]]

    dropseatbay = catalog["upgrades"]["dropseatbay"]
    assert {"slot": "Crew", "amount": 2} in dropseatbay["slot_grants"]
    # Data names the bar slot "Payload" while the upgrade lists "Device".
    assert {"slot": "Payload", "amount": -1} in dropseatbay["slot_grants"]

    # Payload/Device normalization: a bomb upgrade requires Payload slots.
    protonbombs = catalog["upgrades"]["protonbombs"]
    assert protonbombs["slot_options"] == [["Payload"]]


def test_true_standard_flags_in_backend_loaders_and_generated_manifests():
    xwa_pilots = load_all_pilots(DataSource.XWA)
    xwa_upgrades = load_all_upgrades(DataSource.XWA)
    # Extended-only cards report standard false and valid_in_standard false.
    assert xwa_pilots["lieutenantdormitz"]["standard"] is False
    assert xwa_pilots["lieutenantdormitz"]["valid_in_standard"] is False
    assert xwa_upgrades["supremeleadersnoke"]["standard"] is False
    assert xwa_upgrades["supremeleadersnoke"]["valid_in_standard"] is False
    assert xwa_pilots["lukeskywalker"]["valid_in_standard"] is True
    assert xwa_pilots["lukeskywalker"]["slots"]

    manifest = json.loads((ROOT / "frontend/static/data-xwa/xwing-data.json").read_text())
    luke = manifest["pilots"]["lukeskywalker"]
    assert luke["slots"] == [
        "Astromech",
        "Modification",
        "Torpedo",
        "Configuration",
        "Force Power",
        "Force Power",
    ]
    assert luke["valid_in_standard"] is True
    assert manifest["pilots"]["lieutenantdormitz"]["valid_in_standard"] is False
    assert manifest["upgrades"]["supremeleadersnoke"]["valid_in_standard"] is False
    assert manifest["upgrades"]["c110p"]["cost_value"] == 10
    assert manifest["upgrades"]["c110p"]["standardLoadoutOnly"] is False


def test_catalog_and_manifest_expose_restrictions_with_readable_requirements():
    catalog = get_catalog()
    ablative = catalog["upgrades"]["ablativeplating"]
    assert ablative["restrictions"] == [{"sizes": ["Medium", "Large"]}]
    assert ablative["requirements"] == ["Medium/Large ship"]

    sync = catalog["upgrades"]["synchronizedconsole"]
    assert sync["restrictions"] == [
        {"factions": ["galacticrepublic"]},
        {"action": {"type": "Lock", "difficulty": "White"}},
    ]
    assert any("Galactic Republic" in label for label in sync["requirements"])
    assert any("Requires Target Lock action" in label for label in sync["requirements"])

    # Cards with no restrictions expose an empty readable requirements list.
    assert catalog["upgrades"]["shieldupgrade"]["restrictions"] == []
    assert catalog["upgrades"]["shieldupgrade"]["requirements"] == []

    manifest = json.loads((ROOT / "frontend/static/data-xwa/xwing-data.json").read_text())
    assert manifest["upgrades"]["ablativeplating"]["restrictions"] == [
        {"sizes": ["Medium", "Large"]}
    ]
    assert manifest["upgrades"]["initforthemoneyrebellion"]["restrictions"] == [
        {"factions": ["scumandvillainy"]},
        {"standardized": True},
        {"non-limited": False},
    ]


def test_real_restriction_failure_returns_readable_requirements():
    catalog = get_catalog()
    squad = {
        "schema": "m3tacron.squad.v1",
        "format": "standard_xwa",
        "faction": "rebelalliance",
        "name": "Restricted Test",
        "obstacles": catalog["default_obstacles"],
        "pilots": [
            {"id": "hansolo-modifiedyt1300lightfreighter", "upgrades": {}},
            {"id": "lukeskywalker", "upgrades": {}},
            {"id": "wedgeantilles", "upgrades": {"modification": ["ablativeplating"]}},
        ],
    }
    result = validate_squad(squad, catalog)
    assert result["legal"] is False
    issue = next(e for e in result["errors"] if e["code"] == "upgrade_restriction")
    assert issue["requirements"] == ["Medium/Large ship"]
    assert "Medium/Large ship" in issue["message"]
    assert issue["card_id"] == "ablativeplating"


def test_real_legal_standard_squad_validates():
    catalog = get_catalog()
    squad = {
        "schema": "m3tacron.squad.v1",
        "format": "standard_xwa",
        "faction": "rebelalliance",
        "name": "Test Squad",
        "obstacles": catalog["default_obstacles"],
        "pilots": [
            {"id": "hansolo-modifiedyt1300lightfreighter", "upgrades": {}},
            {"id": "lukeskywalker", "upgrades": {}},
            {"id": "wedgeantilles", "upgrades": {}},
        ],
    }
    result = validate_squad(squad, catalog)
    assert result["legal"] is True
    assert result["points"] == 49
    assert result["ship_count"] == 3
