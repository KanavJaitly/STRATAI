# Hosted deployment (Team 11, members only)

This deployment is for FRC Team 11 (MORT) only. Every page and every analytics route needs a signed-in member
(docs/team_workspaces.md). It is **not** a production launch: Phase 10 M4–M6 are still blocked, and M7 is not done.

| Part | Host | Config |
|---|---|---|
| Web app (React/Vite) | Vercel | `frontend/vercel.json` |
| API (FastAPI) | Render web service | `render.yaml` |
| PostgreSQL | Neon (PostgreSQL 17, AWS us-west-2) | `DATABASE_URL` on the Render API (section 2) |

How the pieces connect:
- The web app calls `/api/...` on its own origin, as it does in development.
- Vercel rewrites `/api/:path*` to the Render API and drops the prefix, as the Vite dev proxy does. The browser never
  makes a cross-origin request, so `CORS_ORIGINS` stays at its default and is not widened.
- **Sign-in is required.** `ACCESS_POLICY=members`, so anonymous requests to the analytics routes answer 401.
  New members sign up at `/auth/signup` with the team join code (`TEAM_JOIN_CODE`).
- **Game-manual writes need a signed-in administrator** (since 2026-11-29; section 6). The shared
  `HUMAN_INPUTS_WRITE_TOKEN` is not set: with `HUMAN_INPUTS_WRITE_AUTH=session` an administrator's own session
  authorizes uploads, processing, GameSpec drafts, verification and reviews, and every recorded name is the account's.
  The coach-strategy write still needs the token, so it stays off. The files the manual system writes are kept in the
  database (`ARTIFACT_PERSISTENCE=database`), because this plan's disk is wiped on every restart.
