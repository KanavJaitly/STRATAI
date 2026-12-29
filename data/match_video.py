"""Measurements another project made from match video (frcscout.app, "FRC Vision Scout"; 2026-12-29).

StratAI's rule is that defense and feeding ratings come from scouting alone, so this data has its own
table and its own credited section on team pages, and nothing in ml/, strategy/ or data/metrics/ may read it. The site
offers its files "free to use however you like". Its numbers are software estimates from broadcast video.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from pydantic import AwareDatetime, BaseModel

from data.landing.raw_writer import RawPayloadRecord, RawPayloadWriter, compute_payload_checksum
from database.connection import Database

SOURCE = "frcscout"
SEASON_SCOPE = "season"
COLUMNS = ("matches", "seen_share", "doubtful_matches", "defending_seconds", "defended_seconds", "own_zone_share",
           "middle_share", "opponent_zone_share", "distance_m", "top_speed_m_s")
_ZONE_SUM_TOLERANCE = 0.02


class MatchVideoError(ValueError):
    """The file is not what this importer understands. Nothing was loaded."""


class VideoStats(BaseModel):
    """One team's averages per match. None: the source did not measure it."""

    matches: int
    seen_share: float
    doubtful_matches: int
    defending_seconds: float | None
    defended_seconds: float | None
    own_zone_share: float | None
    middle_share: float | None
    opponent_zone_share: float | None
    distance_m: float | None
    top_speed_m_s: float | None
    measured_at: AwareDatetime


class EventAverages(BaseModel):
    """The plain average over the teams measured at the event, so one team's number has something to stand against."""

    teams: int
    defending_seconds: float | None
    defended_seconds: float | None
    distance_m: float | None
    top_speed_m_s: float | None


def _number(entry: dict[str, Any], key: str, where: str, top: float, *, required: bool = False) -> float | None:
    value = entry.get(key)
    if value is None and not required:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) \
            or not 0 <= value <= top:
        raise MatchVideoError(f"{where}: {key} is {value!r}, expected a number from 0 to {top:g}")
    return value


def _row(entry: Any, where: str) -> tuple:
    if not isinstance(entry, dict):
        raise MatchVideoError(f"{where}: not an object")
    matches = _number(entry, "n", where, 500, required=True)
    own, middle, bump, opponent = (_number(entry, key, where, 1) for key in ("z_own", "z_mid", "z_bump", "z_opp"))
    if None in (own, middle, bump, opponent):
        own = middle = opponent = None
    else:
        middle = middle + bump  # the bumps lie between a team's own zone and the middle; the source groups them so too
        if abs(own + middle + opponent - 1) > _ZONE_SUM_TOLERANCE:
            raise MatchVideoError(f"{where}: the zone shares add up to {own + middle + opponent:.2f}, not 1")
    return (int(matches), _number(entry, "det", where, 1, required=True),
            int(_number(entry, "id_flag", where, matches, required=True)), _number(entry, "def_s", where, 300),
            _number(entry, "defd_s", where, 300), own, middle, opponent, _number(entry, "dist_m", where, 2000),
            _number(entry, "spd_p95", where, 15))


def parse_season_file(payload: Any) -> tuple[int, datetime, list[tuple]]:
    """(season, when the source made the file, rows of (scope, team_number, *COLUMNS)). Raises MatchVideoError."""
    try:
        teams = payload["teams"]
        measured_at = datetime.fromisoformat(payload["generated_at"])
        entries = [(int(team), scope, entry) for team, found in teams.items()
                   for scope, entry in [(SEASON_SCOPE, found["season"]), *found["events"].items()]]
        seasons = {int(scope[:4]) for _, scope, _ in entries if scope != SEASON_SCOPE}
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise MatchVideoError(f"not a season file from the source: {error!r}") from error
    if measured_at.tzinfo is None:
        raise MatchVideoError("generated_at has no time zone")
    if len(seasons) != 1:
        raise MatchVideoError(f"expected the events of one season, found {sorted(seasons)}")
    rows = [(scope, team, *_row(entry, f"team {team} at {scope}")) for team, scope, entry in entries]
    return seasons.pop(), measured_at, rows


def import_season_file(database: Database, payload: Any) -> tuple[int, int]:
    """Store the file as received, then replace that season's rows with its contents. Returns (season, rows)."""
    season, measured_at, rows = parse_season_file(payload)
    RawPayloadWriter(database).write(RawPayloadRecord(source=SOURCE, source_object_type="season_file",
                                                      source_object_id=str(season), payload=payload))
    with database.cursor() as cursor:
        cursor.execute("SELECT id FROM raw_source_payloads WHERE source = %s AND source_object_type = 'season_file' "
                       "AND source_object_id = %s AND payload_checksum = %s ORDER BY id DESC LIMIT 1",
                       (SOURCE, str(season), compute_payload_checksum(payload)))
        raw_id = cursor.fetchone()[0]
        cursor.execute("DELETE FROM match_video_stats WHERE season = %s", (season,))
        cursor.executemany(
            f"INSERT INTO match_video_stats (scope, team_number, {', '.join(COLUMNS)}, season, raw_payload_id, "
            f"measured_at) VALUES ({', '.join(['%s'] * (len(COLUMNS) + 5))})",
            [(*row, season, raw_id, measured_at) for row in rows])
    return season, len(rows)


def read_team_video(database: Database, team_number: int, event_key: str) \
        -> tuple[VideoStats | None, EventAverages | None, VideoStats | None]:
    """(the team at this event, the event's averages, the team over that season), each None when not measured."""
    fields = ("defending_seconds", "defended_seconds", "distance_m", "top_speed_m_s")
    with database.cursor() as cursor:
        cursor.execute(f"SELECT scope, {', '.join(COLUMNS)}, measured_at FROM match_video_stats "
                       "WHERE team_number = %s AND (scope = %s OR (scope = %s AND season = "
                       "(SELECT season FROM events WHERE event_key = %s)))",
                       (team_number, event_key, SEASON_SCOPE, event_key))
        found = {row[0]: VideoStats(**dict(zip((*COLUMNS, "measured_at"), row[1:]))) for row in cursor.fetchall()}
        averages = None
        if event_key in found:
            cursor.execute(f"SELECT count(*), {', '.join(f'avg({name})' for name in fields)} FROM match_video_stats "
                           "WHERE scope = %s", (event_key,))
            teams, *means = cursor.fetchone()
            averages = EventAverages(teams=teams, **dict(zip(fields, means)))
    return found.get(event_key), averages, found.get(SEASON_SCOPE)
