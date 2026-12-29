"""Defending and feeding ideas for one alliance in one match, from this team's scouting (2026-12-29).

**Why not in the strategy engine.** Its odds model gives defending and feeding no effect, because nobody has measured how
many points they are worth (P6-Q11), so it can never prefer them. An invented effect would boost the odds of the
AI's own plans, which CLAUDE.md's critical constraints forbid. So these ideas carry no odds and change none.

**The rule.** Fixed, with no model and no LLM, so every idea can be explained. At most one robot for each role:
- it can do it: the median of at least two scouts' ratings in that role is MIN_RATING or higher;
- it costs little: it is not its alliance's best scorer, and the robot it defends (the opponents' best scorer) or feeds
  (its own alliance's best scorer) stands at least MIN_GAP higher than it in scoring at this event;
- among those, the highest rating, then the lowest scoring, then the lowest team number. One robot never gets both.
Skill comes only from scouting, never from scores (the first critical constraint); scoring is used only to say what a
robot would give up and whom to defend or feed. Without the numbers there is no idea, and the reason is given.

**Status: not proven yet.** MIN_RATING and MIN_GAP are judgments. No result has been measured on a real event.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from database.connection import Database, consistent_reads
from workspaces.errors import invalid_input, not_found
from workspaces.management import require
from workspaces.sessions import SessionContext
from workspaces.skills import event_skills

DEFENSE, FEEDING = "defense", "feeding"
ROLES = (DEFENSE, FEEDING)
MIN_RATING = 3.0  # of 5
MIN_GAP = 15.0  # event standing points, of 100

NOT_ENOUGH_SCOUTING, NOBODY_GOOD, NO_SCORING = "not_enough_scouting", "nobody_rated_high_enough", "scoring_unknown"
NEEDED_FOR_SCORING, ROBOT_BUSY = "better_off_scoring", "only_robot_has_the_other_role"


@dataclass(frozen=True)
class Skill:
    scoring: float | None  # standing at the event, 0 to 100
    ratings: Mapping[str, float | None]  # median scout rating by role; None below two ratings
    reports: Mapping[str, int]


@dataclass(frozen=True)
class Idea:
    role: str
    team: int | None = None
    target: int | None = None
    missing: str | None = None


def _candidates(role: str, ours: Sequence[int], theirs: Sequence[int], skills: Mapping[int, Skill]) -> tuple[list[int], int | None, str | None]:
    """(robots that could take the role, best first; whom to defend or feed; why there is none)."""
    rated = [t for t in ours if skills[t].ratings.get(role) is not None]
    if not rated:
        return [], None, NOT_ENOUGH_SCOUTING
    able = [t for t in rated if skills[t].ratings[role] >= MIN_RATING]
    if not able:
        return [], None, NOBODY_GOOD if len(rated) == len(ours) else NOT_ENOUGH_SCOUTING
    side = theirs if role == DEFENSE else ours
    if any(skills[t].scoring is None for t in {*ours, *side}):
        return [], None, NO_SCORING
    best = lambda teams: min(teams, key=lambda t: (-skills[t].scoring, t))  # noqa: E731
    target, scorer = best(side), best(ours)
    free = [t for t in able if t != scorer and skills[target].scoring - skills[t].scoring >= MIN_GAP]
    free.sort(key=lambda t: (-skills[t].ratings[role], skills[t].scoring, t))
    return free, target, None if free else NEEDED_FOR_SCORING


def ideas(ours: Sequence[int], theirs: Sequence[int], skills: Mapping[int, Skill]) -> list[Idea]:
    """One idea, or the reason for none, for each role."""
    found = {role: _candidates(role, ours, theirs, skills) for role in ROLES}
    # The robot surest of its role is placed first, so the other role goes to somebody else.
    order = sorted(ROLES, key=lambda r: -skills[found[r][0][0]].ratings[r] if found[r][0] else 1.0)
    taken: set[int] = set()
    out = {}
    for role in order:
        able, target, missing = found[role]
        team = next((t for t in able if t not in taken), None)
        if team is None:
            out[role] = Idea(role, missing=missing or ROBOT_BUSY)
        else:
            taken.add(team)
            out[role] = Idea(role, team, target)
    return [out[role] for role in ROLES]


@consistent_reads
def match_role_ideas(database: Database, context: SessionContext, *, match_key: str, side: str, now: datetime,
                     epa_provider: Any, score_rating: Any) -> dict[str, Any]:
    """The ideas for one side of one match, from what was known before it (or now, when it is still to come).
    `score_rating(season, team, as_of)` is the served rating."""
    require(context, "scouting_view")
    with database.cursor() as cursor:
        cursor.execute("SELECT m.event_key, m.scheduled_time, mt.alliance_color, mt.team_number FROM matches m "
                       "LEFT JOIN match_teams mt USING (match_key) WHERE m.match_key = %s ORDER BY mt.team_number", (match_key,))
        rows = cursor.fetchall()
    if not rows:
        raise not_found("match_not_found", f"Match '{match_key}' is not known to StratAI.")
    teams = {color: [r[3] for r in rows if r[2] == color] for color in ("red", "blue")}
    if min(map(len, teams.values())) < 3:
        raise invalid_input("This match does not have three teams on each alliance yet.")
    ours, theirs = (teams["red"], teams["blue"]) if side == "red" else (teams["blue"], teams["red"])
    as_of = min(now, rows[0][1]) if rows[0][1] else now
    event = event_skills(database, context, event_key=rows[0][0], as_of=as_of, epa_provider=epa_provider,
                         score_rating=None if score_rating is None else lambda season, team: score_rating(season, team, as_of))
    entries = {t["team_number"]: t["skills"] for t in event["teams"]}
    nothing = {"standing": None, "value": None, "n": None}  # a team not in the event's roster
    get = lambda team, skill: entries.get(team, {}).get(skill, nothing)  # noqa: E731
    skills = {t: Skill(get(t, "scoring")["standing"], {r: get(t, r)["value"] for r in ROLES}, {r: get(t, r)["n"] or 0 for r in ROLES})
              for t in (*ours, *theirs)}
    return {"match_key": match_key, "event_key": rows[0][0], "side": side, "as_of": as_of, "validation_status": "not_validated",
            "min_rating": MIN_RATING,
            "ideas": [{"role": i.role, "team_number": i.team, "target_team_number": i.target, "missing": i.missing,
                       "rating": None if i.team is None else skills[i.team].ratings[i.role],
                       "reports": None if i.team is None else skills[i.team].reports[i.role],
                       "watch_more": [t for t in ours if skills[t].ratings[i.role] is None] if i.team is None else []}
                      for i in ideas(ours, theirs, skills)]}
