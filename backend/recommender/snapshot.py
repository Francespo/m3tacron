"""Cached in-memory snapshot for the public recommender.

Built from the existing SQLAlchemy tables (``tournament``, ``playerstanding``,
``list``) with portable queries so SQLite fixtures work in tests and Postgres
serves production.  The snapshot is immutable after build and keyed by
snapshot schema + points revision + catalog manifest hash + DB data version +
pool/scoring config + local code fingerprint.
"""
from __future__ import annotations

import hashlib
import json
import math
import pickle
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlmodel import Session

from ..cache import current_version, get_cached_or_compute
from ..database import engine
from ..models import List as ListModel
from ..models import PlayerStanding, Tournament
from ..utils.list_keys import coerce_list_json
from .canonicalize import (
    canonical_config_key,
    canonical_squad_key,
    canonical_upgrade_ids,
    canonicalize_historical_list,
    get_card_resolver,
    loadout_signature,
    squad_card_set,
    squad_pilot_set,
    squad_ship_set,
    squad_signature,
)
from .config import RecommenderConfig, get_config
from .legality import (
    default_obstacles,
    get_catalog,
    manifest_hash,
    normalize_and_validate_squad,
    points_date,
    points_revision,
    validate_fragment,
)

SNAPSHOT_SCHEMA_VERSION = "m3ta-rec-snapshot/v1"


@dataclass(frozen=True)
class StatsCounts:
    games: int = 0
    wins: int = 0
    lists: int = 0
    recent_games: int = 0
    recent_wins: int = 0
    recent_lists: int = 0

    def __add__(self, other: "StatsCounts") -> "StatsCounts":
        return StatsCounts(
            games=self.games + other.games,
            wins=self.wins + other.wins,
            lists=self.lists + other.lists,
            recent_games=self.recent_games + other.recent_games,
            recent_wins=self.recent_wins + other.recent_wins,
            recent_lists=self.recent_lists + other.recent_lists,
        )

    def as_dict(self) -> dict[str, int]:
        return {
            "games": self.games,
            "wins": self.wins,
            "lists": self.lists,
            "recent_games": self.recent_games,
            "recent_wins": self.recent_wins,
            "recent_lists": self.recent_lists,
        }


@dataclass(frozen=True)
class PilotLoadout:
    id: str
    ship: str
    upgrades: tuple[tuple[str, tuple[str, ...]], ...] = ()

    def upgrades_dict(self) -> dict[str, list[str]]:
        return {slot: list(uids) for slot, uids in self.upgrades}

    def upgrade_ids(self) -> tuple[str, ...]:
        ids: list[str] = []
        for _slot, uids in self.upgrades:
            ids.extend(uids)
        return tuple(sorted(ids))


def _pilot_loadout_from_dict(raw: dict[str, Any]) -> PilotLoadout:
    upgrades: list[tuple[str, tuple[str, ...]]] = []
    for slot, uids in sorted((raw.get("upgrades") or {}).items()):
        values = tuple(str(u) for u in (uids or []) if u)
        if values:
            upgrades.append((str(slot), values))
    return PilotLoadout(
        id=str(raw.get("id") or ""),
        ship=str(raw.get("ship") or ""),
        upgrades=tuple(upgrades),
    )


def _pilots_as_dicts(pilots: tuple[PilotLoadout, ...]) -> list[dict[str, Any]]:
    return [
        {"id": p.id, "ship": p.ship, "upgrades": p.upgrades_dict()}
        for p in pilots
    ]


@dataclass(frozen=True)
class SquadRecord:
    signature: str
    canonical_key: str
    faction: str
    obstacles: tuple[str, ...]
    pilots: tuple[PilotLoadout, ...]
    points: int
    stats: StatsCounts
    card_set: frozenset[str]
    pilot_ids: tuple[str, ...]
    ship_ids: tuple[str, ...]

    def pilots_as_dicts(self) -> list[dict[str, Any]]:
        return _pilots_as_dicts(self.pilots)


@dataclass(frozen=True)
class LoadoutRecord:
    signature: str
    pilot_xws: str
    ship_xws: str
    upgrades: tuple[tuple[str, tuple[str, ...]], ...]
    upgrade_ids: tuple[str, ...]
    loadout_spent: int
    stats: StatsCounts
    fragment_legal: bool
    fragment_error_codes: tuple[str, ...] = ()

    def upgrades_dict(self) -> dict[str, list[str]]:
        return {slot: list(uids) for slot, uids in self.upgrades}


