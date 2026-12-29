# Version 2 of the scores-only rating: how it was chosen and measured (2026-12-29)

Asked for by Sven Morais ("get match prediction percent up"). Code: `ml/ratings/team_strength.py`; registration:
`scripts/register_team_strength.py`; research scripts: `scripts/team_strength/`. Data: TBA's raw matches for 2019 and
2022-2026 (102,178 official matches with a score, every one with a score breakdown). The invented season was never used.

**Protocol.** Settings were tuned on 2022-2025 qualification matches (log loss). 2026 and 2019 were scored after the
settings were frozen. 2026 had been looked at in earlier audits, so 2027 remains the first untouched test. The two
sharpness numbers (qualification, playoff) are fitted on 2022-2025.

| Qualification matches | Version 1: right / Brier | Version 2: right / Brier |
|---|---|---|
| 2022 (tuning) | 77.2% / .1523 | 78.1% / .1488 |
| 2023 (tuning) | 76.4% / .1554 | 77.4% / .1514 |
| 2024 (tuning) | 76.6% / .1574 | 77.4% / .1536 |
| 2025 (tuning) | 77.9% / .1501 | 78.5% / .1462 |
| **2026 (not tuned on)** | **79.85% / .1414** | **80.27% / .1382** |
| **2019 (not tuned on)** | **71.7% / .1852** | **72.4% / .1797** |

- 2026 gain in matches called right: +0.42 points, 95% interval +0.06 to +0.79 (events resampled). A small, real gain.
- The 2019 row comes from the research code, which calls an exact 50% for blue. The registered metric calls it for red
  and gives 71.4%: in 2019, the first season of the chain, many first matches are exact 50%. Same Brier score.
- Version 1 here starts from 2019, so its 2024 row is better than on the live site, which starts in 2024.
- Playoffs 2022-2025: 75.9% to 76.2%, Brier .1620 to .1600.
- Event ranking order (Spearman with final rank, 2026, 208 events): .576/.740/.809 to .584/.755/.812 before, halfway and
  at the end.

**Are the chances honest?** 2026, version 1, how often the favoured side won when the app said 50-60 / 60-70 / 70-80 /
80-90 / 90-100%: 56 / 70 / 78 / 86 / 95%. Version 2: 55 / 68 / 76 / 84 / 95%. In teams' first three matches, version 2:
54 / 63 / 74 / 83 / 94%. So the overconfidence seen in the invented season is a property of that invented game (its luck
is larger than a real game's), and no formula was changed for it.

**What made the difference.** Taking out most (81%) of the penalty points gained about as much as the better filter.
**Tried and left out:** rating auto separately, blending version 1 back in, a faster-moving copy (no gain when each
tuning season was left out in turn); dropping the covariances (loses about half the gain).

**Speed.** One processor limited to 10%, local database: a win chance 1.2-1.8 s in both versions, three at once 5-6 s;
the first look at a past season 14 s against 11 s. New results replay from the first changed match only.

**Not tested:** the 2027 game; Render itself; Statbotics' own published predictions.
