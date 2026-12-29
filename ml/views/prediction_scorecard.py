"""How often the win chances have been right at one event so far (2026-12-29).

Each played match is predicted again from what was known before its scheduled time, by the rule that serves the match page,
so the number is the one that page shows for the match. It is not a log of what somebody saw: during an event the results
may have been loaded late, and the page then had less to go on.

- A favorite is the side shown above 50%. A match shown at exactly 50%, without a number, or that ended in a tie has no
  right or wrong answer; each is counted apart and never as a miss.
- `expected_right` is what the shown chances themselves promise: ten matches at 70% should give seven. Far fewer than
  expected means the chances were too sure of themselves here.
- Under MIN_TO_JUDGE matches, luck alone moves the share too much to say anything.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from database.connection import Database

MIN_TO_JUDGE = 20  # a judgment: at 20 matches the share is still uncertain by about 10 points either way
TUNED_THROUGH = 2025  # the served rating's settings were chosen on seasons up to this one
STRONG = 0.7  # shown at or above this: a strong favorite, else a close call
EVEN, NO_NUMBER, TIED = "even", "no_number", "tied"


@dataclass(frozen=True)
class PlayedMatch:
    match_key: str
    season: int
    competition_level: str | None
    set_number: int | None
    match_number: int | None
    scheduled_time: datetime
    score_red: int
    score_blue: int
    red: tuple[int, ...]
    blue: tuple[int, ...]


def played_matches(database: Database, event_key: str, as_of: datetime) -> list[PlayedMatch]:
    """The event's matches with a result, scheduled before as_of, in order."""
    with database.cursor() as cursor:
        cursor.execute(
            "SELECT m.match_key, m.season, m.competition_level, m.set_number, m.match_number, m.scheduled_time, "
            "m.score_red, m.score_blue, "
            "array_agg(t.team_number ORDER BY t.team_number) FILTER (WHERE t.alliance_color = 'red'), "
            "array_agg(t.team_number ORDER BY t.team_number) FILTER (WHERE t.alliance_color = 'blue') "
            "FROM matches m JOIN match_teams t USING (match_key) WHERE m.event_key = %s AND m.scheduled_time < %s "
            "AND m.score_red >= 0 AND m.score_blue >= 0 GROUP BY m.match_key ORDER BY m.scheduled_time, m.match_key",
            (event_key, as_of))
        return [PlayedMatch(*row[:8], tuple(row[8] or ()), tuple(row[9] or ())) for row in cursor.fetchall()]


def _summary(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    rows = list(rows)
    return {"matches": len(rows), "right": sum(r["right"] for r in rows),
            "expected_right": round(math.fsum(r["chance"] for r in rows), 1)}


def scorecard(matches: Iterable[PlayedMatch], predict: Callable[[PlayedMatch], float | None]) -> dict[str, Any]:
    """The event's scorecard. `predict` gives the shown chance that red wins, or None without a number."""
    judged, left_out, listed = [], {EVEN: 0, NO_NUMBER: 0, TIED: 0}, []
    for match in matches:
        shown = predict(match)
        winner = None if match.score_red == match.score_blue else "red" if match.score_red > match.score_blue else "blue"
        favorite = None if shown is None or shown == 0.5 else "red" if shown > 0.5 else "blue"
        why = NO_NUMBER if shown is None else TIED if winner is None else EVEN if favorite is None else None
        row = {"match_key": match.match_key, "competition_level": match.competition_level, "set_number": match.set_number,
               "match_number": match.match_number, "favorite": favorite,
               "chance": None if shown is None else round(max(shown, 1 - shown), 2), "winner": winner,
               "right": None if why else favorite == winner, "left_out": why}
        listed.append(row)
        if why:
            left_out[why] += 1
        else:
            judged.append(row)
    return {"all": _summary(judged), "strong": _summary(r for r in judged if r["chance"] >= STRONG),
            "close": _summary(r for r in judged if r["chance"] < STRONG), "left_out": left_out,
            "enough_to_judge": len(judged) >= MIN_TO_JUDGE, "matches": listed}
