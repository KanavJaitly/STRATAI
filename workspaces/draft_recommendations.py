"""Phase 11: the team's primary and backup picks for the live draft record's current state (P11-Q1, P11-FB2).

The decision record `.agent/phase11/decisions/P11_Q1_Q4_DECISIONS_2026-11-04.md` freezes P11-Q1 and the first fallback
rule, P11-FB1. Since 2026-11-14 the served fallback is P11-FB2 (`workspaces.draft_fb2`; frozen in
`.agent/phase11/decisions/P11_FB2_DECISION_2026-11-14.md`), which ranks teams by what they add to the alliance being
built. FB1 stays here as a pure function (`fallback_lists`) for the tests and the FB1/FB2 comparison; it is no longer
served. The two sources are tried in a fixed order and never mixed:

1. **The P6-M7 engine, unchanged** (`ml.playoffs.service.pick_list`).
   - It runs at the record's state, for the alliance the team is on (or is projected to captain), with the served
     models.
   - When it returns, its ranking is served with the engine's own status.
   - Today it refuses at every event: the PX-1 gate failed, and the PX-2 and PX-4 records do not exist.
2. **P11-FB2, used only when the engine refuses.**
   - It ranks the available pool, for the alliance being advised, by its projected contribution (per-robot component
     estimates, gap filling, reliability and consistency), at the selection moment.
   - Primary: the first available team. Backups: the next max(3, m), where m is the other alliances' picks before
     this alliance's next turn (as FB1).
   - It is served `not_validated`, with the engine's refusal beside it, and it shows no probability. Every card
     carries fixed-template reasons.

**Which teams are excluded.** Every unavailable team, the alliance's own members, and the projected captains of
alliances that act before this alliance's next round-1 turn. A team with no ordering position is listed as
unranked, never recommended.

**Withheld, with the exact reason, when:**
- the record has no setup;
- an action is flagged for review;
- the team is not selecting;
- the alliance has no turn left;
- the ordering itself refuses.

The previous recommendation is never presented as current. Every response carries the record sequence it reflects.

**Determinism and speed (P11-Q3).**
- The ordering and profiles at the selection moment, and FB2's event estimates, are computed once per (event, moment,
  models, EPA source) and cached in process. A recorded action only re-ranks the pool, so the warm path stays far
  under the 2 s target.
- The cache holds a few events and expires its entries after `CACHE_SECONDS`, so a data correction (e.g. late
  ranks) is picked up.
- Every response reports its timings.

**No LLM, no gate changes.** This module only reads the record and calls the engines. Nothing it computes reaches
the engine, the draft model or any gate. Movement explanations are fixed templates over the record.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from data.rulesets import RulesetError
from database.connection import Database
from ml.playoffs.selection import CandidateProfile, candidate_profile
from ml.playoffs.service import (
    SCOPE_REASONS,
    VALIDATED_PLAYOFF_SUCCESS,
    PickListResult,
    SelectionServiceError,
    SelectionTimeUnavailable,
    event_selection_moment,
)
from ml.playoffs.service import pick_list as engine_pick_list
from ml.ratings.statbotics_primary import SilentFallbackError
from ml.views.event_analysis import (
    POLICY_M5V2,
    VALIDATED_AS_MEASURED,
    VALIDATED_RAW_EPA,
    last_qualification_time,
    ordering_validation,
    M5V2Required,
    analyze_event,
)
from workspaces import draft_fb2 as fb2
from workspaces import draft_log as dl

RULE = "P11-FB1"
SOURCE_ENGINE, SOURCE_FALLBACK = "engine_p6_m7", "fallback_p11_fb1"
SOURCE_FB2 = fb2.SOURCE
NOT_VALIDATED = "not_validated"
MIN_BACKUPS = 3
CACHE_SECONDS = 600
CACHE_ENTRIES = 8
FALLBACK_REASON = (f"{RULE}: ranks available teams by the P5-M4 team-strength ordering; it is not validated as a pick "
                   "recommendation and gives no P(win event) (decision P11-Q1, 2026-11-04)")
FB2_REASON = (f"{fb2.RULE}: ranks available teams by what each adds to your alliance (per-robot component estimates, "
              "gap filling, reliability and consistency); it is not validated as a pick recommendation and gives no "
              "P(win event) (decision P11-FB2, 2026-11-14)")
FB2_ESTIMATOR_REASON = ("estimates: P11A A3 estimator (p11a-a3-v1), current-event population prior; not validated, "
                        "because only alliance totals are observed; the prior and component independence are open "
                        "questions")


@dataclass(frozen=True)
class Candidate:
    team_number: int
    ordering_position: int | None  # 1-based position in the P5-M4 ordering (fallback)
    profile: CandidateProfile | None
    p_win_event: float | None = None  # engine only
    p_reach_finals: float | None = None  # engine only
    configuration: tuple[int, ...] | None = None  # engine only
    fb2: fb2.Card | None = None  # P11-FB2 only: projection, fit, rank, decline flag, reasons


@dataclass
class Recommendation:
    record_seq: int
    computed_at: datetime
    status: str  # "current" | "withheld"
    withheld: tuple[str, str] | None = None
    source: str | None = None
    validation_status: str | None = None
    validation_reasons: list[str] = field(default_factory=list)
    engine_refusal: tuple[str, str] | None = None
    seed: int | None = None
    selecting_as: str | None = None  # "on_alliance" | "projected_captain"
    turns_before: int | None = None
    primary: Candidate | None = None
    backups: list[Candidate] = field(default_factory=list)
    unranked_available: list[int] = field(default_factory=list)
    excluded: list[tuple[int, str]] = field(default_factory=list)
    movement: list[str] = field(default_factory=list)
    provenance: dict[str, Any] = field(default_factory=dict)
    timing_ms: dict[str, float] = field(default_factory=dict)
    engine_result: PickListResult | None = None
    projections: list[Candidate] = field(default_factory=list)  # P11-FB2: every available team's card


@dataclass(frozen=True)
class Ordering:
    """The P5-M4 ordering at one moment: teams strongest first, the model, its status, and each team's profile."""

    teams: tuple[int, ...]
    policy: str
    status: str
    profiles: dict[int, CandidateProfile]
    as_of: datetime
    as_of_source: str
    epa_states: tuple[str | None, ...]
    features: Mapping[int, Any] = field(default_factory=dict)  # team -> TeamFeatures at as_of (P11-FB2's inputs)
    switch_passed: bool | None = None  # the P5-M4 switch rule at as_of


