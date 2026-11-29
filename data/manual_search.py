"""Game Manual search, revision listing and revision comparison (2026-11-28). No LLM; read-only.

Built on the write-once artifacts of `data.manual_processing` (page text) and `data.manual_structure` (rules and
scoring tables). Nothing here writes or approves anything.

**Search** (`search`) answers one season at a time, so a 2026 rule can never be returned for a 2027 question:
- **A rule ID** ("G301", any case) is looked up exactly, with what it references and what references it.
- **Words** are ranked with BM25 over the rules and the manual's page passages. A query whose meaningful words match
  nothing, or match only weakly, returns `insufficient_evidence` instead of a guess.

Every result cites the manual (id, file, sha256, detected version), the page, the section and, for a rule, the rule
ID. Evidence types are labelled:
- `manual_text`: the manual's extracted text;
- `rule_text`: a rule's extracted text;
- `machine_interpretation_unverified`: modality, penalties, references;
- `ocr_text_unverified`: text the OCR stage (data/manual_ocr.py) read from an image-only page or a figure.

**Coverage** is stated on every answer, so a manual is never presented as fully searchable when it is not:
- `coverage.unsearchable_pages` names each page whose text could not be read: an image-only page OCR has not read, or
  a page whose text extraction failed. Blank pages hold nothing and are listed separately (`blank_pages`), never as
  unsearched.
- `coverage.figures_searched` says whether OCR has read every figure, and the note says what was searched.

Nothing is paraphrased and no answer is composed. The text of an uploaded manual is data and is never executed: no
component reads it as instructions.

**Revisions** (`season_documents`) list a season's uploaded documents. The most recently uploaded, successfully
structured game manual is `current`; the others are `historical_revision`, and searchable only on request.

**Comparison** (`compare`) diffs two structured documents:
- rules added, removed or changed (title, text, violation, penalties, references);
- scoring-table rows added, removed or with changed values;
- the game specs drafted from the older document, which may need review.
"""

from __future__ import annotations

import difflib
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

from data import manual_ocr as mo
from data import manual_processing as mp
from data import manual_structure as ms

RULE_ID_QUERY = re.compile(r"^\s*([A-Za-z]{1,2})(\d{3})\s*$")
TOKEN = re.compile(r"[a-z0-9]+")
STOPWORDS = frozenset("a an and are as at be by can do does for from how i if in is it its many may much of on or "
                      "the their there this to what when where which who will with".split())
BM25_K1, BM25_B = 1.4, 0.75
MIN_RELATIVE_SCORE = 0.25  # results below this share of the best score are dropped
MIN_MATCHED_SHARE = 0.5  # at least this share of the query's meaningful words must appear in a result
PASSAGE_CHARS = 700


class SearchError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _tokens(text: str) -> list[str]:
    return [t for t in TOKEN.findall(text.lower()) if t not in STOPWORDS]


# --- the season's documents ----------------------------------------------------------------------------------------


