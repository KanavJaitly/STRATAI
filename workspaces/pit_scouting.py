"""Pit scouting: what the team saw and was told in another team's pit, with photos of the robot.

Private to the team, like its match scouting. A pit is scouted before the match schedule exists, so a report needs only
the event and a team StratAI knows. Photos are kept in the database because the host's disk is wiped on every restart;
the web app shrinks them first (which also drops the location a phone stores in them), and the limits here protect the
database's free storage.
"""

from __future__ import annotations

import base64
import binascii
from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from database.connection import Database
from workspaces.errors import conflict, invalid_input, not_found
from workspaces.management import require, require_verified
from workspaces.scouting_forms import check_answers
from workspaces.sessions import SessionContext

MAX_NOTES = 2000
MAX_PHOTO_BYTES = 700_000  # the same as migration 0019's CHECK
MAX_PHOTOS_PER_ROBOT = 6  # at one event
MAX_TOTAL_PHOTO_BYTES = 150_000_000


def clean_notes(notes: Any) -> str | None:
    if notes is not None and (not isinstance(notes, str) or len(notes) > MAX_NOTES):
        raise invalid_input(f"Notes must be text of at most {MAX_NOTES} characters.")
    return (notes.strip() or None) if notes else None


def _robot(cursor: Any, event_key: str, team_number: int) -> None:
    cursor.execute("SELECT EXISTS (SELECT 1 FROM events WHERE event_key = %s), "
                   "EXISTS (SELECT 1 FROM teams WHERE team_number = %s)", (event_key, team_number))
    event, team = cursor.fetchone()
    if not event:
        raise not_found("event_not_found", f"Event '{event_key}' is not known to StratAI.")
    if not team:
        raise invalid_input(f"Team {team_number} is not known to StratAI. Check the number.")


def submit_pit_report(database: Database, context: SessionContext, *, event_key: str, team_number: int,
                      form_id: int | None, answers: dict[str, Any], notes: str | None,
                      client_id: UUID | None) -> dict[str, Any]:
    """Record one pit report. The same client_id again returns the report already stored."""
    require(context, "scouting_submit")
    require_verified(context, "Scouting")
    notes = clean_notes(notes)
    with database.cursor() as cursor:
        _robot(cursor, event_key, team_number)
        stored = check_answers(cursor, context.workspace_id, "pit", form_id, answers)
        if not stored and notes is None:
            raise invalid_input("Answer at least one question or write a note.")
        cursor.execute(
            "INSERT INTO workspace_pit_reports (workspace_id, user_id, event_key, team_number, answers, notes, client_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (workspace_id, user_id, client_id) "
            "WHERE client_id IS NOT NULL DO NOTHING RETURNING id",
            (context.workspace_id, context.user_id, event_key, team_number, Jsonb(stored), notes, client_id))
        row = cursor.fetchone()
        if row is None:
            cursor.execute("SELECT id FROM workspace_pit_reports WHERE workspace_id = %s AND user_id = %s "
                           "AND client_id = %s", (context.workspace_id, context.user_id, client_id))
            row = cursor.fetchone()
    return {"pit_report_id": row[0], "event_key": event_key, "team_number": team_number}


def _image_type(content: bytes) -> str | None:
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    return None


