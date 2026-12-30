"""The credited match-video section: the file is checked and kept, and no rating or prediction reads it."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import create_app
from data.config import Settings
from data import match_video
from data.match_video import MatchVideoError, import_season_file, parse_season_file
from database.connection import Database, DatabaseConfig
from tests import test_workspaces_api as accounts
from tests.test_live_epa import _isolated_db_name

requires_db = pytest.mark.skipif(_isolated_db_name() is None, reason="needs an isolated stratai_* database copy")
EVENT = "9983zzzvid"
ENTRY = {"n": 10, "det": 0.8, "id_flag": 2, "def_s": 12.0, "defd_s": 4.0, "z_own": 0.5, "z_mid": 0.2, "z_bump": 0.1,
         "z_opp": 0.2, "dist_m": 150.0, "spd_p95": 2.5}


def _file(**changes) -> dict:
    entry = {**ENTRY, **changes}
    return copy.deepcopy({"generated_at": "2026-12-29T00:41:59+00:00", "teams": {
        "998301": {"season": entry, "events": {EVENT: entry}},
        "998302": {"season": ENTRY, "events": {EVENT: {**ENTRY, "def_s": 0.0, "dist_m": None}}}}})


def test_a_file_is_read_with_the_bumps_counted_as_the_middle():
    season, measured_at, rows = parse_season_file(_file())
    assert season == 9983 and measured_at.year == 2026 and len(rows) == 4
    assert rows[1][:2] == (EVENT, 998301)
    assert rows[1][2:] == (10, 0.8, 2, 12.0, 4.0, 0.5, pytest.approx(0.3), 0.2, 150.0, 2.5)


@pytest.mark.parametrize("bad", [
    {"def_s": -1}, {"def_s": "12"}, {"det": None}, {"det": 1.2}, {"z_opp": 0.9}, {"id_flag": 11}, {"n": None},
    {"spd_p95": float("nan")}])
def test_a_file_with_an_impossible_number_is_refused(bad):
    with pytest.raises(MatchVideoError):
        parse_season_file(_file(**bad))


def test_another_kind_of_file_is_refused():
    two_seasons = _file()
    two_seasons["teams"]["998302"]["events"]["9984zzzvid"] = ENTRY
    for payload in ({}, [], {"teams": {"x": {}}, "generated_at": "2026-12-29T00:00:00+00:00"}, two_seasons):
        with pytest.raises(MatchVideoError):
            parse_season_file(payload)


def test_a_file_whose_match_list_is_wrong_is_refused():
    for wrong in ("x", [1]):
        with pytest.raises(MatchVideoError):
            parse_season_file({**_file(), "match_ids": wrong})


def test_a_download_that_fails_or_is_not_json_is_one_kind_of_error(monkeypatch):
    class Answer:
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def read(self, _): return b"<html>busy</html>"

    monkeypatch.setattr(match_video.urllib.request, "urlopen", lambda *a, **k: Answer())
    with pytest.raises(MatchVideoError):
        match_video.download_season_file()

    def refused(*a, **k):
        raise OSError("no answer")

    monkeypatch.setattr(match_video.urllib.request, "urlopen", refused)
    with pytest.raises(MatchVideoError):
        match_video.download_season_file()


def test_no_rating_prediction_or_strategy_code_reads_it():
    """Defense and feeding come from scouting alone (CLAUDE.md). Only the importer and the credited section may."""
    root = Path(__file__).resolve().parent.parent
    allowed = {"api/app.py", "api/routes/match_video.py", "data/match_video.py", "scripts/import_match_video.py"}
    readers = {str(path.relative_to(root)) for folder in ("api", "briefing", "data", "ml", "scripts", "workspaces")
               for path in (root / folder).rglob("*.py")
               if "match_video" in path.read_text(encoding="utf-8")}
    assert readers == allowed


@requires_db
def test_import_keeps_the_file_replaces_the_rows_and_serves_them():
    database = Database(DatabaseConfig(Settings().database_url))

    def clean() -> None:
        with database.cursor() as c:
            c.execute("DELETE FROM match_video_stats WHERE season = 9983")
            c.execute("DELETE FROM raw_source_payloads WHERE source = 'frcscout' AND source_object_id = '9983'")
            c.execute("DELETE FROM events WHERE event_key IN (%s, '9983zzznone')", (EVENT,))

    clean()
    try:
        with database.cursor() as c:
            for key in (EVENT, "9983zzznone"):
                c.execute("INSERT INTO events (event_key, season, name) VALUES (%s, 9983, 'SYNTHETIC')", (key,))
        assert import_season_file(database, _file()) == (9983, 4)
        import_season_file(database, _file())  # the same file again changes nothing
        import_season_file(database, _file(def_s=20.0))
        with database.cursor() as c:
            c.execute("SELECT count(*), count(DISTINCT raw_payload_id) FROM match_video_stats WHERE season = 9983")
            assert c.fetchone() == (4, 1)
            c.execute("SELECT count(*) FROM raw_source_payloads WHERE source = 'frcscout' AND source_object_id = '9983'")
            assert c.fetchone() == (2,)
        with TestClient(create_app(Settings(epa_source="statbotics", access_policy="open"))) as client:
            got = client.get(f"/teams/998301/events/{EVENT}/match-video").json()
            assert got["at_event"]["defending_seconds"] == 20.0 and got["season"]["matches"] == 10
            assert got["event_averages"] == {"teams": 2, "defending_seconds": 10.0, "defended_seconds": 4.0,
                                             "distance_m": 150.0, "top_speed_m_s": 2.5}
            assert [(p["team_number"], p["defending_seconds"], p["distance_m"]) for p in got["peers"]] == [
                (998301, 20.0, 150.0), (998302, 0.0, None)]
            assert [(z["event_key"], z["event_name"], z["middle_share"]) for z in got["zones"]] == [
                (EVENT, "SYNTHETIC", pytest.approx(0.3)), (None, None, pytest.approx(0.3))]
            elsewhere = client.get("/teams/998301/events/9983zzznone/match-video").json()
            assert elsewhere["at_event"] is None and elsewhere["season"]["defending_seconds"] == 20.0
            assert client.get("/teams/5/events/nosuch/match-video").json() == {
                "at_event": None, "event_averages": None, "season": None, "peers": [], "zones": []}
    finally:
        clean()


@requires_db
class TestLoading:
    @pytest.fixture(autouse=True)
    def _setting(self, monkeypatch):
        yield from accounts._environment.__wrapped__(monkeypatch, None)

    @pytest.fixture(autouse=True)
    def _clean(self):
        def clean() -> None:
            with accounts._db().cursor() as c:
                c.execute("DELETE FROM match_video_stats WHERE season = 9983")
                c.execute("DELETE FROM raw_source_payloads WHERE source = 'frcscout' AND source_object_id = '9983'")
        clean()
        yield
        clean()

    def test_an_administrator_loads_the_file_and_members_get_its_replay_links(self, monkeypatch):
        file = {**_file(), "match_ids": [f"{EVENT}_qm2", f"{EVENT}_qm1", f"{EVENT}x_qm1"]}
        monkeypatch.setattr("api.routes.match_video.download_season_file", lambda: file)
        app = accounts.make_app()
        admin, base = accounts.member(app, "ada"), accounts.member(app, "bo")
        replays = {"event_key": EVENT}
        assert base.get("/workspace/match-replays", params=replays).json()["match_keys"] == []
        assert base.post("/workspace/match-video/load").status_code == 403
        assert base.get("/workspace/match-video").status_code == 403
        for _ in range(2):  # pressing it again changes nothing
            loaded = admin.post("/workspace/match-video/load")
            assert loaded.status_code == 200, loaded.text
            assert loaded.json()["loaded"]["season"] == 9983 and loaded.json()["loaded"]["teams"] == 2
        assert admin.get("/workspace/match-video").json() == loaded.json()
        assert base.get("/workspace/match-replays", params=replays).json()["match_keys"] == [f"{EVENT}_qm1", f"{EVENT}_qm2"]
        log = admin.get("/workspace/activity").json()
        assert "frcscout_data_loaded" in str(log)

    def test_a_file_that_cannot_be_read_leaves_the_old_numbers(self, monkeypatch):
        import_season_file(accounts._db(), _file())
        monkeypatch.setattr("api.routes.match_video.download_season_file", lambda: _file(def_s=-1))
        admin = accounts.member(accounts.make_app(), "ada")
        refused = admin.post("/workspace/match-video/load")
        assert refused.status_code == 409 and refused.json()["error"]["code"] == "match_video_unreadable"
        assert admin.get("/workspace/match-video").json()["loaded"]["teams"] == 2
