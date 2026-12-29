"""Results that refresh themselves while an event page is open (data/live_refresh.py). TBA is a stand-in; no network."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from api import create_app
from api.dependencies import get_database
from data.config import Settings
from data.live_refresh import FINISHED_TODAY, NEAR, PLAYING, LiveRefresher, refresh_interval, season_scope
from tests.test_event_analysis_api import _EVENT, _isolated_db_name, database  # noqa: F401

requires_db = pytest.mark.skipif(_isolated_db_name() is None, reason="needs an isolated stratai_* database copy")
START, END = date(2027, 3, 5), date(2027, 3, 7)


def at(month: int, day: int, hour: int = 15) -> datetime:
    return datetime(2027, month, day, hour, tzinfo=timezone.utc)


@pytest.mark.parametrize("now, finals, expected", [
    (at(3, 6), False, PLAYING), (at(3, 7), True, FINISHED_TODAY),
    (at(3, 8, 3), False, PLAYING),  # still Sunday evening in New Jersey
    (at(3, 3), False, NEAR), (at(3, 9), True, NEAR),
    (at(2, 20), False, None), (at(3, 20), True, None),
])
def test_how_old_results_may_get(now, finals, expected):
    assert refresh_interval(START, END, finals, now) == expected


def test_an_event_without_dates_is_never_refreshed():
    assert refresh_interval(None, None, False, at(3, 6)) is None


@pytest.fixture
def playing(database):  # noqa: F811
    """The test event, being played today, with no sync recorded."""
    today = datetime.now(timezone.utc).date()

    def clear() -> None:
        with database.cursor() as c:
            c.execute("DELETE FROM pipeline_runs WHERE scope_key = %s", (_EVENT,))
    clear()
    with database.cursor() as c:
        c.execute("UPDATE events SET start_date = %s, end_date = %s WHERE event_key = %s", (today, today, _EVENT))
    yield database
    clear()


def _attempt(db, status: str, minutes_ago: float) -> None:
    with db.cursor() as c:
        c.execute("INSERT INTO pipeline_runs (pipeline_name, source, scope_key, status, started_at) "
                  "VALUES ('event_sync', 'tba', %s, %s, now() - %s)", (_EVENT, status, timedelta(minutes=minutes_ago)))


def _refresher(monkeypatch, **kwargs) -> tuple[LiveRefresher, list[str]]:
    synced: list[str] = []
    refresher = LiveRefresher(Settings(live_results_refresh=True), **kwargs)
    monkeypatch.setattr(refresher, "_sync_event", synced.append)
    return refresher, synced


@requires_db
def test_viewing_a_running_event_syncs_it_and_not_again_until_it_is_due(playing, monkeypatch):
    refresher, synced = _refresher(monkeypatch, run=lambda work: work())
    assert refresher.event_viewed(_EVENT) and synced == [_EVENT]
    _attempt(playing, "succeeded", 1)
    assert not refresher.event_viewed(_EVENT)
    with playing.cursor() as c:
        c.execute("DELETE FROM pipeline_runs WHERE scope_key = %s", (_EVENT,))
    _attempt(playing, "succeeded", 3)
    assert refresher.event_viewed(_EVENT) and len(synced) == 2


@requires_db
def test_a_failed_attempt_also_waits_so_a_source_that_is_down_is_not_hammered(playing, monkeypatch):
    refresher, synced = _refresher(monkeypatch, run=lambda work: work())
    _attempt(playing, "failed", 1)
    assert not refresher.event_viewed(_EVENT) and synced == []


@requires_db
def test_many_viewers_start_one_sync_and_a_failure_frees_the_event(playing, monkeypatch):
    waiting: list = []
    refresher, _ = _refresher(monkeypatch, run=waiting.append)

    def fail(_event_key: str) -> None:
        raise httpx.ConnectError("venue Wi-Fi")
    monkeypatch.setattr(refresher, "_sync_event", fail)
    assert [refresher.event_viewed(_EVENT) for _ in range(5)] == [True, False, False, False, False]
    waiting.pop()()  # raises nothing
    assert refresher.event_viewed(_EVENT)


@requires_db
def test_an_event_that_is_long_over_or_unknown_is_left_alone(playing, monkeypatch):
    refresher, synced = _refresher(monkeypatch, run=lambda work: work())
    with playing.cursor() as c:
        c.execute("UPDATE events SET start_date = '2026-03-01', end_date = '2026-03-02' WHERE event_key = %s", (_EVENT,))
    assert not refresher.event_viewed(_EVENT) and not refresher.event_viewed("9984zzznosuch") and synced == []


@requires_db
def test_the_status_route_starts_it_and_still_answers_when_it_cannot(playing, monkeypatch):
    app = create_app(Settings(live_results_refresh=True, epa_source="statbotics"))
    app.dependency_overrides[get_database] = lambda: playing
    seen: list[str] = []
    monkeypatch.setattr(app.state.live_refresher, "_sync_event", seen.append)
    monkeypatch.setattr(app.state.live_refresher, "_run", lambda work: work())
    with TestClient(app) as client:
        assert client.get(f"/events/{_EVENT}/data-status").json()["in_progress"] is True
        assert seen == [_EVENT]
        monkeypatch.setattr(app.state.live_refresher, "_event_due", lambda _key: 1 / 0)
        assert client.get(f"/events/{_EVENT}/data-status").status_code == 200


def test_it_is_off_unless_asked_for():
    assert Settings().live_results_refresh is False
    assert create_app(Settings()).state.live_refresher is None


@requires_db
def test_the_new_seasons_events_appear_without_anyone_loading_them(database, monkeypatch):  # noqa: F811
    """Only official events of the season asked for, from the season's list, once a day."""
    year = (datetime.now(timezone.utc) + timedelta(days=45)).year
    base = {"name": "SYNTHETIC", "year": year, "start_date": f"{year}-03-05", "end_date": f"{year}-03-07",
            "city": "X", "state_prov": "NJ", "country": "USA"}
    keys = [f"{year}zzq1", f"{year}zzq2"]
    payload = [{**base, "key": keys[0], "event_code": "zzq1", "event_type": 1},
               {**base, "key": keys[1], "event_code": "zzq2", "event_type": 99}]  # 99: offseason
    monkeypatch.setattr("data.clients.tba.TBAClient._request", lambda self, method, path, **kw: payload)
    refresher = LiveRefresher(Settings(live_results_refresh=True), run=lambda work: work())
    scope = season_scope(year)

    def clean() -> None:
        with database.cursor() as c:
            c.execute("DELETE FROM pipeline_runs WHERE scope_key = %s", (scope,))
            c.execute("DELETE FROM source_watermarks WHERE scope_key = %s", (scope,))
            c.execute("DELETE FROM events WHERE event_key = ANY(%s)", (keys,))
            c.execute("DELETE FROM raw_source_payloads WHERE source_object_id = ANY(%s)", (keys,))
    clean()
    try:
        assert refresher.season_viewed(year)
        with database.cursor() as c:
            c.execute("SELECT event_key, name FROM events WHERE event_key = ANY(%s)", (keys,))
            assert c.fetchall() == [(keys[0], "SYNTHETIC")]
        assert not refresher.season_viewed(year)  # already done today
        assert not refresher.season_viewed(year - 1)  # a past season is never refetched
    finally:
        clean()
