"""The scores-only rating served by the API: win chances, forecast, report and event ranking, with no EPA anywhere.

Real Postgres sentinel rows in made-up seasons 2097 and 2098, only on an isolated stratai_* database copy, with the
committed model file. Synthetic data: no result here is evidence about any real team.
"""

from __future__ import annotations

import os
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient

from api import create_app
from api.dependencies import get_database
from data.config import Settings
from database.connection import Database, DatabaseConfig
from ml.registry import model_file_sha256
from tests.test_hosted_models import REGISTRY, render_env
from tests.test_live_epa import _isolated_db_name

pytestmark = pytest.mark.skipif(_isolated_db_name() is None, reason="needs an isolated stratai_* database copy")

LAST, EVENT = "2097zzzlast", "2098zzzevent"
TEAMS = list(range(998801, 998813))  # team 9988NN: NN is its strength
ROOKIE = 998850
T0 = datetime(2026, 3, 1, 14, tzinfo=timezone.utc)  # in the past: as_of may not be in the future
SCORED = 30  # of the event's 40 qualification matches


def _cleanup(db: Database) -> None:
    with db.cursor() as c:
        c.execute("DELETE FROM match_teams WHERE match_key LIKE '209_zzz%%'")
        c.execute("DELETE FROM matches WHERE event_key = ANY(%s)", ([LAST, EVENT],))
        c.execute("DELETE FROM teams WHERE team_number = ANY(%s)", ([*TEAMS, ROOKIE],))
        c.execute("DELETE FROM events WHERE event_key = ANY(%s)", ([LAST, EVENT],))


def _match(c, event, number, when, red, blue, scores, level="qualification") -> None:
    key = f"{event}_{'qm' if level == 'qualification' else 'sf'}{number}"
    c.execute("INSERT INTO matches (match_key, event_key, season, competition_level, match_number, scheduled_time, "
              "score_red, score_blue) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
              (key, event, int(event[:4]), level, number, when, *scores))
    for color, teams in (("red", red), ("blue", blue)):
        for team in teams:
            c.execute("INSERT INTO match_teams (match_key, team_number, alliance_color) VALUES (%s, %s, %s)",
                      (key, team, color))


def _points(alliance) -> int:
    return 200 + 30 * sum(t - 998800 for t in alliance)


@pytest.fixture
def database() -> Generator[Database, None, None]:
    db = Database(DatabaseConfig(Settings().database_url))
    _cleanup(db)
    rng = random.Random(3)
    with db.cursor() as c:
        for key, day in ((LAST, datetime(2025, 3, 2)), (EVENT, datetime(2026, 3, 2))):
            c.execute("INSERT INTO events (event_key, season, name, end_date) VALUES (%s, %s, 'Synthetic', %s)",
                      (key, int(key[:4]), day.date()))
        for team in (*TEAMS, ROOKIE):
            c.execute("INSERT INTO teams (team_number, name) VALUES (%s, 'Synthetic')", (team,))
        for i in range(1, 31):
            six = rng.sample(TEAMS, 6)
            _match(c, LAST, i, T0 - timedelta(days=365) + timedelta(minutes=8 * i), six[:3], six[3:],
                   (_points(six[:3]), _points(six[3:])))
        for i in range(1, 41):
            six = rng.sample(TEAMS, 6)
            scores = (_points(six[:3]), _points(six[3:])) if i <= SCORED else (None, None)
            _match(c, EVENT, i, T0 + timedelta(minutes=8 * i), six[:3], six[3:], scores)
        _match(c, EVENT, 41, T0 + timedelta(minutes=8 * 41), [ROOKIE, *TEAMS[:2]], TEAMS[3:6], (None, None))
        _match(c, EVENT, 1, T0 + timedelta(days=1), TEAMS[9:], TEAMS[:3], (None, None), level="playoff")
    try:
        yield db
    finally:
        _cleanup(db)


