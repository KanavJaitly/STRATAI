"""The scores-only team rating: how far above or below average a team's alliances score, from final scores alone.

It uses no EPA, no score breakdown and no game value, so it works on a game nobody has seen and needs no Statbotics.
Chosen by the Phase 2 accuracy backtest (.agent/readiness_2027/phase2/README.md; docs/ml_models.md section 14).

**The rule.** Matches of a season are read in (scheduled time, match key) order, both scores present and >= 0.
- A rating is in units of the season's score spread: (score - mean) / sd over every alliance score of the season so
  far. An alliance's expected score is the sum of its teams' ratings.
- After a match, each team on an alliance moves by step * (actual - expected) / alliance size. The step falls from
  `first_step` to `last_step` as the team plays (`step_decay` qualification matches), and is multiplied by
  `playoff_weight` in playoffs. Nothing is learned from a season's first `min_scores` alliance scores.
- A season starts from `carry` times the previous season's final rating; a team never seen starts at 0 (average).
- P(red wins) = 1 / (1 + exp(-slope * (red sum - blue sum))). There is no intercept, so swapping the alliances always
  gives the complement.

**Point in time.** A rating at `as_of` uses only matches scheduled strictly before `as_of` (`ScoreRatings.at`).

The settings live in a registered, sha256-pinned model file (`ScoreRatingModel`), not in this module.
"""

from __future__ import annotations

import json
import math
import threading
from array import array
from bisect import bisect_left
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from database.connection import Database, consistent_reads

SCORE_RATING_MODEL_TYPE = "score_rating"
SCORE_RATING_MODEL_VERSION = "1.0.0"
SCORE_RATING_INPUTS = ["match.scheduled_time", "match.competition_level", "match.alliance_teams",
                       "match.score_red", "match.score_blue"]

# A prediction is low confidence until every team in it has played this many matches this season. Backtest, win
# probability accuracy when some team has played 0-2 / 3 or more: 2024 65% / 77%, 2025 75% / 79%, 2026 74% / 81%.
LOW_CONFIDENCE_MATCHES = 3


@dataclass(frozen=True)
class ScoreRatingSettings:
    first_season: int  # the chain of seasons starts here; earlier seasons were never part of the evaluation
    first_step: float
    last_step: float
    step_decay: float
    carry: float
    slope: float
    playoff_weight: float
    min_scores: int

    def __post_init__(self) -> None:
        numbers = (self.first_step, self.last_step, self.step_decay, self.carry, self.slope, self.playoff_weight)
        if not all(math.isfinite(n) and n > 0 for n in numbers) or self.min_scores < 1:
            raise ValueError(f"score rating settings must be positive and finite: {self}")


@dataclass(frozen=True)
class ScoredMatch:
    time: float  # epoch seconds
    key: str
    red: tuple[int, ...]
    blue: tuple[int, ...]
    score_red: int
    score_blue: int
    qualification: bool


@dataclass(frozen=True)
class TeamRating:
    value: float
    season_matches: int  # matches this season behind the value
    seen: bool  # False: no match on record at all, so the value 0 is a default and not evidence


@dataclass
class _TeamHistory:
    times: array = field(default_factory=lambda: array("d"))
    after: array = field(default_factory=lambda: array("d"))


class SeasonRatings:
    """One season replayed once; every team's rating after each of its matches."""

    def __init__(self, matches: Iterable[ScoredMatch], start: Mapping[int, float],
                 settings: ScoreRatingSettings) -> None:
        self.teams: dict[int, _TeamHistory] = {}
        ratings = dict(start)
        quals: dict[int, int] = {}
        count = total = squares = 0
        for match in sorted(matches, key=lambda m: (m.time, m.key)):
            red, blue = match.score_red, match.score_blue
            count, total, squares = count + 2, total + red + blue, squares + red * red + blue * blue
            expected = [sum(ratings.get(t, 0.0) for t in teams) for teams in (match.red, match.blue)]
            learning = count >= settings.min_scores
            mean = total / count
            spread = math.sqrt(max(squares / count - mean * mean, 1e-9))
            for teams, score, before in zip((match.red, match.blue), (red, blue), expected):
                for team in teams:
                    if learning:
                        played = quals.get(team, 0)
                        step = settings.last_step + (settings.first_step - settings.last_step) * math.exp(
                            -played / settings.step_decay)
                        error = ((score - mean) / spread - before) / len(teams)
                        weight = 1 if match.qualification else settings.playoff_weight
                        ratings[team] = ratings.get(team, 0.0) + step * error * weight
                        if match.qualification:
                            quals[team] = played + 1
                    history = self.teams.setdefault(team, _TeamHistory())
                    history.times.append(match.time)
                    history.after.append(ratings.get(team, 0.0))
        self.final = ratings


