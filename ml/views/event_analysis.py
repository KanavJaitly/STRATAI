"""P5-M4 event analysis: the frozen event-level ordering policy and its evaluation statistics.

Specification: docs/P5Milestones.md, P5-M4 (frozen at P5-M0); decision P5-D6.

**Ordering policy.**
- **Before the event switch point:** raw EPA (`RawEpaRankingBaseline`).
- **The switch point** is the moment every rostered team has played its ⌈n_i/2⌉-th qualification match.
- **After the switch point:** M5 v2, but only if the single measurement in criterion (b) found a paired mean
  difference > 0. Otherwise raw EPA throughout.
- **One model per ordering.** The two scores are on different scales and are never mixed.

**Captain candidates** are the top 8 of the ordering. **Strongest teams** come from the same ordering and never
carry a playoff probability.

**Statistics** (no new ones):
- Spearman per event with Phase 4's own function, averaged over events.
- Captain hit rate is |predicted ∩ actual captains| / 8.
- Paired differences use an event-cluster bootstrap: 1,000 resamples, percentile 95%, following Phase 4's D18 M7
  diagnostic.

Final ranks and alliances are labels only, never inputs.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np

from ml.backtest.metrics import spearman_correlation
from ml.features.assembler import EventHistory, TeamFeatures, build_team_features
from ml.features.roster import list_teams_at_event
from ml.features.scale import ScaleLookup
from ml.validation_scope import (
    REASON_NOT_VALIDATED_FOR_2027,
    REASON_OUTSIDE_MEASURED_WINDOW,
    REASON_TRAINING_SEASON,
    in_measured_window,
    is_training_season,
    score_rating_reason,
    season_of_event,
)
from ml.models.baselines import RawEpaRankingBaseline
from ml.ratings.provider import through_snapshot
from ml.ratings.score_rating import LOW_CONFIDENCE_MATCHES, SCORE_RATING_MODEL_TYPE, TeamRating
from ml.views.strength import TeamStrengthView, build_team_strength
from database.connection import consistent_reads

POLICY_RAW_EPA = "raw_epa"
POLICY_M5V2 = "ranking_xgb_v2"
POLICY_SCORE_RATING = SCORE_RATING_MODEL_TYPE  # when pinned: one ordering before and after the switch point
CAPTAINS = 8
BOOTSTRAP_RESAMPLES = 1000  # Phase 4 precedent (.agent/phase4/results/d18/m07_diagnostics.py)
BOOTSTRAP_SEED = 20261004  # pre-declared for P5-M4

# Criterion (b)'s single measurement decides this (scripts/phase5_m4_event_analysis.py). None means not yet
# measured, which serves raw EPA throughout. tests/test_event_analysis.py pins it to the record.
SERVE_M5V2_AFTER_SWITCH: bool | None = True  # p5_m4_event_analysis.json: +0.0183, CI [0.0082, 0.0288]
RECORD = ".agent/phase5/results/p5_m4_event_analysis.json"
# Shown on the rankings page as it is, so it is written for students, not in statistics terms ("match" is Spearman).
# Measured for version 2 (ml/ratings/team_strength.py); version 1 gave 0.58, 0.74 and 0.81.
EVIDENCE_SCORE_RATING = (
    "Checked on 2026 after the season (208 events): how closely the order matched the final rankings, where 1 is "
    "perfect, was 0.58 before the first match, 0.75 halfway and 0.81 after the last match. The model before it "
    "scored 0.56, 0.61 and 0.63.")
SCORE_RATING_NOTES = {
    REASON_NOT_VALIDATED_FOR_2027: "Not tested on the 2027 game.",
    REASON_TRAINING_SEASON: "This rating was tuned on this season, so its order looks better here than it really is.",
}

VALIDATED_RAW_EPA = "validated"  # the M4 raw-EPA baseline, pre-event included (0.5955)
VALIDATED_AS_MEASURED = "validated_as_measured"
NOT_VALIDATED = "not_validated"
REASON_EPA_MOSTLY_MISSING = "epa_mostly_missing"
DESCRIPTIVE = "descriptive"

LAST_QUALIFICATION_SQL = """
SELECT MAX(scheduled_time) FROM matches
WHERE event_key = %(event)s AND competition_level = 'qualification' AND scheduled_time IS NOT NULL
"""


def last_qualification_time(database, event_key: str) -> datetime | None:
    """The event's last scheduled qualification match (the end of the window M5 v2's ordering was measured in)."""
    with database.cursor() as cursor:
        cursor.execute(LAST_QUALIFICATION_SQL, {"event": event_key})
        row = cursor.fetchone()
    return row[0] if row else None


def most_teams_lack_epa(epa_present: Sequence[bool]) -> bool:
    """True when fewer than half the teams have an EPA. Both orderings were measured on events where EPA exists; with
    most of it missing, raw EPA is largely a list by team number. "Half" is a judgment, not a fitted value."""
    return 2 * sum(epa_present) < len(epa_present)


def nominated(ordering: Sequence[OrderedTeam]) -> list[int]:
    """The top CAPTAINS teams that have a score. A team without one is ranked by its number, which is no evidence."""
    return [o.team_number for o in ordering[:CAPTAINS] if o.score != float("-inf")]


def ordering_validation(model: str, event_key: str, as_of: datetime, switch_time: datetime | None,
                        last_qualification: datetime | None, *,
                        epa_present: Sequence[bool] = ()) -> tuple[str, str | None]:
    """The ordering's (validation status, reason when not validated) (audit 2026-11-26, workstream 3).

    Neither model is validated when most teams lack EPA (`epa_mostly_missing`, audit 2026-12-28). Otherwise raw EPA
    (no fitted parameters) keeps `validated`. M5 v2 is `validated_as_measured` only where P5-M4 (b) measured
    it: an event of a season it was not fit on, after the switch point, while qualification is still in progress
    (ml/validation_scope.py). Elsewhere it is `not_validated`: `training_season` (2024/2025: in-sample) or
    `outside_measured_window` (before the switch, or after the last scheduled qualification match)."""
    if model == POLICY_SCORE_RATING:  # uses no EPA, and no season has validated it
        return NOT_VALIDATED, score_rating_reason(season_of_event(event_key))
    if most_teams_lack_epa(epa_present):
        return NOT_VALIDATED, REASON_EPA_MOSTLY_MISSING
    if model != POLICY_M5V2:
        return VALIDATED_RAW_EPA, None
    if is_training_season(season_of_event(event_key)):
        return NOT_VALIDATED, REASON_TRAINING_SEASON
    if not in_measured_window(as_of, switch_time, last_qualification):
        return NOT_VALIDATED, REASON_OUTSIDE_MEASURED_WINDOW
    return VALIDATED_AS_MEASURED, None


def midpoint_index(n: int) -> int:
    """The 1-based ⌈n/2⌉-th qualification match."""
    return math.ceil(n / 2)


def switch_time(team_matches: Mapping[int, Sequence[datetime]]) -> datetime | None:
    """The scheduled time of the last team's ⌈n_i/2⌉-th qualification match (the event switch point)."""
    times = [sorted(matches)[midpoint_index(len(matches)) - 1] for matches in team_matches.values() if matches]
    return max(times) if times else None


