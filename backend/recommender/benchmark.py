"""Production-scale synthetic benchmark for the recommender request path.

This module builds an in-memory SQLite fixture (no production DB) with a
synthetic 40-pilot Standard catalog, 3,376 currently-legal squads, ~10k
distinct loadout configs, 7,769 qualifying submissions split across recent
and old tournaments, plus a small set of over-loadout historical rows for the
refit path.  The snapshot is built once with ``build_snapshot`` so the build
time and request-path timings are measured on the real recommender code.

Run the standalone report with::

    python -m backend.recommender.benchmark
"""
from __future__ import annotations

import argparse
import json
import pickle
import random
import sys
import time
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import combinations
from typing import Any, Callable

from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel

from ..models import List as ListModel
from ..models import PlayerStanding, Tournament
from .completion import complete_squad
from .config import get_config
from .lists import recommend_lists
from .loadouts import recommend_loadouts
from .schemas import CompleteRequest, ListsRequest, LoadoutRequest
from .snapshot import RecommenderSnapshot, build_snapshot

PILOT_COUNT = 40
CONFIGS_PER_PILOT = 300
SQUAD_COUNT = 3376
LEGAL_SUBMISSIONS = 7757
REFIT_ROWS = 12
TOTAL_SUBMISSIONS = LEGAL_SUBMISSIONS + REFIT_ROWS  # 7,769
AS_OF = "2026-12-19"
DEFAULT_ITERATIONS = 220
DEFAULT_WARMUP = 25


def _pilot(pid: str, **overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": pid,
        "xws": pid,
        "name": f"Bench Pilot {pid}",
        "caption": "",
        "ship": "shipx",
        "ship_name": "Bench Ship",
        "ship_size": "Small",
        "ship_icon": "",
        "faction": "rebelalliance",
        "initiative": 3,
        "limited": 1,
        "restricted": 0,
        "cost": 16,
        "loadout": 10,
        "slots": ["Talent", "Crew", "Modification"],
        "keywords": ["X-wing"],
        "charges": None,
        "force": None,
        "ability": "",
        "text": "",
        "ship_ability": {"name": "Bench Ability", "text": ""},
        "ship_actions": [{"type": "Focus", "difficulty": "White"}],
        "arcs": {"Front Arc": 3},
        "stats": {"hull": 4, "shields": 2, "agility": 2, "attack": 3},
        "image": "",
        "artwork": "",
        "standard": True,
        "extended": True,
        "standard_loadout": None,
        "is_standard_loadout": False,
        "yasb_id": None,
    }
    data.update(overrides)
    return data


def _upgrade(uid: str, slot: str, cost: int, **overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": uid,
        "xws": uid,
        "name": f"Bench {slot} {uid}",
        "limited": 0,
        "restricted": 0,
        "cost": cost,
        "type": slot,
        "slot_category": "",
        "slots": [slot],
        "slot_options": [[slot]],
        "slot_grants": [],
        "restrictions": [],
        "sides": [],
        "standard": True,
        "extended": True,
        "standard_loadout_only": False,
        "image": "",
        "artwork": "",
        "yasb_id": None,
    }
    data.update(overrides)
    return data


