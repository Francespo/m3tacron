# M3Tacron Recommender v1 (`m3ta-rec/v1`)

Public, CPU-only Standard XWA 50P recommender: single-ship loadouts, ready
lists, and partial-squad completion.  It reuses the server-authoritative
`backend.build` catalog/legality rules and never loads PyTorch/ONNX in the web
process.  Experimental `neural_v2` artifacts are optional precomputed JSON
bundles, live-revalidated on load.

## Architecture

```
backend/recommender/
  config.py                 env-driven settings + config fingerprint
  schemas.py                Pydantic m3ta-rec/v1 contracts
  legality.py               facade over backend.build catalog/rules/codec
  canonicalize.py           tolerant historical aliases, signatures, cached CardResolver
  snapshot.py               DB -> immutable RecommenderSnapshot + version key + memo/disk cache
  scoring.py                recency gate, Beta-Binomial EB score, evidence/badge
  diversity.py              Jaccard + MMR selection + diversity tags
  refitter.py               budget/slot/restriction refit via P(upgrade | pilot, context)
  loadouts.py               POST /loadouts engine (meta_v1 + neural merge + MMR)
  lists.py                  POST /lists engine (filters, ranking, pagination)
  completion.py             POST /complete engine (historical superset + bounded synthesis)
  neural_provider.py        env-gated cached JSON bundle loader
  export_training_corpus.py CLI exporter for DeepWing ListFormer
  service.py                router-facing orchestration/config response
  benchmark.py              synthetic production-scale fixture + timing CLI
backend/api/recommender.py  FastAPI router mounted under /api/recommender
```

### Snapshot and cache

`build_snapshot` reads `tournament`, `playerstanding`, and `list` with portable
SQLAlchemy (SQLite tests and Postgres production), aggregates qualifying
submissions per `list_id`, canonicalizes historical `list_json` tolerantly,
merges equivalent canonical squads, and stores:

- `squads`: currently 100% legal Standard 50P squads (re-priced/validated live).
- `loadouts_by_pilot`: every distinct pilot loadout config from qualifying
  submissions, with stats and a `fragment_legal` flag; illegal configs are kept
  so the refitter can rescue them.
- `pilot_configs`: per-pilot co-occurrence/postings index used by the refitter.
- `squads_by_faction/pilot/ship`, `squad_by_signature`, `global_upgrade_prior`,
  `diagnostics`.

Snapshot version key:

```
recommender_snapshot|schema=m3ta-rec-snapshot/v1|points=<points_revision>|manifest=<manifest_hash>
|data=<data_version>|pool=<hash(pool/recency/scoring settings)>|code=<local code fingerprint>
```

`get_snapshot` uses a module-level memo keyed by that key and
`backend.cache.get_cached_or_compute` for in-memory/disk persistence and
cross-worker adoption.  Request paths receive the warm snapshot and never touch
SQL or disk.  Derived per-snapshot caches (bounded dicts) hold pre-scored list
candidates, loadout candidates, refit results, context validation results,
ranked loadouts, validation results, and synthesized/historical ranking lists.

### Scoring, evidence, badge

For a candidate with raw counts `games, wins, lists, recent_games, recent_wins,
recent_lists`:

```
recent_gate = recent_games >= RECOMMENDER_RECENCY_MIN_RECENT_GAMES  # default 20
weight      = RECOMMENDER_RECENCY_WEIGHT if recent_gate else 1.0   # default 1.25
games_eff   = (games - recent_games) + weight * recent_games
wins_eff    = (wins - recent_wins) + weight * recent_wins
lists_eff   = (lists - recent_lists) + weight * recent_lists
eb_wr       = (wins_eff + alpha) / (games_eff + alpha + beta)       # alpha=beta=10
score       = eb_wr + 0.04 * log1p(lists_eff)
```

- Draws count in `games`, not in `wins`; negative counts are clamped to 0.
- `evidence` always carries raw integer counts:
  `games`, `wins`, `win_rate = round(wins/games, 3)` (0.0 when no games),
  `lists`, and `show_badge`.
- `show_badge = (games >= badge_min_games) or (lists >= badge_min_lists)`
  (defaults 30 games / 15 lists).  The UI renders the badge **only** when
  `show_badge === true`; otherwise it renders nothing (no placeholder copy).
