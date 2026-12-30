"""Register version 2 or 3 of the scores-only rating (ml/ratings/team_strength.py) as a pinned model, after measuring it.

    python -m scripts.register_team_strength --matches DIR --registry deploy/ml_registry --version-tag v2|v3

DIR holds TBA's raw answers: events_YEAR.json and EVENT_matches.json for 2019 and 2022-2026 (fetched by
.agent/readiness_2027/phase2/scripts/fetch_tba.py). The settings were chosen on 2022-2025; the two sharpness numbers
are fitted on the same seasons here. Version 3 adds the `Correction`, fitted on 2019 and 2022-2025. The script replays every season through the code the API serves, scores them, and
stores the strengths each season from 2024 on starts from. Registration is write-once. It prints the pins.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections.abc import Iterator
from dataclasses import astuple, replace
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from ml.backtest.metrics import accuracy, brier_score, log_loss
from ml.ratings.score_rating import SCORE_RATING_MODEL_TYPE
from ml.ratings.team_strength import (
    CORRECTED_MODEL_VERSION,
    STRENGTH_INPUTS,
    STRENGTH_MODEL_VERSION,
    BoundStrength,
    Correction,
    SeasonStart,
    SeasonStrengths,
    StrengthMatch,
    StrengthSettings,
    StrengthStore,
    TeamStrengthModel,
    next_season,
    signals,
)
from ml.registry import model_file_sha256, register_model

SEASONS, FIT_SEASONS, FIRST_STORED = (2019, 2022, 2023, 2024, 2025, 2026), (2022, 2023, 2024, 2025), 2024
CORRECTION_SEASONS, MATCHES_CAP, SHRINK = (2019, 2022, 2023, 2024, 2025), 25, 500.0  # .agent/readiness_2027/overnight
SETTINGS = StrengthSettings(
    veteran_variance=0.15861, new_team_variance=0.16794, new_team_value=-0.41832, carry=0.91679, noise=0.47014, match_drift=0.00014202, event_drift=0.042517,
    score_half_life=7200.7, playoff_noise=2.1733, alliance_correlation=0.13088, mean_share=0.47911, min_scores=20, foul_share=0.81485,
    outlier_limit=6.1613, sharpness=1.0, playoff_sharpness=1.0)  # both sharpness numbers are fitted below


def read_season(folder: Path, season: int) -> list[StrengthMatch]:
    out = []
    for event in json.loads((folder / f"events_{season}.json").read_text()):
        path = folder / f"{event['key']}_matches.json"
        if event["event_type"] not in range(6) or not path.exists():  # official events only
            continue
        for match in json.loads(path.read_text()):
            red, blue = match["alliances"]["red"], match["alliances"]["blue"]
            time = match.get("time") or match.get("predicted_time")
            if not time or min(-1 if a["score"] is None else a["score"] for a in (red, blue)) < 0 or not red["team_keys"]:
                continue
            fouls = [((match.get("score_breakdown") or {}).get(c) or {}).get("foulPoints") or 0 for c in ("red", "blue")]
            teams = [tuple(int("".join(ch for ch in k[3:] if ch.isdigit())) for k in a["team_keys"]) for a in (red, blue)]
            out.append(StrengthMatch(float(time), match["key"], event["key"], *teams, red["score"], blue["score"], *fouls,
                                     match["comp_level"] == "qm"))
    return sorted(out, key=lambda m: (m.time, m.key))


def predictions(bound: BoundStrength, season: int) -> Iterator[tuple[StrengthMatch, float, float, bool]]:
    """Each decided match: (match, strength difference over its uncertainty, P(red), whether red won), before it."""
    for m in bound._season(season)[1].matches:
        if m.score_red == m.score_blue:
            continue
        before = datetime.fromtimestamp(m.time, timezone.utc)
        red, blue = ([bound.rating(season, t, before) for t in teams] for teams in (m.red, m.blue))
        p = bound.probability(red, blue, event=m.event, qualification=m.qualification)
        yield m, _edge(bound, red, blue, m.event), p, m.score_red > m.score_blue


def _edge(bound: BoundStrength, red: list, blue: list, event: str) -> float:
    s, teams = bound.settings, [*red, *blue]
    moved = sum(1 for t in teams if t.event not in (None, event))
    noise = 2 * s.noise * (1 - s.alliance_correlation)
    return (sum(t.value for t in red) - sum(t.value for t in blue)) / math.sqrt(
        sum(t.variance for t in teams) + moved * s.event_drift + noise)


def fit_correction(bound: BoundStrength) -> Correction:
    """Ridge logistic regression without an intercept on qualification matches (Newton's method; one minimum)."""
    rows, won = [], []
    for season in CORRECTION_SEASONS:
        for m, _, _, red_won in predictions(bound, season):
            if m.qualification:
                before = datetime.fromtimestamp(m.time, timezone.utc)
                red, blue = ([bound.rating(season, t, before) for t in teams] for teams in (m.red, m.blue))
                rows.append(signals(bound.settings.sharpness * _edge(bound, red, blue, m.event), red, blue, MATCHES_CAP))
                won.append(red_won)
    x, y = np.array(rows), np.array(won, dtype=float)
    scale = x.std(axis=0)
    x, weights = x / scale, np.zeros(x.shape[1])
    for _ in range(50):
        p = 1 / (1 + np.exp(-x @ weights))
        step = np.linalg.solve((x.T * (p * (1 - p))) @ x + SHRINK * np.eye(len(weights)), x.T @ (y - p) - SHRINK * weights)
        weights += step
        if np.abs(step).max() < 1e-10:
            break
    return Correction(*(round(float(w), 5) for w in weights / scale), matches_cap=MATCHES_CAP)


def fit_sharpness(edges: list[float], won: list[bool]) -> float:
    x, y = np.array(edges), np.array(won, dtype=float)
    low, high = 0.3, 3.0
    loss = lambda t: -np.mean([math.log(min(max(0.5 * math.erfc(-(t * a if b else -t * a) / math.sqrt(2)), 1e-9), 1))  # noqa: E731
                               for a, b in zip(x, y)])
    for _ in range(25):  # golden section; the loss has one minimum
        a, b = high - 0.618034 * (high - low), low + 0.618034 * (high - low)
        low, high = (low, b) if loss(a) < loss(b) else (a, high)
    return round((low + high) / 2, 4)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--matches", type=Path, required=True)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--version-tag", choices=("v2", "v3"), required=True)
    args = parser.parse_args(argv)
    starts, replayed, final, digest = {}, {}, {}, hashlib.sha256()
    through = -math.inf
    for season in SEASONS:
        matches = read_season(args.matches, season)
        digest.update(json.dumps([astuple(m) for m in matches]).encode())
        starts[season] = SeasonStart(through, next_season(SETTINGS, final))
        replayed[season] = SeasonStrengths(SETTINGS, matches, starts[season].teams)
        final, through = replayed[season].final(), replayed[season].through()
    starts[SEASONS[-1] + 1] = SeasonStart(through, next_season(SETTINGS, final))

    def bound(settings: StrengthSettings, correction: Correction | None = None) -> BoundStrength:
        return BoundStrength(StrengthStore(settings, starts, correction), None, {s: (starts[s], replayed[s]) for s in SEASONS})

    scored = {s: list(predictions(bound(SETTINGS), s)) for s in SEASONS}
    fitted = {level: fit_sharpness([e for s in FIT_SEASONS for m, e, _, _ in scored[s] if m.qualification is level],
                                   [w for s in FIT_SEASONS for m, _, _, w in scored[s] if m.qualification is level])
              for level in (True, False)}
    settings = replace(SETTINGS, sharpness=fitted[True], playoff_sharpness=fitted[False])
    metrics: dict[str, float | None] = {}
    correction = fit_correction(bound(settings)) if args.version_tag == "v3" else None
    served = bound(settings, correction)
    for season in SEASONS:
        rows = list(predictions(served, season))
        for name, level in (("qualification", True), ("playoff", False)):
            p, won = zip(*((p, w) for m, _, p, w in rows if m.qualification is level))
            metrics |= {f"{season}_{name}_matches": len(p), f"{season}_{name}_accuracy": accuracy(p, won),
                        f"{season}_{name}_brier": brier_score(p, won), f"{season}_{name}_log_loss": log_loss(p, won)}
    model = TeamStrengthModel(settings, {s: start for s, start in starts.items() if s >= FIRST_STORED}, correction)
    register_model(
        model, registry_dir=args.registry, model_type=SCORE_RATING_MODEL_TYPE,
        model_version=CORRECTED_MODEL_VERSION if correction else STRENGTH_MODEL_VERSION,
        version_tag=args.version_tag, training_dataset_hash=digest.hexdigest(), feature_list=STRENGTH_INPUTS,
        created_at=datetime.now(timezone.utc), metrics=metrics,
        provenance={"evaluation_record": ".agent/readiness_2027/overnight/README.md" if correction
                    else ".agent/readiness_2027/phase2/team_strength.md",
                    "settings_chosen_on": "2022 to 2025", "sharpness_fitted_on": "2022 to 2025",
                    "not_used_for_choosing": "2026" if correction else "2019 and 2026",
                    "status": "not validated for 2027: every measured season is retrospective evidence"})
    print(json.dumps({"sharpness": fitted, **metrics}, indent=1))
    print(f"ML_SCORE_RATING_MODEL_VERSION_TAG={args.version_tag}")
    print(f"ML_SCORE_RATING_MODEL_SHA256={model_file_sha256(args.registry, SCORE_RATING_MODEL_TYPE, args.version_tag)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
