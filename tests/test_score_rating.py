"""The scores-only rating (ml/ratings/score_rating.py): the rule itself. Pure; no database."""

from __future__ import annotations

import math
import random
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from ml.ratings.score_rating import (
    BoundScoreRating,
    ScoredMatch,
    ScoreRatingModel,
    ScoreRatings,
    ScoreRatingSettings,
    build_seasons,
    low_confidence,
)
from scripts.register_score_rating import RATING_SETTINGS

DAY = 86400.0
START = {season: datetime(season, 3, 1, tzinfo=timezone.utc).timestamp() for season in range(2024, 2030)}


def at(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, timezone.utc)


def season_matches(season: int, count: int = 60, scale: float = 1.0, seed: int = 1) -> list[ScoredMatch]:
    """Twelve teams; team n's alliance contribution grows with n."""
    rng, out = random.Random(seed), []
    for i in range(count):
        teams = rng.sample(range(1, 13), 6)
        red, blue = tuple(teams[:3]), tuple(teams[3:])
        out.append(ScoredMatch(START[season] + i * 600, f"{season}e_qm{i}", red, blue,
                               round(scale * (50 + 10 * sum(red))), round(scale * (50 + 10 * sum(blue))), True))
    return out


def ratings(matches: dict, settings: ScoreRatingSettings = RATING_SETTINGS) -> ScoreRatings:
    return ScoreRatings(settings, build_seasons(settings, matches))


def test_one_update_by_hand():
    settings = ScoreRatingSettings(2024, 0.5, 0.22, 4, 0.7, 2.2, 1 / 3, 1)
    book = ratings({2024: [ScoredMatch(START[2024], "m", (1, 2, 3), (4, 5, 6), 100, 60, True)]}, settings)
    # mean 80, sd 20: red is +1 spread above average, blue -1; the first step is 0.5, shared by three teams
    assert book.at(2024, 1, at(START[2024] + 1)).value == pytest.approx(0.5 * 1 / 3)
    assert book.at(2024, 4, at(START[2024] + 1)).value == pytest.approx(-0.5 * 1 / 3)


def test_playoff_matches_count_a_third():
    settings = ScoreRatingSettings(2024, 0.5, 0.22, 4, 0.7, 2.2, 1 / 3, 1)
    book = ratings({2024: [ScoredMatch(START[2024], "m", (1, 2, 3), (4, 5, 6), 100, 60, False)]}, settings)
    assert book.at(2024, 1, at(START[2024] + 1)).value == pytest.approx(0.5 / 3 / 3)


def test_a_rating_never_uses_the_match_itself_a_simultaneous_one_or_a_later_one():
    matches = season_matches(2024)
    moment = matches[40].time
    changed = [m if m.time < moment else ScoredMatch(m.time, m.key, m.red, m.blue, 999, 0, True) for m in matches]
    before, after = ratings({2024: matches}), ratings({2024: changed})
    for team in range(1, 13):
        assert before.at(2024, team, at(moment)) == after.at(2024, team, at(moment))
    assert any(before.at(2024, t, at(moment + 1)) != after.at(2024, t, at(moment + 1)) for t in range(1, 13))


def test_an_early_moment_never_sees_the_previous_seasons_later_matches():
    book = ratings({2024: season_matches(2024), 2025: season_matches(2025)})
    early = at(season_matches(2024)[30].time)
    assert book.at(2025, 5, early).value == pytest.approx(0.7 * book.at(2024, 5, early).value)
    assert book.at(2024, 5, at(START[2024])).seen is False


def test_a_new_season_starts_from_the_last_one_and_a_rookie_at_zero():
    book = ratings({2024: season_matches(2024)})
    kickoff = at(START[2027])
    assert book.at(2025, 12, kickoff).value == pytest.approx(0.7 * book.at(2024, 12, kickoff).value)
    assert book.at(2027, 12, kickoff).value == pytest.approx(0.7 ** 3 * book.at(2024, 12, kickoff).value)
    veteran, rookie = book.at(2027, 12, kickoff), book.at(2027, 11999, kickoff)
    assert veteran.seen and veteran.season_matches == 0
    assert (rookie.value, rookie.season_matches, rookie.seen) == (0.0, 0, False)


