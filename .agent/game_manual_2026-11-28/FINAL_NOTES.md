# Game Manual system (2026-11-28/29): final user notes

Nothing is merged, pushed or deployed. The serving database was only read, in a read-only transaction. The release
candidate is the local branch `release/game-manual-suite` (not pushed). Merging to `main` deploys Render and Vercel,
so it waits for the owners' decision.

## What needs your account access or authorization (nothing else is left to do)

1. **Authorize the release.** Push `release/game-manual-suite`, open the pull request and merge it to `main`. Merging
   deploys: Render installs three new wheels (`pypdfium2`, `tesserocr`, `Pillow`), and Vercel rebuilds the web app.
2. **Apply migration 0017 to Neon.** Back up first (docs/DEPLOYMENT.md, "Backups"). Then, in the Render Shell for
   `stratai-api` (it holds the Neon connection string):
   `python -m scripts.check_manual_system --apply-0017`.
   - It is additive (one table and its triggers).
   - It refuses unless 0001-0016 are all recorded as applied.
   - Do not use `database/migrate.py` for this: it applies every migration not recorded, and 0015 deletes every
     account.
   - Until 0017 exists, manual writes are refused and nothing else changes, so the order relative to the merge does
     not matter.
3. **Confirm the Render variables.** If the service syncs its Blueprint, `render.yaml` sets them. If it is managed in
   the dashboard, add them by hand (docs/DEPLOYMENT.md section 6):
   - `HUMAN_INPUTS_WRITE_AUTH=session`
   - `ARTIFACT_PERSISTENCE=database`
   - `ARTIFACT_STORE_DIR=/tmp/stratai/uploads`
   - `RULESET_APPROVAL_RECORD_DIR=/tmp/stratai/approval_records`
   - `ARTIFACT_DB_MAX_BYTES=157286400`
   - `MANUAL_OCR_BUDGET_SECONDS=900`

   No secret is needed: the shared write token stays unset. Without these, a production server refuses manual-file
   writes (fail-safe) and the Manuals page says why.
4. **Check the deployment.** In the Render Shell, run `python -m scripts.check_manual_system` (read-only). Expect
   `"ok": true`.
5. **Approve a GameSpec for a real season.** None exists for any season:
   - a person drafts it from the worksheet and replaces every marker;
   - the automated verification checks it against the manual;
   - a named reviewer approves it on `/inputs/game`.

   Nothing here approves one. Season scoring configurations likewise need approval.

## Decisions that are yours (they do not block the release)

1. **Should a `needs_review` GameSpec be blocked from submission?** Today verification informs the reviewer and does
   not block.
2. **Do worksheet-drafted GameSpecs count for P5-M8/DM1** ("human-entered from the manual")?
3. **Should the GameSpec reviewer have to differ from the author,** and type the sha256, as for P11A configurations
   and P6-M1 rulesets? It is recommended before the 2027 approval. Session authorization now records the real account
   names, which makes such a rule enforceable.
4. **Who gets the administrator role.** Session authorization lets every administrator write to the manual system.
   Promote and demote people in Team Management.

## What changed on 2026-11-29

- **Character positions:** every value of the four official points tables is placed; none is held back. 2025 agrees
  16 of 16 with the independent transcription.
- **OCR on Render** without Docker: the `tesserocr` wheel, and the English model vendored and pinned. The "image-only"
  pages of the 2024-2026 manuals turned out to be blank, and are now said to be blank. 62-73 figures per manual are
  read.
- **Durable storage in Neon,** with a production fail-safe and a 150 MB limit.
- **Secure writes:** a signed-in administrator's session, with names bound to the account. The coach-strategy write
  is unchanged.

## Housekeeping left for you

- The official manuals are in `C:/Dev/StratAI-artifacts/manuals/official/`, outside the repository. The
  official-manual tests skip without them.
- `C:/Dev/StratAI-artifacts/local_test/uploads/manual_processing/5c67…/manual-struct-v1/` holds a 2026 structure built
  before the final extractor. It is development only, and write-once. Delete that folder before using the local test
  server with the 2026 manual.
- `stratai_dev_fresh` holds the browser checks' synthetic data. Recreate it empty with
  `python -m scripts.local_dev_db --create --replace` when convenient.
- The local virtual environment gained `pypdfium2`, `tesserocr` and `Pillow`; anyone else runs
  `pip install -r requirements.txt`.
- `docs/P11-P19Phases.md` keeps its stray `#`, uncommitted, as found. It is not part of the release.
