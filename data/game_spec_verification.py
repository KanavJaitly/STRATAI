"""Automated verification of a saved GameSpec against its official source manual (2026-11-28). No LLM.

**What it does.** For a saved GameSpec version linked to an uploaded manual (`game_spec_versions.manual_id`), it checks
every machine-checkable claim against the manual, using **two independent readings** of the points table:
- **method A**: the structure stage's reading from the PDF's text positions (`data.manual_structure`);
- **method B**: a separate re-read of the table page's layout-mode text (pypdf `extraction_mode="layout"`): a
  different text path, with values taken in printed order.

A value is verified only when the spec, method A and method B agree. When the methods disagree, the item is
`ambiguous` (needs review), never silently resolved.

**What it checks:**
- each scoring action: its name is found in the table (method A row), its points equal the table value in its
  period's column, method B sees the same number on that row, and its `manual_section` cites a section or table that
  exists in the manual (not a worksheet marker);
- each ranking-point rule: its points equal the table's, and every number in its description (a threshold) is printed
  on that row;
- the match lengths, against the period-length sentences found in the manual;
- the season and the manual version;
- conditions printed on a row (caps such as "(2 ROBOTS max in AUTO)"), and table cells printed as text rather than a
  number (2023's co-op bonus lowers a ranking-point threshold that way), which the frozen GameSpec cannot hold, are
  listed as missing information for the season scoring configuration, with their page. They are listed, not
  blocking: the reviewer sees them on every report.

**What it never does:**
- **approve.** `machine_verified` means the machine-checkable claims agree with the manual. It is distinct from
  `approved`, which only a named reviewer gives (`data.human_inputs.review_spec`). Approval is not blocked or granted
  by this module.
- **guess.** A correction is proposed only when the spec's value differs from a value both methods read identically,
  and is applied only on request, as a **new draft version** (`based_on_id` the checked one), with the correction
  recorded in the report. The checked version is never changed.

**Verification states** (`verification_state`), derived, so the frozen `game_spec_versions` statuses are unchanged:
- `draft`: saved, never verified (or edited since);
- `machine_verified`: the latest report for exactly this content found every checkable item in agreement;
- `needs_review`: a report found a discrepancy, an ambiguity, missing evidence or a remaining marker;
- `rejected`: a reviewer returned it for changes;
- `awaiting_review`, `approved`, `superseded`: the existing human workflow states.

Reports are write-once and deterministic, under
`<artifact_store_dir>/gamespec_verification/spec-<id>/<spec sha256>/<manual sha256>/<verifier>--<structure stage>/`,
with every run (who asked, the result, any correction applied and the draft it created) appended to `runs.jsonl` there.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from data import durable_store
from data import manual_processing as mp
from data import manual_structure as ms
from data.game_spec import GameSpec
from data.game_spec_worksheet import MARKER, has_marker

VERIFIER_VERSION = "gamespec-verify-v1"
PERIOD_COLUMNS = {"auto": ("AUTO",), "teleop": ("TELEOP",), "endgame": ("ENDGAME", "TELEOP")}
RP_COLUMNS = ("RANKING_POINTS", "QUAL")
TOKEN = re.compile(r"[a-z0-9]+")
NAME_MATCH = 0.6  # the share of a row label's words the spec's name must contain
STOP = frozenset({"the", "a", "an", "in", "on", "of", "to", "and", "or", "each", "per", "is", "at", "by", "with"})


class VerificationError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _words(text: str) -> set[str]:
    return {t for t in TOKEN.findall((text or "").lower()) if t not in STOP}


def _similarity(name: str, label: str) -> float:
    label_words, name_words = _words(label), _words(name)
    if not label_words or not name_words:
        return 0.0
    return len(label_words & name_words) / max(len(label_words), len(name_words))


def _numbers(text: str) -> list[float]:
    return [float(n) for n in re.findall(r"(?<![\w.])(\d+(?:\.\d+)?)(?![\w.])", text or "")]


# --- method B: an independent re-read of the table page ------------------------------------------------------------


def layout_lines(content: bytes, page: int) -> list[dict[str, Any]]:
    """The table page re-read in layout mode: each line's label words and its numbers in printed order."""
    reader = mp._open_pdf(content)  # noqa: SLF001 -- the guarded opener
    text = reader.pages[page - 1].extract_text(extraction_mode="layout") or ""
    parsed = []
    for line in text.splitlines():
        chunks = [c.strip() for c in re.split(r"\s{2,}", line) if c.strip()]
        numbers = [float(c) for c in chunks if re.fullmatch(r"\d+(?:\.\d+)?", c)]
        label = " ".join(c for c in chunks if not re.fullmatch(r"\d+(?:\.\d+)?|-", c))
        if label or numbers:
            parsed.append({"label": label, "numbers": numbers, "raw": " ".join(line.split())})
        # Layout mode can print two table rows on one line ("ALGAE scored in PROCESSOR 6 6 scored in NET 4 4", 2025):
        # each run of label text with the numbers that follow it is also offered as its own row.
        segments: list[dict[str, Any]] = []
        for chunk in chunks:
            if re.fullmatch(r"\d+(?:\.\d+)?", chunk):
                if segments:
                    segments[-1]["numbers"].append(float(chunk))
            elif chunk != "-":
                if not segments or segments[-1]["numbers"]:
                    segments.append({"label": chunk, "numbers": []})
                else:
                    segments[-1]["label"] += " " + chunk
        if len([s for s in segments if s["numbers"]]) > 1:
            parsed.extend({**s, "raw": " ".join(line.split())} for s in segments if s["numbers"])
    # A row's label can span the lines around its values (2023's table): each line carrying numbers also offers the
    # label of its neighbours, so the row can be matched; its numbers stay its own line's.
    out = []
    for index, line in enumerate(parsed):
        out.append(line)
        if line["numbers"]:
            around = " ".join(p["label"] for p in parsed[max(0, index - 2):index + 3] if not p["numbers"] or p is line)
            out.append({**line, "label": around})
    return out


