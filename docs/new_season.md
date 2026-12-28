# Getting ready for a new game

Every value that depends on one season's game is in `data/season_config.py`. This page says how to fill it in.

## What works before anything is filled in

A season marked `new_season=True` with no `breakdown` runs on final scores alone, when the scores-only rating is pinned
(docs/ml_models.md section 14): win chances, event rankings, forecasts, the pre-match report and the live draft. Auto
points are shown as not available, never as 0. Without that rating, pages needing the breakdown answer
`season_not_supported`, as they do for 2023.

## Kickoff day

1. Upload the game manual in the app, then enter and approve the alliance-selection and playoff rules
   (docs/game_manual_manager.md). Do not assume last year's bracket, alliance size or number of picks.
2. In `data/season_config.py`, raise `high_score_warning` if the game can score above it. It only warns.
3. Make the scouting form with a feeding rating and a "played defense: yes or no" column. Then fill in `scouting` from a
   real export of that form. Until then imports for the season are refused.
4. Leave `breakdown` as `None`. TBA publishes the real field names only with real matches.
5. Rehearse on an isolated test database: `python -m scripts.fake_season_2027`. It must report 0 server errors.

## First real matches (week 0, or the first morning of week 1)

1. Sync the event, then run `python -m scripts.check_season_config 2027`. It lists TBA's fields and the ones that add up.
2. Confirm each name in the manual. Fill in `breakdown`, and run it again. Every row must add up; if not, leave it `None`.
3. Run `pytest tests/test_season_config.py`, and update the test that says 2027 is not filled in.

## What carries over from last season, and what starts again

| Item | At the start of the season |
|---|---|
| Scores-only team rating | Carries over 70%, measured on 2024 to 2025. New teams start as unknown |
| How large a score is "normal" | Starts again: it is measured from this season's own matches |
| Average, consistency, reliability, auto points | Start again at every event |
| Defense and feeding ratings | Start again at every event, from scouting only |
| EPA on the team page | Last season's value, named with its event, until this season's exists |
| Strategy odds | Hidden until every team in the match has EPA from this season (Sven, 2026-12-28) |
| Trained models | Not retrained until real 2027 results exist |

## What the three data sources say about 2027 (checked 2026-12-28)

- **The Blue Alliance** already reports 2027 as its current season. Its published API description (3.11.0) lists score
  fields only up to 2025, not even 2026's, so it cannot be relied on for 2027's. Watch the real matches instead.
- **Statbotics** answers HTTP 500, and its public code still has 2026 as the current year.
- **ScoutRadioz** has no public API; its columns are whatever form the team makes.
- **FIRST** calls its 2027 rule previews drafts until the manual comes out on January 9, 2027. Alliance size, match
  format and selection rules for 2027 are not confirmed here.

## Not covered by the config

The EPA engine (`ml/ratings/epa`) has each season's arithmetic written out, copied from Statbotics. It stops at 2026.
A game without two alliances of three robots would need code changes: the predictions refuse such a match.
