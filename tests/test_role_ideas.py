"""Defending and feeding ideas for a match (workspaces/role_ideas.py). Synthetic data only."""

from __future__ import annotations

import itertools
from types import SimpleNamespace

import pytest

from tests import test_workspaces_api as accounts
from tests.test_workspaces_api import EVENT, canonical, join, make_app, member  # noqa: F401 (canonical: fixture)
from workspaces import role_ideas as r

OURS, THEIRS = (1, 2, 3), (4, 5, 6)


def robot(scoring=50.0, defense=None, feeding=None) -> r.Skill:
    return r.Skill(scoring, {"defense": defense, "feeding": feeding}, {"defense": 3, "feeding": 3})


def field(**over) -> dict[int, r.Skill]:
    """Robot 1 is our best scorer and 4 is theirs; nobody has been rated."""
    teams = {1: robot(90), 2: robot(40), 3: robot(20), 4: robot(95), 5: robot(50), 6: robot(10)}
    return teams | {int(k[1:]): v for k, v in over.items()}


def ideas(skills):
    return {i.role: (i.team, i.target, i.missing) for i in r.ideas(OURS, THEIRS, skills)}


def test_the_best_rated_defender_takes_their_best_scorer_and_the_feeder_feeds_ours():
    found = ideas(field(t2=robot(40, defense=4), t3=robot(20, defense=3, feeding=4.5)))
    assert found == {"defense": (2, 4, None), "feeding": (3, 1, None)}


def test_one_robot_never_gets_both_roles():
    assert ideas(field(t3=robot(20, defense=3, feeding=5))) == {"defense": (None, None, r.ROBOT_BUSY), "feeding": (3, 1, None)}


def test_weak_scoring_alone_never_makes_a_defender_or_feeder():
    assert ideas(field()) == dict.fromkeys(r.ROLES, (None, None, r.NOT_ENOUGH_SCOUTING))
    low = {f"t{t}": robot(s, 2, 2) for t, s in ((1, 90), (2, 40), (3, 0))}
    assert ideas(field(**low)) == dict.fromkeys(r.ROLES, (None, None, r.NOBODY_GOOD))


def test_a_robot_that_gives_up_too_much_scoring_is_left_scoring():
    assert ideas(field(t1=robot(90, defense=5, feeding=5)))["defense"] == (None, None, r.NEEDED_FOR_SCORING)
    close = field(t2=robot(85, defense=5, feeding=5))  # within MIN_GAP of both best scorers
    assert ideas(close) == dict.fromkeys(r.ROLES, (None, None, r.NEEDED_FOR_SCORING))


def test_without_scoring_numbers_there_is_no_idea():
    assert ideas(field(t2=robot(40, defense=5, feeding=5), t5=robot(None))) == {
        "defense": (None, None, r.NO_SCORING), "feeding": (2, 1, None)}


def test_every_combination_gives_a_legal_answer_whatever_the_order_of_the_teams():
    for a, b, c in itertools.product(((90, 4, None), (40, 3, 3), (None, None, None), (40, 5, 5), (0, 0, 2)), repeat=3):
        skills = field(t1=robot(*a), t2=robot(*b), t3=robot(*c))
        found = r.ideas(OURS, THEIRS, skills)
        assert found == r.ideas(OURS[::-1], THEIRS[::-1], skills)
        teams = [i.team for i in found if i.team]
        assert len(teams) == len(set(teams)) and all((i.team is None) == (i.missing is not None) for i in found)
        assert all(i.target in (THEIRS if i.role == "defense" else OURS) and i.target != i.team for i in found if i.team)


@accounts.pytestmark
@pytest.mark.usefixtures("canonical")
class TestApi:
    @pytest.fixture(autouse=True)
    def _setting(self, monkeypatch):
        yield from accounts._environment.__wrapped__(monkeypatch, None)

    def test_only_members_who_may_read_scouting_get_ideas_and_no_odds_are_given(self):
        from api.dependencies import get_epa_source
        from ml.ratings.provider import StatboticsPointInTimeEpa

        app = make_app()
        app.dependency_overrides[get_epa_source] = lambda: SimpleNamespace(provider=StatboticsPointInTimeEpa(accounts._db()))
        admin = member(app, "ada")
        scout, drive = join(app, admin, "sky", "scout"), join(app, admin, "dee", "drive")
        with accounts._db().cursor() as c:
            c.execute("SELECT match_key FROM matches WHERE event_key = %s ORDER BY 1 LIMIT 1", (EVENT,))
            match = c.fetchone()[0]

        def ask(who, key=match, side="red"):
            return who.get("/workspace/role-ideas", params={"match_key": key, "side": side})
        assert ask(scout).status_code == 403 and ask(accounts.browser(app)).status_code == 401
        assert ask(admin, "2099nope_qm1").status_code == 404 and ask(admin, side="green").status_code == 422
        body = ask(drive).json()
        assert body["validation_status"] == "not_validated" and [i["role"] for i in body["ideas"]] == ["defense", "feeding"]
        assert all(i["missing"] == "not_enough_scouting" and len(i["watch_more"]) == 3 for i in body["ideas"])
        assert "prob" not in str(body) and "odds" not in str(body)
