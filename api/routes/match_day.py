"""Match-day helpers (2026-12-29, 2026-12-30).

    GET /workspace/scouting/coverage?event_key=...              robots to watch before our next matches (scouting_view)
    GET /workspace/prediction-scorecard?event_key=...[&as_of=]  how often the win chances were right (match_predictions)
    GET /workspace/event-standings?event_key=...                the official qualification standings (team_info)
    GET /workspace/saved-plans?match_key=...                    the plans our coaches saved (strategy_tools or match_plan_view)
"""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from api.contract import error_responses
from api.dependencies import get_database, get_score_rating
from api.errors import ApiError
from api.ml_loading import ServedModel
from api.routes.common import AS_OF_DESCRIPTION, CODE_EVENT_NOT_FOUND, CODE_INVALID_AS_OF, model_not_loaded_error, parse_as_of
from api.session import call, require_permission
from api.win_probability import NoFeatures, evaluate_m6m7
from database.connection import Database, consistent_reads
from ml.strategy.representation import Strategy
from ml.views import prediction_scorecard as cards
from workspaces.match_day import event_standings, saved_plans
from workspaces.scouting_coverage import scouting_coverage
from workspaces.sessions import SessionContext

router = APIRouter(prefix="/workspace", tags=["match day"])


class MatchNameOut(BaseModel):
    match_key: str
    competition_level: str | None
    set_number: int | None
    match_number: int | None


class CoverageMatchOut(MatchNameOut):
    scheduled_time: datetime


class CoverageRobotOut(BaseModel):
    team_number: int
    with_us: bool = Field(description="On our alliance in `our_match`, the first of our next matches it plays in.")
    our_match: str
    matches_watched: int
    defense_ratings: int
    feeding_ratings: int
    short_of: list[Literal["defense", "feeding"]] = Field(description="Roles with too few ratings for a score.")
    watch: bool = Field(description="Still worth watching: short of ratings, and seen in fewer than `matches_needed` matches.")
    watch_in: list[str] = Field(description="Unplayed matches before `our_match` in which it plays.")


class CoverageOut(BaseModel):
    event_key: str
    team_number: int
    next_matches: int
    ratings_needed: int
    matches_needed: int
    robots: list[CoverageRobotOut]
    matches: list[CoverageMatchOut]


class CardSummaryOut(BaseModel):
    matches: int
    right: int
    expected_right: float = Field(description="How many the shown chances themselves say should be right.")


class LeftOutOut(BaseModel):
    even: int
    no_number: int
    tied: int


class CardMatchOut(MatchNameOut):
    favorite: Literal["red", "blue"] | None
    chance: float | None = Field(description="The favorite's shown chance.")
    winner: Literal["red", "blue"] | None
    right: bool | None
    left_out: Literal["even", "no_number", "tied"] | None


class ScorecardOut(BaseModel):
    event_key: str
    as_of: datetime
    all: CardSummaryOut
    strong: CardSummaryOut = Field(description="Favorites shown at 70% or more.")
    close: CardSummaryOut
    left_out: LeftOutOut
    enough_to_judge: bool
    min_to_judge: int
    tuned_on_this_season: bool = Field(description="The model's settings were chosen on this season, so it looks better than it is.")
    matches: list[CardMatchOut]


@router.get("/scouting/coverage", response_model=CoverageOut, summary="Robots our scouts still need to watch before our next matches",
            responses=error_responses({401: ["not_authenticated"], 403: ["permission_denied"], 404: [CODE_EVENT_NOT_FOUND]}))
def get_coverage(event_key: str = Query(min_length=1, max_length=64), database: Database = Depends(get_database),
                 context: SessionContext = Depends(require_permission("scouting_view"))) -> CoverageOut:
    return CoverageOut.model_validate(call(scouting_coverage, database, context, event_key=event_key))


