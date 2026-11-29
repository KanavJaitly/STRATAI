# Game Manual system — testing record (2026-11-28)

Every database test ran on isolated copies:
- `stratai_test_audit`, through the test-database guard;
- `stratai_dev_fresh` for the live check, recreated empty afterwards;
- `stratai_test` only as a template source, read only.

The serving `stratai` was not touched.

## New tests

| File | Tests | What they prove |
|---|---|---|
| `tests/test_manual_structure.py` | 40 | Rules, violations, penalties, sections, cross-page rules, references and conflicts, including same-title redefinitions and wrapped references. Table columns by position, by order, or held back. OCR handling with and without an engine. Determinism, write-once behaviour, and the worksheet's markers and empty numbers. **The four official manuals:** exact rule counts per family, zero conflicts, exact titles, penalties, versions, point values, and a held-back ambiguous value. |
| `tests/test_manual_structure_api.py` | 13 | The HTTP pipeline. Write gating. Search: citations, `insufficient_evidence`, season isolation, conflicted rules, the newer-upload warning, and an instruction embedded in the manual searched as data. A file uploaded under the wrong season. One structuring run at a time. Revisions and compare. **End to end:** worksheet → marker refusal → completed draft → isolated approval simulation → configuration resolved against the approved spec → a capped calculation → tamper detection. **The official 2025 manual through the API.** |
| `tests/test_alliance_optimizer_foundation.py` | 27 (was 19) | Point values only from the GameSpec; refusal of another season or version, a missing action, the wrong period, or a marked spec. |
| `frontend/src/pages/ManualStructure.test.tsx` | 8 | Rules and the rule card with citations, flagged table rows, conflicts, structuring now, polling while structuring, the wrong-season message, search citations and historical labels, the newer-upload warning, `insufficient_evidence`, and revision compare. |

## Results after the final fixes

| Check | Result |
|---|---|
| Game manual and optimizer suites (structure, API, optimizer, human inputs) | all passed |
| Contract and docs suites (phase5 contract, frontend API contract, API foundation, zero-LLM, phase6 contract, manual manager, phase10 hardening) | 191 passed, 1 skipped |
| `phase7_contract_lock check` | no changed or added leaves |
| `phase8_generate_api_types --check` | 0 |
| `phase9_zero_llm_audit` | ok (all 9 new operations classified) |
| Frontend vitest | 289 passed, 6 skipped (37 files) |
| `tsc -b` / oxlint / build | 0 / 8 warnings (baseline) / 0 |
| Full backend suite on `stratai_test_audit` (4 parts, each under 45 minutes, plus test_config) | **3,591 passed, 4 skipped, 1 xfailed, 0 failed**: part 1 986 passed (4 skipped), part 2 750, part 3 965 (1 xfailed, the strict P7-M8 check, as before), part 4 880, test_config 10 |

## End-to-end checks outside pytest

- **Live server.** `local_test_env --serve` on `stratai_dev_fresh`, with a synthetic admin. The official 2026 manual
  was uploaded over HTTP:
  - upload 201, processing 202;
  - structured automatically in 8.6 s: 224 rules, TU22, Table 6-4 (10 rows), 0 conflicts;
  - search "G101" answered `found`, citing page 55;
  - a 2027 search answered `no_structured_manual`;
  - the worksheet had 23 markers and was not saved;
  - an anonymous request was refused with 401.
- **P11A compatibility** (temporary worktree of `origin/p11a/recommendation-intelligence`, removed afterwards):
  - a GameSpec from the official 2026 worksheet, completed, keeps its sha256 under P11A's code;
  - `check_draft` passes, `require_approved` refuses the draft, `ResolvedScoring.resolve` resolves cap and bonus from
    the spec, and a wrong hash is reported;
  - P11A's `tests/test_p11a_scoring_config.py`: 11 passed.
- **Independent review** of the full diff by a separate agent found 9 issues. All are fixed, each with a test.

## Not tested, and why

- **OCR on real scans.** No OCR engine is installed. The adapter is tested with a fake engine.
- **A real browser.** Component tests use jsdom, and the live check exercised the API, not the rendered page.
- **2027.** No official 2027 manual exists (404 on both names, 2026-11-28).
- **The serving database's approved specs.** Not queried, by rule. The test copies hold none, so the new
  approved-spec hash check could not be tested against real legacy rows.

## FINAL_SUITE: a note on timing

The full suite started before the independent review's fixes were made, so some of its parts ran on the earlier code.
Every test file that imports a module changed afterwards was therefore re-run on the final code (`RERUN` below):
- human inputs, manual structure, search, worksheet, routes, optimizer and readiness;
- every file that builds the API (`create_app`).

