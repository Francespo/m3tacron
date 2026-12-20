"""Export the Standard 50P match/list training corpus for DeepWing ListFormer.

Read-only SQLAlchemy export matching DeepWing ``origin/feat/listbuilder``
``listbuilder/extract.py`` and ``DATASET.md`` schemas:

    python -m backend.recommender.export_training_corpus --out /path/corpus.parquet

``--out /path/corpus.parquet`` writes ``lists.parquet`` and
``matches.parquet`` into its parent directory; a directory path writes inside
that directory.  ``--format auto`` falls back to JSONL with a stderr notice if
``pyarrow`` is not installed; explicit ``--format parquet`` fails fast with
exit code 2.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.orm import aliased
from sqlmodel import Session

from ..database import engine
from ..models import List as ListModel
from ..models import Match, PlayerStanding, Tournament
from ..utils.list_keys import coerce_list_json

MATCH_COLUMNS = [
    "match_id",
    "tournament_id",
    "tournament_date",
    "format",
    "source",
    "round_number",
    "round_type",
    "scenario",
    "is_bye",
    "player1_id",
    "player2_id",
    "list1_id",
    "list2_id",
    "player1_score",
    "player2_score",
    "winner_id",
    "outcome",
    "p1_win",
]

LIST_COLUMNS = [
    "id",
    "canonical_signature",
    "faction",
    "faction_xws_normalized",
    "points",
    "pilot_count",
    "ship_list",
    "list_json",
]


def compact_list_json(raw: Any) -> dict[str, Any]:
    """Keep rules-relevant fields; drop vendor/name/description/obstacles."""
    lj = coerce_list_json(raw)
    if not isinstance(lj, dict):
        lj = {}
    pilots = []
    for pilot in lj.get("pilots") or []:
        if not isinstance(pilot, dict):
            continue
        pilots.append(
            {
                "id": pilot.get("id"),
                "ship": pilot.get("ship"),
                "points": pilot.get("points"),
                "upgrades": pilot.get("upgrades") or {},
            }
        )
    return {
        "faction": lj.get("faction"),
        "points": lj.get("points"),
        "ruleset": lj.get("ruleset"),
        "version": lj.get("version"),
        "pilots": pilots,
    }


def outcome(row: dict[str, Any]) -> str:
    """Outcome rule matching DeepWing ``extract.py:outcome``."""
    if row["is_bye"]:
        return "bye"
    winner, p1, p2 = row["winner_id"], row["player1_id"], row["player2_id"]
    if winner == p1:
        return "p1"
    if winner == p2:
        return "p2"
    if winner is None and row["player1_score"] == row["player2_score"]:
        return "draw"
    if row["player1_score"] > row["player2_score"]:
        return "p1"
    if row["player1_score"] < row["player2_score"]:
        return "p2"
    return "draw"


def _normalize_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None) if value.tzinfo is not None else value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    text = str(value).strip()
    if not text:
        return None
    if "T" in text or " " in text:
        parsed = datetime.fromisoformat(text)
        return parsed.replace(tzinfo=None) if parsed.tzinfo is not None else parsed
    parsed_date = date.fromisoformat(text)
    return datetime(parsed_date.year, parsed_date.month, parsed_date.day)


def _fetch_matches(
    session: Session,
    *,
    date_from: str,
    points_min: int,
    points_max: int,
    limit_matches: int | None,
) -> list[dict[str, Any]]:
    p1 = aliased(PlayerStanding)
    p2 = aliased(PlayerStanding)
    l1 = aliased(ListModel)
    l2 = aliased(ListModel)
    stmt = (
        select(
            Match.id.label("match_id"),
            Match.tournament_id.label("tournament_id"),
            Tournament.date.label("tournament_date"),
            Tournament.format.label("format"),
            Tournament.source.label("source"),
            Match.round_number.label("round_number"),
            Match.round_type.label("round_type"),
            Match.scenario.label("scenario"),
            Match.is_bye.label("is_bye"),
            Match.player1_id.label("player1_id"),
            Match.player2_id.label("player2_id"),
            p1.list_id.label("list1_id"),
            p2.list_id.label("list2_id"),
            Match.player1_score.label("player1_score"),
            Match.player2_score.label("player2_score"),
            Match.winner_id.label("winner_id"),
        )
        .join(Tournament, Tournament.id == Match.tournament_id)
        .join(p1, p1.id == Match.player1_id)
        .join(p2, p2.id == Match.player2_id)
        .join(l1, l1.id == p1.list_id)
        .join(l2, l2.id == p2.list_id)
        .where(
            Tournament.format == "xwa",
            Tournament.date >= date.fromisoformat(date_from),
            l1.points.between(points_min, points_max),
            l2.points.between(points_min, points_max),
        )
        .order_by(Match.id)
    )
    rows = session.execute(stmt).all()
    out: list[dict[str, Any]] = []
    for raw in rows:
        mapping = raw._mapping if hasattr(raw, "_mapping") else raw
        record = {column: mapping[column] for column in MATCH_COLUMNS if column in mapping}
        record["tournament_date"] = _normalize_datetime(record.get("tournament_date"))
        record["winner_id"] = float(record["winner_id"]) if record.get("winner_id") is not None else None
        record["outcome"] = outcome(record)
        if record["outcome"] == "p1":
            record["p1_win"] = 1.0
        elif record["outcome"] == "p2":
            record["p1_win"] = 0.0
        else:
            record["p1_win"] = None
        out.append({column: record.get(column) for column in MATCH_COLUMNS})
    if limit_matches is not None:
        out = out[: max(0, int(limit_matches))]
    return out


def _fetch_lists(session: Session, list_ids: Iterable[int]) -> list[dict[str, Any]]:
    ids = sorted({int(x) for x in list_ids if x is not None})
    if not ids:
        return []
    records: list[dict[str, Any]] = []
    for offset in range(0, len(ids), 500):
        chunk = ids[offset : offset + 500]
        stmt = (
            select(
                ListModel.id,
                ListModel.canonical_signature,
                ListModel.faction,
                ListModel.faction_xws_normalized,
                ListModel.points,
                ListModel.pilot_count,
                ListModel.ship_list,
                ListModel.list_json,
            )
            .where(ListModel.id.in_(chunk))
            .order_by(ListModel.id)
        )
        for raw in session.execute(stmt).all():
            mapping = raw._mapping if hasattr(raw, "_mapping") else raw
            records.append(
                {
                    "id": int(mapping["id"]),
                    "canonical_signature": mapping["canonical_signature"] or "",
                    "faction": mapping["faction"] or "",
                    "faction_xws_normalized": mapping["faction_xws_normalized"] or "",
                    "points": int(mapping["points"]) if mapping["points"] is not None else None,
                    "pilot_count": int(mapping["pilot_count"]) if mapping["pilot_count"] is not None else None,
                    "ship_list": mapping["ship_list"] or "",
                    "list_json": json.dumps(
                        compact_list_json(mapping["list_json"]),
                        separators=(",", ":"),
                    ),
                }
            )
    records.sort(key=lambda r: r["id"])
    return records


def _json_default(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    raise TypeError(f"not JSON serializable: {type(value)!r}")


def _write_jsonl(path: Path, rows: list[dict[str, Any]], columns: list[str]) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(
                json.dumps(
                    {column: row.get(column) for column in columns},
                    default=_json_default,
                    separators=(",", ":"),
                )
                + "\n"
            )


def _import_pyarrow():
    import pyarrow as pa  # type: ignore
    import pyarrow.parquet as pq  # type: ignore

    return pa, pq


def _write_parquet_matches(pa: Any, pq: Any, path: Path, rows: list[dict[str, Any]]) -> None:
    schema = pa.schema(
        [
            ("match_id", pa.int64()),
            ("tournament_id", pa.int64()),
            ("tournament_date", pa.timestamp("ns")),
            ("format", pa.string()),
            ("source", pa.string()),
            ("round_number", pa.int64()),
            ("round_type", pa.string()),
            ("scenario", pa.string()),
            ("is_bye", pa.bool_()),
            ("player1_id", pa.int64()),
            ("player2_id", pa.int64()),
            ("list1_id", pa.int64()),
            ("list2_id", pa.int64()),
            ("player1_score", pa.int64()),
            ("player2_score", pa.int64()),
            ("winner_id", pa.float64()),
            ("outcome", pa.string()),
            ("p1_win", pa.float64()),
        ]
    )
    table = pa.table(
        {column: [row.get(column) for row in rows] for column in MATCH_COLUMNS},
        schema=schema,
    )
    pq.write_table(table, path)


def _write_parquet_lists(pa: Any, pq: Any, path: Path, rows: list[dict[str, Any]]) -> None:
    schema = pa.schema(
        [
            ("id", pa.int64()),
            ("canonical_signature", pa.string()),
            ("faction", pa.string()),
            ("faction_xws_normalized", pa.string()),
            ("points", pa.int64()),
            ("pilot_count", pa.int64()),
            ("ship_list", pa.string()),
            ("list_json", pa.string()),
        ]
    )
    table = pa.table(
        {column: [row.get(column) for row in rows] for column in LIST_COLUMNS},
        schema=schema,
    )
    pq.write_table(table, path)


def _resolve_out_dir(out: str | Path) -> Path:
    path = Path(out)
    if path.exists() and path.is_dir():
        return path
    if path.suffix.lower() in (".parquet", ".jsonl"):
        return path.parent if str(path.parent) else Path(".")
    return path


def _file_names(out_dir: Path, fmt: str, prefix: str) -> tuple[Path, Path]:
    stem = f"{prefix}_" if prefix else ""
    ext = "parquet" if fmt == "parquet" else "jsonl"
    return (
        out_dir / f"{stem}lists.{ext}",
        out_dir / f"{stem}matches.{ext}",
    )


def export_corpus(
    *,
    out: str | Path,
    fmt: str = "auto",
    date_from: str = "2025-11-01",
    points_min: int = 46,
    points_max: int = 50,
    limit_matches: int | None = None,
    prefix: str = "",
    session: Session | None = None,
    db_engine: Any = None,
    stderr: Any = None,
) -> dict[str, Any]:
    """Run the export and return a summary dict.

    Raises ``RuntimeError`` when explicit parquet is requested without
    pyarrow (CLI maps this to exit code 2 before writing any files).
    """
    stderr = stderr if stderr is not None else sys.stderr
    chosen_format = fmt
    pyarrow_modules = None
    if fmt in ("auto", "parquet"):
        try:
            pyarrow_modules = _import_pyarrow()
            chosen_format = "parquet"
        except Exception:
            if fmt == "parquet":
                raise RuntimeError(
                    "pyarrow is required for --format parquet. "
                    "Install with: pip install -e '.[export]' (or use --format jsonl)."
                )
            chosen_format = "jsonl"
            print(
                "pyarrow is not installed; writing JSONL instead. "
                "Install the export extra to write parquet: pip install -e '.[export]'",
                file=stderr,
            )
    elif fmt != "jsonl":
        raise ValueError(f"unknown format: {fmt}")

    own_session = session is None
    if session is None:
        eng = db_engine if db_engine is not None else engine
        session = Session(eng)
    try:
        matches = _fetch_matches(
            session,
            date_from=date_from,
            points_min=points_min,
            points_max=points_max,
            limit_matches=limit_matches,
        )
        list_ids: set[int] = set()
        for match in matches:
            if match.get("list1_id") is not None:
                list_ids.add(int(match["list1_id"]))
            if match.get("list2_id") is not None:
                list_ids.add(int(match["list2_id"]))
        lists = _fetch_lists(session, list_ids)
    finally:
        if own_session:
            session.close()

    out_dir = _resolve_out_dir(out)
    out_dir.mkdir(parents=True, exist_ok=True)
    lists_path, matches_path = _file_names(out_dir, chosen_format, prefix)
    if chosen_format == "parquet":
        pa, pq = pyarrow_modules
        _write_parquet_lists(pa, pq, lists_path, lists)
        _write_parquet_matches(pa, pq, matches_path, matches)
    else:
        _write_jsonl(lists_path, lists, LIST_COLUMNS)
        _write_jsonl(matches_path, matches, MATCH_COLUMNS)

    tournaments = {m["tournament_id"] for m in matches if m.get("tournament_id") is not None}
    outcome_counts: dict[str, int] = {}
    for match in matches:
        key = str(match["outcome"])
        outcome_counts[key] = outcome_counts.get(key, 0) + 1
    dates = [m["tournament_date"] for m in matches if m.get("tournament_date") is not None]
    date_range = (
        f"{min(dates).date().isoformat()} .. {max(dates).date().isoformat()}"
        if dates
        else "n/a"
    )
    distinct_lists = len({l["canonical_signature"] for l in lists})
    summary = {
        "format": chosen_format,
        "matches": len(matches),
        "tournaments": len(tournaments),
        "distinct_lists": distinct_lists,
        "list_rows": len(lists),
        "date_range": date_range,
        "outcomes": outcome_counts,
        "bye_rows": sum(1 for m in matches if m["is_bye"]),
        "lists_path": str(lists_path),
        "matches_path": str(matches_path),
    }
    return summary


def _print_summary(summary: dict[str, Any]) -> None:
    print(f"format           : {summary['format']}")
    print(f"matches          : {summary['matches']:,}")
    print(f"tournaments      : {summary['tournaments']:,}")
    print(
        f"distinct lists   : {summary['distinct_lists']:,} "
        f"({summary['list_rows']:,} list rows)"
    )
    print(f"date range       : {summary['date_range']}")
    print(
        "outcomes         : "
        + ", ".join(f"{k}={v}" for k, v in sorted(summary["outcomes"].items()))
    )
    print(f"bye rows         : {summary['bye_rows']:,}")
    print(f"wrote            : {summary['lists_path']}")
    print(f"                   {summary['matches_path']}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m backend.recommender.export_training_corpus",
        description=(
            "Export Standard 50P matches/lists for DeepWing ListFormer training. "
            "Use --out /path/corpus.parquet to write lists.parquet + matches.parquet "
            "into the parent directory, or --out /path/dir to write inside the directory."
        ),
    )
    parser.add_argument("--out", required=True, help="Output directory or corpus.parquet path")
    parser.add_argument(
        "--format",
        choices=("auto", "parquet", "jsonl"),
        default="auto",
        help="Output format (auto falls back to JSONL when pyarrow is missing)",
    )
    parser.add_argument("--date-from", default="2025-11-01", help="Tournament date lower bound")
    parser.add_argument("--points-min", type=int, default=46, help="Declared list points minimum")
    parser.add_argument("--points-max", type=int, default=50, help="Declared list points maximum")
    parser.add_argument("--limit-matches", type=int, default=None, help="Optional match row cap")
    parser.add_argument("--prefix", default="", help="Optional output filename prefix")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        summary = export_corpus(
            out=args.out,
            fmt=args.format,
            date_from=args.date_from,
            points_min=args.points_min,
            points_max=args.points_max,
            limit_matches=args.limit_matches,
            prefix=args.prefix,
        )
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    _print_summary(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