def _best(name: str, candidates: list[dict[str, Any]], key) -> tuple[dict[str, Any] | None, float]:
    scored = sorted(((_similarity(name, key(c)), i) for i, c in enumerate(candidates)), reverse=True)
    if not scored or scored[0][0] <= 0:
        return None, 0.0
    return candidates[scored[0][1]], scored[0][0]


# --- the checks ----------------------------------------------------------------------------------------------------


def _section_exists(citation: str, built: dict[str, Any], sections: set[str]) -> bool:
    tables = {t["table"] for t in built["scoring_tables"]}
    table = re.search(r"Table\s+(\d{1,2}-\d{1,2})", citation or "")
    if table:
        return table.group(1) in tables
    numbers = re.findall(r"\b(\d{1,2}(?:\.\d{1,2}){0,3})\b", citation or "")
    return any(n in sections for n in numbers)


def _rows(built: dict[str, Any]) -> list[dict[str, Any]]:
    return [{**row, "table": t["table"], "table_page": t["page"]} for t in built["scoring_tables"] for row in t["rows"]]


def _row_label(row: dict[str, Any]) -> str:
    return " ".join(filter(None, [row.get("group"), row["label"]]))


def verify_spec(spec: GameSpec | dict[str, Any], manual: dict[str, Any], built: dict[str, Any],
                extraction: dict[str, Any], content: bytes) -> dict[str, Any]:
    """The verification report for one spec against one manual (pure; deterministic for the same inputs)."""
    data = spec.model_dump(mode="json") if isinstance(spec, GameSpec) else spec
    rows = _rows(built)
    sections = {s["number"] for s in extraction.get("sections", [])} | {
        r["section"]["number"] for r in built["rules"] if r["section"]["number"]}
    layout_cache: dict[int, list[dict[str, Any]]] = {}

    def layout(page: int) -> list[dict[str, Any]]:
        if page not in layout_cache:
            layout_cache[page] = layout_lines(content, page)
        return layout_cache[page]

    verified, discrepancies, missing, ambiguous, unsupported = [], [], [], [], []
    corrections: list[dict[str, Any]] = []
    if data.get("season") != manual["season"]:
        discrepancies.append({"item": "season", "spec": data.get("season"), "source": manual["season"],
                              "correction": None, "note": "the spec and its manual are for different seasons"})
    else:
        verified.append({"item": "season", "value": manual["season"]})
    document = built.get("document") or {}
    version = (data.get("source") or {}).get("manual_version")
    known_versions = {v for v in [document.get("version")] if v} | {
        s["version"] for s in (document.get("section_versions") or {}).values()}
    if version and MARKER.casefold() in str(version).casefold():
        missing.append({"item": "source.manual_version", "note": "still a worksheet marker"})
    elif document.get("version") and version == document["version"]:
        verified.append({"item": "source.manual_version", "value": version})
    elif version in known_versions:
        ambiguous.append({"item": "source.manual_version", "spec": version,
                          "note": "matches one section's revision; the manual stamps sections separately"})
    else:
        ambiguous.append({"item": "source.manual_version", "spec": version, "source": document.get("version"),
                          "source_section_versions": sorted(known_versions),
                          "note": "the stated version is not printed in the manual's footers"})
    for index, action in enumerate(data.get("scoring_actions", [])):
        where = f"scoring_actions[{index}] {action.get('action_id')}"
        row, score = _best(action.get("name", ""), rows, _row_label)
        if row is None or score < NAME_MATCH:
            missing.append({"item": where, "name": action.get("name"),
                            "note": "no row of the manual's points table matches this action's name"})
            continue
        source = {"table": row["table"], "page": row["page"], "row": _row_label(row), "match": round(score, 2)}
        for condition in row.get("conditions", []):
            missing.append({"item": where, "condition": condition, **source,
                            "note": "a condition printed on the row; the GameSpec cannot hold it, so the season "
                                    "scoring configuration must (with this citation)"})
        citation = action.get("manual_section", "")
        if MARKER.casefold() in citation.casefold():
            missing.append({"item": f"{where}.manual_section", **source, "note": "still a worksheet marker"})
        elif not _section_exists(citation, built, sections):
            discrepancies.append({"item": f"{where}.manual_section", "spec": citation, **source, "correction": None,
                                  "note": "the cited section or table is not found in the manual"})
        if set(row["flags"]) & ms.UNCERTAIN_ROW_FLAGS or row["unassigned_values"]:
            ambiguous.append({"item": f"{where}.points", "spec": action.get("points"), **source,
                              "flags": row["flags"], "unassigned_values": row["unassigned_values"],
                              "note": "the table reader could not place this row's values reliably; check the page"})
            continue
        columns = PERIOD_COLUMNS.get(action.get("period"), ())
        value_a = next((row["values"][c] for c in columns if c in row["values"]), "absent")
        line, line_score = _best(_row_label(row), layout(row["page"]), lambda l: l["label"])
        numbers_b = line["numbers"] if line is not None and line_score >= NAME_MATCH else None
        points = action.get("points")
        if value_a == "absent" or value_a is None:
            ambiguous.append({"item": f"{where}.points", "spec": points, **source, "source_values": row["values"],
                              "note": f"the row has no value in the {action.get('period')} column; check the "
                                      "period (ENDGAME actions are often printed under TELEOP)"})
        elif numbers_b is None:
            ambiguous.append({"item": f"{where}.points", "spec": points, "method_a": value_a, **source,
                              "note": "the independent re-read could not find this row; check the page"})
        elif points == value_a and float(value_a) in numbers_b:
            verified.append({"item": f"{where}.points", "value": points, **source, "method_b_numbers": numbers_b})
        elif points != value_a and float(value_a) in numbers_b and (points is None or float(points) not in numbers_b):
            correction = {"path": ["scoring_actions", index, "points"], "from": points, "to": value_a}
            corrections.append(correction)
            discrepancies.append({"item": f"{where}.points", "spec": points, "source": value_a, **source,
                                  "method_b_numbers": numbers_b, "correction": correction,
                                  "note": "both readings of the table give the source value"})
        else:
            ambiguous.append({"item": f"{where}.points", "spec": points, "method_a": value_a,
                              "method_b_numbers": numbers_b, **source,
                              "note": "the two readings of the table do not agree with each other and the spec"})
        if action.get("period") == "endgame" and "ENDGAME" not in row["values"]:
            unsupported.append({"item": f"{where}.period", "value": "endgame", **source,
                                "note": "the table prints this under TELEOP; that it is an ENDGAME action is a reading "
                                        "of the manual's definitions, not of the table"})
        for field in ("action_type", "field_element_id"):
            if action.get(field):
                unsupported.append({"item": f"{where}.{field}", "value": action.get(field),
                                    "note": "a classification, not printed in the manual; checked by the reviewer"})
    rp_rows = [r for r in rows if any(c in r["values"] for c in RP_COLUMNS)]
    for index, rule in enumerate(data.get("ranking_point_rules", [])):
        where = f"ranking_point_rules[{index}] {rule.get('rule_id')}"
        row, score = _best(rule.get("description", ""), rp_rows, _row_label)
        if row is None or score < NAME_MATCH / 2:
            missing.append({"item": where, "note": "no ranking-point row of the table matches this description"})
            continue
        source = {"table": row["table"], "page": row["page"], "row": _row_label(row)}
        value = next((row["values"][c] for c in RP_COLUMNS if c in row["values"]), None)
        if value == rule.get("ranking_points"):
            verified.append({"item": f"{where}.ranking_points", "value": value, **source})
        else:
            ambiguous.append({"item": f"{where}.ranking_points", "spec": rule.get("ranking_points"), "source": value,
                              **source, "note": "differs from the table's ranking-point value"})
        printed = set(_numbers(_row_label(row)))
        for threshold in _numbers(rule.get("description", "")):
            entry = {"item": f"{where}.threshold", "value": threshold, **source}
            (verified if threshold in printed else ambiguous).append(
                entry if threshold in printed else {**entry, "note": "this number is not printed on the row"})
        if MARKER.casefold() in rule.get("manual_section", "").casefold():
            missing.append({"item": f"{where}.manual_section", "note": "still a worksheet marker"})
    for table in built["scoring_tables"]:
        for cell in table.get("text_cells", []):
            missing.append({"item": f"table {table['table']} text cell", "text_cell": cell["text"],
                            "table": table["table"], "page": cell["page"],
                            "note": "a cell printed as text, not a number, which may change a value or a threshold; "
                                    "the GameSpec cannot hold it, so the reviewer checks it and the season scoring "
                                    "configuration records it (with this citation)"})
    suggestions = extraction.get("suggestions", [])
    for field, rules in (("auto_seconds", ("auto_seconds",)), ("teleop_seconds", ("teleop_seconds", "teleop_minutes"))):
        value = (data.get("match_length") or {}).get(field)
        found = sorted({s["value"] for s in suggestions if s["rule"] in rules and isinstance(s["value"], int)})
        pages = sorted({s["page"] for s in suggestions if s["rule"] in rules})
        item = {"item": f"match_length.{field}", "spec": value, "source_candidates": found, "pages": pages}
        if value is None:
            missing.append({**item, "note": "not entered"})
        elif value in found:
            verified.append(item)
        elif not found:
            ambiguous.append({**item, "note": "the manual's period sentences were not recognized; check by hand"})
        else:
            ambiguous.append({**item, "note": "differs from every period length read from the manual"})
    if (data.get("match_length") or {}).get("endgame_seconds") is not None:
        unsupported.append({"item": "match_length.endgame_seconds", "note": "not extracted; checked by the reviewer"})
    if data.get("field_elements"):
        unsupported.append({"item": "field_elements", "note": "not extracted; checked by the reviewer"})
    markers = has_marker(data)
    blocking = bool(discrepancies or ambiguous or markers or any(
        m for m in missing if "condition" not in m and "text_cell" not in m))
    return {"verifier": VERIFIER_VERSION, "manual_id": manual["id"], "manual_sha256": manual["content_sha256"],
            "season": manual["season"], "structure_stage": built.get("stage_version"),
            "result": "needs_review" if blocking else "machine_verified",
            "counts": {"verified": len(verified), "discrepancies": len(discrepancies), "missing": len(missing),
                       "ambiguous": len(ambiguous), "unsupported_interpretations": len(unsupported)},
            "verified": verified, "discrepancies": discrepancies, "missing": missing, "ambiguous": ambiguous,
            "unsupported_interpretations": unsupported, "recommended_corrections": corrections,
            "markers_remaining": markers,
            "note": "Deterministic checks against the manual's own text, by two independent readings of its points "
                    "table. machine_verified is not approval: only a named reviewer approves a GameSpec."}