@dataclass(frozen=True)
class PilotConfigIndex:
    configs: tuple[tuple[tuple[str, ...], int], ...] = ()
    postings: dict[str, tuple[int, ...]] = field(default_factory=dict)
    upgrade_counts: dict[str, int] = field(default_factory=dict)
    pair_counts: dict[tuple[str, str], int] = field(default_factory=dict)
    total_weight: int = 0


@dataclass(frozen=True)
class SnapshotMeta:
    schema_version: str
    points_revision: str
    points_date: str
    points_version: str
    manifest_hash: str
    data_version: str
    pool_date_from: str
    points_min: int
    points_max: int
    recency_days: int
    recency_as_of: str
    scoring_version: str
    pool_version: str
    code_fingerprint: str
    built_at: str


@dataclass(frozen=True)
class RecommenderSnapshot:
    meta: SnapshotMeta
    squads: tuple[SquadRecord, ...]
    squad_by_signature: dict[str, int]
    squads_by_faction: dict[str, tuple[int, ...]]
    squads_by_pilot: dict[str, tuple[int, ...]]
    squads_by_ship: dict[str, tuple[int, ...]]
    loadouts_by_pilot: dict[str, tuple[LoadoutRecord, ...]]
    pilot_configs: dict[str, PilotConfigIndex]
    global_upgrade_prior: dict[str, float]
    diagnostics: dict[str, Any]
    # Process-local derived caches (scores, validation, refits, xws).  The
    # snapshot is immutable, so values keyed by config fingerprint can be
    # reused across requests.  Never used for correctness, only speed.
    caches: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def version_key(self) -> str:
        return snapshot_key_from_meta(self.meta)


def estimate_snapshot_bytes(snapshot: "RecommenderSnapshot") -> int:
    """Return the pickled snapshot size in bytes (for warm diagnostics)."""
    try:
        return len(pickle.dumps(snapshot))
    except Exception:
        return 0


def cache_bucket(snapshot: "RecommenderSnapshot", name: str, max_size: int = 50000) -> dict:
    """Return a mutable per-snapshot cache dict, bounded to avoid leaks."""
    caches = snapshot.caches
    bucket = caches.get(name)
    if bucket is None:
        bucket = {}
        caches[name] = bucket
    elif len(bucket) > max_size:
        bucket.clear()
    return bucket


def snapshot_key_from_meta(meta: SnapshotMeta) -> str:
    return (
        f"recommender_snapshot|schema={meta.schema_version}"
        f"|points={meta.points_revision}"
        f"|manifest={meta.manifest_hash}"
        f"|data={meta.data_version}"
        f"|pool={_pool_hash_values(meta.pool_date_from, meta.points_min, meta.points_max, meta.recency_days, meta.scoring_version, meta.pool_version)}"
        f"|code={meta.code_fingerprint}"
    )