@pytest.fixture(params=["pinned", "v3"])  # version 3 is committed but not pinned (Sven decides)
def client(database, monkeypatch, request) -> Generator[TestClient, None, None]:
    for key, value in render_env().items():
        if key.startswith("ML_"):
            monkeypatch.setenv(key, value)
    if request.param != "pinned":
        monkeypatch.setenv("ML_SCORE_RATING_MODEL_VERSION_TAG", request.param)
        monkeypatch.setenv("ML_SCORE_RATING_MODEL_SHA256", model_file_sha256(REGISTRY, "score_rating", request.param))
    monkeypatch.setenv("ML_REGISTRY_DIR", str(REGISTRY))
    monkeypatch.setenv("EPA_SOURCE", "statbotics")
    app = create_app(Settings())
    app.dependency_overrides[get_database] = lambda: database
    with TestClient(app) as c:
        yield c


def _analysis(client, moment: datetime) -> dict:
    response = client.get(f"/events/{EVENT}/analysis", params={"as_of": moment.isoformat()})
    assert response.status_code == 200, response.text
    return response.json()


def _custom(client, red, blue, moment) -> dict:
    response = client.post("/predictions/win-probability", params={"as_of": moment.isoformat()},
                           json={"event_key": EVENT, "red_team_numbers": red, "blue_team_numbers": blue})
    assert response.status_code == 200, response.text
    return response.json()


AFTER = T0 + timedelta(minutes=8 * SCORED + 1)


def test_win_chance_without_any_epa_is_served_and_never_called_validated(client):
    body = _custom(client, TEAMS[9:], TEAMS[:3], AFTER)
    value = body["win_probability"]
    assert body["model_type"] == "score_rating" and value["unvalidated_value"] >= 0.9
    assert value["validated_value"] is None and body["red_win_probability"] is None
    assert body["validation_status"] == "not_validated" and body["not_validated_reason"] == "not_validated_for_2027"
    assert body["calibration_status"] == value["calibration_status"] == "retrospective_2026_only"
    assert value["validation"]["reasons"] == ["not_validated_for_2027"]
    swapped = _custom(client, TEAMS[:3], TEAMS[9:], AFTER)["win_probability"]["unvalidated_value"]
    assert swapped == pytest.approx(1 - value["unvalidated_value"])


def test_the_first_match_uses_last_season_and_says_so(client):
    body = _custom(client, TEAMS[9:], TEAMS[:3], T0)
    assert body["win_probability"]["unvalidated_value"] > 0.5
    assert "few_matches_this_season" in body["win_probability"]["validation"]["reasons"]


def test_teams_nobody_has_seen_get_a_refusal_not_a_coin_flip(client, database):
    with database.cursor() as c:  # a brand-new season with no history: every match unplayed
        c.execute("UPDATE matches SET score_red = NULL, score_blue = NULL WHERE event_key = ANY(%s)", ([LAST, EVENT],))
    response = client.get(f"/predictions/matches/{EVENT}_qm1/win-probability")
    assert response.status_code == 422 and response.json()["error"]["code"] == "insufficient_features"
    ordering = _analysis(client, T0)
    assert all(t["score"] is None for t in ordering["ordering"]["teams"])
    assert ordering["captain_candidates"]["team_numbers"] == []


def test_the_event_ranking_uses_the_rating_at_every_moment(client):
    for moment in (T0, AFTER):  # no switch to another model part-way through the event
        body = _analysis(client, moment)
        ordering = body["ordering"]
        assert ordering["model"] == "score_rating" and ordering["validation_status"] == "not_validated"
        assert ordering["evidence"].startswith("Not tested on the 2027 game.")
        assert ordering["teams"][-1]["team_number"] == ROOKIE and ordering["teams"][-1]["score"] is None
        assert ROOKIE not in body["captain_candidates"]["team_numbers"]
        assert body["captain_candidates"]["validation_status"] == "not_validated"
        assert body["ranking_model_sha256"] == os.environ["ML_SCORE_RATING_MODEL_SHA256"]
    assert "Low confidence: 13 of 13" in _analysis(client, T0)["ordering"]["evidence"]
    order = [t["team_number"] for t in _analysis(client, AFTER)["ordering"]["teams"]][:-1]
    assert set(order[:3]) == set(TEAMS[-3:]) and sum(abs(order.index(t) - (11 - i)) for i, t in enumerate(TEAMS)) <= 8


