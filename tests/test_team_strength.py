"""Version 2 of the scores-only rating (ml/ratings/team_strength.py): the rule itself. Synthetic data; no database."""

from __future__ import annotations

import math
import random
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from ml.ratings.score_rating import low_confidence
from ml.ratings.team_strength import (
    CHECKPOINT_EVERY,
    BoundStrength,
    SeasonStart,
    SeasonStrengths,
    StrengthMatch,
    StrengthStore,
    TeamStrengthModel,
    _foul_points,
    foul_path,
    next_season,
)

MODEL = TeamStrengthModel.load(Path("deploy/ml_registry/score_rating/v2/model.json"))
SETTINGS = MODEL.settings
T0 = datetime(2027, 3, 1, tzinfo=timezone.utc).timestamp()


def at(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, timezone.utc)


def season(count=60, scale=1.0, seed=1, teams=range(1, 13), event="2027e", first=T0) -> list[StrengthMatch]:
    """Team n's alliance contribution grows with n."""
    rng, out = random.Random(seed), []
    for i in range(count):
        six = rng.sample(list(teams), 6)
        red, blue = tuple(six[:3]), tuple(six[3:])
        points = [round(scale * (50 + 10 * sum(t % 100 for t in a))) for a in (red, blue)]
        out.append(StrengthMatch(first + 600 * i, f"{event}_qm{i}", event, red, blue, *points, 0, 0, True))
    return out


def bound(matches, start=None) -> BoundStrength:
    start = start or SeasonStart(-math.inf, {})
    return BoundStrength(StrengthStore(SETTINGS, {2027: start}), None,
                         {2027: (start, SeasonStrengths(SETTINGS, matches, start.teams))})


def row(red, blue, when=T0 + 86400, key="2027e_qm99"):
    teams = lambda side: [SimpleNamespace(team_number=t) for t in side]  # noqa: E731
    return SimpleNamespace(season=2027, as_of=at(when), event_key="2027e", match_key=key, red_teams=teams(red), blue_teams=teams(blue))


def same(one: SeasonStrengths, two: SeasonStrengths) -> bool:
    return one.final() == two.final() and all(
        one.before(t, m.time) == two.before(t, m.time) for m in one.matches[::7] for t in (*m.red, *m.blue))


def test_it_learns_the_order_and_is_surer_with_more_matches():
    book = bound(season())
    late = [book.rating(2027, t, at(T0 + 86400)) for t in range(1, 13)]
    early = [book.rating(2027, t, at(T0 + 600 * 10)) for t in range(1, 13)]
    assert sorted(range(12), key=lambda i: late[i].value) == list(range(12))
    assert max(r.variance for r in late) < min(r.variance for r in early)
    assert low_confidence(book.rating(2027, t, at(T0 + 1200)) for t in range(1, 13)) and not low_confidence(late)


def test_swapping_the_alliances_gives_the_complement_and_team_order_is_irrelevant():
    book = bound(season())
    p = book.predict_win_prob(row([1, 7, 9], [2, 5, 12]))
    assert p + book.predict_win_prob(row([2, 5, 12], [1, 7, 9])) == pytest.approx(1.0, abs=1e-15)
    assert p == book.predict_win_prob(row([9, 1, 7], [12, 2, 5]))
    assert book.predict_win_prob(row([501, 502, 503], [504, 505, 506])) == 0.5


def test_swapping_the_colours_of_every_match_changes_no_strength():
    matches = season()
    swapped = [replace(m, red=m.blue, blue=m.red, score_red=m.score_blue, score_blue=m.score_red) for m in matches]
    one, two = (SeasonStrengths(SETTINGS, m, {}).final() for m in (matches, swapped))
    assert all(one[t] == pytest.approx(two[t], abs=1e-6) for t in one)


def test_a_strength_never_uses_the_match_itself_a_simultaneous_one_or_a_later_one():
    matches = season()
    moment = matches[40].time
    matches.append(replace(matches[40], key="2027e_qm40b"))  # a second match at the same minute
    changed = [m if m.time < moment else replace(m, score_red=999, score_blue=0) for m in matches]
    one, two = bound(matches), bound(changed)
    assert all(one.rating(2027, t, at(moment)) == two.rating(2027, t, at(moment)) for t in range(1, 13))
    assert any(one.rating(2027, t, at(moment + 1)) != two.rating(2027, t, at(moment + 1)) for t in range(1, 13))


def test_a_season_start_is_unknown_until_the_season_before_it_ended():
    known = SeasonStart(T0 - 1000, {5: (1.5, 0.1)})
    store = StrengthStore(SETTINGS, {2026: SeasonStart(-math.inf, {}), 2027: known})
    last = SeasonStrengths(SETTINGS, season(event="2026e", first=T0 - 100_000), {})
    book = BoundStrength(store, None, {2026: (store.starts[2026], last), 2027: (known, SeasonStrengths(SETTINGS, [], known.teams))})
    assert book.rating(2027, 5, at(T0)).value == 1.5
    early = book.rating(2027, 5, at(T0 - 90_000))
    assert early.value == pytest.approx(SETTINGS.carry * last.before(5, T0 - 90_000).value)
    assert book.rating(2027, 5, at(T0 - 200_000)).seen is False
    assert book.rating(2027, 99999, at(T0)).seen is False


