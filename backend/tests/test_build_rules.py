"""Tests for the XWA Standard (50P) legality/points engine."""
from __future__ import annotations

import pytest

from backend.build.rules import validate_squad
from backend.tests.build_fixtures import fake_catalog


def _squad(pilots, faction="rebelalliance", name="Test", obstacles=None):
    return {
        "schema": "m3tacron.squad.v1",
        "format": "standard_xwa",
        "faction": faction,
        "name": name,
        "pilots": pilots,
        "obstacles": ["obs1", "obs2", "obs3"] if obstacles is None else obstacles,
    }


def _codes(result):
    return [e["code"] for e in result["errors"]]


def _pilot(pilot_id, upgrades=None, ship=None):
    return {"id": pilot_id, "ship": ship or "", "upgrades": upgrades or {}}


def test_legal_standard_squad_and_loadout_calculation():
    catalog = fake_catalog()
    squad = _squad([
        _pilot("p1", {"talent": ["talent"]}),
        _pilot("p2", {"crew": ["crew"]}),
        _pilot("p3"),
    ])
    result = validate_squad(squad, catalog)

    assert result["legal"] is True
    assert result["errors"] == []
    assert result["points"] == 48
    assert result["budget"] == 50
    assert result["remaining_points"] == 2
    assert result["ship_count"] == 3

    p1 = result["pilots"][0]
    assert p1["points"] == 16
    assert p1["loadout_cap"] == 10
    assert p1["loadout_spent"] == 3
    assert p1["loadout_remaining"] == 7
    assert [u["id"] for u in p1["upgrades"]] == ["talent"]


def test_budget_and_standard_squad_minimums():
    catalog = fake_catalog()

    two_ships = validate_squad(_squad([_pilot("p1"), _pilot("p2")]), catalog)
    assert "min_ships" in _codes(two_ships)
    assert "min_points" in _codes(two_ships)
    assert two_ships["legal"] is False

    over_budget = validate_squad(
        _squad([
            _pilot("p1"),
            _pilot("p2"),
            _pilot("p_other_ship"),
            _pilot("p_boost"),
        ]),
        catalog,
    )
    assert over_budget["points"] == 64
    assert over_budget["remaining_points"] == -14
    assert "over_budget" in _codes(over_budget)

    too_many = validate_squad(
        _squad([_pilot("p1")] * 9),
        catalog,
    )
    assert "max_ships" in _codes(too_many)


def test_loadout_cap_is_enforced_per_pilot():
    catalog = fake_catalog()
    # p1 has loadout 1; one Crew card costs 2 loadout points.
    catalog["pilots"]["p1"]["loadout"] = 1
    squad = _squad([_pilot("p1", {"crew": ["crew"]}), _pilot("p2"), _pilot("p3")])
    result = validate_squad(squad, catalog)
    assert "loadout_exceeded" in _codes(result)
    p1 = result["pilots"][0]
    assert p1["loadout_spent"] == 2
    assert p1["loadout_remaining"] == -1
    assert result["legal"] is False


def test_multi_slot_upgrade_requires_two_slots():
    catalog = fake_catalog()
    # p1 only has one Crew slot -> cannot equip a Crew+Crew card.
    p1 = _pilot("p1", {"crew": ["double_crew"]})
    result = validate_squad(_squad([p1, _pilot("p2"), _pilot("p3")]), catalog)
    assert "slot_requirement" in _codes(result)
    assert result["legal"] is False

    catalog["pilots"]["p1"]["slots"] = ["Talent", "Crew", "Crew", "Modification"]
    result = validate_squad(_squad([p1, _pilot("p2"), _pilot("p3")]), catalog)
    assert result["legal"] is True


def test_overlapping_single_slot_upgrades_are_detected():
    catalog = fake_catalog()
    catalog["pilots"]["p1"]["slots"] = ["Crew"]
    # Two different non-limited crew cards in one Crew slot.
    catalog["upgrades"]["crew2"] = dict(catalog["upgrades"]["crew"], id="crew2", xws="crew2", name="Crew Two", limited=0)
    squad = _squad([_pilot("p1", {"crew": ["crew", "crew2"]}), _pilot("p2"), _pilot("p3")])
    result = validate_squad(squad, catalog)
    assert "slot_allocation" in _codes(result)
    assert result["legal"] is False