The unchanged rest of the suite needs no re-run.

## RERUN (final code)

Every test file importing a changed module, or building the API, re-run after the last fix: **1,059 passed, 2
skipped, 1 xfailed, 0 failed** (15 min 40 s).

## Integration, verification and release candidate (2026-11-28 evening to 2026-11-29)

Added after the record above: automated GameSpec verification, verification states, search coverage, table text
cells, and the frontend for all of them (`docs/game_manual_system.md` sections 3 and 5a).

### New and changed tests

| File | Tests | What they prove |
|---|---|---|
| `tests/test_game_spec_verification.py` | 23 (new) | A spec agreeing with both readings is `machine_verified` and says it is not approval. A deliberate error gets a correction. A value printed elsewhere on the row is ambiguous and never corrected. A flagged row is ambiguous. A missing row and a nonexistent citation are reported. A season mismatch and a remaining marker block. Match lengths. `rule_check`. The states table. Report paths. **Official manuals:** the 2023 continuation rows, the 2025 co-op bonus held back (`column_label_mismatch`), the 2024 MELODY RP placed, 2025 values verified by both readings and a deliberate LEAVE error corrected to the printed 3, the 2025 NET row (placed by order) held for a person, and the 2023 text cell kept for review, never as a value. |
| `tests/test_manual_structure_api.py` | +6 | Through the API: machine-verified yet still a draft, with `approved_spec` None and `resolve_approved` refusing. A correction saved only as a new draft (audit name, `based_on_id`, `runs.jsonl`, no duplicate on re-run). Identical-content versions keep separate reports. Verification refuses without a linked, structured manual, the token, or a named person. Search coverage, including an image-only page. |
| `tests/test_manual_structure.py` | +2 | OCR text searched with its unverified label. Coverage names every unsearched page. |
| `tests/test_phase10_hardening.py` | count 44 → 45 | The new verification POST takes a body, so it declares 413, like every other such operation. The set equality is unchanged. |
| `frontend/src/pages/GameSpecPage.test.tsx` | +3 | The verification badge, a run with corrections, and an unlinked version. The versions table reloads after every run. |
| `frontend/src/pages/ManualStructure.test.tsx` | +2 | The rule re-check line, text cells, the coverage warning, and the OCR label. |

### Results