- **Data is public only:** TBA match results and Statbotics EPA. The dump has no scouting observations, no
  human inputs and no accounts (only team 11's empty workspace, which sign-up needs). Every defense and feeding metric is cleared, so those show as unavailable.
- **Three trained models are deployed** with the code (section 5): event rankings, win probability and the strategy
  model. The playoff model is not (PX-1 failed its gate), so the pick list answers `model_not_loaded`.

**Moving to Google (started 2026-12-28; not deployed yet):** section 7. Until its switch-over, the table above is the
live site.

## 1. Build the data dump (local)

```bash
python -m scripts.deploy_public_dump
```

What the script does:
1. Reads `stratai_test`.
2. Scrubs a disposable copy and verifies that no scouting row remains.
3. Writes `.deploy/stratai_public.dump`, which is gitignored and never committed.
4. Drops the copy.

## 2. Create the database on Neon and the API on Render

The database moved from Render Postgres to Neon on 2026-11-17 (Render's free databases expire after 30 days).

1. **Neon:** create a project in the same region as the Render API (AWS us-west-2, Oregon), PostgreSQL 17, with a
   database named `stratai`. Copy the **direct** connection string: the host has no `-pooler`, and it ends in
   `sslmode=require`. Use the direct endpoint, not the pooler: the app opens a short connection per request, and
   psycopg's automatic prepared statements are not safe through a transaction pooler.
2. Load the dump into the empty database:

   ```bash
   pg_restore --no-owner --no-privileges --single-transaction --exit-on-error \
     --dbname "<Neon direct connection string>" .deploy/stratai_public.dump
   ```

   Never paste a connection string into a file that is committed, or into a chat.
3. **Render:** push the branch that holds `render.yaml`, then **New → Blueprint** and pick the repository. Render
   creates `stratai-api` (it no longer creates a database).
4. In the `stratai-api` service's **Environment** tab, set `DATABASE_URL` to the Neon direct connection string, and
   the other variables that `render.yaml` marks `sync: false` (section 4).
5. Redeploy `stratai-api`, then open `https://<service>.onrender.com/ready`. It should answer
   `{"status":"ready",...}`.
6. Open the web app, sign up with the admin join code, and check that you land on the Admin Dashboard.

If Render gives the service a name other than `stratai-api.onrender.com`, change the rewrite destination in
`frontend/vercel.json` to match.

## 3. Deploy the web app on Vercel

1. In Vercel, go to **Add New → Project** and import the repository.
2. Set **Root Directory** to `frontend`. The framework (Vite) and the build settings come from `vercel.json`.
3. Deploy. You need no environment variables, because `VITE_API_BASE` keeps its `/api` default.

## 4. Environment variables

**Render (`stratai-api`):**

| Variable | Value | Where it comes from |
|---|---|---|
| `ACCESS_POLICY` | `members` | `render.yaml` (also the default when `ENV=production`) |
| `TEAM_JOIN_CODE` | a random code you choose; signs up base members; share it with the team | set by hand (`sync: false`), never committed |
| `TEAM_ADMIN_JOIN_CODE` | a different, long random code; signs up admins; share it only with admins | set by hand (`sync: false`), never committed |
| `ADMIN_EMAILS` | optional: emails that sign up as admin whichever code they use | set by hand (`sync: false`) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM` | your mail provider's SMTP settings | set by hand; without them "forgot password" cannot send a code |
| `BREVO_API_KEY` | a Brevo API key (SMTP & API → API keys) | set by hand. Render's free plan blocks outgoing SMTP, so set this there: email then goes through Brevo's HTTPS API, from `SMTP_FROM`, which must be a verified sender in Brevo |
| `AUTH_TRUSTED_PROXY_HOPS` | `2` (Vercel, then Render) | set by hand; without it every request shares the proxy's address for rate limiting |
| `PUBLIC_APP_URL` | `https://mortstratai.vercel.app` (optional) | set by hand; named in reset emails |
| `TBA_API_KEY` | a Blue Alliance Read API key | set by hand (`sync: false`), never committed |
| `LIVE_RESULTS_REFRESH` | `true`: an open event page keeps that event's results current (`data/live_refresh.py`) | `render.yaml` |
| `HUMAN_INPUTS_WRITE_AUTH` | `session` | `render.yaml` (section 6) |
| `ARTIFACT_PERSISTENCE` | `database` | `render.yaml` (section 6) |
| `ARTIFACT_STORE_DIR` | `/tmp/stratai/uploads` (the local cache) | `render.yaml` (section 6) |
| `RULESET_APPROVAL_RECORD_DIR` | `/tmp/stratai/approval_records` | `render.yaml` (section 6) |
| `ARTIFACT_DB_MAX_BYTES` | `157286400` (150 MB) | `render.yaml` (section 6) |
| `MANUAL_OCR_BUDGET_SECONDS` | `900` | `render.yaml` (section 6) |

**Vercel:** none. The web app calls `/api` on its own origin and reads everything else from `GET /auth/session`.

### 4.1 Setting and verifying `AUTH_TRUSTED_PROXY_HOPS` (audit 2026-11-26, workstream 5)

The sign-in, sign-up and password-reset rate limits key on the caller's address (`workspaces/rate_limit.py`). Behind
proxies the connecting peer is the last proxy, so without this setting every member shares one bucket, and one
person's typos can lock the whole team out of signing in.

**The chain.** browser → Vercel (the `/api` rewrite in `frontend/vercel.json`) → Render's load balancer → the app.
Vercel sends the browser's address in `X-Forwarded-For`; Render appends the address that connected to it (Vercel's
outbound address). The app counts `AUTH_TRUSTED_PROXY_HOPS` entries **from the right** (`api/session.py`,
`client_ip`), so with `2` it uses the browser's address, and anything a client writes into its own header (left of
those entries) is ignored. An entry that is not an IP address falls back to the connecting peer.

This topology was reasoned from the two hosts' documented behaviour; it could not be observed from the development
machine. Verify it after setting it:

1. Render dashboard → `stratai-api` → **Environment** → **Add Environment Variable**: key `AUTH_TRUSTED_PROXY_HOPS`,
   value `2`. Change nothing else. Save; Render redeploys the service.
2. Sign in to the web app as an administrator, then open `https://mortstratai.vercel.app/api/auth/network-check`
   in the same browser (the session cookie authorizes it; base members get 403).
3. Expected: `"forwarded_entries": 2`, `"consistent": true`, `"address_source": "x_forwarded_for"`, and
   `rate_limit_address` equal to your network's public address (compare with any "what is my IP" page).
4. Repeat from a second network (for example a phone on mobile data). `rate_limit_address` must change to that
   network's address. If both networks show the same address, the setting is wrong.

If the check disagrees:
- `forwarded_entries` is **3 or more** on every request: another proxy appends an entry. Set the value to
  `forwarded_entries` and check again (step 4 is what proves it).
