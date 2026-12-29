"""What kind of robot each team at an event seems to be, read from this team's own scouting (2026-12-29).

**The types.** Defender, feeder, scorer, climber, auto specialist, all-round, still developing. They describe how a robot
plays, in any game: nothing here names a game piece.

**The rule**, in order. It is a fixed rule with no model and no LLM, so every answer can be explained:
1. Fewer than MIN_MATCHES watched matches: no type, "watch it more".
2. It defended (or fed) in at least ROLE_SHARE of the matches our scouts watched: a defender (or feeder), whichever it
   did more. "Did it" means a scout rated it ROLE_RATING or higher. This comes only from scouting, never from scores
   (CLAUDE.md's first critical constraint).
3. Otherwise by its standings at the event in scoring, auto and endgame (workspaces/skills.py; needs all three):
   all at least GOOD: all-round; none above LOW: still developing; else the type of its best one.

`sure` is False when the call was close or rests on few matches; the page then says "probably".

**Status: not proven yet.** The limits below are judgments, set on invented seasons (scripts/season_sim). They were
right for 91 of 102 robots there, and nobody has checked them on a real event. A type feeds no rating, prediction or strategy.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from database.connection import Database, consistent_reads
from workspaces.management import require
from workspaces.scouting import latest_reports_before
from workspaces.sessions import SessionContext
from workspaces.skills import event_skills

DEFENDER, FEEDER, SCORER, CLIMBER = "defender", "feeder", "scorer", "climber"
AUTO, ALL_ROUND, DEVELOPING = "auto", "all_round", "developing"
TYPES = (SCORER, AUTO, CLIMBER, DEFENDER, FEEDER, ALL_ROUND, DEVELOPING)

MIN_MATCHES = 3
SURE_MATCHES = 5
ROLE_RATING = 2
ROLE_SHARE, SURE_ROLE_SHARE = 0.5, 0.65
GOOD, LOW, SURE_LEAD = 60.0, 45.0, 15.0

TOO_FEW_MATCHES, SKILL_MISSING = "too_few_matches", "skill_missing"
BY_SKILL = {"scoring": SCORER, "auto": AUTO, "endgame": CLIMBER}


@dataclass(frozen=True)
class Guess:
    kind: str | None
    sure: bool = False
    missing: str | None = None


def classify(watched: int, defended: int, fed: int, standings: Mapping[str, float | None]) -> Guess:
    """The type of one robot from how often it was seen defending and feeding, and its event standings (0 to 100)."""
    if watched < MIN_MATCHES:
        return Guess(None, missing=TOO_FEW_MATCHES)
    enough = watched >= SURE_MATCHES
    share, role = max((defended / watched, DEFENDER), (fed / watched, FEEDER))
    if share >= ROLE_SHARE:
        return Guess(role, enough and share >= SURE_ROLE_SHARE)
    skills = [(standings.get(skill), kind) for skill, kind in BY_SKILL.items()]
    if any(value is None for value, _ in skills):
        return Guess(None, missing=SKILL_MISSING)
    ranked = sorted(skills, reverse=True)
    best, worst = ranked[0][0], ranked[-1][0]
    if worst >= GOOD:
        return Guess(ALL_ROUND, enough and worst >= GOOD + SURE_LEAD / 2)
    if best <= LOW:
        return Guess(DEVELOPING, enough and best <= LOW - SURE_LEAD / 2)
    return Guess(ranked[0][1], enough and best - ranked[1][0] >= SURE_LEAD)


WON_SQL = """
SELECT mt.team_number, count(*),
       count(*) FILTER (WHERE CASE WHEN mt.alliance_color = 'red' THEN m.score_red > m.score_blue
                                   ELSE m.score_blue > m.score_red END)
FROM matches m JOIN match_teams mt USING (match_key)
WHERE m.event_key = %s AND m.scheduled_time < %s AND m.competition_level = 'qualification'
  AND m.score_red >= 0 AND m.score_blue >= 0
GROUP BY mt.team_number
"""


def _watched(reports: list[dict[str, Any]]) -> tuple[int, int, int]:
    """(matches watched, matches it defended in, matches it fed in): a match two scouts watched counts once."""
    def matches(skill: str | None) -> int:
        return len({r["match_key"] for r in reports if skill is None or (r[skill] or 0) >= ROLE_RATING})
    return matches(None), matches("defense"), matches("feeding")


@consistent_reads
def event_robot_types(database: Database, context: SessionContext, *, event_key: str, as_of: datetime, epa_provider: Any,
                      score_rating: Any) -> dict[str, Any]:
    """Every team's type at one event, and how each type has done in the qualification matches so far."""
    require(context, "scouting_view")
    skills = event_skills(database, context, event_key=event_key, as_of=as_of, epa_provider=epa_provider,
                          score_rating=score_rating)
    with database.cursor() as cursor:
        reports = latest_reports_before(cursor, context.workspace_id, event_key, as_of)
        cursor.execute(WON_SQL, (event_key, as_of))
        results = {team: (played, won) for team, played, won in cursor.fetchall()}
    teams, kinds = [], Counter()
    played, won = Counter(), Counter()
    for entry in skills["teams"]:
        team = entry["team_number"]
        watched, defended, fed = _watched(reports.get(team, []))
        guess = classify(watched, defended, fed, {s: entry["skills"][s]["standing"] for s in BY_SKILL})
        teams.append({"team_number": team, "type": guess.kind, "sure": guess.sure, "missing": guess.missing,
                      "matches_watched": watched, "matches_defended": defended, "matches_fed": fed})
        if guess.kind:
            kinds[guess.kind] += 1
            count, wins = results.get(team, (0, 0))
            played[guess.kind] += count
            won[guess.kind] += wins
    return {"event_key": event_key, "as_of": as_of, "validation_status": "not_validated", "min_matches": MIN_MATCHES,
            "teams": teams,
            "types": [{"type": k, "teams": kinds[k], "matches_played": played[k], "matches_won": won[k]} for k in TYPES]}
