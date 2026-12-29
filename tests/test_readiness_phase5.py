"""Regression tests for the 2027-readiness Phase 5 fixes (2026-12-28), one per fixed problem.

Each names what was wrong. Database-backed tests use sentinel rows on an isolated stratai_test copy.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from api import create_app
from api.dependencies import get_database
from api.session import CSRF_HEADER
from data.config import Settings
from data.metrics.history import _matches_due, get_team_match_history
from data.metrics.scoutradioz import ScoutRadiozRatingMapping, _rescale_rating
from ml.views.discovery import event_data_status, event_matches, team_season_results
from tests.phase7_support import assert_declared_error
from tests.test_event_analysis_api import _EVENT, _Q, _TEAMS, _isolated_db_name, database  # noqa: F401
from workspaces.permissions import BASE, DRIVE, SCOUT, STRATEGY, effective_permissions

requires_db = pytest.mark.skipif(_isolated_db_name() is None, reason="needs an isolated stratai_* database copy")
AFTER = _Q[3] + timedelta(hours=1)
QM = [f"{_EVENT}_qm{i}" for i in range(1, 5)]


# --- reliability: a match still ahead is not a missed match ------------------------------------------------------------


def test_matches_still_ahead_are_not_due():
    t = [datetime(2027, 3, 1, hour, tzinfo=timezone.utc) for hour in range(9, 15)]
    assert _matches_due([(t[0], True), (t[1], True), (t[2], True), (t[3], False), (t[4], False)], t[2]) == 3
    assert _matches_due([(t[0], True), (t[1], False), (t[2], True)], t[2]) == 3  # passed over: due, and missed
    assert _matches_due([(t[0], False)], None) == 0  # nothing played yet
    assert _matches_due([(None, False), (None, True)], t[2]) == 1  # untimed: due only once it has a result


@requires_db
def test_stored_reliability_mid_event_counts_only_matches_due(database):  # noqa: F811
    """3 of 4 matches played, the 4th still ahead: this read 75, so every team looked unreliable during an event."""
    from data.metrics.compute import compute_team_metrics

    history = get_team_match_history(database, _TEAMS[0], _EVENT)
    assert (history.matches_scheduled, history.matches_used, history.matches_due) == (4, 3, 3)
    scoring = compute_team_metrics(database, _TEAMS[0], _EVENT).scoring
    assert scoring.reliability_score == 100.0 and scoring.matches_scheduled == 4


@requires_db
def test_a_match_the_event_passed_over_still_lowers_reliability(database):  # noqa: F811
    from data.metrics.compute import compute_team_metrics
    from data.metrics.quality import check_team_metrics

    with database.cursor() as c:
        c.execute("UPDATE matches SET score_red = NULL, score_blue = NULL WHERE match_key = %s", (QM[1],))
    metrics = compute_team_metrics(database, _TEAMS[0], _EVENT)
    assert metrics.scoring.reliability_score == pytest.approx(100 * 2 / 3)
    fields = [issue.field for issue in check_team_metrics(metrics, matches_due=3)]
    assert "reliability_score" not in fields  # it agrees with its own counts


# --- a scout rating the form cannot produce ----------------------------------------------------------------------------


@pytest.mark.parametrize("raw", ["0", "11", "-3", "100"])
def test_a_rating_outside_the_forms_scale_is_refused_not_rounded(raw):
    """An 11 on a 1-10 form was stored as a real 5 out of 5."""
    mapping = ScoutRadiozRatingMapping(column="qDefenseQuality", source_min=1, source_max=10, target_min=1)
    with pytest.raises(ValueError, match="outside the form's 1-10 scale"):
        _rescale_rating(raw, mapping)
    assert _rescale_rating("1", mapping) == 1 and _rescale_rating("10", mapping) == 5


# --- disqualified and surrogate teams ------------------------------------------------------------------------------------


@pytest.fixture
def raw_match(database):  # noqa: F811
    """Store a raw TBA record for the event's first match, and remove it afterwards."""
    def store(match_key: str, red: dict, blue: dict) -> None:
        with database.cursor() as c:
            c.execute("INSERT INTO raw_source_payloads (source, source_object_type, source_object_id, event_key, "
                      "payload_json, payload_checksum) VALUES ('tba', 'match', %s, %s, %s, %s)",
                      (match_key, _EVENT, Jsonb({"alliances": {"red": red, "blue": blue}}), f"p5-{match_key}"))
    yield store
    with database.cursor() as c:
        c.execute("DELETE FROM raw_source_payloads WHERE event_key = %s AND source_object_type = 'match'", (_EVENT,))


