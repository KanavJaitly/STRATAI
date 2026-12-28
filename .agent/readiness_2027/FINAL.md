# StratAI for the 2027 season: go / no-go (2026-12-28)

**The code is ready for kickoff. The live site is not: it still runs older code, and nothing here is deployed.**

## 1. Go / no-go

| Area | Test | Result | Evidence | Remaining risk |
|---|---|---|---|---|
| Correct numbers | 2,283 values recalculated from raw TBA for 129 team-events; 165 live values read from screenshots | GO: 0 mismatches | Phase 1 recalculation (its script was not kept in the repository) | EPA not checked against Statbotics (its site returned HTTP 500); real scouting entries not checked |
| No use of future results | Later results changed; earlier predictions compared | GO: 0 earlier values changed | `phase2/leakage.txt` | The live site still has the season-end EPA leak until this code is deployed |
| Win chances and rankings | Backtest on 14,807 matches of 2026 | GO, labelled not validated for 2027 | section 2 | A new game can behave differently |
| Unknown game | Made-up 2027 event through every page, with and without score fields | GO: 0 server errors | `phase3/REHEARSAL.md` | A game that is not 3 against 3 needs code changes |
| Sign-in, roles, security | 115 API operations x 6 identities; 17 sign-in cases | GO: no unexpected access | `phase4/RESULTS.md` | Reset emails UNTESTED |
| Match-day use | Dropped Wi-Fi, server errors, refresh, phone widths, two people drafting | GO after the Phase 5 fixes | `phase5/RESULTS.md` | Real phones, Safari and Firefox UNTESTED |
| Strategy odds | Same odds for AI and human plans | GO; hidden for 2027 until every team in the match has 2027 numbers | Phase 3 | No 2027 strategy odds early in the season |
| Defense and feeding | Come from scouting only | GO | `tests/test_defense_feeding_constraint.py` | In-app reports do not reach team strength, reports or the draft; ScoutRadioz needs the 2027 form |
| Live results during an event | Source faults; open pages update by themselves | **NO-GO**: no always-on sync is set up | `phase4/RESULTS.md` | Results load only when someone runs a sync |
| Hosting | 40 users at 0.1, 0.5 and full CPU | **NO-GO** on 0.1 CPU: rankings take 43 s | `phase4/RESULTS.md` | 1.7 s at 0.5 CPU, measured here and not on a real host |
| Deployment | - | **NO-GO** until approved | - | GitHub access; the order in section 3 |

The backend suite does not exit 0: 3,558 pass and 109 fail or error. All 109 already failed before this work. 78 of the
original 110 come from one library update (scikit-learn 1.10); most of the rest need real data or files on another
computer, and not every one was traced.

**Second pass (2026-12-28), after the Google move was paused:** see `phase6_second_pass.md`. It fixed a kickoff-day
blocker (the 2027 rules worksheet) and explains the failures above.

## 2. Accuracy, before and after

"Before" is the model on the live site. "After" is the scores-only rating in this code. Log loss and Brier: lower is
better.

| 2026 test | Before | After |
|---|---|---|
| Qualification winners right (14,807 matches) | 72.5% | **80.0%** |
| Qualification log loss | 0.577 | **0.434** |
| Qualification Brier | 0.189 | **0.141** |
| Playoff winners right (2,767 matches) | 69.1% | **79.1%** |
| Final-ranking agreement, before the first match (208 events; 1 is perfect) | 0.555 | **0.583** |
| Final-ranking agreement, halfway | 0.610 | **0.727** |
| Final-ranking agreement, before the last match | 0.630 | **0.799** |

- These assume each result is loaded before the next match. With results frozen at the start of the event, qualification
  accuracy is 75.7%. That gap is what live sync is worth.
- The settings were chosen on 2024-2025, but earlier audits had looked at 2026. 2027 is the first untouched test.

## 3. Kickoff checklist

**Before January 7 (the freeze on risky changes), each with approval**
1. Get the code onto GitHub (done 2026-12-28 from Sven's computer; later commits need the same).
2. Choose the host, and set up a sync that stays running during events.
3. Back up Neon. Apply migration 0017 alone if it is missing. Never run `database/migrate.py` on Neon: it would delete
   every account.
4. Deploy the code, check it with `python -m scripts.check_manual_system`, then apply migration 0018 last.
5. Recompute the stored metrics once, so reliability uses the new definition.
6. Replace the TBA key that was shown in a screenshot.

**Kickoff day, January 9 (12:00 PM ET)**
1. Upload the manual. Enter and approve the alliance-selection and playoff rules from it: alliance size, number of picks,
   bracket. Assume nothing from 2026.
2. Confirm the game is two alliances of three robots.
3. In `data/season_config.py`, raise `high_score_warning` if scores can pass it. Leave `breakdown` as `None`.
4. Make the scouting form with a feeding rating and a "played defense: yes or no" column. Fill in `scouting` from a real
   export of it.
5. Run `python -m scripts.fake_season_2027` (must report 0 server errors) and `pytest tests/test_season_config.py`, on a
   test database.

**Retrain or reset**
- Retrain nothing at kickoff. The scores-only rating carries over 70% of last season by itself.
- Averages, consistency, reliability, defense and feeding start again at each event by themselves.

## 4. What only real 2027 data can settle

| Question | Check | When |
|---|---|---|
| TBA's 2027 score field names | `python -m scripts.check_season_config 2027`; every row must add up | Week 0 or the first matches |
| Are win chances accurate in the new game? | Compare stated chances with results. Under about 200 matches is only a hint | After week 1 |
| Does 70% carry-over still fit? | Repeat the Phase 2 backtest on 2027 matches | After weeks 1 and 2 |
| Are defense and feeding ratings consistent? | Two scouts rate the same robots in at least 20 matches | First event |
| Does live sync keep up? | Note the age shown on the page after each match | First event |
| Did the draft advice help? | Compare the saved draft record with the picks and results | First playoffs |

**After the first event (2027njfla, March 5-7):** back up the database; recalculate 20 teams' numbers from TBA by hand;
score every prediction made before its match; list what scouts and the drive team found confusing; fix wrong numbers
first. Do not change model settings from one event.
