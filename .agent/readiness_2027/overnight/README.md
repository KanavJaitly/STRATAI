# How often can the app call the winner? (2026-12-30)

Asked for by Sven Morais: test on past events, get as accurate as possible, 90% if honest. Built, and switched on by Sven
on 2026-12-30.
Data: TBA's raw matches for 2019 and 2022-2026 (101,912 matches). Research code: `scripts/`. Each season is called by
settings and weights from earlier seasons, and each match from results scheduled before it.

## 90% on every match is not reachable
A model allowed to see every *other* match of the event, later ones included, still calls only 74% (2019), 80, 78, 79, 80
and 82% (2026) of qualification winners (`base.py`). The rest is luck on the day: breakdowns, fouls, bad matches. That
model reads scores only, so it is a yardstick for score data and not a law of nature.

## What was tried (qualification matches of 2022-2025, mean right / Brier; today 77.83% / .1501)
| Idea | Result |
|---|---|
| Auto, teleop and endgame rated apart (`ablate.py`) | 77.98 / .1491 |
| Matches played and uncertainty as signals | 78.17 / .1487 |
| Best and worst robot | 78.06 / .1488 |
| Fouls given, opponents held down, win record, ranking points, faster or slower rating, team age | no gain |
| All 40 signals: linear, trees (3 sizes), neural nets (2 sizes), blends (`stack.py`, `more.py`) | 78.2 to 78.5 / .1456 to .1471 |
| 18 chosen signals (`final_round.py`) | 78.66 / .1457 |
| **Five signals, scores and penalties only (version 3)** (`simplify.py`, `cap_matches.py`) | **78.36 / .1478** |
| Playoff seeds, results of an alliance already together (2024 against 2025) | mixed; left out |
| Retuning the 12 settings under version 3, 635 tries in 3 searches (`retune.py`) | 78.38 to 78.45 / .1467; left out: accuracy barely moves and every team strength and event ranking would change |
Different kinds of model all stop at the same place, so more cleverness on this data will not help. Better *data* might:
scouting ratings and robot breakdowns are not in any past season here.

## The measured gain
The choice was committed before 2026 was scored (`FREEZE.md`). On 2026 the 18-signal version gave 80.96% and the scores-only
version 80.87%. The simpler one was built, because it needs no field of a game nobody has seen. It then lost two signals
that did nothing on 2022-2025, so the last row below is a second look at 2026.

| 2026 | Today (version 2) | Version 3 |
|---|---|---|
| Qualification, 15,132 matches | 80.27%, Brier .1382 | **80.91%, Brier .1342** |
| Playoffs, 3,188 matches | 79.11%, .1452 | 79.52%, .1435 |
| A robot has played 0-2 matches this season | 74.2% | 76.2% (before the last cut) |

- Change in Brier score with the frozen scores-only version: -.0042, 95% interval -.0050 to -.0034; in matches called right
  +0.62 points, +0.33 to +0.92 (events resampled).
- Better in accuracy or Brier in every season from 2022 to 2026, quals and playoffs (2022 playoffs lose 0.2 points of accuracy and gain in Brier).
- 2019, the first season of the chain, is unchanged.
- Through the running app (its own scorecard, all 606 events of 2024-2026, 53,195 matches, no failure): 2026 qualification
  81.27% to 81.90%. The app leaves out matches it shows at exactly 50%, and that database has no penalty points.

## How often it is right when it is sure (2026 qualification, through the app)
| Shown chance | Share of matches | Right |
|---|---|---|
| 90% or more | 44% | 94.5% |
| 80% or more | 62% | 91.2% |
| Everything | 100% | 81.9% |

## Pins (Sven said yes on 2026-12-30)
In `render.yaml` and `deploy/cloud_run/env.yaml`; Render itself is set by hand after the deploy that brings the model file.
`ML_SCORE_RATING_MODEL_VERSION_TAG=v3` and `ML_SCORE_RATING_MODEL_SHA256=cc7ce6320006effa84197f7d8feda6d9004031e796cdc7fd8172db253787e7e0`.
To go back: tag `v2`, sha256 `5d3fcd1ff9d03a50e3c9da063bcbc2cdfcf67e1eba76611d786725fba4a03110`.
Still `not_validated`: 2026 was looked at in earlier work, so 2027 is the first untouched season.

## The website, on a private copy of the app
- **Event days** (`event_day.py`): 13 past events replayed with results released in steps by a stand-in for The Blue
  Alliance, eight requests at once, one outage each. Every result was stored, nothing answered with a server error.
- **Pages:** 15 events, every page kind, phone and laptop, admin, drive team, scout and base roles: no broken page.
- **Odd requests:** 1,106 reads over 79 operations and 250 malformed saves: no server error.
- **Actions in a browser:** accounts, scouting (offline, lost reply, signed out), and a live draft with two people: work.
- **Tests:** backend 3,786 passed, 13 failed; the same 13 fail on the live version (missing files and data here).
- **Fixed:** a database fault at sign-up was reported as "email already used"; report table cut off on phones.
- **Not tested:** the live site itself, the 2027 game, strategy plans with Statbotics data (this copy has none).
