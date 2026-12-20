"""Production-scale synthetic performance tests for the recommender request path.

The synthetic fixture mirrors the production corpus scale without a database:

- 40-pilot Standard catalog (+ 2 dedicated test pilots) with 46 upgrades and 3
  obstacles, built in memory;
- 3,376 currently legal 3-ship / 48-point canonical squads;
- 10,140 distinct pilot loadout configs;
- 7,769 qualifying submissions (7,757 legal + 12 historical refit rows) split
  across recent and old tournaments.

The fixture and snapshot are built once per test module.  The timing test
warm-loads the in-process service (Pydantic response model construction and
``model_dump_json`` included) and asserts p50 < 10 ms and p95 < 20 ms CPU time
across 220 iterations per scenario.  Run explicitly with::

    python -m pytest backend/tests/test_recommender_performance.py -m performance -s

Normal ``pytest`` runs exclude the marked tests via ``addopts = "-m 'not
performance'"``; the unmarked catalog smoke check still runs in the normal
suite.
"""
from __future__ import annotations

import pytest

from backend.recommender import benchmark as bench_mod
from backend.recommender import completion as completion_mod
from backend.recommender import lists as lists_mod
from backend.recommender import loadouts as loadouts_mod
from backend.recommender import snapshot as snapshot_mod

EXPECTED_SCENARIOS = {
    "loadouts_normal",
    "loadouts_excludes_refit",
    "loadouts_current_squad",
    "lists_filtered",
    "lists_pagination",
    "complete_historical",
    "complete_synthesized",
}


@pytest.fixture(scope="module")
def production_fixture() -> bench_mod.ProductionFixture:
    return bench_mod.build_production_fixture()


@pytest.mark.performance
def test_production_scale_fixture_and_snapshot_build(production_fixture):
    fixture = production_fixture
    counts = fixture.counts()
    assert counts["squads"] == 3376
    assert counts["loadout_configs"] == 10140
    assert counts["loadout_configs"] >= 10000
    assert counts["pilots_with_loadouts"] >= 41
    assert counts["qualifying_submissions"] == 7769
    assert fixture.build_seconds > 0
    assert fixture.pickle_bytes > 0
    assert fixture.approximate_bytes > 0

    snapshot = fixture.snapshot
    total_games = sum(squad.stats.games for squad in snapshot.squads)
    recent_games = sum(squad.stats.recent_games for squad in snapshot.squads)
    assert recent_games > 0, "synthetic fixture must include recent submissions"
    assert total_games > recent_games, "synthetic fixture must include old submissions"

    print(
        "\n[bench] fixture: "
        f"squads={counts['squads']} loadout_configs={counts['loadout_configs']} "
        f"pilots={counts['pilots_with_loadouts']} "
        f"submissions={counts['qualifying_submissions']} "
        f"recent_games={recent_games} total_games={total_games}"
    )
    print(
        f"[bench] build={fixture.build_seconds:.3f}s "
        f"seed={fixture.fixture_seconds:.3f}s "
        f"pickle={fixture.pickle_bytes / 1024:.1f} KiB "
        f"approx_live={fixture.approximate_bytes / (1024 * 1024):.1f} MiB"
    )


@pytest.mark.performance
def test_recommender_request_paths_latency_and_no_db(production_fixture, monkeypatch):
    class _NoDbEngine:
        def connect(self, *args, **kwargs):  # pragma: no cover - assertion guard
            raise AssertionError("recommender request path attempted to open a DB session")

    monkeypatch.setattr(snapshot_mod, "engine", _NoDbEngine())

    def _fail_snapshot_lookup(**kwargs):  # pragma: no cover - assertion guard
        raise AssertionError("request path fell back to snapshot lookup instead of using the warm snapshot")

    monkeypatch.setattr(loadouts_mod, "get_snapshot", _fail_snapshot_lookup)
    monkeypatch.setattr(lists_mod, "get_snapshot", _fail_snapshot_lookup)
    monkeypatch.setattr(completion_mod, "get_snapshot", _fail_snapshot_lookup)

    report = bench_mod.run_benchmarks(
        iterations=220,
        warmup=25,
        fixture=production_fixture,
    )
    results = {row["name"]: row for row in report["results"]}
    assert set(results) == EXPECTED_SCENARIOS
    for name, row in results.items():
        assert row["iterations"] >= 200, name
        assert row["p50_ms"] < 10.0, f"{name} p50 {row['p50_ms']} ms >= 10 ms"
        assert row["p95_ms"] < 20.0, f"{name} p95 {row['p95_ms']} ms >= 20 ms"

    print("\n[bench] request-path CPU timing (220 iterations after 25 warmups):")
    print(f"{'scenario':<26} {'p50 ms':>8} {'p95 ms':>8} {'p99 ms':>8} {'max ms':>8}")
    for name in sorted(results):
        row = results[name]
        print(
            f"{name:<26} {row['p50_ms']:>8.3f} {row['p95_ms']:>8.3f} "
            f"{row['p99_ms']:>8.3f} {row['max_ms']:>8.3f}"
        )


def test_recommender_benchmark_synthetic_catalog_smoke():
    """Lightweight normal-suite smoke check for the synthetic fixture module."""
    catalog = bench_mod.synthetic_catalog()
    assert len(catalog["pilots"]) == bench_mod.PILOT_COUNT + 2
    assert len(catalog["upgrades"]) == 46
    assert len(catalog["obstacles"]) == 3
    assert bench_mod.DEFAULT_ITERATIONS >= 200
    assert callable(bench_mod.run_benchmarks)
    assert callable(bench_mod.build_production_fixture)
