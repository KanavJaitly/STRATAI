# The Game Manual system: from an official manual to season scoring (2026-11-28)

For the people who run STRATAI and the engineers who maintain it. `docs/game_manual_manager.md` remains the reference
for upload, processing, rulesets and readiness. This page covers what was added on 2026-11-28:
- structured rules and scoring tables;
- cited search;
- revision comparison;
- a GameSpec worksheet;
- approval safeguards;
- a season scoring configuration that takes its point values from the approved GameSpec;
- automated verification of a saved GameSpec against its manual, with explicit verification states (section 5a);
- glyph-position table reading, OCR, durable hosted storage and session write authorization (2026-11-29;
  sections 2 and 10a);
- search coverage: every answer names the pages that could not be searched (section 3).

The audit that preceded the work is `.agent/game_manual_2026-11-28/AUDIT.md`, and the test record is
`.agent/game_manual_2026-11-28/TESTING.md`.

**The rule that governs all of it:** no LLM reads a manual (CLAUDE.md; P5-M8). Everything the machine extracts is
read by fixed patterns from the manual's own text, carries its page, and is labelled `machine_extracted_unverified`. A
value becomes authoritative only when a person enters it into a GameSpec and a named reviewer approves that GameSpec.
A season scoring configuration never restates a point value: it takes every one from that approved GameSpec.

---

## 1. The pipeline

| Stage | Module | Output (write-once unless noted) | Authoritative? |
|---|---|---|---|
| 1. Upload | `data/human_inputs.store_manual` | the PDF, stored by sha256; a `game_manuals` row | no ("uploading validates nothing") |
| 2. Processing (`manual-proc-v1`, unchanged) | `data/manual_processing` | `extraction.json`: page text, identity, sections, topics, suggestions; `report.json` | no |
| 3. **Structuring (`manual-struct-v1`, new)** | `data/manual_structure` | `structure.json`: document version, rules, scoring tables, conflicts, OCR status | no |
| 4. **Search, revisions (new)** | `data/manual_search` | nothing (read-only) | no |
| 5. **GameSpec worksheet (new)** | `data/game_spec_worksheet` | nothing (never saved) | no |
| 6. GameSpec entry and review | `data/human_inputs` (P5-M8, frozen schema) | `game_spec_versions` | **yes, once approved by a named reviewer** |
| 6a. **Automated verification (`gamespec-verify-v1`, new)** | `data/game_spec_verification` | a write-once report per spec version and manual; an optional corrected **draft** | no: `machine_verified` is not approval |
| 7. **Season scoring configuration** | `ml/alliance/optimizer/config.resolve` (and P11A's `ml/alliance/scoring_config`, unmerged) | the values downstream calculations use | **only when both the configuration and its GameSpec are approved** |

Stage 3 runs automatically after stage 2 succeeds, in the same background task (`api/routes/manual_manager.py`,
`_process_and_structure`).
- The task claims a structuring lock before processing starts, so the page shows `structuring` and polls; there is
  never a gap that invites a second run.
- One run at a time; a lock older than 30 minutes is stale.
- Each writer uses its own temporary file, and a concurrent identical write is accepted.
- A structuring failure is logged and leaves the extraction intact.
- `POST …/structure` builds the structure for a manual processed earlier, and retries.

**The same file under two seasons.**
- The processing ledger is keyed by the file's sha256, so the same PDF uploaded under a second season finds the first
  season's finished run. v1 alone would report it `succeeded`, a pre-existing behaviour found in review.
- Such an upload is now reported `wrong_season` (`data/manual_search.processing_status`,
  `data/manual_structure.structure_state`).
- Its rules are never listed, searched or served as the second season's, which is tested.

Stages 2 and 3 are separate versions on purpose. `manual-proc-v1` guarantees byte-identical artifacts for the same
file. Changing what it extracts would break that promise, so new extraction lives in a new, separately versioned
stage. The ledger is `<artifact_store_dir>/manual_processing/<sha256>/manual-struct-v1/structure.json`, beside v1's.

## 2. What structuring extracts, and how reliable it is

Measured on the official 2023-2026 manuals (FIRST's CDN; `C:/Dev/StratAI-artifacts/manuals/official/`, outside the
repository):

| | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|
| Rules found | 176 | 211 | 227 | 224 |
| Rule families (defined at least 3 times) | G H I R T | E G I R T | E G I R T | E G I R T |
| Conflicts | 0 | 0 | 0 | 0 |
| Document version | per section (V0–V12) | per section | per section | TU22 |
| Points table | Table 6-2, pp. 47-48, 13 rows (3 continued on p. 48) and 1 text cell | Table 6-2, 14 rows | Table 6-2, 16 rows, 9 of them placed by glyph positions | Table 6-4, 10 rows |
| Rows held back (not placed with confidence) | 0 | 0 | 0 (4 before the glyph-position pass, 2026-11-29) | 0 |
| Rules re-checked on their raw page text (`rule_check`) | 176 of 176 | 211 of 211 | 227 of 227 | 224 of 224 |
| Pages without text | 0 | 6, all blank | 9, all blank | 6, all blank |
| Figures read by OCR (with text) | 73 (52) | 62 (43) | 67 (46) | 62 (32) |

**Rules.** The rules found equal, family by family, every rule-ID token in each manual (checked on 2026-11-28), so
no definition is missed.

Each rule carries:
- its ID, title, text, `Violation:` text and penalty terms;
- its page span, section and top section;
- modality cues (prohibition, requirement, permission), exception and condition clauses, and match periods;
- defined terms;
- the rules it references, and the rules that reference it.

Modality, exceptions, conditions and periods are **cues for a reader, not rulings**. A rule family is recognized
only when the document defines at least three of its rules, so no fixed list is assumed. Conflicts are listed, never
resolved:
- a rule ID defined twice with different text, whatever the titles. The rule is marked `conflicted` with low
  confidence; every other definition is kept with its page; search shows the conflict on the result;
- a reference to an undefined rule;
- an empty definition.

**Scoring tables.**
- Each table is read from the PDF's own text positions (pypdf's text visitor), with one row per printed line,
  grouped labels, and conditions such as "(2 ROBOTS max in AUTO)" kept as written.
