"""Neural v2 bundle provider, gating, revalidation, and merge tests (R5)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.recommender import completion as completion_mod
from backend.recommender import lists as lists_mod
from backend.recommender import loadouts as loadouts_mod
from backend.recommender import service as service_mod
from backend.recommender.neural_provider import (
    clear_neural_cache,
    get_neural_provider,
)
from backend.recommender.schemas import CompleteRequest, ListsRequest, LoadoutRequest
from backend.recommender.snapshot import build_snapshot

from backend.tests.recommender_fixtures import seed_recommender_db, snapshot_catalog

client = TestClient(app)


@pytest.fixture(autouse=True)
def _clear_provider_cache():
    clear_neural_cache()
    yield
    clear_neural_cache()


def _seeded(monkeypatch):
    session = seed_recommender_db()
    catalog = snapshot_catalog()
    snap = build_snapshot(session=session, catalog=catalog, as_of="2026-12-19", data_version="dv1")
    monkeypatch.setattr(service_mod, "get_catalog", lambda: catalog)
    for mod in (loadouts_mod, lists_mod, completion_mod):
        monkeypatch.setattr(mod, "get_catalog", lambda: catalog)
        monkeypatch.setattr(mod, "get_snapshot", lambda **kwargs: snap)
    return snap, catalog


def _bundle_doc():
    meta = {
        "model_version": "listformer_v1_gen10",
        "predicted_wr_vs_meta": 0.61,
        "sim_wr_vs_meta": 0.59,
        "sim_games": 200,
        "novelty_score": 0.81,
        "synergy_highlights": ["p1 crew pass"],
    }
    new_list_xws = {
        "faction": "rebelalliance",
        "name": "",
        "pilots": [
            {"id": "p1", "ship": "shipx", "upgrades": {}},
            {"id": "p2", "ship": "shipx", "upgrades": {}},
            {"id": "p_other_ship", "ship": "shipy", "upgrades": {}},
        ],
        "obstacles": ["obs1", "obs2", "obs3"],
    }
    a_squad = {
        "faction": "rebelalliance",
        "name": "",
        "pilots": [
            {"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"]}},
            {"id": "p2", "ship": "shipx", "upgrades": {}},
            {"id": "p3", "ship": "shipx", "upgrades": {}},
        ],
        "obstacles": ["obs1", "obs2", "obs3"],
    }
    illegal_list = {
        "faction": "rebelalliance",
        "pilots": [
            {
                "id": "p1",
                "ship": "shipx",
                "upgrades": {
                    "talent": ["talent"],
                    "crew": ["crew"],
                    "modification": ["expensive_mod"],
                },
            },
            {"id": "p2", "ship": "shipx", "upgrades": {}},
            {"id": "p3", "ship": "shipx", "upgrades": {}},
        ],
    }
    neural_new_completion = {
        "faction": "rebelalliance",
        "pilots": [
            {"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"]}},
            {"id": "p2", "ship": "shipx", "upgrades": {}},
            {"id": "p_other_ship", "ship": "shipy", "upgrades": {}},
        ],
        "obstacles": ["obs1", "obs2", "obs3"],
    }
    return {
        "schema_version": "m3ta.neural.bundle.v1",
        "model_version": "listformer_v1_gen10",
        "generated_at": "2026-12-19T10:00:00Z",
        "points_revision": "xwa-50p-2026-10-11",
        "manifest_hash": "fixturehash",
        "loadouts": {
            "p1": [
                {"upgrades": {"talent": ["talent"], "crew": ["crew"]}, "score": 0.98, "neural_meta": meta},
                {"upgrades": {"talent": ["talent"]}, "score": 0.97, "neural_meta": meta},
                {
                    "upgrades": {
                        "talent": ["talent"],
                        "crew": ["crew"],
                        "modification": ["expensive_mod"],
                    },
                    "score": 0.9,
                    "neural_meta": meta,
                },
                {
                    "upgrades": {"talent": ["talent"], "crew": ["crew"], "modification": ["cheap_mod"]},
                    "score": 0.99,
                    "neural_meta": meta,
                },
                {"upgrades": {"talent": ["old_card"]}, "score": 0.5, "neural_meta": meta},
                {"upgrades": {"talent": ["doesnotexist"]}, "score": 0.5, "neural_meta": meta},
            ],
            "p2": [
                {
                    "upgrades": {"crew": ["crew"], "modification": ["expensive_mod"]},
                    "score": 0.8,
                    "neural_meta": meta,
                }
            ],
            "unknown_pilot": [{"upgrades": {}, "score": 0.9}],
        },
        "lists": [
            {"xws": new_list_xws, "score": 0.99, "neural_meta": meta},
            {"xws": a_squad, "score": 0.96, "neural_meta": meta},
            {"xws": illegal_list, "score": 0.95, "neural_meta": meta},
            {"faction": "rebelalliance", "pilots": [{"id": "nope"}], "score": 0.9},
        ],
        "completions": [
            {"partial_pilots": ["p1"], "xws": neural_new_completion, "score": 0.97, "neural_meta": meta},
            {"partial_pilots": ["p1"], "xws": a_squad, "score": 0.95, "neural_meta": meta},
            {"partial_pilots": ["p1"], "xws": illegal_list, "score": 0.94, "neural_meta": meta},
        ],
    }


def _write_bundle(tmp_path: Path, doc=None, name="neural.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(doc if doc is not None else _bundle_doc()), encoding="utf-8")
    return path


def test_neural_disabled_by_default_and_config(monkeypatch):
    snap, catalog = _seeded(monkeypatch)
    monkeypatch.delenv("NEURAL_RECOMMENDER_BUNDLE_PATH", raising=False)
    clear_neural_cache()
    assert get_neural_provider() is None

    config = service_mod.get_config_response()
    assert config.neural_available is False
    assert config.experimental_enabled is False

    lists = service_mod.get_lists(ListsRequest(include_experimental=True))
    assert len(lists.lists) == 2 and all(x.source == "meta_v1" for x in lists.lists)
    loadouts = service_mod.get_loadouts(LoadoutRequest(pilot_xws="p1", include_experimental=True))
    assert loadouts.proposals and all(x.source == "meta_v1" for x in loadouts.proposals)
    complete = service_mod.get_complete(
        CompleteRequest(
            partial_squad_xws={
                "faction": "rebelalliance",
                "pilots": [{"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"]}}],
            },
            include_experimental=True,
        )
    )
    assert len(complete.proposals) == 2 and all(x.source == "meta_v1" for x in complete.proposals)


def test_neural_provider_caches_revalidates_and_handles_errors(tmp_path, monkeypatch, caplog):
    snap, catalog = _seeded(monkeypatch)
    path = _write_bundle(tmp_path)
    monkeypatch.setenv("NEURAL_RECOMMENDER_BUNDLE_PATH", str(path))

    provider = get_neural_provider(catalog=catalog)
    assert provider is not None
    assert provider.model_version == "listformer_v1_gen10"
    assert provider.warnings == ()
    # Illegal/nonstandard/unknown loadout entries are dropped or refit.
    entries = provider.loadout_entries("p1")
    assert len(entries) == 3
    assert all("old_card" not in uids and "doesnotexist" not in uids for e in entries for uids in e.upgrades.values())
    assert all("expensive_mod" not in uids for e in entries for uids in e.upgrades.values())
    p2_entries = provider.loadout_entries("p2")
    assert len(p2_entries) == 1
    refit_entry = p2_entries[0]
    assert refit_entry.adapted_for_points is True
    assert "expensive_mod" not in [u for uids in refit_entry.upgrades.values() for u in uids]
    # Illegal list/completion entries dropped; valid ones kept.
    assert len(provider.list_entries()) == 2
    assert len(provider.completion_entries()) == 2
    assert all(e.faction == "rebelalliance" for e in provider.list_entries())
    assert all(e.points == 48 for e in provider.list_entries())

    # Cached by (path, mtime_ns, size).
    assert get_neural_provider(catalog=catalog) is provider
    doc = _bundle_doc()
    doc["model_version"] = "listformer_v1_gen11"
    path.write_text(json.dumps(doc) + "\n", encoding="utf-8")
    updated = get_neural_provider(catalog=catalog)
    assert updated is not None and updated is not provider
    assert updated.model_version == "listformer_v1_gen11"

    # Missing file: unavailable, no exception, single warning.
    clear_neural_cache()
    missing = tmp_path / "missing.json"
    monkeypatch.setenv("NEURAL_RECOMMENDER_BUNDLE_PATH", str(missing))
    assert get_neural_provider(catalog=catalog) is None
    assert get_neural_provider(catalog=catalog) is None
    assert sum("not found" in rec.message for rec in caplog.records) == 1

    # Malformed file: unavailable, no exception, single warning.
    clear_neural_cache()
    caplog.clear()
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    monkeypatch.setenv("NEURAL_RECOMMENDER_BUNDLE_PATH", str(bad))
    assert get_neural_provider(catalog=catalog) is None
    assert get_neural_provider(catalog=catalog) is None
    assert sum("invalid" in rec.message for rec in caplog.records) == 1


def test_neural_config_endpoint_reports_available(tmp_path, monkeypatch):
    _seeded(monkeypatch)
    path = _write_bundle(tmp_path)
    monkeypatch.setenv("NEURAL_RECOMMENDER_BUNDLE_PATH", str(path))
    clear_neural_cache()
    response = client.get("/api/recommender/config")
    assert response.status_code == 200
    data = response.json()
    assert data["neural_available"] is True
    assert data["experimental_enabled"] is True
    assert data["neural_enabled"] is True
    assert data["neural_bundle_configured"] is True


def test_neural_lists_merge_dedupe_filters_and_source_filter(tmp_path, monkeypatch):
    snap, catalog = _seeded(monkeypatch)
    path = _write_bundle(tmp_path)
    monkeypatch.setenv("NEURAL_RECOMMENDER_BUNDLE_PATH", str(path))
    clear_neural_cache()

    # Default request never merges neural even when configured.
    default = service_mod.get_lists(ListsRequest())
    assert len(default.lists) == 2
    assert all(x.source == "meta_v1" for x in default.lists)

    merged = service_mod.get_lists(ListsRequest(include_experimental=True))
    assert merged.total == 3
    assert len(merged.lists) == 3
    sources = [x.source for x in merged.lists]
    assert sources.count("neural_v2") == 1
    assert sources.count("meta_v1") == 2
    neural = next(x for x in merged.lists if x.source == "neural_v2")
    assert neural.neural_meta is not None
    assert neural.neural_meta.model_version == "listformer_v1_gen10"
    assert neural.evidence.games == 0 and neural.evidence.show_badge is False
    # The duplicate A squad signature stays meta_v1 under source all.
    a_sig = next(x.signature for x in default.lists if x.evidence.games == 26)
    assert [x.signature for x in merged.lists].count(a_sig) == 1
    assert next(x for x in merged.lists if x.signature == a_sig).source == "meta_v1"

    # source_filter=meta_v1 excludes neural; neural_v2 returns only neural.
    meta_only = service_mod.get_lists(
        ListsRequest(include_experimental=True, source_filter="meta_v1")
    )
    assert len(meta_only.lists) == 2 and all(x.source == "meta_v1" for x in meta_only.lists)
    neural_only = service_mod.get_lists(
        ListsRequest(include_experimental=True, source_filter="neural_v2")
    )
    assert len(neural_only.lists) == 2
    assert all(x.source == "neural_v2" and x.neural_meta is not None for x in neural_only.lists)
    # Duplicate signature now served as neural_v2 with snapshot evidence.
    dup = next(x for x in neural_only.lists if x.signature == a_sig)
    assert dup.evidence.games == 26 and dup.evidence.show_badge is False

    # Request filters still apply to neural entries.
    filtered = service_mod.get_lists(
        ListsRequest(
            include_experimental=True,
            source_filter="neural_v2",
            exclude_cards=["talent"],
        )
    )
    assert len(filtered.lists) == 1
    assert filtered.lists[0].evidence.games == 0
    with_crew = service_mod.get_lists(
        ListsRequest(include_experimental=True, include_cards=["crew"], source_filter="all")
    )
    assert all(x.source == "meta_v1" for x in with_crew.lists)


def test_neural_loadouts_merge_mmr_dedupe_and_source_filter(tmp_path, monkeypatch):
    snap, catalog = _seeded(monkeypatch)
    path = _write_bundle(tmp_path)
    monkeypatch.setenv("NEURAL_RECOMMENDER_BUNDLE_PATH", str(path))
    clear_neural_cache()

    default = service_mod.get_loadouts(LoadoutRequest(pilot_xws="p1", count=3))
    assert len(default.proposals) == 2
    assert all(x.source == "meta_v1" for x in default.proposals)

    merged = service_mod.get_loadouts(
        LoadoutRequest(pilot_xws="p1", count=3, include_experimental=True)
    )
    assert len(merged.proposals) == 3
    neural = [x for x in merged.proposals if x.source == "neural_v2"]
    assert len(neural) == 1
    assert neural[0].neural_meta is not None
    assert neural[0].neural_meta.model_version == "listformer_v1_gen10"
    assert neural[0].evidence.games == 0 and neural[0].evidence.show_badge is False
    assert merged.proposals[0].source == "neural_v2"  # highest score primary
    assert {x.diversity_tag for x in merged.proposals} == {"primary", "variant", "alternative"}

    meta_only = service_mod.get_loadouts(
        LoadoutRequest(pilot_xws="p1", include_experimental=True, source_filter="meta_v1")
    )
    assert len(meta_only.proposals) == 2 and all(x.source == "meta_v1" for x in meta_only.proposals)

    neural_only = service_mod.get_loadouts(
        LoadoutRequest(pilot_xws="p1", count=3, include_experimental=True, source_filter="neural_v2")
    )
    assert neural_only.proposals
    assert all(x.source == "neural_v2" and x.neural_meta is not None for x in neural_only.proposals)
    # Duplicate signature under neural-only gets snapshot evidence.
    by_upgrades = {tuple(sorted((slot, tuple(uids)) for slot, uids in p.upgrades.items())): p for p in neural_only.proposals}
    c_prop = by_upgrades.get((("crew", ("crew",)), ("talent", ("talent",))))
    assert c_prop is not None and c_prop.evidence.games == 15

    excluded = service_mod.get_loadouts(
        LoadoutRequest(
            pilot_xws="p1",
            count=3,
            include_experimental=True,
            source_filter="neural_v2",
            exclude_cards=["crew"],
        )
    )
    assert excluded.proposals
    assert all("crew" not in [u for uids in p.upgrades.values() for u in uids] for p in excluded.proposals)

    # exclude_signatures removes the neural candidate from the pool.
    first_sig = merged.proposals[0].signature
    excluded_sig = service_mod.get_loadouts(
        LoadoutRequest(
            pilot_xws="p1",
            count=3,
            include_experimental=True,
            exclude_signatures=[first_sig],
        )
    )
    assert all(p.signature != first_sig for p in excluded_sig.proposals)


def test_neural_complete_merge_delta_and_source_filter(tmp_path, monkeypatch):
    snap, catalog = _seeded(monkeypatch)
    path = _write_bundle(tmp_path)
    monkeypatch.setenv("NEURAL_RECOMMENDER_BUNDLE_PATH", str(path))
    clear_neural_cache()
    partial = {
        "faction": "rebelalliance",
        "pilots": [{"id": "p1", "ship": "shipx", "upgrades": {"talent": ["talent"]}}],
    }
    default = service_mod.get_complete(CompleteRequest(partial_squad_xws=partial, count=3))
    assert len(default.proposals) == 2
    assert all(x.source == "meta_v1" for x in default.proposals)

    merged = service_mod.get_complete(
        CompleteRequest(partial_squad_xws=partial, count=3, include_experimental=True)
    )
    assert len(merged.proposals) == 3
    neural = [x for x in merged.proposals if x.source == "neural_v2"]
    assert len(neural) == 1
    proposal = neural[0]
    assert proposal.neural_meta is not None
    assert proposal.neural_meta.model_version == "listformer_v1_gen10"
    assert proposal.evidence.games == 0 and proposal.evidence.show_badge is False
    assert {p.id for p in proposal.added.pilots} == {"p2", "p_other_ship"}
    assert proposal.added.upgrades == []
    assert proposal.added.obstacles_defaulted is True
    assert proposal.xws["obstacles"] == ["obs1", "obs2", "obs3"]

    meta_only = service_mod.get_complete(
        CompleteRequest(partial_squad_xws=partial, include_experimental=True, source_filter="meta_v1")
    )
    assert len(meta_only.proposals) == 2 and all(x.source == "meta_v1" for x in meta_only.proposals)

    neural_only = service_mod.get_complete(
        CompleteRequest(partial_squad_xws=partial, count=3, include_experimental=True, source_filter="neural_v2")
    )
    assert len(neural_only.proposals) == 2
    assert all(x.source == "neural_v2" and x.neural_meta is not None for x in neural_only.proposals)
    # Duplicate A signature gets snapshot evidence; added delta still computed.
    a_sig = next(x.signature for x in default.proposals if x.evidence.games == 26)
    dup = next(x for x in neural_only.proposals if x.signature == a_sig)
    assert dup.evidence.games == 26
    assert {p.id for p in dup.added.pilots} == {"p2", "p3"}

    excluded = service_mod.get_complete(
        CompleteRequest(
            partial_squad_xws=partial,
            count=3,
            include_experimental=True,
            exclude_cards=["p_other_ship"],
        )
    )
    assert all(x.source == "meta_v1" for x in excluded.proposals)


def test_neural_provider_does_not_import_torch_or_onnx():
    source = Path("backend/recommender/neural_provider.py").read_text(encoding="utf-8")
    for line in source.splitlines():
        stripped = line.strip()
        if stripped.startswith(("import ", "from ")):
            assert "torch" not in stripped and "onnx" not in stripped
