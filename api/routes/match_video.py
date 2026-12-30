"""What another project (frcscout.app) measured from match video: a team page's credited section, links to its replays,
and the administrator's button that loads its file.

    GET  /teams/{team_number}/events/{event_key}/match-video
    GET  /workspace/match-replays?event_key=...   which matches it has a replay page for (team_info)
    GET  /workspace/match-video                   which file is loaded (platform_inputs: administrators)
    POST /workspace/match-video/load              download its current file and load it (platform_inputs)

Every part is null when that project did not measure it, which is an ordinary answer (200): it covers some events only.
"""

from __future__ import annotations

import logging
from http import HTTPStatus
from typing import Any

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel

from api.contract import error_responses
from api.dependencies import get_database
from api.errors import ApiError
from api.session import require_csrf, require_permission
from data.match_video import (EventAverages, LoadedVideo, MatchVideoError, VideoPeer, VideoStats, VideoZones, download_season_file,
                              import_season_file, loaded_video, read_comparison, read_team_video, replayed_matches)
from database.connection import Database
from workspaces import activity
from workspaces.sessions import SessionContext

logger = logging.getLogger(__name__)
CODE_MATCH_VIDEO_UNREADABLE = "match_video_unreadable"
router = APIRouter(tags=["match-video"])
workspace_router = APIRouter(prefix="/workspace", tags=["match-video"])
_REFUSALS = {401: ["not_authenticated"], 403: ["permission_denied"]}


class MatchVideoResponse(BaseModel):
    """Averages per match. Never an input to a StratAI rating or prediction."""

    at_event: VideoStats | None
    event_averages: EventAverages | None
    season: VideoStats | None
    peers: list[VideoPeer]
    zones: list[VideoZones]


@router.get("/teams/{team_number}/events/{event_key}/match-video", response_model=MatchVideoResponse,
            summary="Match-video measurements by frcscout.app (credited, never an input to ratings)",
            responses=error_responses({}))
def team_match_video(team_number: int = Path(ge=1), event_key: str = Path(min_length=1, max_length=64),
                     database: Database = Depends(get_database)) -> MatchVideoResponse:
    at_event, averages, season = read_team_video(database, team_number, event_key)
    peers, zones = (read_comparison(database, team_number, event_key, at_event=at_event is not None)
                    if at_event or season else ([], []))
    return MatchVideoResponse(at_event=at_event, event_averages=averages, season=season, peers=peers, zones=zones)


class MatchReplaysOut(BaseModel):
    event_key: str
    match_keys: list[str]


class MatchVideoFileOut(BaseModel):
    """The file loaded now; null when none has been."""

    loaded: LoadedVideo | None


@workspace_router.get("/match-replays", response_model=MatchReplaysOut,
                      summary="The event's matches that frcscout.app has a replay page for",
                      responses=error_responses(_REFUSALS))
def match_replays(event_key: str = Query(min_length=1, max_length=64), database: Database = Depends(get_database),
                  _: SessionContext = Depends(require_permission("team_info"))) -> MatchReplaysOut:
    return MatchReplaysOut(event_key=event_key, match_keys=replayed_matches(database, event_key))


@workspace_router.get("/match-video", response_model=MatchVideoFileOut, summary="Which frcscout.app file is loaded",
                      responses=error_responses(_REFUSALS, validates_input=False))
def match_video_file(database: Database = Depends(get_database),
                     _: SessionContext = Depends(require_permission("platform_inputs"))) -> MatchVideoFileOut:
    return MatchVideoFileOut(loaded=loaded_video(database))


@workspace_router.post("/match-video/load", response_model=MatchVideoFileOut, dependencies=[Depends(require_csrf)],
                       summary="Download frcscout.app's current file and load it (never an input to ratings)",
                       responses=error_responses({401: ["not_authenticated"],
                                                  403: ["permission_denied", "csrf_check_failed"],
                                                  409: [CODE_MATCH_VIDEO_UNREADABLE]}, validates_input=False))
def load_match_video(database: Database = Depends(get_database),
                     context: SessionContext = Depends(require_permission("platform_inputs"))) -> MatchVideoFileOut:
    def log(cursor: Any, season: int) -> None:
        activity.record(cursor, workspace_id=context.workspace_id, actor_user_id=context.user_id,
                        actor_label=context.name, action="frcscout_data_loaded", details={"season": season})

    try:
        import_season_file(database, download_season_file(), also=log)
    except MatchVideoError as error:
        logger.warning("match video file not loaded: %s", error)
        raise ApiError(status_code=HTTPStatus.CONFLICT, code=CODE_MATCH_VIDEO_UNREADABLE,
                       message="frcscout.app's file could not be read, so nothing was changed. Try again later.") from error
    return MatchVideoFileOut(loaded=loaded_video(database))