- `lists` is the number of qualifying player-standing submissions contributing
  to the canonical squad/config (merged submissions across tournaments).

### Loadout ranking and refitter

`/loadouts` scores snapshot loadout configs, filters excludes/signatures,
optionally validates against `current_squad_xws` (with the target pilot's
occurrence removed from the context), and selects up to `count` proposals with
deterministic MMR (`RECOMMENDER_MMR_LAMBDA=0.72`) over Jaccard similarity of
upgrade-id sets.  Tags: first = `primary`; later `variant` when max Jaccard
with earlier picks exceeds `RECOMMENDER_DIVERSITY_TAG_JACCARD` (0.5), else
`alternative`.  `seed` only perturbs exact tie-breaks.

Illegal historical configs are rescued by `refit_loadout` using historical
conditional probabilities `P(upgrade | pilot, other_upgrades)` with bounded
search and deterministic removal fallback; rescued proposals set
`adapted_for_points: true` and never re-add excluded cards.  Standard Loadout
pilots return their current fixed upgrades, attach stats from matching legal
historical rows, and set `adapted_for_points: true` when a historical fixed set
drifted or carried extra upgrades.

### Legality facade

`backend/recommender/legality.py` delegates to `backend.build.rules`/`codec`
(including force capacity `max(printed Force Power, force.value)` and
`Weapon Hardpoint`/`Versatile Frame` wildcard slots).  `validate_fragment` uses
`validate_pilot_loadout` for single-pilot checks; `validate_squad` is the
authoritative full-squad check.  Canonical signatures are `sha1_` + 12 hex
chars; canonical dedupe keys use SHA-256 over canonical JSON.

## Environment settings

| Variable | Default | Purpose |
|---|---|---|
| `RECOMMENDER_POOL_DATE_FROM` | `2025-11-01` | Lower tournament date bound for snapshot pool |
| `RECOMMENDER_POINTS_MIN` / `MAX` | `46` / `50` | Declared list-points sanity gate |
| `RECOMMENDER_RECENCY_DAYS` | `90` | Recent window ending at snapshot build/as_of date |
| `RECOMMENDER_RECENCY_WEIGHT` | `1.25` | Weight applied to recent counts when gated in |
| `RECOMMENDER_RECENCY_MIN_RECENT_GAMES` | `20` | Minimum recent games to enable the weight |
| `RECOMMENDER_EB_ALPHA` / `BETA` | `10` / `10` | Beta-Binomial prior (0.50) |
| `RECOMMENDER_LISTS_LOG_WEIGHT` | `0.04` | `log1p(lists_eff)` weight |
| `RECOMMENDER_BADGE_MIN_GAMES` | `30` | `show_badge` games threshold |
| `RECOMMENDER_BADGE_MIN_LISTS` | `15` | `show_badge` lists threshold |
| `RECOMMENDER_MMR_LAMBDA` | `0.72` | MMR relevance vs redundancy weight |
| `RECOMMENDER_DIVERSITY_TAG_JACCARD` | `0.5` | Variant vs alternative threshold |
| `RECOMMENDER_COOC_ALPHA` | `5.0` | Refitter conditional probability smoothing |
| `RECOMMENDER_COMPLETE_MIN_POINTS` | `47` | Preferred completion point floor (46 fallback) |
| `RECOMMENDER_COMPLETE_MAX_CANDIDATES` | `200` | Historical completion scan bound (`*10`) |
| `RECOMMENDER_LOADOUT_COUNT_MAX` | `10` | Loadout proposal cap (schema max 10) |
| `RECOMMENDER_LISTS_LIMIT_MAX` | `50` | Lists page-size cap (schema max 50) |
| `NEURAL_RECOMMENDER_BUNDLE_PATH` | unset | Path to experimental JSON bundle |
| `RECOMMENDER_NEURAL_ENABLED` | `true` when path set | Explicit neural provider switch |

Snapshot-time pool/recency settings and scoring version are part of the
snapshot key.  Badge/score/MMR config is evaluated per request and cached by
config fingerprint, so env tuning does not require a snapshot rebuild.

## API endpoints (`m3ta-rec/v1`)

