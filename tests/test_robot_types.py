"""What type of robot a team seems to be (workspaces/robot_types.py). Synthetic data only."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from tests import test_workspaces_api as accounts
from tests.test_workspaces_api import EVENT, TEAMS, canonical, join, make_app, member  # noqa: F401 (canonical: fixture)
from workspaces import robot_types as types


def skills(scoring: float | None = 50, auto: float | None = 50, endgame: float | None = 50) -> dict[str, float | None]:
    return {"scoring": scoring, "auto": auto, "endgame": endgame}


def test_a_robot_nobody_has_watched_enough_has_no_type_whatever_it_scores():
    assert types.classify(2, 2, 0, skills(100, 100, 100)) == types.Guess(None, missing=types.TOO_FEW_MATCHES)


def test_defending_and_feeding_come_from_the_scouts_and_beat_the_scores():
    assert types.classify(6, 5, 0, skills(100, 100, 100)) == types.Guess(types.DEFENDER, True)
    assert types.classify(6, 1, 3, skills(0, 0, 0)) == types.Guess(types.FEEDER, False)  # half of them: a close call
    assert types.classify(6, 0, 0, skills(0, 0, 0)).kind not in (types.DEFENDER, types.FEEDER)  # weak is not a defender


def test_the_best_skill_names_the_type_and_a_missing_one_leaves_it_open():
    assert types.classify(6, 0, 0, skills(scoring=90)) == types.Guess(types.SCORER, True)
    assert types.classify(6, 0, 0, skills(auto=90, scoring=85)) == types.Guess(types.AUTO, False)
    assert types.classify(3, 0, 0, skills(endgame=90)) == types.Guess(types.CLIMBER, False)  # few matches
    assert types.classify(6, 0, 0, skills(80, 80, 80)) == types.Guess(types.ALL_ROUND, True)
    assert types.classify(6, 0, 0, skills(10, 20, 5)) == types.Guess(types.DEVELOPING, True)
    assert types.classify(6, 0, 0, skills(scoring=None)) == types.Guess(None, missing=types.SKILL_MISSING)


def test_a_match_two_scouts_watched_counts_once_and_a_low_rating_is_not_a_role():
    report = {"match_key": "a", "defense": 4, "feeding": 1}
    assert types._watched([report, report, {"match_key": "b", "defense": None, "feeding": None}]) == (2, 1, 0)


@accounts.pytestmark
@pytest.mark.usefixtures("canonical")
class TestApi:
    @pytest.fixture(autouse=True)
    def _setting(self, monkeypatch):
        yield from accounts._environment.__wrapped__(monkeypatch, None)

    def test_only_members_who_may_read_scouting_see_the_types(self):
        from api.dependencies import get_epa_source
        from ml.ratings.provider import StatboticsPointInTimeEpa

        app = make_app()
        app.dependency_overrides[get_epa_source] = lambda: SimpleNamespace(provider=StatboticsPointInTimeEpa(accounts._db()))
        admin = member(app, "ada")
        scout, base = join(app, admin, "sky", "scout"), member(app, "bo")
        with accounts._db().cursor() as c:
            c.execute("UPDATE matches SET scheduled_time = '2026-03-01', score_red = 10, score_blue = 20 "
                      "WHERE event_key = %s", (EVENT,))
            c.execute("SELECT match_key FROM matches WHERE event_key = %s ORDER BY 1 LIMIT 3", (EVENT,))
            played = [row[0] for row in c.fetchall()]
        for match in played:
            sent = scout.post("/workspace/scouting/reports", json={"match_key": match, "team_number": TEAMS[0], "defense_rating": 4})
            assert sent.status_code == 201, sent.text

        def ask(who):
            return who.get("/workspace/robot-types", params={"event_key": EVENT})
        found = ask(admin).json()
        teams = {t["team_number"]: t for t in found["teams"]}
        assert (teams[TEAMS[0]]["type"], teams[TEAMS[0]]["matches_defended"]) == ("defender", 3)
        assert teams[TEAMS[1]]["type"] is None and teams[TEAMS[1]]["missing"] == "too_few_matches"
        assert found["validation_status"] == "not_validated"
        assert {t["type"]: t["teams"] for t in found["types"]}["defender"] == 1
        assert ask(base).status_code == 403 and ask(scout).status_code == 403 and ask(accounts.browser(app)).status_code == 401