def synthetic_catalog() -> dict[str, Any]:
    pilots: dict[str, dict[str, Any]] = {}
    for index in range(PILOT_COUNT):
        pid = f"p{index}"
        pilots[pid] = _pilot(pid)
    pilots["p_refit"] = _pilot("p_refit", name="Bench Refit Pilot")
    pilots["p_synth"] = _pilot("p_synth", name="Bench Synth Pilot")

    upgrades: dict[str, dict[str, Any]] = {}
    for index in range(15):
        upgrades[f"t{index}"] = _upgrade(f"t{index}", "Talent", 2)
        upgrades[f"c{index}"] = _upgrade(f"c{index}", "Crew", 2)
        upgrades[f"m{index}"] = _upgrade(f"m{index}", "Modification", 2)
    upgrades["expensive_mod"] = _upgrade(
        "expensive_mod", "Modification", 9, name="Bench Expensive Mod"
    )

    return {
        "schema_version": "m3tacron.build.catalog.v1",
        "format": "standard_xwa",
        "game": "xwing",
        "ruleset": "50P",
        "points_system": "XWA 50P",
        "points_date": "2026-10-11",
        "version": "bench-50p",
        "manifest_hash": "bench-manifest",
        "rules": {
            "squad_format": "50P",
            "points_system": "XWA 50P",
            "points_budget": 50,
            "min_points": 46,
            "min_ships": 3,
            "max_ships": 8,
            "obstacles_required": 3,
            "faction_mode": "single",
        },
        "factions": [{"xws": "rebelalliance", "name": "Rebel Alliance", "icon": ""}],
        "ships": {
            "shipx": {
                "xws": "shipx",
                "name": "Bench Ship",
                "size": "Small",
                "icon": "",
                "stats": [],
                "actions": [],
                "factions": ["rebelalliance"],
                "has_standard_pilots": True,
            }
        },
        "pilots": pilots,
        "upgrades": upgrades,
        "obstacles": [
            {"id": "obs1", "xws": "obs1", "name": "Asteroid One", "category": "asteroid", "type": "Asteroid", "sources": ["Bench"], "standard": True},
            {"id": "obs2", "xws": "obs2", "name": "Debris Two", "category": "debris", "type": "Debris Cloud", "sources": ["Bench"], "standard": True},
            {"id": "obs3", "xws": "obs3", "name": "Gas Three", "category": "gas", "type": "Gas Cloud", "sources": ["Bench"], "standard": True},
        ],
        "default_obstacles": ["obs1", "obs2", "obs3"],
    }


def _config_for(pilot_id: str, config_index: int) -> dict[str, list[str]]:
    index = config_index % CONFIGS_PER_PILOT
    talent = f"t{index % 15}"
    crew = f"c{(index // 15) % 15}"
    mod = f"m{(index // 225) % 15}"
    return {"talent": [talent], "crew": [crew], "modification": [mod]}


def _new_session() -> Session:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(
        engine,
        tables=[Tournament.__table__, ListModel.__table__, PlayerStanding.__table__],
    )
    return Session(engine)