| Check | Result |
|---|---|
| Frontend vitest (after the last change) | 295 passed, 6 skipped (37 files) |
| `tsc -b` / oxlint / build | 0 / 8 warnings (the baseline files only) / 0 |
| `phase7_contract_lock check` | no changed or added leaves |
| `phase8_generate_api_types --check` | 0, after regenerating: only `VerifyBody` added |
| `phase9_zero_llm_audit` | ok (the 3 verification routes classified NOT_OUTPUT) |
| Real browser (installed Chrome, headless; local API on `stratai_dev_fresh`, recreated empty before each run) | **22 of 22 steps passed.** Both states shown; machine-verified (not approved) on a clean spec, still a draft; needs review on a wrong spec, with page link and proposed correction; the corrected draft listed with its audit name; 2023 rule re-check 176 of 176; the 2023 text cell; the continued Win RP row; the 2025 co-op bonus held back; the 2025 search naming its 9 unsearched pages; G202 cited |
| P11A (this release's diff cherry-picked onto `origin/p11a/recommendation-intelligence`, throwaway worktree, `stratai_test_p11a`) | P11A tests 148 passed, 4 skipped (macOS `sandbox-exec`); affected integration tests 169 passed |
| Full backend suite, `stratai_test_audit` | **3,630 passed, 4 skipped, 1 xfailed, 0 failed** after one fix. 4 parts, each under 45 minutes, plus test_config: part 1 1,005 passed (4 skipped); part 2 759 passed and 1 failed: the 413 count pin, which the new verification POST correctly moves from 44 to 45 (fixed, and its file re-run: 24 passed); part 3, re-run after the first run was cut off by the session's usage limit, not by a test, 995 passed with that file included (1 xfailed, the strict P7-M8 check, as before); part 4 884 passed; test_config 10. No backend code changed after the suite started. |

### Production compatibility (read-only)

- Local serving `stratai`, queried in a read-only transaction: 0 GameSpec versions, 0 approved, 0 manuals. The new
  sha256 check in `approved_spec` cannot break an existing record there.
- The hosted Neon database was not queried: there are no credentials on this machine, by design.
- Render: free plan, native Python runtime, no persistent disk, no write token. The new pages load and show writes as
  disabled. Upload, structuring and verification cannot run hosted.
- No migration, no dependency change (`requirements.txt` and `package.json` unchanged; pypdf 6.20 supports layout
  mode).

## Production readiness (2026-11-29)

Added: glyph-position table reading (`pypdfium2`), blank-page detection, the OCR stage (`data/manual_ocr.py`;
`tesserocr` with a vendored, sha256-pinned model), durable storage in PostgreSQL (`data/durable_store.py`,
migration 0017), session write authorization (`require_platform_writer`), the production fail-safe, the deployment
helper (`scripts/check_manual_system.py`), and the frontend for all of them.

### New and changed tests

| File | What it proves |
|---|---|
| `tests/test_manual_ocr.py` (8, new) | Blank pages are never read. Image-only pages and figures are read once each. A banner repeated on 3 or more pages is skipped. The budget stops a run and lists what was not read. One failing item never stops the rest. An unknown model is never used, and the vendored one is the pinned one. The real engine reads "QUOKKA RAMP TOKEN" and "SPIN ZONE MARKER". Records are deterministic. |
| `tests/test_game_manual_production.py` (11, new) | A restart onto an empty disk restores everything from the database (PDF on first read). Write-once rows are immutable and logs append-only, in the database itself. A write past the limit stores nothing. An unusable table refuses writes. A tampered stored file is refused. A production server without durable storage refuses file writes. Session mode: an administrator writes with no token, and every recorded name is the account's. Anonymous callers, base members, a missing CSRF header and the token alone are refused. session_and_token needs both. The session modes need the members policy. The 0017 helper refuses unless 0001-0016 are recorded. |
| `tests/test_manual_structure.py` | Glyph positions place the 2025 values the visitor could not: shallow CAGE 6, the Coopertition Bonus under COOPERTITION, AUTO RP 1, BARGE RP 1, NET, L1, L4. The missed "Coopertition Points" column is found. No row of the four official tables is held back. A number inside a sentence is never a value. Without pdfium the old hold-backs stand. Blank pages vs image-only pages, with no page assumed blank without pdfium. OCR passages are searched with their label. Coverage never counts a blank page. |
| `tests/test_game_spec_verification.py` | The 2025 NET row is now verified by both readings. Without glyph positions it is held for a person. The Coopertition Bonus is placed, or held back without pdfium. |
| `tests/test_manual_structure_api.py` | A blank page is listed as blank, never unsearched. An image-only page is unsearched until OCR reads it: without an engine nothing is invented, and with one the search cites the OCR text on p. 8. OCR runs automatically after structuring. An incomplete run is kept and a later run finishes it. OCR needs a structured manual. |
| `frontend/src/pages/ManualProduction.test.tsx` (8, new) | The session bar shows the account as the writer with no token field. The gate asks for sign-in, not a token. The storage warning. The OCR status: what was read, the unsearchable pages, the finish button behind the gate, no button without an engine, and polling while running. |
| `frontend/src/api/client.phase8.test.ts` | Every write carries the CSRF header; no read does. `ocrManual` is a write like the others. |
| `tests/test_phase10_hardening.py` | The upload test's dependency override returns a `Writer`, the dependency's type. |

### Results

| Check | Result |
|---|---|
| Frontend vitest | 305 passed, 6 skipped (38 files) |
| `tsc -b` / oxlint / build | 0 / 8 warnings (the baseline files only) / 0 |
| `phase7_contract_lock check`, `phase8_generate_api_types --check`, `phase9_zero_llm_audit` | pass (the new `POST .../ocr` classified NOT_OUTPUT) |
| Independent transcription, compared again | 2023 13 of 13 (plus the kept text cell), 2024 12 of 14 (the two known pairing artifacts), **2025 16 of 16**, 2026 10 of 10 |
| Memory (local, the API loaded, OCR of the four manuals) | peak 355 MB (447 MB before capping figures at 4 megapixels) |
| Real browser, production configuration (`stratai_dev_fresh`, recreated empty first; members-only; session writes; durable storage; OCR) | **22 of 22 steps**: the administrator's account authorizes writes with no token field; upload through the page; processing, structure and OCR run by themselves; the uploader and the spec author are recorded as the account, not the typed names; the OCR text is searched, labelled; the spec is machine-verified on the page; after a restart onto an emptied disk the structure, OCR record and verification report are restored, the PDF is fetched from the database on first read, and the search still works; a base member cannot open or write; the token alone (401) and a missing CSRF header (403) are refused |
| Full backend suite, `stratai_test_audit` | **3,664 passed, 4 skipped, 1 xfailed, 0 failed** (4 parts, each under 45 minutes, plus test_config): part 1 979 passed (4 skipped), part 2 817, part 3 974 (1 xfailed, the strict P7-M8 check, as before), part 4 884, test_config 10. No backend code changed after it started. |