def _pool_hash_values(
    date_from: str,
    points_min: int,
    points_max: int,
    recency_days: int,
    scoring_version: str,
    pool_version: str,
) -> str:
    payload = {
        "date_from": date_from,
        "points_min": points_min,
        "points_max": points_max,
        "recency_days": recency_days,
        "scoring_version": scoring_version,
        "pool_version": pool_version,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _local_code_fingerprint() -> str:
    backend_dir = Path(__file__).resolve().parents[1]
    files: list[Path] = sorted((backend_dir / "recommender").glob("*.py"))
    for name in ("catalog.py", "rules.py", "codec.py", "slots.py", "obstacles.py", "config.py", "schemas.py"):
        path = backend_dir / "build" / name
        if path.is_file():
            files.append(path)
    digest = hashlib.sha256()
    for path in sorted(files, key=lambda p: p.as_posix()):
        try:
            digest.update(path.relative_to(backend_dir).as_posix().encode("utf-8"))
            digest.update(path.read_bytes())
        except OSError:
            continue
    return digest.hexdigest()[:16]


def _as_date(value: Any) -> date:
    if value is None:
        return datetime.now(timezone.utc).date()
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def snapshot_key(
    *,
    catalog: dict[str, Any] | None = None,
    config: RecommenderConfig | None = None,
    data_version: str | None = None,
    as_of: Any = None,
    code_fingerprint: str | None = None,
) -> str:
    catalog = catalog or get_catalog()
    cfg = config or get_config()
    meta = SnapshotMeta(
        schema_version=SNAPSHOT_SCHEMA_VERSION,
        points_revision=points_revision(catalog),
        points_date=points_date(catalog),
        points_version=str(catalog.get("version") or ""),
        manifest_hash=manifest_hash(catalog),
        data_version=str(data_version if data_version is not None else (current_version() or "unknown")),
        pool_date_from=cfg.pool_date_from,
        points_min=cfg.points_min,
        points_max=cfg.points_max,
        recency_days=cfg.recency_days,
        recency_as_of=_as_date(as_of).isoformat(),
        scoring_version=cfg.scoring_version,
        pool_version=cfg.pool_version,
        code_fingerprint=code_fingerprint or _local_code_fingerprint(),
        built_at="",
    )
    key = snapshot_key_from_meta(meta)
    if as_of is not None:
        key += f"|as_of={meta.recency_as_of}"
    return key


def _games_and_wins(row: Any) -> tuple[int, int]:
    sw = max(0, int(row.swiss_wins or 0))
    sl = max(0, int(row.swiss_losses or 0))
    sd = max(0, int(row.swiss_draws or 0))
    cw = max(0, int(row.cut_wins or 0))
    cl = max(0, int(row.cut_losses or 0))
    cd = max(0, int(row.cut_draws or 0))
    return sw + sl + sd + cw + cl + cd, sw + cw


def build_snapshot(
    *,
    catalog: dict[str, Any] | None = None,
    session: Session | None = None,
    config: RecommenderConfig | None = None,
    as_of: Any = None,
    data_version: str | None = None,
    code_fingerprint: str | None = None,
) -> RecommenderSnapshot:
    t0 = time.perf_counter()
    catalog = catalog or get_catalog()
    cfg = config or get_config()
    as_of_date = _as_date(as_of)
    cutoff_date = as_of_date - timedelta(days=cfg.recency_days)
    date_from = date.fromisoformat(cfg.pool_date_from)
    resolver = get_card_resolver(catalog)

    diagnostics: dict[str, Any] = {
        "submissions_total": 0,
        "submissions_qualifying": 0,
        "list_rows_fetched": 0,
        "list_rows_parsed": 0,
        "list_rows_dropped": 0,
        "drop_reasons": {},
        "ready_squads_accepted": 0,
        "ready_squads_merged": 0,
        "ready_squads_dropped_by_code": {},
        "loadout_configs": 0,
        "pilots_with_loadouts": 0,
        "repaired_pilot_ids": [],
    }

    def bump(bucket: dict[str, int], key: str, amount: int = 1) -> None:
        bucket[key] = int(bucket.get(key, 0)) + amount

    # ---- 1. aggregate qualifying playerstanding submissions per list_id ----
    list_stats: dict[int, StatsCounts] = {}
    own_session = session is None
    if session is None:
        session = Session(engine)
    try:
        stmt = (
            select(
                PlayerStanding.id,
                PlayerStanding.list_id,
                PlayerStanding.tournament_id,
                PlayerStanding.swiss_wins,
                PlayerStanding.swiss_losses,
                PlayerStanding.swiss_draws,
                PlayerStanding.cut_wins,
                PlayerStanding.cut_losses,
                PlayerStanding.cut_draws,
                Tournament.date,
                Tournament.is_team_event,
                PlayerStanding.is_team_member,
                ListModel.points,
            )
            .join(Tournament, Tournament.id == PlayerStanding.tournament_id)
            .join(ListModel, ListModel.id == PlayerStanding.list_id)
            .where(
                Tournament.format == "xwa",
                Tournament.date >= date_from,
                PlayerStanding.list_id.isnot(None),
            )
        )
        rows = session.execute(stmt).all()
    finally:
        if own_session:
            session.close()

    for row in rows:
        diagnostics["submissions_total"] += 1
        if row.is_team_event and not row.is_team_member:
            continue
        if row.points is None or not (cfg.points_min <= int(row.points) <= cfg.points_max):
            continue
        games, wins = _games_and_wins(row)
        if games <= 0:
            continue
        diagnostics["submissions_qualifying"] += 1
        event_date = row.date
        if isinstance(event_date, datetime):
            event_date = event_date.date()
        is_recent = bool(event_date and cutoff_date <= event_date <= as_of_date)
        submission = StatsCounts(
            games=games,
            wins=wins,
            lists=1,
            recent_games=games if is_recent else 0,
            recent_wins=wins if is_recent else 0,
            recent_lists=1 if is_recent else 0,
        )
        list_id = int(row.list_id)
        existing = list_stats.get(list_id)
        list_stats[list_id] = submission if existing is None else existing + submission

    # ---- 2. fetch and canonicalize candidate list rows in chunks ----
    squad_acc: dict[str, dict[str, Any]] = {}
    config_acc: dict[tuple[str, tuple[str, ...]], dict[str, Any]] = {}
    list_ids = sorted(list_stats)
    own_session = session is None
    if session is None:
        session = Session(engine)
    try:
        for offset in range(0, len(list_ids), 500):
            chunk = list_ids[offset : offset + 500]
            list_stmt = select(
                ListModel.id,
                ListModel.canonical_signature,
                ListModel.faction,
                ListModel.points,
                ListModel.pilot_count,
                ListModel.ship_list,
                ListModel.list_json,
            ).where(ListModel.id.in_(chunk))
            list_rows = session.execute(list_stmt).all()
            for list_row in list_rows:
                diagnostics["list_rows_fetched"] += 1
                stats = list_stats.get(int(list_row.id))
                if stats is None:
                    continue
                raw_json = coerce_list_json(list_row.list_json)
                record = canonicalize_historical_list(raw_json, catalog, resolver)
                diagnostics["list_rows_parsed"] += 1
                if record is None or record.errors:
                    diagnostics["list_rows_dropped"] += 1
                    if record is None:
                        bump(diagnostics["drop_reasons"], "UNPARSEABLE")
                    else:
                        for err in record.errors:
                            bump(diagnostics["drop_reasons"], err.get("code") or "ERROR")
                    continue
                if record.repaired:
                    diagnostics["repaired_pilot_ids"].extend(record.repaired)

                normalized_squad = {
                    "faction": record.faction,
                    "pilots": record.pilots,
                    "obstacles": default_obstacles(catalog),
                }
                result = normalize_and_validate_squad(
                    normalized_squad,
                    catalog,
                    fill_obstacles=True,
                )
                validation = result["validation"]
                normalized = result["normalized"]
                points = int(validation.get("points") or 0)

                # Ready squads: only currently 100% legal Standard squads.
                if validation.get("legal"):
                    obstacles = tuple(normalized.get("obstacles") or default_obstacles(catalog))
                    pilots = tuple(_pilot_loadout_from_dict(p) for p in normalized.get("pilots") or [])
                    key = canonical_squad_key(normalized.get("faction") or "", list(obstacles), normalized.get("pilots") or [])
                    signature = squad_signature(normalized.get("faction") or "", list(obstacles), normalized.get("pilots") or [])
                    existing = squad_acc.get(key)
                    if existing is None:
                        squad_acc[key] = {
                            "signature": signature,
                            "canonical_key": key,
                            "faction": str(normalized.get("faction") or ""),
                            "obstacles": obstacles,
                            "pilots": pilots,
                            "points": points,
                            "stats": stats,
                        }
                    else:
                        existing["stats"] = existing["stats"] + stats
                        diagnostics["ready_squads_merged"] += 1
                else:
                    codes = sorted({e.get("code") or "error" for e in validation.get("errors") or []})
                    for code in codes:
                        bump(diagnostics["ready_squads_dropped_by_code"], code)

                # Loadout configs: count each qualifying submission once per
                # distinct pilot config it contains (even if repeated pilots).
                seen_configs: set[tuple[str, tuple[str, ...]]] = set()
                for pilot in record.pilots:
                    pid = str(pilot.get("id") or "")
                    pilot_card = (catalog.get("pilots") or {}).get(pid)
                    if not pilot_card or not pilot_card.get("standard", False):
                        continue
                    upgrades_map = pilot.get("upgrades") or {}
                    config_key = canonical_config_key(pid, upgrades_map)
                    if config_key in seen_configs:
                        continue
                    seen_configs.add(config_key)
                    existing_cfg = config_acc.get(config_key)
                    upgrades_pairs = tuple(
                        (str(slot), tuple(str(u) for u in (uids or []) if u))
                        for slot, uids in sorted(upgrades_map.items())
                        if uids
                    )
                    if existing_cfg is None:
                        config_acc[config_key] = {
                            "signature": loadout_signature(pid, upgrades_map),
                            "pilot_xws": pid,
                            "ship_xws": str(pilot_card.get("ship") or pilot.get("ship") or ""),
                            "upgrades": upgrades_pairs,
                            "stats": stats,
                        }
                    else:
                        existing_cfg["stats"] = existing_cfg["stats"] + stats
    finally:
        if own_session:
            session.close()

    # ---- 3. build immutable squad records + indexes ----
    squads_list: list[SquadRecord] = []
    for key, acc in squad_acc.items():
        pilots: tuple[PilotLoadout, ...] = acc["pilots"]
        pilots_dicts = _pilots_as_dicts(pilots)
        squads_list.append(
            SquadRecord(
                signature=acc["signature"],
                canonical_key=key,
                faction=acc["faction"],
                obstacles=acc["obstacles"],
                pilots=pilots,
                points=int(acc["points"]),
                stats=acc["stats"],
                card_set=squad_card_set(pilots_dicts),
                pilot_ids=tuple(p.id for p in pilots),
                ship_ids=tuple(p.ship for p in pilots),
            )
        )
    squads_list.sort(key=lambda s: s.signature)
    squads = tuple(squads_list)
    squad_by_signature = {s.signature: idx for idx, s in enumerate(squads)}

    by_faction: dict[str, list[int]] = {}
    by_pilot: dict[str, list[int]] = {}
    by_ship: dict[str, list[int]] = {}
    for idx, squad in enumerate(squads):
        by_faction.setdefault(squad.faction, []).append(idx)
        for pid in set(squad.pilot_ids):
            by_pilot.setdefault(pid, []).append(idx)
        for sid in set(squad.ship_ids):
            by_ship.setdefault(sid, []).append(idx)

    # ---- 4. build immutable loadout records + co-occurrence indexes ----
    loadouts_by_pilot_lists: dict[str, list[LoadoutRecord]] = {}
    for (pilot_xws, upgrade_ids), acc in config_acc.items():
        upgrades = acc["upgrades"]
        upgrades_map = {slot: list(uids) for slot, uids in upgrades}
        pilot_card = (catalog.get("pilots") or {}).get(pilot_xws) or {}
        upgrades_catalog = catalog.get("upgrades") or {}
        loadout_spent = sum(
            int((upgrades_catalog.get(uid) or {}).get("cost") or 0)
            for uid in upgrade_ids
        )
        fragment = validate_fragment(
            pilot_xws,
            upgrades_map,
            catalog,
            faction=str(pilot_card.get("faction") or ""),
        )
        record = LoadoutRecord(
            signature=acc["signature"],
            pilot_xws=pilot_xws,
            ship_xws=acc["ship_xws"],
            upgrades=upgrades,
            upgrade_ids=upgrade_ids,
            loadout_spent=loadout_spent,
            stats=acc["stats"],
            fragment_legal=bool(fragment.get("legal")),
            fragment_error_codes=tuple(sorted({e.get("code") or "error" for e in fragment.get("errors") or []})),
        )
        loadouts_by_pilot_lists.setdefault(pilot_xws, []).append(record)

    loadouts_by_pilot: dict[str, tuple[LoadoutRecord, ...]] = {}
    for pilot_xws, records in loadouts_by_pilot_lists.items():
        records.sort(key=lambda r: r.signature)
        loadouts_by_pilot[pilot_xws] = tuple(records)

    pilot_configs: dict[str, PilotConfigIndex] = {}
    global_counts: dict[str, int] = {}
    global_total = 0
    for pilot_xws, records in loadouts_by_pilot.items():
        configs: list[tuple[tuple[str, ...], int]] = []
        postings_lists: dict[str, list[int]] = {}
        upgrade_counts: dict[str, int] = {}
        pair_counts: dict[tuple[str, str], int] = {}
        total_weight = 0
        for idx, record in enumerate(records):
            weight = max(1, int(record.stats.lists))
            configs.append((record.upgrade_ids, weight))
            total_weight += weight
            unique_ids = sorted(set(record.upgrade_ids))
            for uid in unique_ids:
                postings_lists.setdefault(uid, []).append(idx)
                upgrade_counts[uid] = upgrade_counts.get(uid, 0) + weight
                global_counts[uid] = global_counts.get(uid, 0) + weight
            global_total += weight
            for i in range(len(unique_ids)):
                for j in range(i + 1, len(unique_ids)):
                    pair = (unique_ids[i], unique_ids[j])
                    pair_counts[pair] = pair_counts.get(pair, 0) + weight
        pilot_configs[pilot_xws] = PilotConfigIndex(
            configs=tuple(configs),
            postings={uid: tuple(idxs) for uid, idxs in postings_lists.items()},
            upgrade_counts=upgrade_counts,
            pair_counts=pair_counts,
            total_weight=total_weight,
        )

    denominator = max(1, global_total + max(1, len(global_counts)))
    global_upgrade_prior = {
        uid: (count + 1.0) / denominator
        for uid, count in sorted(global_counts.items())
    }

    diagnostics["ready_squads_accepted"] = len(squads)
    diagnostics["loadout_configs"] = sum(len(v) for v in loadouts_by_pilot.values())
    diagnostics["pilots_with_loadouts"] = len(loadouts_by_pilot)
    diagnostics["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
    diagnostics["repaired_pilot_ids"] = sorted(set(diagnostics["repaired_pilot_ids"]))

    meta = SnapshotMeta(
        schema_version=SNAPSHOT_SCHEMA_VERSION,
        points_revision=points_revision(catalog),
        points_date=points_date(catalog),
        points_version=str(catalog.get("version") or ""),
        manifest_hash=manifest_hash(catalog),
        data_version=str(data_version if data_version is not None else (current_version() or "unknown")),
        pool_date_from=cfg.pool_date_from,
        points_min=cfg.points_min,
        points_max=cfg.points_max,
        recency_days=cfg.recency_days,
        recency_as_of=as_of_date.isoformat(),
        scoring_version=cfg.scoring_version,
        pool_version=cfg.pool_version,
        code_fingerprint=code_fingerprint or _local_code_fingerprint(),
        built_at=datetime.now(timezone.utc).isoformat(),
    )

    return RecommenderSnapshot(
        meta=meta,
        squads=squads,
        squad_by_signature=squad_by_signature,
        squads_by_faction={k: tuple(v) for k, v in sorted(by_faction.items())},
        squads_by_pilot={k: tuple(v) for k, v in sorted(by_pilot.items())},
        squads_by_ship={k: tuple(v) for k, v in sorted(by_ship.items())},
        loadouts_by_pilot={k: loadouts_by_pilot[k] for k in sorted(loadouts_by_pilot)},
        pilot_configs={k: pilot_configs[k] for k in sorted(pilot_configs)},
        global_upgrade_prior=global_upgrade_prior,
        diagnostics=diagnostics,
    )


_memo_lock = threading.Lock()
_memo_key: str | None = None
_memo_snapshot: RecommenderSnapshot | None = None


def clear_snapshot_memo() -> None:
    global _memo_key, _memo_snapshot
    with _memo_lock:
        _memo_key = None
        _memo_snapshot = None


def peek_snapshot() -> RecommenderSnapshot | None:
    """Return the process-local memoized snapshot without building one."""
    with _memo_lock:
        return _memo_snapshot


def get_snapshot(
    *,
    force_refresh: bool = False,
    as_of: Any = None,
    config: RecommenderConfig | None = None,
    data_version: str | None = None,
) -> RecommenderSnapshot:
    """Return the cached snapshot for the current catalog/data version."""
    global _memo_key, _memo_snapshot
    cfg = config or get_config()
    catalog = get_catalog()
    version = data_version if data_version is not None else (current_version() or "unknown")
    key = snapshot_key(
        catalog=catalog,
        config=cfg,
        data_version=version,
        as_of=as_of,
    )
    if not force_refresh:
        with _memo_lock:
            if _memo_key == key and _memo_snapshot is not None:
                return _memo_snapshot
    snapshot = get_cached_or_compute(
        key,
        lambda: build_snapshot(
            catalog=catalog,
            config=cfg,
            as_of=as_of,
            data_version=version,
        ),
        force=force_refresh,
    )
    with _memo_lock:
        _memo_key = key
        _memo_snapshot = snapshot
    return snapshot


def warm_snapshot(
    *,
    force_refresh: bool = True,
    data_version: str | None = None,
    as_of: Any = None,
) -> RecommenderSnapshot:
    """Warm/build the snapshot explicitly (startup and auto-rewarm hooks)."""
    return get_snapshot(
        force_refresh=force_refresh,
        as_of=as_of,
        data_version=data_version,
    )
