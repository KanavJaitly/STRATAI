"""The two programs of the simulation, each started with libfaketime so that its clock runs in March 2027.

    python -m scripts.season_sim.servers sources PORT STATE_DIR   # the pretend Blue Alliance and Statbotics
    python -m scripts.season_sim.servers app SOURCES_URL [fields] # the real app, asking the pretend sources

`fields` starts the app with the fake game's score fields filled in, as a person does in data/season_config.py after the
first real matches. Without it the app starts exactly as committed. Nothing here is imported by the app.
"""

from __future__ import annotations

import json
import select
import sys
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from data.season_config import SEASONS, BreakdownFields, SeasonConfig
from scripts.season_sim.game import GAME, SEASON, Down, FakeStatbotics, FakeTBA, Season

FAKE_FIELDS = SeasonConfig(SEASON, GAME, BreakdownFields(
    auto=("autoGrowthPoints",), teleop=("driverGrowthPoints",), endgame=(("canopy", "trellisPoints"),),
    fouls=("contaminationPoints",), total=("colonyPoints",)), strategy_needs_own_season=True, new_season=True)


def load(state: Path) -> Season:
    setup = json.loads((state / "setup.json").read_text())
    return Season({int(t): z for t, z in setup["veterans"].items()}, setup["seed"])


def sources(port: int, state: Path) -> None:
    season = load(state)
    apis = {"tba": FakeTBA(season), "statbotics": FakeStatbotics(season)}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 -- the base class's name
            _, api, path = self.path.split("?")[0].split("/", 2)
            try:
                if (state / f"{api}.down").exists():
                    raise Down(f"{api} is down")
                status, body = 200, apis[api].answer(path, datetime.now(timezone.utc))
            except KeyError:
                status, body = 404, {"Error": "not found"}
            except Down as exc:
                status, body = 500, {"Error": str(exc)}
            content = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *_: object) -> None:
            pass

    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


def app(url: str, fields: bool) -> None:
    from api.__main__ import main
    from data.clients.statbotics import StatboticsClient
    from data.clients.tba import TBAClient
    from data.config import Settings
    from tests.db_guard import check_database

    check_database(str(Settings().database_url), "season_sim")  # never the serving database
    for client, name in ((TBAClient, "tba"), (StatboticsClient, "statbotics")):
        client.__init__.__defaults__ = tuple(
            f"{url}/{name}" if isinstance(d, str) and d.startswith("https://") else d for d in client.__init__.__defaults__)
    time.sleep = lambda seconds: select.select([], [], [], seconds)  # libfaketime breaks time.sleep in Python 3.11+
    if fields:
        SEASONS[SEASON] = FAKE_FIELDS
    main()


if __name__ == "__main__":
    if sys.argv[1] == "sources":
        sources(int(sys.argv[2]), Path(sys.argv[3]))
    else:
        app(sys.argv[2], sys.argv[3:] == ["fields"])
