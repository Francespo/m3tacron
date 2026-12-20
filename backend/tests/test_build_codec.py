"""Tests for squad documents, tolerant XWS import/export, and share links."""
from __future__ import annotations

import json

import pytest

from backend.build.codec import (
    SquadCodecError,
    build_share_path,
    decode_share_d,
    encode_share_d,
    format_squad_text,
    normalize_squad,
    parse_squad_input,
    to_xws,
)
from backend.build.rules import validate_squad
from backend.tests.build_fixtures import fake_catalog


def _catalog_with_aliases():
    catalog = fake_catalog()
    catalog["pilots"]["fennrau"] = {
        **catalog["pilots"]["p1"],
        "id": "fennrau",
        "xws": "fennrau",
        "name": "Fenn Rau",
        "ship": "shipx",
        "faction": "rebelalliance",
    }
    catalog["pilots"]["garsaxon"] = {
        **catalog["pilots"]["p2"],
        "id": "garsaxon",
        "xws": "garsaxon",
        "name": "Gar Saxon",
    }
    catalog["upgrades"]["garsaxon-crew"] = {
        **catalog["upgrades"]["crew"],
        "id": "garsaxon-crew",
        "xws": "garsaxon-crew",
        "name": "Gar Saxon",
        "slots": ["Crew"],
        "slot_options": [["Crew"]],
    }
    catalog["upgrades"]["predator"] = {
        **catalog["upgrades"]["talent"],
        "id": "predator",
        "xws": "predator",
        "name": "Predator",
        "slots": ["Talent"],
        "slot_options": [["Talent"]],
    }
    return catalog


def test_normalize_tolerant_xws_variants_and_aliases():
    catalog = _catalog_with_aliases()
    raw = {
        "faction": "Rebel Alliance",
        "name": "YASB 2.0",
        "pilots": [
            {
                "id": "fennrau-armedanddangerous",
                "upgrades": {
                    "talent": ["predator-alphastrike"],
                    "crew": ["garsaxon"],
                },
            },
            {
                "name": "p2",
                "upgrades": ["crew"],
            },
            {
                "id": "p3",
                "upgrades": {
                    "talent": [{"xws": "talent"}],
                },
            },
        ],
    }
    normalized = normalize_squad(raw, catalog)

    assert normalized["schema"] == "m3tacron.squad.v1"
    assert normalized["format"] == "standard_xwa"
    assert normalized["faction"] == "rebelalliance"
    assert normalized["name"] == "YASB 2.0"
    assert normalized["pilots"][0]["id"] == "fennrau"
    assert normalized["pilots"][0]["ship"] == "shipx"
    # Pack suffix for upgrades is resolved; Gar Saxon crew alias maps to XWA id.
    assert normalized["pilots"][0]["upgrades"]["talent"] == ["predator"]
    assert normalized["pilots"][0]["upgrades"]["crew"] == ["garsaxon-crew"]
    # Flat list upgrades get grouped under the resolved card's primary slot.
    assert normalized["pilots"][1]["id"] == "p2"
    assert normalized["pilots"][1]["upgrades"] == {"crew": ["crew"]}
    # Dict entries with {xws: ...} are accepted too.
    assert normalized["pilots"][2]["upgrades"] == {"talent": ["talent"]}


def test_normalize_obstacles_tolerant_ids_objects_and_names():
    catalog = fake_catalog()
    raw = {
        "faction": "rebelalliance",
        "pilots": [{"id": "p1"}],
        "obstacles": [{"id": "obs1"}, "OBS2", "Gas Three", "mystery"],
    }
    normalized = normalize_squad(raw, catalog)
    assert normalized["obstacles"] == ["obs1", "obs2", "obs3", "mystery"]


def test_normalize_infers_faction_and_strips_standard_loadout_fixed_cards():
    catalog = fake_catalog()
    raw = {
        "pilots": [
            {
                "id": "p_std",
                "upgrades": {
                    "astromech": ["fixed_normal"],
                    "talent": ["fixed_only", "talent"],
                },
            }
        ]
    }
    normalized = normalize_squad(raw, catalog)
    assert normalized["faction"] == "rebelalliance"
    # Fixed upgrades are implicit in the pilot and are dropped; extra is kept
    # so validation can flag it.
    assert normalized["pilots"][0]["upgrades"] == {"talent": ["talent"]}