class ScoreRatings:
    """Every loaded season's ratings, readable at any past moment."""

    def __init__(self, settings: ScoreRatingSettings, seasons: Mapping[int, SeasonRatings]) -> None:
        self.settings = settings
        self._seasons = dict(seasons)

    def at(self, season: int, team: int, as_of: datetime) -> TeamRating:
        """The team's rating for `season` from matches scheduled strictly before `as_of`. The seasons before it are
        read at the same moment, so an early `as_of` never sees their later matches."""
        moment = as_of.timestamp()
        for past in sorted((s for s in self._seasons if s <= season), reverse=True):
            history = self._seasons[past].teams.get(team)
            played = bisect_left(history.times, moment) if history else 0
            if played:
                aged = self.settings.carry ** (season - past)
                return TeamRating(aged * history.after[played - 1], played if past == season else 0, True)
        return TeamRating(0.0, 0, False)


def build_seasons(settings: ScoreRatingSettings, matches: Mapping[int, Iterable[ScoredMatch]], *,
                  kept: Mapping[int, SeasonRatings] | None = None) -> dict[int, SeasonRatings]:
    """Replay the seasons in order from `first_season`, reusing `kept` ones. Each year between two seasons ages the
    ratings by `carry` once, whether or not the year has matches."""
    out: dict[int, SeasonRatings] = {}
    previous: int | None = None
    for season in sorted(s for s in {*matches, *(kept or {})} if s >= settings.first_season):
        if kept and season in kept:
            out[season] = kept[season]
        else:
            aged = 0.0 if previous is None else settings.carry ** (season - previous)
            start = {} if previous is None else {t: aged * v for t, v in out[previous].final.items()}
            out[season] = SeasonRatings(matches.get(season, ()), start, settings)
        previous = season
    return out


# --- reading the canonical tables -----------------------------------------------------------------------------------

FINGERPRINT_SQL = """
SELECT m.season, COUNT(*), SUM(m.score_red), SUM(m.score_blue), MAX(m.last_updated), MAX(mt.last_updated)
FROM matches m JOIN match_teams mt ON mt.match_key = m.match_key
WHERE m.season >= %(first)s
GROUP BY m.season
"""
MATCHES_SQL = """
SELECT m.season, EXTRACT(EPOCH FROM m.scheduled_time)::float8, m.match_key,
       COALESCE(ARRAY_AGG(mt.team_number) FILTER (WHERE mt.alliance_color = 'red'), '{}'),
       COALESCE(ARRAY_AGG(mt.team_number) FILTER (WHERE mt.alliance_color = 'blue'), '{}'),
       m.score_red, m.score_blue, m.competition_level = 'qualification'
FROM matches m JOIN match_teams mt ON mt.match_key = m.match_key
WHERE m.season >= %(from)s AND m.scheduled_time IS NOT NULL AND m.score_red >= 0 AND m.score_blue >= 0
GROUP BY m.match_key
"""


