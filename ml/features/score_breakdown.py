"""Season-aware score_breakdown adapters -- Phase 4 Milestone 11's feature boundary.

TBA's per-match `score_breakdown` changes shape every season. This module is
the one place that knows those shapes. It turns one alliance's raw breakdown
into one canonical logical value, or fails loudly; it never returns a
plausible-but-wrong number.

The logical feature: AUTO POINTS -- the points an alliance scored in the
autonomous period, excluding penalty (foul) points awarded to it and manual
adjustments.

    season  field               why it is that quantity
    2024    autoPoints          = autoLeavePoints + autoTotalNotePoints
    2025    autoPoints          = autoMobilityPoints + autoCoralPoints
    2026    totalAutoPoints     = hubScore.autoPoints + autoTowerPoints

Equivalence was verified on every alliance-row in the database on 2026-09-29,
not assumed from field names (2024: 33,954; 2025: 35,692; 2026: 36,744 rows):
in 100% of rows the field equals the sum of that season's auto-period
components, totalPoints = auto + teleop + foulPoints + adjustPoints, and
totalPoints equals TBA's official alliance score. The name-alike trap is real:
2026's `hubScore.autoPoints` differs from `totalAutoPoints` in 1,764 rows
(it omits tower points).

Each adapter re-checks that season's own decomposition identity, so a changed
schema raises ScoreBreakdownSchemaError instead of drifting silently. A season
with no adapter raises UnsupportedSeasonError. The field names themselves are in
data/season_config.py, with every other value of a season's game. Adapters read the raw body and
never modify it; the untouched payload stays in raw_source_payloads.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Mapping

from data.season_config import breakdown_fields, breakdown_pending, seasons_with_breakdown

__all__ = [
    "SUPPORTED_SEASONS",
    "ScoreBreakdownSchemaError",
    "UnsupportedSeasonError",
    "auto_points",
    "leave_out_malformed_breakdowns",
    "malformed_breakdowns_left_out",
    "season_left_out",
]

_leave_out_malformed: ContextVar[bool] = ContextVar("leave_out_malformed_breakdowns", default=False)
_leave_out_new_season: ContextVar[bool] = ContextVar("leave_out_new_season_breakdowns", default=False)


class UnsupportedSeasonError(ValueError):
    """No adapter exists for this season's score_breakdown schema."""

    def __init__(self, season: int) -> None:
        self.season = season
        super().__init__(
            f"no score_breakdown adapter for season {season} (supported: {sorted(seasons_with_breakdown())}); "
            "fill in its breakdown in data/season_config.py after checking it on real matches"
        )


class ScoreBreakdownSchemaError(ValueError):
    """A breakdown for a supported season does not have the shape its adapter expects."""


SUPPORTED_SEASONS = seasons_with_breakdown()


def _points(breakdown: Mapping[str, Any], path: tuple[str, ...], season: int) -> int:
    value: Any = breakdown
    for key in path:
        if not isinstance(value, Mapping) or key not in value:
            raise ScoreBreakdownSchemaError(f"season {season} breakdown has no {'.'.join(path)}")
        value = value[key]
    # bool is an int subclass; a True here would be a schema change, not 1 point.
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ScoreBreakdownSchemaError(f"season {season} {'.'.join(path)}={value!r} is not a non-negative integer")
    return value


def _adjustment(breakdown: Mapping[str, Any], path: tuple[str, ...], season: int) -> int:
    """Manual adjustments: 0 when the field is not published, and possibly negative (a referee deduction)."""
    value: Any = breakdown
    for key in path:
        value = value.get(key, 0) if isinstance(value, Mapping) else 0
    if isinstance(value, bool) or not isinstance(value, int):
        raise ScoreBreakdownSchemaError(f"season {season} {'.'.join(path)}={value!r} is not an integer")
    return value


def auto_points(season: int, alliance_breakdown: Mapping[str, Any]) -> int:
    """One alliance's auto-period points under season's schema.

    Raises UnsupportedSeasonError for a season without an adapter, and
    ScoreBreakdownSchemaError if the breakdown is not the shape that season's
    adapter was verified against.
    """
    schema = breakdown_fields(season)
    if schema is None:
        raise UnsupportedSeasonError(season)
    if not isinstance(alliance_breakdown, Mapping):
        raise ScoreBreakdownSchemaError(f"season {season} alliance breakdown is {type(alliance_breakdown).__name__}")

    auto = _points(alliance_breakdown, schema.auto, season)
    teleop = _points(alliance_breakdown, schema.teleop, season)
    fouls = _points(alliance_breakdown, schema.fouls, season)
    total = _points(alliance_breakdown, schema.total, season)
    adjust = _adjustment(alliance_breakdown, schema.adjust, season)
    if total != auto + teleop + fouls + adjust:
        raise ScoreBreakdownSchemaError(
            f"season {season} breakdown fails its decomposition: totalPoints={total} != "
            f"auto {auto} + teleop {teleop} + fouls {fouls} + adjust {adjust}"
        )
    return auto


@contextmanager
def leave_out_malformed_breakdowns(*, new_season: bool = False) -> Iterator[None]:
    """Within this block, the auto points feature leaves a malformed breakdown out instead of raising
    (ml.features.assembler).

    For the serving API only (api/middleware.py): one bad TBA record must not take down every view of an event.
    Training, evaluation and replay never enter it, so a changed schema still stops them.

    `new_season` also leaves out the breakdowns of a season whose fields are not filled in yet
    (data.season_config.breakdown_pending). The API sets it only when the scores-only rating is served: the older
    models use auto points, so without the rating such a season still refuses.
    """
    token = _leave_out_malformed.set(True)
    new_season_token = _leave_out_new_season.set(new_season)
    try:
        yield
    finally:
        _leave_out_malformed.reset(token)
        _leave_out_new_season.reset(new_season_token)


def malformed_breakdowns_left_out() -> bool:
    """Whether the caller runs inside `leave_out_malformed_breakdowns`."""
    return _leave_out_malformed.get()


def season_left_out(season: int) -> bool:
    """Whether this season's breakdowns are left out here because its fields are not filled in yet."""
    return _leave_out_new_season.get() and breakdown_pending(season)