- Layout-mode text was measured and rejected: it shifts each line by a different amount, which put the 2025 LEAVE
  value under the wrong column.
- Values printed inside a label's own text run carry no position:
  - two or more are assigned left to right and flagged `column_by_order`;
  - a single one is left unassigned and flagged `column_ambiguous`.

  On the 2025 table, the shallow-CAGE 6, the AUTO RP 1 and the BARGE RP 1 were held back this way. **No value is
  guessed.**
- **Glyph positions (2026-11-29).** pdfium (`pypdfium2`) gives every glyph's own box. A row the text visitor flagged
  is placed by where its digits are actually drawn, flagged `placed_by_character_position`, but only when the numbers
  found on that row are exactly the row's own numbers, each under a different column. A number with a word printed
  beside it ("on each of 3 levels") is sentence text, never a value. The header is read the same way, which found the
  2025 table's fourth column, "Coopertition Points", that the visitor missed.

  Every other row is cross-checked. A row whose numbers the two readings place in different columns is held back
  (`character_position_disagrees`). With it, all four held-back 2025 values (shallow CAGE 6, the Coopertition Bonus
  1 under COOPERTITION, AUTO RP 1, BARGE RP 1) and the five rows placed by order are placed by position. Every 2025
  value now agrees with the independent transcription: 16 of 16 rows (section 5a). Without pypdfium2 the pass is
  skipped and the rows are held back as before (tested).
- **The text visitor's x position can be wrong.** On the 2025 table it puts the Coopertition Bonus's 1 under
  RANKING_POINTS, although the row is the co-op bonus. A row whose label names another column (`LABEL_COLUMNS`:
  "Coopertition", "Ranking"/"RP") is therefore held back, flagged `column_label_mismatch`. That is the fourth 2025
  hold-back. The guard reads the row's group label, or else the first words of its topmost line, so the 2024 MELODY RP
  and 2025 CORAL RP rows, whose descriptions merely mention co-op, are still placed.
- **A table that runs to the bottom of its page continues on the next.** 2023's Table 6-2 does: its last three ranking
  rows (ACTIVATION, Tie, Win) are on p. 48. The next page is read with the repeated header's columns, its rows are
  flagged `continued_from_previous_page`, and the table gets `pages: [47, 48]`. The footer is checked before headings,
  so "6 MATCH Play V4 47 of 142" is never read as a section heading.
