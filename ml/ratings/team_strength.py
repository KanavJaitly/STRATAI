"""Version 2 of the scores-only rating: each team's strength with its uncertainty, penalties taken out.

Same job and same place as version 1 (ml/ratings/score_rating.py); a registered model file says which rule it holds.
Settings were chosen on 2022-2025 real qualification matches; 2026 and 2019 were scored once afterwards
(.agent/readiness_2027/phase2/team_strength.md; docs/ml_models.md section 14).

**The rule.** A Kalman filter over the season's matches in (scheduled time, match key) order, both scores >= 0.
- An alliance's score, less `foul_share` of the points its opponents' penalties gave it, is measured from the season's
  running mean in units of its running spread. Its expected value is the sum of its teams' strengths.
- Every team has a strength and a variance; teams at one event also share covariances, so a result says something about
  the partners and opponents of the teams that played it. Uncertain teams move more. Playoff results count less.
- A season starts from the last one, pulled towards average, with more variance. A team never seen starts at
  `new_team_value`, below average, as first-year teams have been.
- P(red wins) = Phi(sharpness * (red sum - blue sum) / sqrt(all variances + match noise)): exactly symmetric, no
  intercept, and closer to 50% while the teams are little known.

**Version 3** (`Correction`; docs/ml_models.md section 14.2) keeps all of that and reads the final odds off five
signals instead of one: the version 2 edge, the plain difference in strength, each side's best robot, matches played
this season, and how uncertain the strengths are. Every signal is red minus blue, so it is exactly symmetric too.

**Starting strengths** for the seasons already played are stored in the model file, because the served database does not
hold their penalty points. A season with no stored start continues from the season before it, read from the database.
A match without a published penalty count uses its full score.

**Point in time.** A strength at a moment uses only matches scheduled strictly before it (`SeasonStrengths.before`).
"""

from __future__ import annotations

import bisect
import json
import math
import re
import threading
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from data.season_config import SEASONS
from database.connection import Database, consistent_reads
from ml.ratings.score_rating import BoundScoreRating, ScoreRatingModel, TeamRating

STRENGTH_RULE = "team_strength"
STRENGTH_MODEL_VERSION = "2.0.0"
CORRECTED_MODEL_VERSION = "3.0.0"
STRENGTH_INPUTS = ["match.scheduled_time", "match.competition_level", "match.alliance_teams", "match.score_red",
                   "match.score_blue", "score_breakdown.foulPoints"]
CHECKPOINT_EVERY, CHECKPOINTS_KEPT = 200, 4
PLAYOFF_KEY = re.compile(r"_(ef|qf|sf|f)\d")  # TBA match keys; a custom match-up counts as a qualification match


@dataclass(frozen=True)
class StrengthSettings:
    veteran_variance: float  # added to every team between seasons
    new_team_variance: float
    new_team_value: float
    carry: float
    noise: float  # one alliance score's variance around its teams' sum
    match_drift: float
    event_drift: float
    score_half_life: float  # alliance scores
    playoff_noise: float
    alliance_correlation: float  # of the two alliances' noise in one match
    mean_share: float  # how much of the unit follows the mean score rather than the spread
    min_scores: int
    foul_share: float
    outlier_limit: float
    sharpness: float
    playoff_sharpness: float

    def __post_init__(self) -> None:
        values = {f.name: getattr(self, f.name) for f in fields(self)}
        free = ("new_team_value", "alliance_correlation", "mean_share", "foul_share", "match_drift")
        if not all(math.isfinite(v) for v in values.values()) or any(v <= 0 for k, v in values.items() if k not in free) \
                or abs(self.alliance_correlation) >= 1 or not 0 <= self.mean_share <= 1:
            raise ValueError(f"team strength settings are out of range: {self}")


