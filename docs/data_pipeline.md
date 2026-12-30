# StratAI Data Pipeline (Phase 2)

This document describes the Phase 2 ingestion pipeline **as it actually exists**, not as
originally planned — the plan drifted in several places (observability tables arrived in
`0003` rather than with the initial schema, the canonical layer was re-keyed to
`team_number` in `0005`, and lineage was added in `0007`). Everything below was verified
against the migration files, the code, and a live run.

- [1. Scope](#1-scope)
- [2. Architecture](#2-architecture)
- [3. Data flow, end to end](#3-data-flow-end-to-end)
- [4. Schema reference](#4-schema-reference)
- [5. Incremental state](#5-incremental-state)
- [6. Data quality and lineage](#6-data-quality-and-lineage)
- [7. Local quickstart](#7-local-quickstart)
- [8. Operating the pipeline](#8-operating-the-pipeline)
- [9. Known issues and limitations](#9-known-issues-and-limitations)
- [10. Extending the pipeline](#10-extending-the-pipeline)

---

## 1. Scope

Phase 2 ingests FRC competition data from external sources into a PostgreSQL database
shaped for later metrics and ML work. It does **not** compute metrics, predictions, or
pick lists — that is Phase 3 onward. Phase 3 has since added two **empty** tables to the
same database (`scouting_observations`, `team_metrics`, via `0008`); no pipeline described
in this document reads or writes them, and they are covered only in
[§4.1](#41-phase-3-metrics-tables-schema-only). What it guarantees is that the data those phases
consume is complete, deduplicated, validated, traceable to its source, and safe to
re-sync at any time.

Sources: [The Blue Alliance](https://www.thebluealliance.com/apidocs) (events, matches,
teams) and [Statbotics](https://www.statbotics.io/) (EPA-based team-event metrics — flowing
into the canonical tables and confirmed against a live response on 2026-08-01; see
[§9.1](#91-statbotics-epa-confirmed-live-resolved-2026-08-01)).

---

## 2. Architecture

### 2.1 The four layers

```
  ┌──────────────┐   ┌──────────────┐   ┌──────────────┐   ┌──────────────┐
  │  EXTRACTION  │──▶│   LANDING    │──▶│   STAGING    │──▶│   SERVING    │
  │ source APIs  │   │ raw payloads │   │ validate +   │   │  canonical   │
  │              │   │ (immutable)  │   │  normalize   │   │   tables     │
  └──────────────┘   └──────────────┘   └──────────────┘   └──────────────┘
   TBA / Statbotics  raw_source_        Staging* models     teams, events,
   HTTP + retries    payloads (JSONB)   + quality checks    matches,
                     versioned, deduped rejects bad data    match_teams,
                                                            team_event_stats
```

Each layer has one job, and the boundaries are deliberate:

**Extraction** (`data/clients/`) talks HTTP and nothing else. Each connector validates
responses into Pydantic models and returns them *alongside the untouched response body*
(`SourceResponse`), so the layers below get typed access without anything being discarded.
Each knows its own API's shape; no connector knows about the database.

**Landing** (`data/landing/raw_writer.py`) stores raw payloads before any
interpretation, so the original data always survives a change in how we interpret it.
It deduplicates on a payload checksum: an identical payload is never stored twice, and a
changed payload lands as a new version with the previous one demoted out of
`is_current`. This is what makes incremental processing possible (see [§5](#5-incremental-state)).

**Staging** (`data/staging/`) turns source-shaped payloads into source-agnostic canonical
models, rejecting anything malformed (`validator.py`) or implausible
(`quality.py`) before it can reach the serving layer. TBA's `"frc1114"` becomes the int
`1114` here; TBA's `"qm"` becomes `"qualification"`.

**Serving** (`data/serving/repository.py`) upserts staging entities into the canonical
tables. Every write is `INSERT ... ON CONFLICT DO UPDATE` on the table's natural key, so
loading is idempotent by construction.

### 2.2 Module map

| Module | Responsibility |
|---|---|
| `data/config.py` | `Settings` — env/`.env` resolution, timeouts, retries |
| `data/clients/source_connector.py` | `SourceConnector` ABC (`source_name`, `close()`) and `SourceResponse` (raw + parsed) |
| `data/clients/http_retry.py` | Shared retry/backoff for transient HTTP failures |
| `data/clients/schemas.py` | Source-shaped response models (`EventSummary`, `Match`, `TeamInfo`, `Statbotics*`) |
| `data/clients/tba.py` | `TBAClient` — `fetch_event`, `fetch_event_list`, `fetch_event_matches`, `fetch_event_teams`, `fetch_team_info` |
| `data/clients/statbotics.py` | `StatboticsClient` — `fetch_event_match_stats`, `fetch_team_event_metrics` |
| `data/landing/raw_writer.py` | `RawPayloadWriter`, `RawPayloadRecord`, `compute_payload_checksum` |
| `data/staging/schemas.py` | Canonical staging models (`StagingTeam/Event/Match/TeamEventStats`) |
| `data/staging/validator.py` | Structural validation; `ValidationIssue`, `PayloadValidationError` |
| `data/staging/normalizer.py` | Source payload → staging model, per-source registries |
| `data/staging/quality.py` | Plausibility + referential checks, `DataQualityRecorder` |
| `data/serving/repository.py` | `CanonicalRepository` — upsert loaders, FK-safe ordering |
| `data/lineage.py` | `LineageStore` — canonical row ↔ raw payload provenance |
| `data/pipeline.py` | The four stages as independent functions |
| `data/orchestrator.py` | Run bookkeeping, watermarks, `sync_event`, its `sync_season` / `watch_event` wrappers, CLI entry point |
| `database/connection.py` | `Database` — context-managed psycopg3 connections/cursors |
| `database/migrate.py` | Applies `migrations/*.sql` in sorted order |
| `database/verify_db.py` | Asserts every expected table exists |

### 2.3 The one-directional dependency rule

`data/orchestrator.py` imports `data/pipeline.py`, never the reverse. The stages in
`pipeline.py` know nothing about `pipeline_runs`, `source_watermarks`, or where issues
and lineage get written — the orchestrator owns all durable run state. This is why every
stage can be tested in isolation with no run state in existence, and it is worth
preserving when adding stages.

---

## 3. Data flow, end to end

What one `sync_event("2024casj")` actually does, in order:

1. **Extract** — `pipeline.extract_event`
   - `GET /event/2024casj` → 1 event payload
   - `GET /event/2024casj/matches` → 93 match payloads
   - `GET /event/2024casj/teams` → 42 team payloads
   - *Roster backfill*: any team appearing on a match roster but missing from the team
     list is fetched individually via `GET /team/frc{n}`. TBA's team list and match
     schedule are separate endpoints with no guarantee they agree, and a rostered team
     with no `teams` row would fail the entire load on a foreign key.
   - For each attending team, `GET /v3/team_event/{team}/{event}` from Statbotics. A
     failure here is **non-fatal** — recorded as a warning, and the TBA data still loads.
   - Each connector returns `SourceResponse(raw, parsed)`. The pipeline lands `raw` —
     the source's untouched response body, every field included — and uses `parsed`
     only for control flow (reading a team number to look up its metrics, for
     instance). See [§9.3](#93-what-lands-is-the-untouched-response-body--resolved-2026-07-25).

2. **Land** — `pipeline.land` → `RawPayloadWriter.write_many`
   Each payload is checksummed and inserted into `raw_source_payloads`. Unchanged
   payloads insert nothing. Changed payloads insert a new row and demote the previous
   version's `is_current`.

3. **Build the quality context** — `quality.build_quality_context`
   Collects which team numbers and event keys will exist after this load (everything
   extracted now, plus anything already canonical from an earlier run), so referential
   checks can distinguish "missing" from "already present".

4. **Stage** — `pipeline.read_pending` + `pipeline.stage_batch`, per (source, object type)
   - `read_pending` selects `is_current` rows for these objects with
     `id > watermark` — i.e. only what has not already been promoted.
   - `stage_batch` validates, normalizes, and quality-screens each one. Rejections
     (structural or fatal-quality) are skipped and recorded; accepted entities get a
     `LineageEntry` pairing them with their raw payload id.

5. **Record issues** — `DataQualityRecorder.record`, **before** the load, so a run that
   subsequently fails still leaves its quality evidence behind.

6. **Load** — `pipeline.load` → `CanonicalRepository.load_all`
   Teams and events first, then matches (which reconcile `match_teams`) and
   `team_event_stats`. All upserts.

7. **Record lineage** — `LineageStore.record`, **after** the load, because a lineage row
   asserts that a canonical row exists.

8. **Advance watermarks** — the single advance point, reached only if every step above
   succeeded.

9. **Close the run** — `pipeline_runs` row marked `succeeded` with a per-stage
   `stage_counts` breakdown. On any exception: marked `failed` with the error, watermarks
   untouched, and the exception re-raised.

---

## 4. Schema reference

13 tables. Migrations are listed in [§8.6](#86-migrations).

The last two — `scouting_observations` and `team_metrics` — are **Phase 3 tables, created
empty by `0008` and not written by anything yet**. They are documented here because this
is the schema reference and the contract tests require every table in the database to
appear in it, not because the Phase 2 pipeline touches them. See
[§4.1](#41-phase-3-metrics-tables-schema-only).

#### `raw_source_payloads`

The landing layer. Immutable, append-only, versioned history of every payload ever
fetched.

- **PK** `id` (BIGSERIAL) — also the basis of all watermarks
- **Index (not unique)** `(source, source_object_type, source_object_id, payload_checksum)`
  (`0018`). `RawPayloadWriter` skips a payload identical to the object's *current* version;
  a payload that returns to an earlier version (a correction reverted) lands as a new row
- **Partial index** `(source, source_object_type, source_object_id) WHERE is_current`
- `payload_json` JSONB, `payload_checksum` (SHA-256 of the canonicalized payload),
  `is_current`, `fetch_timestamp`, `ingested_at`
- **Reserved, not populated:** `season`, `event_key`, `match_key`, `schema_version`

#### `teams`

- **PK** `team_number` (INT) — re-keyed from `team_key` TEXT in `0005`, because the
  staging layer deliberately strips source-specific key prefixes
- `name` (TBA's *nickname*, not the legal name), `city`, `state_province`, `country`,
  `rookie_year`, `last_updated`

#### `events`

- **PK** `event_key`
- `season` NOT NULL, `name`, `event_code`, `start_date`, `end_date`, `city`,
  `state_prov`, `country`, `last_updated`
- Note the column is `state_prov` here but `state_province` in `teams` and in the staging
  models; `CanonicalRepository` maps between them
- **Reserved, not populated:** `event_type`

#### `matches`

- **PK** `match_key`
- **FK** `event_key` → `events(event_key)`
- `season`, `competition_level` (canonical vocabulary: `qualification`, `eighthfinal`,
  `quarterfinal`, `semifinal`, `final`), `set_number`, `match_number`, `scheduled_time`,
  `score_red`, `score_blue`, `winning_alliance` (`red`/`blue`/`tie`/NULL)
- **A scheduled but not-yet-played match is a normal, fully-loaded row** with its
  `scheduled_time` and `score_red` / `score_blue` / `winning_alliance` all NULL.
  `score_red IS NULL` is the reliable test for "no result yet"; the two scores are
  always both NULL or both set, never one of each. TBA marks an unplayed match with a
  score of **-1** on both alliances, which the normalizer resolves to NULL — that
  sentinel never reaches this table, so nothing downstream needs to know about it.
  **Anything aggregating results must exclude these rows explicitly** — during a live
  event most of the schedule is unplayed.
- An unplayed match normally carries its real roster, but **not always**: if the roster has
  not been assigned yet, TBA publishes it as `["frc0","frc0","frc0"]` and the match loads
  with **no `match_teams` rows at all** (see
  [§9.7](#97-tbas-frc0-unassigned-roster-placeholder--resolved-2026-08-01)). An empty
  roster is a legitimate state, so anything joining `matches` to `match_teams` must not
  assume six rows per match.

#### `match_teams`

Roster junction — which teams played which match, on which alliance and station.

- **PK** `id`; **Unique** `(match_key, team_number)`
- **FKs** → `matches(match_key)`, → `teams(team_number)`
- **CHECK** `alliance_color IN ('red','blue')`
- A junction rather than array columns, so roster membership has real referential
  integrity. Reloading a match reconciles this table to the current roster, pruning
  teams no longer on it.

#### `team_event_stats`

One team's performance at one event, from Statbotics.

- **PK** `(team_number, event_key)` composite (`0005` replaced `0001`'s surrogate `id`)
- **FKs** → `teams(team_number)`, → `events(event_key)`
- `season`, `epa_total`, `epa_auto`, `epa_teleop`, `epa_endgame`, `wins`, `losses`,
  `ties`, `matches_played`
- `matches_played` is **derived** (`wins + losses + ties`) — Statbotics reports the
  breakdown but no game count — and is left NULL if any component is missing

#### `pipeline_runs`

One row per pipeline run.

- **PK** `id`; **CHECK** `status IN ('running','succeeded','failed')`
- `pipeline_name`, `source`, `scope_key` (the event key; `0006`), `started_at`,
  `finished_at`, `records_processed`, `error_message`, `stage_counts` JSONB (`0006`)
- A row stuck at `running` means the process died mid-run

#### `source_watermarks`

Durable incremental state. See [§5](#5-incremental-state).

- **PK** `id`; **Unique** `(source, object_type, scope_key)`
- `watermark_value` TEXT (holds an integer raw-payload id; TEXT so a future source could
  watermark on a timestamp or opaque cursor), `last_synced_at`, `last_updated`

#### `data_quality_issues`

Every detected quality problem, one row per detection.

- **PK** `id`; **CHECK** `severity IN ('warning','error','critical')`
- **FKs** `pipeline_run_id` → `pipeline_runs(id)` **ON DELETE CASCADE**,
  `raw_payload_id` → `raw_source_payloads(id)` **ON DELETE CASCADE** (`0007`)
- `source`, `object_type`, `object_id`, `field`, `issue_type`, `description`,
  `detected_at`
- `raw_payload_id` is **nullable and frequently NULL** — extraction-failure issues describe
  no single payload, and computed-metric issues ([§6.4](#64-quality-checks-on-computed-metrics))
  describe a row derived from many. No consumer joins through it; provenance for a canonical
  row lives in `canonical_lineage`.
- `object_type` is the discriminator between ingestion and computed issues: `match`,
  `team`, `event`, `team_event`, `extraction` — plus `team_metrics` (`0008`'s table, checked
  by `data/metrics/quality.py`)
- **Reserved, not populated:** `resolved`, `resolved_at` (no resolution workflow yet)

#### `canonical_lineage`

Audit trail from a canonical row back to the raw payload it was built from (`0007`).

- **PK** `id`; **Unique** `(entity_type, entity_key, raw_payload_id)` — makes recording
  idempotent
- **FKs** `raw_payload_id` → `raw_source_payloads(id)` **ON DELETE CASCADE**,
  `pipeline_run_id` → `pipeline_runs(id)` **ON DELETE SET NULL** (provenance stays true
  even if the run record is purged)
- `entity_type` uses the same vocabulary as `raw_source_payloads.source_object_type`:
  `event`, `team`, `match`, `team_event`
- `entity_key` is the canonical natural key as text: `team_number`, `event_key`,
  `match_key`, or `"{team_number}_{event_key}"`
- `match_teams` has no entity type of its own — its rows are traced through their parent
  match

#### `migrations_applied`

Created by `database/migrate.py` (not by a migration file). **PK** `migration_file`,
plus `applied_at`.

### 4.1 Phase 3 metrics tables

Created by `0008_metrics_schema.sql`. **`team_metrics` is no longer empty as of Phase 3
Milestone 10** (see below) — `data/metrics/compute.py`'s `compute_event_team_metrics` is
its real writer. `scouting_observations` is no longer empty as of Phase 3 Milestone 7: the human
scouting submission path (`data/metrics/submission.py`) is a real, tested writer, landing a
submission via `RawPayloadWriter` (source `"human_scout"`) and loading it into this table
via `CanonicalRepository.load_scouting_observation` once `data.pipeline.stage_batch`
validates and normalizes it (Milestones 5-6's `data/metrics/validator.py`/`normalizer.py`).
See §4.2 for the anti-abuse gate this path sits behind.

**Milestone 9 is ScoutRadioz CSV import** (`data/clients/scoutradioz.py` +
`data/metrics/scoutradioz.py`), not an HTTP connector: ScoutRadioz
(github.com/FIRSTTeam102/scoutradioz) has no public API — confirmed by reading its
real GitHub repo, wiki, and TypeScript route source directly, not assumed. Every
data-bearing route, including its own CSV export (`/exportdata`), sits behind an
authenticated per-team login, unlike TBA/Statbotics's open APIs. A team exports its
own match-scouting data as a CSV and hands it to StratAI, which imports it directly.

The split mirrors the existing client/metrics boundary exactly:
`data.clients.scoutradioz.ScoutRadiozCsvImporter` (a `SourceConnector`, exactly like
`TBAClient`/`StatboticsClient` — `close()` is a no-op, since a CSV file holds no
connection) reads the file and yields `SourceResponse[ScoutRadiozMatchScoutingRow]`
per row; `data.metrics.scoutradioz.import_scoutradioz_csv` does the actual
land → stage → load orchestration, reusing `RawPayloadWriter`,
`PipelineRunRecorder`/`WatermarkStore`, `data.pipeline.read_pending`/`stage_batch`,
and `CanonicalRepository.load_scouting_observation` — the identical machinery
`data/metrics/submission.py`'s human-scout path already established, including two
of its own helpers (`scouting_source_object_id`, `check_scouting_observation_references`)
promoted from leading-underscore names specifically so this milestone could reuse
rather than duplicate them.

Column mapping is runtime configuration, not code: `ScoutRadiozFieldMapping` names
which raw CSV column (if any) represents defense/feeding quality, on what native
scale, and which columns fold into `notes` — nothing in `data.metrics.scoutradioz`
names a specific FRC game's field. Ratings are linearly rescaled onto this
codebase's canonical `[MIN_RATING, MAX_RATING]` (0–5); the reference 2026 export's
own `qDefenseQuality` column is a 0–10 scale, confirmed by direct inspection of a
real captured export (`tests/fixtures/scoutradioz_matchscouting_2026mrcmp.csv`), not
assumed. The untouched raw CSV row is embedded under `_raw_csv_row` inside the very
payload that lands in `raw_source_payloads` — the same "land the untouched body,
never a projection" principle this page already establishes for TBA/Statbotics,
applied the one way it can be here (see `data/metrics/scoutradioz.py`'s module
docstring for why the raw row is embedded rather than landed bare). A real bug in an
earlier draft — landing only the mapped canonical fields, silently losing every
game-specific column at the landing layer too — was found and fixed during this
milestone's own Phase F bug hunt, confirmed with a real-database regression test.

`load_scouting_observation`/`aggregate_defense_feeding` needed no changes at all to
support a second source: both were already source-agnostic since Milestone 7/8, and
`0008_metrics_schema.sql`'s own comment already anticipated it ("one scout's (or
ScoutRadioz's) direct assessment"). ScoutRadioz and human-form observations coexist
in `scouting_observations`, distinguishable by `source`, and aggregate together into
one pooled score — verified with a real import running alongside a real
`submit_human_scout_observation` call for the same match and team
(`tests/test_scoutradioz_import.py`).

**Milestone 10 is the metrics computation pipeline** (`data/metrics/compute.py`):
`compute_team_metrics(database, team_number, event_key)` composes Milestone 4's match
history, Milestone 3's pure statistics, and Milestone 8's defense/feeding aggregation
into one `TeamMetrics` object — the literal answer to Phase 3's Definition of Done.
`compute_event_team_metrics(event_key, ...)` computes and upserts it for every team
rostered at an event (found via `match_teams`, not the optional Statbotics-only
`team_event_stats`) and records its own `pipeline_runs` row
(`pipeline_name="metrics_compute"`), wired as a follow-on stage right after a
single-event `sync_event` in `data.orchestrator.main` — deliberately not wired into
`sync_season`/`watch_event` in this milestone (a full-season backfill recomputing
every historical event, or `watch_event`'s own separately-tested live-poll state
machine, are each a materially larger, separate integration decision).

**No incremental watermark — always fully recomputes on trigger**, a deliberate
design decision the milestone explicitly called for: a `TeamMetrics` row's inputs span
two entity types (`matches`, `scouting_observations`) across three sources (`tba`,
`human_scout`, `scoutradioz`), each already independently watermarked for its own
purpose — reconstructing "has anything this depends on changed" would mean comparing
against the max of several existing watermarks, real complexity for a marginal
benefit, since recomputing is cheap (a handful of indexed reads plus pure-Python
math, nothing like TBA's network calls or the landing layer's checksum work). This is
also the most literal way to satisfy `PROJECT_VISION.md`'s "calculated metrics should
be reproducible from stored source data" — there is no partial, possibly-stale
incremental state to reason about, ever.

**Lineage** is extended for `team_metrics`: every match a team is rostered into (all of
`matches_scheduled`, not only played ones — an unplayed-but-scheduled match still feeds
`matches_scheduled` and therefore `reliability_score`) is traced to its current
`canonical_lineage` entry, and every contributing `scouting_observations` row is traced
via its own `raw_payload_id` column directly (no second lookup needed). A match or
observation with no traceable raw payload is skipped, not an error — lineage here is
best-effort audit information, not a correctness gate on the computation. A per-event
cache avoids re-querying the same match's lineage once per rostered team (found and
fixed during this milestone's own Phase F review, before it shipped).

**Stale rows are cleaned up on every recompute** (`_delete_orphaned_team_metrics`,
added during a full Phase 3 audit, 2026-08-05): a team a schedule correction removes
from every match at an event would otherwise keep its `team_metrics` row (and lineage)
forever, showing stale statistics for a team no longer relevant to the event. Safe
specifically because `team_metrics` is a current-state snapshot, not an append-only
history — `PROJECT_VISION.md`'s "historical data must never be overwritten" governs
`raw_source_payloads`, which this never touches.

Phase 3 Milestone 3 (`data/metrics/statistics.py`) implements the pure statistical
functions — `average_score`, `score_stddev`, `consistency_rating`, `classify_match_days`,
`reliability_score` — over an already-extracted list of scores, and Phase 3 Milestone 4
(`data/metrics/history.py`) supplies that list for real: `get_team_match_history` reads
`matches`/`match_teams` and returns one team's own scores at one event, plus
`matches_scheduled`/`matches_used`. Phase 3 Milestone 8 (`data/metrics/aggregation.py`)
implements the defense/feeding side the same way: `aggregate_defense_feeding` takes an
already-fetched `list[ScoutingObservation]` for one team at one event and returns a
`DefenseFeedingProfile` (median score, population-stddev-based agreement, a
2-observation minimum before anything is reported). M3/M4/M8 themselves stay pure
functions and a read path, with no writer of their own — Milestone 10
(`data/metrics/compute.py`, described above) is what composes them into a
`TeamMetrics` and writes `team_metrics` for real. Both tables were
created ahead of any of this logic so the storage shape was fixed first, for the same
reason Milestone 1 fixed the model shape before any of it was written.

Every column in both tables is a field of a model in `data/metrics/schemas.py`, under its
own name, with two marked exceptions. The `CHECK` constraints are transcriptions of that
module's pydantic `model_validator`s rather than new policy, so a row those models would
refuse to construct cannot be stored either.

#### `scouting_observations`

One scout's (or ScoutRadioz's) direct assessment of one team in one match —
`ScoutingObservation`, one row per model instance. **This is the source of truth for
defense and feeding**; there is deliberately no path anywhere from match scores to a
defense or feeding number.

- **PK** `id` (BIGSERIAL — *not* a model field; a surrogate key, since the natural key is
  the composite below, as with `match_teams` and `canonical_lineage`)
- **Unique** `(match_key, team_number, scout_identifier, source)` — one scout rates one
  team in one match once per source; a resubmission updates that row rather than adding a
  second opinion
- **FKs** → `matches(match_key)`, → `teams(team_number)`, → `events(event_key)`, all with
  **no ON DELETE action** (matching `match_teams`/`team_event_stats`)
- **FK** `raw_payload_id` → `raw_source_payloads(id)` **ON DELETE SET NULL** — *not* a
  model field; lineage back to the payload an observation arrived in. Nullable, because an
  observation submitted directly to StratAI never passes through the landing layer
- `defense_rating`, `feeding_rating` (INT `0`–`5`, either may be NULL but **not both** —
  `CHECK`), `notes`, `submitted_at`
- **`0` is a real rating** ("confirmed no defense/feeding observed"), never a
  missing-data sentinel
- `event_key` is **denormalized** from `match_key` (derivable via `matches.event_key`)
  because "every observation for this event" is the expected dominant access pattern.
  Agreement between the two is deliberately **not** enforced here — that is a
  raw-payload validation concern for a later milestone
- `scout_identifier` is **free text, not a foreign key**. There is no scouting
  user-identity system in Phase 3; nothing prevents spoofing or duplicate scout names.
  A documented MVP limitation
- The `0`–`5` bounds are hardcoded in SQL (it cannot import `MIN_RATING`/`MAX_RATING`), so
  changing the rating scale requires a migration

**Why `SET NULL` and not `CASCADE` on `raw_payload_id`:** `0007` sets two precedents — a
purely subordinate audit row cascades (`canonical_lineage.raw_payload_id`), while a
provenance pointer hanging off a row that must outlive it is set null
(`canonical_lineage.pipeline_run_id`). Observations are the second case, and are the only
irreplaceable data in the system: every other table is re-fetchable from TBA or Statbotics,
but a human's rating of a match played three weeks ago is not. Purging a raw payload —
which integration teardown does — must never take scouting data with it. Losing the
provenance pointer is recoverable; losing the observation is not.

#### `team_metrics`

The complete served metrics object for one team at one event — `TeamMetrics`, the literal
answer to Phase 3's Definition of Done.

- **PK** `(team_number, event_key)` composite — the same keying as `team_event_stats`
- **FKs** → `teams(team_number)`, → `events(event_key)`, no ON DELETE action
- **Index** on `event_key`. There is deliberately **no** `team_number` index: the PK
  already covers it on its leading column, exactly as `0005` records for `team_event_stats`
- `season`, `computed_at`
- From `ScoringProfile`: `matches_scheduled`, `matches_used` (both NOT NULL), plus nullable
  `average_score`, `score_stddev`, `consistency_rating`, `reliability_score`,
  `good_day_count`, `average_day_count`, `bad_day_count`
- From `DefenseFeedingProfile`: `defense_score`, `defense_observation_count`,
  `defense_agreement`, `defense_insufficient_data`, the same four for feeding
  (`feeding_score`, `feeding_observation_count`, `feeding_agreement`,
  `feeding_insufficient_data`), and `contributing_sources` TEXT[]

**`TeamMetrics` composes two sub-models; the table flattens them.** The nesting is
fixed-arity — exactly one `ScoringProfile` and one `DefenseFeedingProfile`, never optional,
never a list — and the two share no field names, so every column keeps its model name
unprefixed and reassembly is mechanical. JSONB would have made the column types and the
constraints below unenforceable; separate tables would have turned one upsert into two
writes for no gain. **The served object stays composed; only its storage is flat** — the
same split `StagingMatch` already makes when it flattens TBA's alliance nesting into
`score_red`/`score_blue`.

**A current-state snapshot, upserted in place** — not an append-only history, consistent
with `team_event_stats`. Recomputing during a live event overwrites the previous value.
"What did we know as of match 5" is answered by replaying the pipeline against a historical
cut of the already-versioned `raw_source_payloads`, not by storing every intermediate
snapshot.

**Naming:** the Phase 3 roadmap calls for a `last_computed_at` column; the model's field is
`computed_at`, and that is the name used. Since the row is upserted in place, the timestamp
of the computation that produced it *is* the last-computed time — the two names describe
the same column, and the model's spelling keeps every column traceable to a model field.

**How "no data" is represented**, mirroring the models exactly — the two tracks use
different mechanisms and the schema does not unify them:

- **`ScoringProfile` has no flag.** `matches_used` *is* the signal, and NULL always means
  "not computed" for a reason it determines: `0` means there is no data at all (every value
  column NULL); `1` means variance is undefined for one sample (`average_score` may be set,
  but `score_stddev`, `consistency_rating`, `reliability_score` and the day counts are
  NULL). `CHECK`s enforce both, plus `matches_used <= matches_scheduled` and the day counts
  being all-set-or-all-NULL and summing to `matches_used`
- **`DefenseFeedingProfile` has explicit flags.** `defense_score` is non-NULL **if and only
  if** `defense_insufficient_data` is false, and zero observations force the flag (same for
  feeding). This is load-bearing for *"defense/feeding scores = directly measured, NOT
  inferred"*: a confident-looking score built on no observations is not merely rejected by
  the model, it is **unstorable**
- `contributing_sources` is empty if and only if both tracks are insufficient — if either
  produced a real score, at least one source must be named as having produced it

`average_score` and `score_stddev` are bounded below by `0` but deliberately **not above**:
a future game could score higher than anything seen so far, and a hard ceiling would
eventually reject real data — the reasoning that rejected an invented EPA tolerance in
Milestone 9. The float columns are `DOUBLE PRECISION` rather than `team_event_stats`'
`NUMERIC`, because the models declare them as `float` and psycopg3 returns `NUMERIC` as
`Decimal`; nothing recomputes from `team_event_stats` yet, but this table is read back and
reassembled into a model on every access.

### 4.2 Phase 3 scouting submission table

Created by `0009_scouting_access_codes.sql`, as part of Milestone 7's human scouting
submission path (`data/metrics/submission.py`).

#### `scouting_access_codes`

A lightweight, no-full-auth anti-abuse gate — not an identity system. There is still no
scouting-user-identity system in Phase 3 (`scouting_observations.scout_identifier` remains
free text); this only deters casual or accidental cross-event submission noise.

- **PK** `event_key`, **FK** → `events(event_key)`, no ON DELETE action
- `access_code` (`TEXT`, `CHECK (length(access_code) > 0)`), `created_at`

**A row's absence, not its presence, is the default-open state:** an event with no row here
accepts submissions without a code. Phase 3 has no admin surface yet to let a coordinator
set one, so requiring a code unconditionally would make every event unsubmittable out of
the box. An event only becomes gated once a coordinator (via direct SQL, today — no
tooling exists yet) inserts a row for it; submissions to that event must then supply the
exact matching `access_code` or are rejected with `ScoutingAccessDeniedError`, before
anything is landed.

A dedicated table, not a column on `events`: `events` is a Phase 2 canonical table sourced
from TBA, and this is a Phase-3-only, scouting-specific concern — the same reasoning that
already kept `scouting_observations`/`team_metrics` as their own tables referencing
`events`/`teams` by FK rather than columns bolted onto them.

### 4.3 Phase 5 human-input tables

Created by `0010_phase5_human_inputs.sql`. These hold what people upload, enter, code and review through the web
app (`data/human_inputs.py`, `api/routes/human_inputs.py`, `frontend/`), for P5-M8, P5-M9 and DM1.

- **Append-only in content.** An edit inserts a new version; only status and review metadata move forward.
- **Nothing is computed or inferred.** Every row records who acted and when.
- **A manual upload validates nothing.** A structured spec becomes authoritative only when a named reviewer
  approves it.

#### `game_manuals`

The provenance of an uploaded official game manual. The original PDF is kept write-once on disk under
`Settings.artifact_store_dir`, named by its sha256.

- **PK** `id`.
- **Columns:** `season`, `game_name`, `filename`, `media_type` (`application/pdf` only), `byte_size`,
  `content_sha256`, `storage_path`, `uploaded_by`, `uploaded_at`.
- **`UNIQUE (season, content_sha256)`:** the same bytes for a season are the same manual (idempotent). Different
  bytes are a new version; nothing is replaced.

#### `game_spec_versions`

Structured game specifications (`data.game_spec.GameSpec`), entered by a person.

- **PK** `id`; `UNIQUE (season, version)`.
- **Columns:**
  - `spec_json`, `complete`, `validation_errors`, `spec_sha256`;
  - `manual_id` → `game_manuals`, `based_on_id` → itself;
  - `status` ∈ {draft, awaiting_review, approved, superseded};
  - `created_by` / `created_at`;
  - `entry_started_at` (the season's first draft time, which is DM1's clock);
  - `submitted_at`, `reviewed_by`, `reviewed_at`, `review_note`.
- **Constraints:**
  - a partial unique index allows one `approved` version per season;
  - a CHECK requires approved and superseded versions to be complete and reviewed.

#### `capability_profiles`

P5-M9 team capability profiles (`ml.gameanalysis.capability.CapabilityIntake`). Each submission is landed raw-first
in `raw_source_payloads` (source `capability_intake`).

- **PK** `id`; `UNIQUE (profile_key, version)`.
- **Columns:** `payload`, `raw_payload_id` → `raw_source_payloads` (ON DELETE SET NULL), `based_on_id`, `status` ∈
  {active, archived, superseded}, `created_by`, `created_at`.

#### `human_review_artifacts`

DM1's human review artifacts:
- the codebook;
- independent codings;
- the consensus-meeting coding;
- the action-type → function map;
- the feasibility rubric;
- the mentor review.

- **PK** `id`; `UNIQUE (kind, season, author, version)`.
- **Columns:** `kind`, `season`, `author`, `version`, `payload`, `payload_sha256`, `status` ∈ {submitted, established,
  superseded}, `created_at`, `established_by`, `established_at`, `note`.
- **CHECK:** `established` requires `established_by`. Establishing is always a named person's act.

### 4.4 Phase 6 season rulesets

Created by `0011_phase6_season_rulesets.sql` for P6-M1 (`data/rulesets.py`, `scripts/phase6_rulesets.py`).

#### `season_rulesets`

A season's alliance-selection and playoff ruleset, entered by a person from the official game manual (every
rule cited to its section) and made authoritative only by a different, named reviewer's approval.

- **PK** `id`; `UNIQUE (season, version)`.
- **Columns:** `ruleset_json`, `ruleset_sha256`, `status` ∈ {draft, awaiting_review, approved, superseded},
  `created_by`, `created_at`, `submitted_at`, `reviewed_by`, `reviewed_at`, `review_note`.
- **Append-only in content.** An edit is a new version; only status and review metadata move forward.
- **Constraints:** a partial unique index allows one `approved` version per season; a CHECK requires approved
  and superseded versions to have a reviewer.

### 4.5 Team accounts (Team 11)

Created by `0012_team_workspaces.sql` and reshaped by `0015_single_team_auth.sql` for the single-team model
(`workspaces/`, `api/routes/auth.py`, `api/routes/workspace.py`, `api/routes/team_scouting.py`). The semantic reference
is `docs/team_workspaces.md`. These tables hold team-private data and credentials only. They are never read by the
data pipeline, never touch the public data tables, and change no D18 fingerprint. Every secret (session token, reset
code) is stored only as a hash.

#### `workspaces`

The team's private area: exactly one row, team 11 (MORT), created verified by 0015. Named `workspaces` because
`teams` is the canonical FRC team list.

- **PK** `id`. **Columns:** `team_number`, `team_name`, `verification_status` ∈ {pending_verification, verified,
  rejected}, `verification_note`, `verified_at`, `verified_by`, `settings` (JSON object), `created_at`, `updated_at`.
- **Constraints:** `workspaces_single_team`, a unique index on a constant, allows at most one row; a CHECK requires a
  verified workspace to name its verifier.

#### `users`

One person's account.

- **PK** `id`; `UNIQUE (email)` (stored lower-cased). **Columns:** `email`, `full_name`, `auth_provider` ∈ {stratai,
  supabase}, `auth_subject`, `password_hash`, `status` ∈ {active, disabled}, `created_at`, `password_changed_at`.

#### `team_memberships`

A person's role in one workspace.

- **PK** `id`; `UNIQUE (workspace_id, user_id)`. **Columns:** `role` ∈ {admin, base} (0015), `status` ∈
  {active, suspended, removed}, `display_name`, `invited_by_user_id`, `created_at`, `updated_at`, `last_login_at`.
- **Trigger** `trg_keep_an_active_admin`: a workspace that has an active administrator keeps at least one.

#### `auth_sessions`

A server-side session, bound to one membership.

- **PK** `id`; `UNIQUE (token_hash)`. **Columns:** `membership_id`, `created_at`, `last_seen_at`, `expires_at`,
  `revoked_at`.

#### `password_reset_codes`

An emailed 6-digit password reset code (0015). It works once, until `expires_at` (15 minutes), and while
`failed_attempts` is below 5.

- **PK** `id`. **Columns:** `user_id`, `code_salt`, `code_hash` (SHA-256 of the salt and the code), `expires_at`,
  `failed_attempts`, `used_at`, `created_at`. A partial index covers the live codes per user.

#### `auth_attempts`

Credential attempts, for rate limiting; the subject is stored only as a hash.

- **PK** `id`. **Columns:** `scope`, `subject_hash`, `succeeded`, `attempted_at`. Rows older than two days are
  pruned.

#### `activity_logs`

The team's activity log: who did what to whom, and when. Append-only.

- **PK** `id`. **Columns:** `workspace_id`, `actor_user_id`, `actor_label`, `action`, `target_user_id`,
  `target_label`, `details` (JSON object), `created_at`.

#### `scouting_assignments`

A member assigned to scout one team in one match.

- **PK** `id`; `UNIQUE (workspace_id, id)`. **Columns:** `event_key`, `match_key`, `team_number`,
  `assigned_user_id`, `status` ∈ {assigned, completed, cancelled}, `created_by_user_id`, `created_at`.
- **FKs:** the canonical event, match and team; `(workspace_id, assigned_user_id)` → a membership of the same
  workspace.

#### `workspace_scouting_reports`

A team's own scouting report, private to its workspace. It uses the same rating scale and match/event rules as
`scouting_observations`, and never feeds the shared `team_metrics`.

- **PK** `id`. **Columns:** `user_id`, `event_key`, `match_key`, `team_number`, `defense_rating`, `feeding_rating`,
  `notes`, `assignment_id`, `submitted_at`; since 0019 `answers` (JSON array of `{id, label, type, value}`: the team's
  own questions) and `client_id` (the id the scout's phone gave the report; unique per scout, so a resend is stored
  once).
- **FKs:** the canonical event, match and team; `(workspace_id, user_id)` → a membership, and
  `(workspace_id, assignment_id)` → an assignment, both of the same workspace.
- **CHECKs:** ratings 0–5, at least one rating or answer, and the match belongs to the event.

#### `scouting_form_versions` (migration 0019)

The team's own questions for its match and pit forms (`workspaces/scouting_forms.py`). Each save is a new row and none is
updated, because a phone that was offline sends answers to the version it had.

- **PK** `id`; `UNIQUE (workspace_id, id)`. **Columns:** `workspace_id`, `kind` ∈ {match, pit}, `questions` (JSON
  array), `created_by_user_id`, `created_at`.

#### `workspace_pit_reports` (migration 0019)

What a team saw and was told in another team's pit, private to its workspace. Needs no match.

- **PK** `id`. **Columns:** `workspace_id`, `user_id`, `event_key`, `team_number`, `answers`, `notes`, `client_id`,
  `submitted_at`. A report has an answer or a note.

#### `workspace_pit_photos` (migration 0019)

Photos of robots, private to the workspace, kept here because the host's disk is wiped on restart. The application allows
6 per robot and event, and 150 MB in all.

- **PK** `id`. **Columns:** `workspace_id`, `user_id`, `event_key`, `team_number`, `media_type` ∈ {image/jpeg, image/png,
  image/webp}, `content` (at most 700,000 bytes), `client_id`, `taken_at`.

#### `match_video_stats` (migration 0019)

What frcscout.app ("FRC Vision Scout", a community project) measured from match video: averages per match for one team,
at one event or over the season. Loaded by an administrator, on the System status page (`POST /workspace/match-video/load`) or with
`python -m scripts.import_match_video` (`data/match_video.py`). The
downloaded file is stored untouched in `raw_source_payloads` first (source `frcscout`), and its rows then replace that
season's rows in one transaction. **Shown only as a credited section on team pages; no rating, prediction or strategy
reads it** (`tests/test_match_video.py` checks that). Served by
`GET /teams/{team_number}/events/{event_key}/match-video`. The file also lists the matches the source has a
replay page for: `GET /workspace/match-replays?event_key=` serves them, and matches link to those pages.

- **PK** `(scope, season, team_number)`; `scope` is an event key, or `season` for the whole-season line. **FK**
  `raw_payload_id` → the stored file. No FK to `events` or `teams`: the source may cover events StratAI has not loaded.
- **Columns:** `matches`; `seen_share` (share of the match a camera saw the robot; the rest is estimated);
  `doubtful_matches` (the team number may be wrong); `defending_seconds` (within 5 ft of an opponent in the opponents'
  zone), `defended_seconds` (an opponent within 5 ft in its own zone); `own_zone_share`, `middle_share` (bumps
  included), `opponent_zone_share`; `distance_m`; `top_speed_m_s` (the speed it stays under for 95% of a match);
  `measured_at` (when the source produced the file).

#### `draft_records` (migration 0013, Phase 11)

A team's live alliance-selection record for one event (`docs/phase11.md`). Its state is the replay of its
`draft_actions`; none is stored.

- **PK** `id`; `UNIQUE (workspace_id, event_key)`, `UNIQUE (workspace_id, record_uid)`, `UNIQUE (workspace_id, id)`.
  **Columns:** `workspace_id`, `record_uid` (a client-created UUID), `event_key`, `created_by_user_id`, `created_at`.
- **FKs:** the canonical event; `(workspace_id, created_by_user_id)` → a membership of the same workspace, checked at
  commit (0014).

#### `draft_actions` (migration 0013, Phase 11)

The record's append-only log: one row per entry, never updated (a trigger refuses UPDATE) and never deleted by the
application.

- **PK** `(workspace_id, action_id)`; `UNIQUE (record_id, seq)`. **Columns:** `record_id`, `action_id` (a
  client-created UUID), `seq`, `action_type` ∈ {configure, captain, pick, decline, backup, undo, correct, close,
  reopen}, `payload` (JSON object), `override_reason`, `author_user_id`, `author_label`, `recorded_at`,
  `client_recorded_at`, `source` ∈ {manual, imported}, `mode` ∈ {online, local}.
- **FKs:** `(workspace_id, record_id)` → a record of the same workspace (cascade); `(workspace_id, author_user_id)`
  → a membership of the same workspace, checked at commit (0014), so a workspace's deletion cascades through its log
  while an author cannot be deleted on their own.

#### `stored_artifacts` (migration 0017, game manual system)

The durable copy of the game manual system's files for a host whose disk is wiped on restart (Render's free plan):
uploaded PDFs, processing ledgers, structures, OCR records, GameSpec verification reports and ruleset approval records
(`data/durable_store.py`). Used only with `ARTIFACT_PERSISTENCE=database`; locally the files stay on disk.

- **PK** `relpath` (`<root>/<path under it>`: `artifacts/...` or `approval_records/...`; no `..`). **Columns:** `kind` ∈
  {write_once, append_log, replaceable}, `content` (bytea), `sha256`, `byte_size` (= the content's length),
  `created_at`, `updated_at`.
- **Triggers:** a write-once row is never changed or deleted; an append-log row only grows (its new content starts
  with the old); only a replaceable row (an incomplete OCR record) may be replaced or deleted; no row changes kind.
- Every file restored from it is checked against its sha256. `ARTIFACT_DB_MAX_BYTES` caps the total (Neon's free plan
  has 0.5 GB).

---

## 5. Incremental state

**A watermark is the highest `raw_source_payloads.id` already promoted into the canonical
tables**, stored per `(source, object_type, event)`.

This works because the landing layer already deduplicates. Re-syncing an unchanged event
lands zero new rows, so `read_pending`'s `id > watermark` returns nothing and the staging
and serving stages are genuine **no-ops** — not deduplicated writes, but no work at all.
When something does change, only the changed object lands a new (higher) id and only that
object is reprocessed.

Three properties worth understanding before changing any of this:

**Watermarks advance at exactly one point** — after the serving stage succeeds. A failure
anywhere leaves every watermark where it was, so the next run reprocesses that ground.
That is safe because every canonical write is an upsert: repeating a partially-completed
run converges instead of duplicating.

**Advance is contiguous-prefix, not maximum.** If payload ids 21, 22, 23 are pending and
22 is rejected, the watermark advances to **21**, not 23 — even though 23 was loaded.
A rejected payload is therefore retried on every subsequent run rather than being
skipped permanently, and it disappears from the pending set automatically if the source
later corrects it (the correction lands as the new `is_current` row). The cost is that a
permanently-bad payload is re-read and re-reported every run; that is deliberate, and it
is what keeps `data_quality_issues` able to answer "how long has this been broken".

**Watermarks never move backwards.** `WatermarkStore.advance` uses `GREATEST`, so a
replayed or out-of-order run cannot rewind progress.

Watermarks are scoped per event, including for teams: a team attending two events is
tracked independently under each, so one event's run can never advance another's. The
cost is one idempotent re-upsert of that team per event.

---

## 6. Data quality and lineage

### 6.1 Two layers of rejection, one mechanism

`data/staging/validator.py` rejects **malformed** payloads (missing required fields, wrong
types, a team on both alliances). `data/staging/quality.py` judges payloads that are
well-formed but **not believable** or that reference things which will not exist.

Both flow through the same path in `pipeline.stage_batch`: skipped, recorded in
`data_quality_issues`, watermark held short of them, retried next run. There is
deliberately only one rejection mechanism.

### 6.2 Severity is policy

| Severity | Effect | Checks |
|---|---|---|
| `error` / `critical` | **Record rejected — never reaches the canonical tables** | structural validation failure; negative alliance score; negative wins/losses/ties; `matches_played` contradicting `wins+losses+ties`; event ending before it starts; `team_number <= 0`; roster or stats referencing a team/event that will not exist |
| `warning` | Recorded, record still loads | season outside 1992–next year; `team_number` above 100 000; alliance size ≠ 3 (when non-empty); a declared winner who was strictly outscored; alliance score above 1 000; TBA's unplayed sentinel on only *one* alliance; `scheduled_time` more than 730 days out or before 1992; implausible `rookie_year`; `epa_total` below −50; extraction failures; **every computed-metric check** ([§6.4](#64-quality-checks-on-computed-metrics)) |

"Negative alliance score" above means a score that is genuinely impossible. It does **not**
mean TBA's `-1` unplayed-match sentinel, which the normalizer resolves to NULL before the
quality layer ever sees it (see [§4](#4-schema-reference), `matches`). An unplayed match is
**valid and is not flagged at all** — it must not be, since during a live event most of the
schedule is unplayed. Resolving the sentinel upstream is what lets this rejection stay
fatal: relaxing it instead would have loaded every unplayed match as a **fabricated tie**,
because the two `-1`s compare equal.

Everything judgemental is a warning **on purpose**. FRC scoring rules change every
season, so a plausibility ceiling that looks generous today will eventually be exceeded
by a real match — and silently dropping that match would corrupt an event's record while
the run still reported success. A rule that discards real data is worse than no rule.

Two checks that were considered and deliberately **not** implemented:
`epa_total` vs. `epa_auto + epa_teleop + epa_endgame` (Statbotics does not document those
as summing exactly, so any tolerance would be invented statistics), and flagging a
declared winner of a *tied* match (playoff tiebreakers legitimately do this).

### 6.3 Tracing a canonical row to its source

```python
from data.config import Settings
from data.lineage import LineageStore
from database.connection import Database, DatabaseConfig

store = LineageStore(Database(DatabaseConfig(Settings().database_url)))

raw_id, payload = store.trace_to_payload("match", "2024casj_qm1")
# -> (1378, {'key': '2024casj_qm1', 'alliances': {'red': {'teams': ['frc841', ...]}}, ...})

store.trace("match", "2024casj_qm1")   # every payload version, oldest first
store.latest("team", "841")            # LineageRecord(entity_type='team', entity_key='841',
                                       #   raw_payload_id=1367, source='tba', pipeline_run_id=108)
```

### 6.4 Quality checks on computed metrics

Phase 3 Milestone 11. Everything above judges an **ingested** record. A `team_metrics` row
is **computed** by `data/metrics/compute.py` from rows that already passed those checks, so
it is judged on a third axis: **confidence**. The checks live in `data/metrics/quality.py`
(`check_team_metrics`) rather than in `data/staging/quality.py`, because they must import
`data/metrics/schemas.py` and `data.staging` must not depend on `data.metrics`; the
thresholds they use live with every other plausibility bound in `data/staging/quality.py`.

Same mechanism, no second system: the same `QualityIssue`, the same severity constants, the
same `DataQualityRecorder`, the same `data_quality_issues` table. `compute_event_team_metrics`
checks each metric after computing it and before loading it, then records every finding
against its own `metrics_compute` run.

**Everything here is a `warning`, without exception**, and there is deliberately no
metrics-side rejection path. Pydantic's validators and `0008`'s CHECK constraints already
make a genuinely impossible metric unconstructible, so nothing is left to reject — and a
metric built from two matches is *untrustworthy, not corrupt*. Discarding it would leave the
team with no metrics at all, which is strictly worse than a flagged one.

Because hard ranges are already enforced in three places (`statistics.py`, the model's
`Field(ge=, le=)`, and `team_metrics_scoring_range_check`), "implausible" here can only mean
**jointly** suspicious — fields that are each individually valid but cannot both be true of
one team's match set:

| Rule | Fires when | Why it cannot both be true |
|---|---|---|
| `reliability_score` vs. its counts | it differs from `100 × matches_used / matches due so far` (docs/metrics_pipeline.md §6.3) | that ratio *is* its definition; disagreement means value and inputs came from different computations |
| **perfect reliability, tiny sample** | `reliability_score` is 100.0 and `matches_used` < 4 | 2-of-2 and 12-of-12 both store 100.0; the value is arithmetic, not evidence |
| `consistency_rating` vs. `score_stddev` | rating is 100 with non-zero stddev, or stddev is 0 without a rating of 100 | consistency reaches its maximum exactly at zero variance |
| day counts vs. `score_stddev` | stddev is 0 but `good_day_count` or `bad_day_count` is non-zero | at zero variance no match can be strictly above or below the mean |
| missing statistic | `matches_used ≥ 2` but a variance-derived field is `NULL` | the statistics layer is total above that threshold; the one path that returns `NULL` anyway needs a *negative* score in the match history |
| score below the aggregation minimum | a defense/feeding score with fewer than 2 observations | the 2-observation floor lives only in the aggregator; the model and CHECK permit one |
| score without agreement | a score present with `NULL` agreement (or the reverse) | they are produced together; agreement is the score's confidence half |

Low-confidence rules, all `warning`, all still loaded:

| Rule | Threshold | Rationale |
|---|---|---|
| few matches | `0 < matches_used < 4` | a real qual schedule is 8–12 matches; below four, one outlier moves every derived statistic by a large fraction |
| few observations | a reported score with `observation_count < 4` | the band just above the 2-observation floor, where a score exists but rests on two or three opinions |
| low agreement | a reported score with `agreement < 0.5` | inverts to a stddev above 1.25 on the 0–5 scale — scouts differing by more than one and a quarter *described* tiers |

Two states are deliberately **not** flagged, because flagging them would bury the findings
above under one row per team per computation: `matches_used == 0` (every field is already
`NULL`, and during a live event that is the whole roster before the first match) and
`insufficient_data == True` (the model correctly reporting *no* score — at a real event most
teams have no observations at all).

Metric issues use the existing columns with one convention worth stating: `object_type` is
`team_metrics`, `object_id` is `"{team_number}_{event_key}"` — byte-identical to the
`canonical_lineage.entity_key` for the same row — `source` is `metrics_compute`, and
**`raw_payload_id` is `NULL`**. That is accurate, not missing: a metrics row derives from
every contributing match *and* observation across up to three sources, so naming one payload
would assert a false provenance. The many-to-one trace is already in `canonical_lineage`, one
join away on `object_id`. Issues with no raw payload are not new — extraction failures have
been recorded this way since Phase 2.

---

## 7. Local quickstart

Verified on Linux with Python 3.11 and PostgreSQL 18. Every command below was run in this
repository.

### 7.1 Prerequisites

- Python 3.11+
- A running PostgreSQL server you can create a database in
- A TBA API key ([free, from your TBA account](https://www.thebluealliance.com/account))

### 7.2 Set up the environment

```bash
python3 -m venv venv
venv/bin/python -m pip install -r requirements.txt
```

All commands below use `venv/bin/python` explicitly, so no shell activation is needed.
(On Windows the equivalent is `venv\Scripts\python.exe`.)

### 7.3 Create the database

```bash
createdb -U postgres -h localhost stratai
```

Pass `-U` explicitly with a role that exists in your cluster. A bare `createdb stratai`
connects as your OS user over the local socket, which fails with
`FATAL: role "<your-username>" does not exist` unless a matching Postgres role happens to
exist. `createdb` will prompt for the password; export `PGPASSWORD` first to avoid the
prompt. The equivalent via psql is
`psql -U postgres -h localhost -c "CREATE DATABASE stratai;"`.

### 7.4 Configure `.env`

```bash
cp .env.example .env
```

Then edit `.env`:

```text
DATABASE_URL=postgresql://user:password@localhost:5432/stratai
TBA_API_KEY=your_the_blue_alliance_api_key
# STATBOTICS_API_KEY is optional — the public API needs no auth
ENV=development
```

`DATABASE_URL` must be a valid PostgreSQL DSN (it is parsed as one) and `TBA_API_KEY` is
required — `Settings()` fails fast if either is missing.

### 7.5 Apply migrations

```bash
venv/bin/python database/migrate.py
```

Idempotent: already-applied migrations are recorded in `migrations_applied` and skipped.
`database/init_db.py` is an equivalent alias that calls the same function.

### 7.6 Verify the schema

```bash
venv/bin/python database/verify_db.py
# Database verification passed. All expected tables exist.
```

### 7.7 Run the pipeline for one event

```bash
venv/bin/python -m data.orchestrator 2024casj
```

Real output from this repository (abbreviated) — **captured 2026-07-24, during the
Statbotics outage**, which is why every Statbotics count is zero:

```text
INFO data.pipeline: Extracted event 2024casj: event=1, team=42, match=93, team_event=0
INFO data.pipeline: Landed new raw payloads: {'tba.event': 1, 'tba.team': 42, 'tba.match': 93, 'statbotics.team_event': 0}
INFO data.staging.quality: Recorded 42 data quality issue(s) for run 108 (0 fatal)
INFO data.pipeline: Loaded canonical records: {'teams': 42, 'events': 1, 'matches': 93, 'team_event_stats': 0}
INFO data.lineage: Recorded lineage for 136 canonical entity version(s) in run 108
run 108: landed={...} loaded={...} skipped=0 issues=42 (fatal=0) lineage=136 extraction_errors=42
```

**Those zeros are no longer what to expect.** Statbotics recovered on 2026-08-01
([§9.1](#91-statbotics-epa-confirmed-live-resolved-2026-08-01)), so a run today should
populate `team_event=42` and `team_event_stats: 42` for this event and emit no
`extraction_failure` warnings. Add `--no-statbotics` to skip those calls entirely.

Run it again and it should report all zeros — that is the idempotence guarantee from
[§5](#5-incremental-state) working:

```bash
venv/bin/python -m data.orchestrator 2024casj
# landed={'tba.event': 0, 'tba.team': 0, 'tba.match': 0, ...} loaded={'teams': 0, 'events': 0, ...}
```

### 7.8 Run the tests

```bash
export DATABASE_URL=$(venv/bin/python -m scripts.phase5_isolated_db --name stratai_test --print-url-env)
venv/bin/python -m pytest -q
```

**The suite runs only against an isolated test database** (since 2026-10-04; `tests/db_guard.py`, installed by
`tests/conftest.py`). A session whose `DATABASE_URL` resolves to anything other than `stratai_test` or
`stratai_test_<suffix>` stops before collection, and the serving database `stratai` is always refused. There is
no bypass. Clone the isolated copy once with `python -m scripts.phase5_isolated_db --name stratai_test`, then
export its URL as above. Background: `.agent/phase5/INCIDENT_2026-10-04_0010_on_serving.md`.

Expected, with a working database: **all tests pass, 0 skipped.** No `--deselect` flag is
needed — earlier versions of this document told you to skip one config test, which was
fixed on 2026-07-25 ([§9.2](#92-known-failing-config-test--resolved-2026-07-25)).

Every test in the suite is now either pure-unit or an integration test guarded by the
conditional `requires_db` marker:

```python
requires_db = pytest.mark.skipif(
    not _database_available(),
    reason="Requires a reachable PostgreSQL database via DATABASE_URL",
)
```

So the skip count tells you about your environment, not about the suite: **0 skipped**
means the database is reachable and the integration tests really ran, and a non-zero count
means `DATABASE_URL` does not point at a live PostgreSQL. Nothing is skipped
unconditionally any more — until 2026-08-01 three tests used a bare `@pytest.mark.skip`
that never ran even with a working database, while this section wrongly described them as
self-skipping. One of those three carried a teardown that would have deleted the entire
landing layer; see [§9.6](#96-destructive-integration-teardown--resolved-2026-08-01).

---

## 8. Operating the pipeline

### 8.1 CLI

```bash
venv/bin/python -m data.orchestrator --help
```

```text
usage: orchestrator.py [-h] [--season YEAR] [--no-statbotics]
                       [--delay SECONDS] [--watch EVENT_KEY]
                       [--interval SECONDS] [--max-interval SECONDS]
                       [--statbotics-interval SECONDS] [--settle-polls N]
                       [--max-failures N] [--max-duration DURATION]
                       [event_key]

positional arguments:
  event_key             TBA event key, e.g. 2025casj

options:
  --season YEAR         Sync every official event of a season in chronological
                        order, e.g. --season 2024. Offseason and preseason
                        events are excluded.
  --no-statbotics       Skip Statbotics EPA metrics (TBA data only).
  --delay SECONDS       Pause between events in a season sync (default 0.5).
                        Ignored for a single event.
  --watch EVENT_KEY     Keep one event fresh during live play: re-sync it on
                        an interval until the event is over, e.g. --watch
                        2025casj. Stops on its own once the finals are
                        complete; Ctrl-C stops it cleanly at any time.

watch options (used with --watch):
  --interval SECONDS    Seconds between polls (default 120).
  --max-interval SECONDS
                        Ceiling the interval backs off to while nothing is
                        changing (default 600).
  --statbotics-interval SECONDS
                        Seconds between Statbotics refreshes, which cost one
                        request per team (default 1800).
  --settle-polls N      Extra polls after the event first looks complete, to
                        catch post-finals score corrections (default 2).
  --max-failures N      Consecutive failed polls before giving up (default
                        20).
  --max-duration DURATION
                        Optional runaway guard, e.g. 8h or 90m. Off by
                        default: the finals and calendar stop conditions
                        already end the watch.
```

Give exactly one of `event_key`, `--season`, or `--watch`.

### 8.2 Syncing a whole season

```bash
venv/bin/python -m data.orchestrator --season 2024
```

`sync_season` is a thin wrapper over `sync_event`. Each event remains an
independent sync with its own `pipeline_runs` row and its own watermarks, so a
season sync is exactly 190 single-event syncs with three added policies:

* **Scope.** Only *official* events are synced — TBA `event_type` 0–5
  (regional, district, district championship and its divisions, championship
  divisions, championship finals). Offseason (99) and preseason (100) are
  excluded: they run modified rules with ad-hoc rosters, so their results are
  not comparable and would distort any season-level metric. For 2024 that is
  190 of 324 events. The filter reads `event_type` off the **raw response
  body**, because it is not a field on `EventSummary`.
* **Order.** Chronological by `start_date`, so every event loads after the ones
  it depends on — championship divisions before the championship finals whose
  roster is drawn from them.
* **Failure isolation.** One failing event does not end the season. `sync_event`
  has already written its `failed` run row by the time it re-raises, so the
  wrapper collects the error and continues; failures are listed in the summary.

**Statbotics is probed once, then circuit-broken.** Extraction requests
Statbotics once per team per event, which is ~8,100 calls across a 2024 season.
When the service is down each of those burns the client's full retry ladder
(measured at ~1.7s, worse with read timeouts), turning a ~12-minute season sync
into a multi-hour one that produces no rows and floods `data_quality_issues`
with thousands of identical extraction failures. So a season sync makes one real
`team_event/{team}/{event}` call first; if it fails, Statbotics is skipped for
the whole run and the reason is reported:

```text
statbotics SKIPPED for the whole season: probe for team 1574 at 2024isde1
failed: ReadTimeout: The read operation timed out
```

This is production behaviour, not a test convenience: a dead *supplementary*
source should be skipped, not retried thousands of times. Nothing but
`team_event_stats` depends on it.

### 8.3 Spot-checking stored data against TBA

`scripts/spot_check.py` is a read-only report for comparing what the pipeline
stored against thebluealliance.com by eye. It prints no verdict on purpose — an
automated comparison would re-implement the pipeline's own normalization and
agree with it by construction.

```bash
venv/bin/python -m scripts.spot_check --preset            # curated 2024 results
venv/bin/python -m scripts.spot_check --season-summary 2024
venv/bin/python -m scripts.spot_check --event 2024casj
venv/bin/python -m scripts.spot_check --match 2024cmptx_f1m1 --verbose
venv/bin/python -m scripts.spot_check --team 1114 --season 2024
```

Each match line is laid out the way TBA's match table reads:

```text
  qm1        red  30 -  27 blue   RED     red: 841, 8546, 253    blue: 6884, 5104, 6918
```

`--verbose` adds the `raw_source_payloads.id` behind each row via
`canonical_lineage`, so a suspicious value can be traced to the exact stored
response body that produced it.

### 8.4 Inspecting a run

```sql
-- most recent runs
SELECT id, pipeline_name, scope_key, status, records_processed, error_message
FROM pipeline_runs ORDER BY id DESC LIMIT 10;

-- per-stage breakdown for one run
SELECT stage_counts FROM pipeline_runs WHERE id = 108;

-- incremental position per source
SELECT source, object_type, scope_key, watermark_value, last_synced_at
FROM source_watermarks ORDER BY source, object_type;

-- unresolved quality issues, worst first
SELECT severity, issue_type, object_type, object_id, field, description
FROM data_quality_issues
WHERE NOT resolved
ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'error' THEN 1 ELSE 2 END, id;

-- where did this canonical row come from?
SELECT l.raw_payload_id, l.source, l.pipeline_run_id, r.fetch_timestamp
FROM canonical_lineage l JOIN raw_source_payloads r ON r.id = l.raw_payload_id
WHERE l.entity_type = 'match' AND l.entity_key = '2024casj_qm1'
ORDER BY l.raw_payload_id;
```

`DataQualityRecorder.open_issues(object_type=..., object_id=..., severity=...)` is the
Python equivalent of the third query.

### 8.5 Re-syncing and back-filling

Re-running `sync_event` for an event is always safe and cheap. To **force** a full
reprocess of an event without discarding raw history, reset its watermarks — the raw rows
stay, and every current payload is re-promoted through staging:

```sql
DELETE FROM source_watermarks WHERE scope_key = '2024casj';
```

### 8.6 Migrations

| File | What it does |
|---|---|
| `0001_initial.sql` | `raw_source_payloads` + first canonical tables (`teams` keyed on `team_key`) |
| `0002_add_indexes.sql` | Lookup indexes on the canonical tables |
| `0003_pipeline_observability.sql` | `pipeline_runs`, `source_watermarks`, `data_quality_issues` |
| `0004_raw_payload_dedup_index.sql` | Dedup key now includes `payload_checksum`, enabling payload versioning |
| `0005_canonical.sql` | Re-keys the canonical layer to `team_number`; composite PK on `team_event_stats` |
| `0006_pipeline_run_scope.sql` | `pipeline_runs.scope_key`, `pipeline_runs.stage_counts` |
| `0007_data_quality_lineage.sql` | `data_quality_issues.raw_payload_id`/`field` + cascades; creates `canonical_lineage` |
| `0008_metrics_schema.sql` | Phase 3 M2: creates `scouting_observations` and `team_metrics` (schema only, nothing writes them yet) |
| `0009_scouting_access_codes.sql` | Phase 3 M7: creates `scouting_access_codes`, the lightweight per-event anti-abuse gate for human scouting submissions |
| `0010_phase5_human_inputs.sql` | Phase 5 (P5-M8/M9, DM1): creates `game_manuals`, `game_spec_versions`, `capability_profiles` and `human_review_artifacts` for the web app's human-input workflows |
| `0011_phase6_season_rulesets.sql` | Phase 6 (P6-M1): creates `season_rulesets`, the human-entered, reviewed per-season alliance-selection and playoff rules |
| `0012_team_workspaces.sql` | Team workspaces: creates `workspaces`, `users`, `team_memberships`, `invitations`, `workspace_role_permissions`, `auth_sessions`, `password_reset_tokens`, `auth_attempts`, `activity_logs`, `scouting_assignments` and `workspace_scouting_reports` (section 4.5) |
| `0013_live_alliance_selection.sql` | Phase 11: creates `draft_records` and `draft_actions` (each team's append-only live alliance-selection log) and adds `alliance_selection_record` to the `workspace_role_permissions` CHECK constraint (section 4.5; `docs/phase11.md`) |
| `0014_draft_author_fk_deferred.sql` | Phase 11 fix: checks `draft_records_author_fk` and `draft_actions_author_fk` at commit (`DEFERRABLE INITIALLY DEFERRED`), so deleting a workspace cascades through its draft history as 0013 intends; removing an author without its workspace is still refused |
| `0015_single_team_auth.sql` | Single-team accounts for Team 11: deletes every account and team-private row; drops `invitations`, `password_reset_tokens`, `workspace_role_permissions` and `workspaces.setup_password_hash`; roles become admin and base; creates `password_reset_codes`; creates the one workspace (team 11) and allows no second (section 4.5) |
| `0016_more_team_roles.sql` | Three more team roles: widens the `team_memberships` role CHECK to admin, base, strategy, drive and scout; changes no row. What each role may do is fixed in code (`workspaces/permissions.py` `ROLE_GRANTS`) |
| `0017_stored_artifacts.sql` | `stored_artifacts`: the durable copy of the game manual system's files (PDFs, ledgers, structures, OCR records, verification reports, ruleset approval records) for a host with an ephemeral filesystem (`data/durable_store.py`, `ARTIFACT_PERSISTENCE=database`). Triggers keep write-once rows immutable and logs append-only. Additive: changes no existing row |
| `0018_raw_payload_reversions.sql` | Replaces the unique checksum index of `0004` with a plain one, so a payload that returns to an earlier version can land again and become current. Changes no row. Deploy the matching writer code first, then `python -m scripts.check_manual_system --apply-0018` |
| `0019_scouting_forms_and_pits.sql` | Scouting for a new game without a code change: creates `scouting_form_versions`, `workspace_pit_reports` and `workspace_pit_photos`; adds `answers` and `client_id` to `workspace_scouting_reports`; and creates `match_video_stats`. Changes no row. Apply it before its code goes live, with `python -m scripts.check_manual_system --apply-0019`; it does not wait for 0018 |

Migrations are plain SQL applied in filename order and recorded in `migrations_applied`.
**There is no Alembic and none should be added.** To add one, create
`database/migrations/0020_<name>.sql` and run `database/migrate.py`.

### 8.7 Watching a live event

```bash
venv/bin/python -m data.orchestrator --watch 2025casj
```

Start this once when an event opens and it keeps that event's data fresh for the
rest of the event with no further triggering — the automated half of *"real-time
updates must sync during an event as matches are played"*. It stops on its own
when the event ends.

`watch_event` is a thin wrapper over `sync_event`, exactly as `sync_season` is.
**Every poll is an ordinary single-event sync** with its own `pipeline_runs` row,
its own watermarks, and its own advisory lock. No sync logic is duplicated. What
the wrapper adds is four policies:

**Cadence (`--interval`, default 120s).** One poll is three TBA requests
(`/event`, `/event/{k}/matches`, `/event/{k}/teams`), so this is ~90 requests an
hour. Qualification cycles run 7–8 minutes, making it 3–4 polls per match.

An unchanged poll is **already a near no-op by construction** ([§5](#5-incremental-state)):
the landing layer discards identical payloads, so nothing sits above the
watermark and the staging and serving stages do no work at all. Only the three
HTTP fetches cost anything. After **3 consecutive** polls that land nothing the
interval grows by 1.5× up to `--max-interval` (600s), snapping back to the base
the moment anything lands. The threshold is 3 rather than 1 deliberately: a
7-minute match cycle produces 2–3 idle polls during perfectly normal play, and
backing off immediately would slow detection exactly when the event is live.
Overnight it still walks up to the ceiling, cutting a 12-hour idle stretch from
~1,080 requests to ~216.

**Statbotics on its own clock (`--statbotics-interval`, default 1800s).**
Statbotics is one request *per team*, so a 40-team regional costs ~40 requests
per poll — 1,200/hour at the TBA cadence, which is not a well-mannered thing to
do to a free community API. It therefore refreshes every 30 minutes (~80
requests/hour) and every poll in between is TBA-only. It is also **probed once
and circuit-broken** for the whole watch if it is down, using the same helper and
the same reasoning as a season sync ([§8.2](#82-syncing-a-whole-season)): 40
failing lookups per poll, each burning the client's full retry ladder, would turn
a two-minute cadence into minutes of nothing but timeouts. `--no-statbotics`
disables it outright.

**Failure isolation (`--max-failures`, default 20).** TBA being briefly
unreachable mid-event is normal at a venue. A failed poll is logged, counted, and
retried after a backed-off wait — `sync_event` has already written its `failed`
run row and its quality evidence by the time it re-raises, so nothing is lost by
carrying on. Only that many *consecutive* failures end the watch, and only that
exit returns a non-zero status, so a mistyped event key 404s out instead of
looping forever. One success resets the count.

**Knowing when to stop.** Two independent signals, both read from data the poll
just loaded, so neither costs an API request:

* **Finals complete** *(primary)* — a `final` match exists and none is unplayed.
  Checked against the whole 2024 season: **190/190** official events have a
  played final and **none** has an unplayed one, so the signal is neither
  premature (it waits out a double-elimination `f1m2`/`f1m3`) nor unreachable (an
  unneeded `f1m3` is not published in advance).
* **Calendar** *(fallback)* — `end_date` plus a **1-day** grace has passed, for an
  event that never produces finals at all (cancelled or abandoned). The grace
  cannot be zero: `end_date` is a *local* date, so 7pm Saturday in Houston is
  already Sunday 00:00 UTC and a zero-grace check would stop the watch during
  Einstein finals.

> **The obvious third option — "every scheduled match has a result" — is wrong,
> and the season data proves it.** Two of those 190 finished events
> (`2024gagwi`, `2024mdsev`) permanently hold unplayed matches, because the
> `-1`/`frc0` sentinel rows load with NULL scores and TBA never reissues a
> finished event's schedule. A watch keyed on that condition would never stop for
> them. It also false-positives mid-event, in the gap between the last
> qualification match and the playoff bracket being published.

After completion is first seen the watch polls `--settle-polls` more times
(default 2) before exiting, to catch the score corrections TBA posts in the
minutes after finals. `--max-duration` (e.g. `8h`) is an optional runaway guard,
**off by default** — the two conditions above already terminate a real event, and
a legitimate watch spans several days.

**Stopping it by hand.** Ctrl-C (or `SIGTERM`) finishes the poll in flight and
then exits cleanly; a second one aborts immediately. There is no half-written
state to worry about either way — `sync_event` is transactional and advances
watermarks at exactly one point after serving succeeds, so *between* polls is
always a consistent state.

Each poll reports what it did:

```text
poll 14: landed={'tba.match': 3} loaded={'matches': 3} | matches 41/78 played (+2 new) | next in 120s
poll 15: nothing new | matches 41/78 played | next in 120s
poll 16 FAILED (1/20 consecutive): ConnectTimeout: ...
Event 2025casj looks complete (finals complete - 78/78 matches, 3/3 finals played); 2 settle poll(s) before stopping
```

EPA (`team_event_stats`) is only as fresh as the last Statbotics refresh, and is
skipped entirely if Statbotics was down when the watch started; running a plain
single-event sync after the event picks up whatever the watch missed.

---

## 9. Known issues and limitations

### 9.1 Statbotics EPA confirmed live (RESOLVED 2026-08-01)

**Resolved.** EPA data now reaches the canonical tables. Statbotics's API recovered from
the outage that had returned HTTP 500 on every `/v3/*` endpoint, and a real sync loaded
**75 `team_event_stats` rows for `2024new`**, every lookup 200 OK. Spot-checked against the
live API, team 254's stored row matches field for field: `epa_total` 55.07, `epa_auto`
15.99, `epa_teleop` 32.48, `epa_endgame` 6.6, 14-1-0, 15 played.

**The 2026-07-25 fix was correct and needed no revision.** The client had been pointed at
`api.statbotics.org`, a host that does not resolve at all, so every lookup failed with a DNS
error and `team_event_stats` was never populated. Two things were wrong; both were fixed:

| | Before | Now |
|---|---|---|
| Base URL | `https://api.statbotics.org/v3` (no such host) | `https://api.statbotics.io/v3` |
| Paths | `/team_event/{team}/{event}`, `/matches?event=` | unchanged — these were already right |
| Response shape | flat `epa_total`, `epa_auto`, `wins`, … | nested `epa.total_points`, `epa.breakdown.auto_points`, `record.total.wins`, … flattened by `StatboticsTeamEventMetrics` |

Because no live response could be captured during the outage, that nested shape was
inferred from Statbotics's published response serializer. **The capture on 2026-08-01
confirmed the inference exactly: all 61 leaf paths matched, with no key added, removed,
renamed or re-nested and no type changed.** No production code changed as a result.
`tests/fixtures/statbotics_team_event_2024casj.json` is now a verbatim live capture,
labelled `CAPTURED FROM LIVE API`, and
`tests/test_statbotics_client.py::test_model_matches_recorded_statbotics_response` validates
the client model against it.

The nesting is absorbed in the response models (`data/clients/schemas.py`), so the client,
the staging normalizer, and `team_event_stats` all work in flat fields — one place knows the
source's structure.

#### Statbotics returns HTTP 500, not 404, for a team-event that does not exist

This is a trap worth knowing, and it made the outage look broader than it was. Asking for a
team at an event it never attended does not 404 — it returns **HTTP 500 with a `{}` body**,
indistinguishable at a glance from the infrastructure outage:

```console
$ curl -s -o /dev/null -w '%{http_code}\n' https://api.statbotics.io/v3/team_event/254/2024casj
500     # team 254 never attended 2024casj — still 500s today, with their API perfectly healthy
```

**So a health check must use a pairing you know is valid**, or a healthy API will look
broken forever. Two verified-good pairings:

```bash
# Is Statbotics up? 254 did attend 2024new (Newton Division).
curl -s -o /dev/null -w '%{http_code}\n' https://api.statbotics.io/v3/team_event/254/2024new   # -> 200

# The pairing recorded in the test fixture: 1678 did attend 2024casj.
curl -s -o /dev/null -w '%{http_code}\n' https://api.statbotics.io/v3/team_event/1678/2024casj # -> 200
```

Confirm a team's real event list before trusting any such pairing —
`curl 'https://api.statbotics.io/v3/team_events?team=254&year=2024'` lists them. Note that
1678/**2024new** is *not* valid (1678 was in Archimedes, not Newton) even though
1678/2024casj and 254/2024new both are. An endpoint-level check that avoids the problem
entirely is `curl https://api.statbotics.io/v3/event/2024casj`, which needs no team.

Earlier revisions of this document told readers to run
`curl https://api.statbotics.io/v3/team_event/254/2024casj` to decide whether the outage was
over. That command can never return 200, and is corrected above.

#### What `epa_total` holds: EPA at the end of the event

The 2026-07-28 audit found Statbotics's archived bulk CSVs (`avgupta456/statbotics-csvs`,
`v2/team_events.csv`) track EPA as a **time series per event** — `epa_start`,
`epa_pre_playoffs`, `epa_end`, `epa_mean`, `epa_max` — and flagged that
`StagingTeamEventStats.epa_total` did not say which of them it held. The live API settles it:
`epa.stats` exposes only `start`, `pre_elim`, `mean` and `max` — there is **no `end` key** —
and top-level `epa.total_points` differs from all four for **42 of 42** teams at 2024casj.

`epa.total_points` is therefore the end-of-event value, which is the correct semantic for a
*team-event* metric. The existing mapping was already right; nothing changed.

The pipeline's graceful degradation held throughout the outage: 42 failed Statbotics lookups
never prevented the 136 TBA records from loading.

### 9.2 Known failing config test — RESOLVED 2026-07-25

`tests/test_config.py::test_settings_allows_missing_statbotics_api_key` used to fail in any
full-suite run, and was worked around with `--deselect` from Milestone 7 through 10. **It
now passes; no deselect flag is needed anywhere.** Recorded here because old commands and
CI snippets carrying that `--deselect` will still be circulating.

The cause was test isolation, not configuration. `Settings()` calls `load_dotenv`, which
mutates `os.environ` for the whole process and never undoes it, so the project's real
`.env` values leak into every later `Settings()` in the same session — and in a full-suite
run that leak happens during *collection*, because several modules evaluate
`pytest.mark.skipif(not _database_available(), ...)` at import time. The test cleared only
`STATBOTICS_API_KEY`, so the leaked `DATABASE_URL` shadowed its temporary `.env`.
`load_dotenv`'s refusal to override a real environment variable is correct behaviour and
was never the bug; its two sibling tests passed only because they happened to clear all
four variables by hand.

Fixed with an autouse fixture in `tests/test_config.py` that clears every Settings-backed
variable before each test, driven by `Settings.model_fields` so a newly added setting
cannot silently reintroduce the leak. Production config behaviour is unchanged —
deliberately: making `.env` override real environment variables would let a stale file in a
deployed image point a real run at the wrong database.

### 9.3 What lands is the untouched response body — RESOLVED 2026-07-25

Until 2026-07-25 the clients validated responses into Pydantic models and discarded the
original body, so what landed was `model_dump(mode="json", by_alias=True)` — a projection
that dropped every field no model declared, making those fields invisible to the canonical
tables *and* to the dedup checksum, so a change confined to one was never detected as a new
version.

Connectors now return `SourceResponse(raw, parsed)`:

- **`raw`** — exactly what the API sent. This is what the landing layer stores and
  checksums, so nothing is lost and any change is detected.
- **`parsed`** — the validated model, for typed control flow. Source-specific shapes are
  normalized here (Statbotics's nested `epa`/`record` objects are flattened by the model's
  own validator), but this is a *view* of `raw`, never a replacement for it.

Capturing a new field no longer requires widening a model first. Real fields recovered for
`2024casj` that had been discarded: match `score_breakdown` (the per-match scoring detail
Phase 3's defense and feeding ratings need), `videos`, `actual_time`, `predicted_time`,
event `event_type` and `week`, team legal `name` and geo fields.

**Storage:** raw bodies are ~8.9× the projection as JSON text (303 KiB vs 34 KiB per
event), but JSONB compresses on disk — measured 140 kB vs 46 kB for one event, ~3×. A full
season is single-digit MB either way.

**One-time re-land:** the checksum *algorithm* is unchanged; only its input became the raw
body. The first run after this change therefore lands one new version of every
already-stored object (136 for `2024casj`, so `raw_source_payloads` went 136 → 272) and
re-upserts the canonical rows once. Both payload versions are retained, since the landing
layer never rewrites history. Subsequent runs are no-ops again — verified: the second run
reported `landed={...: 0}` and `loaded={...: 0}`.

**The roster trap this exposed.** TBA's real alliance roster field is `team_keys`. The old
projection renamed it to `MatchAllianceResult`'s alias `teams`, and staging read only that
name — so reading a raw body with the old code produced an *empty* roster beside a real
score, silently, because the quality layer deliberately does not flag an empty alliance (an
unplayed playoff match has none). Every `match_teams` row would have been pruned while the
run reported success. `tba_alliance_team_keys` now reads `team_keys` with a `teams`
fallback, so both the raw bodies and the projections already in the landing layer work.
`tests/test_raw_body_preservation.py` guards this against a real captured payload.

### 9.4 Permanently skipped schema test — RESOLVED 2026-07-25 (deleted)

`tests/test_verify_database.py` used an unconditional `@pytest.mark.skip`, so it never ran
even with a working database, and its expected-table list predated `canonical_lineage`.
**It has been deleted**, because everything it was meant to assert is now covered more
thoroughly and in both directions:

| What it checked | Where that lives now |
|---|---|
| migrations apply | `test_docs_contract.py`'s `database` fixture; `test_migrations.py` |
| its 10 expected tables are a *subset* of `pg_tables` | `test_documented_tables_and_actual_tables_are_the_same_set` — bidirectional equality over all 11 tables, so an undocumented new table also fails |
| its own hardcoded table list | `test_verify_db_expected_tables_match_the_documented_set`, which calls `verify_database()` for real |

`database/verify_db.py` itself is unchanged and still the canonical expected-table list.

### 9.5 Other limitations

- **Statbotics costs one request per team per event** — the API exposes team-event metrics
  only per `(team, event)`. Fine for one event; needs revisiting for a season backfill.
- **Extraction is always a full fetch.** Neither source exposes a "changed since"
  endpoint this pipeline uses, so incrementality is achieved downstream (landing dedup +
  watermarks), not by fetching less.
- **Five reserved columns are never populated** — see [§4](#4-schema-reference). They are
  intentionally retained.
- **Sentinel test fixtures must keep their event key and payload year consistent**: the
  staging layer derives a match's season from its *event key*, so a `9997…` key with
  `"year": 2025` produces season-9997 matches that trip plausibility warnings.
- **Tests asserting on `data_quality_issues` or `canonical_lineage` must scope by object
  id, not just object type.** Both are shared append-only audit tables, and a real
  pipeline run (which [§7.7](#77-run-the-pipeline-for-one-event) tells you to do) leaves
  genuine rows behind — a run of `2024casj` alone adds one `extraction_failure` warning
  per attending team, per run. Counting by `object_type` picks those up and the assertion
  fails for reasons unrelated to the test.
- **TBA's `frc0` roster placeholder** is resolved to an empty roster — see
  [§9.7](#97-tbas-frc0-unassigned-roster-placeholder--resolved-2026-08-01).
- **A fully one-sided unassigned roster is not flagged (open, unobserved).** One alliance
  all-`frc0` and the other a real three-team roster would load with one empty alliance and
  no finding at all, since an empty alliance is already legitimate (see §9.7). TBA has
  never been observed publishing that shape — every real case has both alliances
  unassigned — so no rule was invented for it. Worth revisiting only if it is actually
  seen.
- **A watch covers one event at a time.** `watch_event` polls a single event key; running
  two events concurrently means two processes. That is the real use case (a team is at one
  event), and per-event advisory locking means the two would not interfere anyway.
- **`StatboticsClient.fetch_event_match_stats` is implemented but wired into no flow.**
  (This entry previously read "only single-event sync exists", which was already stale when
  `sync_season` landed on 2026-07-25 and is doubly so now that `--watch` exists;
  `TBAClient.fetch_event_list` has driven season enumeration since then.)

### 9.6 Destructive integration teardown — RESOLVED 2026-08-01

`tests/test_raw_writer_statbotics.py::test_statbotics_and_tba_coexist_against_real_database`
used this as both its setup and its teardown, against the real configured `DATABASE_URL`:

```sql
DELETE FROM raw_source_payloads WHERE source IN ('tba', 'statbotics');
```

`source` is not a namespace. Every real landing row carries one of those two values — they
are the only ones any connector can emit, since `source_name` is a `ClassVar` fixed to
`"tba"` or `"statbotics"` — so the predicate matched **the entire table** (20,863 rows when
this was found), and `0007`'s two `ON DELETE CASCADE` foreign keys extended that to all
20,861 `canonical_lineage` rows and every `data_quality_issues` row. `Database.cursor()`
commits on context exit, so it would have been committed and irreversible. The canonical
tables have no FK to landing and would have survived — as 100K+ rows with no provenance,
against watermarks pointing at payload ids that no longer existed.

It had never fired only because of a stale unconditional `@pytest.mark.skip` whose stated
reason ("Requires local PostgreSQL database and valid `DATABASE_URL`") had long since
stopped being true — and because [§7.8](#78-run-the-tests) described that skip as
*conditional*, a reader trusting these docs and tidying the marker would have triggered it.

Fixed by scoping the delete, not by leaving it skipped:

| Change | Why |
|---|---|
| Sentinel `frc9999` → `frc9999zzztest` | `frc9999` is a validly-formatted TBA team key and could collide with real data; the new value follows the `9999zzztest` convention used elsewhere |
| One `_cleanup()` helper, `try/finally`, predicate `AND source_object_id = %s` | The delete can no longer match a row it did not itself write; it is the only `DELETE` in the module |
| `@pytest.mark.skip` → `@requires_db` (all three affected tests) | A skip marker is not a safety mechanism — it hides the statement behind a reason that eventually stops being true |
| New `test_integration_cleanup_deletes_only_its_own_sentinel` | Asserts both cascade targets are unchanged across a real `_cleanup()`, so a future rewrite that re-widens the delete fails in the suite, not in production data |

**The rule this generalizes to:** integration teardown must be scoped by the *identity*
columns of the rows the test wrote (`source_object_id`, `event_key`, `match_key`), never by
a categorical column like `source` that every real row also matches. Cleaning up by
`source` alone is safe only for a value production can never produce — `tests/test_raw_writer.py`
uses `test_source` and `race_test` for exactly that reason. This is the delete-side
counterpart of the assertion-side rule in [§9.5](#95-other-limitations) about scoping
audit-table assertions by object id.

### 9.7 TBA's `frc0` unassigned-roster placeholder — RESOLVED 2026-08-01

TBA has **two** unplayed-match sentinels, not one. The `-1` score sentinel — fixed earlier
the same day, and described in [§4](#4-schema-reference) (`matches`) and
[§6.2](#62-severity-is-policy) — is this one's sibling. They share a symptom and a
principle but nothing else: `-1` was rejected by the quality layer, `frc0` a whole layer
earlier by structural validation, so the `-1` fix did not touch it.

When a match's roster has not been assigned yet, TBA publishes it as
`["frc0","frc0","frc0"]` on **both** alliances. There is no FRC team 0 — team numbers start
at 1 — so it is a placeholder meaning "roster not assigned". The structural validator read
it as a team identity, and against a real team both of its roster rules were correct to
fire:

| Rule | What it saw |
|---|---|
| A team cannot appear twice on one alliance | `frc0` three times, on each alliance |
| A team cannot be on both alliances | `frc0` on red and blue |

So the payload was rejected before normalization, never reached the canonical tables, and —
because TBA is not going to reissue a completed event's schedule — could never become valid.
The contiguous-prefix watermark therefore held one id below it **permanently**: `2024mdsev`
sat at 19024 against a newest payload id of 19041, re-reading, re-rejecting and re-logging
17 payloads on every single run. A fourth symptom compounded it: roster backfill also read
`frc0` as a team, fetched `/api/v3/team/frc0`, got a 404, and recorded a fresh
`extraction_failure` warning each run.

**Fix: the placeholder is recognized as a sentinel and resolved into an empty roster**, at
the point the raw payload is interpreted — the same principle as `-1`, applied to a
different field. An absent score becomes `NULL`; an absent roster becomes *no*
`match_teams` rows. Not a roster of team 0: team 0 has no `teams` row, so keeping it would
only trade a validation rejection for a `missing_reference` one, and it would assert
downstream that some robot played. An empty alliance was already a legitimate canonical
state — the quality layer deliberately does not flag one, since playoff brackets are
published before alliances are selected.

`TBA_UNASSIGNED_TEAM_KEY` / `is_unassigned_team_key()` live in `data/staging/validator.py`
beside `TBA_UNPLAYED_ALLIANCE_SCORE`, and four call sites consult them deliberately:

| Site | Behaviour |
|---|---|
| `validator.validate_tba_match_payload` | placeholder excluded from the duplicate/overlap **identity sets only** |
| `normalizer._alliance_roster` | placeholder dropped, so the roster is `[]` |
| `pipeline._roster_team_keys` | placeholder never backfilled, so no 404 and no warning |
| `quality._roster_numbers` | placeholder never enters the referential lookup |

It is **not** filtered inside `tba_alliance_team_keys`, which is documented to return the
roster field unconverted. Hiding the sentinel in the shared accessor would make it
invisible to any future check that needs to see it, exactly as `-1` stays visible to
`_check_unplayed_sentinel`.

**The duplicate and overlap rules are unchanged for real teams**, which is the point of the
narrow exclusion: `["frc1114","frc1114","frc0"]` is still rejected, and `frc1114` on both
alliances is still rejected. A partially-assigned roster is not special-cased either —
`["frc1114","frc0","frc0"]` normalizes to a one-team alliance, which the existing
plausibility rule already flags as a warning.

Verified on the real event: `2024mdsev` went from 88 to **90** canonical matches, `qm73` and
`qm74` load with NULL scores, NULL winner and no roster rows, the watermark advanced
19024 → **19041**, `skipped=0 issues=0 extraction_errors=0`, and a second run is all zeros.

---

## 10. Extending the pipeline

### Adding a source

1. Add a connector in `data/clients/` subclassing `SourceConnector` (provide
   `source_name` and `close()`; each connector defines its own `fetch_*` methods — the
   base class deliberately does not dictate them).
2. Add response models to `data/clients/schemas.py`.
3. Write `normalize_<source>_<entity>` in `data/staging/normalizer.py` and register it in
   the relevant registry. The canonical `Staging*` models should not need to change.
4. Add a validator in `data/staging/validator.py` if the source needs structural checks
   beyond what its Pydantic model enforces.
5. Extend `pipeline.extract_event` to produce an `ExtractionBatch` for the new source.
   Landing, staging dispatch, watermarks, quality recording, and lineage all key off
   `(source, object_type)` and need no changes.

### Adding a quality check

Add it to the relevant `_check_*` function in `data/staging/quality.py`. Choose severity
by the rule in [§6.2](#62-severity-is-policy): reject only if the record is meaningless
or unloadable, otherwise warn. Fatal checks automatically inherit the existing
rejection/retry machinery.

For a check on a **computed** `team_metrics` row, add it to `data/metrics/quality.py`
instead and put any threshold it needs alongside the other bounds in
`data/staging/quality.py`. Before writing one, confirm it can actually fire: the pydantic
validators in `data/metrics/schemas.py` and the CHECK constraints in
`0008_metrics_schema.sql` already make most bad states unconstructible, so a rule that
duplicates either is dead code. Metric checks are always warnings — see
[§6.4](#64-quality-checks-on-computed-metrics).

### Adding a migration

Create `database/migrations/0012_<name>.sql`, keeping it additive where possible, and run
`database/migrate.py`. Then update [§8.6](#86-migrations) and the schema reference in
[§4](#4-schema-reference) — `tests/test_docs_contract.py` fails if a table exists in the
database but is not documented here, or vice versa.
