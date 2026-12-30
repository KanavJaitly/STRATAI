"""The skills graph: six skills of every team at one event, each compared with the other teams there (2026-12-29).

**The six skills.** Scoring, auto, endgame, defense, feeding, consistency (chosen by Sven Morais, 2026-12-29).

**The number.** For one skill, `standing` is the share of the other teams with a value that this team beats, 0 to 100,
a tie counting half. It says how a team compares here, not how good it is overall, and it predicts nothing. A team
without a value has no standing and a reason, never 0. With fewer than MIN_TEAMS values nobody gets a standing: beating
two teams is not a skill level.

**One source per skill at one event**, so two teams are never compared on different measurements:
- scoring: the scores-only rating, so it always agrees with the order and the win chances built on it (Sven Morais,
  2026-12-30). EPA stands in only when that rating is not loaded, under the rule for auto and endgame;
- auto and endgame: EPA, when at least half the teams have EPA from this season's own game. Otherwise the team's scouts'
  ratings on their match form (`scouting_forms.SKILL_QUESTIONS`);
- defense and feeding: scouts' ratings only (CLAUDE.md's first critical constraint), from the caller's own team's reports
  or the shared observations, whichever covers more teams;
- consistency: Phase 3's consistency rating from the alliance's scores at this event.

A scouted value is the median of at least MIN_OBSERVATIONS_FOR_SCORE reports, as everywhere else. A team's own reports
are used only for a member who may read them (`scouting_view`). Everything is read as of one moment.
"""

from __future__ import annotations

import statistics
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from data.metrics.aggregation import MIN_OBSERVATIONS_FOR_SCORE
from data.season_config import season_config
from database.connection import Database, consistent_reads
from ml.features.assembler import EventHistory, TeamFeatures, build_team_features
from ml.features.roster import list_teams_at_event
from ml.features.scale import ScaleLookup
from ml.ratings.provider import PointInTimeEpaProvider, through_snapshot
from ml.ratings.score_rating import TeamRating
from ml.views.event_analysis import most_teams_lack_epa
from workspaces.errors import not_found
from workspaces.management import require
from workspaces.scouting import latest_reports_before
from workspaces.scouting_forms import SKILL_QUESTIONS
from workspaces.sessions import SessionContext

SKILLS = ("scoring", "auto", "endgame", "defense", "feeding", "consistency")
MIN_TEAMS = 6  # a judgment, not a fitted value

EPA, SCORE_RATING, SCORES = "epa", "score_rating", "event_scores"
OWN_SCOUTS, SHARED_SCOUTS = "own_scouts", "shared_scouting"

# Why a team has no standing in a skill.
NO_VALUE, TOO_FEW_REPORTS, TOO_FEW_TEAMS = "no_value", "too_few_reports", "too_few_teams"
NOT_SCOUTED, SCOUTING_PRIVATE = "not_scouted", "scouting_not_visible_to_you"


@dataclass(frozen=True)
class Value:
    value: float | None
    n: int | None = None  # matches or reports behind it, when the source counts them


@dataclass(frozen=True)
class Side:
    """One skill at one event: its one source and every team's value from it."""

    source: str | None
    values: Mapping[int, Value]
    unavailable: str = "no_value"  # why nobody has a value, when there is no source


def standings(values: Mapping[int, float]) -> dict[int, float]:
    """Each team's share of the other teams it beats, 0 to 100; empty when too few teams have a value."""
    if len(values) < MIN_TEAMS:
        return {}
    everyone = list(values.values())
    return {team: round(100 * (sum(v < mine for v in everyone) + (sum(v == mine for v in everyone) - 1) / 2)
                        / (len(everyone) - 1), 1) for team, mine in values.items()}


def _scouted(ratings: Mapping[int, list[float]]) -> dict[int, Value]:
    return {team: Value(float(statistics.median(given)) if len(given) >= MIN_OBSERVATIONS_FOR_SCORE else None, len(given))
            for team, given in ratings.items()}


def _covered(values: Mapping[int, Value]) -> int:
    return sum(v.value is not None for v in values.values())


def _own_ratings(reports: Mapping[int, list], teams: list[int]) -> dict[str, dict[int, list[float]]]:
    """Every rating the caller's scouts gave, by skill and team."""
    given: dict[str, dict[int, list[float]]] = {skill: {t: [] for t in teams} for skill in (*SKILL_QUESTIONS, "defense", "feeding")}
    for team in teams:
        for report in reports.get(team, []):
            for skill in ("defense", "feeding"):
                if report[skill] is not None:
                    given[skill][team].append(report[skill])
            for answer in report["answers"]:
                for skill, question in SKILL_QUESTIONS.items():
                    if answer["id"] == question["id"] and answer["type"] == "rating":
                        given[skill][team].append(answer["value"])
    return given


