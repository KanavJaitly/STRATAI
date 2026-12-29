"""P5-M4: the event analysis endpoint (pre-event and in-event).

    GET /events/{event_key}/analysis[?as_of=<ISO-8601 with offset>]

Every element carries a validation_status:

* **Ordering:** a predicted qualification ordering under the frozen event-level policy (ml.views.event_analysis).
  - Before the event switch point it is raw EPA, `validated` (D18 M4 baseline).
  - After the switch it is M5 v2, `validated_as_measured` (P5-M4 criterion (b)). One model per ordering.
* **Captain candidates:** the top 8 of the ordering, `validated_as_measured` (P5-M4 (c)). Improvement over raw
  EPA is not claimed.
* **Strongest teams:** the same ordering's top 8, with no playoff probability (unvalidated until the playoff
  track).
* **Team comparison:** each attending team's P5-M3 strength view, `descriptive`.

Final rankings and alliances are never inputs.

Codes:
- event_not_found;
- model_not_loaded (M5 v2 needed after the switch but not pinned);
- epa_source_not_loaded, epa_source_incomplete, epa_source_pending;
- invalid_as_of.
"""

from __future__ import annotations

from datetime import datetime
from http import HTTPStatus

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel

from ml.validation_scope import REASON_OUTSIDE_MEASURED_WINDOW, REASON_TRAINING_SEASON, is_training_season, season_of_event
from api.contract import error_responses
from api.dependencies import get_database, get_epa_source, get_ranking_model, get_score_rating
from api.ml_loading import ServedEpaSource, ServedModel
from api.routes.common import (
    CODE_EPA_SOURCE_INCOMPLETE,
    CODE_EPA_SOURCE_NOT_LOADED,
    CODE_EPA_SOURCE_PENDING,
    CODE_EVENT_NOT_FOUND,
    EpaSourceInfo,
    epa_info,
    epa_source_incomplete_error,
    event_not_found_error,
    require_epa_source,
)
from api.routes.common import AS_OF_DESCRIPTION, CODE_INVALID_AS_OF, CODE_MODEL_NOT_LOADED, model_not_loaded_error, parse_as_of
from database.connection import Database
from ml.features.assembler import TeamFeatures
from ml.features.roster import event_exists
from ml.ratings.statbotics_primary import SilentFallbackError
from ml.views.event_analysis import (
    DESCRIPTIVE,
    POLICY_M5V2,
    POLICY_SCORE_RATING,
    NOT_VALIDATED,
    VALIDATED_AS_MEASURED,
    VALIDATED_RAW_EPA,
    last_qualification_time,
    most_teams_lack_epa,
    nominated,
    ordering_validation,
    score_rating_evidence,
    REASON_EPA_MOSTLY_MISSING,
    M5V2Required,
    analyze_event,
)
from ml.views.strength import TeamStrengthView

# Why an element is not validated (ml/validation_scope.py; audit 2026-11-26, workstream 3).
NOT_VALIDATED_NOTES = {
    REASON_EPA_MOSTLY_MISSING: "most teams here have no EPA, so this order says little about strength; teams without "
                               "a score are listed by number.",
    REASON_TRAINING_SEASON: "the ranking model was fit on this season, so this ordering is in-sample, not validated.",
    REASON_OUTSIDE_MEASURED_WINDOW: "measured only after the switch point while qualification is in progress; not "
                                    "validated at this moment.",
}

router = APIRouter(tags=["event analysis"])

EVIDENCE_RAW_EPA = ("Raw EPA (D18 M4 baseline): mean per-event Spearman 0.5955 against final qualification rank, "
                    "held-out 2026, 208 events; pre-event orderings included.")
EVIDENCE_M5V2 = ("M5 v2 after the event switch point, measured once (P5-M4 (b), "
                 ".agent/phase5/results/p5_m4_event_analysis.json): mean Spearman 0.6138 vs raw EPA 0.5955 at the "
                 "same snapshot; paired difference +0.0183, event-bootstrap 95% CI [0.0082, 0.0288], 208 events.")
EVIDENCE_CAPTAINS_PRE = ("Captain hit rate (top 8 vs actual alliance captains), pre-event: 0.4207 (95% CI "
                         "0.4056-0.4357), 208 events (P5-M4 (c)).")
EVIDENCE_CAPTAINS_SWITCH = ("Captain hit rate at the switch point: 0.4255 under the policy vs 0.4207 for raw EPA; "
                            "paired 95% CI [-0.0126, 0.0198] includes 0, so no improvement over raw EPA is claimed "
                            "(P5-M4 (c)).")
CAPTAINS_SCORE_RATING = ("The top 8 of this order. Checked on 2026 after the season (208 events): it named 64% of the "
                         "final top 8 before the first match and 72% halfway. Not tested on the 2027 game.")
STRONGEST_NOTE = "Ordering only: no playoff or alliance-success probability is served (unvalidated; Phase 6)."


class RankedTeam(BaseModel):
    rank: int
    team_number: int
    # Null (ranked last) for a team with no prior EPA under raw EPA, or with no match on record under the scores-only
    # rating.
    score: float | None
    epa_value_source: str | None
    epa_source_state: str | None
    epa_source_event_key: str | None


class EventOrdering(BaseModel):
    model: str
    switch_point_passed: bool
    switch_time: datetime | None
    validation_status: str
    evidence: str
    teams: list[RankedTeam]


class LabelledTeams(BaseModel):
    validation_status: str
    evidence: str
    team_numbers: list[int]


class TeamComparison(BaseModel):
    validation_status: str
    teams: list[TeamStrengthView]


