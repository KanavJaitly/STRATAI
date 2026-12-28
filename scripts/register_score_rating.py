"""Register the scores-only rating (ml/ratings/score_rating.py) as a pinned model, after re-measuring it.

    python -m scripts.register_score_rating --registry deploy/ml_registry --version-tag v1

The settings below were chosen on 2024 -> 2025 only (.agent/readiness_2027/phase2/scripts/simple_rating.py); the slope
was fitted on the 2024 and 2025 qualification matches. This script reads a database holding the 2024-2026 seasons,
refits the slope and scores 2026 through the code the API serves. It refuses to register when the refit slope differs
from the recorded one by more than 1%, i.e. when the database does not hold the matches the rating was measured on.
Registration is write-once. It prints the pins to configure.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from data.config import Settings
from database.connection import Database, DatabaseConfig
from ml.backtest.metrics import accuracy, brier_score, log_loss
from ml.candidates.win_prob_norm_epa import fit_coefficient
from ml.ratings.score_rating import (
    MATCHES_SQL,
    SCORE_RATING_INPUTS,
    SCORE_RATING_MODEL_TYPE,
    SCORE_RATING_MODEL_VERSION,
    BoundScoreRating,
    ScoreRatingModel,
    ScoreRatingSettings,
)
from ml.registry import model_file_sha256, register_model

RATING_SETTINGS = ScoreRatingSettings(first_season=2024, first_step=0.5, last_step=0.22, step_decay=4, carry=0.7,
                                      slope=2.2033875562817435, playoff_weight=1 / 3, min_scores=20)
FIT_SEASONS, EVALUATION_SEASON = (2024, 2025), 2026
SLOPE_TOLERANCE = 0.01


def decided_qualifications(database: Database, bound: BoundScoreRating) -> dict[int, tuple[list[float], list[bool]]]:
    """Per season: every decided qualification match's red-minus-blue rating just before it, and whether red won."""
    out: dict[int, tuple[list[float], list[bool]]] = {}
    with database.cursor() as cursor:
        cursor.execute(MATCHES_SQL, {"from": RATING_SETTINGS.first_season})
        rows = sorted(cursor.fetchall())
    for season, time, _, red, blue, score_red, score_blue, qualification in rows:
        if not qualification or score_red == score_blue:
            continue
        before = datetime.fromtimestamp(time, timezone.utc)
        edge = (sum(bound.rating(season, t, before).value for t in red)
                - sum(bound.rating(season, t, before).value for t in blue))
        edges, labels = out.setdefault(season, ([], []))
        edges.append(edge)
        labels.append(score_red > score_blue)
    return out


def data_hash(database: Database) -> str:
    """sha256 of the fit seasons' matches, in order."""
    with database.cursor() as cursor:
        cursor.execute(MATCHES_SQL, {"from": RATING_SETTINGS.first_season})
        rows = sorted((r[1], r[2], sorted(r[3]), sorted(r[4]), *r[5:]) for r in cursor.fetchall()
                      if r[0] in FIT_SEASONS)
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def measure(database: Database) -> dict[str, Any]:
    model = ScoreRatingModel(RATING_SETTINGS)
    bound = model.bound(database)
    matches = decided_qualifications(database, bound)
    missing = [s for s in (*FIT_SEASONS, EVALUATION_SEASON) if s not in matches]
    if missing:
        raise SystemExit(f"the database has no decided qualification matches for {missing}")
    slope = fit_coefficient([x for s in FIT_SEASONS for x in matches[s][0]],
                            [y for s in FIT_SEASONS for y in matches[s][1]])
    if abs(slope / RATING_SETTINGS.slope - 1) > SLOPE_TOLERANCE:
        raise SystemExit(f"refit slope {slope:.4f} is not within {SLOPE_TOLERANCE:.0%} of the recorded "
                         f"{RATING_SETTINGS.slope:.4f}: this database does not hold the measured matches")
    edges, labels = matches[EVALUATION_SEASON]
    predicted = [bound.probability([x], []) for x in edges]
    return {"refit_slope": slope, "held_out_2026_qualification_matches": len(edges),
            "held_out_2026_accuracy": accuracy(predicted, labels), "held_out_2026_brier": brier_score(predicted, labels),
            "held_out_2026_log_loss": log_loss(predicted, labels)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--version-tag", default="v1")
    args = parser.parse_args(argv)
    database = Database(DatabaseConfig(Settings().database_url))
    metrics = measure(database)
    register_model(
        ScoreRatingModel(RATING_SETTINGS), registry_dir=args.registry, model_type=SCORE_RATING_MODEL_TYPE,
        model_version=SCORE_RATING_MODEL_VERSION, version_tag=args.version_tag,
        training_dataset_hash=data_hash(database), feature_list=SCORE_RATING_INPUTS,
        created_at=datetime.now(timezone.utc), metrics=metrics,
        provenance={"evaluation_record": ".agent/readiness_2027/phase2/README.md",
                    "settings_chosen_on": "2024 -> 2025", "slope_fitted_on": "2024 and 2025 qualification matches",
                    "status": "not validated for 2027: 2026 is retrospective evidence"})
    print(json.dumps(metrics, indent=2))
    print(f"ML_SCORE_RATING_MODEL_VERSION_TAG={args.version_tag}")
    print(f"ML_SCORE_RATING_MODEL_SHA256={model_file_sha256(args.registry, SCORE_RATING_MODEL_TYPE, args.version_tag)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