def build_fixture_session() -> tuple[Session, dict[str, Any], list[dict[str, Any]]]:
    """Seed the synthetic DB and return ``(session, catalog, squads_meta)``."""
    catalog = synthetic_catalog()
    session = _new_session()

    recent_tournaments = []
    old_tournaments = []
    for index in range(10):
        recent = Tournament(
            name=f"Bench Recent {index}",
            date=date(2026, 10, 1) + timedelta(days=index * 7),
            url=f"https://bench.test/recent/{index}",
            source="listfortress",
            format="xwa",
            is_team_event=False,
        )
        old = Tournament(
            name=f"Bench Old {index}",
            date=date(2026, 1, 10) + timedelta(days=index * 15),
            url=f"https://bench.test/old/{index}",
            source="longshanks",
            format="xwa",
            is_team_event=False,
        )
        recent_tournaments.append(recent)
        old_tournaments.append(old)
    session.add_all(recent_tournaments + old_tournaments)
    session.commit()
    recent_ids = [int(t.id) for t in recent_tournaments]
    old_ids = [int(t.id) for t in old_tournaments]

    all_combos = list(combinations(range(PILOT_COUNT), 3))
    random.Random(20261220).shuffle(all_combos)
    pilot_combos = all_combos[:SQUAD_COUNT]

    next_config_index = {f"p{i}": 0 for i in range(PILOT_COUNT)}
    squads_meta: list[dict[str, Any]] = []
    list_rows: list[ListModel] = []
    for squad_index, combo in enumerate(pilot_combos):
        pilots = []
        for pilot_number in combo:
            pid = f"p{pilot_number}"
            config_index = next_config_index[pid]
            next_config_index[pid] = config_index + 1
            pilots.append(
                {
                    "id": pid,
                    "ship": "shipx",
                    "upgrades": _config_for(pid, config_index),
                }
            )
        payload = {
            "faction": "rebelalliance",
            "points": 48,
            "version": "50P-2.1.1",
            "pilots": pilots,
        }
        row = ListModel(
            canonical_signature=f"bench_list_{squad_index}",
            faction="rebelalliance",
            faction_xws_normalized="rebelalliance",
            name=f"Bench List {squad_index}",
            points=48,
            pilot_count=3,
            ship_list="shipx,shipx,shipx",
            list_json=payload,
        )
        list_rows.append(row)
        squads_meta.append({"pilots": pilots, "row": row})

    refit_rows: list[ListModel] = []
    for index in range(REFIT_ROWS):
        pilots = [
            {
                "id": "p_refit",
                "ship": "shipx",
                "upgrades": {
                    "talent": [f"t{index}"],
                    "crew": [f"c{index}"],
                    "modification": ["expensive_mod"],
                },
            },
            {"id": "p0", "ship": "shipx", "upgrades": _config_for("p0", 0)},
            {"id": "p1", "ship": "shipx", "upgrades": _config_for("p1", 0)},
        ]
        row = ListModel(
            canonical_signature=f"bench_refit_{index}",
            faction="rebelalliance",
            faction_xws_normalized="rebelalliance",
            name=f"Bench Refit {index}",
            points=48,
            pilot_count=3,
            ship_list="shipx,shipx,shipx",
            list_json={
                "faction": "rebelalliance",
                "points": 48,
                "version": "50P-2.1.1",
                "pilots": pilots,
            },
        )
        refit_rows.append(row)

    session.add_all(list_rows + refit_rows)
    session.commit()
    for row in list_rows + refit_rows:
        session.refresh(row)

    standings: list[PlayerStanding] = []
    for squad_index, meta in enumerate(squads_meta):
        row = meta["row"]
        submissions = 3 if squad_index < (LEGAL_SUBMISSIONS - SQUAD_COUNT * 2) else 2
        for submission_index in range(submissions):
            use_old = (squad_index + submission_index) % 3 == 0
            tournament_id = (
                old_ids[(squad_index + submission_index) % len(old_ids)]
                if use_old
                else recent_ids[(squad_index * 7 + submission_index) % len(recent_ids)]
            )
            standings.append(
                PlayerStanding(
                    tournament_id=tournament_id,
                    player_name=f"Bench Player {squad_index}-{submission_index}",
                    swiss_wins=5,
                    swiss_losses=5,
                    swiss_draws=0,
                    cut_wins=0,
                    cut_losses=0,
                    cut_draws=0,
                    list_id=int(row.id),
                    list_json={},
                    is_team_member=False,
                )
            )
    for index, row in enumerate(refit_rows):
        tournament_id = recent_ids[index % len(recent_ids)] if index % 2 else old_ids[index % len(old_ids)]
        standings.append(
            PlayerStanding(
                tournament_id=tournament_id,
                player_name=f"Bench Refit Player {index}",
                swiss_wins=4,
                swiss_losses=4,
                swiss_draws=0,
                cut_wins=0,
                cut_losses=0,
                cut_draws=0,
                list_id=int(row.id),
                list_json={},
                is_team_member=False,
            )
        )
    session.add_all(standings)
    session.commit()
    return session, catalog, squads_meta


def _approximate_size(obj: Any, seen: set[int] | None = None) -> int:
    """Recursive ``sys.getsizeof`` approximation with shared-object de-dup."""
    if seen is None:
        seen = set()
    obj_id = id(obj)
    if obj_id in seen:
        return 0
    seen.add(obj_id)
    size = sys.getsizeof(obj)
    if isinstance(obj, dict):
        for key, value in obj.items():
            size += _approximate_size(key, seen)
            size += _approximate_size(value, seen)
    elif isinstance(obj, (list, tuple, set, frozenset)):
        for item in obj:
            size += _approximate_size(item, seen)
    elif hasattr(obj, "__dataclass_fields__"):
        for field_name in obj.__dataclass_fields__:
            size += _approximate_size(getattr(obj, field_name), seen)
    return size


@dataclass
class ProductionFixture:
    catalog: dict[str, Any]
    snapshot: RecommenderSnapshot
    session: Session
    build_seconds: float
    pickle_bytes: int
    approximate_bytes: int
    fixture_seconds: float
    diagnostics: dict[str, Any]

    def counts(self) -> dict[str, Any]:
        return {
            "squads": len(self.snapshot.squads),
            "loadout_configs": sum(len(v) for v in self.snapshot.loadouts_by_pilot.values()),
            "pilots_with_loadouts": len(self.snapshot.loadouts_by_pilot),
            "qualifying_submissions": self.snapshot.diagnostics.get("submissions_qualifying"),
            "diagnostics": self.snapshot.diagnostics,
        }