def test_share_link_round_trip_and_link_parsing():
    catalog = _catalog_with_aliases()
    doc = {
        "schema": "m3tacron.squad.v1",
        "format": "standard_xwa",
        "faction": "rebelalliance",
        "name": "Rogue — Escadron",
        "obstacles": ["obs1", "obs2", "obs3"],
        "pilots": [
            {"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"]}},
            {"id": "p2", "ship": "shipx", "upgrades": {}},
            {"id": "p3", "ship": "shipx", "upgrades": {}},
        ],
    }
    token = encode_share_d(doc, catalog)
    assert "=" not in token
    assert decode_share_d(token, catalog)["name"] == "Rogue — Escadron"
    assert decode_share_d(token, catalog)["obstacles"] == ["obs1", "obs2", "obs3"]
    assert decode_share_d(token, catalog)["pilots"] == normalize_squad(doc, catalog)["pilots"]

    path = build_share_path(doc, catalog)
    assert path.startswith("/build?d=")
    assert decode_share_d(path, catalog)["name"] == "Rogue — Escadron"
    full = f"https://m3tacron.com{path}"
    assert decode_share_d(full, catalog)["faction"] == "rebelalliance"
    assert parse_squad_input(full, catalog)["pilots"][0]["id"] == "p1"


def test_share_link_rejects_malformed_input():
    catalog = fake_catalog()
    with pytest.raises(SquadCodecError):
        decode_share_d("", catalog)
    with pytest.raises(SquadCodecError):
        decode_share_d("https://m3tacron.com/build?foo=bar", catalog)
    with pytest.raises(SquadCodecError):
        decode_share_d("not-valid-base64-!!!", catalog)
    with pytest.raises(SquadCodecError):
        parse_squad_input("https://yasb.app/?d=abc", catalog)


def test_xws_export_import_round_trip():
    catalog = _catalog_with_aliases()
    doc = {
        "schema": "m3tacron.squad.v1",
        "format": "standard_xwa",
        "faction": "rebelalliance",
        "name": "Round Trip",
        "obstacles": ["obs1", "obs2", "obs3"],
        "pilots": [
            {"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"]}},
            {"id": "p_std", "ship": "shipx", "upgrades": {}},
            {"id": "p3", "ship": "shipx", "upgrades": {"crew": ["crew"]}},
        ],
    }
    xws = to_xws(doc, catalog)
    assert xws["faction"] == "rebelalliance"
    assert xws["obstacles"] == ["obs1", "obs2", "obs3"]
    assert xws["vendor"]["m3tacron"]["schema"] == "m3tacron.squad.v1"
    assert xws["pilots"][0]["upgrades"] == {"talent": ["talent"]}
    # Fixed standard-loadout upgrades are exported for external XWS consumers.
    std_pilot = next(p for p in xws["pilots"] if p["id"] == "p_std")
    assert set(std_pilot["upgrades"].get("astromech", [])) == {"fixed_normal"}
    assert "fixed_only" in std_pilot["upgrades"].get("talent", [])
    assert "points" not in xws

    imported = parse_squad_input(json.dumps(xws), catalog)
    assert imported["name"] == "Round Trip"
    assert imported["obstacles"] == ["obs1", "obs2", "obs3"]
    assert imported["pilots"][0]["upgrades"] == {"talent": ["talent"]}
    assert imported["pilots"][1]["upgrades"] == {}
    assert imported["pilots"][2]["upgrades"] == {"crew": ["crew"]}
    validation = validate_squad(imported, catalog)
    assert validation["legal"] is True
    assert validation["points"] == 48


def test_parse_squad_input_accepts_dict_and_rejects_bad_json():
    catalog = fake_catalog()
    doc = {"faction": "rebelalliance", "pilots": [{"id": "p1"}]}
    assert parse_squad_input(doc, catalog)["pilots"][0]["id"] == "p1"
    with pytest.raises(SquadCodecError):
        parse_squad_input("{broken", catalog)
    with pytest.raises(SquadCodecError):
        parse_squad_input("just some text", catalog)


def test_format_squad_text_uses_current_catalog_data():
    catalog = _catalog_with_aliases()
    doc = {
        "faction": "rebelalliance",
        "name": "Text Test",
        "obstacles": ["obs1", "obs2", "obs3"],
        "pilots": [
            {"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"]}},
            {"id": "p_std", "ship": "shipx", "upgrades": {}},
            {"id": "p3", "ship": "shipx", "upgrades": {"crew": ["crew"]}},
        ],
    }
    text = format_squad_text(doc, catalog)
    assert "Text Test" in text
    assert "Pilot One" in text
    assert "Talent" in text
    assert "Standard loadout:" in text
    assert "/50 pts" in text
    assert "Obstacles: Asteroid One, Debris Two, Gas Three" in text
