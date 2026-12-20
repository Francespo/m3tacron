"""Training-corpus exporter CLI/API tests (R5)."""
from __future__ import annotations

import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest

from backend.recommender import export_training_corpus as export_mod

from backend.tests.recommender_fixtures import (
    add_list_row,
    add_match,
    add_standing,
    add_tournament,
    new_session,
)


def _seed_export_db():
    session = new_session()
    t1 = add_tournament(session, day=date(2026, 1, 10), source="longshanks", name="Main")
    t_old = add_tournament(session, day=date(2025, 10, 1), source="longshanks", name="Old")
    t_legacy = add_tournament(
        session, day=date(2026, 2, 1), fmt="legacy_x2po", source="rollbetter", name="Legacy"
    )

    l1 = add_list_row(
        session,
        canonical_signature="sig1",
        faction="Rebel Alliance",
        points=50,
        pilots=[
            {"id": "lukeskywalker", "ship": "t65xwing", "points": 25, "upgrades": {"force-power": ["instinctiveaim"]}},
            {"id": "wedgeantilles", "ship": "t65xwing", "points": 25, "upgrades": {}},
        ],
        ship_list="t65xwing,t65xwing",
    )
    # Add builder metadata/obstacles/description that compact_list_json must drop.
    from backend.models import List as ListModel

    row = session.get(ListModel, l1)
    row.list_json = {
        "faction": "Rebel Alliance",
        "points": 50,
        "ruleset": "xwa",
        "version": "50P-2.1.1",
        "name": "My List Name",
        "description": "free text",
        "vendor": {"yasb": {"builder": "YASB"}},
        "obstacles": ["coreasteroid2", "coreasteroid4", "coreasteroid5"],
        "pilots": [
            {
                "id": "lukeskywalker",
                "name": "Luke Skywalker",
                "ship": "t65xwing",
                "points": 25,
                "upgrades": {"force-power": ["instinctiveaim"]},
                "vendor": {"x": 1},
            },
            {"id": "wedgeantilles", "ship": "t65xwing", "points": 25, "upgrades": {}},
        ],
    }
    session.add(row)
    session.commit()
    l2 = add_list_row(
        session,
        canonical_signature="sig2",
        faction="Scum and Villainy",
        points=48,
        pilots=[{"id": "boba", "ship": "firespray", "points": 48, "upgrades": {}}],
    )
    l3 = add_list_row(
        session,
        canonical_signature="sig3",
        faction="Galactic Empire",
        points=46,
        pilots=[{"id": "vader", "ship": "tiedefender", "points": 46, "upgrades": {}}],
    )
    l4_low = add_list_row(
        session,
        canonical_signature="sig4",
        faction="Galactic Empire",
        points=45,
        pilots=[{"id": "vader", "ship": "tiedefender", "points": 45, "upgrades": {}}],
    )

    p1 = add_standing(session, tournament_id=t1, list_id=l1, player_name="P1", swiss_wins=3)
    p2 = add_standing(session, tournament_id=t1, list_id=l2, player_name="P2", swiss_wins=2)
    p3 = add_standing(session, tournament_id=t1, list_id=l3, player_name="P3", swiss_wins=1)
    p4 = add_standing(session, tournament_id=t1, list_id=l4_low, player_name="P4", swiss_wins=0)
    old1 = add_standing(session, tournament_id=t_old, list_id=l1, player_name="Old1", swiss_wins=1)
    old2 = add_standing(session, tournament_id=t_old, list_id=l2, player_name="Old2", swiss_wins=0)
    leg1 = add_standing(session, tournament_id=t_legacy, list_id=l1, player_name="Leg1", swiss_wins=1)
    leg2 = add_standing(session, tournament_id=t_legacy, list_id=l2, player_name="Leg2", swiss_wins=0)

    # Included matches in t1.
    add_match(
        session, tournament_id=t1, player1_id=p1, player2_id=p2,
        round_number=1, scenario="chance_engagement", player1_score=120, player2_score=80, winner_id=p1,
    )
    add_match(
        session, tournament_id=t1, player1_id=p2, player2_id=p1,
        round_number=2, scenario=None, player1_score=90, player2_score=110, winner_id=p1,
    )
    add_match(
        session, tournament_id=t1, player1_id=p3, player2_id=p2,
        round_number=3, player1_score=100, player2_score=100, winner_id=None,
    )
    add_match(
        session, tournament_id=t1, player1_id=p1, player2_id=p3,
        round_number=4, player1_score=120, player2_score=80, winner_id=None,
    )
    add_match(
        session, tournament_id=t1, player1_id=p2, player2_id=p3,
        round_number=5, player1_score=80, player2_score=120, winner_id=None,
    )
    add_match(
        session, tournament_id=t1, player1_id=p1, player2_id=p2,
        round_number=6, player1_score=0, player2_score=0, winner_id=None, is_bye=True,
    )
    # Excluded matches.
    add_match(session, tournament_id=t1, player1_id=p1, player2_id=p4, round_number=7)
    add_match(session, tournament_id=t_old, player1_id=old1, player2_id=old2, round_number=1)
    add_match(session, tournament_id=t_legacy, player1_id=leg1, player2_id=leg2, round_number=1)
    return session


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_export_jsonl_schema_filters_outcomes_and_compact_list_json(tmp_path):
    session = _seed_export_db()
    out_dir = tmp_path / "corpus"
    summary = export_mod.export_corpus(
        out=out_dir,
        fmt="jsonl",
        session=session,
        prefix="p50",
    )
    assert summary["format"] == "jsonl"
    assert summary["matches"] == 6
    assert summary["tournaments"] == 1
    assert summary["distinct_lists"] == 3
    assert summary["list_rows"] == 3
    assert summary["bye_rows"] == 1
    assert summary["date_range"] == "2026-01-10 .. 2026-01-10"
    assert summary["outcomes"] == {"p1": 2, "p2": 2, "draw": 1, "bye": 1}

    lists_path = out_dir / "p50_lists.jsonl"
    matches_path = out_dir / "p50_matches.jsonl"
    assert lists_path.exists() and matches_path.exists()

    matches = _read_jsonl(matches_path)
    assert [m["match_id"] for m in matches] == sorted(m["match_id"] for m in matches)
    assert len(matches) == 6
    for row in matches:
        assert list(row.keys()) == export_mod.MATCH_COLUMNS
        assert row["format"] == "xwa"
        assert row["source"] == "longshanks"
        assert row["tournament_date"] == "2026-01-10T00:00:00"
        assert row["is_bye"] is False or row["outcome"] == "bye"
    outcomes = [m["outcome"] for m in matches]
    assert outcomes == ["p1", "p2", "draw", "p1", "p2", "bye"]
    assert [m["p1_win"] for m in matches] == [1.0, 0.0, None, 1.0, 0.0, None]
    # Winner-id is authoritative over score comparison (tie-break wins).
    assert matches[0]["player1_score"] == 120 and matches[0]["winner_id"] is not None
    # Draw with equal scores and no winner.
    assert matches[2]["player1_score"] == matches[2]["player2_score"]
    assert matches[2]["winner_id"] is None

    lists = _read_jsonl(lists_path)
    assert [l["id"] for l in lists] == sorted(l["id"] for l in lists)
    assert len(lists) == 3
    for row in lists:
        assert list(row.keys()) == export_mod.LIST_COLUMNS
        assert isinstance(row["list_json"], str)
        compact = json.loads(row["list_json"])
        assert set(compact) == {"faction", "points", "ruleset", "version", "pilots"}
        for pilot in compact["pilots"]:
            assert set(pilot) == {"id", "ship", "points", "upgrades"}
        # Compact JSON must be serialized without spaces.
        assert ": " not in row["list_json"] and ", " not in row["list_json"]
    first = json.loads(lists[0]["list_json"])
    assert first["version"] == "50P-2.1.1"
    assert first["pilots"][0]["id"] == "lukeskywalker"
    assert first["pilots"][0]["upgrades"] == {"force-power": ["instinctiveaim"]}
    assert "name" not in first and "vendor" not in first and "obstacles" not in first


