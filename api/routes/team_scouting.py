"""A team's private scouting: match assignments, scouting reports and the team's own scouting summary.

Thin HTTP wrappers over workspaces.scouting. Everything is private to the caller's workspace; nothing here reads
or writes the shared scouting_observations table or the public team_metrics (see workspaces.scouting).

Error codes: `not_authenticated` (401), `permission_denied`, `workspace_not_verified`, `not_your_assignment`,
`csrf_check_failed` (403), `match_not_found`, `member_not_found`, `assignment_not_found`, `event_not_found`,
`photo_not_found` (404), `assignment_exists`, `assignment_cancelled`, `photo_limit_reached`, `photo_storage_full` (409), `invalid_input` and `validation_error` (422).
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr

from api.contract import error_responses
from api.dependencies import get_database
from api.session import call, require_csrf, require_session
from database.connection import Database
from workspaces import pit_scouting, scouting, scouting_forms
from workspaces.sessions import SessionContext

router = APIRouter(prefix="/workspace/scouting", tags=["team scouting"])

_READ = {401: ["not_authenticated"], 403: ["permission_denied"]}


# StrictBool first: a yes/no answer must not become the number 1.
Answer = StrictBool | StrictInt | StrictFloat | StrictStr | None


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AssignmentBody(_Body):
    match_key: str = Field(max_length=64)
    team_number: int
    membership_id: int = Field(ge=1)


class ReportBody(_Body):
    match_key: str = Field(max_length=64)
    team_number: int
    defense_rating: int | None = None
    feeding_rating: int | None = None
    notes: str | None = Field(default=None, max_length=4000)
    assignment_id: int | None = Field(default=None, ge=1)
    form_id: int | None = Field(default=None, ge=1)
    answers: dict[str, Answer] = Field(default_factory=dict, max_length=scouting_forms.MAX_QUESTIONS)
    client_id: UUID | None = None


class QuestionBody(_Body):
    id: str | None = Field(default=None, min_length=1, max_length=32)
    label: str = Field(max_length=400)
    type: Literal["number", "rating", "yes_no", "choice", "text"]
    required: bool = False
    options: list[str] | None = Field(default=None, max_length=50)


class FormBody(_Body):
    kind: Literal["match", "pit"]
    questions: list[QuestionBody] = Field(max_length=100)
    based_on: int | None = Field(default=None, description="The form_id that was edited")


class PitReportBody(_Body):
    event_key: str = Field(max_length=64)
    team_number: int = Field(ge=1, le=99999999)
    form_id: int | None = Field(default=None, ge=1)
    answers: dict[str, Answer] = Field(default_factory=dict, max_length=scouting_forms.MAX_QUESTIONS)
    notes: str | None = Field(default=None, max_length=4000)
    client_id: UUID | None = None


class PhotoBody(_Body):
    event_key: str = Field(max_length=64)
    team_number: int = Field(ge=1, le=99999999)
    image_base64: str = Field(max_length=1_000_000)
    client_id: UUID | None = None


@router.get("/scouts", summary="The active members an assignment can name (names and roles only)",
            responses=error_responses(_READ, validates_input=False))
def get_scouts(database: Database = Depends(get_database),
               context: SessionContext = Depends(require_session)) -> Any:
    return call(scouting.list_scouts, database, context)


@router.get("/assignments", summary="Scouting assignments: your own (mine=true) or the whole team's",
            responses=error_responses(_READ))
def get_assignments(mine: bool = Query(default=True), event_key: str | None = Query(default=None, max_length=64),
                    include_closed: bool = Query(default=False), database: Database = Depends(get_database),
                    context: SessionContext = Depends(require_session)) -> Any:
    return call(scouting.list_assignments, database, context, mine=mine, event_key=event_key,
                include_closed=include_closed)


@router.post("/assignments", status_code=HTTPStatus.CREATED, dependencies=[Depends(require_csrf)],
             summary="Assign a member to scout one team in one match",
             responses=error_responses({401: ["not_authenticated"],
                                        403: ["permission_denied", "workspace_not_verified", "csrf_check_failed"],
                                        404: ["match_not_found", "member_not_found"], 409: ["assignment_exists"],
                                        422: ["invalid_input"]}))
def post_assignment(body: AssignmentBody, database: Database = Depends(get_database),
                    context: SessionContext = Depends(require_session)) -> Any:
    return call(scouting.create_assignment, database, context, match_key=body.match_key,
                team_number=body.team_number, membership_id=body.membership_id)


@router.post("/assignments/{assignment_id}/cancel", dependencies=[Depends(require_csrf)],
             summary="Cancel an open assignment",
             responses=error_responses({401: ["not_authenticated"], 403: ["permission_denied", "csrf_check_failed"],
                                        404: ["assignment_not_found"]}))
def cancel_assignment(assignment_id: int = Path(ge=1), database: Database = Depends(get_database),
                      context: SessionContext = Depends(require_session)) -> Any:
    call(scouting.cancel_assignment, database, context, assignment_id)
    return {"assignment_id": assignment_id, "status": "cancelled"}


@router.get("/reports", summary="Scouting reports: your own (mine=true) or the whole team's",
            responses=error_responses(_READ))
def get_reports(mine: bool = Query(default=True), event_key: str | None = Query(default=None, max_length=64),
                team_number: int | None = Query(default=None), limit: int = Query(default=200, ge=1, le=1000),
                database: Database = Depends(get_database),
                context: SessionContext = Depends(require_session)) -> Any:
    return call(scouting.list_reports, database, context, mine=mine, event_key=event_key, team_number=team_number,
                limit=limit)


@router.post("/reports", status_code=HTTPStatus.CREATED, dependencies=[Depends(require_csrf)],
             summary="Submit a scouting report (private to your team)",
             responses=error_responses({401: ["not_authenticated"],
                                        403: ["permission_denied", "workspace_not_verified", "not_your_assignment",
                                              "csrf_check_failed"],
                                        404: ["match_not_found", "assignment_not_found"],
                                        409: ["assignment_cancelled"], 422: ["invalid_input"]}))
def post_report(body: ReportBody, database: Database = Depends(get_database),
                context: SessionContext = Depends(require_session)) -> Any:
    return call(scouting.submit_report, database, context, match_key=body.match_key, team_number=body.team_number,
                defense_rating=body.defense_rating, feeding_rating=body.feeding_rating, notes=body.notes,
                assignment_id=body.assignment_id, form_id=body.form_id, answers=body.answers, client_id=body.client_id)


@router.get("/summary", summary="Your team's own defense/feeding profile of each team it scouted at an event",
            responses=error_responses({**_READ, 404: ["event_not_found"]}))
def get_summary(event_key: str = Query(max_length=64), database: Database = Depends(get_database),
                context: SessionContext = Depends(require_session)) -> Any:
    return call(scouting.scouting_summary, database, context, event_key=event_key)


@router.get("/teams", summary="Everything your team recorded about up to six robots at an event",
            responses=error_responses({**_READ, 404: ["event_not_found"], 422: ["invalid_input"]}))
def get_team_notebook(event_key: str = Query(max_length=64), team: list[int] = Query(default=[], max_length=20),
                      database: Database = Depends(get_database),
                      context: SessionContext = Depends(require_session)) -> Any:
    return call(scouting.team_notebook, database, context, event_key=event_key, teams=team)


# --- the team's own form --------------------------------------------------------------------------------------


@router.get("/forms", summary="The questions of your team's match and pit forms",
            responses=error_responses(_READ, validates_input=False))
def get_forms(database: Database = Depends(get_database), context: SessionContext = Depends(require_session)) -> Any:
    return call(scouting_forms.get_forms, database, context)


@router.post("/forms", status_code=HTTPStatus.CREATED, dependencies=[Depends(require_csrf)],
             summary="Save a new version of the match or pit form (administrators)",
             responses=error_responses({401: ["not_authenticated"], 403: ["permission_denied", "csrf_check_failed"],
                                        422: ["invalid_input"]}))
def post_form(body: FormBody, database: Database = Depends(get_database),
              context: SessionContext = Depends(require_session)) -> Any:
    return call(scouting_forms.save_form, database, context, kind=body.kind, based_on=body.based_on,
                questions=[q.model_dump(exclude_none=True) for q in body.questions])


# --- pit scouting ---------------------------------------------------------------------------------------------

_PIT_WRITE = {401: ["not_authenticated"], 403: ["permission_denied", "workspace_not_verified", "csrf_check_failed"]}


@router.get("/pits", summary="Which robots at an event have a pit report and photos",
            responses=error_responses(_READ))
def get_pits(event_key: str = Query(max_length=64), database: Database = Depends(get_database),
             context: SessionContext = Depends(require_session)) -> Any:
    return call(pit_scouting.pit_progress, database, context, event_key=event_key)


@router.post("/pits", status_code=HTTPStatus.CREATED, dependencies=[Depends(require_csrf)],
             summary="Submit a pit report (private to your team)",
             responses=error_responses({**_PIT_WRITE, 404: ["event_not_found"], 422: ["invalid_input"]}))
def post_pit(body: PitReportBody, database: Database = Depends(get_database),
             context: SessionContext = Depends(require_session)) -> Any:
    return call(pit_scouting.submit_pit_report, database, context, **dict(body))


@router.post("/photos", status_code=HTTPStatus.CREATED, dependencies=[Depends(require_csrf)],
             summary="Add a photo of a robot (private to your team)",
             responses=error_responses({**_PIT_WRITE, 404: ["event_not_found"],
                                        409: ["photo_limit_reached", "photo_storage_full"], 422: ["invalid_input"]}))
def post_photo(body: PhotoBody, database: Database = Depends(get_database),
               context: SessionContext = Depends(require_session)) -> Any:
    return call(pit_scouting.add_photo, database, context, **dict(body))


@router.get("/photos/{photo_id}", summary="One photo", response_class=Response,
            responses=error_responses({**_READ, 404: ["photo_not_found"]}))
def get_photo(photo_id: int = Path(ge=1), database: Database = Depends(get_database),
              context: SessionContext = Depends(require_session)) -> Response:
    content, media_type = call(pit_scouting.read_photo, database, context, photo_id)
    return Response(content, media_type=media_type, headers={"Cache-Control": "private, max-age=86400",
                                                             "X-Content-Type-Options": "nosniff"})


@router.post("/photos/{photo_id}/delete", dependencies=[Depends(require_csrf)],
             summary="Delete a photo (its scout, or an administrator)",
             responses=error_responses({401: ["not_authenticated"], 403: ["permission_denied", "csrf_check_failed"],
                                        404: ["photo_not_found"]}))
def delete_photo(photo_id: int = Path(ge=1), database: Database = Depends(get_database),
                 context: SessionContext = Depends(require_session)) -> Any:
    return call(pit_scouting.delete_photo, database, context, photo_id)