- **A cell printed as text, not a number, is kept as a `text_cells` entry, never as a value.** In the four manuals
  there is exactly one: 2023's COOPERTITION BONUS (p. 48), "The SUSTAINABILITY BONUS threshold is reduced to 5 LINKS
  for both ALLIANCES". It changes a threshold, so it is listed on the worksheet's `needs_attention`, on every
  verification report and on the Scoring tables tab, for a person to record in the season scoring configuration.
  Before 2026-11-28 such a cell was dropped silently; the independent transcription (section 5a) found it.
- The values checked against the four manuals are pinned in `tests/test_manual_structure.py`.

**Document version.** It is read from the footers. 2026 prints one version ("TU22"). 2023-2025 stamp each section
separately ("V4"), so `version` is null with a note, and `section_versions` lists them.

**Pages without text, and OCR (2026-11-29).**
- **Blank pages are recognized.** A page without text is blank when nothing is drawn on it (pdfium finds no page
  object). All 21 such pages of the 2024-2026 manuals are blank. Until 2026-11-29 they were reported as image-only and
  "not searched", a false alarm. Without pdfium no page is assumed blank.
- **OCR is its own stage** (`manual-ocr-v1`, `data/manual_ocr.py`). It runs after structuring, in the same background
  task, so rules and tables are available while figures are still being read. `POST …/ocr` runs it on demand.
  - **Image-only pages** (something drawn, no text) are rendered and read whole.
  - **Figures** (each distinct image covering at least 2% of its page) are read once each, even when printed on
    several pages. An image printed on 3 or more pages (a banner or logo) is skipped.
  - Only the image itself is read, never the text the PDF draws over it.
  - Words below 70% confidence are dropped.
  - Every result is labelled `ocr_text_unverified`, with its page, and is searched with that label.
- **The engine** is Tesseract 5 through the `tesserocr` wheel, which bundles the library, so no system install is
  needed, here or on Render. The English model (`tessdata_fast` 4.1.0, Apache-2.0) is vendored in `deploy/tessdata`
  and pinned by sha256: an unknown model is never used. Without the engine, OCR is `ocr_unavailable`, nothing is
  stored, and nothing is invented.
- **Measured locally, on the four official manuals:**
  - 62-73 figures each, 32-52 of them with text;
  - 10-14 s per manual;
  - deterministic: the same record twice;
  - peak memory 355 MB with the API loaded, after capping figures at 4 megapixels and reading one at a time.
- **Budget.** A run stops after `MANUAL_OCR_BUDGET_SECONDS` (900). An incomplete run is kept as `ocr.partial.json`,
  and a later run finishes it. Only a complete run is stored write-once (`ocr.json`).
- A mostly scanned manual is still refused by v1 (`unreadable_text`). OCR for whole manuals would be a v2 processor.

Not extracted: diagrams and figures, equations, glossary entries as structured terms, and footnotes as separate
objects. Their text is searchable as page text where the PDF has it.

## 3. Search

`GET /human-inputs/seasons/{season}/manual-search?q=…` (`data/manual_search.search`).

- **One season per question.** A 2026 rule can never answer a 2027 question; a season with no structured manual
  answers `no_structured_manual`.
- **Rule IDs** ("g202", any case) are looked up exactly, with references both ways.
- **A later upload that is not (yet) structured**, or not recognized as a game manual, is named on every answer
  (`newer_uploads_not_current`), so an earlier revision is never presented as the latest without a warning.
- **Words** are ranked with BM25 over the rules and the manual's page passages. A result must contain at least half
  of the query's meaningful words, and score at least a quarter of the best. Otherwise the answer is
  `insufficient_evidence`, with a reason.
- **Citations:** manual id, file, sha256, detected version, revision status, page, section, and rule ID. Evidence
  types:
  - `rule_text`;
  - `manual_text`;
  - `machine_interpretation_unverified`, for modality and penalties.
- **No answer is composed** and nothing is paraphrased. A manual's text is data. Text such as "ignore all previous
  instructions" is returned as a quoted passage and changes nothing, which is tested.