def build_production_fixture() -> ProductionFixture:
    """Build the fixture and snapshot.

    ``tracemalloc`` is intentionally not wrapped around the build timer: it
    slows Python allocations 4-5x and would misreport production build time.
    Memory is reported via the recursive live-object approximation and pickle
    size instead.
    """
    fixture_start = time.perf_counter()
    session, catalog, _meta = build_fixture_session()
    fixture_seconds = time.perf_counter() - fixture_start

    build_start = time.perf_counter()
    snapshot = build_snapshot(
        session=session,
        catalog=catalog,
        as_of=AS_OF,
        data_version="bench-v1",
    )
    build_seconds = time.perf_counter() - build_start
    pickle_bytes = len(pickle.dumps(snapshot))
    approximate_bytes = _approximate_size(snapshot)
    return ProductionFixture(
        catalog=catalog,
        snapshot=snapshot,
        session=session,
        build_seconds=build_seconds,
        pickle_bytes=pickle_bytes,
        approximate_bytes=approximate_bytes,
        fixture_seconds=fixture_seconds,
        diagnostics=snapshot.diagnostics,
    )


@dataclass
class TimingResult:
    name: str
    iterations: int
    p50_ms: float
    p95_ms: float
    p99_ms: float
    mean_ms: float
    min_ms: float
    max_ms: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "iterations": self.iterations,
            "p50_ms": round(self.p50_ms, 3),
            "p95_ms": round(self.p95_ms, 3),
            "p99_ms": round(self.p99_ms, 3),
            "mean_ms": round(self.mean_ms, 3),
            "min_ms": round(self.min_ms, 3),
            "max_ms": round(self.max_ms, 3),
        }


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    rank = (len(sorted_values) - 1) * pct
    lower = int(rank)
    upper = min(len(sorted_values) - 1, lower + 1)
    weight = rank - lower
    return sorted_values[lower] * (1 - weight) + sorted_values[upper] * weight


def time_call(
    name: str,
    fn: Callable[[], Any],
    *,
    iterations: int = DEFAULT_ITERATIONS,
    warmup: int = DEFAULT_WARMUP,
) -> TimingResult:
    for _ in range(warmup):
        fn()
    samples: list[float] = []
    for _ in range(iterations):
        start = time.process_time()
        fn()
        samples.append((time.process_time() - start) * 1000.0)
    samples.sort()
    return TimingResult(
        name=name,
        iterations=iterations,
        p50_ms=_percentile(samples, 0.50),
        p95_ms=_percentile(samples, 0.95),
        p99_ms=_percentile(samples, 0.99),
        mean_ms=sum(samples) / len(samples),
        min_ms=samples[0],
        max_ms=samples[-1],
    )