def test_penalty_points_given_to_an_alliance_count_for_less():
    plain = [StrengthMatch(T0 + i, f"m{i:02}", "2027e", (1, 2, 3), (4, 5, 6), 100, 60, 0, 0, True) for i in range(30)]
    gifted = [replace(m, foul_red=40) for m in plain]
    assert SeasonStrengths(SETTINGS, plain, {}).final()[1][0] > SeasonStrengths(SETTINGS, gifted, {}).final()[1][0]
    assert [_foul_points(v, 50) for v in (12, 0, None, True, -3, 51, "9", 1.5)] == [12, 0, 0, 0, 0, 0, 0, 0]
    assert foul_path(2026) == foul_path(2027) == foul_path(2099) == ["foulPoints"]


def test_the_size_of_the_games_scores_does_not_matter():
    small, large = (SeasonStrengths(SETTINGS, season(scale=k), {}).final() for k in (1, 10))
    assert all(small[t][0] == pytest.approx(large[t][0], abs=1e-3) for t in small)


@pytest.mark.parametrize("matches", [
    [],
    [StrengthMatch(T0, "m", "e", (), (1, 2, 3), 10, 20, 0, 0, True)],
    [StrengthMatch(T0 + i, f"m{i}", "e", (1, 2, 3), (4, 5, 6), 0, 0, 0, 0, True) for i in range(40)],
    [StrengthMatch(T0 + i, f"m{i}", "e", (1, 2), (4, 5, 6, 7), 5, 9, 0, 0, i % 2 == 0) for i in range(40)],
    [StrengthMatch(T0 + i, f"m{i}", "e", (1, 1, 2), (2, 5, 6), 50 * i, 9, 0, 0, True) for i in range(40)],  # listed twice
    [StrengthMatch(T0 + i, f"m{i}", f"e{i % 2}", (1, 2, 3), (4, 5, 6), 50 + i, 9 * i, 0, 0, True) for i in range(40)],  # two events at once
    season(count=50, teams=range(1, 120)),  # more teams than an event normally has
    [*season(count=30), StrengthMatch(T0 + 30 * 600, "x", "2027e", (1, 2, 3), (4, 5, 6), 10**7, 0, 0, 0, True), *season(count=20, first=T0 + 40_000)],
])
def test_odd_match_records_never_break_it(matches):
    final = SeasonStrengths(SETTINGS, matches, {}).final()
    assert all(math.isfinite(v) and p > 0 for v, p in final.values())


def test_a_team_that_left_an_event_is_no_longer_moved_by_it():
    first = season(count=40)
    away = StrengthMatch(T0 + 50_000, "2027f_qm1", "2027f", (1, 21, 22), (23, 24, 25), 90, 90, 0, 0, True)
    later = season(count=30, seed=5, teams=range(2, 13), first=T0 + 60_000, event="2027e")
    without, with_ = (SeasonStrengths(SETTINGS, [*first, away, *more], {}) for more in ([], later))
    assert without.final()[1] == with_.final()[1]


def test_new_results_replay_only_from_the_first_change_and_give_the_same_answer():
    matches = [*season(count=700), *season(count=700, seed=2, teams=range(101, 140), event="2027f", first=T0 + 100)]
    matches.sort(key=lambda m: (m.time, m.key))
    start: dict = {3: (0.4, 0.1)}
    old = SeasonStrengths(SETTINGS, matches[:1300], start)
    before = old.final()
    grown = SeasonStrengths(SETTINGS, matches, start, old)
    assert grown.replayed <= 100 + CHECKPOINT_EVERY and same(grown, SeasonStrengths(SETTINGS, matches, start))
    corrected = [*matches[:1150], replace(matches[1150], score_red=0), *matches[1151:]]
    assert same(SeasonStrengths(SETTINGS, corrected, start, grown), SeasonStrengths(SETTINGS, corrected, start))
    early = [*matches[:3], replace(matches[3], score_red=0), *matches[4:]]
    assert same(SeasonStrengths(SETTINGS, early, start, grown), SeasonStrengths(SETTINGS, early, start))
    removed = matches[:900]
    assert same(SeasonStrengths(SETTINGS, removed, start, grown), SeasonStrengths(SETTINGS, removed, start))
    assert old.final() == before  # reloading never changes what an answer in progress is reading


