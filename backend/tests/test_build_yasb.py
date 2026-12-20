"""Tests for the YASB XWA 50P permalink encoder."""
from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest

from backend.build.catalog import get_catalog
from backend.build.yasb import (
    YasbEncodeError,
    build_yasb_url,
    encode_yasb_d,
)
from backend.tests.build_fixtures import fake_catalog


def _catalog_with_yasb_ids():
    catalog = fake_catalog()
    for pid, yasb_id in {
        "p1": 11,
        "p2": 12,
        "p3": 13,
        "p_std": 14,
    }.items():
        catalog["pilots"][pid]["yasb_id"] = yasb_id
    for uid, yasb_id in {
        "talent": 101,
        "crew": 102,
    }.items():
        catalog["upgrades"][uid]["yasb_id"] = yasb_id
    return catalog


def test_yasb_d_and_url_include_obstacles_and_name():
    catalog = _catalog_with_yasb_ids()
    squad = {
        "schema": "m3tacron.squad.v1",
        "format": "standard_xwa",
        "faction": "rebelalliance",
        "name": "Rogue — Escadron",
        "obstacles": ["obs1", "obs2", "obs3"],
        "pilots": [
            {"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"]}},
            {"id": "p2", "ship": "shipx", "upgrades": {}},
            {"id": "p3", "ship": "shipx", "upgrades": {"crew": ["crew"]}},
        ],
    }
    payload = encode_yasb_d(squad, catalog)
    assert payload == "v10ZsZ50Z11X101Y12XY13X102"

    url = build_yasb_url(squad, catalog)
    assert url.startswith("https://yasb.app/?")
    parsed = urlparse(url)
    params = parse_qs(parsed.query)
    assert params["f"] == ["Rebel Alliance"]
    assert params["d"] == [payload]
    assert params["sn"] == ["Rogue — Escadron"]
    assert params["obs"] == ["obs1,obs2,obs3"]
    assert "sn=Rogue%20%E2%80%94%20Escadron" in url


def test_yasb_standard_loadout_only_serializes_pilot_id():
    catalog = _catalog_with_yasb_ids()
    squad = {
        "faction": "rebelalliance",
        "name": "Std Loadout",
        "obstacles": ["obs1", "obs2", "obs3"],
        "pilots": [
            {"id": "p_std", "ship": "shipx", "upgrades": {}},
            {"id": "p2", "ship": "shipx", "upgrades": {}},
            {"id": "p3", "ship": "shipx", "upgrades": {}},
        ],
    }
    # Fixed Standard Loadout upgrades are implicit in YASB; no upgrade ids.
    assert encode_yasb_d(squad, catalog) == "v10ZsZ50Z14XY12XY13X"


def test_yasb_encoder_reports_missing_data_cleanly():
    catalog = _catalog_with_yasb_ids()
    base = {
        "faction": "rebelalliance",
        "name": "Test",
        "obstacles": ["obs1", "obs2", "obs3"],
        "pilots": [{"id": "p1", "ship": "shipx", "upgrades": {}}],
    }
    with pytest.raises(YasbEncodeError, match="Unknown faction"):
        build_yasb_url({**base, "faction": "unknownfaction"}, catalog)
    with pytest.raises(YasbEncodeError, match="pilot"):
        encode_yasb_d({**base, "pilots": []}, catalog)
    catalog["pilots"]["p1"]["yasb_id"] = None
    with pytest.raises(YasbEncodeError, match="YASB pilot id"):
        encode_yasb_d(base, catalog)


def test_real_catalog_yasb_encoding_matches_xwa_squad():
    catalog = get_catalog()
    assert all(p.get("yasb_id") is not None for p in catalog["pilots"].values())
    for uid, upgrade in catalog["upgrades"].items():
        if not upgrade.get("standard_loadout_only"):
            assert upgrade.get("yasb_id") is not None, uid
    assert catalog["pilots"]["lukeskywalker"]["yasb_id"] == 4
    assert catalog["upgrades"]["predator"]["yasb_id"] == 127
    assert catalog["upgrades"]["landocalrissian-crew-rebel"]["yasb_id"] == 44
    assert catalog["upgrades"]["garsaxon-crew"]["yasb_id"] == 429
    assert catalog["upgrades"]["ursawren-rebel-crew"]["yasb_id"] == 439

    squad = {
        "schema": "m3tacron.squad.v1",
        "format": "standard_xwa",
        "faction": "rebelalliance",
        "name": "Test Squad",
        "obstacles": catalog["default_obstacles"],
        "pilots": [
            {
                "id": "hansolo-modifiedyt1300lightfreighter",
                "ship": "modifiedyt1300lightfreighter",
                "upgrades": {"crew": ["landocalrissian-crew-rebel"]},
            },
            {"id": "lukeskywalker", "ship": "t65xwing", "upgrades": {}},
            {"id": "wedgeantilles", "ship": "t65xwing", "upgrades": {}},
        ],
    }
    url = build_yasb_url(squad, catalog)
    assert url == (
        "https://yasb.app/?f=Rebel%20Alliance"
        "&d=v10ZsZ50Z42X44Y4XY5X"
        "&sn=Test%20Squad"
        "&obs=coreasteroid2,coreasteroid4,coreasteroid5"
    )