# --- whose turn ----------------------------------------------------------------------------------------------------


def selecting_seed(view: dl.DraftView, team_number: int) -> tuple[int | None, str | None]:
    """The alliance whose picks are this team's to advise: the one it is on, or the one it is projected to captain."""
    for seed, alliance in enumerate(view.alliances, start=1):
        if team_number in alliance:
            return seed, "on_alliance"
    for seed, captain in view.projected_captains().items():
        if captain == team_number:
            return seed, "projected_captain"
    return None, None


def _excluded(view: dl.DraftView, seed: int, team_number: int) -> dict[int, str]:
    """Available teams this alliance cannot pick at its next turn, by the rules alone (not by any prediction)."""
    out: dict[int, str] = {team_number: "your team"}
    for member in view.alliances[seed - 1]:
        out[member] = "on your alliance"
    # A seed without a captain names one at its first turn (round 1: turn index seed - 1). If that comes before this
    # alliance's next turn, its projected captain will be on an alliance by then, whoever ends up with it.
    next_turn = view.picks_made + (view.turns_before(seed) or 0)
    for other, captain in view.projected_captains().items():
        if captain is not None and other != seed and other - 1 < next_turn and captain != team_number:
            out.setdefault(captain, f"projected to captain alliance {other} before your turn")
    return out


# --- the fallback rule (pure) ----------------------------------------------------------------------------------------


def fallback_lists(view: dl.DraftView, seed: int, team_number: int,
                   ordering: Sequence[int]) -> tuple[list[int], list[int], list[tuple[int, str]]]:
    """P11-FB1's (primary-first ranked list, unranked available teams, excluded teams) for `seed` from `view`.
    The ranked list is primary + backups: 1 + max(MIN_BACKUPS, m) teams at most."""
    available, _ = view.availability()
    excluded = _excluded(view, seed, team_number)
    candidates = [t for t in available if t not in excluded]
    position = {t: i for i, t in enumerate(ordering)}
    ranked = sorted((t for t in candidates if t in position), key=lambda t: position[t])
    unranked = sorted(t for t in candidates if t not in position)
    m = view.turns_before(seed) or 0
    return ranked[:1 + max(MIN_BACKUPS, m)], unranked, sorted(
        ((t, r) for t, r in excluded.items() if t in available), key=lambda tr: tr[0])