def add_photo(database: Database, context: SessionContext, *, event_key: str, team_number: int, image_base64: str,
              client_id: UUID | None) -> dict[str, Any]:
    """Store one photo of a robot. The same client_id again returns the photo already stored."""
    require(context, "scouting_submit")
    require_verified(context, "Scouting")
    try:
        content = base64.b64decode(image_base64, validate=True)
    except (binascii.Error, ValueError):
        raise invalid_input("The photo did not arrive correctly. Try again.") from None
    media_type = _image_type(content)  # from the bytes themselves, never from what the client says
    if media_type is None:
        raise invalid_input("A photo must be a JPEG, PNG or WebP picture.")
    if len(content) > MAX_PHOTO_BYTES:
        raise invalid_input(f"The photo is too large: at most {MAX_PHOTO_BYTES // 1000} KB.")
    with database.cursor() as cursor:
        _robot(cursor, event_key, team_number)
        cursor.execute("SELECT 1 FROM workspaces WHERE id = %s FOR UPDATE", (context.workspace_id,))  # limits below hold
        cursor.execute("SELECT id FROM workspace_pit_photos WHERE workspace_id = %s AND user_id = %s AND client_id = %s",
                       (context.workspace_id, context.user_id, client_id))
        row = cursor.fetchone()
        if row is None:
            cursor.execute("SELECT count(*) FILTER (WHERE event_key = %s AND team_number = %s), "
                           "COALESCE(sum(octet_length(content)), 0) FROM workspace_pit_photos WHERE workspace_id = %s",
                           (event_key, team_number, context.workspace_id))
            here, total = cursor.fetchone()
            if here >= MAX_PHOTOS_PER_ROBOT:
                raise conflict("photo_limit_reached", f"Team {team_number} already has {MAX_PHOTOS_PER_ROBOT} photos "
                                                      "at this event. Delete one first.")
            if total + len(content) > MAX_TOTAL_PHOTO_BYTES:
                raise conflict("photo_storage_full", "The team's photo storage is full. An administrator can delete old "
                                                     "photos on the team pages.")
            cursor.execute("INSERT INTO workspace_pit_photos (workspace_id, user_id, event_key, team_number, media_type, "
                           "content, client_id) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
                           (context.workspace_id, context.user_id, event_key, team_number, media_type, content, client_id))
            row = cursor.fetchone()
    return {"photo_id": row[0], "event_key": event_key, "team_number": team_number}


def read_photo(database: Database, context: SessionContext, photo_id: int) -> tuple[bytes, str]:
    """A photo and its type, for whoever may read the team's scouting, or for the scout who took it."""
    if not context.can("scouting_view"):
        require(context, "scouting_forms")
    with database.cursor() as cursor:
        cursor.execute("SELECT content, media_type FROM workspace_pit_photos WHERE id = %s AND workspace_id = %s "
                       "AND (%s OR user_id = %s)",
                       (photo_id, context.workspace_id, context.can("scouting_view"), context.user_id))
        row = cursor.fetchone()
    if row is None:
        raise not_found("photo_not_found", "No photo with that id that you can see.")
    return bytes(row[0]), row[1]


def delete_photo(database: Database, context: SessionContext, photo_id: int) -> dict[str, Any]:
    """Delete a photo: the scout who took it, or an administrator."""
    require(context, "scouting_submit")
    with database.cursor() as cursor:
        cursor.execute("DELETE FROM workspace_pit_photos WHERE id = %s AND workspace_id = %s AND (%s OR user_id = %s) "
                       "RETURNING id", (photo_id, context.workspace_id, context.can("team_settings"), context.user_id))
        if cursor.fetchone() is None:
            raise not_found("photo_not_found", "No photo with that id that you can delete.")
    return {"photo_id": photo_id, "deleted": True}


def pit_progress(database: Database, context: SessionContext, *, event_key: str) -> dict[str, Any]:
    """Which robots have a pit report and how many photos, so two scouts do not visit the same pit. No answers."""
    require(context, "scouting_forms")
    with database.cursor() as cursor:
        cursor.execute(
            "SELECT team_number, sum(reports)::int, sum(photos)::int FROM ("
            "SELECT team_number, count(*) AS reports, 0 AS photos FROM workspace_pit_reports "
            "WHERE workspace_id = %(w)s AND event_key = %(e)s GROUP BY 1 UNION ALL "
            "SELECT team_number, 0, count(*) FROM workspace_pit_photos "
            "WHERE workspace_id = %(w)s AND event_key = %(e)s GROUP BY 1) done GROUP BY 1 ORDER BY 1",
            {"w": context.workspace_id, "e": event_key})
        return {"event_key": event_key, "teams": [{"team_number": team, "reports": reports, "photos": photos}
                                                  for team, reports, photos in cursor.fetchall()]}