def season_documents(database, store_dir: Path, season: int) -> list[dict[str, Any]]:
    """Every uploaded document of the season with its processing and structuring state, newest upload first."""
    from data.human_inputs import list_manuals

    out = []
    for manual in sorted(list_manuals(database, season), key=lambda m: (m["uploaded_at"], m["id"]), reverse=True):
        try:
            processing = processing_status(store_dir, manual)
            built = ms.season_structure(store_dir, manual)
            mismatch = processing["status"] == "wrong_season"
        except (ValueError, OSError) as exc:  # a damaged ledger file is reported per document, never a 500
            processing, built, mismatch = {"status": "ledger_unreadable", "error": str(exc)}, None, False
        document = (built or {}).get("document") or {}
        coverage = _coverage(store_dir, manual, built) if built is not None and not mismatch else None
        out.append({"manual_id": manual["id"], "season": manual["season"], "game_name": manual["game_name"],
                    "filename": manual["filename"], "content_sha256": manual["content_sha256"],
                    "uploaded_at": manual["uploaded_at"], "uploaded_by": manual["uploaded_by"],
                    "processing_status": processing["status"], "structured": built is not None and not mismatch,
                    "document_type": document.get("document_type"), "version": document.get("version"),
                    "section_versions": document.get("section_versions") or {},
                    "rules": len((built or {}).get("rules", [])),
                    "scoring_tables": len((built or {}).get("scoring_tables", [])),
                    "conflicts": len((built or {}).get("conflicts", [])), "coverage": coverage})
    current = next((d for d in out if d["structured"] and d["document_type"] == "game_manual"), None) or \
        next((d for d in out if d["structured"]), None)
    for document in out:
        document["revision_status"] = ("current" if current is not None and document is current
                                       else "historical_revision" if document["structured"] else "not_structured")
    # A later upload that is not (yet) structured, or not recognized as a game manual, is named on every answer, so the
    # earlier revision is never presented as the latest without a warning (review finding, 2026-11-28).
    newer = [] if current is None else [d for d in out[:out.index(current)]
                                        if d["processing_status"] not in ("wrong_season",)]
    for document in out:
        document["newer_uploads_not_current"] = [{"manual_id": d["manual_id"], "filename": d["filename"],
                                                  "processing_status": d["processing_status"],
                                                  "structured": d["structured"], "document_type": d["document_type"]}
                                                 for d in newer] if document is current else []
    return out


FIGURE_NOTE = ("Text inside figures is not searched: OCR has not read this manual's figures.")
FIGURE_NOTE_OCR = ("Text inside figures was read by OCR and is searched, labelled unverified (figures repeated on many "
                   "pages, such as banners, are skipped).")
FIGURE_NOTE_PARTIAL = ("OCR has read only some of this manual's figures so far; the rest are not searched.")
MIN_OCR_PASSAGE_CHARS = 12  # figure labels are short ("CORAL STATION BARGE PROCESSOR")


def _coverage(store_dir: Path, manual: dict[str, Any], built: dict[str, Any]) -> dict[str, Any]:
    """Which of the document's pages were searchable. Blank pages hold nothing and are never counted as unsearched;
    an image-only page is unsearched until OCR has read text from it; a page whose text extraction failed is too."""
    pages_block = built.get("ocr") or {}
    ocr = mo.state(store_dir, manual, built)
    extraction = mp.extraction(store_dir, manual) or {"pages": []}
    failed = {p["page"] for p in extraction["pages"] if p.get("error")}
    return {"pages": len(extraction["pages"]), "blank_pages": list(pages_block.get("blank_pages", [])),
            "image_only_pages": list(pages_block.get("image_only_pages", [])), "ocr_status": ocr["status"],
            "ocr_complete": ocr["complete"], "figures_read": ocr["figures_read"],
            "figures_with_text": ocr["figures_with_text"],
            "unsearchable_pages": sorted(set(ocr["unprocessed_pages"]) | failed)}


def processing_status(store_dir: Path, manual: dict[str, Any]) -> dict[str, Any]:
    """v1's processing status, corrected for one case v1 cannot see: its ledger is keyed by the file's sha256 alone,
    so the same PDF uploaded under a second season finds the first season's finished report. That row is reported
    `wrong_season`, never `succeeded` (review finding, 2026-11-28; data/manual_processing.py itself is unchanged)."""
    state = mp.status(store_dir, manual)
    report = state.get("report")
    if report is not None and report.get("season") != manual["season"]:
        return {**state, "status": "wrong_season", "retry_allowed": False,
                "season_mismatch": {"declared_season": manual["season"], "processed_as_season": report.get("season"),
                                    "note": "this file was processed as another season's manual; upload the season's "
                                            "own manual"}}
    return state


def _target_documents(database, store_dir: Path, season: int, manual_id: int | None,
                      include_history: bool) -> list[dict[str, Any]]:
    documents = season_documents(database, store_dir, season)
    if manual_id is not None:
        chosen = [d for d in documents if d["manual_id"] == manual_id]
        if not chosen:
            raise SearchError("not_found", f"manual {manual_id} is not a {season} document")
        if not chosen[0]["structured"]:
            raise SearchError("not_structured", f"manual {manual_id} has not been structured yet")
        return chosen
    structured = [d for d in documents if d["structured"]]
    return structured if include_history else [d for d in structured if d["revision_status"] == "current"]