def test_slot_grants_add_required_slots_and_negative_grants_count():
    catalog = fake_catalog()
    # p_grants only has Modification; mod_grant adds a Crew slot.
    without_grant = validate_squad(
        _squad([_pilot("p_grants", {"crew": ["crew"]}), _pilot("p2"), _pilot("p3")]),
        catalog,
    )
    assert "slot_requirement" in _codes(without_grant)

    with_grant = validate_squad(
        _squad([_pilot("p_grants", {"modification": ["mod_grant"], "crew": ["crew"]}), _pilot("p2"), _pilot("p3")]),
        catalog,
    )
    assert with_grant["legal"] is True

    catalog["upgrades"]["mod_take"] = dict(
        catalog["upgrades"]["mod_grant"],
        id="mod_take",
        xws="mod_take",
        name="Take Slot",
        slot_grants=[{"slot": "Modification", "amount": -1}],
    )
    catalog["upgrades"]["mod_extra"] = dict(
        catalog["upgrades"]["mod_grant"],
        id="mod_extra",
        xws="mod_extra",
        name="Extra Mod",
        slot_grants=[],
    )
    negative = validate_squad(
        _squad([_pilot("p_grants", {"modification": ["mod_take", "mod_extra"]}), _pilot("p2"), _pilot("p3")]),
        catalog,
    )
    assert "slot_requirement" in _codes(negative) or "slot_capacity" in _codes(negative)


def test_standard_only_and_standard_loadout_only_cards_are_rejected():
    catalog = fake_catalog()
    result = validate_squad(
        _squad([
            _pilot("p1", {"crew": ["old_card"], "talent": ["fixed_only"]}),
            _pilot("p_nonstd"),
            _pilot("p3"),
        ]),
        catalog,
    )
    assert "not_standard" in _codes(result)
    assert "standard_loadout_only" in _codes(result)
    # p_nonstd contributes another not_standard.
    assert sum(1 for c in _codes(result) if c == "not_standard") == 2


def test_faction_and_ship_legality():
    catalog = fake_catalog()
    result = validate_squad(
        _squad([
            _pilot("p1", ship="shipy"),
            _pilot("p_empire"),
            _pilot("p3"),
        ]),
        catalog,
    )
    assert "faction_mismatch" in _codes(result)
    assert "ship_mismatch" in _codes(result)

    bad_faction = validate_squad(_squad([_pilot("p1"), _pilot("p2"), _pilot("p3")], faction="notafaction"), catalog)
    assert "faction_invalid" in _codes(bad_faction)


def test_limited_rule_counts_by_name_across_cards():
    catalog = fake_catalog()
    # Same named upgrade twice on two ships -> Limited 1 violation.
    result = validate_squad(
        _squad([
            _pilot("p1", {"talent": ["shared_name"]}),
            _pilot("p2", {"talent": ["shared_name"]}),
            _pilot("p3"),
        ]),
        catalog,
    )
    assert "limited" in _codes(result)
    assert result["legal"] is False

    # Pilot and upgrade sharing a limited name count together.
    result2 = validate_squad(
        _squad([
            _pilot("p_limited_shared"),
            _pilot("p2", {"talent": ["shared_name"]}),
            _pilot("p3"),
        ]),
        catalog,
    )
    assert "limited" in _codes(result2)

    # Limited 2 allows two copies, not three.
    result3 = validate_squad(
        _squad([
            _pilot("p1", {"crew": ["twin"]}),
            _pilot("p2", {"crew": ["twin"]}),
            _pilot("p3"),
        ]),
        catalog,
    )
    assert "limited" not in _codes(result3)
    result4 = validate_squad(
        _squad([
            _pilot("p1", {"crew": ["twin"]}),
            _pilot("p2", {"crew": ["twin"]}),
            _pilot("p3", {"crew": ["twin"]}),
        ]),
        catalog,
    )
    assert "limited" in _codes(result4)