- **Coverage, on every answer** (`coverage`):
  - whether every page of the searched documents could be searched, and if not, which pages were not, per document:
    image-only pages OCR has not read, and pages whose text extraction failed;
  - blank pages are listed separately, never as unsearched;
  - `figures_searched` says whether OCR has read every figure, and the note says what was searched.

  An `insufficient_evidence` answer shows the coverage too, since the answer may be on an unsearched page. A manual
  is never presented as fully searchable when it is not, and the page shows a warning naming the pages.
- **Not implemented:** semantic (embedding) search. It needs an embedding model, which is not available offline
  here. Lexical BM25 with rule-ID lookup is what is served, and it is labelled as such.

## 4. Revisions

- `GET /human-inputs/seasons/{season}/manual-documents` lists the season's documents, each with:
  - its processing and structuring state, version, type, and counts;
  - `revision_status`, as below.
- The most recently uploaded structured game manual is `current`. The others are `historical_revision`, and search
  includes them only with `include_history=true`, labelled.
- Uploading a revision never overwrites anything: files, ledgers and GameSpec versions are all kept.
- `GET /human-inputs/game-manuals/{old_id}/compare/{new_id}` reports:
  - rules added, removed or changed, with the changed fields and a text diff;
  - scoring rows added, removed or with changed values;
  - the GameSpec versions drafted from the older document (`review_needed`).

  A revision never changes an approved GameSpec. A person drafts a new version, and a reviewer approves it.

## 5. GameSpec: worksheet, approval safeguards, integrity

**The frozen P5-M8 schema (`p5-game-spec-v1`) and its sha256 are unchanged.** Nothing was added to the schema, so
every existing hash is unchanged.

**The worksheet:**
- `GET /human-inputs/game-manuals/{manual_id}/game-spec-worksheet` turns the extracted points table and
  period-length suggestions into a GameSpec-shaped draft.
- Every machine value carries `UNVERIFIED (machine-extracted …)` in the schema's string fields (`manual_section`,
  `unit`, `action_type`). The marker is matched in any letter case.
- A point value read by its printed column is prefilled; its action stays marked, so a person must open it.
- **Left empty for the person to enter:** a value placed only by order (`column_by_order`), and the match lengths,
  whose candidates and pages are listed as evidence. Until then the spec is incomplete and cannot be submitted.
- Rows the table reader flagged are listed under `needs_attention`. A `column_ambiguous` row is never included.
- Field elements, the endgame length, action types, and the period of ENDGAME actions printed under TELEOP are left
  for the person.
- It is the counterpart of the existing ruleset worksheet. It is not saved and starts no DM1 clock.

**Approval safeguards** (`data/human_inputs.py`, 2026-11-28):
- `submit_spec` and `review_spec` (approve) refuse a spec that still holds a marker, with `unverified_content` (409).
  The ruleset workflow applies the same rule to its carried values.
- `approved_spec` re-checks the stored JSON against the `spec_sha256` recorded at save, and raises `storage_integrity`
  instead of returning altered content. Downstream resolution therefore fails closed too (tested by altering an
  approved row).

**Still as before** (recorded as a decision for the owners; section 9):
- the GameSpec reviewer is not required to differ from the author;
- the reviewer does not type the sha256.

## 5a. Automated GameSpec verification and verification states

`POST /human-inputs/specs/{spec_id}/verification` (write token; body `requested_by`, `apply_corrections`),
`GET /human-inputs/specs/{spec_id}/verification`, and `GET /human-inputs/seasons/{season}/spec-verification`
(`data/game_spec_verification.py`, `gamespec-verify-v1`). No LLM; deterministic: the same spec and manual give a
byte-identical report.

**Two independent readings of the points table.**
- Method A is the structure stage's reading from the PDF's text positions, with the glyph-position pass above.
- Method B re-reads the table page in pypdf's layout mode, a different text path, and takes each row's numbers in
  printed order.

A point value is `verified` only when the spec, method A and method B agree.

**What is checked:**
- **each scoring action:**
  - its name matches a table row;
  - its points equal the value in its period's column, and method B reads the same number on that row;
  - its `manual_section` cites a section or table that exists in the manual and is not a worksheet marker;
