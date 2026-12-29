"""FastAPI dependency providers for the collaborators create_app builds.

create_app resolves Settings and constructs one Database, then stores both on
app.state. These read them back so routes declare what they need with
Depends(get_database) instead of reaching into request.app.state ad hoc.

Small on purpose, and written now rather than with the first data route, so the
convention is set before there is a second way to do it. Overriding either one
in a test is then FastAPI's standard dependency_overrides, with no patching of
application internals.

get_ranking_model/get_win_prob_model (Phase 4 Milestone 12) follow the exact
same pattern for the two ML models api.routes.predictions serves: create_app
loads whichever version Settings pins (type, version tag, sha256) exactly
once at startup (api.ml_loading), stores the result (a ServedModel, or None if
nothing is pinned or the pin failed its checks) on app.state, and these two
functions read it back. get_epa_source does the same for the EPA source,
lazily (it needs the database). None is a real, expected, and correctly
representable value here -- see api.ml_loading's own docstring for why "no
model pinned yet" must never be confused with "the process failed to boot".
"""

from __future__ import annotations

import time

from fastapi import Depends
from starlette.requests import Request

from api.ml_loading import ServedEpaSource, ServedModel, bind_score_rating, live_log_stamp, load_epa_source
from data.config import Settings
from database.connection import Database


def get_settings(request: Request) -> Settings:
    """Return the Settings instance this application was built with."""
    return request.app.state.settings


def get_database(request: Request) -> Database:
    """Return the shared Database helper.

    Note this is a connection *factory*, not a connection: Database opens and
    closes a psycopg connection per Database.connection() call. Nothing is held
    open between requests.
    """
    return request.app.state.database


def get_ranking_model(request: Request) -> ServedModel | None:
    """Return the pinned ranking model (M5 v2) with its identity, or None if nothing
    is pinned/loadable -- routes must handle None as a real, documented
    model_not_loaded response, never treat it as an unreachable branch."""
    return request.app.state.ranking_model


def get_win_prob_model(request: Request) -> ServedModel | None:
    """Return the pinned win-probability model, or None -- see get_ranking_model's docstring for the identical
    contract. It is the scores-only rating when that is pinned, else M6 + its D18-evaluated calibrator."""
    return request.app.state.win_prob_model


def get_score_rating(request: Request, database: Database = Depends(get_database)) -> ServedModel | None:
    """The scores-only rating over the current matches, for the event rankings; None when it is not pinned (the D18
    ranking policy serves). Pinned but refused at startup is model_not_loaded: never a silent switch."""
    if not getattr(request.app.state, "score_rating_pinned", False):
        return None
    if request.app.state.score_rating_model is None:
        from api.routes.common import model_not_loaded_error

        raise model_not_loaded_error("score_rating")
    return bind_score_rating(request.app.state.score_rating_model, database)


def get_strategy_model(request: Request):  # -> ml.strategy.outcome.ComponentOutcomeModel | None
    """The pinned P6-M10 strategy outcome model (P7-M5), or None -- served as model_not_loaded, exactly as
    get_ranking_model's contract."""
    return request.app.state.strategy_model


def get_playoff_models(request: Request):  # -> ml.playoffs.service.PlayoffModels | None
    """The pinned PX-1 model and PX-2 calibrator (P7-M6), or None -- model_not_loaded once the PX gates pass."""
    return request.app.state.playoff_models


def _recently_failed(state, attribute: str) -> bool:
    failed_at = getattr(state, attribute, None)
    return failed_at is not None and time.monotonic() - failed_at < state.settings.epa_source_retry_seconds


def get_epa_source(request: Request) -> ServedEpaSource | None:
    """The configured EPA source, loaded on first use and then reused; None (served as
    epa_source_not_loaded) if it is unconfigured or fails its integrity checks.

    A failure is not cached: a later request retries (e.g. once PostgreSQL is up), but no sooner than
    `Settings.epa_source_retry_seconds` after the last failed attempt (P10-M1, Phase 7 R7). The backoff is checked
    again inside the lock, so a burst of requests that queued behind one failing attempt does not retry it one by
    one (review P10-R1). The same backoff applies to a failed reload after a live refresh: the loaded source keeps
    being served meanwhile."""
    state = request.app.state
    if state.epa_source is None:
        if _recently_failed(state, "epa_source_failed_at"):
            return None
        with state.epa_source_lock:
            if state.epa_source is None and not _recently_failed(state, "epa_source_failed_at"):
                state.epa_source = load_epa_source(state.settings, state.database)
                state.epa_source_failed_at = None if state.epa_source is not None else time.monotonic()
    served = state.epa_source
    if served is not None and served.log_stamp is not None and live_log_stamp(state.settings) != served.log_stamp \
            and not _recently_failed(state, "epa_source_reload_failed_at"):
        # P5-M2 §4: a refresh appended to the snapshot log, so canonical facts and snapshots are re-read and the
        # provider is swapped atomically. In-flight requests keep the instance they already hold.
        with state.epa_source_lock:
            if state.epa_source is served and not _recently_failed(state, "epa_source_reload_failed_at"):
                reloaded = load_epa_source(state.settings, state.database)
                if reloaded is not None:
                    state.epa_source = reloaded
                    state.epa_source_reload_failed_at = None
                else:
                    state.epa_source_reload_failed_at = time.monotonic()
        served = state.epa_source
    return served