def test_the_size_of_the_games_scores_does_not_matter():
    # A 2027 game scoring ten times as much gives the same ratings: nothing is tuned to one game's points.
    small, large = ratings({2027: season_matches(2027)}), ratings({2027: season_matches(2027, scale=10)})
    end = at(START[2027] + DAY)
    for team in range(1, 13):
        assert small.at(2027, team, end).value == pytest.approx(large.at(2027, team, end).value, abs=1e-9)
    assert [small.at(2027, t, end).value for t in (1, 12)] == sorted(small.at(2027, t, end).value for t in (1, 12))


@pytest.mark.parametrize("matches", [
    [ScoredMatch(START[2027], "m1", (), (1, 2, 3), 10, 20, True)],  # an alliance TBA lists without teams
    [ScoredMatch(START[2027] + i, f"m{i}", (1, 2, 3), (4, 5, 6), 0, 0, True) for i in range(30)],  # all scores equal
    [ScoredMatch(START[2027] + i, f"m{i}", (1, 2), (4, 5, 6, 7), 5, 9, True) for i in range(30)],
    [],
])
def test_odd_match_records_never_break_it(matches):
    book = ratings({2027: matches})
    assert all(math.isfinite(book.at(2027, t, at(START[2027] + DAY)).value) for t in range(1, 9))


def _row(red, blue, season=2024, as_of=at(START[2024] + DAY)):
    team = lambda n: SimpleNamespace(team_number=n)  # noqa: E731
    return SimpleNamespace(season=season, as_of=as_of, red_teams=[team(t) for t in red], blue_teams=[team(t) for t in blue])


def test_swapping_alliances_gives_the_complement_and_team_order_is_irrelevant():
    bound = BoundScoreRating(RATING_SETTINGS, ratings({2024: season_matches(2024)}))
    red, blue = [1, 7, 9], [2, 5, 12]
    p = bound.predict_win_prob(_row(red, blue))
    assert p + bound.predict_win_prob(_row(blue, red)) == 1.0
    assert p == bound.predict_win_prob(_row(red[::-1], [12, 2, 5]))
    assert bound.predict_win_prob(_row([10, 11, 12], [1, 2, 3])) > 0.9
    assert bound.predict_win_prob(_row([501, 502, 503], [504, 505, 506])) == 0.5


def test_probability_is_the_logistic_function_and_never_overflows():
    bound = BoundScoreRating(RATING_SETTINGS, ratings({}))
    assert bound.probability([0.4], [0.1]) == pytest.approx(1 / (1 + math.exp(-RATING_SETTINGS.slope * 0.3)))
    assert bound.probability([1e6], []) == 1.0 and bound.probability([], [1e6]) == 0.0


def test_low_confidence_until_every_team_has_three_matches():
    matches = season_matches(2024)
    book = ratings({2024: matches})
    counts = lambda moment: [book.at(2024, t, at(moment)) for t in range(1, 13)]  # noqa: E731
    assert low_confidence(counts(matches[2].time))
    assert not low_confidence(counts(matches[-1].time))


def test_seasons_kept_from_an_earlier_load_give_the_same_ratings():
    old, new = season_matches(2025), season_matches(2026)
    whole = build_seasons(RATING_SETTINGS, {2025: old, 2026: new})
    partial = build_seasons(RATING_SETTINGS, {2026: new}, kept=build_seasons(RATING_SETTINGS, {2025: old}))
    assert whole[2026].final == partial[2026].final


def test_the_model_file_round_trips_and_a_wrong_one_is_refused(tmp_path):
    path = tmp_path / "model.json"
    ScoreRatingModel(RATING_SETTINGS).save(path)
    assert ScoreRatingModel.load(path).settings == RATING_SETTINGS
    path.write_text('{"slope": 1}', encoding="utf-8")
    with pytest.raises(ValueError):
        ScoreRatingModel.load(path)
    with pytest.raises(ValueError):
        ScoreRatingSettings(2024, 0.5, 0.22, 4, 0.7, float("nan"), 1 / 3, 20)