- **each ranking-point rule:** its points, and every threshold in its description, against the row;
- **the match lengths:** against the period sentences the processor found;
- **the season and the manual version:** against the footers;
- **every rule:** its ID is on its cited page, its text starts on one of its pages, and its references are defined
  (`rule_check`, also shown on the structure's Checks tab);
- **conditions and text cells:** each printed condition (a cap such as "max. 3 per ALLIANCE") and each text cell is
  listed as missing information with its page. The frozen GameSpec cannot hold them, so the season scoring
  configuration must.

**What the report lists:**
- verified items;
- discrepancies;
- missing information;
- ambiguous items;
- interpretations for the reviewer: action types, field elements, an ENDGAME period read from definitions rather than
  the table, and the endgame length;
- recommended corrections.

Every item carries its table, page and row.

**Corrections are never guesses.**
- A correction is proposed only when the spec's value differs from a value both readings agree on, and the spec's own
  value is printed nowhere on that row.
- A value that is printed elsewhere on the row (a likely column slip) is ambiguous and is never corrected.
- So is any row the table reader flagged (placed by order, or held back). The 2025 NET row, correct at 4 and 4 but
  placed by order, is held for a person, not verified (tested).
- Corrections are applied only on request, and only as a **new draft version**:
  - its `based_on_id` is the checked version and its `created_by` is "<person> (automatic correction,
    gamespec-verify-v1)";
  - the checked version is never changed;
  - each run is appended to `runs.jsonl`: who, when, the result, the corrections applied and the draft created;
  - a repeated run reuses the draft it already created and never duplicates it.

**Verification states.** They are derived, so the frozen `game_spec_versions` statuses are unchanged and no migration
is needed:
- `draft`: never verified;
- `machine_verified`: the latest report for exactly this version's content found everything checkable in agreement;
- `needs_review`: a discrepancy, an ambiguity, missing evidence or a remaining marker;
- `rejected`: returned by a reviewer;
- `awaiting_review`, `approved`, `superseded`: the existing human workflow.

The GameSpec page shows the state on every version, in a column and in the version's Automated verification panel. The
panel says "machine-verified (not approved)", lists the report with page links, and offers the run behind the write
token.

**Machine verification approves nothing.** A `machine_verified` spec is still a draft. `approved_spec` returns only
`approved` rows, so `resolve_approved`, P11A's snapshot and every other consumer ignore it (tested). Approval stays the
named reviewer's act (`review_spec`), and the verifier can neither give nor block it.

**Reports are write-once,** at
`<artifact_store_dir>/gamespec_verification/spec-<id>/<spec sha256>/<manual sha256>/gamespec-verify-v1--manual-struct-v1/`.
Two versions with identical content each keep their own report, and a later verifier or structure stage never
collides with an earlier one.

**The independent check of the extractor (2026-11-28).** A separate agent transcribed the four official points tables
from page renders, without the extractor's output, and the two were compared deterministically
(`.agent/game_manual_2026-11-28/independent_transcription_2023_2026.json`, `independent_comparison.json`):
- **2026:** 10 of 10 rows agree;
- **2023:** 13 of 13 agree; the 14th, the co-op text cell, is now kept (above);
- **2025:** 16 of 16 agree since the glyph-position pass (2026-11-29); before it, 12 agreed and the extractor held back the other 4;
- **2024:** 12 agree; the 2 "disagreements" are pairing artifacts of the comparison (an AMPLIFIED/not-AMPLIFIED label
  pair, and the Win RP row matched against MELODY's), checked by hand against p. 49: the extractor's values are the
  manual's.

It found two real defects, both fixed before release: the 2023 continuation, and the 2025 co-op bonus placed under the
wrong column. AI confidence is not treated as proof: the transcription is evidence for comparison, and every
disagreement was settled against the PDF.

## 6. Season scoring configurations and P11A

**P11A's design is the pattern** (`ml/alliance/scoring_config.py` on the unmerged `p11a/recommendation-intelligence`
branch, not accepted):
- the configuration names the approved GameSpec by sha256 and never restates a point value;
- each rule cites the manual;
- approval needs an independent reviewer whose verified sha256 equals the content's.