@dataclass(frozen=True)
class Correction:
    """Version 3's weights, in log odds per unit of each red-minus-blue signal (`signals`)."""

    edge: float
    total: float
    best_robot: float
    matches_played: float  # per match, each robot counted up to `matches_cap`
    uncertainty: float
    matches_cap: int

    def __post_init__(self) -> None:
        if not all(math.isfinite(v) for v in asdict(self).values()) or self.matches_cap < 1:
            raise ValueError(f"correction weights are out of range: {self}")

    def probability(self, values: tuple[float, ...]) -> float:
        weights = (self.edge, self.total, self.best_robot, self.matches_played, self.uncertainty)
        return 0.5 * (1.0 + math.tanh(0.5 * math.fsum([w * v for w, v in zip(weights, values, strict=True)])))


@dataclass(frozen=True)
class StrengthMatch:
    time: float  # epoch seconds
    key: str
    event: str
    red: tuple[int, ...]
    blue: tuple[int, ...]
    score_red: int
    score_blue: int
    foul_red: int  # points red received from blue's penalties
    foul_blue: int
    qualification: bool


@dataclass(frozen=True)
class TeamStrength(TeamRating):  # an unseen team's value is the new-team default and not evidence
    variance: float = 0.0
    event: str | None = None  # where it last played this season


class _Event:
    """The teams at one event: strengths and covariances, and what they were after each match."""

    __slots__ = ("slots", "value", "cov", "times", "values", "variances", "shared")

    def __init__(self) -> None:
        self.slots = 0
        self.value, self.cov = np.zeros(0), np.zeros((0, 0))
        self.times: list[float] = []
        self.values: list[np.ndarray] = []
        self.variances: list[np.ndarray] = []
        self.shared = False

    def copy(self) -> "_Event":
        new = _Event()
        new.slots, new.value, new.cov = self.slots, self.value.copy(), self.cov.copy()
        new.times, new.values, new.variances = list(self.times), list(self.values), list(self.variances)
        return new

    def add(self, value: float, variance: float) -> int:
        slot = self.slots
        if slot == len(self.value):
            size = max(48, 2 * slot)
            grown, cov = np.zeros(size), np.zeros((size, size))
            grown[:slot], cov[:slot, :slot] = self.value, self.cov
            self.value, self.cov = grown, cov
        self.value[slot], self.cov[slot, slot] = value, variance
        self.slots += 1
        return slot

    def release(self, slot: int) -> tuple[float, float]:
        """A team moved on: nothing learned here may move it any more."""
        value, variance = float(self.value[slot]), float(self.cov[slot, slot])
        self.cov[slot, :] = 0.0
        self.cov[:, slot] = 0.0
        return value, variance


@dataclass
class _State:
    events: dict[str, _Event] = field(default_factory=dict)
    at: dict[int, tuple[str, int]] = field(default_factory=dict)  # team -> (event, slot) it plays at now
    visits: dict[int, tuple[tuple[float, str, int], ...]] = field(default_factory=dict)
    weight: float = 0.0
    total: float = 0.0
    squares: float = 0.0

    def fork(self) -> "_State":
        """A second state from here on; events are copied only when one side next changes them."""
        for event in self.events.values():
            event.shared = True
        return _State(dict(self.events), dict(self.at), dict(self.visits), self.weight, self.total, self.squares)

    def event(self, key: str) -> _Event:
        found = self.events.get(key)
        if found is None:
            found = self.events[key] = _Event()
        elif found.shared:
            found = self.events[key] = found.copy()
        return found