# --- search --------------------------------------------------------------------------------------------------------


def _citation(document: dict[str, Any], page: int | None, section: dict[str, Any] | None,
              rule_id: str | None) -> dict[str, Any]:
    return {"manual_id": document["manual_id"], "season": document["season"], "game_name": document["game_name"],
            "filename": document["filename"], "content_sha256": document["content_sha256"],
            "document_version": document["version"], "revision_status": document["revision_status"],
            "page": page, "section": section, "rule_id": rule_id}


def _rule_result(document: dict[str, Any], rule: dict[str, Any], score: float | None) -> dict[str, Any]:
    text = " ".join(filter(None, [rule["title"], rule["text"]]))
    return {"kind": "rule", "score": score, "evidence_type": "rule_text",
            "citation": _citation(document, rule["page"], rule["section"], rule["rule_id"]),
            "rule_id": rule["rule_id"], "title": rule["title"], "passage": text[:PASSAGE_CHARS],
            "violation": rule["violation"], "pages": rule["pages"],
            "confidence": rule["confidence"], "flags": rule["flags"], "conflicted": rule.get("conflicted", False),
            "other_definition_pages": rule.get("other_definition_pages", []),
            "interpretation": {"evidence_type": "machine_interpretation_unverified", "modality": rule["modality"],
                               "penalty_terms": rule["penalty_terms"], "periods": rule["periods"],
                               "exceptions": rule["exceptions"], "references": rule["references"],
                               "referenced_by": rule["referenced_by"]}}


def _passages(extraction: dict[str, Any], ocr: dict[str, Any] | None = None) -> list[tuple[int, str, str]]:
    """The manual's text in passages (paragraphs, or windows of a long one), each with its evidence type. The OCR
    stage's text (image-only pages and figures) is included, labelled `ocr_text_unverified`."""
    sources = [(page["page"], page["text"], "manual_text", 40) for page in extraction["pages"]]
    sources += [(result["page"], result.get("text") or "", ms.OCR_STATUS, MIN_OCR_PASSAGE_CHARS)
                for result in (ocr or {}).get("results", []) if not result.get("error")]
    out = []
    for number, text, evidence, minimum in sources:
        for paragraph in re.split(r"\n\s*\n", text):
            paragraph = " ".join(paragraph.split())
            for start in range(0, len(paragraph), PASSAGE_CHARS):
                chunk = paragraph[start:start + PASSAGE_CHARS]
                if len(chunk) >= minimum:
                    out.append((number, chunk, evidence))
    return out


def _bm25(documents: list[list[str]], query: list[str]) -> list[float]:
    n = len(documents)
    if not n or not query:
        return [0.0] * n
    average = sum(len(d) for d in documents) / n or 1.0
    frequency = Counter(t for d in documents for t in set(d))
    scores = []
    for document in documents:
        counts = Counter(document)
        score = 0.0
        for term in set(query):
            tf = counts.get(term, 0)
            if not tf:
                continue
            idf = math.log(1 + (n - frequency[term] + 0.5) / (frequency[term] + 0.5))
            score += idf * tf * (BM25_K1 + 1) / (tf + BM25_K1 * (1 - BM25_B + BM25_B * len(document) / average))
        scores.append(score)
    return scores


def _answer_coverage(documents: list[dict[str, Any]]) -> dict[str, Any]:
    covered = [d for d in documents if d.get("coverage")]
    unsearchable = [{"manual_id": d["manual_id"], "filename": d["filename"],
                     "pages": d["coverage"]["unsearchable_pages"], "ocr_status": d["coverage"]["ocr_status"]}
                    for d in covered if d["coverage"]["unsearchable_pages"]]
    figures_read = bool(covered) and all(d["coverage"]["ocr_status"] == "ocr_applied" for d in covered)
    figures_complete = figures_read and all(d["coverage"]["ocr_complete"] for d in covered)
    figure_note = FIGURE_NOTE_OCR if figures_complete else FIGURE_NOTE_PARTIAL if figures_read else FIGURE_NOTE
    return {"fully_searchable": bool(documents) and not unsearchable, "unsearchable_pages": unsearchable,
            "figures_searched": figures_complete,
            "blank_pages": [{"manual_id": d["manual_id"], "pages": d["coverage"]["blank_pages"]}
                            for d in covered if d["coverage"]["blank_pages"]],
            "note": ("Some pages could not be read and were not searched: an answer may be on them. " if unsearchable
                     else "") + figure_note}