def policy_model(switch_passed: bool, serve_m5v2_after_switch: bool | None = None) -> str:
    """The model the frozen policy serves: M5 v2 only after the switch, and only if (b) measured it better."""
    serve = SERVE_M5V2_AFTER_SWITCH if serve_m5v2_after_switch is None else serve_m5v2_after_switch
    return POLICY_M5V2 if switch_passed and serve else POLICY_RAW_EPA


@dataclass(frozen=True)
class OrderedTeam:
    rank: int
    team_number: int
    score: float


def order_teams(teams: Sequence[TeamFeatures], score: Callable[[TeamFeatures], float]) -> list[OrderedTeam]:
    """Strongest first. Ties (e.g. two teams without EPA under raw EPA, both -inf) break by team number."""
    scored = sorted(((score(t), t.team_number) for t in teams), key=lambda st: (-st[0], st[1]))
    return [OrderedTeam(i, team, value) for i, (value, team) in enumerate(scored, start=1)]


def score_rating_ordering(ratings: Mapping[int, TeamRating]) -> list[OrderedTeam]:
    """The scores-only order. A team with no match on record has no score and comes last, by number (better than
    placing it at the average in all three backtest seasons)."""
    scored = sorted(((r.value if r.seen else float("-inf"), t) for t, r in ratings.items()),
                    key=lambda st: (-st[0], st[1]))
    return [OrderedTeam(i, team, value) for i, (value, team) in enumerate(scored, start=1)]


def score_rating_evidence(ratings: Mapping[int, TeamRating], reason: str) -> str:
    """What the scores-only order rests on, and how much of this season it has seen."""
    thin = sum(r.season_matches < LOW_CONFIDENCE_MATCHES for r in ratings.values())
    early = (f"Low confidence: {thin} of {len(ratings)} teams have played fewer than {LOW_CONFIDENCE_MATCHES} matches "
             "this season, so their place rests mostly on last season or is unknown. ") if thin else ""
    return f"{SCORE_RATING_NOTES[reason]} {early}{EVIDENCE_SCORE_RATING}"


def event_spearman(scores: Mapping[int, float], final_ranks: Mapping[int, int]) -> float | None:
    """Spearman(score, -final rank) over teams with both: Phase 4's statistic (ranking_midpoint)."""
    teams = sorted(t for t in scores if t in final_ranks)
    if len(teams) < 2:
        return None
    return spearman_correlation([scores[t] for t in teams], [-final_ranks[t] for t in teams])


def captain_hit_rate(ordering: Sequence[OrderedTeam], actual_captains: set[int]) -> float:
    predicted = {o.team_number for o in ordering[:CAPTAINS]}
    return len(predicted & actual_captains) / CAPTAINS


