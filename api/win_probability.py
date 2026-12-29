"""The served win probability for one match feature row (the scores-only rating when it is pinned, else the M6/M7
`win_prob_xgb_calibrated` pair): one evaluation, shared by every route that serves it (P7-A3: the pre-match report reuses this, never a route).

The model's output goes through the display rule (`ml.calibration.display.display_probability`), and is gated by
M7's evaluated population (`api.contract.m6m7_unvalidated_reason`). Moved here unchanged from
api.routes.predictions in P7-M7; the predictions goldens (tests/test_phase7_predictions_regression.py) pin the
behaviour.
"""

from __future__ import annotations

from dataclasses import dataclass

from api.contract import (
    CALIBRATION_STATUS_M7_FAILED,
    CALIBRATION_STATUS_RETROSPECTIVE,
    CalibratedWinProbability,
    ServedModelInfo,
    calibrated_win_probability,
    m6m7_unvalidated_reason,
    score_rating_win_probability,
)
from api.ml_loading import ServedModel
from ml.calibration.display import display_probability
from ml.features.assembler import MatchFeatureRow, TeamFeatures
from ml.ratings.score_rating import BoundScoreRating, low_confidence
from ml.validation_scope import score_rating_reason

SCORE_RATING_EVIDENCE = (
    "From team ratings built on match scores. Checked on 2026 after the season: it picked the winner in 80% of 14,807 "
    "qualification matches; the previous model picked 72.5%.")
SCORE_RATING_WARNING = (
    "Not validated: this model has not been tested on the 2027 game. Use it as a guide for single matches, not for a "
    "playoff series or bracket.")


class NoFeatures(Exception):
    """Every team involved has zero real features: no prediction is built from no evidence."""


def team_features_fully_absent(team_features: TeamFeatures) -> bool:
    """True if literally none of a team's optional features are present -- the API-level "no real evidence at all"
    case, distinct from thin-but-real data (which the underlying models already handle gracefully)."""
    return not any((
        team_features.epa_total_present, team_features.epa_auto_present,
        team_features.epa_teleop_present, team_features.epa_endgame_present,
        team_features.average_score_present, team_features.average_auto_points_present,
        team_features.defense_score_present,
        team_features.feeding_score_present,
    ))


def served_model_info(served: ServedModel) -> ServedModelInfo:
    return ServedModelInfo(**served.identity())


@dataclass(frozen=True)
class M6M7Value:
    """One displayed M6/M7 value, with the reason it is outside M7's evaluated population (None when inside)."""

    shown: float
    unvalidated_reason: str | None
    model: ServedModelInfo
    season: int | None = None  # the match's season: decides training_season and the evidence qualifier
    score_rating: bool = False  # from the scores-only rating, not the M6/M7 pair
    few_matches: bool = False  # score rating only: some team has played too little this season (low confidence)

    @property
    def calibration_status(self) -> str:
        return CALIBRATION_STATUS_RETROSPECTIVE if self.score_rating else CALIBRATION_STATUS_M7_FAILED

    def calibrated(self) -> CalibratedWinProbability:
        if self.score_rating:
            return score_rating_win_probability(self.shown, self.unvalidated_reason, self.model,
                                                few_matches=self.few_matches)
        return calibrated_win_probability(self.shown, self.unvalidated_reason, self.model, self.season)


def evaluate_m6m7(served: ServedModel, row: MatchFeatureRow, scope: str) -> M6M7Value:
    """The displayed, gated M6/M7 value for `row` in `scope` (qualification, playoff or unspecified). Raises
    NoFeatures when every team involved has zero real features. A scores-only rating (bound to a database by
    api.ml_loading.bind_score_rating) is evaluated the same way in every scope and is never validated."""
    if isinstance(served.model, BoundScoreRating):
        ratings = [r for side in served.model.match_ratings(row) for r in side]
        if not any(r.seen for r in ratings):  # no team has a match on record: 50% would be a default, not evidence
            raise NoFeatures()
        return M6M7Value(display_probability(served.model.predict_win_prob(row)), score_rating_reason(row.season),
                         served_model_info(served), row.season, score_rating=True, few_matches=low_confidence(ratings))
    teams = (*row.red_teams, *row.blue_teams)
    if teams and all(team_features_fully_absent(team) for team in teams):
        raise NoFeatures()
    shown = display_probability(served.model.predict_win_prob(row))
    return M6M7Value(shown, m6m7_unvalidated_reason(scope, row.red_teams, row.blue_teams, row.season),
                     served_model_info(served), row.season)


__all__ = ["M6M7Value", "NoFeatures", "SCORE_RATING_EVIDENCE", "SCORE_RATING_WARNING", "evaluate_m6m7", "served_model_info", "team_features_fully_absent"]
