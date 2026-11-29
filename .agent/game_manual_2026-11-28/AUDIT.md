# Game Manual system — audit (2026-11-28, before any change)

Branch `gamemanual/2026-11-28`, from `main` `9769854` (equal to `origin/main`). Uncommitted at the start: only
`docs/P11-P19Phases.md` (a stray `#`, left as found).

## Official manuals used as evidence

Downloaded on 2026-11-28 from FIRST's official CDN (`https://firstfrc.blob.core.windows.net/frc<season>/Manual/…`) to
`C:/Dev/StratAI-artifacts/manuals/official/`, with `SHA256SUMS.txt`. They are kept outside the repository, because
they are FIRST's documents.

| Season | File | Pages | Pages with text | sha256 (first 16) |
|---|---|---|---|---|
| 2023 | 2023FRCGameManual.pdf | 142 | 142 | b97e41fc77db8f67 |
| 2024 | 2024GameManual.pdf | 153 | 147 | 1b7e1dc3fe1b1bd6 |
| 2025 | 2025GameManual.pdf | 164 | 155 | dc6aa9ddbeba25c6 |
| 2026 | 2026GameManual.pdf | 166 | 160 | 5c67300fc412a1ee |

**2027:** both `2027GameManual.pdf` and `2027FRCGameManual.pdf` answer 404. No 2027 manual is published.

## Inventory

Status key: **V** implemented and verified; **T** implemented, insufficiently tested; **P** partial; **B** broken;
**M** missing; **A** architecturally inadequate; **H** needs human approval; **X** cannot be verified here.

### Ingestion (`data/human_inputs.py` `store_manual`, `POST /human-inputs/game-manuals`)

| Capability | Status | Notes |
|---|---|---|
| PDF magic and size validation (100 MB) | V | Server and browser both check. |
| Checksum identity, write-once storage, duplicate upload = same row | V | `UNIQUE (season, content_sha256)`; atomic write. |
| Original preserved; versions never overwritten | V | Every file is kept by sha256. |
| Document type (manual, Team Update, supplement), declared version, publication date, source URL | **M** | Not captured. The `game_manuals` table has no columns for them. |
| Relationships between documents (which revision supersedes which) | **M** | Same-season manuals are unrelated rows. |
| Processing status separate from upload | V | `not_started` → `succeeded` / `failed` / `needs_resolution`; upload ≠ processed. |
| Retry, stale lock, failure recording | V | `manual_processing.py`, tested. |

### Extraction (`data/manual_processing.py`, `manual-proc-v1`)

| Capability | Status | Notes |
|---|---|---|
| Per-page text and page references | V | pypdf. Deterministic and write-once. |
| Season identity from the title pages | V | Correct on all four official manuals. |
| Revision or version | **B** | None of the four official manuals yields a version: only the first 3 pages are read, and versions sit in footers ("Version: TU22" in 2026). |
| Numbered section index | T | 121–141 sections per manual; not checked against the official contents. |
| Topic index | T | |
| Rule identifiers, rule text, rule structure | **M** | Not extracted. Real manuals have 188–239 rule-ID-like tokens, in the form `G101 *Title. body… Violation: …`. |
| Tables (scoring tables) | **M** | The default pypdf text loses columns. Layout mode keeps them. Checked on all four manuals' point-value tables. |
| Cross-references, exceptions, penalties, conflicts | **M** | |
| Footnotes, glossary, equations, diagrams | **M** | Not extracted. Diagrams cannot be read without OCR or vision. |
| Scanned pages / OCR | **M** / X | A PDF with under 50% text pages is refused (`unreadable_text`). No OCR engine is installed (no tesseract; pypdf only). |
| Extraction gaps (empty pages, unreadable pages, missing expected topics) | V | Recorded as warnings. |
| Point-value suggestions | P | Regex over flattened text. 10–18 hits per manual. It loses the AUTO/TELEOP column, so a value's period is unknown. |

