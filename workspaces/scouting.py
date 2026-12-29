"""A team's private scouting: match assignments, scouting reports, and the team's own defense/feeding summary.

**Private to the team.** Reports live in workspace_scouting_reports, never in the shared scouting_observations
table: that table feeds the team_metrics every other team can read, so one team's scouting stored there would reach
its rivals. Every query here filters on the caller's workspace.

**The same rules as the shared scouting path.** A report is validated by the project's own scouting normalizer
(data.metrics.normalizer.normalize_human_scout_observation: rating scale, match/event consistency), its match must exist and its team must be on that match's roster. The team's summary is built by
data.metrics.aggregation.aggregate_defense_feeding over the team's own reports, unchanged: defense and feeding
come only from what scouts directly recorded (CLAUDE.md's first critical constraint), and below the
two-observation minimum a value is reported as insufficient, never invented. A report with answers to the team's own
questions (workspaces.scouting_forms) but neither rating counts towards neither.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from data.metrics.aggregation import aggregate_defense_feeding
from data.metrics.normalizer import normalize_human_scout_observation
from data.metrics.schemas import ScoutingObservation
from data.metrics.validator import PayloadValidationError
from database.connection import Database
from workspaces import activity
from workspaces.errors import conflict, forbidden, invalid_input, not_found
from workspaces.management import require, require_verified
from workspaces.pit_scouting import clean_notes
from workspaces.scouting_forms import check_answers, summarize_answers
from workspaces.sessions import SessionContext

MAX_TEAMS_AT_ONCE = 6  # one match's robots


def _match(cursor: Any, match_key: Any) -> tuple:
    if not isinstance(match_key, str) or not match_key:
        raise invalid_input("Choose a match.")
    cursor.execute("SELECT match_key, event_key FROM matches WHERE match_key = %s", (match_key,))
    row = cursor.fetchone()
    if row is None:
        raise not_found("match_not_found", f"Match '{match_key}' is not known to StratAI.")
    return row


def _require_rostered(cursor: Any, match_key: str, team_number: Any) -> int:
    if isinstance(team_number, bool) or not isinstance(team_number, int):
        raise invalid_input("Choose a team.")
    cursor.execute("SELECT 1 FROM match_teams WHERE match_key = %s AND team_number = %s", (match_key, team_number))
    if cursor.fetchone() is None:
        raise invalid_input(f"Team {team_number} does not play in match {match_key}.")
    return team_number


# --- assignments ----------------------------------------------------------------------------------------------

_ASSIGNMENT_SQL = """
SELECT a.id, a.event_key, a.match_key, m.competition_level, m.set_number, m.match_number, m.scheduled_time,
       a.team_number, mt.alliance_color, a.assigned_user_id, COALESCE(am.display_name, u.full_name), a.status,
       a.created_at, EXISTS (SELECT 1 FROM workspace_scouting_reports r WHERE r.workspace_id = a.workspace_id
                             AND r.assignment_id = a.id)
FROM scouting_assignments a
JOIN matches m ON m.match_key = a.match_key
LEFT JOIN match_teams mt ON mt.match_key = a.match_key AND mt.team_number = a.team_number
JOIN team_memberships am ON am.workspace_id = a.workspace_id AND am.user_id = a.assigned_user_id
JOIN users u ON u.id = a.assigned_user_id
WHERE a.workspace_id = %(workspace)s
  AND (%(user)s::bigint IS NULL OR a.assigned_user_id = %(user)s)
  AND (%(event)s::text IS NULL OR a.event_key = %(event)s)
  AND (%(closed)s OR a.status = 'assigned')