@requires_db
def test_disqualified_and_surrogate_teams_are_served_with_the_match(database, raw_match):  # noqa: F811
    """A disqualified team's match was counted as its win or loss: nothing said the result was not its own."""
    keys = [f"frc{t}" for t in _TEAMS]
    raw_match(QM[0], {"dq_team_keys": [keys[1], "frc9999999"], "surrogate_team_keys": []},
              {"dq_team_keys": [], "surrogate_team_keys": [keys[4]]})
    raw_match(QM[1], {"dq_team_keys": None}, {"dq_team_keys": "frc1"})  # malformed: none, never an error
    first, second, *_ = event_matches(database, _EVENT, AFTER)
    assert first.disqualified_team_numbers == [_TEAMS[1]]  # and never a team that is not in the match
    assert first.surrogate_team_numbers == [_TEAMS[4]]
    assert second.disqualified_team_numbers == [] and second.surrogate_team_numbers == []


@requires_db
def test_a_disqualification_is_withheld_with_its_result(database, raw_match):  # noqa: F811
    raw_match(QM[0], {"dq_team_keys": [f"frc{_TEAMS[0]}"], "surrogate_team_keys": [f"frc{_TEAMS[1]}"]}, {})
    before = event_matches(database, _EVENT, _Q[0])[0]
    assert before.result is None and before.disqualified_team_numbers == []
    assert before.surrogate_team_numbers == [_TEAMS[1]]  # the published schedule already says so


@requires_db
@pytest.mark.parametrize("moment", [AFTER, _Q[0]])
def test_a_teams_season_results_agree_with_the_events_own_matches(database, raw_match, moment):  # noqa: F811
    """The team page shows both, so they may never disagree: won, lost, tied, disqualified and the average score."""
    raw_match(QM[0], {"dq_team_keys": [f"frc{_TEAMS[1]}"]}, {})
    served = [m for m in event_matches(database, _EVENT, moment) if m.result is not None]
    assert bool(served) == (moment == AFTER)
    disqualified = 0
    for team in _TEAMS:
        mine = [m for m in served if team in m.red_team_numbers + m.blue_team_numbers]
        found = team_season_results(database, team, int(_EVENT[:4]), moment).get(_EVENT)
        assert (found is None) == (not mine)
        if found is None:
            continue
        colour = {m.match_key: "red" if team in m.red_team_numbers else "blue" for m in mine}
        counted = [m for m in mine if team not in m.disqualified_team_numbers]
        assert found.played == len(mine) and found.disqualified == len(mine) - len(counted)
        assert found.wins == sum(m.result.winning_alliance == colour[m.match_key] for m in counted)
        assert found.ties == sum(m.result.winning_alliance == "tie" for m in counted)
        assert found.no_winner == sum(m.result.winning_alliance is None for m in counted)
        assert found.wins + found.ties + found.losses + found.no_winner + found.disqualified == found.played
        assert found.average_score == pytest.approx(
            sum(getattr(m.result, f"score_{colour[m.match_key]}") for m in mine) / len(mine))
        disqualified += found.disqualified
    assert disqualified == (1 if served else 0)


# --- how old the data is --------------------------------------------------------------------------------------------------


@pytest.fixture
def sync_runs(database):  # noqa: F811
    def add(name: str, status: str, finished: datetime) -> None:
        with database.cursor() as c:
            c.execute("INSERT INTO pipeline_runs (pipeline_name, source, scope_key, status, finished_at) "
                      "VALUES (%s, 'tba', %s, %s, %s)", (name, _EVENT, status, finished))
    yield add
    with database.cursor() as c:
        c.execute("DELETE FROM pipeline_runs WHERE scope_key = %s", (_EVENT,))


@requires_db
def test_data_status_is_the_last_successful_sync_not_a_failed_one(database, sync_runs):  # noqa: F811
    """Nothing on the site showed how old the data was."""
    assert event_data_status(database, _EVENT, AFTER).last_checked_at is None
    good = datetime(2026, 3, 1, 15, tzinfo=timezone.utc)
    sync_runs("event_sync", "succeeded", good)
    sync_runs("event_sync", "failed", good + timedelta(hours=1))
    sync_runs("metrics_compute", "succeeded", good + timedelta(hours=2))  # a recompute reads nothing new
    status = event_data_status(database, _EVENT, AFTER)
    assert status.last_checked_at == good and status.last_changed_at is not None