- `forwarded_entries` is **1**: only one proxy appends. Set `1`, and check step 4 again.
- `forwarded_entries` is **0**: no proxy sends the header. Remove the variable (the peer is then used).

Known limit: a request sent straight to `https://stratai-api.onrender.com` (bypassing Vercel) passes through one
proxy, not two, so the entry the app uses there is the one the client wrote itself. Such a client can pick its own
rate-limit bucket on the per-address limits. The per-account limits (`login_account`, `reset_request_account`) and
the global join-code limit (`signup_code_global`) do not depend on the address and still apply. Closing this fully
needs Render to accept traffic only from Vercel, which the free plan does not offer.

**Promoting someone later:** in the web app's Team Management, or in the Render Shell for `stratai-api`:
`python -m scripts.set_role someone@example.com admin`.

## 5. Trained models

Render's free plan has no persistent disk, so the models ship with the code, in `deploy/ml_registry/` (about 800 KB):

| Model | Folder | Serves |
|---|---|---|
| `ranking_xgb_v2` `d18` | `deploy/ml_registry/ranking_xgb_v2/d18/` | event rankings and contenders |
| `win_prob_xgb_calibrated` `d18` | `deploy/ml_registry/win_prob_xgb_calibrated/d18/` | match win probability |
| `strategy_outcome_component` `p6m10-v1` | `deploy/ml_registry/strategy_outcome_component/p6m10-v1/` | the strategy lab |

- **Pinned.** `render.yaml` sets `ML_REGISTRY_DIR=deploy/ml_registry` and each model's version tag and sha256. The
  API loads a model only when its `model.json` matches the pin; otherwise that feature answers `model_not_loaded`.
  `tests/test_hosted_models.py` checks the pins against the committed files and loads all three.
- **Their source.** These are copies of the registered artifacts: the D18 registration
  (`.agent/production/d18_model_registration.json`) for the two D18 models, and P6-M10
  (`.agent/phase6/M10_ACCEPTANCE.md`) for the strategy model. The sha256 values are the recorded ones.
- **EPA on the hosted API stays live Statbotics** (`EPA_SOURCE=statbotics`). The models were checked against it
  locally on 2026-11-16 (event analysis served for `2026mrcmp` and `2026njfla`). The evaluated configuration,
  `d18_statbotics_primary`, needs a 185 MB EPA chain that is not deployed.
- **The models are public.** The repository is public, so anyone can download these files. They are trained only on
  public TBA and Statbotics data.
- **Replacing a model:** commit the new folder and change its version tag and sha256 in `render.yaml` in the same
  commit. The test fails if they disagree.

## 6. The game manual system (2026-11-29)

The manual pages (`/manuals`, `/inputs/game`) let an administrator:
- upload an official manual, which is then processed, structured and read by OCR;
- search it;
- draft a GameSpec from its worksheet and verify it against the manual;
- have a named reviewer approve it.

Nothing is approved automatically, and only an approved GameSpec is ever used for scoring
(`docs/game_manual_system.md`).

**How it is made to work on this host:**

| Need | How (no new service) | Where |
|---|---|---|
| Files survive restarts (the free plan has no persistent disk) | Every file is also stored in Neon, in `stored_artifacts` (migration 0017). The local disk is a cache: every stored file except PDFs is restored at startup (a few MB), and a PDF is fetched on first read. Write-once rows are immutable and logs append-only, enforced by triggers. | `data/durable_store.py` |
| Writes authorized securely | `HUMAN_INPUTS_WRITE_AUTH=session`: a signed-in member with `platform_inputs` (administrators), with the CSRF header. The token alone is refused. Every recorded name (uploader, author, reviewer, requester) is the account's, whatever the request says. | `api/routes/common.py` (`require_platform_writer`) |
| OCR without a system package | Tesseract through the `tesserocr` wheel (the library is bundled) and the English model vendored in `deploy/tessdata`, sha256-pinned. Pages are rendered with `pypdfium2`. | `data/manual_ocr.py` |
| Table values the text layer cannot place | `pypdfium2`'s glyph positions; the four held-back 2025 values are now placed | `data/manual_structure.py` |
| Database space | `ARTIFACT_DB_MAX_BYTES` (150 MB) caps the stored files; a write past it is refused before anything is stored | `data/durable_store.py` |
| Memory (512 MB) | OCR reads one image at a time, at most 4 megapixels; the peak measured locally over the four official manuals was 355 MB, with the API loaded | `data/manual_ocr.py` |

