import json
from datetime import date
from pathlib import Path

import pytest

from backend import points_history
from backend.points_history import (
    get_latest_points_date,
    get_points_updates,
    load_points_history,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
EXTERNAL_HISTORY_DIR = REPO_ROOT / "external_data" / "points_history"
SYSTEMS = ("legacy", "xwa", "amg", "ffg")
ALIASES = (
    ("legacy", "legacy"),
    ("legacy_x2po", "legacy"),
    ("x2po", "legacy"),
    ("xwa", "xwa"),
    ("amg_50p", "xwa"),
    ("amg", "amg"),
    ("2.5", "amg"),
    ("ffg", "ffg"),
    ("2.0", "ffg"),
)


def _read_history_file(system: str) -> dict:
    path = EXTERNAL_HISTORY_DIR / f"{system}.json"
    assert path.exists(), f"missing points history file for {system}: {path}"
    return json.loads(path.read_text(encoding="utf-8"))


def _assert_history_invariants(system: str, data: dict) -> None:
    """Assert data invariants without pinning the current release."""
    assert isinstance(data, dict), f"{system}: history must be a JSON object"
    if "system" in data:
        assert data["system"] == system, f"{system}: system field mismatch"

    latest = data.get("latest_date")
    assert isinstance(latest, str) and latest, f"{system}: latest_date is missing"
    try:
        date.fromisoformat(latest)
    except ValueError as exc:
        raise AssertionError(f"{system}: latest_date is not ISO: {latest!r}") from exc

    updates = data.get("updates")
    assert isinstance(updates, list) and updates, f"{system}: updates must be non-empty"

    dates = []
    seen = set()
    for index, update in enumerate(updates):
        assert isinstance(update, dict), f"{system}: updates[{index}] is not an object"
        update_date = update.get("date")
        version = update.get("version")
        assert isinstance(update_date, str) and update_date, (
            f"{system}: updates[{index}].date is missing"
        )
        try:
            date.fromisoformat(update_date)
        except ValueError as exc:
            raise AssertionError(
                f"{system}: updates[{index}].date is not ISO: {update_date!r}"
            ) from exc
        assert isinstance(version, str) and version.strip(), (
            f"{system}: updates[{index}].version is empty"
        )
        assert update_date <= latest, (
            f"{system}: updates[{index}] is newer than latest_date"
        )
        key = (update_date, version)
        assert key not in seen, f"{system}: duplicate entry {key}"
        seen.add(key)
        dates.append(update_date)

    assert dates == sorted(dates, reverse=True), (
        f"{system}: updates are not sorted newest-first"
    )
    assert dates[0] == latest, (
        f"{system}: latest_date {latest!r} != first update {dates[0]!r}"
    )


@pytest.mark.parametrize("system", SYSTEMS)
def test_points_history_file_is_coherent(system):
    on_disk = _read_history_file(system)
    _assert_history_invariants(system, on_disk)

    data = load_points_history(system)
    assert data == on_disk, f"loader did not return the on-disk history for {system}"
    assert data["latest_date"] == data["updates"][0]["date"]

    # The loader API must expose the JSON's latest release, not a hardcoded one.
    assert get_latest_points_date(system) == on_disk["latest_date"]
    assert get_points_updates(system) == on_disk["updates"]


@pytest.mark.parametrize(("alias", "system"), ALIASES)
def test_format_aliases_resolve_to_system_history(alias, system):
    on_disk = _read_history_file(system)
    assert get_latest_points_date(alias) == on_disk["latest_date"]
    assert get_points_updates(alias) == on_disk["updates"]


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda data: data["updates"].reverse(), id="unsorted-updates"),
        pytest.param(
            lambda data: data.__setitem__("latest_date", "1999-01-01"),
            id="latest-mismatch",
        ),
        pytest.param(
            lambda data: data["updates"].insert(1, dict(data["updates"][0])),
            id="duplicate-entry",
        ),
        pytest.param(
            lambda data: data["updates"][0].__setitem__("version", " "),
            id="empty-version",
        ),
        pytest.param(
            lambda data: data["updates"][0].__setitem__("date", "not-a-date"),
            id="invalid-date",
        ),
        pytest.param(
            lambda data: data.__setitem__("updates", []),
            id="empty-updates",
        ),
    ],
)
def test_invariants_reject_inconsistent_history(mutate):
    data = _read_history_file("xwa")
    mutate(data)
    with pytest.raises(AssertionError):
        _assert_history_invariants("xwa", data)


def _isolate_points_history(monkeypatch, tmp_path, files=None):
    """Point the loader at a temporary tree so missing/broken files are testable."""
    external_dir = tmp_path / "external_data" / "points_history"
    external_dir.mkdir(parents=True)
    for name, content in (files or {}).items():
        (external_dir / name).write_text(content, encoding="utf-8")

    monkeypatch.setattr(points_history, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(
        points_history, "POINTS_HISTORY_DIR", tmp_path / "backend" / "points_history"
    )


def test_missing_history_has_no_hardcoded_fallback(monkeypatch, tmp_path):
    _isolate_points_history(monkeypatch, tmp_path)
    for system in SYSTEMS:
        assert load_points_history(system) is None
        assert get_latest_points_date(system) is None
        assert get_points_updates(system) == []


def test_corrupt_history_is_not_silently_replaced(monkeypatch, tmp_path):
    _isolate_points_history(monkeypatch, tmp_path, {"xwa.json": "{not valid json"})
    assert load_points_history("xwa") is None
    assert get_latest_points_date("xwa") is None
    assert get_points_updates("xwa") == []


def test_missing_latest_date_is_not_synthesized(monkeypatch, tmp_path):
    updates = [{"date": "2000-01-01", "version": "fixture version"}]
    payload = json.dumps({"system": "xwa", "updates": updates})
    _isolate_points_history(monkeypatch, tmp_path, {"xwa.json": payload})
    data = load_points_history("xwa")
    assert data is not None
    assert get_latest_points_date("xwa") is None
    assert get_points_updates("xwa") == updates
