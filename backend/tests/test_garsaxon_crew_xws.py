"""Gar Saxon crew XWS alias handling across data sources.

Builders emit the bare XWS id `garsaxon` for the Gar Saxon crew upgrade, while
the XWA manifest renamed the crew card to `garsaxon-crew` (the bare id now
belongs to Gar Saxon the pilot). Legacy keeps `garsaxon`. These tests fake the
manifests because the external_data submodule may be empty in a checkout.
"""

import pytest

from backend.api import formatters
from backend.api.formatters import enrich_list_data
from backend.data_structures.data_source import DataSource
from backend.utils.xwing_data import upgrades as upgrades_module
from backend.utils.xwing_data.upgrades import (
    canonical_upgrade_xws,
    get_upgrade_info,
    get_upgrade_slot,
    upgrade_xws_variants,
)


def _crew_upgrade(xws: str) -> dict:
    return {
        "name": "Gar Saxon",
        "xws": xws,
        "limited": 1,
        "cost": {"value": 6},
        "sides": [{"title": "Gar Saxon", "type": "Crew", "slots": ["Crew"]}],
        "slot_category": "crew",
        "slots": ["Crew"],
    }


def _fake_catalog(source: DataSource = DataSource.XWA) -> dict:
    if source == DataSource.XWA:
        return {"garsaxon-crew": _crew_upgrade("garsaxon-crew")}
    return {"garsaxon": _crew_upgrade("garsaxon")}


def _fake_pilot_info(pilot_xws: str, source: DataSource = DataSource.XWA) -> dict:
    return {
        "name": "Test Pilot",
        "xws": pilot_xws,
        "ship": "X-Wing",
        "ship_xws": "xwing",
        "faction": "rebelalliance",
        "cost": 5,
        "loadout": 0,
        "image": "",
        "initiative": 3,
    }


def _fake_list_json(upgrades) -> dict:
    return {
        "signature": "sig",
        "name": "List",
        "faction": "rebelalliance",
        "points": 99,
        "pilots": [{"id": "testpilot", "upgrades": upgrades}],
        "count": 1,
        "games": 0,
        "wins": 0,
        "win_rate": 0.0,
    }


@pytest.fixture
def fake_upgrade_catalogs(monkeypatch):
    monkeypatch.setattr(upgrades_module, "load_all_upgrades", _fake_catalog)
    return _fake_catalog


@pytest.fixture
def fake_manifests(fake_upgrade_catalogs, monkeypatch):
    monkeypatch.setattr(formatters, "get_pilot_info", _fake_pilot_info)
    return fake_upgrade_catalogs


def test_canonical_upgrade_xws_maps_garsaxon_per_source():
    assert canonical_upgrade_xws("garsaxon", DataSource.XWA) == "garsaxon-crew"
    assert canonical_upgrade_xws("garsaxon-crew", DataSource.XWA) == "garsaxon-crew"
    assert canonical_upgrade_xws("garsaxon-crew", DataSource.LEGACY) == "garsaxon"
    assert canonical_upgrade_xws("garsaxon", DataSource.LEGACY) == "garsaxon"


def test_canonical_upgrade_xws_leaves_other_crew_ids_alone():
    # Explicit alias only: no generic `-crew` suffix canonicalization.
    assert canonical_upgrade_xws("r2d2", DataSource.XWA) == "r2d2"
    assert canonical_upgrade_xws("r2d2-crew", DataSource.XWA) == "r2d2-crew"
    assert canonical_upgrade_xws("predator", DataSource.LEGACY) == "predator"


def test_upgrade_xws_variants():
    assert upgrade_xws_variants("garsaxon") == {"garsaxon", "garsaxon-crew"}
    assert upgrade_xws_variants("garsaxon-crew") == {"garsaxon", "garsaxon-crew"}
    assert upgrade_xws_variants("predator") == {"predator"}


def test_get_upgrade_info_resolves_xwa_bare_id_to_crew(fake_upgrade_catalogs):
    info = get_upgrade_info("garsaxon", DataSource.XWA)
    assert info is not None
    assert info["name"] == "Gar Saxon"
    assert info["xws"] == "garsaxon-crew"


def test_get_upgrade_info_resolves_legacy_suffixed_id_to_crew(fake_upgrade_catalogs):
    info = get_upgrade_info("garsaxon-crew", DataSource.LEGACY)
    assert info is not None
    assert info["name"] == "Gar Saxon"
    assert info["xws"] == "garsaxon"


def test_get_upgrade_slot_resolves_bare_id_to_crew(fake_upgrade_catalogs):
    assert get_upgrade_slot("garsaxon", DataSource.XWA) == "Crew"
    assert get_upgrade_slot("garsaxon-crew", DataSource.LEGACY) == "Crew"


def test_enrich_list_data_emits_xwa_canonical_crew_upgrade(fake_manifests):
    data = enrich_list_data(_fake_list_json(["garsaxon"]), DataSource.XWA)

    upg = data.pilots[0].upgrades[0]
    assert upg.xws == "garsaxon-crew"
    assert upg.slot_xws == "crew"
    assert upg.cost == 6
    # XWA points are pilot costs only; upgrade cost is not added.
    assert data.points == 5


def test_enrich_list_data_emits_xwa_canonical_for_slot_dict(fake_manifests):
    data = enrich_list_data(
        _fake_list_json({"crew": ["garsaxon"]}), DataSource.XWA
    )

    upg = data.pilots[0].upgrades[0]
    assert upg.xws == "garsaxon-crew"
    assert upg.slot_xws == "crew"
    assert upg.cost == 6


def test_enrich_list_data_emits_legacy_canonical_crew_upgrade(fake_manifests):
    data = enrich_list_data(_fake_list_json(["garsaxon-crew"]), DataSource.LEGACY)

    upg = data.pilots[0].upgrades[0]
    assert upg.xws == "garsaxon"
    assert upg.slot_xws == "crew"
    assert upg.cost == 6
    assert data.points == 11  # legacy adds the upgrade cost to the pilot total
