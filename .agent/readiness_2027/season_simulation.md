# The simulated 2027 season: results (2026-12-29)

How it works: `docs/season_simulation.md`. An invented game and manual, real team numbers with **abilities drawn at random**,
six events, 445 predicted matches, on `stratai_test_season` only. Final run: season 4, with match predictions v2.
It shows whether the app works through a season. It says nothing about accuracy on a real game.

| Check | Season 3 (v1) | Season 4 (v2) |
|---|---|---|
| Problems / server errors | 0 / 0 | 0 / 0 |
| Permission tries that went wrong | 0 of 220 | 0 of 220 |
| Winner right (441 matches with a number) | 72% | 71% |
| Brier (lower is better) | .187 | .187 |
| First event only: right, Brier | 62%, .247 | 57%, .283 |
| When it said 80-90% / 90-100% | 74% / 90% | 79% / 92% |
| Robot types right, of those named | 90 of 102 | 91 of 102 |
| Match reports and briefings for Team 11 | 36 of 36 | 36 of 36 |
| Team 11 matches with a strategy plan | 21 of 36 | 21 of 36 |

- The truly stronger side won 79% of matches, so that is about the most any prediction could get here.
- **v2 did not help here.** It leans on how each real team did in 2026, and this game's abilities ignore that. The first
  event suffers most. On real matches it is better than v1 (`phase2/team_strength.md`); those are the numbers to trust.
- Plans are missing at the first event and in playoffs by design (no Statbotics numbers yet; no playoff model).
- Strategy odds at the championship: 66 matches, 74% right, Brier .150; both sides always add to 1; the AI's plan never
  got better odds than the basic one, and every plan was "all three score".
- Defense and feeding ideas (`workspaces/role_ideas.py`), one event, 36 alliances: 19 ideas, each naming a robot built
  for that role. Most other times there were too few scout ratings, above all for feeding.
- Slow answers (up to 11 s) come from the fake clock when several requests arrive at once. On the normal clock the
  slowest answer in 38 page views was 1.4 s.

**Backend suite with v2:** 3,736 passed, 64 skipped, 1 xfailed, 13 failed and 14 errors: the same 27 names as before the
changes, 0 new. It does not pass as a whole. The defense and feeding tests were written after it started and ran apart, passing.
**Frontend:** 351 passed, 1 skipped. **Browser:** 38 page views, desktop and phone, no errors.

Not tested: signed-in use of the live site, real phones, a real event.
