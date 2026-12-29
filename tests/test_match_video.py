"""The credited match-video section: the file is checked and kept, and no rating or prediction reads it."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import create_app
from data.config import Settings
from data.match_video import MatchVideoError, import_season_file, parse_season_file
from database.connection import Database, DatabaseConfig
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
            elsewhere = client.get("/teams/998301/events/9983zzznone/match-video").json()
            assert elsewhere["at_event"] is None and elsewhere["season"]["defending_seconds"] == 20.0
            assert client.get("/teams/5/events/nosuch/match-video").json() == {
                "at_event": None, "event_averages": None, "season": None}
    finally:
        clean()