def _sides(features: Mapping[int, TeamFeatures], own: Mapping[str, Mapping[int, list[float]]] | None,
           rating: Callable[[int], TeamRating] | None, this_game: Callable[[str | None], bool]) -> dict[str, Side]:
    has_epa = {t: f.epa_total_present and this_game(f.epa_source_event_key) for t, f in features.items()}
    sides: dict[str, Side] = {}
    if features and not most_teams_lack_epa(list(has_epa.values())):
        for skill, field in (("scoring", "epa_total"), ("auto", "epa_auto"), ("endgame", "epa_endgame")):
            sides[skill] = Side(EPA, {t: Value(getattr(f, field) if has_epa[t] else None) for t, f in features.items()})
    else:
        sides["scoring"] = Side(None, {})
        for skill in SKILL_QUESTIONS:
            sides[skill] = Side(OWN_SCOUTS, _scouted(own[skill])) if own else Side(None, {}, SCOUTING_PRIVATE)
    if rating is not None:
        found = {t: rating(t) for t in features}
        sides["scoring"] = Side(SCORE_RATING, {t: Value(r.value if r.seen else None, r.season_matches) for t, r in found.items()})
    for skill in ("defense", "feeding"):
        shared = {t: Value(getattr(f, f"{skill}_score"), getattr(f, f"{skill}_observation_count"))
                  for t, f in features.items()}
        mine = _scouted(own[skill]) if own else {}
        ours = own is not None and _covered(mine) >= _covered(shared)
        sides[skill] = Side(OWN_SCOUTS if ours else SHARED_SCOUTS, mine if ours else shared)
    sides["consistency"] = Side(SCORES, {t: Value(f.consistency_rating, f.matches_used) for t, f in features.items()})
    return sides


def _why_not(side: Side, value: Value, can_view: bool) -> str:
    if side.source is None:
        return side.unavailable
    if value.value is not None:
        return TOO_FEW_TEAMS
    if side.source not in (OWN_SCOUTS, SHARED_SCOUTS):
        return NO_VALUE
    if value.n:
        return TOO_FEW_REPORTS
    return NOT_SCOUTED if can_view else SCOUTING_PRIVATE


@consistent_reads
def event_skills(database: Database, context: SessionContext, *, event_key: str, as_of: datetime,
                 epa_provider: PointInTimeEpaProvider, score_rating: Callable[[int, int], TeamRating] | None) -> dict[str, Any]:
    """Every team's six skills at one event. `score_rating(season, team)` is the scores-only rating at as_of."""
    require(context, "team_analytics")
    with database.cursor() as cursor:
        cursor.execute("SELECT season FROM events WHERE event_key = %s", (event_key,))
        row = cursor.fetchone()
        if row is None:
            raise not_found("event_not_found", f"Event '{event_key}' is not known to StratAI.")
        season = row[0]
        can_view = context.can("scouting_view")
        reports = latest_reports_before(cursor, context.workspace_id, event_key, as_of) if can_view else {}
    teams = list_teams_at_event(database, event_key)
    scales, history = ScaleLookup(database), EventHistory.read(database, event_key)
    epa_provider = through_snapshot(epa_provider, database)
    if hasattr(epa_provider, "prefetched"):
        epa_provider = epa_provider.prefetched(teams)
    features = {t: build_team_features(database, t, event_key, as_of, epa_provider=epa_provider, scale_lookup=scales,
                                       history=history) for t in teams}
    sides = _sides(features, _own_ratings(reports, teams) if can_view else None,
                   None if score_rating is None else lambda team: score_rating(season, team),
                   lambda source: source is not None and scales.event_season(source) == season)
    placed = {skill: standings({t: v.value for t, v in side.values.items() if v.value is not None})
              for skill, side in sides.items()}
    config = season_config(season)
    return {
        "event_key": event_key, "as_of": as_of, "season": season, "game": config.game if config else None,
        "compared_with": "event", "min_teams": MIN_TEAMS,
        "skills": [{"skill": s, "source": sides[s].source, "teams_with_a_value": _covered(sides[s].values)} for s in SKILLS],
        "teams": [{"team_number": team, "skills": {s: _entry(sides[s], team, placed[s].get(team), can_view) for s in SKILLS}}
                  for team in teams]}


def _entry(side: Side, team: int, standing: float | None, can_view: bool) -> dict[str, Any]:
    value = side.values.get(team, Value(None))
    return {"standing": standing, "value": None if value.value is None else round(value.value, 2), "n": value.n,
            "missing": None if standing is not None else _why_not(side, value, can_view)}
