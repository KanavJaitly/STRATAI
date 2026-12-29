"""Check, or work out, where a season's score breakdown keeps its points. Read-only.

    DATABASE_URL=... python -m scripts.check_season_config 2027

Run it once real matches are synced (week 0, or the first morning of week 1).
- Fields already in data/season_config.py: it counts the alliance rows where the parts add up to the total, and where
  the total equals the official score. Anything under 100% means the fields are wrong: exit 1.
- Fields still unknown: it lists every number TBA publishes and the combinations that add up in every row. It only
  suggests: a person must confirm each name against the game manual, because two fields can agree by chance.
"""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Iterator, Mapping
from itertools import combinations
from typing import Any

from data.config import Settings
from data.season_config import season_config
from database.connection import Database, DatabaseConfig
from ml.features.score_breakdown import ScoreBreakdownSchemaError
from ml.features.score_components import score_components

ROWS_SQL = """
SELECT r.source_object_id, c.color, r.payload_json->'score_breakdown'->c.color,
       (r.payload_json->'alliances'->c.color->>'score')::int
FROM raw_source_payloads r JOIN matches m ON m.match_key = r.source_object_id
CROSS JOIN (VALUES ('red'), ('blue')) AS c(color)
WHERE r.source = 'tba' AND r.source_object_type = 'match' AND r.is_current AND m.season = %s
  AND jsonb_typeof(r.payload_json->'score_breakdown'->c.color) = 'object'
"""
Row = tuple[str, str, Mapping[str, Any], int]
MAX_FIELDS = 60  # keeps the search for three-part sums quick


def numbers(value: Any, path: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], int]]:
    if isinstance(value, Mapping):
        for key, inner in value.items():
            yield from numbers(inner, (*path, key))
    elif isinstance(value, int) and not isinstance(value, bool):
        yield path, value


def check(season: int, rows: list[Row]) -> tuple[int, list[str]]:
    """How many rows add up and equal the official score, and the first problems."""
    good, problems = 0, []
    for match, color, breakdown, score in rows:
        try:
            parts = score_components(season, breakdown)
            if parts.total != score:
                raise ScoreBreakdownSchemaError(f"total {parts.total} is not the official score {score}")
            good += 1
        except ScoreBreakdownSchemaError as exc:
            problems.append(f"{match} {color}: {exc}")
    return good, problems[:5]


def suggest(rows: list[Row]) -> dict[str, Any]:
    """The published numbers, those always equal to the score, and the pairs or triples that always add up to it."""
    tables = [dict(numbers(b)) for _, _, b, _ in rows]
    scores = [score for *_, score in rows]
    seen = Counter(path for t in tables for path in t)
    always = [p for p, n in seen.items() if n == len(rows)]
    totals = [p for p in always if all(t[p] == s for t, s in zip(tables, scores))]
    parts = [p for p in always if p not in totals and any(t[p] for t in tables)][:MAX_FIELDS]
    order = sorted(range(len(rows)), key=lambda i: -scores[i])  # high scores rule a wrong sum out fastest
    sums = [c for size in (2, 3) for c in combinations(parts, size)
            if all(sum(tables[i][p] for p in c) == scores[i] for i in order)]
    return {"fields": {p: n for p, n in seen.items()}, "totals": totals, "sums": sums}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("season", type=int)
    season = parser.parse_args(argv).season
    with Database(DatabaseConfig(str(Settings().database_url))).cursor() as cursor:
        cursor.execute(ROWS_SQL, (season,))
        rows: list[Row] = cursor.fetchall()
    print(f"{season}: {len(rows)} alliance rows with a score breakdown")
    if not rows:
        print("Nothing to check yet: sync some played matches first.")
        return 1
    config = season_config(season)
    if config is not None and config.breakdown is not None:
        good, problems = check(season, rows)
        print(f"{good} of {len(rows)} add up and equal the official score")
        print("\n".join(problems))
        return 0 if good == len(rows) else 1

    found = suggest(rows)
    show = ".".join
    print("\nThe score fields are not filled in. Numbers TBA publishes (rows they appear in):")
    for path, count in sorted(found["fields"].items()):
        print(f"  {show(path):45} {count}")
    print("\nAlways equal to the official score (a candidate for `total`):", [show(p) for p in found["totals"]] or "none")
    print("Always add up to it (candidates for `auto` + `teleop` + `fouls`):")
    for names in found["sums"]:
        print("  " + " + ".join(map(show, names)))
    print("\nConfirm each name in the game manual, fill in data/season_config.py, then run this again.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
