"""Game Manual Manager and season-ruleset entry over HTTP (2026-10-11), under `/human-inputs` like every human input.

**Data entry and status only:**
- the Phase 5 human-input web app is reused for data entry (P6-A1);
- nothing here runs a model, an evaluation or a Phase 6 engine;
- no path names a strategy, alliance-selection, pick-list or playoff route.

**Writes** need the `X-StratAI-Write-Token` header, exactly as the other human-input writes, and name the person
acting. A ruleset approval enforces the unchanged P6-M1 review control (`data.rulesets.review_ruleset`): a named
reviewer, a stated qualification, R1–R14 each completed, the full stored sha256 verified, and no UNVERIFIED marker. It
also writes the same write-once approval record the CLI writes.

**Processing** is deterministic (`data.manual_processing`) and idempotent. It runs after the request returns, and the
web app polls its status.
"""

from __future__ import annotations

import logging
from http import HTTPStatus
from pathlib import Path as FsPath
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, Path, Query
from pydantic import BaseModel, Field
from starlette.requests import Request

from api.contract import error_responses
from api.dependencies import get_database, get_settings
from api.errors import ApiError
from api.routes.common import Writer, require_platform_writer, write_refusals  # P7-M5
from data import durable_store as ds
from data import game_spec_verification as gv
from data import manual_ocr as mo
from data import manual_processing as mp
from data import manual_search as msr
from data import manual_structure as mst
from data import readiness as rd
from data import rulesets as rs
from data.config import Settings
from database.connection import Database

router = APIRouter(prefix="/human-inputs", tags=["game manual manager and season rulesets"])
logger = logging.getLogger(__name__)

_STATUS = {"invalid_input": HTTPStatus.UNPROCESSABLE_ENTITY, "not_found": HTTPStatus.NOT_FOUND,
           "invalid_state": HTTPStatus.CONFLICT, "storage_integrity": HTTPStatus.CONFLICT,
           "wrong_season": HTTPStatus.CONFLICT, "hash_mismatch": HTTPStatus.CONFLICT,
           "review_incomplete": HTTPStatus.CONFLICT, "invalid_stored_ruleset": HTTPStatus.CONFLICT,
           "unverified_content": HTTPStatus.CONFLICT, "not_approved": HTTPStatus.NOT_FOUND,
           "not_processed": HTTPStatus.CONFLICT, "not_structured": HTTPStatus.CONFLICT,
           "structuring": HTTPStatus.CONFLICT, "no_source_manual": HTTPStatus.CONFLICT,
           "ocr_running": HTTPStatus.CONFLICT, "storage_full": HTTPStatus.CONFLICT,
           "storage_unavailable": HTTPStatus.CONFLICT}


def _errors(*codes: str, write: bool = False, validates_input: bool = True) -> dict[int | str, Any]:
    """Declared error responses (the P7-M1 (f) contract every route keeps): the codes the route's own calls can
    raise, mapped through _STATUS exactly as _call maps them, plus the write-token refusals on a write route. The
    codes per route were derived from the data functions each route calls (2026-10-21, while integrating PR #37)."""
    declared: dict[int, list[str]] = {}
    for code in codes:
        declared.setdefault(int(_STATUS.get(code, HTTPStatus.UNPROCESSABLE_ENTITY)), []).append(code)
    if write:
        for status, refusals in write_refusals().items():  # every write mode's refusals (token or session)
            declared.setdefault(status, []).extend(refusals)
    return error_responses(declared, validates_input=validates_input)
MAX_PAGES_PER_REQUEST = 25
# P6_M1_HUMAN_INPUT_GUIDE.md §5: what each pre-approval checklist item attests (the guide has the full text).
CHECKLIST_TITLES = {
    "R1": "Identity and qualification", "R2": "Documents (manual version and Team Update precedence)",
    "R3": "Every value checked against its cited section", "R4": "Alliance counts", "R5": "Selection behaviour",
    "R6": "The bracket", "R7": "The TBA mapping (a real event)", "R8": "Tie behaviour", "R9": "Exclusions",
    "R10": "Stored content is what was checked", "R11": "Fields populated or explicitly unresolved",
    "R12": "Citations exist", "R13": "Event variants tied to the correct events",
    "R14": "Exclusions intentional and documented"}


