"""The skills graph (workspaces/skills.py). Synthetic data only."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from ml.ratings.score_rating import TeamRating
from tests import test_workspaces_api as accounts
from tests.test_workspaces_api import EVENT, TEAMS, canonical, join, make_app, member  # noqa: F401 (canonical: fixture)
from workspaces import scouting_forms as forms
from workspaces import skills
from workspaces.errors import WorkspaceError


def feature(epa: float | None = None, source: str | None = "2026early", defense: float | None = None, seen: int = 0):
    return SimpleNamespace(epa_total=epa, epa_auto=epa, epa_endgame=epa, epa_total_present=epa is not None,
                           epa_source_event_key=source if epa is not None else None, defense_score=defense,
                           defense_observation_count=seen, feeding_score=None, feeding_observation_count=0,
                           consistency_rating=50.0, matches_used=4)


def this_game(source: str | None) -> bool:
    return source is not None and source.startswith("2026")


def test_a_standing_is_the_share_of_the_other_teams_beaten_with_a_tie_counting_half():
    placed = skills.standings({1: 10, 2: 20, 3: 20, 4: 30, 5: 40, 6: 50})
    assert placed == {1: 0, 2: 30, 3: 30, 4: 60, 5: 80, 6: 100}
    assert set(skills.standings(dict.fromkeys(range(8), 3.0)).values()) == {50}


def test_too_few_teams_get_no_standing_at_all():
    assert skills.standings({n: float(n) for n in range(skills.MIN_TEAMS - 1)}) == {}


def test_scoring_follows_the_scores_only_rating_and_epa_covers_auto_and_endgame_only_for_this_game():
    own = skills._own_ratings({1: [{"defense": 4, "feeding": None, "answers": [
        {"id": "auto_rating", "type": "rating", "value": 5}]}] * 2}, [1, 2])
    rating = lambda team: TeamRating(0.5, 3, team == 1)  # noqa: E731
    epa = skills._sides({1: feature(30.0), 2: feature()}, own, rating, this_game)
    assert [epa[s].source for s in ("scoring", "auto", "endgame")] == [skills.SCORE_RATING, skills.EPA, skills.EPA]
    assert epa["scoring"].values[1].value == 0.5 and epa["scoring"].values[2].value is None
    unloaded = skills._sides({1: feature(30.0), 2: feature()}, own, None, this_game)
    assert unloaded["scoring"].source == skills.EPA  # only when the rating is not loaded
    assert skills._sides({1: feature(), 2: feature()}, own, None, this_game)["scoring"].source is None
    assert epa["auto"].values[2].value is None  # a gap, although scouts could have rated it
    old_game = skills._sides({1: feature(30.0, "2025last"), 2: feature(9.0, "2025last")}, own, rating, this_game)
    assert old_game["scoring"].source == skills.SCORE_RATING and old_game["scoring"].values[2].value is None
    assert old_game["auto"].source == skills.OWN_SCOUTS and old_game["auto"].values[1] == skills.Value(5.0, 2)


def test_defense_never_comes_from_scores_and_takes_the_source_that_covers_more_teams():
    shared = {1: feature(90.0, defense=2.0, seen=3), 2: feature(10.0, defense=4.0, seen=2)}
    one = skills._own_ratings({1: [{"defense": 5, "feeding": None, "answers": []}] * 2}, [1, 2])
    assert skills._sides(shared, one, None, this_game)["defense"].source == skills.SHARED_SCOUTS
    nobody = skills._sides({1: feature(90.0), 2: feature(10.0)}, one, None, this_game)["defense"]
    assert nobody.source == skills.OWN_SCOUTS and nobody.values[2].value is None  # unscouted, whatever it scores
    single = skills._own_ratings({1: [{"defense": 5, "feeding": None, "answers": []}]}, [1])
    value = skills._sides({1: feature()}, single, None, this_game)["defense"].values[1]
    assert value == skills.Value(None, 1)  # one report is not a rating


def test_the_graphs_questions_can_be_reworded_but_must_stay_ratings():
    kept = forms.clean_questions([{"id": "auto_rating", "label": "Spore auto", "type": "rating"}])
    assert kept[0]["id"] == "auto_rating"
    with pytest.raises(WorkspaceError):
        forms.clean_questions([{"id": "auto_rating", "label": "Auto?", "type": "yes_no"}])


@accounts.pytestmark
@pytest.mark.usefixtures("canonical")
class TestApi:
    @pytest.fixture(autouse=True)
    def _setting(self, monkeypatch):
        yield from accounts._environment.__wrapped__(monkeypatch, None)

    def test_scouts_ratings_reach_the_graph_only_for_members_who_may_read_them(self):
        from api.dependencies import get_epa_source
        from ml.ratings.provider import StatboticsPointInTimeEpa

        app = make_app()
        app.dependency_overrides[get_epa_source] = lambda: SimpleNamespace(provider=StatboticsPointInTimeEpa(accounts._db()))
        admin = member(app, "ada")
        scout, base = join(app, admin, "sky", "scout"), member(app, "bo")
        with accounts._db().cursor() as c:  # the sentinel matches are in 2030: play the first two
            c.execute("UPDATE matches SET scheduled_time = '2026-03-01', score_red = 10, score_blue = 20 "
                      "WHERE match_key = ANY(%s)", ([f"{EVENT}_qm1", f"{EVENT}_qm2"],))
        for n, team in enumerate(TEAMS):
            for match in (1, 2, 3):  # match 3 has not been played, so its report does not count yet
                sent = scout.post("/workspace/scouting/reports", json={
                    "match_key": f"{EVENT}_qm{match}", "team_number": team, "defense_rating": 5 if match == 3 else n % 6,
                    "answers": {"auto_rating": n}})
                assert sent.status_code == 201, sent.text

        def graph(who, **more):
            return who.get("/workspace/skills", params={"event_key": EVENT, **more})
        found = graph(admin).json()
        best = next(t for t in found["teams"] if t["team_number"] == TEAMS[5])["skills"]
        worst = next(t for t in found["teams"] if t["team_number"] == TEAMS[0])["skills"]
        assert best["defense"] == {"standing": 100, "value": 5, "n": 2, "missing": None}
        assert worst["defense"] == {"standing": 0, "value": 0, "n": 2, "missing": None}  # a real 0, seen twice
        assert best["auto"]["standing"] == 100 and best["feeding"]["missing"] == "not_scouted"
        assert best["endgame"] == {"standing": None, "value": None, "n": 0, "missing": "not_scouted"}
        early = graph(admin, as_of="2026-02-01T00:00:00Z").json()["teams"][0]["skills"]
        assert early["defense"]["missing"] == "not_scouted"  # nothing had been played
        assert graph(base).status_code == 403 and graph(accounts.browser(app)).status_code == 401
        assert graph(admin, event_key="9988nope").status_code == 404