**Fail-safe.** A production server (`ENV=production`) without `ARTIFACT_PERSISTENCE=database` refuses every manual-file
write (`storage_unavailable`), and so does a server whose `stored_artifacts` table cannot be used (0017 not applied).
The Manuals page then says so. Nothing is ever accepted onto a disk that the next restart wipes.

**Deploying it (in order):**
1. **Back up Neon** (Caveats, "Backups").
2. **Apply migration 0017 alone.** It is additive (one table and its triggers), and the order does not matter for the
   running API: until 0017 exists, manual writes are refused and nothing else changes. From a machine or shell with
   the Neon direct connection string as `DATABASE_URL` (the Render Shell has it):

   ```
   python -m scripts.check_manual_system --apply-0017
   ```

   It refuses unless 0001-0016 are all recorded in `migrations_applied`. Do not run `database/migrate.py` for this:
   it applies every migration not recorded, and 0015 deletes every account.

   **Migration 0019 (scouting forms and pit scouting) also goes on before the new code**, with `--apply-0019` (same
   guard): the scouting pages need it. The credited match-video section stays hidden until its data is loaded, with
   `python -m scripts.import_match_video --apply` (without `--apply` it only checks the file).
   **Migration 0018 is the other way round: apply it after the new code is live**, with `--apply-0018` (same guard).
   It only swaps an index. Code from before it cannot store new source data once it is applied, so rolling back to
   that code needs the old index first.
3. **Merge to `main`.** Render installs the three new wheels (`pypdfium2`, `tesserocr`, `Pillow`) and redeploys;
   Vercel redeploys the web app. A failed build leaves the previous deploy running.
4. **Set the variables**, if Render did not take them from `render.yaml` (they appear under the service's
   Environment). A dashboard-managed service needs them added by hand, with the table above.
5. **Check it**, in the Render Shell: `python -m scripts.check_manual_system`. Expected: `"ok": true`, with the OCR
   engine available, the model pinned, `pypdfium2` installed, and `migrations_not_recorded` empty. The command is
   read-only.
6. **Use it:** sign in as an administrator. The session bar says "writes authorized as <your name>". Upload the
   season's manual on `/manuals`.

**Limits:**
- The free instance has 0.1 CPU. Processing and OCR run after the response, and OCR of a full manual takes minutes
  there (about 12 s locally); the page shows the progress.
- A sleeping instance restores the stored files when it wakes, which adds a few seconds to the first request.
- Neon's 0.5 GB holds the data (229 MB on 2026-11-17) and up to 150 MB of manual files (a manual is 4-9 MB, plus about
  2 MB of extracted JSON).

## 7. Moving to Firebase Hosting + Cloud Run

| Part | Today | On Google |
|---|---|---|
| Web app | Vercel | Firebase Hosting, StratAI's own site in the team's project (`firebase.json`) |
| API | Render | Cloud Run service `stratai-api`, us-west1 (`Dockerfile`, `deploy/cloud_run/`) |
| Database | Neon | Neon, unchanged: accounts and data carry over |
| Secrets | Render dashboard | Secret Manager |

Both sites can run side by side on the same database, so the old one stays as the fallback.

**What differs from Vercel and Render:**
- Firebase Hosting forwards `/api/...` with its prefix: `STRIP_PATH_PREFIX=/api` removes it.
- It forwards only a cookie named `__session`: `SESSION_COOKIE_NAME=__session`. Everyone signs in once on the new site.
- `/tmp` counts against the service's 1 GiB of memory. Files persist in Neon, as before.
- Memory measured locally on 2026-12-30: 230 MB idle (all models: 13 MB of it), 500 MB under 40 requests at once, about
  700 MB while reading a 47 MB manual with OCR. 1 GiB fits; 2 GiB leaves room for uploaded files in `/tmp`.
- Cloud Run accepts requests of at most 32 MiB over HTTP/1, below the app's own 100 MB manual limit. The four official
  manuals are 4-9 MB.
- Firebase Hosting ends a forwarded request after 60 seconds.

### 7.1 Set up and deploy (by hand, in Google Cloud Shell or any machine with `gcloud` and Node)