class SeasonStrengths:
    """One season replayed once. `previous` lets a reload replay only from the first match that changed."""

    def __init__(self, settings: StrengthSettings, matches: Iterable[StrengthMatch],
                 start: Mapping[int, tuple[float, float]], previous: "SeasonStrengths | None" = None) -> None:
        self.settings, self.start = settings, start
        self.matches = sorted(matches, key=lambda m: (m.time, m.key))
        self._played: dict[int, list[float]] = {}
        for match in self.matches:
            for team in (*match.red, *match.blue):
                self._played.setdefault(team, []).append(match.time)
        done, state, self._checkpoints = 0, _State(), []
        if previous is not None and previous.start is start and previous.settings == settings:
            same = next((i for i, (a, b) in enumerate(zip(previous.matches, self.matches)) if a != b),
                        min(len(previous.matches), len(self.matches)))
            self._checkpoints = [c for c in previous._checkpoints if c[0] <= same]
            if self._checkpoints:
                done, state = self._checkpoints[-1][0], self._checkpoints[-1][1].fork()
        self.replayed = len(self.matches) - done
        for i in range(done, len(self.matches)):
            if i and i % CHECKPOINT_EVERY == 0 and i > len(self.matches) - CHECKPOINT_EVERY * CHECKPOINTS_KEPT and i != done:
                self._checkpoints.append((i, state.fork()))
            self._learn(state, self.matches[i])
        self._checkpoints = self._checkpoints[-CHECKPOINTS_KEPT:]
        self._state = state

    def _enter(self, state: _State, team: int, match: StrengthMatch, event: _Event) -> int:
        where = state.at.get(team)
        if where and where[0] == match.event:
            return where[1]
        if where:
            value, variance = state.event(where[0]).release(where[1])
            variance += self.settings.event_drift
        else:
            value, variance = self.start.get(team, (self.settings.new_team_value, self.settings.new_team_variance))
        slot = event.add(value, variance)
        state.at[team] = (match.event, slot)
        state.visits[team] = (*state.visits.get(team, ()), (match.time, match.event, slot))
        return slot

    def _learn(self, state: _State, match: StrengthMatch) -> None:
        s = self.settings
        event = state.event(match.event)
        red, blue = ([self._enter(state, t, match, event) for t in sorted(set(teams))] for teams in (match.red, match.blue))
        size = event.slots
        slots = np.array(red + blue, dtype=int)
        side = np.array([1.0] * len(red) + [-1.0] * len(blue))
        scores = (match.score_red - s.foul_share * match.foul_red, match.score_blue - s.foul_share * match.foul_blue)
        fade = 0.5 ** (2.0 / s.score_half_life)  # both scores at once: the colours must not matter
        state.weight = state.weight * fade + 2.0
        state.total = state.total * fade + (scores[0] + scores[1])
        state.squares = state.squares * fade + (scores[0] ** 2 + scores[1] ** 2)
        if state.weight >= s.min_scores and red and blue:
            mean = state.total / state.weight
            spread = math.sqrt(max(state.squares / state.weight - mean * mean, 1e-9))
            unit = max(spread, 1e-3) ** (1 - s.mean_share) * max(mean * 0.4, 1e-3) ** s.mean_share
            noise = 2 * s.noise * (1.0 if match.qualification else s.playoff_noise)
            a, b = scores[0] - mean, scores[1] - mean
            value, cov = event.value[:size], event.cov[:size, :size]
            for signs, seen, share in ((side, a - b, 1 - s.alliance_correlation),
                                       (np.ones(len(slots)), a + b, 1 + s.alliance_correlation)):
                effect = cov[:, slots] @ signs
                variance = noise * share + float(signs @ effect[slots])
                surprise = (seen / unit - float(signs @ value[slots])) / math.sqrt(variance)
                surprise = max(-s.outlier_limit, min(s.outlier_limit, surprise))
                value += effect * (surprise / math.sqrt(variance))
                cov -= np.outer(effect, effect / variance)
            cov[slots, slots] += s.match_drift
        event.times.append(match.time)
        event.values.append(event.value[:size].astype(np.float32))
        event.variances.append(np.diagonal(event.cov)[:size].astype(np.float32))

    def before(self, team: int, moment: float) -> TeamStrength | None:
        """The team's strength from this season's matches strictly before `moment`; None when it had played none."""
        played = bisect.bisect_left(self._played.get(team, []), moment)
        if not played:
            return None
        _, key, slot = [visit for visit in self._state.visits[team] if visit[0] < moment][-1]
        event = self._state.events[key]
        row = bisect.bisect_left(event.times, moment) - 1
        return TeamStrength(float(event.values[row][slot]), played, True, float(event.variances[row][slot]), key)

    def final(self) -> dict[int, tuple[float, float]]:
        """Every team's (strength, variance) after the last match, the ones carried in unplayed included."""
        out = dict(self.start)
        for team in self._state.visits:
            last = self.before(team, math.inf)
            out[team] = (last.value, last.variance)
        return out

    def through(self) -> float:
        return self.matches[-1].time if self.matches else -math.inf