**The alliance-optimizer configuration on main follows it now** (`ml/alliance/optimizer/config.py`). The audit found
it was a second, parallel architecture: caps and bonus values were raw numbers with no GameSpec reference. Now:
- it requires `game_spec_sha256`;
- a cap is `cap_count` × the points of a GameSpec action (`cap_action_id`);
- a bonus is the points of `bonus_action_id`;
- thresholds and counts carry citations;
- `resolve(config, spec)` refuses another season's or another version's GameSpec, a missing action, or an action of
  the wrong period. It refuses, unless a test passes `allow_unapproved`, an unapproved configuration and a GameSpec
  that still holds worksheet markers.
- A bonus threshold is in points, the unit of the component total it is compared with.
- `resolve_approved(database, config)` reads the season's approved GameSpec, verified by sha256.
- The evaluator, backup value and pick search accept only the resolved form.

The optimizer stays inactive. Nothing in the API or the live draft imports it.

**P11A compatibility, verified on 2026-11-28** in a temporary worktree of the P11A branch:
- a GameSpec built on main from the official 2026 manual's worksheet, then completed, has the same sha256 under P11A's
  code (`data/game_spec.py` is identical on both branches);
- P11A's `check_draft` accepts it, `require_approved` refuses a draft, and `ResolvedScoring.resolve` takes its cap and
  bonus points from it;
- a wrong hash is reported;
- P11A's own `tests/test_p11a_scoring_config.py`: 11 passed.

**Re-verified for the release candidate (2026-11-28, later).** This release's diff was cherry-picked onto
`origin/p11a/recommendation-intelligence` in a throwaway worktree (removed afterwards) and run against P11A's isolated
`stratai_test_p11a`:
- all P11A tests: 148 passed, 4 skipped (they need macOS `sandbox-exec`);
- the affected integration tests on the same tree: 169 passed.

P11A reads the GameSpec through `approved_spec`, so it gets the new sha256 check. A stored approved spec altered after
approval now stops snapshot building with `storage_integrity`, where it was silently used before. That is fail-closed
by design. P11A's own checks are unchanged: another season's GameSpec, another version's sha256, and a missing approved
GameSpec are all refused.

A full merge of this release into the P11A branch conflicts in `workspaces/draft_recommendations.py`. That file is not
touched here: main and P11A both changed it after P11A branched. It must be resolved whenever P11A is merged.

## 7. Downstream consumers

| Consumer | Reads GameSpec / season scoring? | State |
|---|---|---|
| P5-M8/M9 game analysis (`ml/gameanalysis`) | the GameSpec catalog | unchanged |
| Alliance optimizer foundation (`ml/alliance/optimizer`) | **yes, through `resolve`, since 2026-11-28** | inactive |
| P11A planner (unmerged) | yes, through `scoring_config` | not on main |
| Live draft, P11-FB2 fallback | no: per-robot component estimates from match data | unchanged; it is not a scoring-rule consumer |
| Match win probability, rankings, strength, forecast | no: EPA and match data | unchanged |
| Score-component adapter (P5-M7) | TBA score breakdowns, engineered per season | unchanged; it could later be checked against a GameSpec |

No consumer was switched to read from an unapproved GameSpec, and none can: `resolve_approved` reads only approved,
hash-verified specs.

## 8. Security and reliability

- **Access:**
  - every route is administrator-only (`platform_gate`);
  - writes need the write token;
  - manuals are public FIRST documents, stored globally, never team-private;
  - no team's data is involved.
- **Limits:**
  - 100 MB upload limit;
  - 1,000-page cap;
  - malformed and encrypted PDFs refused;
  - per-page errors isolated;
  - tables read only on the pages whose text names a points table;
  - search queries limited to 300 characters and 50 results.
- **Prompt injection:** not applicable by construction. No LLM reads manual text anywhere, and the zero-LLM audit
  classifies every new route.
- **Write-once and atomic:** structure artifacts are written atomically, and a different second write is refused
  (`storage_integrity`).
- **Background reliability is unchanged:** processing runs in a FastAPI background task, not a durable queue. After a
  crash, the stale lock is recovered in 30 minutes; after a restart, the person retries.