All POST endpoints return `schema_version: "m3ta-rec/v1"` and
`points_revision: "xwa-50p-<points_date>"` (e.g. `xwa-50p-2026-10-11`).  Errors
use FastAPI's standard shape `{"detail": {"code": "...", "message": "..."}}`
with 400 for bad input/faction mismatch/unknown pilot, 422 for Pydantic
validation, and 503 `snapshot_unavailable` if the snapshot cannot be built.

### `POST /api/recommender/loadouts`

Request:

```json
{
  "pilot_xws": "lukeskywalker",
  "faction": "rebelalliance",
  "current_squad_xws": null,
  "exclude_cards": [],
  "exclude_mode": "any",
  "owned_card_ids": null,
  "exclude_signatures": [],
  "count": 3,
  "seed": 0,
  "include_experimental": false,
  "source_filter": null
}
```

`current_squad_xws` accepts an XWS object or JSON string; the target pilot's
occurrence is removed and the candidate must not introduce new squad-level
errors against the remaining context.  `exclude_cards` with `exclude_mode`
`"any"` drops a candidate containing any excluded card; `"all"` drops only
when it contains all excluded cards.  `exclude_signatures` removes matching
result signatures.  `owned_card_ids` is accepted for forward compatibility but
currently ignored (no-op).

Response:

```json
{
  "schema_version": "m3ta-rec/v1",
  "points_revision": "xwa-50p-2026-10-11",
  "pilot_xws": "lukeskywalker",
  "loadout_budget": 18,
  "proposals": [
    {
      "signature": "sha1_12ab34cd56ef",
      "source": "meta_v1",
      "upgrades": {
        "force-power": ["instinctiveaim"],
        "torpedo": ["protontorpedoes"],
        "astromech": ["r2d2"]
      },
      "loadout_spent": 17,
      "adapted_for_points": false,
      "score": 0.594,
      "diversity_tag": "primary",
      "evidence": {
        "games": 118,
        "wins": 69,
        "win_rate": 0.585,
        "lists": 34,
        "show_badge": true
      },
      "neural_meta": null
    }
  ]
}
```

### `POST /api/recommender/lists`

Request:

```json
{
  "faction": "rebelalliance",
  "include_pilots": [],
  "include_ships": [],
  "include_cards": [],
  "include_mode": "all",
  "exclude_cards": [],
  "exclude_mode": "any",
  "min_points": 47,
  "max_points": 50,
  "owned_card_ids": null,
  "limit": 6,
  "offset": 0,
  "include_experimental": false,
  "source_filter": null
}
```

Filter semantics:

- `faction`: canonical XWS faction exact match; unknown non-empty faction is
  `400 invalid_faction`.
- `include_pilots` / `include_ships`: every listed pilot/ship must appear
  (AND).  Unknown ids simply match nothing.
- `include_cards`: cards (pilots or upgrades) with `include_mode: "all"`
  requires every included card (default) or `"any"` requires at least one.
- `exclude_cards`: `exclude_mode: "any"` (default) drops squads containing any
  excluded card; `"all"` drops only squads containing all of them.
- `min_points` / `max_points`: `0 <= min_points <= max_points <= 50`
  (default 47/50); only currently legal snapshot squads within range appear.
- `owned_card_ids`: accepted no-op (ignored), matching the current UI which
  never sends it.
- `limit` 1..50, `offset >= 0`; deterministic ordering is
  `(-score, -games, -lists, signature)`; `total` is the filtered count.

Response:

```json
{
  "schema_version": "m3ta-rec/v1",
  "points_revision": "xwa-50p-2026-10-11",
  "lists": [
    {
      "signature": "sha1_42ab90cd12ef",
      "faction": "rebelalliance",
      "xws": {
        "name": "",
        "faction": "rebelalliance",
        "pilots": [
          {
            "id": "lukeskywalker",
            "ship": "t65xwing",
            "upgrades": {
              "force-power": ["instinctiveaim"],
              "torpedo": ["protontorpedoes"]
            }
          },
          { "id": "wedgeantilles", "ship": "t65xwing", "upgrades": {} },
          { "id": "hansolo", "ship": "modifiedyt1300lightfreighter", "upgrades": {} }
        ],
        "obstacles": ["coreasteroid2", "coreasteroid4", "coreasteroid5"],
        "vendor": { "m3tacron": { "version": 1, "schema": "m3tacron.squad.v1", "format": "standard_xwa" } }
      },
      "points": 50,
      "source": "meta_v1",
      "evidence": {
        "games": 64,
        "wins": 37,
        "win_rate": 0.578,
        "lists": 4,
        "show_badge": true
      },
      "neural_meta": null
    }
  ],
  "total": 12,
  "limit": 6,
  "offset": 0
}
```