@requires_db
def test_data_status_knows_whether_the_event_is_being_played(database):  # noqa: F811
    with database.cursor() as c:
        c.execute("UPDATE events SET start_date = '2026-02-28', end_date = '2026-03-02' WHERE event_key = %s", (_EVENT,))
    at = lambda day, hour: datetime(2026, 3, day, hour, tzinfo=timezone.utc)  # noqa: E731
    assert event_data_status(database, _EVENT, at(1, 12)).in_progress
    assert event_data_status(database, _EVENT, at(3, 4)).in_progress  # still the evening of 2 March in the US
    assert not event_data_status(database, _EVENT, at(4, 12)).in_progress


@requires_db
def test_the_data_status_route(database):  # noqa: F811
    app = create_app(Settings(epa_source="statbotics"))
    app.dependency_overrides[get_database] = lambda: database
    path = "/events/{event_key}/data-status"
    with TestClient(app) as client:
        body = client.get(path.format(event_key=_EVENT)).json()
        assert body["event_key"] == _EVENT and body["last_changed_at"]
        missing = client.get(path.format(event_key="9984zzznosuch"))
        assert_declared_error(app.openapi(), missing, "GET", path, code="event_not_found")


# --- coach saves by a signed-in member -----------------------------------------------------------------------------------


class _Member:
    def __init__(self, role: str) -> None:
        self.name, self.email, self.role = f"{role} person", f"{role}@example.org", role

    def can(self, permission: str) -> bool:
        return permission in effective_permissions(self.role)


@pytest.fixture
def signed_in(database, monkeypatch):  # noqa: F811
    """The production settings (members only, writes authorized by the account, no write token), as one role."""
    app = create_app(Settings(epa_source="statbotics", access_policy="members", human_inputs_write_auth="session",
                              human_inputs_write_token=None))
    app.dependency_overrides[get_database] = lambda: database
    who: dict = {"member": None}
    monkeypatch.setattr("api.session.resolve_session", lambda *_: who["member"])

    def post(role: str | None, path: str, body: dict, csrf: bool = True):
        who["member"] = _Member(role) if role else None
        return client.post(path, json=body, headers={CSRF_HEADER: "1"} if csrf else {})
    with TestClient(app) as client:
        post.app = app
        yield post
    with database.cursor() as c:
        c.execute("DELETE FROM raw_source_payloads WHERE source = 'coach_input' "
                  "AND payload_json->>'event_key' = %s", (_EVENT,))


def _coach_bodies(name: str) -> list[tuple[str, dict, str]]:
    robots = [{"team_number": t, "role": "scoring", "components": ["auto", "teleop", "endgame"]} for t in _TEAMS[:3]]
    return [("/strategy/coach-strategies",
             {"event_key": _EVENT, "match_key": QM[3], "author": name, "strategy": {"robots": robots}}, "author"),
            ("/strategy/coach-observations",
             {"event_key": _EVENT, "team_number": _TEAMS[0], "kind": "robot_unavailable", "observer": name,
              "observed_at": "2026-03-01T12:00:00+00:00"}, "observer")]


@requires_db
@pytest.mark.parametrize("role", ["admin", STRATEGY])
def test_the_strategy_team_can_save_and_the_account_name_is_recorded(signed_in, role):
    """Both saves always answered 403 writes_disabled in production: they needed a token the deployment never sets."""
    for path, body, field in _coach_bodies("Someone Else"):
        response = signed_in(role, path, body)
        assert response.status_code == 201, response.text
        stored = response.json()
        assert (stored.get("observation") or stored)[field] == f"{role} person"  # never the name sent


@requires_db
@pytest.mark.parametrize("role, csrf, status, code", [
    (None, True, 401, "not_authenticated"), (BASE, True, 403, "permission_denied"),
    (SCOUT, True, 403, "permission_denied"), (DRIVE, True, 403, "permission_denied"),
    (STRATEGY, False, 403, "csrf_check_failed")])
def test_nobody_else_can_save_and_nothing_is_stored(signed_in, database, role, csrf, status, code):  # noqa: F811
    for path, body, _ in _coach_bodies("x"):
        response = signed_in(role, path, body, csrf)
        assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    with database.cursor() as c:
        c.execute("SELECT count(*) FROM raw_source_payloads WHERE source = 'coach_input' "
                  "AND payload_json->>'event_key' = %s", (_EVENT,))
        assert c.fetchone()[0] == 0


@requires_db
def test_the_session_says_whether_the_account_authorizes_writes(signed_in, database):  # noqa: F811
    with TestClient(signed_in.app) as client:
        assert client.get("/auth/session").json()["account_writes"] is True
    token_app = create_app(Settings(epa_source="statbotics", human_inputs_write_token="t"))
    token_app.dependency_overrides[get_database] = lambda: database
    with TestClient(token_app) as client:
        assert client.get("/auth/session").json()["account_writes"] is False