def _call(function, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except (mp.ManualProcessingError, rs.RulesetError, mst.StructureError, msr.SearchError,
            gv.VerificationError, mo.OcrError, ds.StorageError) as exc:
        message = str(exc)
        details = getattr(exc, "details", None)
        if isinstance(details, list) and details:
            message += " -- " + "; ".join(str(d.get("field", "")) + ": " + str(d.get("message", d))
                                          if isinstance(d, dict) else str(d) for d in details[:12])
        raise ApiError(status_code=_STATUS.get(exc.code, HTTPStatus.UNPROCESSABLE_ENTITY), code=exc.code,
                       message=message) from exc


def _store(settings: Settings) -> FsPath:
    return FsPath(settings.artifact_store_dir)


def _manual(database: Database, manual_id: int) -> dict[str, Any]:
    return _call(mp.manual_meta, database, manual_id)


def _public(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k != "storage_path"}


# --- processing ---------------------------------------------------------------------------------------------------


class ProcessBody(BaseModel):
    requested_by: str = Field(min_length=1)


class ResolveBody(BaseModel):
    season: int
    resolved_by: str = Field(min_length=1)
    note: str = ""


@router.get("/game-manuals/{manual_id}/processing", responses=_errors("not_found"), summary="A manual's processing status")
def get_processing(manual_id: int = Path(ge=1), database: Database = Depends(get_database),
                   settings: Settings = Depends(get_settings)) -> Any:
    return msr.processing_status(_store(settings), _manual(database, manual_id))


@router.post("/game-manuals/{manual_id}/processing", status_code=HTTPStatus.ACCEPTED,
             responses=_errors("invalid_input", "not_found", write=True),
             summary="Process a stored manual (idempotent; runs after the response; poll the status)")
def start_processing(body: ProcessBody, background: BackgroundTasks, manual_id: int = Path(ge=1),
                     database: Database = Depends(get_database), settings: Settings = Depends(get_settings),
                     writer: Writer = Depends(require_platform_writer)) -> Any:
    state = _call(mp.start, database, _store(settings), manual_id, requested_by=writer.actor(body.requested_by))
    if state["claimed"]:
        background.add_task(_process_and_structure, database, _store(settings), manual_id, writer.actor(body.requested_by).strip(),
                            settings.manual_ocr_budget_seconds)
        state = {**state, "status": "running"}
    return state


def _process_and_structure(database: Database, store: FsPath, manual_id: int, requested_by: str,
                           ocr_budget_seconds: float = mo.DEFAULT_BUDGET_SECONDS) -> None:
    """The processing run, then (when it succeeded) the structuring stage (2026-11-28), then the OCR stage
    (2026-11-29). The structuring lock is claimed before processing starts, so the page sees "structuring", never a
    gap that invites a second run. OCR runs after the structure is stored and its lock released, so rules and tables
    are available while figures are still being read. A structuring or OCR failure is logged and leaves the earlier
    stages intact; POST .../structure and POST .../ocr retry them."""
    sha = mp.manual_meta(database, manual_id)["content_sha256"]
    held = mst.acquire_lock(store, sha, f"processing of manual {manual_id}")
    structured = False
    try:
        result = mp.run(database, store, manual_id, requested_by=requested_by)
        if result["status"] == "succeeded":
            try:
                mst.ensure_structure(database, store, manual_id, lock_held=held)
                structured = True
            except Exception:  # noqa: BLE001 -- recorded in the log; the extraction itself stands
                logger.exception("structuring manual %s failed", manual_id)
    finally:
        if held:
            mst.release_lock(store, sha)
    if structured:
        _run_ocr(database, store, manual_id, ocr_budget_seconds)


def _run_ocr(database: Database, store: FsPath, manual_id: int, budget_seconds: float) -> None:
    try:
        mo.ensure_ocr(database, store, manual_id, budget_seconds=budget_seconds)
    except mo.OcrError as exc:
        logger.info("OCR of manual %s not run: %s", manual_id, exc.code)
    except Exception:  # noqa: BLE001 -- recorded in the log; the structure stands
        logger.exception("OCR of manual %s failed", manual_id)


@router.post("/game-manuals/{manual_id}/identity-resolution",
             responses=_errors("invalid_input", "invalid_state", "not_found", "storage_integrity", "wrong_season",
                               write=True),
             summary="A named person confirms an ambiguous manual's season (write-once)")
def resolve_identity(body: ResolveBody, manual_id: int = Path(ge=1), database: Database = Depends(get_database),
                     settings: Settings = Depends(get_settings), writer: Writer = Depends(require_platform_writer)) -> Any:
    return _call(mp.resolve_identity, database, _store(settings), manual_id, season=body.season,
                 resolved_by=writer.actor(body.resolved_by), note=body.note)


@router.get("/game-manuals/{manual_id}/extraction", responses=_errors("not_found"),
            summary="Identity, sections, topics and unverified suggestions (page text via /pages)")
def get_extraction(manual_id: int = Path(ge=1), database: Database = Depends(get_database),
                   settings: Settings = Depends(get_settings)) -> Any:
    manual = _manual(database, manual_id)
    data = mp.extraction(_store(settings), manual)
    if data is None:
        raise ApiError(status_code=HTTPStatus.NOT_FOUND, code="not_found", message="the manual has not been processed")
    return {**{k: v for k, v in data.items() if k != "pages"},
            "pages": [{k: p[k] for k in ("page", "chars", "text_sha256", "error")} for p in data["pages"]]}


@router.get("/game-manuals/{manual_id}/pages", responses=_errors("invalid_input", "not_found"), summary="Extracted page text (at most 25 pages)")
def get_pages(manual_id: int = Path(ge=1), first: int = Query(ge=1), last: int = Query(ge=1),
              database: Database = Depends(get_database), settings: Settings = Depends(get_settings)) -> Any:
    if last < first or last - first + 1 > MAX_PAGES_PER_REQUEST:
        raise ApiError(status_code=HTTPStatus.UNPROCESSABLE_ENTITY, code="invalid_input",
                       message=f"request 1 to {MAX_PAGES_PER_REQUEST} pages, first <= last")
    return _call(mp.pages, _store(settings), _manual(database, manual_id), first, last)


# --- structure, search, revisions and the GameSpec worksheet (2026-11-28) ----------------------------------------

RULE_ID_PATTERN = r"^[A-Za-z]{1,2}\d{3}$"


def _structure(database: Database, settings: Settings, manual_id: int) -> dict[str, Any]:
    """The structure built for this upload's own season, or a 409 that says why there is none."""
    manual = _manual(database, manual_id)
    state, built = mst.structure_state(_store(settings), manual)
    if state == "structured":
        return built
    messages = {
        "structuring": "the manual is being structured now; check again shortly",
        "wrong_season": f"this file was processed as the {(built or {}).get('season')} manual, not {manual['season']}; "
                        "its rules are never served as this season's: upload the season's own manual",
        "not_structured": "the manual has not been structured yet (POST .../structure after processing)"}
    raise ApiError(status_code=HTTPStatus.CONFLICT, code=state, message=messages[state])


@router.post("/game-manuals/{manual_id}/structure",
             responses=_errors("not_found", "not_processed", "hash_mismatch", "storage_integrity", "structuring",
                               "wrong_season", write=True),
             summary="Structure a processed manual: rules, scoring tables, conflicts (idempotent, write-once)")
def post_structure(manual_id: int = Path(ge=1), database: Database = Depends(get_database),
                   settings: Settings = Depends(get_settings), writer: Writer = Depends(require_platform_writer)) -> Any:
    return mst.summary(_call(mst.ensure_structure, database, _store(settings), manual_id))


@router.get("/game-manuals/{manual_id}/structure", responses=_errors("not_found", "not_structured", "structuring", "wrong_season"),
            summary="The structure's summary: document version, rule families, tables, conflicts, checks")
def get_structure(manual_id: int = Path(ge=1), database: Database = Depends(get_database),
                  settings: Settings = Depends(get_settings)) -> Any:
    built = _structure(database, settings, manual_id)
    extraction = mp.extraction(_store(settings), _manual(database, manual_id)) or {"pages": []}
    return {**mst.summary(built), "conflict_list": built["conflicts"],
            "rule_check": gv.rule_check(built, extraction),
            "ocr_stage": mo.state(_store(settings), _manual(database, manual_id), built)}


@router.post("/game-manuals/{manual_id}/ocr", status_code=HTTPStatus.ACCEPTED,
             responses=_errors("not_found", "not_structured", "structuring", "wrong_season", "ocr_running", write=True),
             summary="Read a structured manual's image-only pages and figures with OCR (runs after the response)")
def post_ocr(background: BackgroundTasks, manual_id: int = Path(ge=1), database: Database = Depends(get_database),
             settings: Settings = Depends(get_settings), writer: Writer = Depends(require_platform_writer)) -> Any:
    built = _structure(database, settings, manual_id)
    manual = _manual(database, manual_id)
    state = mo.state(_store(settings), manual, built)
    if state["status"] == "running":
        raise ApiError(status_code=HTTPStatus.CONFLICT, code="ocr_running",
                       message="OCR of this manual is running now; check again shortly")
    if state["complete"]:
        return state  # a complete record is write-once: nothing to run
    background.add_task(_run_ocr, database, _store(settings), manual_id, settings.manual_ocr_budget_seconds)
    return {**state, "status": "running"}


@router.get("/game-manuals/{manual_id}/rules", responses=_errors("not_found", "not_structured", "structuring", "wrong_season"),
            summary="The manual's extracted rules (machine-extracted, unverified)")
def get_rules(manual_id: int = Path(ge=1), family: str | None = Query(default=None, pattern=r"^[A-Za-z]{1,2}$"),
              flagged: bool = Query(default=False), database: Database = Depends(get_database),
              settings: Settings = Depends(get_settings)) -> Any:
    built = _structure(database, settings, manual_id)
    rules = [r for r in built["rules"] if (family is None or r["family"] == family.upper())
             and (not flagged or set(r["flags"]) - {"spans_pages"})]
    return {"manual_id": manual_id, "season": built["season"], "count": len(rules), "status": built["status"],
            "rules": [{k: r[k] for k in ("rule_id", "family", "title", "page", "pages", "section", "penalty_terms",
                                         "periods", "references", "referenced_by", "flags", "confidence")}
                      for r in rules]}


@router.get("/game-manuals/{manual_id}/rules/{rule_id}", responses=_errors("not_found", "not_structured", "structuring", "wrong_season"),
            summary="One extracted rule, with its text, violation, relations and page references")
def get_rule(manual_id: int = Path(ge=1), rule_id: str = Path(pattern=RULE_ID_PATTERN),
             database: Database = Depends(get_database), settings: Settings = Depends(get_settings)) -> Any:
    built = _structure(database, settings, manual_id)
    rule = next((r for r in built["rules"] if r["rule_id"] == rule_id.upper()), None)
    if rule is None:
        raise ApiError(status_code=HTTPStatus.NOT_FOUND, code="not_found",
                       message=f"manual {manual_id} defines no rule {rule_id.upper()}")
    return {**rule, "manual_id": manual_id, "season": built["season"],
            "document_version": built["document"]["version"]}


@router.get("/game-manuals/{manual_id}/scoring-tables", responses=_errors("not_found", "not_structured", "structuring", "wrong_season"),
            summary="The manual's points tables, value by column, with every flag (machine-extracted, unverified)")
def get_scoring_tables(manual_id: int = Path(ge=1), database: Database = Depends(get_database),
                       settings: Settings = Depends(get_settings)) -> Any:
    built = _structure(database, settings, manual_id)
    return {"manual_id": manual_id, "season": built["season"], "tables": built["scoring_tables"],
            "status": built["status"], "note": built["note"]}


@router.get("/seasons/{season}/manual-documents", responses=_errors(),
            summary="The season's uploaded documents: versions, processing and structuring, which is current")
def get_manual_documents(season: int = Path(ge=1992), database: Database = Depends(get_database),
                         settings: Settings = Depends(get_settings)) -> Any:
    return {"season": season, "documents": _call(msr.season_documents, database, _store(settings), season)}


@router.get("/seasons/{season}/manual-search", responses=_errors("invalid_input", "not_found", "not_structured"),
            summary="Cited evidence from the season's manual: a rule ID, or words (no LLM; one season only)")
def get_manual_search(season: int = Path(ge=1992), q: str = Query(min_length=1, max_length=300),
                      manual_id: int | None = Query(default=None, ge=1), include_history: bool = Query(default=False),
                      limit: int = Query(default=10, ge=1, le=50), database: Database = Depends(get_database),
                      settings: Settings = Depends(get_settings)) -> Any:
    return _call(msr.search, database, _store(settings), season, q, manual_id=manual_id,
                 include_history=include_history, limit=limit)


@router.get("/game-manuals/{old_id}/compare/{new_id}", responses=_errors("not_found", "not_structured", "structuring", "wrong_season"),
            summary="What changed between two structured documents: rules, scoring rows, specs to review")
def get_compare(old_id: int = Path(ge=1), new_id: int = Path(ge=1), database: Database = Depends(get_database),
                settings: Settings = Depends(get_settings)) -> Any:
    return _call(msr.compare, database, _store(settings), old_id, new_id)


@router.get("/game-manuals/{manual_id}/game-spec-worksheet", responses=_errors("not_found", "not_structured", "structuring", "wrong_season"),
            summary="A GameSpec draft prefilled from the manual, every value marked unverified (never saved)")
def get_game_spec_worksheet(manual_id: int = Path(ge=1), database: Database = Depends(get_database),
                            settings: Settings = Depends(get_settings)) -> Any:
    from data.game_spec_worksheet import build_worksheet

    manual = _manual(database, manual_id)
    built = _structure(database, settings, manual_id)
    return build_worksheet(manual, mp.extraction(_store(settings), manual) or {}, built)


# --- automated GameSpec verification (2026-11-28) ---------------------------------------------------------------


class VerifyBody(BaseModel):
    requested_by: str = Field(min_length=1)
    apply_corrections: bool = False


@router.post("/specs/{spec_id}/verification",
             responses=_errors("invalid_input", "not_found", "no_source_manual", "wrong_season", "not_structured",
                               "hash_mismatch", "storage_integrity", write=True),
             summary="Verify a saved spec against its manual (two independent readings; never approves)")
def post_spec_verification(body: VerifyBody, spec_id: int = Path(ge=1), database: Database = Depends(get_database),
                           settings: Settings = Depends(get_settings), writer: Writer = Depends(require_platform_writer)) -> Any:
    return _call(gv.run_verification, database, _store(settings), spec_id, requested_by=writer.actor(body.requested_by),
                 apply_corrections=body.apply_corrections)


@router.get("/specs/{spec_id}/verification", responses=_errors("not_found"),
            summary="A spec version's verification state and latest report")
def get_spec_verification(spec_id: int = Path(ge=1), database: Database = Depends(get_database),
                          settings: Settings = Depends(get_settings)) -> Any:
    return _call(gv.spec_verification, database, _store(settings), spec_id)


@router.get("/seasons/{season}/spec-verification", responses=_errors(),
            summary="Every spec version's state: draft, machine_verified, needs_review, rejected or the review states")
def get_season_spec_states(season: int = Path(ge=1992), database: Database = Depends(get_database),
                           settings: Settings = Depends(get_settings)) -> Any:
    return {"season": season, "versions": _call(gv.season_states, database, _store(settings), season),
            "note": "machine_verified is not approval: only a named reviewer approves a spec, and only an approved "
                    "spec is ever used for scoring."}


# --- season rulesets (P6-M1 data entry and review) ---------------------------------------------------------------


class RulesetDraftBody(BaseModel):
    ruleset_json: dict[str, Any]
    created_by: str = Field(min_length=1)


class RulesetReviewBody(BaseModel):
    reviewer: str = Field(min_length=1)
    approve: bool
    note: str = ""
    reviewer_qualification: str = ""
    checklist: dict[str, bool] | None = None
    verified_sha256: str = ""


@router.get("/rulesets", responses=_errors(), summary="Season ruleset versions (every version is kept)")
def get_rulesets(season: int | None = Query(default=None), database: Database = Depends(get_database)) -> Any:
    return rs.list_rulesets(database, season)


@router.get("/ruleset-review-checklist", responses=_errors(validates_input=False), summary="The P6-M1 pre-approval checklist items (R1-R14)")
def get_checklist() -> Any:
    return {"items": [{"id": i, "title": CHECKLIST_TITLES[i]} for i in rs.REVIEW_CHECKLIST],
            "guide": ".agent/phase6/P6_M1_HUMAN_INPUT_GUIDE.md §5",
            "control": ".agent/phase6/decisions/P6_M1_REVIEW_CONTROL.md",
            "r15": "written by the approval itself: the write-once approval record, committed afterwards"}


@router.get("/rulesets/{ruleset_id}", responses=_errors("not_found"), summary="One ruleset version")
def get_ruleset(ruleset_id: int = Path(ge=1), database: Database = Depends(get_database)) -> Any:
    found = [r for r in rs.list_rulesets(database) if r["id"] == ruleset_id]
    if not found:
        raise ApiError(status_code=HTTPStatus.NOT_FOUND, code="not_found", message=f"no ruleset version {ruleset_id}")
    return found[0]


@router.post("/rulesets", status_code=HTTPStatus.CREATED, responses=_errors("invalid_input", write=True),
             summary="Save a ruleset draft (a new immutable version; schema-validated)")
def post_ruleset(body: RulesetDraftBody, database: Database = Depends(get_database),
                 writer: Writer = Depends(require_platform_writer)) -> Any:
    return _call(rs.save_ruleset_draft, database, body.ruleset_json, created_by=writer.actor(body.created_by))


@router.post("/rulesets/{ruleset_id}/submit", responses=_errors("invalid_state", "not_found", write=True), summary="Submit a draft for review")
def submit_ruleset(ruleset_id: int = Path(ge=1), database: Database = Depends(get_database),
                   writer: Writer = Depends(require_platform_writer)) -> Any:
    return _call(rs.submit_ruleset, database, ruleset_id)


@router.post("/rulesets/{ruleset_id}/review",
             responses=_errors("hash_mismatch", "invalid_input", "invalid_state", "invalid_stored_ruleset", "not_found",
                               "review_incomplete", "unverified_content", write=True),
             summary="Approve (named, qualified reviewer; R1-R14; full sha256) or return with a note")
def review_ruleset(body: RulesetReviewBody, ruleset_id: int = Path(ge=1), database: Database = Depends(get_database),
                   settings: Settings = Depends(get_settings), writer: Writer = Depends(require_platform_writer)) -> Any:
    record_path = None
    if body.approve:  # refuse before approving if the write-once approval record already exists
        record_path = _call(rs.approval_record_path, database, ruleset_id, FsPath(settings.ruleset_approval_record_dir))
    row = _call(rs.review_ruleset, database, ruleset_id, reviewer=writer.actor(body.reviewer), approve=body.approve, note=body.note,
                reviewer_qualification=body.reviewer_qualification, checklist=body.checklist,
                verified_sha256=body.verified_sha256)
    record = _call(rs.write_approval_record, record_path, row) if body.approve else None
    return {"ruleset": row, "approval_record": None if record is None else
            {"path": str(record_path), "record": record, "next_step": "commit the approval record (R15)"}}


@router.get("/seasons/{season}/ruleset-worksheet", responses=_errors("invalid_input", "not_found"),
            summary="A reviewable draft proposal for a new season's ruleset (never saved or approved)")
def get_worksheet(season: int = Path(ge=1992), database: Database = Depends(get_database),
                  settings: Settings = Depends(get_settings)) -> Any:
    from data.ruleset_worksheet import ruleset_worksheet

    return _call(ruleset_worksheet, database, _store(settings), season)


# --- readiness ---------------------------------------------------------------------------------------------------


@router.get("/seasons/{season}/readiness", responses=_errors(), summary="Data coverage, human inputs, the feature map and the task queue")
def get_readiness(request: Request, season: int = Path(ge=1992), database: Database = Depends(get_database),
                  settings: Settings = Depends(get_settings)) -> Any:
    state = request.app.state
    serving = {"ranking_model": getattr(state, "ranking_model", None) is not None,
               "win_prob_model": getattr(state, "win_prob_model", None) is not None,
               "score_rating": getattr(state, "score_rating_model", None) is not None}
    return rd.season_readiness(database, _store(settings), FsPath(settings.phase6_dir), season, serving)