```bash
export GCP_PROJECT_ID=<project id>
deploy/cloud_run/look.sh         # read-only: billing, your roles, what the project already has
deploy/cloud_run/setup.sh        # one time: services, the API's account, secrets (typed hidden)
deploy/cloud_run/deploy_api.sh   # builds and deploys the API, then checks /health and /ready
deploy/cloud_run/deploy_web.sh   # builds and deploys the web app to its own site
```

- The project must have billing on (Blaze). Set a budget alert first.
- `STRATAI_SITE` names the Hosting site (default `mort-stratai`; names are global, so it may be taken).
- `STRATAI_MIN_INSTANCES=1` keeps one instance always running. The default, 0, starts one on demand.
- `deploy_web.sh` deploys only the `stratai` target. The project's other sites and services are not touched.
- To change a secret: `gcloud secrets versions add <name> --data-file=-`, then deploy the API again.
- The first deploy needs migrations 0017 and 0019 (section 6); 0018 waits until Render is retired,
  because the older code there cannot store new source data after it.

### 7.2 Check the new site before telling anyone

1. `https://<site>.web.app/api/ready` answers `ready`.
2. Sign in, open the main pages, reload, sign out, sign in again.
3. Request a password-reset email and confirm that it arrives.
4. As an administrator, open `/api/auth/network-check`. Put its `forwarded_entries` in `env.yaml` as
   `AUTH_TRUSTED_PROXY_HOPS`, deploy the API, and verify from a second network (section 4.1). Until then all members
   share one sign-in rate limit.
5. Set `PUBLIC_APP_URL` in `env.yaml` to the new address.

### 7.3 Switch over and roll back

- **Switch:** give the team the new address. After a week without problems, retire Render and Vercel and disable the
  "Keep the API awake" workflow.
- **Roll back the API:** Cloud Run > `stratai-api` > Revisions > send traffic to the previous one.
- **Roll back the web app:** Firebase > Hosting > release history > Roll back.
- **Go back entirely:** use the old address; it still runs on the same database until it is retired.

## Caveats

- **Cold starts.** A Render free web service sleeps when idle. The first request after a sleep can take about a
  minute, and Vercel's rewrite may time out on it; retry after the API wakes.
- **Neon free plan.** 0.5 GB of storage (the hosted data was 229 MB on 2026-11-17, most of it raw source payloads that
  grow during a season); the compute sleeps after about 5 minutes idle, so the first query after a pause is a little
  slower; compute hours are limited per month (check Neon's current allowance).
- **Refreshing the data** keeps the accounts: stage the public tables and swap them in a short transaction (the
  2026-11-16 reload; RUNNING_NOTES). Never TRUNCATE the live tables inside one long transaction over the network.
- **Backups.** Before any data change, `pg_dump --format=custom --no-owner --no-privileges` the live database into
  `.deploy/` (gitignored). Neon also keeps a short point-in-time history (its restore window) for the free plan.
- **Moving between hosts** (as from Render to Neon): dump, restore into the empty new database, compare every table's
  row count, take a fresh dump at the moment of the switch, change `DATABASE_URL`, redeploy, and keep the old database
  as the rollback until the new one is confirmed.
- **An existing database needs migration 0015.** A database restored from an older dump lacks the account tables, and
  the sign-in pages say "Accounts are not set up on this server's database". Either restore a new dump (built from a
  `stratai_test` that has 0015), or run `python database/migrate.py` against the hosted database. 0015 deletes every
  existing account.
- **Per-address limits can be bypassed** by calling the Render URL directly with a forged `X-Forwarded-For`. The
  per-email limits and the global wrong-join-code limit do not depend on the address.

## Keeping the API awake (2026-12-29)

Render's free plan stops the API after 15 idle minutes; the next visitor then waits (41 s measured on 2026-12-29). GitHub
skips most of the scheduled runs of `.github/workflows/keep-api-awake.yml`, so an outside cron service should send a GET
to `https://stratai-api.onrender.com/health` every 10 minutes (cron-job.org does this free). `/health` needs no sign-in
and does not touch the database. One always-on service uses up to 744 of the 750 free hours a month, so the workspace can
hold no second free service. Not needed on a paid plan, or on Cloud Run with one minimum instance.

Faster start-up code would not fix this: starting takes about 2.7 s of processor time, and compiling ahead saved 0.3 s.
