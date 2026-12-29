"""Version 2 of the scores-only rating read from the database: penalty points, corrections, and teams the model file does
not know. Synthetic rows in made-up seasons, only on an isolated stratai_* copy."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest

from ml.ratings.team_strength import StrengthStore, BoundStrength
from tests.test_live_epa import _isolated_db_name
from tests.test_score_rating_api import EVENT, LAST, SCORED, T0, TEAMS, _cleanup, database  # noqa: F401  (fixture)
from tests.test_team_strength import SETTINGS

pytestmark = pytest.mark.skipif(_isolated_db_name() is None, reason="needs an isolated stratai_* database copy")
END = T0 + timedelta(days=2)


def _store() -> StrengthStore:
    """Knows no team: its first stored start is the season before the synthetic ones."""
    from ml.ratings.team_strength import SeasonStart
    return StrengthStore(SETTINGS, {2097: SeasonStart(-float("inf"), {})})


def _values(store: StrengthStore, db: Any) -> list[float]:
    return [BoundStrength(store, db).rating(2098, t, END).value for t in TEAMS]


def _land(db: Any, match: str, red_fouls: Any, current: bool = True) -> None:
    body = json.dumps({"score_breakdown": {"red": {"foulPoints": red_fouls}, "blue": {"foulPoints": 0}}})
    with db.cursor() as c:
        c.execute("UPDATE raw_source_payloads SET is_current = FALSE WHERE source_object_id = %s", (match,))
        c.execute("INSERT INTO raw_source_payloads (source, source_object_type, source_object_id, payload_json, "
                  "payload_checksum, is_current) VALUES ('tba', 'match', %s, %s, md5(%s), %s)", (match, body, body + match, current))


@pytest.fixture
def db(database):  # noqa: F811
    yield database
    with database.cursor() as c:
        c.execute("DELETE FROM raw_source_payloads WHERE source_object_id LIKE '209_zzz%%'")


def test_a_published_penalty_count_changes_the_ratings_on_the_next_request(db):
    store = _store()
    plain = _values(store, db)
    assert _values(store, db) == plain and sorted(plain) == pytest.approx(plain)  # the stronger team rates higher
    _land(db, f"{EVENT}_qm{SCORED}", 200)
    changed = _values(store, db)
    assert changed != plain and changed == _values(_store(), db)  # the short replay equals a full one
    _land(db, f"{EVENT}_qm{SCORED}", "many")  # unusable: the full score counts again
    assert _values(store, db) == plain


def test_a_corrected_score_replays_from_that_match(db):
    store = _store()
    before = _values(store, db)
    with db.cursor() as c:
        c.execute("UPDATE matches SET score_red = score_red + 300 WHERE match_key = %s", (f"{EVENT}_qm3",))
    after = _values(store, db)
    assert after != before and after == _values(_store(), db)


def test_last_seasons_teams_start_known_and_a_new_team_does_not(db):
    book = BoundStrength(_store(), db)
    early = T0 - timedelta(days=1)
    assert book.rating(2098, TEAMS[-1], early).value > book.rating(2098, TEAMS[0], early).value
    assert book.rating(2098, 998850, early).seen is False
    assert _store().on_record(db, TEAMS[0], 2098) and not _store().on_record(db, 998850, 2098)
    assert LAST.startswith("2097")


def test_a_team_the_model_file_misses_is_found_in_the_database(db):
    """The file starts 2098 without these teams, but the database holds their 2097 matches."""
    from ml.ratings.team_strength import SeasonStart
    start = SeasonStart(-float("inf"), {})
    known = BoundStrength(StrengthStore(SETTINGS, {2097: start, 2098: start}), db)
    assert known.rating(2098, TEAMS[-1], T0 - timedelta(days=1)).seen is True