def paired_bootstrap(differences: Sequence[float], *, resamples: int = BOOTSTRAP_RESAMPLES,
                     seed: int = BOOTSTRAP_SEED) -> dict[str, float | int]:
    """Mean of per-event paired differences and its event-bootstrap percentile 95% CI."""
    values = np.asarray(differences, dtype=float)
    rng = np.random.default_rng(seed)
    means = [float(values[rng.integers(0, len(values), len(values))].mean()) for _ in range(resamples)]
    return {"events": len(values), "mean_difference": float(values.mean()),
            "ci95": [float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))],
            "resamples": resamples, "seed": seed}


# --- serving: the switch point from the canonical schedule ------------------------------------

QUAL_SCHEDULE_SQL = """
SELECT mt.team_number, m.scheduled_time, (m.score_red IS NOT NULL AND m.score_blue IS NOT NULL) AS completed
FROM matches m JOIN match_teams mt ON mt.match_key = m.match_key
WHERE m.event_key = %(event)s AND m.competition_level = 'qualification' AND m.scheduled_time IS NOT NULL
ORDER BY mt.team_number, m.scheduled_time, m.match_key
"""


@dataclass(frozen=True)
class SwitchState:
    passed: bool
    switch_time: datetime | None  # the last team's ⌈n_i/2⌉-th scheduled qualification match
    teams: int


def serving_switch(database, event_key: str, as_of: datetime) -> SwitchState:
    """Whether every rostered team has played its ⌈n_i/2⌉-th qualification match before as_of.

    n_i counts the team's scheduled qualification matches in the canonical schedule. The evaluation counted the
    frame's retained rows instead (DQ'd and unplayed matches excluded), so the two can differ by a match at
    events with DQs.
    """
    schedule: dict[int, list[tuple[datetime, bool]]] = {}
    with database.cursor() as cursor:
        cursor.execute(QUAL_SCHEDULE_SQL, {"event": event_key})
        for team, when, completed in cursor.fetchall():
            schedule.setdefault(team, []).append((when, completed))
    if not schedule:
        return SwitchState(False, None, 0)
    midpoints = [matches[midpoint_index(len(matches)) - 1] for matches in schedule.values()]
    switch = max(when for when, _ in midpoints)
    passed = all(completed and when < as_of for when, completed in midpoints)
    return SwitchState(passed, switch, len(schedule))


# --- the event-level service (P7-M4: extracted unchanged from api/routes/event_analysis.py) -----------------------


class M5V2Required(RuntimeError):
    """The switch point has passed, so the frozen policy serves M5 v2, but no M5 v2 model was supplied."""


@dataclass(frozen=True)
class EventAnalysis:
    """The P5-M4 analysis of one event at one moment, before labelling and serialization."""

    switch: SwitchState
    model: str  # POLICY_RAW_EPA, POLICY_M5V2 or POLICY_SCORE_RATING
    features: list[TeamFeatures]
    views: list[TeamStrengthView]
    ordering: list[OrderedTeam]
    score_ratings: Mapping[int, TeamRating] = field(default_factory=dict)  # POLICY_SCORE_RATING only


@consistent_reads
def analyze_event(
    database, event_key: str, as_of: datetime, *, epa_provider,
    m5v2_predict_rating: Callable[[TeamFeatures], float] | None,
    score_rating: Callable[[int], TeamRating] | None = None,
) -> EventAnalysis:
    """The frozen P5-M4 policy: raw EPA before the switch point, M5 v2 after it, one model per ordering. With
    `score_rating` (a team's scores-only rating at as_of) that rating orders the event instead, at every moment.

    Every attending team's features and strength view are built at as_of. Raises M5V2Required when the policy needs
    M5 v2 and none is supplied (checked before any feature is built); SilentFallbackError propagates.
    """
    switch = serving_switch(database, event_key, as_of)
    model = POLICY_SCORE_RATING if score_rating is not None else policy_model(switch.passed)
    if model == POLICY_M5V2 and m5v2_predict_rating is None:
        raise M5V2Required(event_key)
    scales = ScaleLookup(database)
    epa_provider = through_snapshot(epa_provider, database)  # one connection, not one per EPA lookup
    teams = list_teams_at_event(database, event_key)
    # The event's rows (and, for the Statbotics source, the teams' EPA candidates) read once, as in the qualification
    # forecast; every team's features and strength view apply as_of to them (2026-11-16, hosted rankings ~5-8 s).
    history = EventHistory.read(database, event_key)
    if hasattr(epa_provider, "prefetched"):
        epa_provider = epa_provider.prefetched(teams)
    features = [build_team_features(database, t, event_key, as_of, epa_provider=epa_provider, scale_lookup=scales,
                                    history=history) for t in teams]
    views = [build_team_strength(database, t, event_key, as_of, epa_provider=epa_provider, scale_lookup=scales,
                                 history=history) for t in teams]
    if score_rating is not None:
        ratings = {t: score_rating(t) for t in teams}
        return EventAnalysis(switch, model, features, views, score_rating_ordering(ratings), ratings)
    score = m5v2_predict_rating if model == POLICY_M5V2 else RawEpaRankingBaseline().predict_rating
    return EventAnalysis(switch, model, features, views, order_teams(features, score))