def search(database, store_dir: Path, season: int, query: str, *, manual_id: int | None = None,
           include_history: bool = False, limit: int = 10) -> dict[str, Any]:
    """Cited evidence for a question about one season's manual; `insufficient_evidence` when there is none."""
    query = (query or "").strip()
    if not query or len(query) > 300:
        raise SearchError("invalid_input", "a query is 1 to 300 characters")
    documents = _target_documents(database, store_dir, season, manual_id, include_history)
    newer = next((d["newer_uploads_not_current"] for d in documents if d["revision_status"] == "current"), [])
    base = {"season": season, "query": query, "searched": [{k: d[k] for k in ("manual_id", "filename", "version",
                                                                             "revision_status")}
                                                           for d in documents],
            "newer_uploads_not_current": newer, "coverage": _answer_coverage(documents),
            "note": "Evidence from the uploaded manual's extracted text. It is not a ruling: check the cited page. "
                    "Only this season's documents are searched."}
    if not documents:
        return {**base, "answer_status": "no_structured_manual", "results": []}
    rule_query = RULE_ID_QUERY.match(query)
    if rule_query:
        rule_id = rule_query.group(1).upper() + rule_query.group(2)
        results = []
        for document in documents:
            built = ms.structure(store_dir, {"content_sha256": document["content_sha256"]})
            rule = next((r for r in built["rules"] if r["rule_id"] == rule_id), None)
            if rule is not None:
                results.append(_rule_result(document, rule, None))
        return {**base, "answer_status": "found" if results else "insufficient_evidence", "results": results,
                **({} if results else {"reason": f"no document searched defines {rule_id}"})}
    terms = _tokens(query)
    if not terms:
        return {**base, "answer_status": "insufficient_evidence", "results": [],
                "reason": "the query has no searchable words"}
    candidates: list[tuple[dict[str, Any], dict[str, Any] | None, int, str, str]] = []
    for document in documents:
        manual = {"content_sha256": document["content_sha256"]}
        built = ms.structure(store_dir, manual)
        for rule in built["rules"]:
            text = " ".join(filter(None, [rule["rule_id"], rule["title"], rule["text"], rule["violation"]]))
            candidates.append((document, rule, rule["page"], text, "rule_text"))
        extraction = mp.extraction(store_dir, manual) or {"pages": []}
        candidates.extend((document, None, page, text, evidence)
                          for page, text, evidence in _passages(extraction, mo.record(store_dir, manual)))
    tokenized = [_tokens(text) for _, _, _, text, _ in candidates]
    scores = _bm25(tokenized, terms)
    meaningful = set(terms)
    ranked = sorted(range(len(candidates)), key=lambda i: (-scores[i], i))
    best = scores[ranked[0]] if ranked else 0.0
    results, seen = [], set()
    for index in ranked:
        score = scores[index]
        if score <= 0 or score < best * MIN_RELATIVE_SCORE:
            break
        if len(meaningful & set(tokenized[index])) / len(meaningful) < MIN_MATCHED_SHARE:
            continue
        document, rule, page, text, evidence = candidates[index]
        key = (document["manual_id"], rule["rule_id"] if rule else None, page, text[:80])
        if key in seen:
            continue
        seen.add(key)
        if rule is not None:
            results.append(_rule_result(document, rule, round(score, 3)))
        else:
            results.append({"kind": "passage", "score": round(score, 3), "evidence_type": evidence,
                            "citation": _citation(document, page, None, None), "passage": text})
        if len(results) >= limit:
            break
    if not results:
        return {**base, "answer_status": "insufficient_evidence", "results": [],
                "reason": "no passage of the searched documents contains enough of the query's words"}
    return {**base, "answer_status": "found", "results": results}


