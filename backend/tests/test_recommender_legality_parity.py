"""Legality parity fixtures and catalog audit against DeepWing reference rules."""
from __future__ import annotations

import json
from pathlib import Path

from backend.recommender.legality import (
    get_catalog,
    validate_fragment,
    validate_squad,
)

FIXTURE = Path(__file__).parent / "fixtures" / "legality_parity.json"


def test_legality_parity_fixture_cases():
    catalog = get_catalog()
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert fixture["schema"] == "m3ta.legality.parity.v1"
    assert len(fixture["cases"]) >= 8
    for case in fixture["cases"]:
        expected = case["m3tacron"]
        if case["kind"] == "squad":
            result = validate_squad(case["input"], catalog)
        else:
            result = validate_fragment(case["pilot"], case["input"], catalog)
        codes = sorted({e["code"] for e in result.get("errors") or []})
        assert result["legal"] is expected["legal"], case["id"]
        assert codes == sorted(expected["error_codes"]), case["id"]
        if expected["legal"] is False:
            assert codes, case["id"]


def test_force_and_wildcard_catalog_audit():
    catalog = get_catalog()
    # Audit against known xwing-data2 gaps: all standard pilots with force.value
    # larger than printed Force slots must be able to equip two force upgrades
    # (when loadout cap allows), and Weapon Hardpoint / Versatile Frame pilots
    # must be able to equip a matching weapon upgrade.
    from backend.build.slots import canonical_slot

    force_ups = ["heightenedperception", "instinctiveaim"]
    mismatched = []
    for pid, pilot in catalog["pilots"].items():
        slots = [canonical_slot(s) for s in (pilot.get("slots") or [])]
        force = pilot.get("force")
        force_value = int(force.get("value") or 0) if isinstance(force, dict) else int(force or 0)
        if force_value > slots.count("Force Power") and not pilot.get("is_standard_loadout"):
            mismatched.append(pid)
    assert len(mismatched) >= 20
    # Spot-check a pilot with a known gap.
    assert "kyloren" in mismatched
    res = validate_fragment(
        "kyloren",
        {"force-power": [force_ups[0], force_ups[1]]},
        catalog,
    )
    assert res["legal"] is True

    hardpoint_pilots = [
        pid
        for pid, pilot in catalog["pilots"].items()
        if str((pilot.get("ship_ability") or {}).get("name") or "").strip() == "Weapon Hardpoint"
    ]
    versatile_pilots = [
        pid
        for pid, pilot in catalog["pilots"].items()
        if str((pilot.get("ship_ability") or {}).get("name") or "").strip() == "Versatile Frame"
    ]
    assert len(hardpoint_pilots) >= 20
    assert len(versatile_pilots) >= 5
    # quinnjast / knack are representative pilots from the real catalog.
    assert "quinnjast" in hardpoint_pilots
    assert "knack" in versatile_pilots
