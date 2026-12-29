"""Load frcscout.app's season file into match_video_stats (data/match_video.py).

    python -m scripts.import_match_video                    # download the current file and check it; changes nothing
    python -m scripts.import_match_video --apply            # and load it into DATABASE_URL
    python -m scripts.import_match_video --file season.json [--apply]

Run it again whenever the site has newer numbers: it replaces that season's rows and keeps every file it was given.
"""

from __future__ import annotations

import argparse
import json
import urllib.request
from pathlib import Path

from data.config import Settings
from data.match_video import import_season_file, parse_season_file
from database.connection import Database, DatabaseConfig

URL = "https://frcscout.app/data/season.json"
MAX_BYTES = 50_000_000


def load(file: Path | None) -> object:
    """The season file, from disk or from the site."""
    if file:
        return json.loads(file.read_bytes())
    with urllib.request.urlopen(urllib.request.Request(URL, headers={"User-Agent": "StratAI"}), timeout=60) as answer:
        body = answer.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise SystemExit(f"{URL} is larger than expected; nothing was loaded")
    return json.loads(body)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--file", type=Path, help="a downloaded season.json instead of the site's current one")
    parser.add_argument("--apply", action="store_true", help="load it into DATABASE_URL")
    args = parser.parse_args()
    payload = load(args.file)
    season, measured_at, rows = parse_season_file(payload)
    print(f"season {season}, measured {measured_at:%Y-%m-%d}: {len(rows)} rows for {len({r[1] for r in rows})} teams")
    if not args.apply:
        print("checked only; add --apply to load it")
        return
    import_season_file(Database(DatabaseConfig(Settings().database_url)), payload)
    print("loaded")


if __name__ == "__main__":
    main()
