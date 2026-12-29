"""Unit tests for the cards usage-stat range filters.

The API applies Lists / Entries / Games / Win % bounds after the cached card
aggregation (see `backend.api.cards._apply_card_stat_ranges`), mirroring the
Stat ranges panel on the Cards page. These tests exercise the pure filter
without a database or the game-data manifest.
"""

from backend.api.cards import _apply_card_stat_ranges, _to_float


def _row(xws: str, *, lists: int, entries: int, games: int, wins: int) -> dict:
    return {
        "xws": xws,
        "list_count": lists,
        "different_lists_count": lists,
        "entries_count": entries,
        "games_count": games,
        "wins": wins,
    }


ROWS = [
    _row("low", lists=5, entries=6, games=10, wins=1),       # WR 10.0%
    _row("mid", lists=20, entries=25, games=100, wins=50),   # WR 50.0%
    _row("high", lists=60, entries=80, games=400, wins=300), # WR 75.0%
    _row("empty", lists=1, entries=1, games=0, wins=0),      # WR 0.0%
]


def test_no_bounds_returns_same_list():
    assert _apply_card_stat_ranges(ROWS, {}) is ROWS
    empty = {
        "lists_min": "", "lists_max": "",
        "entries_min": "", "entries_max": "",
        "games_min": "", "games_max": "",
        "win_rate_min": "", "win_rate_max": "",
    }
    assert _apply_card_stat_ranges(ROWS, empty) is ROWS


def test_bounds_are_inclusive_and_independent():
    out = _apply_card_stat_ranges(ROWS, {"lists_min": "20", "lists_max": "20"})
    assert [r["xws"] for r in out] == ["mid"]

    out = _apply_card_stat_ranges(ROWS, {"entries_min": "25", "entries_max": "80"})
    assert [r["xws"] for r in out] == ["mid", "high"]

    out = _apply_card_stat_ranges(ROWS, {"games_min": "10", "games_max": "100"})
    assert [r["xws"] for r in out] == ["low", "mid"]

    out = _apply_card_stat_ranges(ROWS, {"win_rate_min": "10", "win_rate_max": "50"})
    assert [r["xws"] for r in out] == ["low", "mid"]


def test_different_stat_ranges_are_anded():
    out = _apply_card_stat_ranges(ROWS, {
        "lists_min": "10",
        "games_min": "50",
        "win_rate_max": "60",
    })
    assert [r["xws"] for r in out] == ["mid"]


def test_zero_games_has_zero_win_rate():
    out = _apply_card_stat_ranges(ROWS, {"win_rate_min": "0", "win_rate_max": "0"})
    assert [r["xws"] for r in out] == ["empty"]


def test_invalid_or_blank_bounds_are_ignored():
    assert _to_float(None) is None
    assert _to_float("") is None
    assert _to_float("abc") is None
    assert _to_float("12.5") == 12.5
    assert _apply_card_stat_ranges(ROWS, {"lists_min": "nope"}) is ROWS


def test_cards_openapi_exposes_stat_range_params():
    from backend.main import app

    schema = app.openapi()
    for path in ("/api/cards/pilots", "/api/cards/upgrades"):
        names = {
            p["name"]
            for op in schema["paths"][path].values()
            for p in op.get("parameters", [])
        }
        for param in (
            "lists_min", "lists_max", "entries_min", "entries_max",
            "games_min", "games_max", "win_rate_min", "win_rate_max",
        ):
            assert param in names, f"{param} missing {path}"


def test_pilots_endpoint_forwards_advanced_stats_and_applies_ranges(monkeypatch):
    from fastapi.testclient import TestClient
    from backend.main import app
    from backend.api import cards as cards_api

    captured: dict = {}
    rows = [
        _row("low", lists=5, entries=6, games=10, wins=1),
        _row("mid", lists=20, entries=25, games=100, wins=50),
        _row("high", lists=60, entries=80, games=400, wins=300),
    ]

    def fake_compute(data_source, mode, filters):
        captured.update(filters)
        return list(rows)

    monkeypatch.setattr(cards_api, "_compute_cards", fake_compute)
    monkeypatch.setattr(cards_api, "get_cached_or_compute", lambda key, compute: compute())

    client = TestClient(app)
    res = client.get(
        "/api/cards/pilots?formats=xwa&hull_min=5&hull_max=8&attack_min=3"
        "&init_min=2&shields_max=2&agility_min=1&lists_min=10&games_max=100"
        "&left_arc_min=4&right_arc_max=4"
    )
    assert res.status_code == 200
    data = res.json()
    assert [item["xws"] for item in data["items"]] == ["mid"]
    assert data["total"] == 1
    assert captured["hull_min"] == 5
    assert captured["hull_max"] == 8
    assert captured["attack_min"] == 3
    assert captured["init_min"] == 2
    assert captured["shields_max"] == 2
    assert captured["agility_min"] == 1
    assert captured["left_arc_min"] == 4
    assert captured["right_arc_max"] == 4


def test_upgrades_endpoint_applies_stat_ranges(monkeypatch):
    from fastapi.testclient import TestClient
    from backend.main import app
    from backend.api import cards as cards_api

    rows = [
        {**_row("low", lists=5, entries=6, games=10, wins=1)},
        {**_row("mid", lists=20, entries=25, games=100, wins=50)},
    ]
    monkeypatch.setattr(cards_api, "get_cached_or_compute", lambda key, compute: list(rows))

    client = TestClient(app)
    res = client.get("/api/cards/upgrades?formats=xwa&win_rate_min=40&games_min=50")
    assert res.status_code == 200
    assert [item["xws"] for item in res.json()["items"]] == ["mid"]