def rule_check(built: dict[str, Any], extraction: dict[str, Any]) -> dict[str, Any]:
    """Each extracted rule re-checked against the raw page text (no boilerplate filtering): its ID on its page, the
    start of its text on one of its pages, and its references defined."""
    pages = {p["page"]: " ".join(p["text"].split()) for p in extraction["pages"]}
    defined = {r["rule_id"] for r in built["rules"]}
    problems = []
    for rule in built["rules"]:
        text = " ".join(" ".join(filter(None, [rule["title"], rule["text"]])).split())[:60]
        if rule["rule_id"] not in pages.get(rule["page"], ""):
            problems.append({"rule_id": rule["rule_id"], "page": rule["page"], "problem": "id_not_on_page"})
        if text and not any(text[:40] in pages.get(p, "") for p in rule["pages"]):
            problems.append({"rule_id": rule["rule_id"], "page": rule["page"], "problem": "text_not_on_pages"})
        for ref in rule["references"]:
            if ref not in defined:
                problems.append({"rule_id": rule["rule_id"], "reference": ref, "problem": "undefined_reference"})
    return {"rules": len(built["rules"]), "verified": len(built["rules"]) - len({p["rule_id"] for p in problems}),
            "problems": problems}


# --- storage, states and the workflow ------------------------------------------------------------------------------


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, indent=1, sort_keys=True, ensure_ascii=False, default=str) + "\n").encode("utf-8")


