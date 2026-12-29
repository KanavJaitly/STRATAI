"""Results that keep themselves current, without a server that must stay on (2026-12-29).

An open page already asks for an event's data status once a minute. When the stored results are old for what the event
is doing, that request also starts a sync in the background and answers at once with what is stored; the page shows the
new results when it next asks. So an event stays current while anyone is looking at it, on a host that sleeps, and
nothing runs when nobody is. `python -m data.orchestrator --watch` still works beside it.

- Every sync is an ordinary `sync_event` with its own run row, lock and quality checks; metrics are recomputed after
  one that loaded rows (`after_watch_sync`). No sync logic lives here.
- The last attempt, failed ones included, is read from pipeline_runs, so a source that is down is not hammered and
  several API processes share one clock.
- Off unless LIVE_RESULTS_REFRESH is true, and it needs a real TBA_API_KEY.
"""

from __future__ import annotations

import logging
import threading
from datetime import date, datetime, timedelta, timezone
from typing import Callable

from data.config import Settings
from database.connection import Database, DatabaseConfig

logger = logging.getLogger(__name__)

PLAYING = timedelta(minutes=2)  # during the event: a result shows up within about three minutes
FINISHED_TODAY = timedelta(minutes=30)  # finals played: only corrections are left
NEAR = timedelta(hours=1)  # the schedule appears shortly before an event; corrections arrive shortly after
NEAR_BEFORE_DAYS, NEAR_AFTER_DAYS = 3, 3
STATBOTICS_EVERY = timedelta(hours=1)  # one request per team, and nothing served in-event depends on it
CATCH_UP_AT_ONCE = 2  # earlier events per refresh whose Statbotics numbers are still missing
SEASON_EVERY = timedelta(hours=24)

# This season's finished events that teams of one event played at and that have no Statbotics numbers, latest first.
_MISSING_STATS_SQL = """
SELECT e.event_key FROM events e JOIN events here ON here.event_key = %(event)s
WHERE e.season = here.season AND e.end_date < here.start_date AND NOT e.event_key = ANY(%(tried)s)
  AND NOT EXISTS (SELECT 1 FROM team_event_stats s WHERE s.event_key = e.event_key)
  AND EXISTS (SELECT 1 FROM matches m JOIN match_teams mt ON mt.match_key = m.match_key
              WHERE m.event_key = e.event_key AND mt.team_number IN (
                  SELECT t.team_number FROM matches n JOIN match_teams t ON t.match_key = n.match_key
                  WHERE n.event_key = here.event_key))
ORDER BY e.end_date DESC, e.event_key LIMIT %(limit)s
"""
MAX_AT_ONCE = 3


def refresh_interval(start: date | None, end: date | None, finals_complete: bool, now: datetime) -> timedelta | None:
    """How old an event's results may get before a view refreshes them, or None when they need no refresh.

    An event's dates are local dates without a timezone, so a day counts if it is that date anywhere in the world."""
    if start is None:
        return None
    end = end or start
    earliest, latest = (now - timedelta(hours=12)).date(), (now + timedelta(hours=14)).date()
    if start <= latest and end >= earliest:
        return FINISHED_TODAY if finals_complete else PLAYING
    if start - timedelta(days=NEAR_BEFORE_DAYS) <= latest and end + timedelta(days=NEAR_AFTER_DAYS) >= earliest:
        return NEAR
    return None


def season_scope(season: int) -> str:
    return f"season:{season}"


