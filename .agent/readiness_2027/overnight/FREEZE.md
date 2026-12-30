# Choice frozen before 2026 is scored (2026-12-30)

Picked on 2022-2025 qualification matches only, each season called by a model trained on earlier seasons.
- **Primary:** `compact+z_pl`, linear, C = 0.002 (`scripts/final_round.py`). Needs score, penalty, auto and endgame points.
- **Fallback:** `core`, linear, C = 0.002. Needs scores and penalties only, so it works on a new game at once.
- Trained on 2019 and 2022-2025, scored once on 2026. Worth offering only if accuracy rises, the Brier score falls, and
  the 95% interval (events resampled) of the Brier change is below zero.
- Playoffs keep today's formula unless the same rule is met there.
2026 was looked at in earlier work, so 2027 is still the first untouched season.
