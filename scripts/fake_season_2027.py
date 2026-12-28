"""A FAKE 2027 game, sent through the real app. Every team, field name and score here is invented.

    DATABASE_URL=...stratai_test_<suffix> python -m scripts.fake_season_2027

It answers one question: does the app cope with a game it has never seen? A pretend TBA serves a pretend 2026 event
(2026's real field names) and a pretend 2027 event ("SPORE RUSH", field names TBA has never used). The production sync,
metrics, models and API then run unchanged, with Statbotics failing on every call, at 0, 1, 10 and all matches, twice:

1. with 2027's score fields unknown, as on kickoff day (data/season_config.py as committed);
2. with them filled in for the fake game.

Nothing here says how accurate the app will be on the real game. Only for an isolated stratai_test database: it
deletes and rewrites its own events (2026zzfake, 2027zzfake) and teams (997xx).
"""

from __future__ import annotations

import json
import logging
import os
import random
import re
import sys
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from data.config import Settings
from data.metrics.compute import compute_event_team_metrics
from data.orchestrator import sync_event
from data.season_config import BreakdownFields, SeasonConfig, use_season
from data.replay import unplayed
from database.connection import Database, DatabaseConfig
from ml.features.score_breakdown import leave_out_malformed_breakdowns

LABEL = "FAKE (simulation)"
LAST, EVENT, NO_SCHEDULE = "2026zzfake", "2027zzfake", "2027zzempty"
VETERANS = list(range(99701, 99722))
ROOKIES = [99730, 99731, 99999]  # never seen before 2027
TEAMS = VETERANS + ROOKIES
MATCHES, PLAYOFFS = 48, 4
FAKE_GAME = SeasonConfig(2027, "SPORE RUSH (fake)", BreakdownFields(
    auto=("autonomousTotal",), teleop=("driverTotal",), endgame=(("canopy", "finalePoints"),),
    fouls=("penaltyAwarded",), adjust=("refereeAdjustment",), total=("allianceTotal",)))
ROOT = Path(__file__).resolve().parent.parent


def strength(team: int) -> float:
    return 20.0 + 4.0 * (team % 20)


class FakeTBA:
    """Answers the calls data.pipeline.extract_event makes, in TBA's format."""

    def __init__(self, now: datetime, seed: int = 27) -> None:
        self.now, self.rng = now, random.Random(seed)
        self.played = 0
        self.playoffs = False
        self.start = {LAST: now - timedelta(days=290), EVENT: now - timedelta(minutes=8 * (MATCHES + 20))}
        self.matches = {LAST: self._event(LAST, VETERANS), EVENT: self._event(EVENT, TEAMS), NO_SCHEDULE: []}

    # --- the invented games ---

    def _alliance(self, season: int, teams: list[int], level: float) -> dict[str, Any]:
        total = max(0, round(sum(map(strength, teams)) * level + self.rng.gauss(0, 25)))
        auto, end, fouls = round(total * 0.2), round(total * 0.15), 5 if self.rng.random() < 0.3 else 0
        drive = total - auto  # endgame included
        if season == 2026:
            body = {"totalAutoPoints": auto, "totalTeleopPoints": drive, "endGameTowerPoints": 0,
                    "hubScore": {"autoPoints": auto, "teleopPoints": drive, "endgamePoints": end},
                    "foulPoints": fouls, "adjustPoints": 0, "totalPoints": total + fouls}
        else:  # names TBA has never used, plus types nothing expects
            body = {"autonomousTotal": auto, "driverTotal": drive, "penaltyAwarded": fouls, "refereeAdjustment": 0,
                    "canopy": {"finalePoints": end, "leaves": [{"level": 3, "color": None}], "height": 1.5},
                    "allianceTotal": total + fouls, "sporeState": ["Dormant", "Released"], "bloom": True, "rp": 3}
        return {"score": total + fouls, "body": body}

    def _event(self, key: str, teams: list[int]) -> list[dict[str, Any]]:
        season, level, out = int(key[:4]), 1.0 if key == LAST else 2.5, []
        for n in range(1, MATCHES + PLAYOFFS + 1):
            qualification = n <= MATCHES
            six = self.rng.sample(teams, 6)
            if key == EVENT and n == MATCHES:
                six[:3] = ROOKIES  # an alliance nobody knows anything about
            red, blue = self._alliance(season, six[:3], level), self._alliance(season, six[3:], level)
            when = int((self.start[key] + timedelta(minutes=8 * n)).timestamp())
            number = n if qualification else n - MATCHES
            out.append({
                "key": f"{key}_qm{number}" if qualification else f"{key}_sf{number}m1", "event_key": key,
                "comp_level": "qm" if qualification else "sf", "set_number": 1 if qualification else number,
                "match_number": number if qualification else 1, "time": when, "predicted_time": when,
                "actual_time": when, "post_result_time": when + 300, "videos": [],
                "winning_alliance": "red" if red["score"] > blue["score"] else
                "blue" if blue["score"] > red["score"] else "",
                "score_breakdown": {"red": red["body"], "blue": blue["body"], "gameRevision": "zz-1"},
                "unknownTopLevelField": {"x": 1},
                "alliances": {c: {"team_keys": [f"frc{t}" for t in side], "score": a["score"],
                                  "surrogate_team_keys": [], "dq_team_keys": []}
                              for c, side, a in (("red", six[:3], red), ("blue", six[3:], blue))}})
        return out

    # --- TBA's calls ---

    def fetch_event(self, key: str) -> SimpleNamespace:
        day = self.start.get(key, self.now).date()
        return SimpleNamespace(raw={
            "key": key, "name": f"{LABEL} {key}", "event_code": key[4:], "event_type": 0, "year": int(key[:4]),
            "start_date": str(day), "end_date": str(day + timedelta(days=1)), "city": None, "state_prov": None,
            "country": None, "district": None, "newFieldFor2027": True})

    def fetch_event_matches(self, key: str) -> list[SimpleNamespace]:
        out = []
        for n, match in enumerate(self.matches[key], start=1):
            if key == LAST or n <= self.played or (n > MATCHES and self.playoffs):
                out.append(match)
            elif n <= MATCHES:
                out.append(unplayed(match))
        return [SimpleNamespace(raw=json.loads(json.dumps(m))) for m in out]

    def fetch_event_teams(self, key: str) -> list[SimpleNamespace]:
        return [self.fetch_team_info(t) for t in (VETERANS if key == LAST else TEAMS)]

    def fetch_team_info(self, team: int) -> SimpleNamespace:
        rookie = team in ROOKIES
        return SimpleNamespace(raw={"key": f"frc{team}", "team_number": team, "name": f"{LABEL} {team}",
                                    "nickname": None if rookie else f"{LABEL} {team}",
                                    "rookie_year": None if team == 99999 else 2027 if rookie else 2020})