def test_the_older_ranking_route_agrees(client):
    body = client.get(f"/predictions/events/{EVENT}/ranking").json()
    assert body["model_type"] == "score_rating" and body["validation_status"] == "not_validated"
    assert body["rankings"][-1]["team_number"] == ROOKIE


def test_the_forecast_keeps_played_matches_frozen_and_updates_the_rest(client, database):
    before = client.get(f"/events/{EVENT}/qualification-forecast", params={"as_of": AFTER.isoformat()}).json()
    assert before["low_confidence"] is True  # the rookie has not played
    assert {m["not_validated_reason"] for m in before["matches"]} == {"not_validated_for_2027"}
    assert {t["record_not_validated_reason"] for t in before["teams"]} == {"not_validated_for_2027"}
    with database.cursor() as c:  # the next result comes in: a landslide against the stronger side
        c.execute("UPDATE matches SET score_red = 5000, score_blue = 0, last_updated = clock_timestamp() "
                  "WHERE match_key = %s", (f"{EVENT}_qm{SCORED + 1}",))
    after = client.get(f"/events/{EVENT}/qualification-forecast",
                       params={"as_of": (AFTER + timedelta(minutes=8)).isoformat()}).json()
    p = [[m["win_probability"]["unvalidated_value"] for m in f["matches"]] for f in (before, after)]
    assert p[0][:SCORED] == p[1][:SCORED] and p[0][SCORED + 1:] != p[1][SCORED + 1:]


def test_the_report_and_briefing_carry_it(client):
    report = client.get(f"/matches/{EVENT}_sf1/pre-match-report", params={"as_of": AFTER.isoformat()})
    assert report.status_code == 200, report.text
    value = report.json()["win_probability"]["value"]
    assert value["model"]["model_type"] == "score_rating" and value["unvalidated_value"] >= 0.9
    briefing = client.get(f"/matches/{EVENT}_sf1/briefing", params={"as_of": AFTER.isoformat()})
    text = next(f["statement"] for f in briefing.json()["facts"] if f["id"] == "forecast.win_probability")
    assert "scores-only rating" in text and "no number is reported" in text


def test_a_pinned_rating_that_fails_its_check_is_never_replaced_by_the_other_model(database, monkeypatch):
    for key, value in render_env().items():
        if key.startswith("ML_"):
            monkeypatch.setenv(key, value)
    monkeypatch.setenv("ML_REGISTRY_DIR", str(REGISTRY))
    monkeypatch.setenv("ML_SCORE_RATING_MODEL_SHA256", "0" * 64)
    monkeypatch.setenv("EPA_SOURCE", "statbotics")
    app = create_app(Settings())
    app.dependency_overrides[get_database] = lambda: database
    with TestClient(app) as c:
        for path in (f"/events/{EVENT}/analysis", f"/events/{EVENT}/qualification-forecast",
                     f"/predictions/matches/{EVENT}_qm1/win-probability"):
            response = c.get(path)
            assert response.status_code == 404 and response.json()["error"]["code"] == "model_not_loaded", path


def test_unpinned_keeps_the_previous_models(monkeypatch):
    for key, value in render_env().items():
        if key.startswith("ML_") and "SCORE_RATING" not in key:
            monkeypatch.setenv(key, value)
    monkeypatch.setenv("ML_REGISTRY_DIR", str(Path(REGISTRY)))
    monkeypatch.delenv("ML_SCORE_RATING_MODEL_VERSION_TAG", raising=False)
    state = create_app(Settings()).state
    assert state.score_rating_model is None
    assert state.win_prob_model.manifest.model_type == "win_prob_xgb_calibrated"
