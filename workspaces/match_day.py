"""Two reads for match day (2026-12-30): the event's official standings, and the plans our coaches saved for a match.

**Standings** are The Blue Alliance's own qualification ranking, exactly as stored with the last results: ranks, records
and ranking scores are never recomputed here. They are not a prediction and never mixed with one.

**Saved plans** are the newest valid one per alliance. A plan is stored raw before it is checked (ml/strategy/coach_inputs.py),
so one that failed its check, or that does not name the match's own robots, is skipped.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from data.rankings import read_event_standings
from database.connection import Database, consistent_reads
from ml.strategy.coach_inputs import COACH_SOURCE, STRATEGY_OBJECT_TYPE
from ml.strategy.representation import Strategy
from workspaces.errors import not_found
from workspaces.management import require
from workspaces.sessions import SessionContext


@consistent_reads
def event_standings(database: Database, context: SessionContext, *, event_key: str) -> dict[str, Any]:
    require(context, "team_info")
    with database.cursor() as cursor:
        cursor.execute("SELECT 1 FROM events WHERE event_key = %s", (event_key,))
        if cursor.fetchone() is None:
            raise not_found("event_not_found", f"Event '{event_key}' is not known to StratAI.")
    teams, stored_at = read_event_standings(database, event_key)
    return {"event_key": event_key, "stored_at": stored_at, "teams": teams}


@consistent_reads
def saved_plans(database: Database, context: SessionContext, *, match_key: str) -> dict[str, Any]:
    if not context.can("strategy_tools"):
        require(context, "match_plan_view")
    with database.cursor() as cursor:
        cursor.execute("SELECT mt.alliance_color, mt.team_number FROM matches m LEFT JOIN match_teams mt USING (match_key) "
                       "WHERE m.match_key = %s", (match_key,))
        rows = cursor.fetchall()
        if not rows:
            raise not_found("match_not_found", f"Match '{match_key}' is not known to StratAI.")
        cursor.execute("SELECT payload_json FROM raw_source_payloads WHERE source = %s AND source_object_type = %s "
                       "AND payload_json->>'match_key' = %s ORDER BY id DESC", (COACH_SOURCE, STRATEGY_OBJECT_TYPE, match_key))
        stored = [row[0] for row in cursor.fetchall()]
    robots = {side: {team for color, team in rows if color == side} for side in ("red", "blue")}
    found: dict[str, dict[str, Any]] = {}
    for payload in stored:
        try:
            strategy = Strategy.model_validate(payload.get("strategy"))
        except ValidationError:
            continue
        side = next((s for s, teams in robots.items() if teams and teams == {r.team_number for r in strategy.robots}), None)
        if side and side not in found:
            found[side] = {"side": side, "author": payload.get("author") or "", "saved_at": payload.get("received_at"),
                           "strategy": strategy}
    return {"match_key": match_key, "plans": [found[s] for s in ("red", "blue") if s in found]}


__all__ = ["event_standings", "saved_plans"]