def report_dir(store_dir: Path, spec_id: int, spec_sha256: str, manual_sha256: str) -> Path:
    """Where one spec version's report against one manual lives. Keyed by the version's id as well as its content, so
    two versions with identical content (a re-save) each keep their own write-once report, and by the verifier and
    structure stage versions, so a later verifier or structure stage never collides with an earlier report."""
    if not isinstance(spec_id, int) or isinstance(spec_id, bool) or spec_id < 1:
        raise VerificationError("invalid_input", "a spec version is named by its positive integer id")
    if not re.fullmatch(r"[0-9a-f]{64}", spec_sha256 or "") or not re.fullmatch(r"[0-9a-f]{64}", manual_sha256 or ""):
        raise VerificationError("invalid_input", "a spec and a manual are named by their full sha256")
    return (Path(store_dir) / "gamespec_verification" / f"spec-{spec_id}" / spec_sha256 / manual_sha256
            / f"{VERIFIER_VERSION}--{ms.STAGE_VERSION}")


def _content_sha(row: dict[str, Any]) -> str:
    """The spec's content hash: its recorded spec_sha256 when complete, else the hash of its stored JSON."""
    if row.get("spec_sha256"):
        return row["spec_sha256"]
    return hashlib.sha256(json.dumps(row["spec_json"], sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def stored_report(store_dir: Path, row: dict[str, Any], manual: dict[str, Any] | None) -> dict[str, Any] | None:
    if manual is None:
        return None
    path = report_dir(store_dir, row["id"], _content_sha(row), manual["content_sha256"]) / "report.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def verification_state(row: dict[str, Any], report: dict[str, Any] | None) -> str:
    """The spec version's state, from its human-workflow status and its latest verification report."""
    status = row["status"]
    if status in ("approved", "superseded", "awaiting_review"):
        return status
    if row.get("reviewed_by") and row.get("review_note"):
        return "rejected"
    if report is None:
        return "draft"
    return report["result"]


def _write_once(path: Path, content: bytes) -> None:
    if path.exists():
        if path.read_bytes() != content:
            raise VerificationError("storage_integrity", f"{path.name} exists with different content: write-once")
        durable_store.persisted(path)  # already local: make sure the durable copy exists too
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_bytes(content)
    try:
        if path.exists():
            raise FileExistsError
        os.replace(temporary, path)
    except (FileExistsError, PermissionError):
        temporary.unlink(missing_ok=True)
        if path.read_bytes() != content:
            raise VerificationError("storage_integrity", f"{path.name} exists with different content") from None
    durable_store.persisted(path)


def _spec_row(database, spec_id: int) -> dict[str, Any]:
    with database.cursor() as cursor:
        cursor.execute("SELECT * FROM game_spec_versions WHERE id = %s", (spec_id,))
        row = cursor.fetchone()
        columns = [d[0] for d in cursor.description]
    if row is None:
        raise VerificationError("not_found", f"no spec version {spec_id}")
    return dict(zip(columns, row))


def _earlier_correction(database, runs: Path) -> dict[str, Any] | None:
    """The corrected draft an earlier run of this same report already saved, if any (read from the run log)."""
    if not runs.exists():
        return None
    for line in reversed(runs.read_text(encoding="utf-8").splitlines()):
        entry = json.loads(line)
        if entry.get("corrected_spec_id"):
            return _spec_row(database, int(entry["corrected_spec_id"]))
    return None


def run_verification(database, store_dir: Path, spec_id: int, *, requested_by: str,
                     apply_corrections: bool = False) -> dict[str, Any]:
    """Verify a saved spec version against its linked manual and store the report (write-once). With
    `apply_corrections`, the unambiguous corrections are saved as a NEW draft version; the checked one is unchanged."""
    if not (requested_by or "").strip():
        raise VerificationError("invalid_input", "requested_by must name the person requesting the verification")
    row = _spec_row(database, spec_id)
    if row["manual_id"] is None:
        raise VerificationError("no_source_manual", "the spec is not linked to an uploaded manual; save it with the "
                                                    "manual it was entered from")
    manual = mp.manual_meta(database, row["manual_id"])
    if manual["season"] != row["season"]:
        raise VerificationError("wrong_season", "the linked manual is another season's")
    built = ms.season_structure(store_dir, manual)
    extraction = mp.extraction(store_dir, manual)
    if built is None or extraction is None:
        raise VerificationError("not_structured", "the linked manual has not been processed and structured")
    content = mp._manual_content(database, manual["id"])  # noqa: SLF001 -- fail-closed sha256 check
    report = verify_spec(row["spec_json"], manual, built, extraction, content)
    report = {**report, "spec_id": spec_id, "spec_version": row["version"], "spec_sha256": _content_sha(row),
              "rule_check": rule_check(built, extraction)}
    directory = report_dir(store_dir, spec_id, report["spec_sha256"], manual["content_sha256"])
    _write_once(directory / "report.json", _canonical(report))
    corrected = None
    earlier = _earlier_correction(database, directory / "runs.jsonl") if apply_corrections else None
    if earlier is not None:
        corrected = earlier  # the same report's corrections were already saved: never a duplicate draft
    elif apply_corrections and report["recommended_corrections"]:
        from data.human_inputs import save_spec_draft

        spec_json = json.loads(json.dumps(row["spec_json"]))
        for correction in report["recommended_corrections"]:
            target = spec_json
            *path, last = correction["path"]
            for key in path:
                target = target[key]
            target[last] = correction["to"]
        corrected = save_spec_draft(database, season=row["season"], spec_json=spec_json,
                                    created_by=f"{requested_by.strip()} (automatic correction, {VERIFIER_VERSION})",
                                    manual_id=manual["id"], based_on_id=spec_id)
    with (directory / "runs.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(), "requested_by": requested_by.strip(),
                                 "spec_id": spec_id, "result": report["result"],
                                 "corrections_applied": [] if corrected is None or earlier is not None
                                 else report["recommended_corrections"],
                                 "corrected_spec_id": None if corrected is None else corrected["id"],
                                 "reused_earlier_correction": earlier is not None}) + "\n")
    durable_store.appended(directory / "runs.jsonl")
    return {"spec_id": spec_id, "state": verification_state(row, report), "report": report,
            "corrected_spec": None if corrected is None else {"id": corrected["id"], "version": corrected["version"],
                                                              "state": "draft"}}


def spec_verification(database, store_dir: Path, spec_id: int) -> dict[str, Any]:
    """The spec version's state and its stored report (None before the first verification)."""
    row = _spec_row(database, spec_id)
    manual = None if row["manual_id"] is None else mp.manual_meta(database, row["manual_id"])
    report = stored_report(store_dir, row, manual)
    return {"spec_id": spec_id, "version": row["version"], "status": row["status"],
            "state": verification_state(row, report), "manual_id": row["manual_id"], "report": report}


def season_states(database, store_dir: Path, season: int) -> list[dict[str, Any]]:
    from data.human_inputs import list_specs

    out = []
    for row in list_specs(database, season):
        manual = None if row["manual_id"] is None else mp.manual_meta(database, row["manual_id"])
        report = stored_report(store_dir, row, manual)
        out.append({"spec_id": row["id"], "version": row["version"], "status": row["status"],
                    "state": verification_state(row, report),
                    "counts": None if report is None else report["counts"]})
    return out


__all__ = ["VERIFIER_VERSION", "VerificationError", "layout_lines", "rule_check", "run_verification", "season_states",
           "spec_verification", "verification_state", "verify_spec"]
