"""Match history retrieval: one team's own scores at one event.

Phase 3 Milestone 4. This is the first read path against the canonical
matches/match_teams tables that Milestone 3's pure statistics functions and
Milestone 1's ScoringProfile are built to consume -- everything here does one
job: turn a (team_number, event_key) into the plain `list[int]` of that team's
own recorded scores, plus the matches_scheduled/matches_used counts
ScoringProfile stores alongside them. It queries the database and returns
plain data; it does not compute an average, a stddev, or anything else --
that is data.metrics.statistics's job, not this module's.

Scope decision: every competition_level at the event is included (qualification
through final), not qualification matches only. The milestone asks for "one
team's match score history at one event", not a qualification-only slice, and
narrowing to quals would be inventing a restriction nobody asked for. This is
a real, documented scope decision, not an oversight: playoff matches are
alliance-selected and can behave differently from a team's standalone
qualification performance, so a future milestone may want a
competition_level-filtered variant. Not built now -- no current consumer has
asked for it.

Reliability decision: a match counts as "used" (played) exactly when this
team's own alliance score is NOT NULL. This relies on an invariant already
established and enforced elsewhere in the pipeline, not re-validated here:
score_red and score_blue are always both NULL or both set (see RUNNING_NOTES
.md's 2026-08-01 "-1 unplayed sentinel" and "one-sided sentinel" decisions,
and data/staging/normalizer.py's handling of TBA's -1 sentinel) -- so there is
no possible state where this team's own alliance has a score but the match is
otherwise unplayed, or vice versa on the other alliance's side.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from database.connection import Database

# Play order: qualification first, then the playoff bracket in bracket order,
# then chronological within a level. Identical to scripts/spot_check.py's
# print_event ordering -- one canonical "play order" convention for the whole
# codebase, not two that could quietly drift apart.
_PLAY_ORDER_SQL = """
    CASE m.competition_level
        WHEN 'qualification' THEN 0 WHEN 'eighthfinal' THEN 1
        WHEN 'quarterfinal' THEN 2 WHEN 'semifinal' THEN 3
        WHEN 'final' THEN 4 ELSE 5 END,
    m.set_number NULLS FIRST, m.match_number NULLS FIRST
"""


@dataclass(frozen=True)
class TeamMatchHistory:
    """One team's match participation and recorded scores at one event.

    matches_scheduled counts every match this team is rostered into at this
    event (match_teams rows), regardless of whether it has been played yet.
    matches_used is len(scores) -- both are carried explicitly, rather than
    leaving a caller to infer one from the other, because ScoringProfile
    stores both for exactly this reason: a team with 2 played and 8 scheduled
    matches is not the same confidence level as one with 2 played and 2
    scheduled, even though both produce a 2-score history.

    scores is in play order (see _PLAY_ORDER_SQL), which is a natural and
    reproducible ordering choice; nothing in Milestone 3's statistics
    functions is order-sensitive today, but a future consumer that wants a
    trend (e.g. "did this team improve across the event") is not something a
    per-match retrieval layer should have to be re-queried to support.

    match_keys (Milestone 10) is every match this team is rostered into at
    this event, in the same play order as scores -- length matches_scheduled,
    not matches_used, since it names the full roster this team's
    matches_scheduled/reliability_score are computed from, not only the
    subset that has been played. Milestone 10's compute_team_metrics traces a
    team_metrics row's lineage to each of these matches' own canonical
    lineage; unplayed-but-scheduled matches are included deliberately, since
    they still feed matches_scheduled and therefore reliability_score, not
    just the matches that contributed a score.
    """

    team_number: int
    event_key: str
    matches_scheduled: int
    matches_used: int
    scores: list[int] = field(default_factory=list)
    match_keys: list[str] = field(default_factory=list)
    # Of matches_scheduled, how many this team should have a result for by now: see _matches_due.
    matches_due: int = 0


def _matches_due(rows: list[tuple[datetime | None, bool]], last_played: datetime | None) -> int:
    """How many of a team's (scheduled time, has a result) matches are due.

    A match is due when it has a result, or when the event has already played a match scheduled at the same time or
    later, so its own result should exist. A match still ahead is not due: it says nothing about the team yet. The
    event's own progress is used rather than the clock, so an event running late does not make waiting matches look
    missed. An unplayed match with no scheduled time cannot be placed, so it is not due."""
    return sum(1 for scheduled, played in rows
               if played or (scheduled is not None and last_played is not None and scheduled <= last_played))


def get_team_match_history(database: Database, team_number: int, event_key: str) -> TeamMatchHistory:
    """Fetch team_number's own score history at event_key.

    A team with no match_teams rows at this event (never attended, or an
    unknown team/event) returns matches_scheduled=0, matches_used=0, scores=[]
    -- the same shape a real team with a genuinely empty history would
    produce. This function does not raise or distinguish "team does not
    exist" from "team exists but wasn't at this event": both are simply
    "no data", and ScoringProfile's own matches_used == 0 invariant already
    treats that case uniformly.
    """
    with database.cursor() as cursor:
        cursor.execute(
            f"""
            SELECT m.match_key, mt.alliance_color, m.score_red, m.score_blue, m.scheduled_time,
                   (SELECT max(p.scheduled_time) FROM matches p
                    WHERE p.event_key = m.event_key AND p.score_red IS NOT NULL)
            FROM match_teams mt
            JOIN matches m ON m.match_key = mt.match_key
            WHERE mt.team_number = %s AND m.event_key = %s
            ORDER BY {_PLAY_ORDER_SQL}
            """,
            (team_number, event_key),
        )
        rows = cursor.fetchall()

    scores: list[int] = []
    match_keys: list[str] = []
    timed: list[tuple[datetime | None, bool]] = []
    for match_key, alliance_color, score_red, score_blue, scheduled_time, _last_played in rows:
        match_keys.append(match_key)
        # alliance_color has no third value to guard against: match_teams'
        # own CHECK constraint (0005_canonical.sql) already restricts it to
        # exactly 'red'/'blue' at the database level, unlike TBA's raw
        # competition_level strings, which had no such enforced vocabulary
        # and needed active normalization (data/staging/normalizer.py).
        own_score = score_red if alliance_color == "red" else score_blue
        timed.append((scheduled_time, own_score is not None))
        if own_score is not None:
            scores.append(own_score)

    return TeamMatchHistory(
        team_number=team_number,
        event_key=event_key,
        matches_scheduled=len(rows),
        matches_used=len(scores),
        scores=scores,
        match_keys=match_keys,
        matches_due=_matches_due(timed, rows[0][5] if rows else None),
    )