def movement(previous: dl.DraftView | None, current: dl.DraftView, before: Sequence[int],
             after: Sequence[int]) -> list[str]:
    """Why the list changed since the previous record state: fixed templates over the record only."""
    if previous is None or not before:
        return []
    lines: list[str] = []
    gone = [t for t in before if t not in after]
    _, unavailable = current.availability()
    for team in gone:
        reason = unavailable.get(team)
        seed = next((s for s, a in enumerate(current.alliances, 1) if team in a), None)
        if reason == "picked":
            lines.append(f"Team {team} was picked by alliance {seed}.")
        elif reason == "captain":
            lines.append(f"Team {team} is now alliance {seed}'s captain.")
        elif reason == "declined":
            lines.append(f"Team {team} declined alliance {current.declined.get(team)}.")
        elif reason == "backup":
            lines.append(f"Team {team} is a backup robot.")
        else:
            lines.append(f"Team {team} is no longer in the list.")
    if after and (not before or before[0] != after[0]):
        lines.append(f"Team {after[0]} is now first.")
    return lines


# --- the ordering, cached -----------------------------------------------------------------------------------------

_cache: dict[tuple, tuple[float, Ordering]] = {}
_cache_lock = threading.Lock()


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()
        _fb2_cache.clear()


def event_ordering(database: Database, event_key: str, now: datetime, *, epa_source: Any,
                   ranking: Any) -> Ordering:
    """The P5-M4 ordering and profiles at the event's selection moment (or now, while it is still ahead)."""
    moment = event_selection_moment(database, event_key)  # SelectionTimeUnavailable: no qualification schedule
    if moment > now:  # P11-FB1 orders at the selection moment only; before it there is nothing to order at
        raise SelectionTimeUnavailable(f"{event_key}'s selection moment ({moment.isoformat()}) has not come yet")
    as_of, source = moment, "selection_moment"
    key = (event_key, as_of, id(epa_source), getattr(ranking, "sha256", None))
    with _cache_lock:
        hit = _cache.get(key)
        if hit is not None and hit[0] > time.monotonic():
            return hit[1]
    analysis = analyze_event(database, event_key, as_of, epa_provider=epa_source.provider,
                             m5v2_predict_rating=None if ranking is None else ranking.model.predict_rating)
    ordering = Ordering(
        tuple(o.team_number for o in analysis.ordering), analysis.model,
        # The same label rule as the event analysis (audit 2026-11-26): at the selection moment, after the last
        # qualification match, M5 v2's ordering is outside its measured window, so not validated.
        ordering_validation(analysis.model, event_key, as_of, analysis.switch.switch_time,
                            last_qualification_time(database, event_key),
                            epa_present=[f.epa_total_present for f in analysis.features])[0],
        {f.team_number: candidate_profile(f) for f in analysis.features}, as_of, source,
        tuple(f.epa_source_state for f in analysis.features), {f.team_number: f for f in analysis.features},
        analysis.switch.passed)
    with _cache_lock:
        if len(_cache) >= CACHE_ENTRIES:
            _cache.pop(min(_cache, key=lambda k: _cache[k][0]))
        _cache[key] = (time.monotonic() + CACHE_SECONDS, ordering)
    return ordering


_fb2_cache: dict[tuple, tuple[float, fb2.Fb2Context]] = {}


def fb2_context(database: Database, event_key: str, ordering: Ordering) -> fb2.Fb2Context:
    """P11-FB2's event estimates and Phase 3 inputs at the ordering's moment, cached like the ordering."""
    key = (event_key, ordering.as_of, ordering.policy, ordering.teams)
    with _cache_lock:
        hit = _fb2_cache.get(key)
        if hit is not None and hit[0] > time.monotonic():
            return hit[1]
    started = time.perf_counter()
    inputs = fb2.TeamInputs(ordering.profiles)
    epa = {t: (f.epa_auto, f.epa_teleop, f.epa_endgame) for t, f in ordering.features.items()}
    try:
        estimates = fb2.estimate_event(fb2.load_rows(database, event_key, ordering.as_of),
                                       switch_passed=ordering.switch_passed is not False, epa=epa)
        context = fb2.Fb2Context(estimates, inputs,
                                 timing_ms={"estimate": round((time.perf_counter() - started) * 1000, 1)})
    except fb2.Fb2Unavailable as exc:
        context = fb2.Fb2Context(None, inputs, str(exc))
    with _cache_lock:
        if len(_fb2_cache) >= CACHE_ENTRIES:
            _fb2_cache.pop(min(_fb2_cache, key=lambda k: _fb2_cache[k][0]))
        _fb2_cache[key] = (time.monotonic() + CACHE_SECONDS, context)
    return context