@consistent_reads
def _scorecard(database: Database, served: ServedModel, event_key: str, as_of: datetime) -> tuple[int, dict]:
    with database.cursor() as cursor:
        cursor.execute("SELECT season FROM events WHERE event_key = %s", (event_key,))
        found = cursor.fetchone()
    if found is None:
        raise ApiError(status_code=404, code=CODE_EVENT_NOT_FOUND, message=f"Event '{event_key}' is not known to StratAI.")

    def predict(match: cards.PlayedMatch) -> float | None:
        # The rating reads only these fields of a match's feature row (its STRENGTH_INPUTS).
        red, blue = (tuple(SimpleNamespace(team_number=t) for t in side) for side in (match.red, match.blue))
        row = SimpleNamespace(match_key=match.match_key, event_key=event_key, season=match.season,
                              as_of=match.scheduled_time, red_teams=red, blue_teams=blue)
        try:
            return evaluate_m6m7(served, row, "unspecified").shown
        except NoFeatures:
            return None

    return found[0], cards.scorecard(cards.played_matches(database, event_key, as_of), predict)


@router.get("/prediction-scorecard", response_model=ScorecardOut, summary="How often the win chances were right at an event so far",
            responses=error_responses({401: ["not_authenticated"], 403: ["permission_denied"],
                                       404: [CODE_EVENT_NOT_FOUND, "model_not_loaded"], 422: [CODE_INVALID_AS_OF]}))
def get_scorecard(event_key: str = Query(min_length=1, max_length=64),
                  as_of: str | None = Query(default=None, description=AS_OF_DESCRIPTION),
                  database: Database = Depends(get_database),
                  context: SessionContext = Depends(require_permission("match_predictions")),
                  score_rating: ServedModel | None = Depends(get_score_rating)) -> ScorecardOut:
    if score_rating is None:  # only the rating that serves the win chances is scored, never another model in its place
        raise model_not_loaded_error("score_rating")
    when = parse_as_of(as_of)
    season, card = _scorecard(database, score_rating, event_key, when)
    return ScorecardOut(event_key=event_key, as_of=when, min_to_judge=cards.MIN_TO_JUDGE,
                        tuned_on_this_season=season <= cards.TUNED_THROUGH, **card)


class StandingOut(BaseModel):
    team_number: int
    rank: int
    wins: int | None
    losses: int | None
    ties: int | None
    matches_played: int | None
    ranking_score: float | None = Field(description="Average ranking points per match, when The Blue Alliance gives it.")


class StandingsOut(BaseModel):
    event_key: str
    stored_at: datetime | None = Field(description="When StratAI last stored a changed ranking; null without one.")
    teams: list[StandingOut]


@router.get("/event-standings", response_model=StandingsOut, summary="The official qualification standings of an event",
            responses=error_responses({401: ["not_authenticated"], 403: ["permission_denied"], 404: [CODE_EVENT_NOT_FOUND]}))
def get_standings(event_key: str = Query(min_length=1, max_length=64), database: Database = Depends(get_database),
                  context: SessionContext = Depends(require_permission("team_info"))) -> StandingsOut:
    return StandingsOut.model_validate(call(event_standings, database, context, event_key=event_key))


class SavedPlanOut(BaseModel):
    side: Literal["red", "blue"]
    author: str
    saved_at: datetime | None
    strategy: Strategy


class SavedPlansOut(BaseModel):
    match_key: str
    plans: list[SavedPlanOut] = Field(description="The newest plan saved for each alliance, if any.")


@router.get("/saved-plans", response_model=SavedPlansOut, summary="The newest plan our coaches saved for each alliance of a match",
            responses=error_responses({401: ["not_authenticated"], 403: ["permission_denied"], 404: ["match_not_found"]}))
def get_saved_plans(match_key: str = Query(min_length=1, max_length=64), database: Database = Depends(get_database),
                    context: SessionContext = Depends(require_permission("strategy_tools", "match_plan_view"))) -> SavedPlansOut:
    return SavedPlansOut.model_validate(call(saved_plans, database, context, match_key=match_key))
