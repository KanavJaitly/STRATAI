"""Discovery reads (P7-M4, P7-Q8): the events of a season, an event's teams, and an event's matches.

Read-only views of the canonical tables (events, teams, matches, match_teams), so a client can find an event, a team
or a match before asking for an analysis.

**Point in time.**
- **Qualification schedule.** Always visible: it is published before the event.
- **Playoff matches.** A playoff match is listed only once it was scheduled before `as_of`. Its alliances are the
  alliance-selection outcome, and which alliances fill a later bracket match reveals earlier results (data/replay.py:
  playoff matches "appear only once played"). A playoff match with no scheduled time is never listed.
- **Results.** A result is visible only for a match scheduled before `as_of`, the same availability rule the feature
  assembler uses (ml.features.assembler: `scheduled_time < as_of`). A match with no scheduled time cannot be placed
  in time, so its result is withheld too. A withheld result is null with its reason, never a 0.

**Honest limits** (shared with the feature assembler):
- `scheduled_time` is TBA's planned time, not when the match was played or posted. At an event running late, a
  result can become visible between its scheduled time and its real time.
- Disqualifications come with the result they belong to; surrogates are part of the published schedule. Both are read
  from TBA's untouched match record (`dq_team_keys`, `surrogate_team_keys`), which the canonical tables do not carry.
- A visible result is the score as stored now, which may include later corrections, not the score as first posted.
- The canonical tables hold no actual or post-result time, so no tighter rule is available without a decision.

The roster is ml.features.roster.list_teams_at_event, the roster every other view uses.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from database.connection import Database
from ml.features.roster import list_teams_at_event

QUALIFICATION = "qualification"
RESULT_NOT_BEFORE_AS_OF = "not_scheduled_before_as_of"
RESULT_NO_SCHEDULED_TIME = "no_scheduled_time"
RESULT_NOT_PLAYED = "not_played"


@dataclass(frozen=True)
class EventSummary:
    event_key: str
    season: int
    name: str | None
    start_date: date | None
    end_date: date | None
    city: str | None
    state_province: str | None  # events.state_prov, named as on teams (P7-D4)
    country: str | None


@dataclass(frozen=True)
class RosterTeam:
    team_number: int
    name: str | None
    city: str | None
    state_province: str | None
    country: str | None
    rookie_year: int | None


@dataclass(frozen=True)
class MatchResult:
    score_red: int
    score_blue: int
    winning_alliance: str | None  # "red", "blue" or "tie" (data/staging/normalizer.py); null only if none recorded


@dataclass(frozen=True)
class ScheduledMatch:
    match_key: str
    competition_level: str | None
    set_number: int | None
    match_number: int | None
    scheduled_time: datetime | None
    red_team_numbers: list[int]
    blue_team_numbers: list[int]
    result: MatchResult | None
    result_withheld_reason: str | None
    surrogate_team_numbers: list[int] = field(default_factory=list)
    disqualified_team_numbers: list[int] = field(default_factory=list)  # empty while the result is withheld


@dataclass(frozen=True)
class EventDataStatus:
    """How current an event's stored data is. `last_checked_at`: when a sync of the event last finished successfully,
    changed or not. `last_changed_at`: when one of its stored matches last changed. Null when there is none."""

    event_key: str
    last_checked_at: datetime | None
    last_changed_at: datetime | None
    in_progress: bool


def season_events(database: Database, season: int) -> list[EventSummary]:
    """Every event of a season, by start date then key (events without a start date last)."""
    with database.cursor() as cursor:
        cursor.execute(
            "SELECT event_key, season, name, start_date, end_date, city, state_prov, country "
            "FROM events WHERE season = %s ORDER BY start_date NULLS LAST, event_key", (season,))
        return [EventSummary(*row) for row in cursor.fetchall()]


def event_roster(database: Database, event_key: str) -> list[RosterTeam]:
    """The event's roster (list_teams_at_event), with each team's details; a team missing from `teams` keeps its
    number with null details."""
    numbers = list_teams_at_event(database, event_key)
    if not numbers:
        return []
    with database.cursor() as cursor:
        cursor.execute("SELECT team_number, name, city, state_province, country, rookie_year FROM teams "
                       "WHERE team_number = ANY(%s)", (numbers,))
        details = {row[0]: row for row in cursor.fetchall()}
    return [RosterTeam(*details[n]) if n in details else RosterTeam(n, None, None, None, None, None)
            for n in numbers]


def event_data_status(database: Database, event_key: str, now: datetime) -> EventDataStatus:
    """When the event's data was last checked and last changed, and whether the event is being played now.

    The event's dates are local calendar dates without a timezone, so "now" counts as during the event if it is one of
    those dates anywhere in the world."""
    from data.metrics.compute import PIPELINE_NAME as METRICS_PIPELINE

    with database.cursor() as cursor:
        cursor.execute(
            "SELECT start_date, end_date, "
            "(SELECT max(finished_at) FROM pipeline_runs WHERE scope_key = e.event_key AND status = 'succeeded' "
            " AND pipeline_name <> %s), "
            "(SELECT max(last_updated) FROM matches WHERE event_key = e.event_key) "
            "FROM events e WHERE e.event_key = %s", (METRICS_PIPELINE, event_key))
        row = cursor.fetchone()
    start, end, checked, changed = row if row is not None else (None, None, None, None)
    earliest, latest = (now - timedelta(hours=12)).date(), (now + timedelta(hours=14)).date()
    in_progress = start is not None and start <= latest and (end or start) >= earliest
    return EventDataStatus(event_key, checked, changed, in_progress)


_TEAM_KEY = re.compile(r"^frc(\d+)[A-Z]?$")


def _listed_teams(raw: object, on_alliance: list[int]) -> list[int]:
    """The teams TBA lists under one of an alliance's `*_team_keys`, limited to teams on that alliance. Anything that
    is not a list of team keys is read as none."""
    if not isinstance(raw, list):
        return []
    found = {int(m.group(1)) for key in raw if isinstance(key, str) and (m := _TEAM_KEY.match(key))}
    return [team for team in on_alliance if team in found]


def _raw_alliances(database: Database, event_key: str) -> dict[str, dict]:
    """match_key -> TBA's `alliances` object from the match's current raw record."""
    with database.cursor() as cursor:
        cursor.execute(
            "SELECT m.match_key, r.payload_json->'alliances' FROM matches m JOIN raw_source_payloads r "
            "ON r.source = 'tba' AND r.source_object_type = 'match' AND r.source_object_id = m.match_key "
            "AND r.is_current WHERE m.event_key = %s ORDER BY r.id", (event_key,))
        return {key: value for key, value in cursor.fetchall() if isinstance(value, dict)}


def event_matches(database: Database, event_key: str, as_of: datetime) -> list[ScheduledMatch]:
    """The event's matches available at `as_of` (the module's point-in-time rules), in schedule order: scheduled
    time, then qualification before playoffs, set and match number; untimed qualification matches last."""
    with database.cursor() as cursor:
        cursor.execute(
            "SELECT m.match_key, m.competition_level, m.set_number, m.match_number, m.scheduled_time, "
            "m.score_red, m.score_blue, m.winning_alliance FROM matches m WHERE m.event_key = %s "
            "ORDER BY m.scheduled_time NULLS LAST, (m.competition_level = %s) DESC, m.set_number NULLS FIRST, "
            "m.match_number NULLS LAST, m.match_key", (event_key, QUALIFICATION))
        rows = [row for row in cursor.fetchall()
                if row[1] == QUALIFICATION or (row[4] is not None and row[4] < as_of)]
        cursor.execute(
            "SELECT mt.match_key, mt.alliance_color, mt.team_number FROM match_teams mt "
            "JOIN matches m ON m.match_key = mt.match_key WHERE m.event_key = %s "
            "ORDER BY mt.match_key, mt.station_position NULLS LAST, mt.team_number", (event_key,))
        alliances: dict[tuple[str, str], list[int]] = {}
        for match_key, color, team in cursor.fetchall():
            alliances.setdefault((match_key, color), []).append(team)
    raw = _raw_alliances(database, event_key)

    def listed(key: str, name: str) -> list[int]:
        sides = raw.get(key, {})
        return [team for color in ("red", "blue") if isinstance(side := sides.get(color), dict)
                for team in _listed_teams(side.get(name), alliances.get((key, color), []))]

    out = []
    for key, level, set_number, number, scheduled, red, blue, winner in rows:
        if scheduled is None:
            result, reason = None, RESULT_NO_SCHEDULED_TIME
        elif not scheduled < as_of:
            result, reason = None, RESULT_NOT_BEFORE_AS_OF
        elif red is None or blue is None:
            result, reason = None, RESULT_NOT_PLAYED
        else:
            result, reason = MatchResult(red, blue, winner), None
        out.append(ScheduledMatch(key, level, set_number, number, scheduled, alliances.get((key, "red"), []),
                                  alliances.get((key, "blue"), []), result, reason,
                                  listed(key, "surrogate_team_keys"),
                                  listed(key, "dq_team_keys") if result is not None else []))
    return out


@dataclass(frozen=True)
class TeamEventResults:
    """One team's results at one event, counted as the team page counts them (frontend/src/dashboard/teamResults.ts)."""

    played: int
    wins: int
    ties: int
    losses: int
    disqualified: int  # in no other count: the alliance's result is not the team's
    no_winner: int  # a result without a recorded winner is not a loss
    average_score: float | None  # the team's own alliance's score, over the matches played