# --- the recommendation ----------------------------------------------------------------------------------------------


def _refusal(exc: Exception) -> tuple[str, str]:
    if isinstance(exc, (RulesetError, SelectionServiceError)):
        return exc.code, str(exc)
    if isinstance(exc, M5V2Required):
        return "model_not_loaded", "ranking_xgb_v2 (M5 v2) is not loaded, and the ordering needs it"
    if isinstance(exc, SilentFallbackError):
        return "epa_source_incomplete", str(exc)
    return "engine_error", type(exc).__name__


def _try_engine(database: Database, event_key: str, seed: int, view: dl.DraftView, now: datetime, *,
                epa_source: Any, ranking: Any, playoff_models: Any) -> tuple[PickListResult | None, tuple | None]:
    def provider() -> Any:
        if epa_source is None:
            raise SelectionServiceError("the EPA source is not loaded")
        return epa_source.provider
    try:
        return engine_pick_list(database, event_key, seed, view.draft_state(), now, epa_provider=provider,
                                m5v2_predict_rating=None if ranking is None else ranking.model.predict_rating,
                                playoff_models=playoff_models), None
    except (RulesetError, SelectionServiceError, M5V2Required, SilentFallbackError) as exc:
        return None, _refusal(exc)


def recommend(database: Database, event_key: str, view: dl.DraftView, previous: dl.DraftView | None, team_number: int,
              *, epa_source: Any, ranking: Any, playoff_models: Any,
              now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> Recommendation:
    """The team's recommendations for the record state `view` (see the module docstring). `previous` is the state
    before the latest entry, for the movement explanation."""
    started = time.perf_counter()
    at = now()
    out = Recommendation(view.record_seq, at, "withheld")

    def withhold(code: str, message: str) -> Recommendation:
        out.withheld = (code, message)
        out.timing_ms["total"] = round((time.perf_counter() - started) * 1000, 1)
        return out

    if view.setup is None:
        return withhold("not_configured", "the record has no setup")
    if view.flagged:
        return withhold("record_needs_review", f"{len(view.flagged)} recorded action(s) became invalid after a "
                                               "correction or a new setup; correct them before picks are recommended")
    seed, how = selecting_seed(view, team_number)
    if seed is None:
        return withhold("team_not_selecting", f"team {team_number} is not on an alliance and is not projected to "
                                              "captain one, so it has no picks to make")
    out.seed, out.selecting_as = seed, how
    out.turns_before = view.turns_before(seed)
    if out.turns_before is None:
        return withhold("no_remaining_turn", f"alliance {seed} has no turn left in this draft")

    engine, refusal = _try_engine(database, event_key, seed, view, at, epa_source=epa_source, ranking=ranking,
                                  playoff_models=playoff_models)
    out.timing_ms["engine"] = round((time.perf_counter() - started) * 1000, 1)
    if engine is not None:
        available, _ = view.availability()
        excluded = _excluded(view, seed, team_number)
        ranked = [p for p in engine.recommendation.ranked if p.team_number in available and p.team_number not in excluded]
        keep = 1 + max(MIN_BACKUPS, out.turns_before)
        candidates = [Candidate(p.team_number, None, p.profile, p.p_win_event, p.p_reach_finals, p.configuration)
                      for p in ranked[:keep]]
        out.status, out.source = "current", SOURCE_ENGINE
        out.validation_status = engine.recommendation.probability_status
        out.validation_reasons = list(SCOPE_REASONS) if out.validation_status == VALIDATED_PLAYOFF_SUCCESS else []
        out.excluded = sorted(((t, r) for t, r in excluded.items() if t in available), key=lambda tr: tr[0])
        out.primary, out.backups = (candidates[0] if candidates else None), candidates[1:]
        out.engine_result = engine
        out.provenance = {"engine": "P6-M7", "ruleset_sha256": engine.ruleset_sha256,
                          "ruleset_variant": engine.ruleset_variant, "ordering_policy": engine.ordering_policy,
                          "selection_moment": engine.moment.isoformat(), "record_seq": view.record_seq}
        out.timing_ms["total"] = round((time.perf_counter() - started) * 1000, 1)
        return out

    out.engine_refusal = refusal
    if epa_source is None:
        return withhold("epa_source_not_loaded", "the EPA source is not loaded, so the point-in-time features the "
                                                 f"fallback rule {fb2.RULE} uses cannot be computed")
    try:
        ordering = event_ordering(database, event_key, at, epa_source=epa_source, ranking=ranking)
    except (M5V2Required, SilentFallbackError, SelectionTimeUnavailable) as exc:
        code, message = _refusal(exc)
        return withhold(code, f"the point-in-time analysis {fb2.RULE} uses is unavailable: {message}")
    out.timing_ms["ordering"] = round((time.perf_counter() - started) * 1000, 1)
    context = fb2_context(database, event_key, ordering)
    out.timing_ms["estimates"] = round((time.perf_counter() - started) * 1000, 1)
    if context.estimates is None:
        return withhold(fb2.Fb2Unavailable.code, f"{fb2.RULE} cannot project at this event: {context.unavailable}")
    estimates = context.estimates
    lists = fb2.rank_for_alliance(view, seed, team_number, estimates, context.inputs,
                                  _excluded(view, seed, team_number))
    position = {t: i for i, t in enumerate(ordering.teams, start=1)}

    def candidate(card: fb2.Card) -> Candidate:
        return Candidate(card.team_number, position.get(card.team_number), ordering.profiles.get(card.team_number),
                         fb2=card)

    candidates = [candidate(c) for c in lists.ranked]
    if previous is not None and previous.setup is not None and not previous.flagged:
        prev_seed, _ = selecting_seed(previous, team_number)
        before = ([c.team_number for c in fb2.rank_for_alliance(
            previous, prev_seed, team_number, estimates, context.inputs,
            _excluded(previous, prev_seed, team_number)).ranked] if prev_seed == seed else [])
        out.movement = movement(previous, view, before, [c.team_number for c in lists.ranked])
    out.status, out.source, out.validation_status = "current", SOURCE_FB2, NOT_VALIDATED
    mode = {fb2.MODE_COMPONENTS: "per-robot auto, teleop and endgame estimates (fouls excluded)",
            fb2.MODE_TOTAL: f"per-robot total-score estimates (fouls included): {estimates.mode_reason}",
            fb2.MODE_EPA: f"EPA components: {estimates.mode_reason}"}[estimates.mode]
    out.validation_reasons = [FB2_REASON, FB2_ESTIMATOR_REASON, f"projection: {mode}",
                              f"engine_refused: {refusal[0]}: {refusal[1]}"]
    out.primary, out.backups = (candidates[0] if candidates else None), candidates[1:]
    out.unranked_available, out.excluded = lists.unranked, lists.excluded
    out.projections = [candidate(c) for c in lists.projections]
    out.provenance = {"rule": fb2.RULE, "decision": fb2.DECISION, "estimator_version": estimates.estimator_version,
                      "mode": estimates.mode, "mode_reason": estimates.mode_reason, "alliance_rows": estimates.rows,
                      "benchmark": {c: round(v, 3) for c, v in estimates.benchmark.items()},
                      "members": list(lists.members), "gaps": {c: round(v, 3) for c, v in lists.gaps.items()},
                      "notes": list(estimates.notes), "selection_moment": ordering.as_of.isoformat(),
                      "switch_passed": ordering.switch_passed, "ordering_policy": ordering.policy,
                      "ranking_model_sha256": getattr(ranking, "sha256", None) if ordering.policy == POLICY_M5V2
                      else None, "record_seq": view.record_seq}
    if not candidates:
        out.status, out.withheld = "withheld", ("no_candidates", "no available team can be recommended")
    out.timing_ms["total"] = round((time.perf_counter() - started) * 1000, 1)
    return out


def fb1_lists_at(database: Database, event_key: str, view: dl.DraftView, team_number: int, now: datetime, *,
                 epa_source: Any, ranking: Any) -> list[int] | None:
    """P11-FB1's primary + backups for the team at this state (no longer served; for the FB1/FB2 comparison)."""
    seed, _ = selecting_seed(view, team_number)
    if seed is None or view.setup is None or view.flagged or view.turns_before(seed) is None:
        return None
    ordering = event_ordering(database, event_key, now, epa_source=epa_source, ranking=ranking)
    return fallback_lists(view, seed, team_number, ordering.teams)[0]


__all__ = ["Candidate", "Ordering", "RULE", "Recommendation", "SOURCE_ENGINE", "SOURCE_FALLBACK", "SOURCE_FB2",
           "clear_cache", "event_ordering", "fallback_lists", "fb1_lists_at", "fb2_context", "movement", "recommend",
           "selecting_seed"]
