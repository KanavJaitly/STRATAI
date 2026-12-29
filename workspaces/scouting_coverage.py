"""Which robots in our next matches our scouts still need to watch, and in which matches they can (2026-12-29).

Reads this team's own reports at the event. A robot needs watching while it has under MIN_OBSERVATIONS_FOR_SCORE ratings in
defense or feeding, the number below which no score is given anywhere, **and** our scouts have seen it in fewer than
MIN_MATCHES matches. After that many matches without a rating it has probably just not defended or fed, which a scout
marks as "not observed": it is listed as seen, not chased for ever, and it still gets no score (missing is never 0).
"""

from __future__ import annotations

from typing import Any

from data.metrics.aggregation import MIN_OBSERVATIONS_FOR_SCORE
from database.connection import Database, consistent_reads
from workspaces.errors import not_found
from workspaces.management import require
from workspaces.robot_types import MIN_MATCHES
from workspaces.scouting import _latest_reports
from workspaces.sessions import SessionContext

NEXT_MATCHES = 3
ROLES = ("defense", "feeding")

_SCHEDULE_SQL = """
SELECT m.match_key, m.competition_level, m.set_number, m.match_number, m.scheduled_time,
       COALESCE(array_agg(t.team_number ORDER BY t.alliance_color DESC, t.team_number)
                FILTER (WHERE t.team_number IS NOT NULL), '{}'),
       COALESCE(array_agg(t.alliance_color ORDER BY t.alliance_color DESC, t.team_number)
                FILTER (WHERE t.team_number IS NOT NULL), '{}')
FROM matches m LEFT JOIN match_teams t USING (match_key)
WHERE m.event_key = %s AND m.scheduled_time IS NOT NULL
  AND (m.score_red IS NULL OR m.score_blue IS NULL OR m.score_red < 0 OR m.score_blue < 0)
GROUP BY m.match_key ORDER BY m.scheduled_time, m.match_key
"""


def coverage(ours: int, schedule: list[dict[str, Any]], seen: dict[int, dict[str, int]]) -> list[dict[str, Any]]:
    """The robots of our next matches, the soonest first: how much we have on each, and where it can be watched.
    `schedule` holds the unplayed matches in order; `seen` the matches and ratings we have per team."""
    robots: dict[int, dict[str, Any]] = {}
    our_matches = [m for m in schedule if ours in m["teams"]][:NEXT_MATCHES]
    for match in our_matches:
        side = match["teams"][ours]
        # Our own alliance first: its ratings decide who could defend or feed.
        for team in sorted(match["teams"], key=lambda t: (match["teams"][t] != side, t)):
            if team in robots:
                continue
            have = seen.get(team, {"matches": 0, "defense": 0, "feeding": 0})
            short = [r for r in ROLES if have[r] < MIN_OBSERVATIONS_FOR_SCORE]
            before = schedule[:schedule.index(match)]
            robots[team] = {"team_number": team, "with_us": match["teams"][team] == side, "our_match": match["match_key"],
                            "matches_watched": have["matches"], "defense_ratings": have["defense"],
                            "feeding_ratings": have["feeding"], "short_of": short,
                            "watch": bool(short) and have["matches"] < MIN_MATCHES,
                            "watch_in": [m["match_key"] for m in before if team in m["teams"]]}
    return list(robots.values())


@consistent_reads
def scouting_coverage(database: Database, context: SessionContext, *, event_key: str) -> dict[str, Any]:
    require(context, "scouting_view")
    with database.cursor() as cursor:
        cursor.execute("SELECT 1 FROM events WHERE event_key = %s", (event_key,))
        if cursor.fetchone() is None:
            raise not_found("event_not_found", f"Event '{event_key}' is not known to StratAI.")
        cursor.execute(_SCHEDULE_SQL, (event_key,))
        schedule = [{**dict(zip(("match_key", "competition_level", "set_number", "match_number", "scheduled_time"), row)),
                     "teams": dict(zip(row[5], row[6]))} for row in cursor.fetchall()]
        reports = _latest_reports(cursor, context.workspace_id, event_key)
    # A report row is (match, scout, defense, feeding, notes, submitted at, answers, id).
    seen = {team: {"matches": len({r[0] for r in rows}), "defense": sum(r[2] is not None for r in rows),
                   "feeding": sum(r[3] is not None for r in rows)} for team, rows in reports.items()}
    robots = coverage(context.team_number, schedule, seen)
    named = {r["our_match"] for r in robots} | {key for r in robots for key in r["watch_in"]}
    return {"event_key": event_key, "team_number": context.team_number, "next_matches": NEXT_MATCHES,
            "ratings_needed": MIN_OBSERVATIONS_FOR_SCORE, "matches_needed": MIN_MATCHES, "robots": robots,
            "matches": [{k: v for k, v in m.items() if k != "teams"} for m in schedule if m["match_key"] in named]}