class DownStatbotics:
    """Statbotics as it is now: every call fails."""

    def fetch_team_event_metrics(self, team: int, event_key: str) -> Any:
        raise RuntimeError("HTTP 500 (simulated: Statbotics is down)")


def clean(database: Database) -> None:
    events = [LAST, EVENT, NO_SCHEDULE]
    with database.cursor() as c:  # lineage and quality rows go with their payloads and runs
        for table in ("team_metrics", "team_event_stats", "scouting_observations", "match_teams", "matches", "events"):
            if table == "match_teams":
                c.execute("DELETE FROM match_teams WHERE split_part(match_key, '_', 1) = ANY(%s)", (events,))
            else:
                c.execute(f"DELETE FROM {table} WHERE event_key = ANY(%s)", (events,))
        c.execute("DELETE FROM teams WHERE team_number = ANY(%s)", (TEAMS,))
        c.execute("DELETE FROM pipeline_runs WHERE scope_key = ANY(%s)", (events,))
        c.execute("DELETE FROM source_watermarks WHERE scope_key = ANY(%s)", (events,))
        c.execute("DELETE FROM raw_source_payloads WHERE split_part(source_object_id, '_', 1) = ANY(%s) "
                  "OR source_object_id = ANY(%s)", (events, [f"frc{t}" for t in TEAMS]))


def app_client() -> Any:
    """The API as production configures it (render.yaml's models), open for testing."""
    from fastapi.testclient import TestClient

    from api import create_app

    text = (ROOT / "render.yaml").read_text(encoding="utf-8")
    for key, value in re.findall(r'- key: (ML_\w+|EPA_SOURCE)[^\n]*\n\s+value: "?([^"\n]+)', text):
        os.environ[key] = value
    os.environ.update(ML_REGISTRY_DIR=str(ROOT / "deploy" / "ml_registry"), ENV="development", ACCESS_POLICY="open")
    os.environ.setdefault("TBA_API_KEY", "unused")
    return TestClient(create_app(Settings()), raise_server_exceptions=False)


def _call(client: Any, path: str, *, body: dict[str, Any] | None = None, **params: Any) -> dict[str, Any]:
    response = client.get(path, params=params) if body is None else client.post(path, params=params, json=body)
    data = response.json()
    return {"status": response.status_code, "body": data,
            "code": data.get("error", {}).get("code") if isinstance(data, dict) and "error" in data else None}