def test_export_out_path_semantics_prefix_and_limit(tmp_path):
    session = _seed_export_db()

    # File-like --out writes lists/matches into its parent directory.
    file_out = tmp_path / "nested" / "corpus.parquet"
    summary = export_mod.export_corpus(out=file_out, fmt="jsonl", session=session)
    assert Path(summary["lists_path"]) == tmp_path / "nested" / "lists.jsonl"
    assert Path(summary["matches_path"]) == tmp_path / "nested" / "matches.jsonl"
    assert Path(summary["lists_path"]).exists()

    # Directory --out writes inside the directory, honoring limit_matches.
    dir_out = tmp_path / "outdir"
    dir_out.mkdir()
    limited = export_mod.export_corpus(
        out=dir_out,
        fmt="jsonl",
        session=session,
        limit_matches=2,
        prefix="x",
    )
    assert limited["matches"] == 2
    assert Path(limited["lists_path"]) == dir_out / "x_lists.jsonl"
    matches = _read_jsonl(dir_out / "x_matches.jsonl")
    assert len(matches) == 2
    # Only lists referenced by the limited matches are exported.
    assert limited["list_rows"] == 2


def test_export_is_deterministic(tmp_path):
    session = _seed_export_db()
    a = tmp_path / "a"
    b = tmp_path / "b"
    export_mod.export_corpus(out=a, fmt="jsonl", session=session)
    export_mod.export_corpus(out=b, fmt="jsonl", session=session)
    assert (a / "matches.jsonl").read_text() == (b / "matches.jsonl").read_text()
    assert (a / "lists.jsonl").read_text() == (b / "lists.jsonl").read_text()


