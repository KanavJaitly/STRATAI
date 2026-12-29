# Phase 4: full website test (2026-12-28)

Local preview only: the production build, the API with the render.yaml settings (ENV=production, ACCESS_POLICY=members),
and an isolated `stratai_test_web` copy with real 2024-2026 matches, the fake 2027 event and SYNTHETIC EPA. The live
site, Neon and Render were not touched. TBA and Statbotics were replaced by local fakes.

## Checks
| Area | Check | Result |
|---|---|---|
| Permissions | 115 API operations x 6 (signed out + 5 roles) | no unexpected access; signed out gets 401 on all but health, session and sign-in |
| Pages | 39 pages x 360, 1366, 1920 px in Chromium | all load, 0 server errors, 0 script errors |
| Sign-in | 17 cases (wrong code, lockout after 5 tries, redirect abuse, password change) | pass |
| Role menus | 17 pages x 5 roles | match the API's permissions |
| Scouting | assign, submit, offline, lost reply, expired sign-in | pass; a refresh loses the form (P1-4) |
| Live draft | 2 people, same-moment picks, lost reply, offline, refresh, undo | pass; other screen updated in about 1 s |
| API failures | 7 fault types x 15 pages | down, 500, 502, 429, bad JSON: clear message; `{}` blanks the site (P1-6) |
| TBA / Statbotics faults | 10 types x 2 sources | stored data unchanged every time |
| Database down / hanging | dead port, silent port | clean 500/503, 10 s limit, /health stays up |
| Weak Wi-Fi | 400 kbps, 400 ms delay | 6 to 9 s a page; 100 kbps: 19 to 31 s |
| Security | secrets in build and git history, script in notes, SQL text, 5 MB body, cookies, CORS, CSRF | none found except P2 below |
| Load | 40 users at full, 0.5 and 0.1 CPU; 160 at full | 0 errors; see P1-1 |

Load, 40 users, median seconds: rankings 1.2 / 1.7 / 43; win chance 0.36 / 1.6 / 32; draft refresh 0.03 / 0.10 / 6.4
(full / 0.5 / 0.1 CPU). Memory 366 to 418 MB. The 0.1 CPU limit was imposed by pausing the process, so it approximates
Render's free plan; the database was local, so real times also include Neon's delay.

## Findings
P1 (hurts match-day use)
1. The API needs about 0.33 CPU for 40 users; the free plan has 0.1.
2. Nothing shows how old the data is, and open match and event pages never refresh themselves (live draft does).
3. If the sign-in check fails (dropped Wi-Fi, server error), the login page appears as if the user were signed out.
4. Refreshing a phone wipes a half-filled scouting form.
5. Drive team page: when matches, win chance or plan fail to load, the part vanishes without a message.
6. One unexpected reply blanks the whole site; there is no error screen.
7. "Save as a coach strategy" and "Record observation" always fail in production (writes_disabled): those two routes
   still need a write token the deployment does not set, while the page and System status say writes are accepted.
8. Phones: event, team and report pages are wider than the screen, so they shrink by up to a quarter.

P2 (polish)
- A null character in text gives a 500 (sign-in, notes, settings, event key).
- /docs, /redoc and /openapi.json are public; no clickjacking or content-type headers.
- React Router advisories (npm audit, 2 high) concern server rendering, which this app does not use.
- Scrolling tables cannot be reached by keyboard on phones; codes and request ids show in error text; raw reason codes
  on the drive team page; match win chance takes 30 s to give up when the server hangs.

## UNTESTED
The live site itself; real phones, Chromebooks and Safari/Firefox (emulated Chromium only); emailed reset codes (no
mail service here); Neon's real delay; the actual Render plan (render.yaml says free); real scouting CSV exports;
approving a real 2027 manual.