def next_season(settings: StrengthSettings, final: Mapping[int, tuple[float, float]]) -> dict[int, tuple[float, float]]:
    return {team: (settings.carry * value, min(settings.carry ** 2 * variance + settings.veteran_variance,
                                                settings.new_team_variance)) for team, (value, variance) in final.items()}


@dataclass(frozen=True)
class SeasonStart:
    through: float  # when the last match behind it was scheduled: before that moment it is not known yet
    teams: Mapping[int, tuple[float, float]]


NO_START = SeasonStart(-math.inf, {})


# --- reading the canonical tables -----------------------------------------------------------------------------------

FINGERPRINT_SQL = """
SELECT COUNT(*), SUM(m.score_red), SUM(m.score_blue), MAX(m.last_updated),
       (SELECT MAX(mt.last_updated) FROM match_teams mt JOIN matches n ON n.match_key = mt.match_key WHERE n.season = %(s)s),
       (SELECT MAX(r.id) FROM raw_source_payloads r JOIN matches n ON n.match_key = r.source_object_id
        WHERE n.season = %(s)s AND r.source = 'tba' AND r.source_object_type = 'match' AND r.is_current)
FROM matches m WHERE m.season = %(s)s
"""
MATCHES_SQL = """
SELECT EXTRACT(EPOCH FROM m.scheduled_time)::float8, m.match_key, m.event_key, t.red, t.blue, m.score_red, m.score_blue,
       raw.red, raw.blue, m.competition_level = 'qualification'
FROM matches m
JOIN (SELECT mt.match_key, COALESCE(ARRAY_AGG(mt.team_number) FILTER (WHERE mt.alliance_color = 'red'), '{}') AS red,
             COALESCE(ARRAY_AGG(mt.team_number) FILTER (WHERE mt.alliance_color = 'blue'), '{}') AS blue
      FROM match_teams mt JOIN matches n ON n.match_key = mt.match_key WHERE n.season = %(s)s GROUP BY mt.match_key) t
  ON t.match_key = m.match_key
LEFT JOIN LATERAL (
    SELECT r.payload_json->'score_breakdown'->'red' #> %(fouls)s::text[] AS red,
           r.payload_json->'score_breakdown'->'blue' #> %(fouls)s::text[] AS blue
    FROM raw_source_payloads r
    WHERE r.source = 'tba' AND r.source_object_type = 'match' AND r.source_object_id = m.match_key AND r.is_current
    ORDER BY r.id DESC LIMIT 1) raw ON TRUE
WHERE m.season = %(s)s AND m.scheduled_time IS NOT NULL AND m.score_red >= 0 AND m.score_blue >= 0
"""


ON_RECORD_SQL = """
SELECT EXISTS (SELECT 1 FROM match_teams mt JOIN matches m ON m.match_key = mt.match_key WHERE mt.team_number = %(team)s
               AND m.season >= %(first)s AND m.season < %(season)s AND m.score_red >= 0 AND m.score_blue >= 0)
"""


def foul_path(season: int) -> list[str]:
    """Where a score breakdown holds the penalty points: the season's own setting once a person has entered it, else
    TBA's name in every season so far."""
    config = SEASONS.get(season)
    return list(config.breakdown.fouls) if config and config.breakdown else ["foulPoints"]


def _foul_points(value: Any, score: int) -> int:
    """Published penalty points, or 0 when there are none or they cannot be right."""
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= score else 0


