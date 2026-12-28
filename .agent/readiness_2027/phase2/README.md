# Phase 2: model accuracy (2026-12-28)

Working research scripts and their raw output. Nothing here is served. Inputs: raw TBA JSON for 2024-2026
(52,469 usable matches), StratAI's own feature code, StratAI's own EPA engine (Statbotics returned HTTP 500).
Scripts use `/tmp/stratai_backtest` and `/path/to/STRATAI`; set both before running. They run in this order: fetch_tba,
build_frame, predict, simple_rating, score, ranking, playoff_strength; leakage.sh and replay_manual are separate checks.

2026 qualification, all 14,807 matches: served model 72.5% / Brier .1886; recalibrated live EPA 80.2% / .1387;
score-only "simple" rating 80.0% / .1407; simple rating frozen at the start of each event 75.7% / .1630.

- The score-only rating's settings were chosen on 2024-2025 only. 2026 was scored after that, but earlier audits had
  already looked at 2026, so 2027 is the first untouched test.
- The served model was fit on 2024-2025. Its 2025 win-probability row is a refit on 2024 alone; its 2025 ranking rows
  are in-sample.
- UNTESTED: Statbotics' own published pre-match predictions. The live EPA here is StratAI's reproduction.
- The live EPA uses score statistics from all of week 1, so its week-1 numbers are slightly optimistic. The score-only
  rating uses only earlier matches.
- "Before each match" assumes every earlier result was already loaded. The live site does not do that today.
- Draft replays: rules entered by hand (no approved ruleset in the test database) and no EPA loaded.