class EventAnalysisResponse(BaseModel):
    event_key: str
    as_of: datetime
    ordering: EventOrdering
    captain_candidates: LabelledTeams
    strongest_teams: LabelledTeams
    team_comparison: TeamComparison
    epa: EpaSourceInfo
    ranking_model_sha256: str | None


@router.get(
    "/events/{event_key}/analysis",
    response_model=EventAnalysisResponse,
    summary="Event analysis: ordering, captain candidates, strongest teams, team comparison",
    description="The frozen P5-M4 ordering policy as of a point in time. Every element carries its validation "
                "status; no playoff probability is served. The team comparison's reliability_score is an INTERIM "
                "placeholder (100 * matches_used / matches_scheduled, an attendance ratio, not a robot-failure "
                "measure; docs/metrics_pipeline.md section 6.3).",
    responses=error_responses({
        HTTPStatus.NOT_FOUND: [CODE_MODEL_NOT_LOADED, CODE_EPA_SOURCE_NOT_LOADED, CODE_EVENT_NOT_FOUND],
        HTTPStatus.UNPROCESSABLE_ENTITY: [CODE_INVALID_AS_OF, CODE_EPA_SOURCE_INCOMPLETE, CODE_EPA_SOURCE_PENDING],
    }, validates_input=False),  # a path segment and a raw as_of string (checked by parse_as_of: invalid_as_of)
)
def event_analysis(
    event_key: str = Path(min_length=1),
    as_of: str | None = Query(default=None, description=AS_OF_DESCRIPTION),
    database: Database = Depends(get_database),
    served: ServedModel | None = Depends(get_ranking_model),
    score_rating: ServedModel | None = Depends(get_score_rating),
    epa_source: ServedEpaSource | None = Depends(get_epa_source),
) -> EventAnalysisResponse:
    epa_source = require_epa_source(epa_source)
    when = parse_as_of(as_of)
    if not event_exists(database, event_key):
        raise event_not_found_error(event_key)
    try:
        analysis = analyze_event(database, event_key, when, epa_provider=epa_source.provider,
                                 m5v2_predict_rating=served.model.predict_rating if served is not None else None,
                                 score_rating=None if score_rating is None else
                                 lambda team: score_rating.model.rating(season_of_event(event_key), team, when))
    except M5V2Required:
        raise model_not_loaded_error("ranking_xgb_v2 (M5 v2)", "the event switch point has passed, so the frozen policy serves M5 v2")
    except SilentFallbackError as exc:
        raise epa_source_incomplete_error(exc) from exc
    switch, model, features, views, ordering = (analysis.switch, analysis.model, analysis.features, analysis.views,
                                                analysis.ordering)
    by_team: dict[int, TeamFeatures] = {f.team_number: f for f in features}
    ranked = [RankedTeam(rank=o.rank, team_number=o.team_number,
                         score=o.score if o.score != float("-inf") else None,
                         epa_value_source=by_team[o.team_number].epa_value_source,
                         epa_source_state=by_team[o.team_number].epa_source_state,
                         epa_source_event_key=by_team[o.team_number].epa_source_event_key) for o in ordering]
    last_qualification = last_qualification_time(database, event_key)
    epa_present = [f.epa_total_present for f in features]
    status, reason = ordering_validation(model, event_key, when, switch.switch_time, last_qualification,
                                         epa_present=epa_present)
    evidence = EVIDENCE_M5V2 if model == POLICY_M5V2 else EVIDENCE_RAW_EPA
    if model == POLICY_SCORE_RATING:
        evidence = score_rating_evidence(analysis.score_ratings, reason)
    elif reason is not None:
        evidence = f"{reason}: {NOT_VALIDATED_NOTES[reason]} {evidence}"
    # Captain candidates: P5-M4 (c) was measured pre-event and at the switch, on 2026, so the label holds while
    # qualification is in progress at an event of a season the ranking model was not fit on.
    captains_reason = (REASON_EPA_MOSTLY_MISSING if most_teams_lack_epa(epa_present)
                       else REASON_TRAINING_SEASON if model == POLICY_M5V2 and is_training_season(season_of_event(event_key))
                       else REASON_OUTSIDE_MEASURED_WINDOW if last_qualification is not None and when > last_qualification
                       else None)
    captains_evidence = EVIDENCE_CAPTAINS_SWITCH if switch.passed else EVIDENCE_CAPTAINS_PRE
    if model == POLICY_SCORE_RATING:
        captains_reason, captains_evidence = reason, CAPTAINS_SCORE_RATING
    elif captains_reason is not None:
        captains_evidence = f"{captains_reason}: {NOT_VALIDATED_NOTES[captains_reason]} {captains_evidence}"
    top = nominated(ordering)
    return EventAnalysisResponse(
        event_key=event_key, as_of=when,
        ordering=EventOrdering(model=model, switch_point_passed=switch.passed, switch_time=switch.switch_time,
                               validation_status=status, evidence=evidence, teams=ranked),
        captain_candidates=LabelledTeams(validation_status=VALIDATED_AS_MEASURED if captains_reason is None
                                         else NOT_VALIDATED, evidence=captains_evidence, team_numbers=top),
        strongest_teams=LabelledTeams(validation_status=status, evidence=f"{evidence} {STRONGEST_NOTE}",
                                      team_numbers=top),
        team_comparison=TeamComparison(validation_status=DESCRIPTIVE, teams=views),
        epa=epa_info(epa_source, when, [f.epa_source_state for f in features]),
        ranking_model_sha256=score_rating.sha256 if model == POLICY_SCORE_RATING else served.sha256 if model == POLICY_M5V2 and served is not None else None,
    )
