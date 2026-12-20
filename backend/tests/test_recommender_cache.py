"""Cache-key, warm-hook, and request-path (no SQL) tests."""
from __future__ import annotations

from backend.recommender import snapshot as snapshot_mod
from backend.recommender.snapshot import build_snapshot

from backend.tests.recommender_fixtures import seed_recommender_db, snapshot_catalog


def test_cache_key_contains_expected_segments():
    catalog = snapshot_catalog()
    key = snapshot_mod.snapshot_key(catalog=catalog, data_version="dv9", as_of="2026-12-19")
    for part in (
        "recommender_snapshot",
        "schema=m3ta-rec-snapshot/v1",
        "points=xwa-50p-2026-10-11",
        "manifest=fixturehash",
        "data=dv9",
        "pool=",
        "code=",
        "as_of=2026-12-19",
    ):
        assert part in key


def test_snapshot_uses_get_cached_or_compute(monkeypatch):
    catalog = snapshot_catalog()
    session = seed_recommender_db()
    built = build_snapshot(session=session, catalog=catalog, as_of="2026-12-19", data_version="dv1")
    seen = {}

    def fake_cached(key, compute_fn, force=False):
        seen["key"] = key
        seen["force"] = force
        return compute_fn()

    monkeypatch.setattr(snapshot_mod, "get_catalog", lambda: catalog)
    monkeypatch.setattr(snapshot_mod, "current_version", lambda: "dv1")
    monkeypatch.setattr(snapshot_mod, "get_cached_or_compute", fake_cached)
    monkeypatch.setattr(snapshot_mod, "build_snapshot", lambda **kw: built)
    snapshot_mod.clear_snapshot_memo()
    snap = snapshot_mod.get_snapshot(force_refresh=True)
    assert snap is built
    assert seen["force"] is True
    assert seen["key"].startswith("recommender_snapshot|")
    snapshot_mod.clear_snapshot_memo()


def test_warm_hook_records_warm_state(monkeypatch):
    from backend import main as main_mod

    session = seed_recommender_db()
    catalog = snapshot_catalog()
    built = build_snapshot(session=session, catalog=catalog, as_of="2026-12-19", data_version="dv1")
    monkeypatch.setattr(snapshot_mod, "get_catalog", lambda: catalog)
    monkeypatch.setattr(snapshot_mod, "current_version", lambda: "dv1")
    monkeypatch.setattr(snapshot_mod, "build_snapshot", lambda **kw: built)
    snapshot_mod.clear_snapshot_memo()
    main_mod._warm_recommender_snapshot(force_refresh=True)
    state = main_mod._warm_state["recommender"]
    assert state["squads"] == 2
    assert state["loadouts"] == sum(len(v) for v in built.loadouts_by_pilot.values())
    assert "error" not in state
    assert state["snapshot_version"].startswith("recommender_snapshot|")
    snapshot_mod.clear_snapshot_memo()
