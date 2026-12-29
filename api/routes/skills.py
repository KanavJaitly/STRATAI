"""The skills graph: six skills of every team at an event, compared with the other teams there (workspaces/skills.py),
and what type of robot each one seems to be (workspaces/robot_types.py),
and who could defend or feed in one match (workspaces/role_ideas.py).

    GET /workspace/skills?event_key=...[&as_of=...]
    GET /workspace/robot-types?event_key=...[&as_of=...]
    GET /workspace/role-ideas?match_key=...&side=red|blue

Needs `team_analytics`. A team's own scouting is used only for members who may read it (`scouting_view`); for others the
corners that rest on it say so. The robot types and role ideas rest on it throughout, so they need `scouting_view`.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from api.contract import error_responses
from api.dependencies import get_database, get_epa_source, get_score_rating
from api.ml_loading import ServedEpaSource, ServedModel
from api.routes.common import (
    AS_OF_DESCRIPTION,
    CODE_EPA_SOURCE_INCOMPLETE,
    CODE_EPA_SOURCE_NOT_LOADED,
    CODE_EPA_SOURCE_PENDING,
    CODE_EVENT_NOT_FOUND,
    CODE_INVALID_AS_OF,
    epa_source_incomplete_error,
    parse_as_of,
    require_epa_source,
)
from api.session import call, require_permission
from database.connection import Database
from ml.ratings.statbotics_primary import SilentFallbackError
from workspaces import role_ideas, robot_types, skills
from workspaces.sessions import SessionContext

router = APIRouter(prefix="/workspace", tags=["team scouting"])

Skill = Literal["scoring", "auto", "endgame", "defense", "feeding", "consistency"]


class SkillOut(BaseModel):
    standing: float | None = Field(description="The share of the event's other teams with a value that this team beats, "
                                               "0 to 100 (a tie counts half); null with `missing` saying why.")
    value: float | None = Field(description="The value behind it, in its source's own unit.")
    n: int | None = Field(description="Matches or scouting reports behind the value, when the source counts them.")
    missing: Literal["no_value", "too_few_reports", "too_few_teams", "not_scouted", "scouting_not_visible_to_you"] | None


class SkillSourceOut(BaseModel):
    skill: Skill
    source: Literal["epa", "score_rating", "event_scores", "own_scouts", "shared_scouting"] | None = Field(
        description="Where this skill's values come from: one source for the whole event.")
    teams_with_a_value: int


class TeamSkillsOut(BaseModel):
    team_number: int
    skills: dict[Skill, SkillOut]


class EventSkillsOut(BaseModel):
    event_key: str
    as_of: datetime
    season: int
    game: str | None
    compared_with: Literal["event"]
    min_teams: int = Field(description="With fewer teams than this having a value, no standing is given.")
    skills: list[SkillSourceOut]
    teams: list[TeamSkillsOut]


RobotType = Literal["scorer", "auto", "climber", "defender", "feeder", "all_round", "developing"]


class TeamTypeOut(BaseModel):
    team_number: int
    type: RobotType | None
    sure: bool = Field(description="False when the call was close or rests on few matches.")
    missing: Literal["too_few_matches", "skill_missing"] | None = Field(description="Why there is no type.")
    matches_watched: int
    matches_defended: int = Field(description="Watched matches in which a scout rated its defense 2 or higher.")
    matches_fed: int


class TypeResultOut(BaseModel):
    type: RobotType
    teams: int
    matches_played: int = Field(description="Qualification matches so far, added up over the type's teams.")
    matches_won: int


class RobotTypesOut(BaseModel):
    event_key: str
    as_of: datetime
    validation_status: Literal["not_validated"]
    min_matches: int
    teams: list[TeamTypeOut]
    types: list[TypeResultOut]


_RESPONSES = error_responses({401: ["not_authenticated"], 403: ["permission_denied"],
                              404: [CODE_EVENT_NOT_FOUND, CODE_EPA_SOURCE_NOT_LOADED, "model_not_loaded"],
                              422: [CODE_INVALID_AS_OF, CODE_EPA_SOURCE_INCOMPLETE, CODE_EPA_SOURCE_PENDING]})


class Inputs:
    """What both routes read: one event as of one moment, with the served ratings."""

    def __init__(self, event_key: str = Query(min_length=1, max_length=64),
                 as_of: str | None = Query(default=None, description=AS_OF_DESCRIPTION),
                 epa_source: ServedEpaSource | None = Depends(get_epa_source),
                 score_rating: ServedModel | None = Depends(get_score_rating)) -> None:
        self.event_key, self.as_of, self.epa_source, self.score_rating = event_key, as_of, epa_source, score_rating

    def run(self, work: Any, database: Database, context: SessionContext) -> dict[str, Any]:
        when, rating = parse_as_of(self.as_of), self.score_rating
        try:
            return call(work, database, context, event_key=self.event_key, as_of=when,
                        epa_provider=require_epa_source(self.epa_source).provider,
                        score_rating=None if rating is None else lambda season, team: rating.model.rating(season, team, when))
        except SilentFallbackError as exc:
            raise epa_source_incomplete_error(exc) from exc


@router.get("/skills", response_model=EventSkillsOut, summary="Six skills of every team at an event, compared with each other",
            responses=_RESPONSES)
def get_skills(database: Database = Depends(get_database),
               context: SessionContext = Depends(require_permission("team_analytics")),
               inputs: Inputs = Depends()) -> EventSkillsOut:
    return EventSkillsOut.model_validate(inputs.run(skills.event_skills, database, context))


@router.get("/robot-types", response_model=RobotTypesOut, responses=_RESPONSES,
            summary="What type of robot each team at an event seems to be, from this team's scouting (not proven yet)")
def get_robot_types(database: Database = Depends(get_database),
                    context: SessionContext = Depends(require_permission("scouting_view")),
                    inputs: Inputs = Depends()) -> RobotTypesOut:
    return RobotTypesOut.model_validate(inputs.run(robot_types.event_robot_types, database, context))


class RoleIdeaOut(BaseModel):
    role: Literal["defense", "feeding"]
    team_number: int | None = Field(description="The robot that could take the role; null with `missing` saying why not.")
    target_team_number: int | None = Field(description="The opponent to defend, or the partner to feed.")
    rating: float | None = Field(description="The robot's median scout rating in this role, 0 to 5.")
    reports: int | None
    missing: Literal["not_enough_scouting", "nobody_rated_high_enough", "scoring_unknown", "better_off_scoring",
                     "only_robot_has_the_other_role"] | None
    watch_more: list[int] = Field(description="Without an idea: this side's robots with too few ratings in the role.")


class RoleIdeasOut(BaseModel):
    match_key: str
    event_key: str
    side: Literal["red", "blue"]
    as_of: datetime
    validation_status: Literal["not_validated"]
    min_rating: float
    ideas: list[RoleIdeaOut]


@router.get("/role-ideas", response_model=RoleIdeasOut,
            summary="Who could defend or feed in one match, from this team's scouting (no odds; not proven yet)",
            responses=error_responses({401: ["not_authenticated"], 403: ["permission_denied"],
                                       404: ["match_not_found", CODE_EPA_SOURCE_NOT_LOADED, "model_not_loaded"],
                                       422: ["invalid_input", CODE_EPA_SOURCE_INCOMPLETE, CODE_EPA_SOURCE_PENDING]}))
def get_role_ideas(match_key: str = Query(min_length=1, max_length=64), side: Literal["red", "blue"] = Query(),
                   database: Database = Depends(get_database),
                   context: SessionContext = Depends(require_permission("scouting_view")),
                   epa_source: ServedEpaSource | None = Depends(get_epa_source),
                   score_rating: ServedModel | None = Depends(get_score_rating)) -> RoleIdeasOut:
    try:
        return RoleIdeasOut.model_validate(call(
            role_ideas.match_role_ideas, database, context, match_key=match_key, side=side, now=datetime.now(timezone.utc),
            epa_provider=require_epa_source(epa_source).provider,
            score_rating=None if score_rating is None else score_rating.model.rating))
    except SilentFallbackError as exc:
        raise epa_source_incomplete_error(exc) from exc
