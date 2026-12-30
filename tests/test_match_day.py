"""The scouting coverage list and the prediction scorecard (2026-12-29). Synthetic data only."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from ml.views import prediction_scorecard as cards
from tests import test_workspaces_api as accounts
from tests.test_workspaces_api import EVENT, SEASON, TEAMS, canonical, join, make_app, member  # noqa: F401 (canonical: fixture)
from workspaces.scouting_coverage import coverage

START = datetime(2027, 3, 1, tzinfo=timezone.utc)


def match(n: int, *teams: int) -> dict:
    return {"match_key": f"m{n}", "teams": dict(zip(teams, ["red"] * 3 + ["blue"] * 3))}


def seen(matches=0, defense=0, feeding=0):
    return {"matches": matches, "defense": defense, "feeding": feeding}


def test_coverage_names_partners_first_what_is_missing_and_where_to_watch():
    schedule = [match(1, 2, 7, 8, 4, 9, 10), match(2, 4, 5, 6, 1, 2, 3), match(3, 2, 7, 8, 4, 9, 10)]
    robots = coverage(1, schedule, {2: seen(1, 2, 1), 3: seen(2, 2, 2), 5: seen(3, 0, 2)})
    assert [r["team_number"] for r in robots] == [1, 2, 3, 4, 5, 6]
    by = {r["team_number"]: r for r in robots}
    assert (by[2]["short_of"], by[2]["watch"], by[2]["watch_in"], by[2]["with_us"]) == (["feeding"], True, ["m1"], True)
    assert (by[3]["short_of"], by[3]["watch"]) == ([], False)
    assert (by[5]["short_of"], by[5]["watch"]) == (["defense"], False)  # seen three times, never defending: not chased
    assert (by[4]["short_of"], by[4]["watch"], by[4]["with_us"], by[4]["watch_in"]) == (["defense", "feeding"], True, False, ["m1"])
    assert by[1]["watch"]  # our own robot needs ratings too


def test_coverage_looks_at_our_next_three_matches_and_each_robot_once():
    schedule = [match(n, 1, 2, 3, 10 * n, 10 * n + 1, 10 * n + 2) for n in range(1, 6)]
    robots = coverage(1, schedule, {})
    assert len(robots) == 3 + 9 and {r["our_match"] for r in robots} == {"m1", "m2", "m3"}
    assert coverage(99, schedule, {}) == []


def played(n: int, red: int, blue: int) -> cards.PlayedMatch:
    return cards.PlayedMatch(f"m{n}", 2027, "qualification", 1, n, START + timedelta(minutes=n), red, blue, (1, 2, 3), (4, 5, 6))


def test_the_scorecard_counts_only_matches_with_a_favorite_and_a_winner():
    said = {1: 0.8, 2: 0.3, 3: 0.6, 4: 0.5, 5: None, 6: 0.9, 7: None}
    found = cards.scorecard([played(1, 9, 1), played(2, 1, 9), played(3, 1, 9), played(4, 9, 1), played(5, 9, 1), played(6, 5, 5), played(7, 5, 5)],
                            lambda m: said[m.match_number])
    assert found["all"] == {"matches": 3, "right": 2, "expected_right": 2.1}
    assert found["strong"] == {"matches": 2, "right": 2, "expected_right": 1.5} and found["close"]["right"] == 0
    assert found["left_out"] == {"even": 1, "no_number": 2, "tied": 1} and not found["enough_to_judge"]
    assert [r["right"] for r in found["matches"]] == [True, True, False, None, None, None, None]


def test_swapping_the_alliances_changes_nothing_and_no_match_is_no_failure():
    games = [(0.8, 9, 1), (0.35, 9, 1), (0.6, 1, 9), (0.95, 9, 1)]
    a = cards.scorecard([played(i, r, b) for i, (_, r, b) in enumerate(games)], lambda m: games[m.match_number][0])
    b = cards.scorecard([played(i, b, r) for i, (_, r, b) in enumerate(games)], lambda m: 1 - games[m.match_number][0])
    assert all(a[k] == b[k] for k in ("all", "strong", "close", "left_out"))
    assert cards.scorecard([], lambda m: 0.5)["all"] == {"matches": 0, "right": 0, "expected_right": 0}


@accounts.pytestmark
@pytest.mark.usefixtures("canonical")
class TestApi:
    @pytest.fixture(autouse=True)
    def _setting(self, monkeypatch):
        yield from accounts._environment.__wrapped__(monkeypatch, None)

    def test_coverage_counts_our_reports_and_is_for_members_who_may_read_them(self):
        app = make_app()
        admin = member(app, "ada")
        scout, base = join(app, admin, "sky", "scout"), member(app, "bo")
        ours = admin.get("/auth/session").json()["workspace"]["team_number"]
        with accounts._db().cursor() as c:
            c.execute("INSERT INTO teams (team_number, name) VALUES (%s, 'Ours') ON CONFLICT DO NOTHING", (ours,))
            c.execute("UPDATE match_teams SET team_number = %s WHERE match_key = %s AND team_number = %s", (ours, f"{EVENT}_qm3", TEAMS[0]))
        try:
            for key in (f"{EVENT}_qm1", f"{EVENT}_qm2"):
                sent = scout.post("/workspace/scouting/reports", json={"match_key": key, "team_number": TEAMS[1], "defense_rating": 0})
                assert sent.status_code == 201, sent.text

            def ask(who, event=EVENT):
                return who.get("/workspace/scouting/coverage", params={"event_key": event})
            robots = {r["team_number"]: r for r in ask(admin).json()["robots"]}
            assert set(robots) == {ours, *TEAMS[1:]}
            assert robots[TEAMS[1]]["short_of"] == ["feeding"] and robots[TEAMS[1]]["defense_ratings"] == 2  # a 0 is a rating
            assert robots[TEAMS[1]]["watch_in"] == [f"{EVENT}_qm1", f"{EVENT}_qm2"] and robots[ours]["matches_watched"] == 0
            assert [ask(w).status_code for w in (scout, base, accounts.browser(app))] == [403, 403, 401]
            assert ask(admin, "2099nope").status_code == 404
            with accounts._db().cursor() as c:  # once played, a match is no longer one of our next ones
                c.execute("UPDATE matches SET score_red = 1, score_blue = 0 WHERE match_key = %s", (f"{EVENT}_qm3",))
            assert ask(admin).json()["robots"] == []
        finally:
            with accounts._db().cursor() as c:
                c.execute("UPDATE matches SET score_red = NULL, score_blue = NULL WHERE event_key = %s", (EVENT,))
                c.execute("UPDATE match_teams SET team_number = %s WHERE match_key = %s AND team_number = %s", (TEAMS[0], f"{EVENT}_qm3", ours))

    def test_the_scorecard_needs_match_predictions_and_the_served_rating(self):
        app = make_app()
        admin, base = member(app, "ada"), member(app, "bo")

        def ask(who):
            return who.get("/workspace/prediction-scorecard", params={"event_key": EVENT})
        assert ask(base).status_code == 403 and ask(accounts.browser(app)).status_code == 401
        refused = ask(admin)
        assert refused.status_code == 404 and refused.json()["error"]["code"] == "model_not_loaded"
        assert SEASON  # the sentinel season has no pinned rating here; the served numbers are checked on real matches

    def test_the_official_standings_are_the_stored_ones(self):
        from data.landing.raw_writer import RawPayloadRecord, RawPayloadWriter
        from data.rankings import OBJECT_TYPE_EVENT_RANKING
        app = make_app()
        base = member(app, "bo")

        def ask(who, event=EVENT):
            return who.get("/workspace/event-standings", params={"event_key": event})
        assert ask(base).json() == {"event_key": EVENT, "stored_at": None, "teams": []}  # none yet: empty, never guessed
        payload = {"rankings": [
            {"rank": 2, "team_key": f"frc{TEAMS[0]}", "record": {"wins": 1, "losses": 2, "ties": 0}, "matches_played": 3, "sort_orders": [1.5, 9]},
            {"rank": 1, "team_key": f"frc{TEAMS[1]}", "record": None, "matches_played": 3, "sort_orders": [3.25, 9]}],
            "sort_order_info": [{"name": "Ranking Score", "precision": 2}]}
        database = accounts._db()
        try:
            RawPayloadWriter(database).write(RawPayloadRecord("tba", OBJECT_TYPE_EVENT_RANKING, EVENT, payload))
            first, second = ask(base).json()["teams"]
            assert (first["team_number"], first["rank"], first["wins"], first["ranking_score"]) == (TEAMS[1], 1, None, 3.25)
            assert (second["wins"], second["losses"], second["ties"], second["matches_played"]) == (1, 2, 0, 3)
        finally:
            with database.cursor() as c:
                c.execute("DELETE FROM raw_source_payloads WHERE source_object_type = %s AND source_object_id = %s", (OBJECT_TYPE_EVENT_RANKING, EVENT))
        assert ask(accounts.browser(app)).status_code == 401 and ask(base, "2099nope").status_code == 404

    def test_a_saved_plan_is_the_newest_valid_one_and_only_for_those_who_plan_or_drive(self):
        from ml.strategy.coach_inputs import COACH_SOURCE, CoachInputError, submit_coach_strategy
        app = make_app()
        admin = member(app, "ada")
        drive, scout, base = join(app, admin, "dee", "drive"), join(app, admin, "sky", "scout"), member(app, "bo")
        key, database = f"{EVENT}_qm1", accounts._db()
        with database.cursor() as c:
            c.execute("SELECT team_number FROM match_teams WHERE match_key = %s AND alliance_color = 'red' ORDER BY 1", (key,))
            red = [r[0] for r in c.fetchall()]

        def plan(author, teams, **first):
            robots = [{"team_number": t} for t in teams]
            robots[0].update(first)
            return {"event_key": EVENT, "match_key": key, "author": author, "strategy": {"robots": robots}}

        def ask(who, match_key=key):
            return who.get("/workspace/saved-plans", params={"match_key": match_key})
        try:
            assert ask(drive).json() == {"match_key": key, "plans": []}
            submit_coach_strategy(database, plan("old", red))
            submit_coach_strategy(database, plan("new", red, components=["auto"]))
            submit_coach_strategy(database, plan("other robots", [991, 992, 993]))
            with pytest.raises(CoachInputError):
                submit_coach_strategy(database, plan("broken", red, role="defense"))
            for who in (drive, admin):
                (saved,) = ask(who).json()["plans"]
                assert (saved["side"], saved["author"], saved["strategy"]["robots"][0]["components"]) == ("red", "new", ["auto"])
            assert [ask(w).status_code for w in (scout, base, accounts.browser(app))] == [403, 403, 401]
            assert ask(admin, "2099nope_qm1").status_code == 404
        finally:
            with database.cursor() as c:
                c.execute("DELETE FROM raw_source_payloads WHERE source = %s AND payload_json->>'match_key' = %s", (COACH_SOURCE, key))