class ScoreRatingStore:
    """Ratings per database, replayed again only from the first season whose match rows changed."""

    def __init__(self, settings: ScoreRatingSettings) -> None:
        self._settings = settings
        self._lock = threading.Lock()
        self._cached: dict[str, tuple[dict[int, tuple], ScoreRatings]] = {}

    def ratings(self, database: Database) -> ScoreRatings:
        return _current_ratings(database, self)

    def _current(self, database: Database) -> ScoreRatings:
        key = database._config.database_url
        with self._lock:
            with database.cursor() as cursor:
                cursor.execute(FINGERPRINT_SQL, {"first": self._settings.first_season})
                fingerprint = {row[0]: tuple(row[1:]) for row in cursor.fetchall()}
            old, ratings = self._cached.get(key, ({}, None))
            changed = [s for s in {*old, *fingerprint} if old.get(s) != fingerprint.get(s)]
            if ratings is not None and not changed:
                return ratings
            first_changed = min(changed, default=self._settings.first_season)
            kept = {s: r for s, r in ratings._seasons.items() if s < first_changed} if ratings else {}
            matches: dict[int, list[ScoredMatch]] = {}
            with database.cursor() as cursor:
                cursor.execute(MATCHES_SQL, {"from": max(first_changed, self._settings.first_season)})
                for season, time, match_key, red, blue, score_red, score_blue, qualification in cursor:
                    matches.setdefault(season, []).append(ScoredMatch(
                        time, match_key, tuple(red), tuple(blue), score_red, score_blue, bool(qualification)))
            ratings = ScoreRatings(self._settings, build_seasons(self._settings, matches, kept=kept))
            self._cached[key] = (fingerprint, ratings)
            return ratings


@consistent_reads  # the fingerprint and the rows it describes come from one snapshot
def _current_ratings(database: Database, store: ScoreRatingStore) -> ScoreRatings:
    return store._current(database)


# --- the servable model ---------------------------------------------------------------------------------------------


class ScoreRatingModel:
    """The registered settings plus their rating store. `bound` ties it to a database for one request."""

    def __init__(self, settings: ScoreRatingSettings) -> None:
        self.settings = settings
        self.store = ScoreRatingStore(settings)

    def bound(self, database: Database) -> "BoundScoreRating":
        return BoundScoreRating(self.settings, self.store.ratings(database))

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(asdict(self.settings), indent=2) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "ScoreRatingModel":
        try:
            return cls(ScoreRatingSettings(**json.loads(path.read_text(encoding="utf-8"))))
        except TypeError as exc:  # a missing or unknown setting
            raise ValueError(f"{path} is not a score rating model file: {exc}") from exc


class BoundScoreRating:
    """The rating over one database's matches: answers the same questions as the trained models."""

    def __init__(self, settings: ScoreRatingSettings, ratings: ScoreRatings) -> None:
        self.settings = settings
        self._ratings = ratings

    def rating(self, season: int, team: int, as_of: datetime) -> TeamRating:
        return self._ratings.at(season, team, as_of)

    def match_ratings(self, row: Any) -> tuple[list[TeamRating], list[TeamRating]]:
        """(red, blue) ratings for a MatchFeatureRow, at the row's own as_of."""
        red, blue = ([self.rating(row.season, t.team_number, row.as_of) for t in teams]
                     for teams in (row.red_teams, row.blue_teams))
        return red, blue

    def predict_win_prob(self, row: Any) -> float:
        red, blue = self.match_ratings(row)
        return self.probability([r.value for r in red], [r.value for r in blue])

    def probability(self, red: Iterable[float], blue: Iterable[float]) -> float:
        """P(red wins). `math.fsum` makes the order of the teams irrelevant to the last bit."""
        margin = self.settings.slope * (math.fsum(red) - math.fsum(blue))
        return 0.5 * (1.0 + math.tanh(margin / 2.0))  # the logistic function, exactly symmetric and never overflowing


def low_confidence(ratings: Iterable[TeamRating]) -> bool:
    return any(r.season_matches < LOW_CONFIDENCE_MATCHES for r in ratings)


__all__ = ["BoundScoreRating", "LOW_CONFIDENCE_MATCHES", "SCORE_RATING_INPUTS", "SCORE_RATING_MODEL_TYPE",
           "SCORE_RATING_MODEL_VERSION", "ScoreRatingModel", "ScoreRatingSettings", "ScoreRatings", "ScoredMatch",
           "SeasonRatings", "TeamRating", "build_seasons", "low_confidence"]