def test_restricted_list_cap_and_standard_loadout_contribution():
    catalog = fake_catalog()
    catalog["upgrades"]["restricted_thing"]["limited"] = 0
    result = validate_squad(
        _squad([
            _pilot("p1", {"talent": ["restricted_thing"]}),
            _pilot("p2", {"talent": ["restricted_thing"]}),
            _pilot("p3", {"talent": ["restricted_thing"]}),
        ]),
        catalog,
    )
    assert "restricted" in _codes(result)
    assert result["legal"] is False

    # Two is within Restricted-2.
    result2 = validate_squad(
        _squad([
            _pilot("p1", {"talent": ["restricted_thing"]}),
            _pilot("p2", {"talent": ["restricted_thing"]}),
            _pilot("p3"),
        ]),
        catalog,
    )
    assert "restricted" not in _codes(result2)

    # Generic restricted pilot: 2 copies allowed, 3 not.
    catalog["pilots"]["p_restricted"]["slots"] = ["Crew"]
    ok = validate_squad(_squad([_pilot("p_restricted"), _pilot("p2"), _pilot("p3")]), catalog)
    assert "restricted" not in _codes(ok)
    bad = validate_squad(
        _squad([_pilot("p_restricted"), _pilot("p_restricted"), _pilot("p_restricted"),
                _pilot("p1"), _pilot("p2")]),
        catalog,
    )
    assert "restricted" in _codes(bad)


def test_standard_loadout_pilot_has_fixed_upgrades_and_no_extra_slots():
    catalog = fake_catalog()
    result = validate_squad(_squad([_pilot("p_std"), _pilot("p2"), _pilot("p3")]), catalog)
    assert result["legal"] is True
    p_std = result["pilots"][0]
    assert p_std["loadout_cap"] == 0
    assert p_std["loadout_spent"] == 0
    fixed = [u for u in p_std["upgrades"] if u["fixed"]]
    assert {u["id"] for u in fixed} == {"fixed_normal", "fixed_only"}
    assert all(u["cost"] == 0 for u in fixed)

    extra = validate_squad(
        _squad([_pilot("p_std", {"talent": ["talent"]}), _pilot("p2"), _pilot("p3")]),
        catalog,
    )
    assert "standard_loadout" in _codes(extra)
    assert extra["legal"] is False


def test_standard_loadout_fixed_restricted_cards_count_toward_caps():
    catalog = fake_catalog()
    # fixed_normal is Restricted-1 and Limited-1 on p_std; another copy on
    # p_astromech must violate the caps.
    result = validate_squad(
        _squad([_pilot("p_std"), _pilot("p_astromech", {"astromech": ["fixed_normal"]}), _pilot("p3")]),
        catalog,
    )
    codes = _codes(result)
    assert "limited" in codes
    assert "restricted" in codes


def test_solitary_allows_only_one_card_of_upgrade_type():
    catalog = fake_catalog()
    result = validate_squad(
        _squad([
            _pilot("p_relay_a", {"tactical-relay": ["sol1"]}),
            _pilot("p_relay_b", {"tactical-relay": ["sol2"]}),
            _pilot("p3"),
        ]),
        catalog,
    )
    assert "solitary" in _codes(result)
    assert result["legal"] is False

    single = validate_squad(
        _squad([
            _pilot("p_relay_a", {"tactical-relay": ["sol1"]}),
            _pilot("p2"),
            _pilot("p3"),
        ]),
        catalog,
    )
    assert "solitary" not in _codes(single)
    assert single["legal"] is True


def test_standardized_requires_same_ship_type_to_equip_it():
    catalog = fake_catalog()
    catalog["pilots"]["p1"]["slots"] = ["Modification"]
    catalog["pilots"]["p2"]["slots"] = ["Modification"]
    catalog["pilots"]["p3"]["slots"] = ["Modification"]
    catalog["upgrades"]["std_card"]["cost"] = 0
    # Keep p3 on a different chassis so only p1/p2 share the standardized type.
    catalog["pilots"]["p3"]["ship"] = "shipy"

    only_one = validate_squad(
        _squad([_pilot("p1", {"modification": ["std_card"]}), _pilot("p2"), _pilot("p3")]),
        catalog,
    )
    assert "standardized" in _codes(only_one)
    assert only_one["legal"] is False

    both = validate_squad(
        _squad([
            _pilot("p1", {"modification": ["std_card"]}),
            _pilot("p2", {"modification": ["std_card"]}),
            _pilot("p3"),
        ]),
        catalog,
    )
    assert "standardized" not in _codes(both)
    assert both["legal"] is True

    # Standard Loadout ships ignore the standardized restriction.
    catalog["pilots"]["p_std"]["slots"] = []
    catalog["pilots"]["p_std"]["standard_loadout"] = ["fixed_normal", "fixed_only"]
    with_stdloadout = validate_squad(
        _squad([_pilot("p1", {"modification": ["std_card"]}), _pilot("p2", {"modification": ["std_card"]}), _pilot("p_std")]),
        catalog,
    )
    assert "standardized" not in _codes(with_stdloadout)