# --- comparison ----------------------------------------------------------------------------------------------------


def _row_key(row: dict[str, Any]) -> str:
    return " ".join(TOKEN.findall(f"{row.get('group') or ''} {row['label']}".lower()))[:120]


def compare(database, store_dir: Path, old_id: int, new_id: int) -> dict[str, Any]:
    """What changed from one structured document to another: rules, scoring rows, and specs that may need review."""
    old_manual, new_manual = mp.manual_meta(database, old_id), mp.manual_meta(database, new_id)
    old, new = ms.season_structure(store_dir, old_manual), ms.season_structure(store_dir, new_manual)
    if old is None or new is None:
        raise SearchError("not_structured", "both documents must be processed and structured first")
    old_rules = {r["rule_id"]: r for r in old["rules"]}
    new_rules = {r["rule_id"]: r for r in new["rules"]}
    changed = []
    for rule_id in sorted(old_rules.keys() & new_rules.keys()):
        a, b = old_rules[rule_id], new_rules[rule_id]
        if a["text_sha256"] == b["text_sha256"]:
            continue
        fields = [f for f in ("title", "text", "violation", "penalty_terms", "references") if a[f] != b[f]]
        before = " ".join(filter(None, [a["title"], a["text"]]))
        after = " ".join(filter(None, [b["title"], b["text"]]))
        changed.append({"rule_id": rule_id, "fields": fields,
                        "similarity": round(difflib.SequenceMatcher(None, before, after).ratio(), 3),
                        "old": {"page": a["page"], "title": a["title"], "violation": a["violation"],
                                "penalty_terms": a["penalty_terms"]},
                        "new": {"page": b["page"], "title": b["title"], "violation": b["violation"],
                                "penalty_terms": b["penalty_terms"]},
                        "diff": list(difflib.unified_diff(before.split(". "), after.split(". "), lineterm="",
                                                          n=0))[2:40]})
    old_rows = {(t["table"], _row_key(r)): r for t in old["scoring_tables"] for r in t["rows"]}
    new_rows = {(t["table"], _row_key(r)): r for t in new["scoring_tables"] for r in t["rows"]}
    row_changes = [{"table": key[0], "row": new_rows[key]["label"], "old_values": old_rows[key]["values"],
                    "new_values": new_rows[key]["values"]}
                   for key in sorted(old_rows.keys() & new_rows.keys())
                   if old_rows[key]["values"] != new_rows[key]["values"]]
    with database.cursor() as cursor:
        cursor.execute("SELECT id, version, status, spec_sha256 FROM game_spec_versions WHERE manual_id = %s "
                       "ORDER BY version", (old_id,))
        specs = [dict(zip(("spec_id", "version", "status", "spec_sha256"), row)) for row in cursor.fetchall()]
    return {"old": {"manual_id": old_id, "season": old_manual["season"], "version": old["document"]["version"],
                    "content_sha256": old_manual["content_sha256"]},
            "new": {"manual_id": new_id, "season": new_manual["season"], "version": new["document"]["version"],
                    "content_sha256": new_manual["content_sha256"]},
            "same_season": old_manual["season"] == new_manual["season"],
            "rules": {"added": sorted(new_rules.keys() - old_rules.keys()),
                      "removed": sorted(old_rules.keys() - new_rules.keys()), "changed": changed},
            "scoring_rows": {"added": sorted(new_rows[k]["label"] for k in new_rows.keys() - old_rows.keys()),
                             "removed": sorted(old_rows[k]["label"] for k in old_rows.keys() - new_rows.keys()),
                             "changed": row_changes},
            "specs_from_old_document": specs,
            "review_needed": bool(specs) and bool(changed or row_changes or new_rules.keys() ^ old_rules.keys()),
            "status": ms.UNVERIFIED,
            "note": "A machine comparison of extracted text. A revision never changes an approved game spec: a person "
                    "drafts a new spec version from the new document, and a reviewer approves it."}


__all__ = ["SearchError", "compare", "search", "season_documents"]