### Rules, scoring and GameSpec

| Capability | Status | Notes |
|---|---|---|
| GameSpec schema (`data/game_spec.py`, `p5-game-spec-v1`) | V (frozen, P5-M0) | Match length, scoring actions (points by period), RP rules, field elements, source; sha256 of the canonical JSON. |
| GameSpec versions, draft → review → approved, one approved per season | V | `game_spec_versions`, DB-enforced. |
| Approval: a named reviewer | V / **A** | No check that the reviewer is not the author, and no sha256 confirmation by the reviewer (the ruleset workflow requires both). |
| Approved spec integrity on read | **M** | `approved_spec` does not re-check `spec_sha256` against the stored JSON. |
| GameSpec drafted from the extraction | **M** | By design (P5-M8: human-entered). No worksheet bridges the extraction to entry, unlike rulesets. |
| Any GameSpec in any season | — | None exists (readiness matrix: 2023–2027 "none"). |
| Scoring logic (conditions, caps, thresholds, shared resources) | **M** in GameSpec / **A** | The frozen GameSpec has point values by period only. Interaction logic lives in season configurations (below). |

### Season scoring configurations and P11A

| Capability | Status | Notes |
|---|---|---|
| P11A `SeasonScoringConfig` (`ml/alliance/scoring_config.py`) | **not on main** | Only on the unmerged `p11a/recommendation-intelligence` branch, which is not accepted (CLAUDE.md). It references an approved GameSpec by sha256, resolves every point value from it, needs an independent reviewer whose verified sha256 matches, and `check_draft` reports without approving. Its `data/season_scoring/` holds no configuration. |
| WS7 optimizer configuration (`ml/alliance/optimizer/config.py`, on main) | **A** | A second, parallel season configuration: caps and bonus values are raw numbers, with **no GameSpec reference**. This contradicts the architecture P11A established. It is inactive. |
| Downstream consumers of GameSpec on main | P | Only P5-M8/M9 game analysis (`ml/gameanalysis`) via the catalog, and `season_workflow`. No live consumer reads season scoring values from a GameSpec. |

### Retrieval

| Capability | Status | Notes |
|---|---|---|
| Rule-ID, keyword, section, page, version or season search with citations | **M** | Only the page-text viewer exists (25 pages at a time). |
| Revision comparison | **M** | |
| Prompt-injection posture | V (by construction) | No LLM reads manuals anywhere in the core (zero-LLM audit). |

### Frontend (`frontend/src/pages/ManualsPage.tsx`, `GameSpecPage.tsx`, `RulesetsPage.tsx`)

| Capability | Status |
|---|---|
| Upload with local checks and sha256, status polling, retry, identity resolution | V |
| Suggestions, sections, topics, page text with page links | V |
| Rules, scoring tables, search, revision comparison, conflicts | **M** |
| GameSpec entry, submit and review (`/inputs/game`) | V |

### Security and reliability

| Capability | Status | Notes |
|---|---|---|
| Admin-only access (`platform_gate`) and write token for writes | V | |
| 1,000-page cap; malformed or encrypted PDFs refused | V | |
| Per-page extraction errors isolated | V | |
| Processing in a background task, not a durable job queue | **A** | A crash leaves a stale lock, recovered after 30 minutes. A restart loses the queued task, and the user retries. Acceptable at this scale; documented. |
| Workspace isolation | n/a | Manuals are public FIRST documents, stored globally, not team-private. |

## Execution path traced

Upload → `store_manual` (write-once) → `POST …/processing` → `mp.start` (lock) → background `mp.run` →
`extraction.json` and `report.json` (write-once). A person then reads the suggestions, enters a GameSpec by hand on
`/inputs/game` → `save_spec_draft` → `submit_spec` → `review_spec` (approved) → `approved_spec(season)`, consumed
only by P5-M8/M9 analysis. No path leads from the manual to a season scoring configuration on `main`.