class LiveRefresher:
    """Starts background syncs for the API. `run` is replaceable so tests can drive it without a thread."""

    def __init__(self, settings: Settings, *, run: Callable[[Callable[[], None]], None] | None = None) -> None:
        self._settings = settings
        # Its own connection settings: a sync's statements may outlast the API's statement timeout.
        self._database = Database(DatabaseConfig(settings.database_url,
                                                 connect_timeout=settings.db_connect_timeout_seconds))
        self._run = run or (lambda work: threading.Thread(target=work, name="live-refresh", daemon=True).start())
        self._lock = threading.Lock()
        self._busy: set[str] = set()
        self._statbotics_at: dict[str, datetime] = {}
        self._caught_up_at: dict[str, datetime] = {}

    def event_viewed(self, event_key: str) -> bool:
        """Start a sync of the event if its results are due one. Returns whether one was started. Never raises."""
        return self._guarded(event_key, self._event_due, self._sync_event)

    def season_viewed(self, season: int) -> bool:
        """Start a refresh of the season's event list (names, places, dates) if it is this year's and a day old."""
        if season != (datetime.now(timezone.utc) + timedelta(days=45)).year:  # next season from mid-November
            return False
        return self._guarded(season_scope(season), lambda scope: self._older_than(scope, SEASON_EVERY),
                             lambda _scope: self._sync_season(season))

    def _guarded(self, scope: str, due: Callable[[str], bool], work: Callable[[str], None]) -> bool:
        with self._lock:
            if scope in self._busy or len(self._busy) >= MAX_AT_ONCE:
                return False
            self._busy.add(scope)

        def finish() -> None:
            with self._lock:
                self._busy.discard(scope)

        def body() -> None:
            try:
                work(scope)
            except Exception:  # noqa: BLE001 -- sync_event has recorded the failed run; the page keeps what is stored
                logger.exception("live refresh of %s failed", scope)
            finally:
                finish()

        try:
            if due(scope):
                self._run(body)
                return True
        except Exception:  # noqa: BLE001 -- a refresh must never break the read that asked for it
            logger.exception("live refresh of %s could not start", scope)
        finish()
        return False

    def _older_than(self, scope: str, interval: timedelta) -> bool:
        from data.orchestrator import DEFAULT_PIPELINE_NAME

        with self._database.cursor() as cursor:
            cursor.execute("SELECT COALESCE(max(started_at) < now() - %s, true) FROM pipeline_runs "
                           "WHERE scope_key = %s AND pipeline_name = %s", (interval, scope, DEFAULT_PIPELINE_NAME))
            return bool(cursor.fetchone()[0])

    def _event_due(self, event_key: str) -> bool:
        with self._database.cursor() as cursor:
            cursor.execute(
                "SELECT e.start_date, e.end_date, count(*) FILTER (WHERE m.competition_level = 'final') > 0 "
                "AND count(*) FILTER (WHERE m.competition_level = 'final' AND m.score_red IS NULL) = 0 "
                "FROM events e LEFT JOIN matches m USING (event_key) WHERE e.event_key = %s "
                "GROUP BY e.start_date, e.end_date", (event_key,))
            row = cursor.fetchone()
        interval = refresh_interval(row[0], row[1], row[2], datetime.now(timezone.utc)) if row else None
        return interval is not None and self._older_than(event_key, interval)

    def _sync_event(self, event_key: str) -> None:
        from data.clients.statbotics import StatboticsClient
        from data.clients.tba import TBAClient
        from data.orchestrator import after_watch_sync, statbotics_probe_failure, sync_event
        from data.rankings import keep_rankings_current

        with TBAClient(settings=self._settings) as tba:
            result = sync_event(event_key, database=self._database, tba=tba)  # results first, never behind Statbotics
            keep_rankings_current(event_key, database=self._database, tba=tba)
            after_watch_sync(self._database, event_key, result, settings=self._settings)
            now = datetime.now(timezone.utc)
            if now - self._statbotics_at.get(event_key, now - STATBOTICS_EVERY) < STATBOTICS_EVERY:
                return
            self._statbotics_at[event_key] = now
            statbotics = StatboticsClient(settings=self._settings)
            try:
                reason = statbotics_probe_failure(statbotics, tba, event_key)
                if reason is not None:
                    logger.warning("Statbotics skipped for %s: %s", event_key, reason)
                    return
                sync_event(event_key, database=self._database, tba=tba, statbotics=statbotics)
                for earlier in self._missing_statbotics(event_key, now):
                    result = sync_event(earlier, database=self._database, tba=tba, statbotics=statbotics)
                    after_watch_sync(self._database, earlier, result, settings=self._settings)
            finally:
                statbotics.close()

    def _missing_statbotics(self, event_key: str, now: datetime) -> list[str]:
        """Earlier events to ask Statbotics about again. It often starts weeks into a new game, after the first events
        have left their own refresh window, and strategy odds need each team's numbers from an earlier event. Each is
        tried at most once a day, because Statbotics may simply not have it."""
        tried = [key for key, at in self._caught_up_at.items() if now - at < SEASON_EVERY]
        with self._database.cursor() as cursor:
            cursor.execute(_MISSING_STATS_SQL, {"event": event_key, "tried": tried, "limit": CATCH_UP_AT_ONCE})
            found = [row[0] for row in cursor.fetchall()]
        self._caught_up_at.update(dict.fromkeys(found, now))
        return found

    def _sync_season(self, season: int) -> None:
        from data import pipeline
        from data.clients.tba import TBAClient
        from data.landing.raw_writer import RawPayloadRecord
        from data.orchestrator import OFFICIAL_EVENT_TYPES, sync_event

        with TBAClient(settings=self._settings) as tba:
            records = [RawPayloadRecord(pipeline.SOURCE_TBA, pipeline.OBJECT_TYPE_EVENT, e.parsed.key, e.raw)
                       for e in tba.fetch_event_list(season) if e.raw.get("event_type") in OFFICIAL_EVENT_TYPES]
        batch = pipeline.ExtractionBatch(pipeline.SOURCE_TBA, pipeline.OBJECT_TYPE_EVENT, records)
        scope = season_scope(season)
        sync_event(scope, database=self._database, tba=None,
                   extraction=pipeline.ExtractionResult(event_key=scope, batches=[batch], errors=[]))