Only currently 100%-legal squads are served; invalid historical squads are
dropped (no refit in `/lists`).

### `POST /api/recommender/complete`

Request:

```json
{
  "partial_squad_xws": {
    "faction": "rebelalliance",
    "pilots": [
      { "id": "lukeskywalker", "ship": "t65xwing", "upgrades": { "talent": ["marksmanship"] } }
    ]
  },
  "exclude_cards": [],
  "exclude_mode": "any",
  "owned_card_ids": null,
  "max_points": 50,
  "count": 3,
  "include_experimental": false,
  "source_filter": null
}
```

Partial squads may omit obstacles (defaults filled, `added.obstacles_defaulted:
true`), may have 0..8 pilots, and may be incomplete in points/ship count.
Existing partial pilot loadouts that are illegal under current points are
refitted and mark `adapted_for_points: true`.  Excludes apply only to **added**
cards; existing partial cards are preserved/refit.  A valid partial with >8
ships or points already above `max_points` returns `200` with empty proposals.
Unknown/non-standard cards return `400 invalid_partial_squad`.

Response:

```json
{
  "schema_version": "m3ta-rec/v1",
  "points_revision": "xwa-50p-2026-10-11",
  "proposals": [
    {
      "signature": "sha1_9a8b7c6d5e4f",
      "source": "meta_v1",
      "xws": {
        "name": "",
        "faction": "rebelalliance",
        "pilots": [
          { "id": "lukeskywalker", "ship": "t65xwing", "upgrades": { "talent": ["marksmanship"] } },
          { "id": "wedgeantilles", "ship": "t65xwing", "upgrades": {} },
          { "id": "hansolo", "ship": "modifiedyt1300lightfreighter", "upgrades": {} }
        ],
        "obstacles": ["coreasteroid2", "coreasteroid4", "coreasteroid5"],
        "vendor": { "m3tacron": { "version": 1, "schema": "m3tacron.squad.v1", "format": "standard_xwa" } }
      },
      "points": 50,
      "added": {
        "pilots": [{ "id": "hansolo", "ship": "modifiedyt1300lightfreighter" }],
        "upgrades": [],
        "obstacles_defaulted": true
      },
      "adapted_for_points": false,
      "evidence": {
        "games": 21,
        "wins": 12,
        "win_rate": 0.571,
        "lists": 2,
        "show_badge": false
      },
      "neural_meta": null
    }
  ]
}
```

Historical superset matches are ranked first, preferring 47+ points
(`RECOMMENDER_COMPLETE_MIN_POINTS`) then 46+ fallback.  If fewer than `count`
are found, a bounded beam synthesis fills the remainder; synthesized squads
carry zero evidence unless their canonical signature exists exactly in the
snapshot.  Output XWS is built only for selected proposals.

### `GET /api/recommender/config`

```json
{
  "schema_version": "m3ta-rec/v1",
  "points_revision": "xwa-50p-2026-10-11",
  "badge_thresholds": { "min_games": 30, "min_lists": 15 },
  "recency": { "days": 90, "min_recent_games": 20, "weight": 1.25 },
  "diversity": { "mmr_lambda": 0.72 },
  "scoring": { "alpha": 10.0, "beta": 10.0, "lists_log_weight": 0.04, "version": "v1" },
  "pool": { "date_from": "2025-11-01", "points_min": 46, "points_max": 50, "version": "v1" },
  "neural_available": false,
  "neural_enabled": false,
  "neural_bundle_configured": false,
  "experimental_enabled": false,
  "snapshot_version": "recommender_snapshot|schema=m3ta-rec-snapshot/v1|...",
  "built_at": "2026-12-20T10:00:00+00:00",
  "totals": {
    "squads": 3376,
    "loadout_configs": 10140,
    "pilots_with_loadouts": 41,
    "points_revision": "xwa-50p-2026-10-11"
  }
}
```

## Experimental neural v2 bundle

