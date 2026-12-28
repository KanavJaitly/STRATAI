"""Every value that depends on one season's game, in one place.

**On kickoff day edit this file only.** `docs/new_season.md` says where each value comes from and what to run after.
Nothing here is guessed: a value that is not known yet is None, and the app then says so instead of inventing one.

- `breakdown`: where TBA's score breakdown holds the points of each period. `None` means "not known yet": win chances,
  rankings, forecasts and the live draft work from final scores alone, and auto points are shown as missing.
  Fill it only after `python -m scripts.check_season_config <season>` agrees with real matches.
- `scouting`: which column of the team's ScoutRadioz form rates defense and feeding, and on what scale. `None` means
  imports for that season are refused.
- `high_score_warning`: an alliance score above this is loaded but flagged for a person to check.

Not here, on purpose:
- alliance selection and playoff rules, which a person enters and approves in the app (data/rulesets.py);
- the EPA engine's per-season arithmetic (ml/ratings/epa), a line-by-line port of Statbotics;
- what each trained model was fit on (ml/validation_scope.py), which belongs to the model, not to the game.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

Path = tuple[str, ...]  # nested keys, e.g. ("hubScore", "autoPoints")
DEFAULT_HIGH_SCORE_WARNING = 1_000  # no game has come close; a new one could, so this warns and never rejects


@dataclass(frozen=True)
class BreakdownFields:
    """Where one alliance's breakdown holds each part. The parts must add up to `total` in every match."""

    auto: Path
    teleop: Path  # the whole driver-controlled period, endgame included
    endgame: tuple[Path, ...]  # added together; part of `teleop`
    fouls: Path = ("foulPoints",)
    adjust: Path = ("adjustPoints",)  # may be missing or negative
    total: Path = ("totalPoints",)


@dataclass(frozen=True)
class RatingColumn:
    """One rating column of the scouting form. See ScoutRadiozRatingMapping for each setting."""

    column: str
    source_min: float
    source_max: float
    excluded_values: tuple[str, ...] = ()
    target_min: int = 0


@dataclass(frozen=True)
class ScoutingForm:
    defense: RatingColumn | None = None
    feeding: RatingColumn | None = None


@dataclass(frozen=True)
class SeasonConfig:
    season: int
    game: str
    breakdown: BreakdownFields | None = None
    scouting: ScoutingForm | None = None
    high_score_warning: int = DEFAULT_HIGH_SCORE_WARNING
    strategy_needs_own_season: bool = False  # strategy odds ignore EPA from an earlier season's game
    new_season: bool = False  # True until its breakdown is filled in: the app runs on scores alone meanwhile


SEASONS: dict[int, SeasonConfig] = {c.season: c for c in (
    # 2023 is browse-only: its breakdown was never verified, so pages that need it refuse.
    SeasonConfig(2023, "CHARGED UP"),
    # Verified on every alliance row (2026-09-29, 2026-10-03): 33,954 / 35,692 / 36,744 rows, 100% add up.
    SeasonConfig(2024, "CRESCENDO", BreakdownFields(
        auto=("autoPoints",), teleop=("teleopPoints",), endgame=(("endGameTotalStagePoints",),))),
    SeasonConfig(2025, "REEFSCAPE", BreakdownFields(
        auto=("autoPoints",), teleop=("teleopPoints",), endgame=(("endGameBargePoints",),))),
    SeasonConfig(2026, "REBUILT", BreakdownFields(
        auto=("totalAutoPoints",), teleop=("totalTeleopPoints",),
        endgame=(("hubScore", "endgamePoints"), ("endGameTowerPoints",))),
        # The 2026 form has no feeding column. "0" means "played no defense", which is not a rating.
        scouting=ScoutingForm(defense=RatingColumn("qDefenseQuality", 1, 10, excluded_values=("0",), target_min=1))),
    # KICKOFF 2027-01-09: everything about the game is unknown until the manual and the first real matches.
    # Strategy odds stay hidden until every team in the match has 2027 numbers (Sven, 2026-12-28).
    SeasonConfig(2027, "BIOCORE", breakdown=None, scouting=None, strategy_needs_own_season=True, new_season=True),
)}


def season_config(season: int | None) -> SeasonConfig | None:
    return SEASONS.get(season) if season is not None else None


def breakdown_fields(season: int) -> BreakdownFields | None:
    config = SEASONS.get(season)
    return config.breakdown if config else None


def breakdown_pending(season: int | None) -> bool:
    """A new season whose breakdown fields are not filled in yet (never an old or unlisted season)."""
    config = season_config(season)
    return config is not None and config.new_season and config.breakdown is None


def seasons_with_breakdown() -> frozenset[int]:
    return frozenset(s for s, c in SEASONS.items() if c.breakdown is not None)


def high_score_warning(season: int | None) -> int:
    config = season_config(season)
    return config.high_score_warning if config else DEFAULT_HIGH_SCORE_WARNING


@contextmanager
def use_season(config: SeasonConfig) -> Iterator[None]:
    """Tests and simulations only: replace one season's values inside the block (the fake 2027 game)."""
    before = SEASONS.get(config.season)
    SEASONS[config.season] = config
    try:
        yield
    finally:
        if before is None:
            del SEASONS[config.season]
        else:
            SEASONS[config.season] = before
