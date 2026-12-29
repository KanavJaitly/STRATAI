# The fake 2027 season

A whole invented FRC season played through the real app, to find what breaks before a real one does. The game, its
manual, every robot, score, scouting report and Statbotics number is **FAKE**: written by `scripts/season_sim/`, on the
BIOCORE theme, before anyone outside FIRST had seen the real game. **It says nothing about how accurate StratAI will be
in 2027.** The robots follow rules written by the same hand that wrote the checks.

| File | What it is |
|---|---|
| `scripts/season_sim/game.py` | the season: 60 teams, five district events and the championship, playoffs, drafts, secret robot types, and what TBA and Statbotics would answer at any moment |
| `scripts/season_sim/manual.py` | the fake game manual (PDF; needs `reportlab`, which the app does not use) |
| `scripts/season_sim/servers.py` | the pretend TBA and Statbotics, and the real app pointed at them |
| `scripts/season_sim/run.py`, `team_eleven.py` | the people: they read the manual, scout, open pages, plan matches and draft, over HTTP only |
| `scripts/season_sim/score.py` | marks the app's answers against what the season really was |

## What it covers

Kickoff (manual upload, reading, search, game spec, ruleset approval) and then, at every event: the schedule and results
arriving by themselves, win chances before each match, six scouts sending reports, each role opening pages it may and
may not see, the pre-match report, briefing and plan for every Team 11 match, and the live draft with a wrong entry
undone. Real-life trouble is built in: rookies nobody knows, two scores corrected an hour later, videos added to
matches later, and Statbotics silent until the fourth week.

## Running it

Everything runs on one pretend clock, because the app decides what to refresh from today's date. PostgreSQL and both
programs run under `libfaketime`, reading the offset in seconds from one file, which `run.py` moves forward.

1. A second PostgreSQL started with the same variables as below, holding a copy of a test database named
   `stratai_test_season`. `tests/db_guard.py` refuses any other database.
2. `STATE_DIR/setup.json`: `{"seed": 2027, "veterans": {"<team>": <strength, 0 is average>, ...}}`, 54 teams.
3. In each terminal:

   ```bash
   export LD_PRELOAD=/usr/lib/x86_64-linux-gnu/faketime/libfaketimeMT.so.1 FAKETIME_TIMESTAMP_FILE=/path/clock FAKETIME_NO_CACHE=1 FAKETIME_DONT_FAKE_MONOTONIC=1 FAKETIME_DONT_RESET=1 NO_FAKE_STAT=1
   ```

   ```bash
   python -m scripts.season_sim.servers sources 8300 STATE_DIR
   ```

   ```bash
   LIVE_RESULTS_REFRESH=true API_PORT=8301 python -m scripts.season_sim.servers app http://127.0.0.1:8300
   ```

4. Without the fake clock's variables, but with `SIM_CLOCK`, `SIM_STATE` and `SIM_APP` set:

   ```bash
   python -m scripts.season_sim.run kickoff
   ```

   ```bash
   python -m scripts.season_sim.run 2027sim1
   ```

5. As on the first real weekend, look up the new score fields, then restart the app with `fields` added:

   ```bash
   python -m scripts.check_season_config 2027
   ```

6. The rest, then the marks:

   ```bash
   python -m scripts.season_sim.run 2027sim2 2027sim3 2027sim4 2027sim5 2027simcmp
   ```

   ```bash
   python -m scripts.season_sim.score
   ```

Results of the 2026-12-29 run: `.agent/readiness_2027/season_simulation.md`.