Set `NEURAL_RECOMMENDER_BUNDLE_PATH=/data/neural_recommendations.json` (and
optionally `RECOMMENDER_NEURAL_ENABLED=1`; default enabled when the path is
set).  The provider is cached by `(path, mtime_ns, size, manifest_hash,
points_revision)` and checks `os.stat` cheaply; missing/invalid bundles log
once and behave as unavailable.  No PyTorch/ONNX import or model execution
exists in this codebase.

Expected JSON bundle (`schema_version: "m3ta.neural.bundle.v1"`, tolerant
reader; unknown fields ignored):

```json
{
  "schema_version": "m3ta.neural.bundle.v1",
  "model_version": "listformer_v1_gen10",
  "generated_at": "2026-12-19T12:00:00Z",
  "points_revision": "xwa-50p-2026-10-11",
  "manifest_hash": "optional-sha256",
  "loadouts": {
    "lukeskywalker": [
      {
        "upgrades": { "force-power": ["instinctiveaim"], "torpedo": ["protontorpedoes"] },
        "score": 0.62,
        "neural_meta": {
          "model_version": "listformer_v1_gen10",
          "predicted_wr_vs_meta": 0.58,
          "sim_wr_vs_meta": 0.60,
          "sim_games": 200,
          "novelty_score": 0.81,
          "synergy_highlights": ["focus-pass"]
        }
      }
    ]
  },
  "lists": [
    {
      "faction": "rebelalliance",
      "pilots": [{ "id": "lukeskywalker", "ship": "t65xwing", "upgrades": {} }],
      "obstacles": ["coreasteroid2", "coreasteroid4", "coreasteroid5"],
      "score": 0.57,
      "neural_meta": { "model_version": "listformer_v1_gen10" }
    }
  ],
  "completions": [
    {
      "partial_pilots": ["lukeskywalker"],
      "xws": {
        "faction": "rebelalliance",
        "pilots": [
          { "id": "lukeskywalker", "ship": "t65xwing", "upgrades": {} },
          { "id": "wedgeantilles", "ship": "t65xwing", "upgrades": {} },
          { "id": "hansolo", "ship": "modifiedyt1300lightfreighter", "upgrades": {} }
        ]
      },
      "score": 0.55,
      "neural_meta": { "model_version": "listformer_v1_gen10" }
    }
  ]
}
```

Loader behavior:

- Every loadout/list/completion is canonicalized and live-revalidated against
  the current catalog and points; illegal entries are dropped, loadout entries
  are refitted when possible (setting `adapted_for_points: true`).
- Schema/revision/manifest mismatches are logged once and kept as warnings;
  live revalidation is the safety net.
- `include_experimental: false` (default) never calls the provider.  With
  `include_experimental: true` and `source_filter` null/`"all"`, neural entries
  merge with `meta_v1`; duplicate signatures keep `meta_v1` evidence.
  `source_filter: "meta_v1"` excludes neural; `source_filter: "neural_v2"`
  returns neural only and requires `include_experimental: true` (otherwise
  `400 experimental_required`).  Neural evidence uses snapshot evidence when
  the exact signature exists, else zero evidence (`show_badge: false`).

## Training-corpus exporter CLI

Exports Standard 50P matches + canonical list rows for DeepWing ListFormer,
matching DeepWing `listbuilder/extract.py` column schemas.

```bash
python -m backend.recommender.export_training_corpus --out /path/corpus.parquet
# or into a directory:
python -m backend.recommender.export_training_corpus --out /path/outdir --format jsonl
```

Flags: `--out PATH` (required), `--format auto|parquet|jsonl` (default
`auto`), `--date-from` (default `2025-11-01`), `--points-min`/`--points-max`
(default 46/50), `--limit-matches`, `--prefix`.

- `--out /path/corpus.parquet` writes `lists.*` and `matches.*` into the parent
  directory `/path/`; a directory path writes inside that directory;
  `--prefix foo` writes `foo_lists.*` / `foo_matches.*`.
- Parquet requires the optional extra: `pip install -e '.[export]'`
  (`pyarrow>=16`).  With `--format auto` and pyarrow missing, it prints a
  stderr notice and writes schema-equivalent JSONL.  Explicit `--format
  parquet` without pyarrow exits with code 2 and writes nothing.
- Matches columns: `match_id, tournament_id, tournament_date, format, source,
  round_number, round_type, scenario, is_bye, player1_id, player2_id,
  list1_id, list2_id, player1_score, player2_score, winner_id, outcome
  (p1|p2|draw|bye), p1_win (1.0|0.0|null)`.
