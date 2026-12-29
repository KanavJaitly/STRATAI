"""What another project measured from match video, for a team page's credited section.

    GET /teams/{team_number}/events/{event_key}/match-video

Every part is null when that project did not measure it, which is an ordinary answer (200): it covers some events only.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel

from api.contract import error_responses
from api.dependencies import get_database
from data.match_video import EventAverages, VideoStats, read_team_video
from database.connection import Database

router = APIRouter(tags=["match-video"])


class MatchVideoResponse(BaseModel):
    """Averages per match. Never an input to a StratAI rating or prediction."""

    at_event: VideoStats | None
    event_averages: EventAverages | None
    season: VideoStats | None


@router.get("/teams/{team_number}/events/{event_key}/match-video", response_model=MatchVideoResponse,
            summary="Match-video measurements by frcscout.app (credited, never an input to ratings)",
            responses=error_responses({}))
def team_match_video(team_number: int = Path(ge=1), event_key: str = Path(min_length=1, max_length=64),
                     database: Database = Depends(get_database)) -> MatchVideoResponse:
    at_event, averages, season = read_team_video(database, team_number, event_key)
    return MatchVideoResponse(at_event=at_event, event_averages=averages, season=season)