ORDER BY m.scheduled_time NULLS LAST, a.match_key, a.team_number, a.id
"""


def _assignment(row: tuple) -> dict[str, Any]:
    (aid, event_key, match_key, level, set_number, match_number, scheduled, team, color, user_id, name, status,
     created, reported) = row
    return {"assignment_id": aid, "event_key": event_key, "match_key": match_key, "competition_level": level,
            "set_number": set_number, "match_number": match_number, "scheduled_time": scheduled,
            "team_number": team, "alliance_color": color, "assigned_user_id": user_id, "assigned_to": name,
            "status": status, "created_at": created, "report_submitted": reported}


def list_scouts(database: Database, context: SessionContext) -> list[dict[str, Any]]:
    """The active members an assignment can name: id, name and role only (no emails, no account details), so the
    strategy role can assign scouts without holding Team Management."""
    require(context, "scouting_assign")
    with database.cursor() as cursor:
        cursor.execute("SELECT m.id, COALESCE(m.display_name, u.full_name), m.role FROM team_memberships m "
                       "JOIN users u ON u.id = m.user_id WHERE m.workspace_id = %s AND m.status = 'active' "
                       "ORDER BY 2, m.id", (context.workspace_id,))
        return [{"membership_id": mid, "name": name, "role": role} for mid, name, role in cursor.fetchall()]


def list_assignments(database: Database, context: SessionContext, *, mine: bool, event_key: str | None = None,
                     include_closed: bool = False) -> list[dict[str, Any]]:
    """One's own assignments (scouting_forms), or the whole team's (scouting_assign or scouting_view)."""
    if mine:
        require(context, "scouting_forms")
    elif not (context.can("scouting_assign") or context.can("scouting_view")):
        require(context, "scouting_assign")
    with database.cursor() as cursor:
        cursor.execute(_ASSIGNMENT_SQL, {"workspace": context.workspace_id, "user": context.user_id if mine else None,
                                         "event": event_key, "closed": include_closed})
        return [_assignment(row) for row in cursor.fetchall()]


def create_assignment(database: Database, context: SessionContext, *, match_key: str, team_number: int,
                      membership_id: int) -> dict[str, Any]:
    """Assign one of the team's active members to scout one team in one match."""
    require(context, "scouting_assign")
    require_verified(context, "Scouting")
    with database.cursor() as cursor:
        match_key, event_key = _match(cursor, match_key)
        team_number = _require_rostered(cursor, match_key, team_number)
        cursor.execute("SELECT m.user_id, COALESCE(m.display_name, u.full_name) FROM team_memberships m "
                       "JOIN users u ON u.id = m.user_id WHERE m.id = %s AND m.workspace_id = %s "
                       "AND m.status = 'active'", (membership_id, context.workspace_id))
        member = cursor.fetchone()
        if member is None:
            raise not_found("member_not_found", "No active member with that id in this team's workspace.")
        user_id, name = member
        try:
            cursor.execute(
                "INSERT INTO scouting_assignments (workspace_id, event_key, match_key, team_number, assigned_user_id, "
                "created_by_user_id) VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                (context.workspace_id, event_key, match_key, team_number, user_id, context.user_id))
        except psycopg.errors.UniqueViolation:
            raise conflict("assignment_exists", f"{name} is already assigned to team {team_number} in {match_key}.")
        assignment_id = cursor.fetchone()[0]
        activity.record(cursor, workspace_id=context.workspace_id, actor_user_id=context.user_id,
                        actor_label=context.name, action="scouting_assignment_created", target_user_id=user_id,
                        target_label=name, details={"match_key": match_key, "team_number": team_number})
        cursor.execute(_ASSIGNMENT_SQL + "", {"workspace": context.workspace_id, "user": user_id,
                                              "event": event_key, "closed": True})
        return next(_assignment(row) for row in cursor.fetchall() if row[0] == assignment_id)


def cancel_assignment(database: Database, context: SessionContext, assignment_id: int) -> None:
    require(context, "scouting_assign")
    with database.cursor() as cursor:
        cursor.execute("UPDATE scouting_assignments SET status = 'cancelled' WHERE id = %s AND workspace_id = %s "
                       "AND status = 'assigned' RETURNING assigned_user_id, match_key, team_number",
                       (assignment_id, context.workspace_id))
        row = cursor.fetchone()
        if row is None:
            raise not_found("assignment_not_found", "No open assignment with that id in this team's workspace.")
        activity.record(cursor, workspace_id=context.workspace_id, actor_user_id=context.user_id,
                        actor_label=context.name, action="scouting_assignment_cancelled", target_user_id=row[0],
                        details={"match_key": row[1], "team_number": row[2]})


# --- reports --------------------------------------------------------------------------------------------------


def submit_report(database: Database, context: SessionContext, *, match_key: str, team_number: int,
                  defense_rating: int | None, feeding_rating: int | None, notes: str | None,
                  assignment_id: int | None = None, form_id: int | None = None,
                  answers: dict[str, Any] | None = None, client_id: UUID | None = None) -> dict[str, Any]:
    """Record one scouting report by the signed-in member, private to the team.

    client_id is the id the scout's phone gave the report: sending it again returns the report already stored."""
    require(context, "scouting_submit")
    require_verified(context, "Scouting")
    notes = clean_notes(notes)
    submitted_at = datetime.now(timezone.utc)
    with database.cursor() as cursor:
        match_key, event_key = _match(cursor, match_key)
        team_number = _require_rostered(cursor, match_key, team_number)
        if client_id is not None:
            sent = _one_report(cursor, context, "client_id = %s", (client_id,))
            if sent is not None:
                return sent
        stored_answers = check_answers(cursor, context.workspace_id, "match", form_id, answers or {})
        rated = defense_rating is not None or feeding_rating is not None
        try:
            if rated or not stored_answers:  # with neither, the shared rule's own refusal
                normalize_human_scout_observation({
                    "match_key": match_key, "event_key": event_key, "team_number": team_number,
                    "scout_identifier": f"member-{context.user_id}", "submitted_at": submitted_at.isoformat(),
                    "defense_rating": defense_rating, "feeding_rating": feeding_rating, "notes": notes})
        except PayloadValidationError as exc:
            raise invalid_input("; ".join(issue.message for issue in exc.issues) or "The report is not valid.")
        if assignment_id is not None:
            cursor.execute("SELECT match_key, team_number, assigned_user_id, status FROM scouting_assignments "
                           "WHERE id = %s AND workspace_id = %s FOR UPDATE", (assignment_id, context.workspace_id))
            assignment = cursor.fetchone()
            if assignment is None:
                raise not_found("assignment_not_found", "No assignment with that id in this team's workspace.")
            if assignment[2] != context.user_id:
                raise forbidden("not_your_assignment", "That assignment belongs to another scout.")
            if (assignment[0], assignment[1]) != (match_key, team_number):
                raise invalid_input("The report's match and team must match its assignment.")
            if assignment[3] == "cancelled":
                raise conflict("assignment_cancelled", "That assignment was cancelled.")
            cursor.execute("UPDATE scouting_assignments SET status = 'completed' WHERE id = %s", (assignment_id,))
        # Idempotent resubmission (audit 2026-11-26): the same report by the same scout again (same match, team, ratings,
        # answers and notes) returns the one already stored instead of a second row. A changed report is stored, and
        # supersedes the earlier one (_latest_reports).
        same = _one_report(
            cursor, context, "match_key = %s AND r.team_number = %s AND defense_rating IS NOT DISTINCT FROM %s "
                             "AND feeding_rating IS NOT DISTINCT FROM %s AND notes IS NOT DISTINCT FROM %s AND answers = %s",
            (match_key, team_number, defense_rating, feeding_rating, notes, Jsonb(stored_answers)))
        if same is not None:
            return same if assignment_id is None else {**same, "assignment_id": assignment_id}
        cursor.execute(
            "INSERT INTO workspace_scouting_reports (workspace_id, user_id, event_key, match_key, team_number, "
            "defense_rating, feeding_rating, notes, answers, client_id, assignment_id, submitted_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (workspace_id, user_id, client_id) "
            "WHERE client_id IS NOT NULL DO NOTHING RETURNING id",
            (context.workspace_id, context.user_id, event_key, match_key, team_number, defense_rating,
             feeding_rating, notes, Jsonb(stored_answers), client_id, assignment_id, submitted_at))
        row = cursor.fetchone()
        if row is None:  # the same report arrived twice at once and the other one was stored first
            return _one_report(cursor, context, "client_id = %s", (client_id,))
        return _one_report(cursor, context, "id = %s", (row[0],))


_REPORT_SQL = ("SELECT r.id, r.event_key, r.match_key, r.team_number, r.defense_rating, r.feeding_rating, r.notes, "
               "r.assignment_id, r.submitted_at, COALESCE(m.display_name, u.full_name), r.answers "
               "FROM workspace_scouting_reports r "
               "JOIN team_memberships m ON m.workspace_id = r.workspace_id AND m.user_id = r.user_id "
               "JOIN users u ON u.id = r.user_id WHERE r.workspace_id = %s ")


def _report(row: tuple) -> dict[str, Any]:
    names = ("report_id", "event_key", "match_key", "team_number", "defense_rating", "feeding_rating", "notes",
             "assignment_id", "submitted_at", "scout", "answers")
    return dict(zip(names, row))


def _one_report(cursor: Any, context: SessionContext, condition: str, values: tuple) -> dict[str, Any] | None:
    """The caller's newest report meeting a condition on workspace_scouting_reports (r)."""
    cursor.execute(f"{_REPORT_SQL} AND r.user_id = %s AND r.{condition} ORDER BY r.id DESC LIMIT 1",
                   (context.workspace_id, context.user_id, *values))
    row = cursor.fetchone()
    return _report(row) if row else None


def list_reports(database: Database, context: SessionContext, *, mine: bool, event_key: str | None = None,
                 team_number: int | None = None, limit: int = 200) -> list[dict[str, Any]]:
    """One's own reports (scouting_forms), or all of the team's (scouting_view)."""
    require(context, "scouting_forms" if mine else "scouting_view")
    with database.cursor() as cursor:
        cursor.execute(
            f"{_REPORT_SQL} AND (%s::bigint IS NULL OR r.user_id = %s) "
            "AND (%s::text IS NULL OR r.event_key = %s) AND (%s::int IS NULL OR r.team_number = %s) "
            "ORDER BY r.submitted_at DESC, r.id DESC LIMIT %s",
            (context.workspace_id, context.user_id if mine else None, context.user_id if mine else None,
             event_key, event_key, team_number, team_number, max(1, min(limit, 1000))))
        return [_report(row) for row in cursor.fetchall()]


def _latest_reports(cursor: Any, workspace_id: int, event_key: str, teams: list[int] | None = None) -> dict[int, list]:
    """Per team, each scout's latest report on each match, oldest first: a corrected report supersedes the earlier one,
    as a resubmission does in the shared scouting_observations (natural key match, team, scout, source), so one
    observation is never counted twice (audit 2026-11-26)."""
    cursor.execute(
        "SELECT team_number, match_key, user_id, defense_rating, feeding_rating, notes, submitted_at, answers, id FROM ("
        "SELECT DISTINCT ON (user_id, match_key, team_number) * FROM workspace_scouting_reports "
        "WHERE workspace_id = %s AND event_key = %s AND (%s::int[] IS NULL OR team_number = ANY(%s)) "
        "ORDER BY user_id, match_key, team_number, id DESC) latest ORDER BY team_number, id",
        (workspace_id, event_key, teams, teams))
    by_team: dict[int, list] = {}
    for row in cursor.fetchall():
        by_team.setdefault(row[0], []).append(row[1:])
    return by_team


def latest_reports_before(cursor: Any, workspace_id: int, event_key: str, as_of: datetime) -> dict[int, list[dict[str, Any]]]:
    """Per team, the ratings and answers of each scout's latest report on each match scheduled before as_of."""
    cursor.execute("SELECT match_key FROM matches WHERE event_key = %s AND scheduled_time < %s", (event_key, as_of))
    before = {row[0] for row in cursor.fetchall()}
    return {team: [{"match_key": row[0], "defense": row[2], "feeding": row[3], "answers": row[6]} for row in rows
                   if row[0] in before]
            for team, rows in _latest_reports(cursor, workspace_id, event_key).items()}


def _summary(event_key: str, team: int, rows: list) -> dict[str, Any]:
    """One team's counts, its defense/feeding profile from the ratings alone, and what the answers say."""
    rated = [ScoutingObservation(match_key=match, event_key=event_key, team_number=team,
                                 scout_identifier=f"member-{user}", defense_rating=defense, feeding_rating=feeding,
                                 notes=notes, source="workspace", submitted_at=at)
             for match, user, defense, feeding, notes, at, *_ in rows if defense is not None or feeding is not None]
    return {"team_number": team, "reports": len(rows), "scouts": len({row[1] for row in rows}),
            "profile": aggregate_defense_feeding(rated).model_dump(mode="json"),
            "answers": summarize_answers([row[6] for row in rows])}


def scouting_summary(database: Database, context: SessionContext, *, event_key: str) -> dict[str, Any]:
    """The team's own defense/feeding profile of every team it scouted at one event."""
    require(context, "scouting_view")
    with database.cursor() as cursor:
        cursor.execute("SELECT 1 FROM events WHERE event_key = %s", (event_key,))
        if cursor.fetchone() is None:
            raise not_found("event_not_found", f"Event '{event_key}' is not known to StratAI.")
        by_team = _latest_reports(cursor, context.workspace_id, event_key)
    return {"event_key": event_key, "teams": [_summary(event_key, team, rows) for team, rows in sorted(by_team.items())],
            "source": "this team's own scouting reports only",
            "method": "data.metrics.aggregation.aggregate_defense_feeding (median score, agreement; "
                      "insufficient below the two-observation minimum)"}


def team_notebook(database: Database, context: SessionContext, *, event_key: str, teams: list[int]) -> dict[str, Any]:
    """Everything the team has recorded about up to one match's robots: the event's summary and reports, the latest pit
    report and the photos. Pit records come from this event, else from the team's latest earlier event of the season,
    and say which."""
    require(context, "scouting_view")
    teams = list(dict.fromkeys(teams))
    if not 1 <= len(teams) <= MAX_TEAMS_AT_ONCE:
        raise invalid_input(f"Ask for 1 to {MAX_TEAMS_AT_ONCE} teams.")
    with database.cursor() as cursor:
        cursor.execute("SELECT season FROM events WHERE event_key = %s", (event_key,))
        event = cursor.fetchone()
        if event is None:
            raise not_found("event_not_found", f"Event '{event_key}' is not known to StratAI.")
        by_team = _latest_reports(cursor, context.workspace_id, event_key, teams)
        cursor.execute(f"{_REPORT_SQL} AND r.id = ANY(%s) ORDER BY r.id DESC",
                       (context.workspace_id, [row[7] for rows in by_team.values() for row in rows]))
        reports = [_report(row) for row in cursor.fetchall()]
        # This event first, then the season's others, newest first.
        order = "ORDER BY p.team_number, (p.event_key = %(event)s) DESC, p.id DESC"
        scope = ("JOIN events e ON e.event_key = p.event_key WHERE p.workspace_id = %(workspace)s "
                 "AND p.team_number = ANY(%(teams)s) AND e.season = %(season)s")
        values = {"workspace": context.workspace_id, "teams": teams, "season": event[0], "event": event_key}
        cursor.execute("SELECT DISTINCT ON (p.team_number) p.team_number, p.event_key, p.answers, p.notes, "
                       "p.submitted_at, COALESCE(m.display_name, u.full_name) FROM workspace_pit_reports p "
                       "JOIN team_memberships m ON m.workspace_id = p.workspace_id AND m.user_id = p.user_id "
                       f"JOIN users u ON u.id = p.user_id {scope} {order}", values)
        pits = {row[0]: dict(zip(("event_key", "answers", "notes", "submitted_at", "scout"), row[1:]))
                for row in cursor.fetchall()}
        cursor.execute(f"SELECT p.team_number, p.id, p.event_key, p.taken_at, p.user_id FROM workspace_pit_photos p {scope} {order}",
                       values)
        photos: dict[int, list] = {}
        for team, photo_id, taken_at_event, taken_at, user_id in cursor.fetchall():
            photos.setdefault(team, []).append({"photo_id": photo_id, "event_key": taken_at_event, "taken_at": taken_at,
                                                "can_delete": context.can("team_settings") or (
                                                    context.can("scouting_submit") and user_id == context.user_id)})
    return {"event_key": event_key, "teams": [
        {**_summary(event_key, team, by_team.get(team, [])),
         "notes": [r for r in reports if r["team_number"] == team], "pit": pits.get(team), "photos": photos.get(team, [])}
        for team in teams]}