@pytest.mark.parametrize(
    "upgrade_id,pilot_id",
    [
        ("r_faction", "p1"),
        ("r_size", "p1"),
        ("r_ship", "p1"),
        ("r_keyword", "p1"),
        ("r_action", "p1"),
        ("r_arc", "p1"),
        ("r_shields", "p1"),
        ("r_initiative", "p_init5"),
        ("r_name", "p2"),
        ("r_ability", "p_ability_other"),
        ("r_force", "p1"),
    ],
)
def test_upgrade_restrictions_reject_non_matching_ship(upgrade_id, pilot_id):
    catalog = fake_catalog()
    cat_upgrade = catalog["upgrades"][upgrade_id]
    slot_key = {
        "Gunner": "gunner",
        "Modification": "modification",
        "Force Power": "force-power",
    }.get(cat_upgrade["type"], cat_upgrade["type"].lower())
    # Give the pilot the required slot so only the restriction can fail.
    if cat_upgrade["type"] not in catalog["pilots"][pilot_id]["slots"]:
        catalog["pilots"][pilot_id]["slots"] = list(catalog["pilots"][pilot_id]["slots"]) + [cat_upgrade["type"]]
    squad = _squad([_pilot(pilot_id, {slot_key: [upgrade_id]}), _pilot("p2"), _pilot("p3")])
    result = validate_squad(squad, catalog)
    assert "upgrade_restriction" in _codes(result)


def test_upgrade_restrictions_accept_matching_ship():
    catalog = fake_catalog()
    catalog["pilots"]["p_boost"]["slots"] = ["Talent"]
    catalog["pilots"]["p_rear"]["slots"] = ["Gunner"]
    catalog["pilots"]["p_shields3"]["slots"] = ["Modification"]
    catalog["pilots"]["p_dark"]["slots"] = ["Force Power"]
    catalog["pilots"]["p1"]["slots"] = list(catalog["pilots"]["p1"]["slots"]) + ["Talent", "Modification"]

    checks = [
        ("p_boost", "r_action", "talent"),
        ("p_rear", "r_arc", "gunner"),
        ("p_shields3", "r_shields", "modification"),
        ("p_dark", "r_force", "force-power"),
        ("p1", "r_name", "talent"),
        ("p1", "r_ability", "modification"),
        ("p1", "r_initiative", "talent"),
    ]
    for pilot_id, upgrade_id, slot_key in checks:
        catalog["pilots"][pilot_id]["slots"] = list(dict.fromkeys(
            catalog["pilots"][pilot_id]["slots"] + [catalog["upgrades"][upgrade_id]["type"]]
        ))
        result = validate_squad(
            _squad([_pilot(pilot_id, {slot_key: [upgrade_id]}), _pilot("p2"), _pilot("p3")]),
            catalog,
        )
        assert "upgrade_restriction" not in _codes(result), (pilot_id, upgrade_id, _codes(result))


def test_energy_restriction_and_multiple_failure_labels():
    catalog = fake_catalog()
    blocked = validate_squad(
        _squad([_pilot("p1", {"modification": ["r_energy"]}), _pilot("p2"), _pilot("p3")]),
        catalog,
    )
    energy_issue = next(e for e in blocked["errors"] if e["code"] == "upgrade_restriction")
    assert energy_issue["requirements"] == ["Energy 5 or higher"]

    allowed = validate_squad(
        _squad([_pilot("p_energy", {"modification": ["r_energy"]}), _pilot("p2"), _pilot("p3")]),
        catalog,
    )
    assert "upgrade_restriction" not in _codes(allowed)

    multi = validate_squad(
        _squad([_pilot("p1", {"talent": ["r_multi"]}), _pilot("p2"), _pilot("p3")]),
        catalog,
    )
    multi_issue = next(e for e in multi["errors"] if e["code"] == "upgrade_restriction")
    assert multi_issue["requirements"] == [
        "Galactic Empire faction",
        "Requires Boost action (Red)",
    ]
    assert "Galactic Empire faction" in multi_issue["message"]
    assert "Requires Boost action (Red)" in multi_issue["message"]