class StrengthStore:
    """Seasons per database, each replayed when first asked for and again only from its first changed match."""

    def __init__(self, settings: StrengthSettings, starts: Mapping[int, SeasonStart],
                 correction: Correction | None = None) -> None:
        self.settings, self.starts, self.correction = settings, dict(starts), correction
        self._lock = threading.RLock()
        self._cached: dict[tuple[str, int], tuple[tuple, SeasonStart, SeasonStrengths]] = {}
        self._continued: dict[tuple[str, int], tuple[SeasonStrengths, SeasonStart]] = {}  # starts read from the database

    def season(self, database: Database, season: int) -> tuple[SeasonStart, SeasonStrengths]:
        with self._lock:
            return _load_season(database, self, season)

    def on_record(self, database: Database | None, team: int, season: int) -> bool:
        """Whether the database holds a scored match of a team from before `season`, back to the first start. Such a
        team is missing from a stored start only if the model was registered without its matches."""
        if database is None:
            return False
        with database.cursor() as cursor:
            cursor.execute(ON_RECORD_SQL, {"team": team, "season": season, "first": min(self.starts, default=season)})
            return bool(cursor.fetchone()[0])

    def _start(self, database: Database, season: int) -> SeasonStart:
        if season in self.starts or season <= min(self.starts, default=season):
            return self.starts.get(season, NO_START)
        before, played = self.season(database, season - 1)
        key = (database._config.database_url, season)
        old = self._continued.get(key)
        if old is None or old[0] is not played:  # unchanged: the same object, so only this season's new matches replay
            old = self._continued[key] = (played, SeasonStart(max(before.through, played.through()),
                                                              next_season(self.settings, played.final())))
        return old[1]


@consistent_reads  # the fingerprint and the rows it describes come from one snapshot
def _load_season(database: Database, store: StrengthStore, season: int) -> tuple[SeasonStart, SeasonStrengths]:
    start = store._start(database, season)
    key = (database._config.database_url, season)
    with database.cursor() as cursor:
        cursor.execute(FINGERPRINT_SQL, {"s": season})
        fouls = foul_path(season)
        fingerprint = (*cursor.fetchone(), *fouls)
        old = store._cached.get(key)
        if old and old[0] == fingerprint and old[1] is start:
            return old[1], old[2]
        cursor.execute(MATCHES_SQL, {"s": season, "fouls": fouls})
        matches = [StrengthMatch(time, name, event, tuple(red), tuple(blue), score_red, score_blue,
                                 _foul_points(foul_red, score_red), _foul_points(foul_blue, score_blue), bool(qual))
                   for time, name, event, red, blue, score_red, score_blue, foul_red, foul_blue, qual in cursor]
    strengths = SeasonStrengths(store.settings, matches, start.teams, old[2] if old else None)
    store._cached[key] = (fingerprint, start, strengths)
    return start, strengths


# --- the servable model ---------------------------------------------------------------------------------------------


class BoundStrength(BoundScoreRating):
    """The rating over one database's matches. Each season is read once per binding, so one response is consistent."""

    def __init__(self, store: StrengthStore, database: Database | None,
                 seasons: Mapping[int, tuple[SeasonStart, SeasonStrengths]] | None = None) -> None:
        self.settings, self._store, self._database = store.settings, store, database
        self._seasons = dict(seasons or {})

    def _season(self, season: int) -> tuple[SeasonStart, SeasonStrengths]:
        if season not in self._seasons:
            self._seasons[season] = self._store.season(self._database, season)
        return self._seasons[season]

    def rating(self, season: int, team: int, as_of: datetime) -> TeamStrength:
        moment, aged = as_of.timestamp(), 0
        s = self.settings
        for past in range(season, min(self._store.starts, default=season) - 1, -1):
            start, strengths = self._season(past)
            found = strengths.before(team, moment)
            if found is None and moment > start.through and team in start.teams:
                found = TeamStrength(*(start.teams[team][0], 0, True, start.teams[team][1]))
            if found is not None:
                value, variance = found.value, found.variance
                for _ in range(aged):
                    value, variance = next_season(s, {team: (value, variance)})[team]
                return found if not aged else TeamStrength(value, 0, True, variance)
            if moment > start.through and not self._store.on_record(self._database, team, past):
                break  # a new team: no older season needs to be read
            aged += 1
        return TeamStrength(s.new_team_value, 0, False, s.new_team_variance)

    def match_ratings(self, row: Any) -> tuple[list[TeamStrength], list[TeamStrength]]:
        """(red, blue) for a MatchFeatureRow, at the row's own as_of."""
        red, blue = ([self.rating(row.season, t.team_number, row.as_of) for t in teams]
                     for teams in (row.red_teams, row.blue_teams))
        return red, blue

    def predict_win_prob(self, row: Any) -> float:
        red, blue = self.match_ratings(row)
        return self.probability(red, blue, event=getattr(row, "event_key", None),
                                qualification=not PLAYOFF_KEY.search(getattr(row, "match_key", "")))

    def probability(self, red: Iterable[TeamStrength], blue: Iterable[TeamStrength], *, event: str | None = None,
                    qualification: bool = True) -> float:
        """P(red wins). `math.fsum` makes the order of the teams irrelevant to the last bit."""
        red, blue, s = list(red), list(blue), self.settings
        moved = sum(1 for t in (*red, *blue) if event is not None and t.event not in (None, event))
        variance = math.fsum([t.variance for t in (*red, *blue)]) + moved * s.event_drift \
            + 2 * s.noise * (1 - s.alliance_correlation)
        edge = math.fsum([t.value for t in red]) - math.fsum([t.value for t in blue])
        sharpness = s.sharpness if qualification else s.playoff_sharpness
        correction = self._store.correction
        if correction is None or not red or not blue:
            return 0.5 * (1.0 + math.erf(sharpness * edge / math.sqrt(2 * variance)))
        return correction.probability(signals(sharpness * edge / math.sqrt(variance), red, blue, correction.matches_cap))


