"""Load frcscout.app's season file into match_video_stats (data/match_video.py).

    python -m scripts.import_match_video                    # download the current file and check it; changes nothing
    python -m scripts.import_match_video --apply            # and load it into DATABASE_URL
    python -m scripts.import_match_video --file season.json [--apply]

An administrator can do the same on the System status page. Run it again whenever the site has newer numbers: it replaces that season's rows and keeps every file it was given.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from data.config import Settings
from data.match_video import download_season_file, import_season_file, parse_season_file
from database.connection import Database, DatabaseConfig

def load(file: Path | None) -> object:
    """The season file, from disk or from the site."""
    return json.loads(file.read_bytes()) if file else download_season_file()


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