- Lists columns: `id, canonical_signature, faction, faction_xws_normalized,
  points, pilot_count, ship_list, list_json` where `list_json` is compact
  `{faction, points, ruleset, version, pilots:[{id,ship,points,upgrades}]}`.
- Deterministic ordering by match/list id; summary printed to stdout.

## Warmup, diagnostics, cache stats

`backend/main.py` warms the recommender snapshot inside the existing prewarm
and auto-rewarm lock (`_warm_recommender_snapshot`) after the main pages and
detail snapshots, persisting the cache afterwards.  `GET /api/cache/stats`
exposes `warm.recommender`:

```json
{
  "elapsed_s": 2.43,
  "squads": 3376,
  "loadouts": 10140,
  "configs": 41,
  "bytes": 3318784,
  "snapshot_version": "recommender_snapshot|schema=m3ta-rec-snapshot/v1|...",
  "built_at": "2026-12-20T10:00:00+00:00",
  "at": "2026-12-20T10:00:02+00:00"
}
```

On failure the entry records `error` and `at`.  Snapshot `diagnostics` include
`submissions_total`, `submissions_qualifying`, `list_rows_fetched/parsed/
dropped`, `drop_reasons`, `ready_squads_accepted/merged/
dropped_by_code`, `loadout_configs`, `pilots_with_loadouts`,
`repaired_pilot_ids`, and `elapsed_ms`.

## Tests and benchmarks

Backend suite (normal pytest excludes performance tests via
`addopts = "-m 'not performance'"`):

```bash
/tmp/opencode/m3venv/bin/python -m pytest \
  backend/tests/test_recommender_*.py backend/tests/test_build_*.py \
  backend/tests/test_warm_trigger.py backend/tests/test_cache.py -q
```

Performance suite and standalone benchmark:

```bash
/tmp/opencode/m3venv/bin/python -m pytest \
  backend/tests/test_recommender_performance.py -m performance -s -q
/tmp/opencode/m3venv/bin/python -m backend.recommender.benchmark
/tmp/opencode/m3venv/bin/python -m backend.recommender.benchmark --iterations 220 --warmup 25 --json
```

Frontend verification (run in `frontend/`): `npm run check`, `npm run build`.

### Synthetic production-scale benchmark

`backend/recommender/benchmark.py` builds an in-memory SQLite fixture without
production DB access:

- 40 Standard pilots (`p0..p39`) + `p_refit` + `p_synth`, 15 upgrades each for
  Talent/Crew/Modification plus `expensive_mod`, 3 Standard obstacles.
- 3,376 currently legal 3-ship / 48-point squads, each pilot assigned one of
  300 configs (10,140 distinct loadout configs across 41 pilots).
- 7,769 qualifying submissions (7,757 legal + 12 historical over-loadout
  refit rows) split across recent and old tournaments (recent_games 51,710 /
  total_games 77,570 in the fixture).
- Snapshot is built once with `build_snapshot`; request scenarios call the
  service functions with the warm snapshot/catalog and serialize the Pydantic
  response (`model_dump_json`), 25 warmups then 220 iterations measured with
  `time.process_time()`.  Request paths are guarded against DB access by
  monkeypatching `snapshot.engine.connect` to raise and `get_snapshot` to fail.

Latest local measurement (warm derived caches, 220 iterations):

| scenario | p50 ms | p95 ms | p99 ms | max ms |
|---|---:|---:|---:|---:|
| `loadouts_normal` | 2.217 | 2.455 | 2.802 | 2.831 |
| `loadouts_excludes_refit` | 0.118 | 0.144 | 0.164 | 0.184 |
| `loadouts_current_squad` | 2.419 | 2.659 | 2.910 | 3.077 |
| `lists_filtered` | 1.353 | 1.385 | 1.400 | 1.431 |
| `lists_pagination` | 1.076 | 1.143 | 1.195 | 1.319 |
| `complete_historical` | 0.344 | 0.380 | 0.407 | 0.464 |
| `complete_synthesized` | 0.281 | 0.414 | 0.463 | 0.505 |