def team_season_results(database: Database, team_number: int, season: int, as_of: datetime) -> dict[str, TeamEventResults]:
    """event_key -> the team's results there, from the matches with a result at `as_of` (event_matches' rule)."""
    with database.cursor() as cursor:
        cursor.execute(
            "SELECT m.event_key, mt.alliance_color, m.score_red, m.score_blue, m.winning_alliance, "
            "r.payload_json->'alliances'->mt.alliance_color->'dq_team_keys' "
            "FROM match_teams mt JOIN matches m USING (match_key) "
            "LEFT JOIN LATERAL (SELECT payload_json FROM raw_source_payloads WHERE source = 'tba' "
            "  AND source_object_type = 'match' AND source_object_id = m.match_key AND is_current "
            "  ORDER BY id DESC LIMIT 1) r ON TRUE "
            "WHERE mt.team_number = %s AND m.season = %s AND m.scheduled_time < %s AND m.score_red IS NOT NULL "
            "AND m.score_blue IS NOT NULL", (team_number, season, as_of))
        rows = cursor.fetchall()
    scores: dict[str, list[int]] = {}
    outcomes: dict[str, Counter[str]] = {}
    for event_key, color, red, blue, winner, dq in rows:
        scores.setdefault(event_key, []).append(red if color == "red" else blue)
        outcome = ("disqualified" if _listed_teams(dq, [team_number]) else "no_winner" if not winner
                   else "ties" if winner == "tie" else "wins" if winner == color else "losses")
        outcomes.setdefault(event_key, Counter())[outcome] += 1
    return {key: TeamEventResults(len(own), counts["wins"], counts["ties"], counts["losses"], counts["disqualified"],
                                  counts["no_winner"], sum(own) / len(own))
            for key, own in scores.items() for counts in [outcomes[key]]}


__all__ = [
    "EventDataStatus", "EventSummary", "MatchResult", "RESULT_NOT_BEFORE_AS_OF", "RESULT_NOT_PLAYED", "RESULT_NO_SCHEDULED_TIME",
    "RosterTeam", "ScheduledMatch", "event_data_status", "event_matches", "event_roster", "season_events",
    "TeamEventResults", "team_season_results",
]