def test_export_auto_falls_back_to_jsonl_and_explicit_parquet_fails_fast(tmp_path, monkeypatch, capsys):
    session = _seed_export_db()

    def boom():
        raise ImportError("no pyarrow")

    monkeypatch.setattr(export_mod, "_import_pyarrow", boom)
    auto_dir = tmp_path / "auto"
    summary = export_mod.export_corpus(out=auto_dir, fmt="auto", session=session)
    assert summary["format"] == "jsonl"
    assert (auto_dir / "lists.jsonl").exists()
    assert (auto_dir / "matches.jsonl").exists()
    captured = capsys.readouterr()
    assert "pyarrow is not installed" in captured.err

    with pytest.raises(RuntimeError) as exc:
        export_mod.export_corpus(out=tmp_path / "fail", fmt="parquet", session=session)
    assert "pyarrow" in str(exc.value)

    # Explicit parquet via CLI exits 2 without creating files.
    fail_dir = tmp_path / "cli_fail"
    code = export_mod.main(["--out", str(fail_dir), "--format", "parquet"])
    assert code == 2
    assert not fail_dir.exists()
    assert "pyarrow" in capsys.readouterr().err


def test_export_cli_summary_and_jsonl(tmp_path, monkeypatch, capsys):
    session = _seed_export_db()
    monkeypatch.setattr(export_mod, "engine", session.get_bind())
    out_dir = tmp_path / "cli"
    code = export_mod.main(
        [
            "--out", str(out_dir / "corpus.parquet"),
            "--format", "jsonl",
            "--date-from", "2026-01-01",
            "--points-min", "46",
            "--points-max", "50",
            "--prefix", "pre",
        ]
    )
    assert code == 0
    assert (out_dir / "pre_lists.jsonl").exists()
    assert (out_dir / "pre_matches.jsonl").exists()
    stdout = capsys.readouterr().out
    assert "matches" in stdout and "tournaments" in stdout
    assert "outcomes" in stdout and "date range" in stdout


PYARROW_AVAILABLE = importlib.util.find_spec("pyarrow") is not None


@pytest.mark.skipif(not PYARROW_AVAILABLE, reason="pyarrow not installed")
def test_export_parquet_roundtrip_schema(tmp_path):
    import pyarrow.parquet as pq

    session = _seed_export_db()
    out_dir = tmp_path / "parquet"
    summary = export_mod.export_corpus(out=out_dir, fmt="parquet", session=session)
    assert summary["format"] == "parquet"
    matches_table = pq.read_table(out_dir / "matches.parquet")
    lists_table = pq.read_table(out_dir / "lists.parquet")
    assert matches_table.column_names == export_mod.MATCH_COLUMNS
    assert lists_table.column_names == export_mod.LIST_COLUMNS
    assert matches_table.num_rows == 6
    assert lists_table.num_rows == 3
