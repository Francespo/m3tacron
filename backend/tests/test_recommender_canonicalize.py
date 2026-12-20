"""Canonicalization, tolerant alias resolution, and signature tests."""
from __future__ import annotations

import copy

from backend.recommender.canonicalize import (
    CardResolver,
    canonical_config_key,
    canonical_squad_key,
    canonical_upgrade_ids,
    canonicalize_historical_list,
    loadout_signature,
    normalize_card_refs,
    normalize_faction,
    squad_card_set,
    squad_signature,
)
from backend.recommender.legality import get_catalog

from backend.tests.build_fixtures import fake_catalog


def test_normalize_faction_variants():
    assert normalize_faction("Rebel Alliance") == "rebelalliance"
    assert normalize_faction("Rebel%20Alliance") == "rebelalliance"
    assert normalize_faction("Scum20and20Villainy") == "scumandvillainy"
    assert normalize_faction("imperial") == "galacticempire"
    assert normalize_faction("") == ""
    assert normalize_faction("not-a-faction") == ""


def test_tolerant_resolver_aliases_and_prefixes():
    catalog = copy.deepcopy(fake_catalog())
    catalog["pilots"]["p1"] = {**catalog["pilots"]["p1"], "name": "Pilot One"}
    resolver = CardResolver(catalog)
    assert resolver.resolve_pilot("p1") == "p1"
    assert resolver.resolve_pilot("P1") == "p1"
    assert resolver.resolve_pilot("p1-extra-pack") == "p1"
    # Alias by card name normalised
    assert resolver.resolve_pilot("Pilot One") == "p1"
    assert resolver.resolve_upgrade("talent") == "talent"
    assert resolver.resolve_upgrade("Talent") == "talent"


def test_real_catalog_garsaxon_and_pack_suffix_and_fuzzy_repair():
    catalog = get_catalog()
    resolver = CardResolver(catalog)
    assert resolver.resolve_pilot("lukeskywalker") == "lukeskywalker"
    assert resolver.resolve_pilot("lukeskywalker-battleofyavin") in catalog["pilots"]
    # Gar Saxon crew alias resolves to canonical crew card
    assert resolver.resolve_upgrade("garsaxon") == "garsaxon-crew"
    # Fuzzy repair of corrupted pilot id (documented historical data issue)
    resolved = resolver.resolve_pilot("aftabackba]")
    assert resolved is not None
    assert "aftabackba]" in resolver.repaired_pilots


def test_canonicalize_historical_list_dict_and_flat_upgrades():
    catalog = copy.deepcopy(fake_catalog())
    resolver = CardResolver(catalog)
    rec = canonicalize_historical_list(
        {
            "faction": "Rebel Alliance",
            "version": "50P-2.1.1",
            "pilots": [
                {
                    "id": "p1",
                    "ship": "shipx",
                    "upgrades": {"talent": ["talent"], "crew": ["crew"]},
                },
                {"name": "Pilot Two", "upgrades": ["crew"]},
            ],
        },
        catalog,
        resolver,
    )
    assert rec is not None
    assert rec.faction == "rebelalliance"
    assert rec.errors == []
    assert rec.pilots[0]["id"] == "p1"
    assert rec.pilots[0]["upgrades"]["talent"] == ["talent"]
    assert rec.pilots[1]["id"] == "p2"
    # Flat upgrade list is mapped to its canonical slot key.
    assert rec.pilots[1]["upgrades"]["crew"] == ["crew"]
    assert rec.raw_version == "50P-2.1.1"


def test_canonicalize_reports_unknown_nonstandard_and_mixed_faction():
    catalog = copy.deepcopy(fake_catalog())
    resolver = CardResolver(catalog)
    rec = canonicalize_historical_list(
        {
            "faction": "rebelalliance",
            "pilots": [
                {"id": "p1", "upgrades": {"talent": ["nope"]}},
                {"id": "p_nonstd", "upgrades": {}},
                {"id": "p_empire", "upgrades": {}},
            ],
        },
        catalog,
        resolver,
    )
    assert rec is not None
    codes = {e["code"] for e in rec.errors}
    assert "UNKNOWN_UPGRADE" in codes
    assert "NOT_STANDARD" in codes
    assert "FACTION" in codes
    assert "p_nonstd" in rec.pilot_ids


def test_canonicalize_strips_standard_loadout_fixed_ids():
    catalog = copy.deepcopy(fake_catalog())
    resolver = CardResolver(catalog)
    rec = canonicalize_historical_list(
        {
            "faction": "rebelalliance",
            "pilots": [
                {
                    "id": "p_std",
                    "upgrades": {"astromech": ["fixed_normal"], "talent": ["fixed_only"]},
                }
            ],
        },
        catalog,
        resolver,
    )
    assert rec is not None
    assert rec.errors == []
    # Fixed Standard Loadout upgrades are implicit and stripped.
    assert rec.pilots[0]["upgrades"] == {}


def test_signatures_deterministic_order_independent_and_prefix():
    pilots_a = [
        {"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"], "crew": ["crew"]}},
        {"id": "p2", "ship": "shipx", "upgrades": {}},
    ]
    pilots_b = [
        {"id": "p2", "ship": "shipx", "upgrades": {}},
        {"id": "p1", "ship": "shipx", "upgrades": {"crew": ["crew"], "talent": ["talent"]}},
    ]
    key_a = canonical_squad_key("rebelalliance", ["obs2", "obs1"], pilots_a)
    key_b = canonical_squad_key("rebelalliance", ["obs1", "obs2"], pilots_b)
    assert key_a == key_b
    sig_a = squad_signature("rebelalliance", ["obs1", "obs2"], pilots_a)
    sig_b = squad_signature("rebelalliance", ["obs2", "obs1"], pilots_b)
    assert sig_a == sig_b
    assert sig_a.startswith("sha1_")
    assert len(sig_a) == 17

    l_sig_a = loadout_signature("p1", {"talent": ["talent"], "crew": ["crew"]})
    l_sig_b = loadout_signature("p1", {"crew": ["crew"], "talent": ["talent"]})
    assert l_sig_a == l_sig_b
    assert l_sig_a.startswith("sha1_") and len(l_sig_a) == 17
    assert canonical_config_key("p1", {"crew": ["crew"], "talent": ["talent"]}) == ("p1", ("crew", "talent"))
    assert canonical_upgrade_ids({"a": ["b", "a"]}) == ("a", "b")
    assert squad_card_set(pilots_a) == frozenset({"p1", "p2", "talent", "crew"})
    assert normalize_card_refs(["Pilot One", "Talent", "unknown"], fake_catalog()) == ["p1", "talent", "unknown"]