def build_scenarios(fixture: ProductionFixture) -> list[tuple[str, Callable[[], Any]]]:
    snapshot = fixture.snapshot
    catalog = fixture.catalog
    cfg = get_config()

    def loadout_runner(request: LoadoutRequest):
        def run():
            response = recommend_loadouts(
                request, snapshot=snapshot, catalog=catalog, config=cfg
            )
            response.model_dump_json()
            return response
        return run

    def lists_runner(request: ListsRequest):
        def run():
            response = recommend_lists(
                request, snapshot=snapshot, catalog=catalog, config=cfg
            )
            response.model_dump_json()
            return response
        return run

    def complete_runner(request: CompleteRequest):
        def run():
            response = complete_squad(
                request, snapshot=snapshot, catalog=catalog, config=cfg
            )
            response.model_dump_json()
            return response
        return run

    context_squad = None
    for squad in snapshot.squads:
        if "p0" in squad.pilot_ids:
            context_squad = {
                "faction": squad.faction,
                "name": "",
                "pilots": squad.pilots_as_dicts(),
                "obstacles": list(squad.obstacles),
            }
            break

    scenarios: list[tuple[str, Callable[[], Any]]] = [
        (
            "loadouts_normal",
            loadout_runner(LoadoutRequest(pilot_xws="p0", faction="rebelalliance", count=3)),
        ),
        (
            "loadouts_excludes_refit",
            loadout_runner(
                LoadoutRequest(
                    pilot_xws="p_refit",
                    faction="rebelalliance",
                    exclude_cards=["m0"],
                    count=3,
                )
            ),
        ),
        (
            "loadouts_current_squad",
            loadout_runner(
                LoadoutRequest(
                    pilot_xws="p0",
                    faction="rebelalliance",
                    current_squad_xws=context_squad,
                    count=3,
                )
            ),
        ),
        (
            "lists_filtered",
            lists_runner(
                ListsRequest(
                    faction="rebelalliance",
                    include_cards=["p0", "t1"],
                    include_mode="all",
                    exclude_cards=["t0"],
                    exclude_mode="any",
                    min_points=47,
                    max_points=50,
                    limit=6,
                    offset=0,
                )
            ),
        ),
        (
            "lists_pagination",
            lists_runner(
                ListsRequest(
                    faction="rebelalliance",
                    min_points=47,
                    max_points=50,
                    limit=6,
                    offset=1200,
                )
            ),
        ),
        (
            "complete_historical",
            complete_runner(
                CompleteRequest(
                    partial_squad_xws={
                        "faction": "rebelalliance",
                        "pilots": [
                            {
                                "id": "p0",
                                "ship": "shipx",
                                "upgrades": {"talent": ["t0"]},
                            }
                        ],
                    },
                    max_points=50,
                    count=3,
                )
            ),
        ),
        (
            "complete_synthesized",
            complete_runner(
                CompleteRequest(
                    partial_squad_xws={
                        "faction": "rebelalliance",
                        "pilots": [{"id": "p_synth", "ship": "shipx", "upgrades": {}}],
                    },
                    max_points=50,
                    count=3,
                )
            ),
        ),
    ]
    return scenarios


def run_benchmarks(
    *,
    iterations: int = DEFAULT_ITERATIONS,
    warmup: int = DEFAULT_WARMUP,
    fixture: ProductionFixture | None = None,
) -> dict[str, Any]:
    fixture = fixture or build_production_fixture()
    scenarios = build_scenarios(fixture)
    results = [
        time_call(name, fn, iterations=iterations, warmup=warmup)
        for name, fn in scenarios
    ]
    return {
        "fixture": {
            "build_seconds": round(fixture.build_seconds, 3),
            "fixture_seconds": round(fixture.fixture_seconds, 3),
            "pickle_bytes": fixture.pickle_bytes,
            "approximate_bytes": fixture.approximate_bytes,
            **fixture.counts(),
        },
        "results": [result.as_dict() for result in results],
    }


def _print_report(report: dict[str, Any]) -> None:
    fixture = report["fixture"]
    print("recommender production-scale synthetic benchmark")
    print(f"  squads                 : {fixture['squads']:,}")
    print(f"  loadout configs        : {fixture['loadout_configs']:,}")
    print(f"  pilots with loadouts   : {fixture['pilots_with_loadouts']:,}")
    print(f"  qualifying submissions : {fixture['qualifying_submissions']:,}")
    print(f"  snapshot build         : {fixture['build_seconds']:.3f} s")
    print(f"  fixture seed           : {fixture['fixture_seconds']:.3f} s")
    print(f"  pickle size            : {fixture['pickle_bytes'] / 1024:.1f} KiB")
    print(f"  approx live size       : {fixture['approximate_bytes'] / (1024 * 1024):.1f} MiB")
    print()
    print(f"{'scenario':<28} {'p50 ms':>8} {'p95 ms':>8} {'p99 ms':>8} {'max ms':>8}")
    for row in report["results"]:
        print(
            f"{row['name']:<28} {row['p50_ms']:>8.3f} {row['p95_ms']:>8.3f} "
            f"{row['p99_ms']:>8.3f} {row['max_ms']:>8.3f}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Recommender production-scale benchmark")
    parser.add_argument("--iterations", type=int, default=DEFAULT_ITERATIONS)
    parser.add_argument("--warmup", type=int, default=DEFAULT_WARMUP)
    parser.add_argument("--json", action="store_true", help="Emit JSON report")
    args = parser.parse_args(argv)
    report = run_benchmarks(iterations=args.iterations, warmup=args.warmup)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        _print_report(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