def test_non_limited_restriction_requires_unlimited_pilot():
    catalog = fake_catalog()
    blocked = validate_squad(
        _squad([_pilot("p1", {"talent": ["r_nonlimited"]}), _pilot("p2"), _pilot("p3")]),
        catalog,
    )
    assert "upgrade_restriction" in _codes(blocked)
    issue = next(e for e in blocked["errors"] if e["code"] == "upgrade_restriction")
    assert issue["requirements"] == ["Non-limited ship"]
    assert "Non-limited ship" in issue["message"]

    allowed = validate_squad(
        _squad([_pilot("p_unlimited", {"talent": ["r_nonlimited"]}), _pilot("p2"), _pilot("p3")]),
        catalog,
    )
    assert "upgrade_restriction" not in _codes(allowed)

    # A false non-limited flag does not add a restriction.
    unchanged = validate_squad(
        _squad([_pilot("p1", {"talent": ["r_nonlimited_false"]}), _pilot("p2"), _pilot("p3")]),
        catalog,
    )
    assert "upgrade_restriction" not in _codes(unchanged)


def test_restriction_failures_expose_readable_requirement_labels():
    catalog = fake_catalog()
    result = validate_squad(
        _squad([_pilot("p1", {"talent": ["r_action"]}), _pilot("p2"), _pilot("p3")]),
        catalog,
    )
    issue = next(e for e in result["errors"] if e["code"] == "upgrade_restriction")
    assert issue["requirements"] == ["Requires Boost action (Red)"]
    assert "Requires Boost action (Red)" in issue["message"]

    size_result = validate_squad(
        _squad([_pilot("p1", {"talent": ["r_size"]}), _pilot("p2"), _pilot("p3")]),
        catalog,
    )
    size_issue = next(e for e in size_result["errors"] if e["code"] == "upgrade_restriction")
    assert size_issue["requirements"] == ["Medium ship"]
    assert "(Medium ship)" in size_issue["message"]


def test_equipped_restriction_does_not_satisfy_itself():
    catalog = fake_catalog()
    # r_equipped is an Illicit card that requires another Illicit card equipped.
    alone = validate_squad(
        _squad([_pilot("p_illicit", {"illicit": ["r_equipped"]}), _pilot("p2"), _pilot("p3")]),
        catalog,
    )
    assert "upgrade_restriction" in _codes(alone)

    with_other = validate_squad(
        _squad([
            _pilot("p_illicit", {"illicit": ["r_equipped", "illicit_other"]}),
            _pilot("p2"),
            _pilot("p3"),
        ]),
        catalog,
    )
    assert "upgrade_restriction" not in _codes(with_other)
    assert with_other["legal"] is True


def test_duplicate_upgrade_name_on_same_ship():
    catalog = fake_catalog()
    catalog["upgrades"]["crew2"] = dict(catalog["upgrades"]["crew"], id="crew2", xws="crew2", name="Crew", limited=0)
    result = validate_squad(
        _squad([_pilot("p1", {"crew": ["crew", "crew2"]}), _pilot("p2"), _pilot("p3")]),
        catalog,
    )
    assert "duplicate_upgrade" in _codes(result)


def test_unknown_cards_are_reported():
    catalog = fake_catalog()
    result = validate_squad(
        _squad([_pilot("nope"), _pilot("p2", {"crew": ["missing"]}), _pilot("p3")]),
        catalog,
    )
    codes = _codes(result)
    assert "unknown_pilot" in codes
    assert "unknown_upgrade" in codes


def test_obstacle_selection_requires_exactly_three_unique_standard_obstacles():
    catalog = fake_catalog()
    ships = [_pilot("p1"), _pilot("p2"), _pilot("p3")]

    legal = validate_squad(_squad(ships), catalog)
    assert legal["legal"] is True

    missing = validate_squad(_squad(ships, obstacles=[]), catalog)
    assert "obstacles_count" in _codes(missing)
    assert missing["legal"] is False

    too_many = validate_squad(_squad(ships, obstacles=["obs1", "obs2", "obs3", "obs4"]), catalog)
    assert "obstacles_count" in _codes(too_many)

    duplicate = validate_squad(_squad(ships, obstacles=["obs1", "obs1", "obs2"]), catalog)
    assert "duplicate_obstacle" in _codes(duplicate)
    assert any(e["path"] == "obstacles[1]" for e in duplicate["errors"])
    assert duplicate["legal"] is False

    unknown = validate_squad(_squad(ships, obstacles=["obs1", "obs2", "nope"]), catalog)
    assert "unknown_obstacle" in _codes(unknown)

    non_standard = validate_squad(
        _squad(ships, obstacles=["obs1", "obs2", "obs_nonstd"]),
        catalog,
    )
    assert "obstacle_not_standard" in _codes(non_standard)
    assert non_standard["legal"] is False
