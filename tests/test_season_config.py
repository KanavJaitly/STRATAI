"""One season's game values live in data/season_config.py, and the app copes with a game it has never seen.

The end-to-end part runs scripts/fake_season_2027.py: an invented game through the real sync, metrics, models and API.
Synthetic data only: nothing here is evidence about the real 2027 game.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from data.config import Settings
from data.orchestrator import sync_event
from data.season_config import (
    SEASONS,
    SeasonConfig,
    breakdown_pending,
    high_score_warning,
    seasons_with_breakdown,
    use_season,
)
from database.connection import Database, DatabaseConfig
from ml.backtest.metrics import spearman_correlation
from ml.features.score_breakdown import (
    UnsupportedSeasonError,
    auto_points,
    leave_out_malformed_breakdowns,
    season_left_out,
)
from ml.features.score_components import score_components
from scripts import check_season_config, fake_season_2027 as fake
from tests.test_live_epa import _isolated_db_name

needs_db = pytest.mark.skipif(_isolated_db_name() is None, reason="needs an isolated stratai_* database copy")
PRODUCTION_2026 = {"totalAutoPoints": 5, "totalTeleopPoints": 76, "endGameTowerPoints": 10, "foulPoints": 4,
                   "adjustPoints": -2, "totalPoints": 83, "hubScore": {"autoPoints": 5, "endgamePoints": 30}}


def test_2026_reads_as_before_and_2027_is_not_guessed():
    parts = score_components(2026, PRODUCTION_2026)
    assert (parts.auto, parts.teleop, parts.endgame, parts.fouls, parts.adjust, parts.total) == (5, 36, 40, 4, -2, 83)
    assert seasons_with_breakdown() == {2024, 2025, 2026}
    assert SEASONS[2027].breakdown is None and SEASONS[2027].scouting is None
    assert breakdown_pending(2027) and not any(map(breakdown_pending, (2023, 2026, 2028, None)))


def test_only_a_new_season_on_the_scores_rating_is_left_out():
    with leave_out_malformed_breakdowns(new_season=True):
        assert season_left_out(2027) and not season_left_out(2023) and not season_left_out(2026)
    with leave_out_malformed_breakdowns():
        assert not season_left_out(2027)
    assert not season_left_out(2027)
    with pytest.raises(UnsupportedSeasonError):
        auto_points(2027, PRODUCTION_2026)


def test_a_season_can_be_replaced_only_inside_the_block():
    with use_season(SeasonConfig(2027, "x", high_score_warning=5000)):
        assert high_score_warning(2027) == 5000
    assert high_score_warning(2027) == high_score_warning(None) == 1000


def test_the_website_offers_exactly_the_configured_seasons():
    text = (Path(__file__).resolve().parent.parent / "frontend/src/lib/format.ts").read_text(encoding="utf-8")
    listed = re.search(r"SUPPORTED_SEASONS = \[([^\]]+)\]", text)
    assert listed and [int(s) for s in listed.group(1).split(",")] == sorted(SEASONS, reverse=True)


def _rows(n: int = 12) -> list[check_season_config.Row]:
    out = []
    for i in range(1, n + 1):
        parts = {"autonomousTotal": 3 * i, "driverTotal": 7 * i + i % 4, "penaltyAwarded": i % 3, "rp": 3}
        total = sum(parts.values()) - 3
        out.append((f"m{i}", "red", {**parts, "canopy": {"finalePoints": i}, "allianceTotal": total, "bloom": True}, total))
    return out


def test_the_checker_finds_the_fields_and_catches_a_wrong_one():
    found = check_season_config.suggest(_rows())
    assert found["totals"] == [("allianceTotal",)]
    assert {("autonomousTotal",), ("driverTotal",), ("penaltyAwarded",)} in map(set, found["sums"])
    with use_season(fake.FAKE_GAME):
        assert check_season_config.check(2027, _rows()) == (12, [])
        broken = [(m, c, {**b, "autonomousTotal": b["autonomousTotal"] + 1}, s) for m, c, b, s in _rows()]
        assert check_season_config.check(2027, broken)[0] == 0


@needs_db
def test_the_checker_sees_matches_that_the_real_sync_stored(database, capsys):
    """It filtered on a season column no sync fills in, so it always said there was nothing to check (2026-12-29)."""
    from datetime import datetime, timezone

    tba = fake.FakeTBA(datetime.now(timezone.utc).replace(microsecond=0))
    fake.clean(database)
    tba.played = 4
    sync_event(fake.EVENT, database=database, tba=tba)
    check_season_config.main(["2027"])
    assert "2027: 8 alliance rows" in capsys.readouterr().out


# --- the fake game, end to end ---------------------------------------------------------------------------------------


@pytest.fixture
def database(monkeypatch):
    for name in ("ENV", "ACCESS_POLICY", "ML_REGISTRY_DIR", "EPA_SOURCE", *(
            f"ML_{m}_MODEL_{k}" for m in ("RANKING", "WIN_PROB", "STRATEGY", "SCORE_RATING")
            for k in ("VERSION_TAG", "SHA256"))):
        monkeypatch.setenv(name, "")  # recorded, so what app_client sets is undone afterwards
        monkeypatch.delenv(name)
    db = Database(DatabaseConfig(str(Settings().database_url)))
    yield db
    fake.clean(db)


@needs_db
@pytest.mark.parametrize("configured", [False, True], ids=["fields_unknown", "fields_filled_in"])
def test_every_page_works_at_every_stage_of_a_never_seen_game(database, configured):
    result = fake.simulate(database, configured=configured)
    for stage, run in result.items():
        if stage == "draft":
            continue
        assert not run["sync"].skipped and not run["sync"].fatal_issues, stage
        assert {n: p["status"] for n, p in run["pages"].items() if p["status"] != 200} == {}, stage
        chance = run["pages"]["win chance"]["body"]["win_probability"]
        assert chance["validated_value"] is None and "not_validated_for_2027" in chance["validation"]["reasons"]
        assert 0 < chance["unvalidated_value"] < 1
        ordering = run["pages"]["rankings"]["body"]["ordering"]
        assert ordering["model"] == "score_rating" and ordering["validation_status"] == "not_validated"
        auto = run["pages"]["team page"]["body"]
        auto = (auto.get("strength") or auto)["auto_points"]["this_event"]
        if not configured:
            assert auto["value"] is None and auto["absent_reason"] == "score_breakdown_not_set_up_for_this_season"
        elif stage in (10, fake.MATCHES):
            assert auto["value"] > 0
        limits = {f["key"]: f["limitations"] for f in run["pages"]["readiness"]["body"]["features"]}
        assert any("not set up yet" in text for text in limits["event_analysis"]) is (not configured)
    early = [result[k]["pages"]["win chance"]["body"]["win_probability"]["validation"]["reasons"] for k in (0, 1, 10)]
    assert all("few_matches_this_season" in reasons for reasons in early)
    for page in ("event without schedule: rankings", "event without schedule: forecast"):
        assert result[0]["pages"][page]["status"] == 200
    # It learned the invented teams: the order after every match follows the strengths the scores were made from.
    teams = [t["team_number"] for t in _ordered(result[fake.MATCHES]["pages"]["rankings"]["body"]["ordering"])]
    assert set(teams) == set(fake.TEAMS)
    assert spearman_correlation([-i for i in range(len(teams))], [fake.strength(t) for t in teams]) > 0.8
    draft = result["draft"]
    assert draft.status == "current" and draft.validation_status == "not_validated"
    assert fake.strength(draft.primary.team_number) >= sorted(map(fake.strength, fake.TEAMS))[-5]
    assert draft.primary.p_win_event is None


@needs_db
def test_strategy_odds_never_come_from_last_seasons_game(database):
    """Each veteran has EPA from the 2026 event. 2027 refuses it, naming the teams; a season without the rule uses it."""
    from dataclasses import replace
    from datetime import datetime, timezone

    tba = fake.FakeTBA(datetime.now(timezone.utc).replace(microsecond=0))
    fake.clean(database)
    client = fake.app_client()
    for event in (fake.LAST, fake.EVENT):
        sync_event(event, database=database, tba=tba)
    with database.cursor() as c:
        for team in fake.VETERANS:
            c.execute("INSERT INTO team_event_stats (team_number, event_key, season, epa_total, epa_auto, epa_teleop, "
                      "epa_endgame) VALUES (%s, %s, 2026, 50, 10, 32, 8)", (team, fake.LAST))
    match = next(m for m in tba.matches[fake.EVENT]
                 if not any(f"frc{r}" in str(m["alliances"]) for r in fake.ROOKIES))
    six = {int(k[3:]) for c in ("red", "blue") for k in match["alliances"][c]["team_keys"]}

    def ask() -> tuple[dict, dict]:
        advice = client.post(f"/strategy/matches/{match['key']}/recommend", json={"side": "red"})
        report = client.get(f"/matches/{match['key']}/pre-match-report")
        assert advice.status_code == report.status_code == 200
        return advice.json(), report.json()

    advice, report = ask()
    assert advice["recommended"] is None
    assert {f"missing_input:{t}:epa_auto" for t in six} <= set(advice["unavailable_reasons"])
    assert all(s["recommended"] is None and s["unavailable_reasons"] for s in report["strategy"]["sides"])
    with use_season(replace(SEASONS[2027], strategy_needs_own_season=False)):
        advice, _ = ask()
        assert not any(reason.endswith(":epa_auto") for reason in advice["unavailable_reasons"])


def _ordered(ordering: dict) -> list[dict]:
    return next(v for v in ordering.values() if isinstance(v, list) and v and isinstance(v[0], dict))


@needs_db
def test_odd_2027_records_never_break_a_page(database):
    """No breakdown, half a breakdown, a breakdown of the wrong type, no time, odd alliances, very high scores."""
    from datetime import datetime, timezone

    tba = fake.FakeTBA(datetime.now(timezone.utc).replace(microsecond=0))
    m = tba.matches[fake.EVENT]
    m[0]["score_breakdown"] = None
    m[1]["score_breakdown"]["blue"] = None
    m[2]["score_breakdown"] = ["not", "an", "object"]
    m[3]["time"] = m[3]["predicted_time"] = None
    m[4]["alliances"]["red"]["team_keys"].pop()  # a two-robot alliance
    m[5]["alliances"]["blue"]["team_keys"].append("frc99999" if "frc99999" not in str(m[5]["alliances"]) else "frc99730")
    m[6]["alliances"]["red"]["score"] = 4321
    m[7]["alliances"]["red"]["dq_team_keys"] = [m[7]["alliances"]["red"]["team_keys"][0]]
    del m[8]["score_breakdown"]["red"]["allianceTotal"]
    tba.played = 12
    for config in (SEASONS[2027], fake.FAKE_GAME):
        fake.clean(database)
        with use_season(config):
            client = fake.app_client()
            result = sync_event(fake.EVENT, database=database, tba=tba, statbotics=fake.DownStatbotics())
            sync_event(fake.NO_SCHEDULE, database=database, tba=tba)
            assert result.loaded["matches"] == fake.MATCHES and not result.fatal_issues
            assert any("4321" in str(issue) for issue in result.issues)
            pages = fake.pages(client, tba)
            allowed = {200, 404}  # 404: this test computes no team metrics
            assert {n: p["status"] for n, p in pages.items() if p["status"] not in allowed} == {}
            assert [n for n, p in pages.items() if p["status"] == 404] == ["team metrics"]
