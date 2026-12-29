# Second readiness pass (2026-12-28)

Done after the move to Google was paused (docs/DEPLOYMENT.md section 7 stays prepared, not deployed).

## The backend suite, on production's library versions
| | Before | Now |
|---|---|---|
| Passed | 3,558 | 3,657 |
| Failed or error | 109 | 27, all in the original list |

- 78 failures came from this machine's scikit-learn 1.10. Production's Python 3.11.9 installs 1.9.1, so the site never had
  this problem. `constraints.txt` now fixes every library at the tested version.
- The 27 left: 14 live-draft tests and 4 manual/explorer tests need real match data (the 14 pass on a copy that has it; the
  4 were not all shown to pass here, because the copy lacks some 2024-2025 source data). 9 need files, git history or
  records from another computer, or real events.

## Fixed
| Problem | Now | Test |
|---|---|---|
| **Kickoff blocker:** the 2027 ruleset worksheet answered 404 when the database has no approved ruleset; the hosted database was loaded without any | Starts from the approved 2024-2026 rulesets committed with the code, each checked against its approval sha256; everything carried over stays marked UNVERIFIED | `tests/test_manual_manager.py` |
| A null character in text gave a server error | Refused with a 422 | `tests/test_workspaces_api.py` (fails without the fix) |
| No protection against another site framing the app | `X-Frame-Options`, `nosniff`, `Referrer-Policy` on both hosts' configs | `tests/test_cloud_run_hosting.py` |
| Every deploy took whatever library versions were newest | `constraints.txt` | Production image built and started with it |

One recorded value changed on purpose: the synergy regression fixture still held the forced 0 that Phase 5 removed. The
library failure had hidden this.

## Seen on the live site
- `/api/health` took 42.6 s after a quiet spell. The keep-awake workflow asks for a run every 10 minutes; GitHub ran it at
  gaps of 4 to 10 hours. It cannot be relied on: only a host that does not sleep fixes this.
- Statbotics still answers HTTP 500 for `team_event/11/2026mrcmp`.
