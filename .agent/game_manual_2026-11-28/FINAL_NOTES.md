# Game Manual work (2026-11-28/29): final user notes

Nothing is merged, pushed or deployed. No database migration was created. The serving database was only read, in a
read-only transaction. The release candidate is the local branch `release/game-manual-suite`, from `main` `9769854`
(not pushed). Merging to `main` deploys Render and Vercel, so it waits for the owners' decision.

## Approval-dependent and deferred items

1. **Approve a GameSpec for a real season.** None exists for any season.
   - A person drafts it from the worksheet and replaces every marker.
   - The automated verification checks it against the manual: `machine_verified` or `needs_review`.
   - A named reviewer approves it on `/inputs/game`.

   Machine verification approves nothing, and nothing here approves a spec. This blocks any production use of season
   scoring values.
2. **Approve a season scoring configuration.** None is shipped, by design (the optimizer, and P11A's
   `data/season_scoring/`). This blocks activating any season-scoring consumer.
3. **Decide whether a `needs_review` spec may be submitted for human review.** Today the verification informs the
   reviewer (the panel is on the version's page) and never blocks submission or approval. Blocking it would change the
   frozen P5-M8 workflow.
4. **Decide whether worksheet-assisted GameSpec entry counts for P5-M8/DM1** ("human-entered from the manual").
5. **Decide on GameSpec reviewer independence and sha256 confirmation.** Recommended before the 2027 approval.
6. **OCR.** No engine is installed locally or on Render. The 2024-2026 manuals have 6, 9 and 6 image-only pages, and
   text inside figures is never extracted. Search answers now name the unsearched pages.
   - **Locally:** `winget install UB-Mannheim.TesseractOCR`, then `pip install pytesseract Pillow`. No code change is
     needed.
   - **On Render:** the native runtime cannot install it. It needs a Docker service.
7. **Hosted manual work.** Render has writes disabled (no write token) and no persistent disk. Upload, structuring and
   verification cannot run hosted until a write token and persistent storage are provided. The release is inert there,
   which is safe.
8. **Authorize `pdfminer.six`, if wanted.** It would let the table reader place the 4 values it holds back on the 2025
   table. Installing it was refused by this session's permission check.
9. **Upload the 2027 manual when FIRST publishes it** (both official names answer 404). Follow
   `docs/game_manual_system.md` section 10.
10. **Check the hosted database's approved specs before relying on them.** `approved_spec` now refuses a stored spec
    whose JSON no longer matches its recorded sha256. The local serving database holds none. Neon was not queried
    (no credentials).
11. **P11A.** The branch stays unmerged and not accepted.
    - This release's diff applied onto it passes P11A's tests.
    - A full merge conflicts in `workspaces/draft_recommendations.py`, a pre-existing main/P11A divergence that this
      release does not touch.

## Housekeeping left for you

- The official manuals are in `C:/Dev/StratAI-artifacts/manuals/official/`, outside the repository. The official-manual
  tests skip without them.
- `C:/Dev/StratAI-artifacts/local_test/uploads/manual_processing/5c67…/manual-struct-v1/` holds a 2026 structure built
  early on 2026-11-28, before the final extractor fixes. It is a development artifact only (never in production, and
  `manual-struct-v1` was never released), but it is write-once. Delete that one folder before using the local test
  server with the 2026 manual.
- `stratai_dev_fresh` holds the browser check's synthetic data. Recreate it empty with
  `python -m scripts.local_dev_db --create --replace` when convenient.
- `docs/P11-P19Phases.md` keeps its stray `#`, uncommitted, as found. It is not part of the release.