Snapshot build: ~2.4-3.0 s (fixture seed ~2.3 s), pickle size 3,241 KiB,
recursive live-object approximation 19.3 MiB.  Targets asserted by the
performance test: p50 < 10 ms and p95 < 20 ms for every scenario.  Numbers are
CPU `process_time` on the local development host with warm in-process caches;
CI hardware and cold-cache first requests will differ.

## Spec checklist

Implemented and verified against the owner spec and implementation plan:

- [x] Three POST endpoints (`/loadouts`, `/lists`, `/complete`) plus optional
      `GET /config`, all under `/api/recommender`, `schema_version
      "m3ta-rec/v1"`, `points_revision "xwa-50p-<points_date>"`.
- [x] Standard XWA 50P only; current catalog legality authority reused
      (force capacity + weapon wildcard parity fixes included; frontend mirror
      too).
- [x] Snapshot pool filter (`format=xwa`, `date_from`, declared points 46..50,
      team placeholder exclusion, zero-game exclusion), tolerant historical
      canonicalization/aliases/fuzzy repair, merged canonical squads,
      ready-list strict legality filtering, loadout configs including illegal
      fragments for refit, recency split.
- [x] Empirical-Bayes scoring + recency gate + `0.04 * log1p(lists_eff)`;
      raw evidence fields and `show_badge` threshold rule; UI badge only when
      `show_badge === true` with no else branch; banned placeholder copy absent.
- [x] MMR/Jaccard loadout selection with lambda 0.72, diversity tags,
      deterministic seed/exclude_signatures regeneration.
- [x] Budget refitter with co-occurrence `P(upgrade | pilot, context)`,
      bounded search + deterministic fallback, excludes respected,
      `adapted_for_points` including Standard Loadout fixed-set drift; SL
      evidence attached from matching legal historical rows.
- [x] Ready-list filters: faction, include_pilots/include_ships AND,
      include_cards all/any, exclude_cards any/all, points bounds, pagination
      with total/limit/offset, deterministic ordering, XWS with obstacles.
- [x] Completion historical superset first (preferred 47+ then 46+ fallback)
      plus bounded beam synthesis with zero evidence unless exact snapshot
      signature; added delta; obstacles_defaulted; partial refit;
      `adapted_for_points`; excludes applied to added cards only.
- [x] Neural v2 bundle env-gated/cached JSON loader, live revalidation,
      merge gating via `include_experimental`/`source_filter`, mismatch
      warnings logged once, no PyTorch/ONNX imports; frontend defaults
      `include_experimental:false` and never sends `owned_card_ids`.
- [x] Training-corpus exporter CLI with parquet/JSONL, optional pyarrow extra,
      fail-fast exit 2 for explicit parquet without pyarrow, schema columns
      matching DeepWing `extract.py`.
- [x] Warmup hook in main prewarm/auto-rewarm with warm state (`elapsed_s`,
      counts, `bytes`, `snapshot_version`, `built_at`) exposed via
      `/api/cache/stats`; request path has no SQL/disk access.
- [x] Performance test marked `@pytest.mark.performance` (excluded by default
      pytest addopts) with 3,376 squads / 10,140 loadouts / 7,769 submissions
      fixture, 220 iterations per scenario, p50 < 10 ms / p95 < 20 ms
      assertions, no-DB guard, build/pickle/memory reporting, plus lightweight
      unmarked smoke test.
- [x] Documentation (`backend/recommender/README.md`) and local commits on
      `Francespo/recommender-v1`; nothing pushed/PRed; `build-page` untouched.

Intentional deviations / notes:

- `owned_card_ids` is accepted in all three request schemas as a forward-
  compatible no-op (ignored) and the frontend does not send it, per the
  hardening-slice decision.  The original spec's "owned only" filter is
  therefore not active server-side yet.
- `/lists` serves only currently 100%-legal squads and does not refit; the
  spec's open decision allowed this (the response schema has no
  `adapted_for_points` field).  `/loadouts` and `/complete` partial pilots use
  the refitter.
- `evidence.lists` counts qualifying player-standing submissions contributing
  to the canonical squad/config (not distinct historical list rows); badge
  thresholds are evaluated on that count.
- `points_revision` uses `xwa-50p-<points_date>` (`xwa-50p-2026-10-11`) rather
  than a month token, matching the catalog points metadata.
- Benchmark timings are warm in-process CPU timings after 25 warmups; first
  cold requests perform cache population and will be slower.