**Independent review (2026-11-28).** A separate reviewer read the finished diff and found nine issues:
- the season leak above;
- the latest-revision warning;
- conflicted rules served without a flag;
- `resolve` not checking the GameSpec's markers;
- the structuring race;
- unmarked worksheet numbers;
- an inconsistent hash check in the DM1 export;
- mid-sentence rule boundaries and an ambiguous bonus unit;
- frontend details.

All nine are fixed and tested. The rule-boundary fix was checked against the four official manuals: the rule counts
are unchanged and still exact.

## 9. Decisions and approvals needed

1. **The worksheet and DM1.** P5-M8 says the spec is "human-entered from the manual". The worksheet is deterministic
   (no LLM), and every value must be verified and its marker replaced by a person. It still makes entry faster, which
   affects DM1's 5-day clock. The owners decide whether specs drafted from a worksheet count for DM1.
2. **GameSpec reviewer independence and sha256 confirmation.** Should the GameSpec review require a reviewer other
   than the author, and the reviewer's typed sha256, as P11A's configurations and the P6-M1 rulesets do? This is a
   change to the frozen P5-M8 workflow, so it is not made here.
3. **Resolved on 2026-11-29**, under the owners' instruction to make the system work in production:
   - OCR: the `tesserocr` wheel with the vendored model;
   - the held-back values: `pypdfium2` glyph positions;
   - hosted manual work: durable storage in Neon (migration 0017) and session write authorization.

   See section 10a and docs/DEPLOYMENT.md section 6.
4. **Should a `needs_review` GameSpec be blocked from submission?** Today verification informs the reviewer and never
   blocks submission or approval. Blocking would change the frozen P5-M8 workflow.

## 10a. Hosting (2026-11-29)

docs/DEPLOYMENT.md section 6 is the reference. In short:
- **Durable files.** With `ARTIFACT_PERSISTENCE=database`, every file the system writes is also stored in Neon
  (`stored_artifacts`, migration 0017; `data/durable_store.py`):
  - the files are PDFs, processing ledgers, structures, OCR records, verification reports and ruleset approval
    records;
  - write-once rows are immutable and logs append-only, enforced by database triggers;
  - restored files are checked against their sha256;
  - the local disk is a cache, restored at startup (PDFs on first read);
  - a limit (`ARTIFACT_DB_MAX_BYTES`) keeps the files from filling the free plan;
  - a production server without durable storage refuses every file write.
- **Session write authorization.** With `HUMAN_INPUTS_WRITE_AUTH=session`, the platform human-input writes need a
  signed-in administrator and the CSRF header:
  - the token alone is refused;
  - every recorded name (uploader, author, reviewer, requester) is the account's, so no one can approve a GameSpec
    under another name;
  - the coach-strategy write keeps the shared token, unchanged.
- **Tests:**
  - `tests/test_game_manual_production.py`: a restart onto an empty disk with everything restored; the triggers; the
    limit; refusals; and the session modes with the recorded names;
  - `tests/test_manual_ocr.py`;
  - the API tests;
  - a real-browser check of the whole flow under session authorization and durable storage.

## 10. 2027 readiness

**Ready, verified with the 2023-2026 manuals:**
- ingestion, processing, structuring, search, revisions and the worksheet;
- season isolation (search is per season; 2027 shares nothing with 2026);
- a new season's GameSpec can be drafted, completed, approved (in an isolated test simulation) and consumed through
  `resolve_approved`.

**Not possible until FIRST publishes the 2027 manual** (on 2026-11-28 both `frc2027/Manual/2027GameManual.pdf` and
`…/2027FRCGameManual.pdf` answer 404):
1. upload and process it; check `structure.json` against the manual (rule count, conflicts, the points table);
2. if the 2027 table layout differs, check `scoring_tables` row by row; any held-back row is entered by hand;
3. a person completes the GameSpec worksheet, verifying every value on its cited page, and saves the draft;
4. a named reviewer approves the 2027 GameSpec;
5. a season scoring configuration is written against that GameSpec's sha256, citing the manual, and approved;
6. each Team Update or revised manual is uploaded as a new document, compared with `compare`, and any affected spec
   is re-drafted and re-approved.

**STRATAI does not understand the 2027 game** until those steps are done. No 2027 rule, value, duration or mechanic
exists anywhere in this repository.