def pages(client: Any, tba: FakeTBA) -> dict[str, dict[str, Any]]:
    """What a person can open at this moment of the event: the moment is just before the next match."""
    following = tba.matches[EVENT][min(tba.played, MATCHES - 1)]
    when = (datetime.fromtimestamp(following["time"], timezone.utc) if tba.played < MATCHES
            else datetime.fromtimestamp(tba.matches[EVENT][-1]["time"], timezone.utc) + timedelta(minutes=30))
    at = {"as_of": when.isoformat()}
    six = [int(k[3:]) for c in ("red", "blue") for k in following["alliances"][c]["team_keys"]]
    match, rookies = following["key"], f"{EVENT}_qm{MATCHES}"
    out = {
        "events of the season": _call(client, "/events", season=2027),
        "event teams": _call(client, f"/events/{EVENT}/teams"),
        "event matches": _call(client, f"/events/{EVENT}/matches"),
        "rankings": _call(client, f"/events/{EVENT}/analysis", **at),
        "forecast": _call(client, f"/events/{EVENT}/qualification-forecast", **at),
        "win chance": _call(client, f"/predictions/matches/{match}/win-probability"),
        "win chance, all-rookie alliance": _call(client, f"/predictions/matches/{rookies}/win-probability"),
        "team page": _call(client, f"/teams/{six[0]}/events/{EVENT}/strength", **at),
        "rookie page": _call(client, f"/teams/{ROOKIES[0]}/events/{EVENT}/strength", **at),
        "team metrics": _call(client, f"/teams/{six[0]}/events/{EVENT}/metrics"),
        "strategy": _call(client, f"/strategy/matches/{match}/recommend", body={"side": "red"}),
        "pre-match report": _call(client, f"/matches/{match}/pre-match-report"),
        "written briefing": _call(client, f"/matches/{match}/briefing"),
        "synergy": _call(client, "/predictions/alliance-synergy", body={"event_key": EVENT, "team_numbers": six[:3], **at}),
        "readiness": _call(client, "/human-inputs/seasons/2027/readiness"),
        "event without schedule: rankings": _call(client, f"/events/{NO_SCHEDULE}/analysis"),
        "event without schedule: forecast": _call(client, f"/events/{NO_SCHEDULE}/qualification-forecast"),
    }
    return out


def draft(database: Database, client: Any) -> Any:
    """Alliance 1's recommendation in the live draft, after qualification."""
    from workspaces import draft_log as dl
    from workspaces import draft_recommendations as rec

    rec.clear_cache()
    ranked = sorted(TEAMS, key=strength, reverse=True)
    rules = dl.DraftRules(n_alliances=8, picks_per_alliance=2, declined_team_may_be_picked_later=False,
                          declined_team_may_become_captain=True, captain_may_accept_higher_alliance=True,
                          backup_robots=True, captain_rule_established=True, source="manual_entry")
    setup = dl.DraftSetup(rules, {t: i for i, t in enumerate(ranked, start=1)}, tuple(ranked))
    entries = [dl.LogEntry("a1", 1, "configure", setup.to_json(), None, LABEL),
               dl.LogEntry("a2", 2, "captain", {"seed": 1, "team": ranked[0]}, None, LABEL)]
    state = client.app.state
    with leave_out_malformed_breakdowns(new_season=state.score_rating_pinned):  # as api/middleware.py does
        return rec.recommend(database, EVENT, dl.replay(entries), None, ranked[0], epa_source=state.epa_source,
                             ranking=state.ranking_model, playoff_models=None)


def simulate(database: Database, *, configured: bool, stages: tuple[int, ...] = (0, 1, 10, MATCHES)) -> dict[str, Any]:
    """Run the fake season. `configured` fills in 2027's score fields for the fake game."""
    clean(database)
    tba, out = FakeTBA(datetime.now(timezone.utc).replace(microsecond=0)), {}
    with use_season(FAKE_GAME) if configured else nullcontext():
        client = app_client()
        for event in (LAST, NO_SCHEDULE):
            sync_event(event, database=database, tba=tba, statbotics=DownStatbotics())
        compute_event_team_metrics(LAST, database=database)
        for played in stages:
            tba.played = played
            result = sync_event(EVENT, database=database, tba=tba, statbotics=DownStatbotics())
            metrics = compute_event_team_metrics(EVENT, database=database)
            out[played] = {"sync": result, "metrics": metrics, "pages": pages(client, tba)}
        if MATCHES in stages:
            out["draft"] = draft(database, client)
            tba.playoffs = True
            out["playoffs"] = {"sync": sync_event(EVENT, database=database, tba=tba, statbotics=DownStatbotics()),
                               "pages": pages(client, tba)}
    return out


def main() -> int:
    from tests.db_guard import database_name, is_allowed_test_database

    url = str(Settings().database_url)
    if not is_allowed_test_database(database_name(url)):
        print("Refused: this simulation runs only on an isolated stratai_test database.", file=sys.stderr)
        return 2
    logging.getLogger("data").setLevel(logging.ERROR)  # one Statbotics warning per team and sync
    database, broken = Database(DatabaseConfig(url)), 0
    try:
        for configured in (False, True):
            print(f"\n=== FAKE 2027 GAME, score fields {'filled in' if configured else 'unknown'} ===")
            result = simulate(database, configured=configured)
            rows = {k: v["pages"] for k, v in result.items() if k != "draft"}
            print(f"{'page':36}" + "".join(f"{str(k):>24}" for k in rows))
            for name in next(iter(rows.values())):
                cells = [rows[k][name] for k in rows]
                broken += sum(c["status"] >= 500 for c in cells)
                print(f"{name:36}" + "".join(f"{str(c['status']) + (' ' + c['code'] if c['code'] else ''):>24}" for c in cells))
            print(f"live draft: {result['draft'].status}, {result['draft'].validation_status}, "
                  f"first pick {getattr(result['draft'].primary, 'team_number', None)}, {result['draft'].withheld}")
    finally:
        clean(database)
    print(f"\n{broken} server error(s)")
    return 1 if broken else 0


if __name__ == "__main__":
    raise SystemExit(main())
