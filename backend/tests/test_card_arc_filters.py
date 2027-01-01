"""Unit tests for cards attack and per-arc filters (no database/manifest).

`aggregate_card_stats` filters the in-memory pilot catalog before its SQL
aggregation phase; these tests stub the SQL phase and catalog loaders to
exercise the attack / arc-range matching logic in isolation.
"""

from backend.analytics import core as analytics_core
from backend.data_structures.data_source import DataSource


def _pilot(name: str, attack: int, arcs: dict[str, int]) -> dict:
    return {
        "name": name,
        "faction": "rebelalliance",
        "ship_xws": "test-ship",
        "ship": "Test Ship",
        "valid_in_standard": True,
        "cost": 5,
        "loadout": 0,
        "hull": 3,
        "shields": 1,
        "agility": 2,
        "attack": attack,
        "initiative": 3,
        "size": "Small",
        "limited": 0,
        "ship_arcs": arcs,
    }


PILOTS = {
    "front-rear": _pilot("Front Rear", 3, {"Front Arc": 3, "Rear Arc": 2}),
    "turret": _pilot("Turret", 2, {"Single Turret Arc": 2, "Double Turret Arc": 2}),
    "cr90": _pilot("CR90", 4, {"Left Arc": 4, "Right Arc": 4}),
}


class _FakeResult:
    def fetchall(self):
        return []


class _FakeSession:
    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, *args, **kwargs):
        return _FakeResult()


def _run(monkeypatch, **filters) -> list[str]:
    monkeypatch.setattr(analytics_core, "load_all_pilots", lambda source: dict(PILOTS))
    monkeypatch.setattr(analytics_core, "load_all_upgrades", lambda source: {})
    monkeypatch.setattr(analytics_core, "Session", _FakeSession)
    monkeypatch.setattr(analytics_core, "engine", object())
    rows = analytics_core.aggregate_card_stats(
        {"allowed_formats": ["xwa"], **filters},
        mode="pilots",
        data_source=DataSource.XWA,
    )
    return sorted(row["xws"] for row in rows)


def test_general_attack_filter_uses_max_attack_across_arcs(monkeypatch):
    assert _run(monkeypatch, attack_min=3) == ["cr90", "front-rear"]
    assert _run(monkeypatch, attack_max=2) == ["turret"]


def test_specific_arc_filters_match_only_that_arc(monkeypatch):
    assert _run(monkeypatch, front_arc_min=3) == ["front-rear"]
    assert _run(monkeypatch, rear_arc_min=3) == []
    assert _run(monkeypatch, single_turret_min=2) == ["turret"]
    assert _run(monkeypatch, double_turret_max=1) == []


def test_left_and_right_arc_filters(monkeypatch):
    assert _run(monkeypatch, left_arc_min=4) == ["cr90"]
    assert _run(monkeypatch, right_arc_max=3) == []
    assert _run(monkeypatch, right_arc_min=4) == ["cr90"]


def test_multiple_arc_filters_are_ored(monkeypatch):
    assert _run(monkeypatch, front_arc_min=3, left_arc_min=4) == ["cr90", "front-rear"]