def signals(edge: float, red: list[TeamStrength], blue: list[TeamStrength], matches_cap: int) -> tuple[float, ...]:
    """What a `Correction` weighs, in its order, each red minus blue."""
    def side(teams: list[TeamStrength]) -> tuple[float, ...]:
        values = [t.value for t in teams]
        return (math.fsum(values), max(values), sum(min(t.season_matches, matches_cap) for t in teams),
                math.fsum([t.variance for t in teams]))
    return (edge, *(r - b for r, b in zip(side(red), side(blue), strict=True)))


class TeamStrengthModel(ScoreRatingModel):
    """The registered settings and starting strengths. `bound` ties it to a database for one request."""

    def __init__(self, settings: StrengthSettings, starts: Mapping[int, SeasonStart],
                 correction: Correction | None = None) -> None:
        self.settings, self.starts, self.correction = settings, dict(starts), correction
        self.store = StrengthStore(settings, starts, correction)

    def bound(self, database: Database) -> BoundStrength:
        return BoundStrength(self.store, database)

    def save(self, path: Path) -> None:
        starts = {str(year): {"through": start.through, "teams": {str(t): [round(v, 5) for v in pair]
                                                                  for t, pair in sorted(start.teams.items())}}
                  for year, start in sorted(self.starts.items())}
        extra = {"correction": asdict(self.correction)} if self.correction else {}
        path.write_text(json.dumps({"rule": STRENGTH_RULE, "settings": asdict(self.settings), **extra, "starts": starts},
                                   separators=(",", ":")) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "TeamStrengthModel":
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
            if body["rule"] != STRENGTH_RULE:
                raise ValueError(f"rule {body['rule']!r}")
            starts = {int(year): SeasonStart(float(start["through"]), {int(t): (float(v), float(p))
                                                                       for t, (v, p) in start["teams"].items()})
                      for year, start in body["starts"].items()}
            correction = Correction(**body["correction"]) if "correction" in body else None
            return cls(StrengthSettings(**body["settings"]), starts, correction)
        except (KeyError, TypeError) as exc:
            raise ValueError(f"{path} is not a team strength model file: {exc!r}") from exc


__all__ = ["BoundStrength", "CORRECTED_MODEL_VERSION", "Correction", "STRENGTH_INPUTS", "STRENGTH_MODEL_VERSION",
           "STRENGTH_RULE", "SeasonStart", "SeasonStrengths", "StrengthMatch", "StrengthSettings", "StrengthStore",
           "TeamStrength", "TeamStrengthModel", "next_season", "signals"]