def test_chances_are_nearer_to_even_while_teams_are_little_known():
    sure, unsure = bound(season()), bound(season(), SeasonStart(-math.inf, {}))
    red, blue = ([sure.rating(2027, t, at(T0 + 86400)) for t in side] for side in ([10, 11, 12], [1, 2, 3]))
    vague = lambda side: [replace(r, variance=SETTINGS.new_team_variance) for r in side]  # noqa: E731
    assert 0.5 < unsure.probability(vague(red), vague(blue)) < sure.probability(red, blue) < 1
    assert sure.probability(red, blue, qualification=False) != sure.probability(red, blue)
    assert sure.predict_win_prob(row([10, 11, 12], [1, 2, 3], key="2027e_sf1m1")) == sure.probability(red, blue, qualification=False)


def test_the_model_file_round_trips_and_a_wrong_one_is_refused(tmp_path):
    path = tmp_path / "model.json"
    MODEL.save(path)
    assert path.read_bytes() == Path("deploy/ml_registry/score_rating/v2/model.json").read_bytes()
    assert sorted(MODEL.starts) == [2024, 2025, 2026, 2027] and len(MODEL.starts[2027].teams) > 3000
    for text in ('{"slope": 1}', '{"rule": "other", "settings": {}, "starts": {}}', '{"rule": "team_strength", "settings": {}, "starts": {}}'):
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError):
            TeamStrengthModel.load(path)
    with pytest.raises(ValueError):
        replace(SETTINGS, noise=float("nan"))


def test_next_season_pulls_towards_average_and_is_less_sure():
    value, variance = next_season(SETTINGS, {1: (2.0, 0.05)})[1]
    assert 0 < value < 2.0 and 0.05 < variance <= SETTINGS.new_team_variance


# --- version 3: the same strengths, the odds read off five signals ----------------------------------------------------

V3 = TeamStrengthModel.load(Path("deploy/ml_registry/score_rating/v3/model.json"))


def corrected(matches, start=None) -> BoundStrength:
    start = start or SeasonStart(-math.inf, {})
    return BoundStrength(StrengthStore(SETTINGS, {2027: start}, V3.correction), None,
                         {2027: (start, SeasonStrengths(SETTINGS, matches, start.teams))})


def test_version_3_changes_only_the_odds_never_a_strength(tmp_path):
    assert V3.settings == MODEL.settings and V3.starts == MODEL.starts and MODEL.correction is None
    V3.save(tmp_path / "model.json")
    assert (tmp_path / "model.json").read_bytes() == Path("deploy/ml_registry/score_rating/v3/model.json").read_bytes()
    one, two = bound(season()), corrected(season())
    assert one.match_ratings(row([1, 7, 9], [2, 5, 12])) == two.match_ratings(row([1, 7, 9], [2, 5, 12]))
    assert one.predict_win_prob(row([1, 7, 9], [2, 5, 12])) != two.predict_win_prob(row([1, 7, 9], [2, 5, 12]))


@pytest.mark.parametrize("key", ["2027e_qm99", "2027e_sf1m1"])
def test_version_3_is_symmetric_and_ignores_the_order_of_the_teams(key):
    book = corrected(season())
    for seed in range(40):
        six = random.Random(seed).sample(range(1, 20), 6)  # 13 to 19 were never seen
        p = book.predict_win_prob(row(six[:3], six[3:], key=key))
        assert 0 < p < 1 and p + book.predict_win_prob(row(six[3:], six[:3], key=key)) == pytest.approx(1.0, abs=1e-15)
        assert p == book.predict_win_prob(row(six[2::-1], six[:2:-1], key=key))
    assert book.predict_win_prob(row([501, 502, 503], [504, 505, 506], key=key)) == 0.5


def test_version_3_uses_nothing_from_the_match_itself_or_later():
    matches = season()
    moment = matches[40].time
    changed = [m if m.time < moment else replace(m, score_red=999, score_blue=0) for m in matches]
    ask = row(matches[40].red, matches[40].blue, when=moment)
    assert corrected(matches).predict_win_prob(ask) == corrected(changed).predict_win_prob(ask)


def test_version_3_stops_counting_experience_at_its_cap_and_accepts_an_incomplete_alliance():
    book = corrected(season())
    red, blue = ([book.rating(2027, t, at(T0 + 86400)) for t in side] for side in ([1, 7, 9], [2, 5, 12]))
    played = lambda side, n: [replace(r, season_matches=n) for r in side]  # noqa: E731
    odds = [book.probability(played(red, n), played(blue, 0)) for n in (0, 10, 25, 26, 500)]
    assert odds[0] < odds[1] < odds[2] == odds[3] == odds[4] < 1
    assert 0 < book.probability(red[:2], blue) < book.probability(red, blue)
    assert book.probability([], blue) == bound(season()).probability([], blue)


def test_a_broken_correction_is_refused():
    with pytest.raises(ValueError):
        replace(V3.correction, edge=float("nan"))
    with pytest.raises(ValueError):
        replace(V3.correction, matches_cap=0)
