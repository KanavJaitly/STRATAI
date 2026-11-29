"""Game Manual structuring: rules, scoring tables and cross-references from a processed manual (2026-11-28).

A second deterministic stage after `data.manual_processing` (`manual-proc-v1`, unchanged). It reads v1's write-once
page text, plus pypdf's layout-mode text for the pages that hold a points table, and writes one write-once
`structure.json` beside v1's ledger: `<artifact_store_dir>/manual_processing/<sha256>/manual-struct-v1/`.

**No LLM reads the manual** (CLAUDE.md; P5-M8). Every value here is matched by fixed patterns from the PDF's own
text, with its page, and is labelled `machine_extracted_unverified`. A person checks it against the manual before it
can enter a GameSpec, which a named reviewer then approves (`data.human_inputs`). Nothing here is authoritative.

**What it extracts:**
- **Document identity:**
  - the document version, from the page footers (for example "Version: TU22");
  - the document type: game manual, or Team Update.
- **Rules**, recognized by their own definition lines (`G101 *Title. body…`; the families are those that appear as
  definitions in this document, never a fixed list). Each rule has:
  - its ID, family, title and text, and its `Violation:` text with the penalty terms written in it;
  - its page span, and the section it sits in;
  - modality cues (prohibition, requirement, permission), exception and condition clauses, and the match periods
    named in it;
  - the rule IDs and sections it references, and the rules that reference it.
- **Scoring tables:** each "Table N-M … point(s)" table, read in layout mode so a value keeps its column (AUTO,
  TELEOP, Ranking Points, …). Each row records:
  - its label, group and conditions, with parentheticals such as "(2 ROBOTS max in AUTO)" kept as written;
  - its values by column;
  - flags where the layout cannot be read reliably, for example two rows printed on one line. Their values are
    left unassigned, never guessed;
  - a second reading by pdfium's glyph positions (when pypdfium2 is installed) places the rows the text visitor could
    not, and holds back any row the two readings place differently.
- **Conflicts:**
  - a rule ID defined twice with different text;
  - a reference to a rule ID that is never defined;
  - a rule with no definition text.
- **Pages without text:** listed as blank (nothing drawn) or image-only. Image-only pages and figures are read by
  the separate OCR stage (data/manual_ocr.py); structuring never runs OCR, so it stays fast. No text is ever invented.

**Deterministic and write-once:** the same manual and stage version give byte-identical `structure.json`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import uuid
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from data import durable_store
from data import manual_processing as mp

STAGE_VERSION = "manual-struct-v1"
UNVERIFIED = "machine_extracted_unverified"
OCR_STATUS = "ocr_text_unverified"

# A rule definition line: an ID (one or two capitals and three digits), an optional "*", then a title sentence.
RULE_LINE = re.compile(r"^\s*([A-Z]{1,2})(\d{3})\s*(\*?)\s*([A-Z0-9\"'(].*)$")
RULE_ID_TOKEN = re.compile(r"\b([A-Z]{1,2}\d{3})\b")
SECTION_HEADING = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+([A-Z][^\n]{2,90})$")
SECTION_REFERENCE = re.compile(r"\bSection\s+(\d{1,2}(?:\.\d{1,2}){0,3})\b")
TABLE_CAPTION = re.compile(r"\bTable\s+(\d{1,2}\s*-\s*\d{1,2})\s+([^\n]{0,80}?\bpoints?\b[^\n]{0,40})", re.IGNORECASE)
VERSION_PATTERNS = (
    re.compile(r"\bVersion:?\s*(TU\s?\d{1,3})\b"),
    re.compile(r"\bVersion:?\s*(\d{1,2}(?:\.\d{1,2})?)\b"),
    re.compile(r"\bTeam Update\s+(\d{1,3})\b"),
    re.compile(r"\b(V\d{1,2})\s+\d{1,3}\s+of\s+\d{1,3}\b"),  # a footer stamp, "… Game Rules V4 47 of 142"
)
MIN_DEFINITIONS_PER_FAMILY = 3  # a family is real only if this document defines at least this many of its rules
MIN_TITLE_CHARS = 3

PROHIBITION = re.compile(r"\b(?:may not|must not|shall not|cannot|can't|can not|prohibited|not permitted|"
                         r"not allowed|not eligible|never)\b", re.IGNORECASE)
REQUIREMENT = re.compile(r"\b(?:must|shall|required|are required|is required)\b(?!\s+not)", re.IGNORECASE)
PERMISSION = re.compile(r"\b(?:may|permitted|allowed|are allowed|is allowed|can)\b(?!\s+not)", re.IGNORECASE)
EXCEPTION = re.compile(r"[^.;]*\b(?:unless|except|exception|excluding|with the exception of)\b[^.;]*", re.IGNORECASE)
CONDITION = re.compile(r"[^.;]*\b(?:if|when|while|during|after|before|until)\b[^.;]*", re.IGNORECASE)
PERIOD_TERMS = ("AUTO", "TELEOP", "ENDGAME", "END GAME")
# Words that mark an all-capitals phrase in a Violation line as a penalty ("MAJOR FOUL", "YELLOW CARD", "DISABLED").
# They name the kind of consequence; the phrase itself is always the manual's own wording.
PENALTY_WORDS = re.compile(r"FOUL|CARD|WARNING|DISABLED|DISQUALIF", re.IGNORECASE)
# An all-capitals phrase of one to four words: the manual's own defined terms ("MAJOR FOUL", "YELLOW CARD").
CAPS_PHRASE = re.compile(r"\b[A-Z][A-Z'-]{1,}(?:\s+[A-Z][A-Z'-]{1,}){0,3}\b")



class StructureError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def stage_dir(store_dir: Path, sha256: str) -> Path:
    return mp.ledger_dir(store_dir, sha256).parent / STAGE_VERSION


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


# --- text stream ---------------------------------------------------------------------------------------------------


def _normalized(line: str) -> str:
    return re.sub(r"\d+", "#", " ".join(line.split())).lower()


def boilerplate_lines(pages: list[dict[str, Any]]) -> set[str]:
    """Normalized lines repeated on many pages: running headers, footers and page numbers."""
    counts: Counter[str] = Counter()
    for page in pages:
        counts.update({_normalized(line) for line in page["text"].splitlines() if line.strip()})
    threshold = max(5, len(pages) // 10)
    return {line for line, n in counts.items() if n >= threshold and len(line) < 120}


def line_stream(pages: list[dict[str, Any]]) -> list[tuple[int, str]]:
    """(page, line) for every non-boilerplate line, in reading order."""
    skip = boilerplate_lines(pages)
    stream = []
    for page in pages:
        for line in page["text"].splitlines():
            if line.strip() and _normalized(line) not in skip:
                stream.append((page["page"], line.rstrip()))
    return stream


def _is_toc_line(line: str) -> bool:
    """A table-of-contents line: dotted leaders to a page number. (A trailing number alone is not enough: rule text
    often ends a line with one, as in "for more than 5".)"""
    return bool(re.search(r"\.{4,}", line))


def detect_document(pages: list[dict[str, Any]], identity: dict[str, Any]) -> dict[str, Any]:
    """The document's version (from footers, most frequent) and type, with the evidence."""
    votes: Counter[str] = Counter()
    for page in pages:
        for pattern in VERSION_PATTERNS:
            for match in pattern.finditer(page["text"]):
                votes[" ".join(match.group(1).split()).upper()] += 1
                break
    total = sum(votes.values())
    top, top_count = votes.most_common(1)[0] if votes else (None, 0)
    # One version for the document only when the footers agree; 2023-2025 manuals stamp each section separately
    # ("Section 7 Game Rules V11"), so their versions are listed per section instead.
    version = top if total and top_count / total >= 0.8 else None
    section_versions: dict[str, dict[str, Any]] = {}
    for page in pages:
        for match in re.finditer(r"^\s*(?:Section\s+)?(\d{1,2})\s+([A-Za-z][^\n]{2,60}?)\s+(V\d{1,2})\s+\d{1,3}\s+of\s+"
                                 r"\d{1,3}\s*$", page["text"], re.MULTILINE):
            entry = section_versions.setdefault(match.group(1), {"title": " ".join(match.group(2).split()),
                                                                  "versions": Counter()})
            entry["versions"][match.group(3)] += 1
    head = " ".join(p["text"] for p in pages[:2])
    if re.search(r"\bTeam Update\s+\d{1,3}\b", head) and not re.search(r"\bGame Manual\b", head, re.IGNORECASE):
        document_type = "team_update"
    elif re.search(r"\bGame Manual\b", head, re.IGNORECASE):
        document_type = "game_manual"
    else:
        document_type = "unknown"
    return {"version": version, "version_votes": dict(votes.most_common(5)),
            "version_note": None if version or not votes else "the footers carry per-section revisions, not one "
                                                                "document version: see section_versions",
            "section_versions": {number: {"title": e["title"], "version": e["versions"].most_common(1)[0][0]}
                                 for number, e in sorted(section_versions.items(), key=lambda kv: int(kv[0]))},
            "document_type": document_type,
            "season": identity.get("season") or identity.get("declared_season"),
            "title_line": identity.get("title_line"), "status": UNVERIFIED}


# --- rules ---------------------------------------------------------------------------------------------------------


CONTINUATION = re.compile(r"(?:-|\b(?:see|and|or|of|the|a|an|per|than|in|into|to|by|with|under|from|on|at|"
                          r"for|as|is|are|be|if|that|which|any|each|no|not|more|less|least|most|only|all|its|"
                          r"their|violate|violates|violating|following))$", re.IGNORECASE)


def _starts_block(stream: list[tuple[int, str]], index: int) -> bool:
    """False when the line at `index` continues the previous line's sentence: the previous line (on the same page)
    ends with a hyphen or a connective ("... see" / "G204 ROBOTS may ...", "... no more than" / "3 ROBOTS
    ..."). Such a line is never a rule definition or a heading boundary (review finding, 2026-11-28). Real definitions
    often follow lines with no closing punctuation (list items, captions, notes), so only a clear continuation counts."""
    if index == 0 or stream[index][0] != stream[index - 1][0]:
        return True
    return not CONTINUATION.search(stream[index - 1][1].rstrip())


def _sections(stream: list[tuple[int, str]]) -> list[tuple[int, str, str]]:
    """(stream index, number, title) of every numbered heading in the body (contents lines skipped)."""
    out = []
    for index, (_, line) in enumerate(stream):
        match = SECTION_HEADING.match(line)
        if match and not _is_toc_line(line) and not RULE_LINE.match(line) and                 ("." in match.group(1) or _starts_block(stream, index)):
            out.append((index, match.group(1), " ".join(match.group(2).split())[:90]))
    return out


def _definition_candidates(stream: list[tuple[int, str]]) -> list[tuple[int, str, str, bool, str]]:
    found = []
    for index, (_, line) in enumerate(stream):
        match = RULE_LINE.match(line)
        if match and not _is_toc_line(line) and _starts_block(stream, index):
            found.append((index, match.group(1), match.group(1) + match.group(2), bool(match.group(3)),
                          match.group(4).strip()))
    families = Counter(c[1] for c in found)
    real = {family for family, n in families.items() if n >= MIN_DEFINITIONS_PER_FAMILY}
    return [c for c in found if c[1] in real]


def _split_title(first_line_rest: str, body: str) -> tuple[str | None, str]:
    """The rule's title: its first sentence (to the first period), if short enough to be a title."""
    combined = (first_line_rest + " " + body).strip()
    match = re.match(r"(.{%d,160}?\.)(?:\s|$)" % MIN_TITLE_CHARS, combined)
    if not match:
        return None, combined
    return match.group(1).strip(), combined[match.end():].strip()


def _clauses(pattern: re.Pattern, text: str, limit: int = 6) -> list[str]:
    return [" ".join(m.group(0).split()) for m in pattern.finditer(text)][:limit]


def _caps_terms(text: str) -> list[str]:
    seen, out = set(), []
    for match in CAPS_PHRASE.finditer(text):
        term = " ".join(match.group(0).split())
        if RULE_ID_TOKEN.fullmatch(term) or len(term) < 3 or term in seen:
            continue
        seen.add(term)
        out.append(term)
    return out


def extract_rules(stream: list[tuple[int, str]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Every rule defined in the stream, and the definition conflicts found. A rule runs from its definition line to
    the next definition line or numbered heading."""
    candidates = _definition_candidates(stream)
    sections = _sections(stream)
    boundaries = sorted({c[0] for c in candidates} | {s[0] for s in sections} | {len(stream)})
    by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for index, family, rule_id, marked, rest in candidates:
        end = next(b for b in boundaries if b > index)
        lines = stream[index + 1:end]
        body_lines, violation_lines, note_lines, part = [], [], [], "body"
        for _, line in lines:
            if re.match(r"^\s*Violations?\s*:", line):
                part = "violation"
                violation_lines.append(re.sub(r"^\s*Violations?\s*:\s*", "", line))
                continue
            if part == "violation" and violation_lines and violation_lines[-1].rstrip().endswith((".", ")")) \
                    and not re.match(r"^\s*[a-z(]", line):
                part = "notes"
            {"body": body_lines, "violation": violation_lines, "notes": note_lines}[part].append(line)
        title, text = _split_title(rest, " ".join(" ".join(l.split()) for l in body_lines))
        violation = " ".join(" ".join(l.split()) for l in violation_lines) or None
        notes = " ".join(" ".join(l.split()) for l in note_lines) or None
        section = next(((n, t) for i, n, t in reversed(sections) if i < index), (None, None))
        top = next(((n, t) for i, n, t in reversed(sections) if i < index and "." not in n), (None, None))
        full = " ".join(filter(None, [title, text, violation, notes]))
        pages = sorted({stream[index][0], *(p for p, _ in lines)})
        flags = []
        if title is None:
            flags.append("no_title")
        if family == "G" and violation is None:
            flags.append("no_violation_line")
        if len(full) < 25:
            flags.append("very_short")
        if len(pages) > 1:
            flags.append("spans_pages")  # informational: page breaks are handled, so it does not lower confidence
        by_id[rule_id].append({
            "rule_id": rule_id, "family": family, "marked": marked, "title": title, "text": text,
            "violation": violation, "penalty_terms": [t for t in _caps_terms(violation or "")
                                                     if PENALTY_WORDS.search(t)], "notes": notes,
            "page": stream[index][0], "pages": pages,
            "section": {"number": section[0], "title": section[1]},
            "top_section": {"number": top[0], "title": top[1]},
            "modality": {"prohibition": bool(PROHIBITION.search(text or "")),
                         "requirement": bool(REQUIREMENT.search(text or "")),
                         "permission": bool(PERMISSION.search(text or ""))},
            "exceptions": _clauses(EXCEPTION, text or ""), "conditions": _clauses(CONDITION, text or ""),
            "periods": [t for t in PERIOD_TERMS if re.search(rf"\b{t}\b", full)],
            "terms": _caps_terms(text or "")[:20],
            "references": sorted({r for r in RULE_ID_TOKEN.findall(full) if r != rule_id}),
            "section_references": sorted(set(SECTION_REFERENCE.findall(full))),
            "flags": flags, "confidence": "low" if {"no_title", "very_short"} & set(flags) else
            ("medium" if set(flags) - {"spans_pages"} else "high"), "status": UNVERIFIED,
            "text_sha256": hashlib.sha256(full.encode("utf-8")).hexdigest()})
    rules, conflicts = [], []
    for rule_id, versions in by_id.items():
        first = versions[0]
        distinct = {v["text_sha256"] for v in versions}
        if len(versions) > 1:
            # Different text is a conflict whatever the titles say (a same-title redefinition with another body or
            # penalty is not a restatement). The first definition is the one shown, marked `conflicted`, with every
            # other definition's page and text kept, so nothing is silently chosen (review finding, 2026-11-28).
            kind = "restated" if len(distinct) == 1 else "multiple_definitions"
            first = {**first, "flags": [*first["flags"], kind], "conflicted": kind == "multiple_definitions",
                     "confidence": "low" if kind == "multiple_definitions" else first["confidence"],
                     "other_definition_pages": [v["page"] for v in versions[1:]],
                     "other_definitions": [{k: v[k] for k in ("page", "title", "text", "violation", "penalty_terms")}
                                           for v in versions[1:]] if kind == "multiple_definitions" else []}
            if kind == "multiple_definitions":
                conflicts.append({"kind": "multiple_definitions", "rule_id": rule_id,
                                  "pages": [v["page"] for v in versions],
                                  "titles": [v["title"] for v in versions],
                                  "note": "the same rule ID is defined more than once with different text; every "
                                          "definition is kept and none is authoritative until a person checks the "
                                          "manual"})
        else:
            first = {**first, "conflicted": False, "other_definition_pages": [], "other_definitions": []}
        rules.append(first)
    rules.sort(key=lambda r: (r["family"], r["rule_id"]))
    defined = {r["rule_id"] for r in rules}
    families = {r["family"] for r in rules}
    referenced_by: dict[str, list[str]] = defaultdict(list)
    for rule in rules:
        # Only tokens of a rule family this document defines are rule references ("EN166" is a safety standard).
        rule["references"] = [r for r in rule["references"] if re.match(r"[A-Z]+", r).group(0) in families]
        for ref in rule["references"]:
            referenced_by[ref].append(rule["rule_id"])
            if ref not in defined:
                conflicts.append({"kind": "undefined_reference", "rule_id": rule["rule_id"], "reference": ref,
                                  "page": rule["page"],
                                  "note": "a reference to a rule this document does not define (a typo, a removed "
                                          "rule, or a rule in another document)"})
    for rule in rules:
        rule["referenced_by"] = sorted(referenced_by.get(rule["rule_id"], []))
        if rule["text"] in (None, "") and rule["title"] is None:
            conflicts.append({"kind": "empty_definition", "rule_id": rule["rule_id"], "page": rule["page"],
                              "note": "a definition line with no rule text"})
    return rules, conflicts


# --- scoring tables ------------------------------------------------------------------------------------------------
#
# Read from the PDF's own text positions (pypdf's text visitor), not from layout-mode text: layout mode shifts each
# line by a different amount, so a value's character column is not a reliable guide to its table column (measured on
# the 2025 manual: a LEAVE value printed under AUTO lands under TELEOP in layout text). The visitor gives every text
# run's true starting point. A value drawn as its own run is placed by that point. Values printed inside a label's run
# ("... trough (L1) 3 2") carry no position of their own: two or more are assigned left to right and flagged
# `column_by_order`, and a single one is left unassigned and flagged `column_ambiguous`. Nothing is guessed.

COLUMN_WORDS = {"AUTO": "AUTO", "TELEOP": "TELEOP", "ENDGAME": "ENDGAME", "Ranking": "RANKING_POINTS",
                "Coopertition": "COOPERTITION", "Qual.": "QUAL", "Playoff": "PLAYOFF", "Qualification": "QUAL"}
NUMBER = re.compile(r"^(?:-?\d+(?:\.\d+)?|-)$")
TRAILING_NUMBERS = re.compile(r"^(.*?\S)((?:\s+(?:-?\d+(?:\.\d+)?|-))+)\s*$")
COLUMN_TOLERANCE_PT = 32  # points between a value's centre and its column's centre
LINE_MERGE_PT = 2.5  # text runs within this many points vertically are one printed line
ROW_GAP_PT = 22  # a vertical gap above this ends a row block
TEXT_CELL_MIN_CHARS = 25  # a shorter numberless line is a group label or a stray word, not a cell


def _runs(page) -> list[dict[str, Any]]:
    """Every text run on the page: its text, true starting x and baseline y (PDF points), and font size."""
    runs: list[dict[str, Any]] = []

    def visit(text, cm, tm, _font, size):
        if text and text.strip():
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            scale = abs(cm[0]) or 1.0
            runs.append({"text": " ".join(text.split()), "x": round(x, 1), "y": round(y, 1),
                         "size": round(float(size or 10) * scale, 2)})

    page.extract_text(visitor_text=visit)
    return runs


# Approximate character widths in ems (Helvetica-like). Only used to tell whether two runs touch and to centre a run;
# a value's column is decided with a tolerance far larger than the error of this estimate.
_WIDTHS = {**{c: 0.667 for c in "ABCDEFGHKNOPQRSUVXYZ"}, "I": 0.278, "J": 0.5, "L": 0.556, "M": 0.833, "T": 0.611,
           "W": 0.944, **{c: 0.556 for c in "abdeghnopqu0123456789"}, "c": 0.5, "k": 0.5, "s": 0.5, "v": 0.5,
           "x": 0.5, "y": 0.5, "z": 0.5, "f": 0.278, "i": 0.222, "j": 0.222, "l": 0.222, "t": 0.278, "r": 0.333,
           "m": 0.833, "w": 0.722, " ": 0.278, ".": 0.278, ",": 0.278, ":": 0.278, ";": 0.278, "-": 0.333,
           "(": 0.333, ")": 0.333, "/": 0.278, "*": 0.389, "'": 0.191}


def _width(text: str, size: float) -> float:
    return sum(_WIDTHS.get(ch, 0.55) for ch in text) * size


def _lines(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Runs grouped into printed lines (top to bottom), each line's runs left to right."""
    lines: list[dict[str, Any]] = []
    for run in sorted(runs, key=lambda r: (-r["y"], r["x"])):
        if lines and abs(lines[-1]["y"] - run["y"]) <= LINE_MERGE_PT:
            lines[-1]["runs"].append(run)
        else:
            lines.append({"y": run["y"], "runs": [run]})
    for line in lines:
        line["runs"].sort(key=lambda r: r["x"])
        line["text"] = _join(line["runs"])
    return lines


def _join(runs: list[dict[str, Any]]) -> str:
    """Runs joined with single spaces. Whether two runs touch cannot be decided reliably across fonts (measured on
    the 2023-2026 manuals), so a word drawn in pieces may read "A t least": cosmetic, and never a value."""
    return " ".join(r["text"] for r in runs)


def _center(run: dict[str, Any]) -> float:
    return run["x"] + _width(run["text"], run["size"]) / 2


def _number(token: str) -> float | int | None:
    if token == "-":
        return None
    value = float(token)
    return int(value) if value.is_integer() else value


def _columns(lines: list[dict[str, Any]], caption_index: int) -> tuple[list[dict[str, Any]], int | None]:
    columns: list[dict[str, Any]] = []
    body_start = None
    for index in range(caption_index + 1, min(caption_index + 7, len(lines))):
        found = False
        runs = lines[index]["runs"]
        pairs = [{**a, "text": a["text"] + b["text"]} for a, b in zip(runs, runs[1:])
                 if COLUMN_WORDS.get(a["text"] + b["text"])]
        for run in [*runs, *pairs]:
            for word_match in re.finditer(r"\S+", run["text"]):
                name = COLUMN_WORDS.get(word_match.group(0))
                if name and name not in {c["name"] for c in columns}:
                    # A header run can hold several words ("AUTO TELEOP"); centre each word within it.
                    offset = _width(run["text"][:word_match.start()], run["size"])
                    columns.append({"name": name, "center": _center({**run, "x": run["x"] + offset,
                                                                     "text": word_match.group(0)})})
                    found = True
        if any(NUMBER.match(r["text"]) or TRAILING_NUMBERS.match(r["text"]) for r in lines[index]["runs"]):
            break  # the first line holding values starts the body (header lines may include "MATCH points")
        if found:
            body_start = index + 1
    return sorted(columns, key=lambda c: c["center"]), body_start


def _place_values(line: dict[str, Any], columns: list[dict[str, Any]]) -> None:
    """Fill line['values'], ['unassigned'], ['flags'] and ['label_runs']."""
    first_center = columns[0]["center"]
    values: dict[str, Any] = {}
    unassigned: list[str] = []
    flags: set[str] = set()
    label_runs: list[dict[str, Any]] = []
    previous: dict[str, Any] | None = None
    for run in line["runs"]:
        in_sentence = previous is not None and not NUMBER.match(previous["text"]) and             run["x"] - (previous["x"] + _width(previous["text"], previous["size"])) < previous["size"] * 1.5
        previous = run
        later_text = any(not NUMBER.match(r["text"]) and r["x"] > run["x"] for r in line["runs"])
        if NUMBER.match(run["text"]) and not in_sentence and not later_text                 and _center(run) >= first_center - COLUMN_TOLERANCE_PT:
            nearest = min(columns, key=lambda c: abs(c["center"] - _center(run)))
            if abs(nearest["center"] - _center(run)) <= COLUMN_TOLERANCE_PT and nearest["name"] not in values:
                values[nearest["name"]] = _number(run["text"])
            else:
                unassigned.append(run["text"])
                flags.add("column_ambiguous")
            continue
        label_runs.append(run)
    if label_runs:
        last = label_runs[-1]
        trailing = TRAILING_NUMBERS.match(last["text"])
        if trailing and last["x"] < first_center and not values:
            tokens = trailing.group(2).split()
            free = [c["name"] for c in columns if c["name"] not in values]
            if 2 <= len(tokens) <= len(free):
                for name, token in zip(free, tokens):
                    values[name] = _number(token)
                flags.add("column_by_order")
            else:
                unassigned.extend(tokens)
                flags.add("column_ambiguous")
            label_runs = [*label_runs[:-1], {**last, "text": trailing.group(1)}]
    line.update(values=values, unassigned=unassigned, flags=sorted(flags), label_runs=label_runs)


# A row naming one non-period column while its value sits in another ("Coopertition Bonus" with its 1 under Ranking
# Points) is held back: on the 2025 manual the PDF's own text position put that value one column off, and only an
# independent reading of the rendered page caught it (2026-11-28).
LABEL_COLUMNS = {"RANKING_POINTS": ("ranking", "rp"), "COOPERTITION": ("coopertition",)}


def _label_names_other_column(label: str, values: dict[str, Any], columns: list[str]) -> bool:
    """True when the row's name (its group and the first words of its topmost printed line, not a threshold sentence:
    MELODY's text mentions the Coopertition Bonus, CORAL RP's second line begins "If Coopertition achieved") names one
    non-period column and its value sits in another."""
    words = set(re.findall(r"[a-z]+", label.lower())[:3])
    named = {c for c, keys in LABEL_COLUMNS.items() if c in columns and words & set(keys)}
    placed = {c for c in values if c in LABEL_COLUMNS}
    return bool(named) and bool(placed) and not (named & placed)


# --- character positions (pdfium): the second reading of a points table's columns ---------------------------------
#
# pypdf's visitor gives one position per text run, and on some PDFs that position is wrong or missing: a value inside
# a label's run has none, and on the 2025 manual the Coopertition Bonus's run is reported one column off. pdfium gives
# every glyph's own box. With it, a flagged row is placed by where its digits are actually drawn, and every other row is
# cross-checked against it. A row is placed only when the numbers pdfium finds on that printed line are exactly the
# row's own numbers, each in a different column; a disagreement holds the row back. Without pypdfium2 installed, the
# pass is skipped and the rows stay as the visitor read them (held back where it could not place them).

FLAGS_RESOLVED_BY_POSITION = frozenset({"column_by_order", "column_ambiguous", "column_label_mismatch"})
# A row carrying any of these was not placed with confidence: it is held for a person (worksheet `needs_attention`,
# verification `ambiguous`). The others (`placed_by_character_position`, `continued_from_previous_page`) only describe
# how a reliably placed row was read.
UNCERTAIN_ROW_FLAGS = FLAGS_RESOLVED_BY_POSITION | {"character_position_disagrees"}
CHAR_LINE_TOLERANCE_PT = 3.0  # a digit's bottom within this many points of the row's baseline is on that line
CHAR_WORD_GAP_PT = 2.5
SENTENCE_GAP_EMS = 1.2  # a non-number word closer than this (in glyph heights) makes a number part of a sentence


def _char_words(content: bytes, page_number: int) -> list[dict[str, Any]] | None:
    """The page's words with each one's glyph box (PDF points, origin bottom left), from pdfium; None without it."""
    try:
        import pypdfium2
    except ImportError:
        return None
    with PDFIUM_LOCK:
        return _char_words_locked(pypdfium2, content, page_number)


def _char_words_locked(pypdfium2, content: bytes, page_number: int) -> list[dict[str, Any]] | None:
    document = pypdfium2.PdfDocument(content)
    try:
        page = document[page_number - 1]
        text_page = page.get_textpage()
        words: list[dict[str, Any]] = []
        current: dict[str, Any] | None = None
        for index in range(text_page.count_chars()):
            char = text_page.get_text_range(index, 1)
            if not char.strip():
                current = None
                continue
            left, bottom, right, top = text_page.get_charbox(index)
            if current is not None and abs(bottom - current["b"]) < CHAR_LINE_TOLERANCE_PT \
                    and 0 <= left - current["r"] < CHAR_WORD_GAP_PT:
                current.update(text=current["text"] + char, r=right, t=max(current["t"], top))
            else:
                current = {"text": char, "l": left, "b": bottom, "r": right, "t": top}
                words.append(current)
        return words
    except Exception:  # noqa: BLE001 -- an unreadable page keeps the visitor's reading
        return None
    finally:
        document.close()


def _char_columns(words: list[dict[str, Any]], columns: list[dict[str, Any]], top_y: float,
                  bottom_y: float) -> list[dict[str, Any]]:
    """The table's columns with pdfium's exact header centres, plus any header word the visitor missed (2025's
    "Coopertition Points"). Header words are those between the caption and the first value line."""
    out = {c["name"]: dict(c) for c in columns}
    for word in words:
        name = COLUMN_WORDS.get(word["text"])
        if name and bottom_y < word["b"] < top_y:
            center = (word["l"] + word["r"]) / 2
            if name not in out or abs(out[name]["center"] - center) <= COLUMN_TOLERANCE_PT:
                out[name] = {"name": name, "center": center}
    return sorted(out.values(), key=lambda c: c["center"])


def _char_values(words: list[dict[str, Any]], low: float, high: float,
                 columns: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The numbers pdfium finds between baselines `low` and `high` (a printed line, or a row's own lines), right of the
    label area and not part of a sentence, each mapped to its column; None when a number sits between columns or two
    share one."""
    first = columns[0]["center"] - COLUMN_TOLERANCE_PT
    tolerance = CHAR_LINE_TOLERANCE_PT
    values: dict[str, Any] = {}
    for word in words:
        if not low - tolerance <= word["b"] <= high + tolerance or not NUMBER.match(word["text"]) or word["text"] == "-":
            continue
        on_line = [w for w in words if abs(w["b"] - word["b"]) <= tolerance]
        center = (word["l"] + word["r"]) / 2
        if center < first:
            continue  # a number in the label text ("at least 2 ALGAE"), never a value
        gap = SENTENCE_GAP_EMS * max(word["t"] - word["b"], 1.0)
        if any(not NUMBER.match(other["text"]) and (0 <= other["l"] - word["r"] < gap or 0 <= word["l"] - other["r"] < gap)
               for other in on_line):
            continue  # a word printed right beside it: part of a sentence ("on each of 3 levels"), never a value
        nearest = min(columns, key=lambda c: abs(c["center"] - center))
        if abs(nearest["center"] - center) > COLUMN_TOLERANCE_PT or nearest["name"] in values:
            return None
        values[nearest["name"]] = _number(word["text"])
    return values


def _apply_char_positions(rows: list[dict[str, Any]], words: list[dict[str, Any]] | None,
                          columns: list[dict[str, Any]], header_top: float, header_bottom: float) -> list[str]:
    """Place flagged rows by their glyph positions and cross-check the others (see the section comment). Returns the
    table's column names, including any header column only pdfium saw."""
    if not words:
        return [c["name"] for c in columns]
    exact = _char_columns(words, columns, header_top, header_bottom)
    names = [c["name"] for c in exact]
    for row in rows:
        y, span = row.pop("_y", None), row.pop("_span", None)
        if y is None:
            continue
        own = sorted(str(v) for v in [*row["values"].values(), *row["unassigned_values"]] if v is not None)
        placed = {k: v for k, v in row["values"].items() if v is not None}  # a printed dash is no number

        def matches(found: dict[str, Any] | None) -> bool:
            return found is not None and sorted(str(v) for v in found.values()) == own

        found = _char_values(words, y, y, exact)
        if not matches(found) and span and FLAGS_RESOLVED_BY_POSITION & set(row["flags"]):
            found = _char_values(words, span[0], span[1], exact)  # a value drawn between the row's label lines
        if not matches(found):
            continue  # inconclusive (other numbers on that line): the row keeps its own reading and its flags
        if FLAGS_RESOLVED_BY_POSITION & set(row["flags"]):
            name = row["group"] or row["label"]
            if _label_names_other_column(name, found, names):
                continue  # still names another column than the one its value is drawn under: stays held back
            row["values"], row["unassigned_values"] = found, []
            row["flags"] = sorted((set(row["flags"]) - FLAGS_RESOLVED_BY_POSITION) | {"placed_by_character_position"})
            row["confidence"] = "medium"
        elif found != placed:
            row["unassigned_values"] = own
            row["values"], row["flags"] = {}, sorted({*row["flags"], "column_ambiguous", "character_position_disagrees"})
            row["confidence"] = "low"
    return names


def _body(lines: list[dict[str, Any]], start: int, skip: set[str]) -> tuple[list[dict[str, Any]], bool]:
    """The table's lines from `start` to the next caption or heading; True when it ran to the bottom of the page."""
    body = []
    for line in lines[start:]:
        if line["y"] < 40:
            break  # the page footer ("6 MATCH Play V4 47 of 142" would otherwise read as a heading)
        if _normalized(line["text"]) in skip:
            continue
        if re.search(r"\bTable\s+\d{1,2}\s*-\s*\d{1,2}\b", line["text"]) or SECTION_HEADING.match(line["text"]):
            return body, False
        body.append(line)
    return body, True


def _parse_table(lines: list[dict[str, Any]], caption_index: int, page: int, skip: set[str] | None = None,
                 words: list[dict[str, Any]] | None = None) -> tuple[dict[str, Any] | None, list[dict[str, Any]], bool]:
    """(table, its columns, whether its body ran to the bottom of the page). `words` are pdfium's glyph words for the
    page (the character-position pass); None skips that pass."""
    caption = lines[caption_index]
    columns, body_start = _columns(lines, caption_index)
    if not columns or body_start is None:
        return None, [], False
    body, to_page_end = _body(lines, body_start, skip or set())
    rows = _rows_from_body(body, columns, page)
    if not rows:
        return None, columns, False
    text_cells = _text_cells(body, page)
    names = _apply_char_positions(rows, words, columns, caption["y"], body[0]["y"] + CHAR_LINE_TOLERANCE_PT)
    match = TABLE_CAPTION.search(caption["text"])
    return {"table": re.sub(r"\s+", "", match.group(1)) if match else None, "caption": caption["text"], "page": page,
            "columns": names, "rows": rows, "text_cells": text_cells, "status": UNVERIFIED,
            "flags": sorted({*(["rows_need_review"] if any(r["flags"] for r in rows) else []),
                             *(["text_cells_need_review"] if text_cells else [])}),
            "method": "pdf_text_positions+pdfium_character_positions" if words else "pdf_text_positions",
            "note": "values placed by the PDF's text positions; check every row against the table on the cited page"}, \
        columns, to_page_end


def _blocks(body: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """The body's lines grouped into printed rows: lines closer than ROW_GAP_PT belong together."""
    blocks: list[list[dict[str, Any]]] = []
    for line in body:
        if blocks and blocks[-1][-1]["y"] - line["y"] <= ROW_GAP_PT:
            blocks[-1].append(line)
        else:
            blocks.append([line])
    return blocks


def _text_cells(body: list[dict[str, Any]], page: int) -> list[dict[str, Any]]:
    """The table's printed rows that carry no number at all, kept as text (call after `_rows_from_body`, which places
    the values). Such a cell can still change a value or a threshold: 2023's COOPERTITION BONUS row reads "The
    SUSTAINABILITY BONUS threshold is reduced to 5 LINKS for both ALLIANCES". It is never read as a value; a person
    checks it and records what it changes in the season scoring configuration."""
    cells = []
    for block in _blocks(body):
        if any(line.get("values") or line.get("unassigned") for line in block):
            continue
        text = " ".join(" ".join(r["text"] for r in line.get("label_runs", [])) for line in block)
        text = " ".join(text.split())
        if len(text) >= TEXT_CELL_MIN_CHARS and re.search(r"[A-Za-z]{3}", text):
            cells.append({"page": page, "text": text, "flags": ["text_only_cell"], "status": UNVERIFIED})
    return cells


def _rows_from_body(body: list[dict[str, Any]], columns: list[dict[str, Any]], page: int,
                    continued: bool = False) -> list[dict[str, Any]]:
    for line in body:
        _place_values(line, columns)
    rows: list[dict[str, Any]] = []
    for block in _blocks(body):
        row_lines = [line for line in block if line["values"] or line["unassigned"]]
        if not row_lines:
            continue
        starts = [r["x"] for line in block for r in line["label_runs"][:1]]
        indent = min(starts) if starts else 0.0
        group_only = [line for line in block if not (line["values"] or line["unassigned"])
                      and len(line["label_runs"]) == 1 and line["label_runs"][0]["x"] <= indent + 2
                      and len(line["label_runs"][0]["text"]) <= 30
                      and not line["label_runs"][0]["text"].rstrip().endswith(".")
                      and any(r["label_runs"] and r["label_runs"][0]["x"] > indent + 30 for r in row_lines)]
        for line in row_lines:
            runs = line["label_runs"]
            group = None
            # A row's group is a short label in the left column ("CORAL", "STAGE"), never a sentence fragment.
            if len(runs) >= 2 and runs[1]["x"] - runs[0]["x"] > 40 and len(runs[0]["text"]) <= 30 \
                    and not runs[0]["text"].rstrip().endswith("."):
                group, runs = runs[0]["text"], runs[1:]
            line["group"], line["label"], line["context"], line["context_y"] = group, _join(runs), [], []
        for line in block:
            if line in row_lines or line in group_only or not line["label_runs"]:
                continue
            target = min(row_lines, key=lambda r: abs(r["y"] - line["y"]))
            target["context"].append(_join(line["label_runs"]))
            target["context_y"].append((line["y"], _join(line["label_runs"])))
        if len(group_only) == 1:
            name = group_only[0]["label_runs"][0]["text"]
            for line in row_lines:
                if line["group"] is None and line["label_runs"] and line["label_runs"][0]["x"] > indent + 30:
                    line["group"] = name
        for line in row_lines:
            context = " ".join(line["context"])
            label = " ".join(filter(None, [line["label"], context])).strip()
            topmost = max([(line["y"], line["label"]), *line["context_y"]], key=lambda item: item[0])[1]
            name = line["group"] or topmost  # a group label ("MELODY", "Coopertition") is the row's name
            if _label_names_other_column(name, line["values"], [c["name"] for c in columns]):
                line["unassigned"] = [*line["unassigned"], *(str(v) for v in line["values"].values())]
                line["values"], line["flags"] = {}, sorted({*line["flags"], "column_ambiguous", "column_label_mismatch"})
            if continued:
                line["flags"] = sorted({*line["flags"], "continued_from_previous_page"})
            rows.append({"group": line["group"], "label": label or (line["group"] or ""), "values": line["values"],
                         "unassigned_values": line["unassigned"], "flags": line["flags"],
                         "conditions": re.findall(r"\(([^)]*(?:max|only|at least|per|if)[^)]*)\)", label,
                                                  re.IGNORECASE),
                         "marked": label.startswith("*") or (line["group"] or "").startswith("*"),
                         "confidence": "low" if "column_ambiguous" in line["flags"] else
                         ("medium" if line["flags"] or context else "high"),
                         "page": page, "status": UNVERIFIED, "_y": line["y"],
                         "_span": (min([line["y"], *(cy for cy, _ in line["context_y"])]),
                                   max([line["y"], *(cy for cy, _ in line["context_y"])]))})
    return rows


def extract_tables(content: bytes, pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every points table on the pages whose text has a points caption and names AUTO."""
    candidates = [p["page"] for p in pages if TABLE_CAPTION.search(p["text"]) and re.search(r"\bAUTO\b", p["text"])]
    if not candidates:
        return []
    reader = mp._open_pdf(content)  # noqa: SLF001 -- the same guarded opener v1 uses
    skip = boilerplate_lines(pages)
    tables = []
    for number in candidates:
        try:
            lines = _lines(_runs(reader.pages[number - 1]))
        except Exception:  # noqa: BLE001 -- v1 already recorded an unreadable page; its tables are skipped
            continue
        for index, line in enumerate(lines):
            if not TABLE_CAPTION.search(line["text"]):
                continue
            words = _char_words(content, number)
            table, columns, to_page_end = _parse_table(lines, index, number, skip, words)
            if table is None:
                continue
            # A table that runs to the bottom of its page continues on the next one (2023's Table 6-2 does): the next
            # page's lines up to its first caption or heading are read with the same columns, and flagged.
            if to_page_end and number < len(reader.pages):
                try:
                    following = _lines(_runs(reader.pages[number]))
                except Exception:  # noqa: BLE001
                    following = []
                start = 0
                repeated, header_end = _columns(following, -1) if following else ([], None)
                if repeated and header_end is not None and header_end <= 4:  # the header row is printed again
                    columns, start = repeated, header_end
                body, _ = _body(following, start, skip)
                extra = _rows_from_body(body, columns, number + 1, continued=True)
                if body:
                    _apply_char_positions(extra, _char_words(content, number + 1), columns, body[0]["y"] + 50,
                                          body[0]["y"] + CHAR_LINE_TOLERANCE_PT)
                if extra:
                    table["rows"].extend(extra)
                    table["pages"] = [number, number + 1]
                    table["flags"] = sorted({*table["flags"], "continues_on_next_page", "rows_need_review"})
                    more_cells = _text_cells(body, number + 1)
                    if more_cells:
                        table["text_cells"].extend(more_cells)
                        table["flags"] = sorted({*table["flags"], "text_cells_need_review"})
            for row in table["rows"]:
                row.pop("_y", None)  # internal: the row's baseline and extent, for the character-position pass
                row.pop("_span", None)
            flags = set(table["flags"]) - {"rows_need_review"}
            table["flags"] = sorted(flags | ({"rows_need_review"} if any(r["flags"] for r in table["rows"]) else set()))
            tables.append(table)
    return tables


# --- pages without text ----------------------------------------------------------------------------------------
#
# A page with no extractable text is either blank (nothing is drawn on it: the official 2024-2026 manuals' 21 such
# pages all are) or carries only images, whose content needs OCR (data/manual_ocr.py, its own stage, so structuring
# stays fast). Without pdfium, every such page is counted image-only: a blank page is never assumed.

PDFIUM_LOCK = threading.RLock()  # pdfium is not thread-safe; every call into it, in every module, holds this


def classify_pages(content: bytes, pages: list[dict[str, Any]]) -> dict[str, Any]:
    """Pages without text, split into blank pages (no drawing objects) and image-only pages."""
    no_text = [p["page"] for p in pages if p["chars"] == 0]
    blank: list[int] = []
    try:
        import pypdfium2
    except ImportError:
        pypdfium2 = None
    if no_text and pypdfium2 is not None:
        with PDFIUM_LOCK:
            document = pypdfium2.PdfDocument(content)
            try:
                blank = [n for n in no_text if next(iter(document[n - 1].get_objects()), None) is None]
            except Exception:  # noqa: BLE001 -- unreadable: every such page stays image-only
                blank = []
            finally:
                document.close()
    image_only = [n for n in no_text if n not in blank]
    return {"blank_pages": blank, "image_only_pages": image_only,
            "classified_by": "pdfium_page_objects" if pypdfium2 is not None else "no_text_only",
            "status": "needs_ocr" if image_only else "not_needed",
            "note": "blank pages hold nothing to read; image-only pages are read by the OCR stage when an engine is "
                    "installed"}


# --- the stage -----------------------------------------------------------------------------------------------------


def build_structure(content: bytes, extraction: dict[str, Any]) -> dict[str, Any]:
    """The structure of a processed manual: deterministic for the same file and extraction."""
    pages = extraction["pages"]
    stream = line_stream(pages)
    rules, conflicts = extract_rules(stream)
    tables = extract_tables(content, pages)
    families = Counter(r["family"] for r in rules)
    ocr = classify_pages(content, pages)
    checks = []
    if not rules:
        checks.append({"code": "no_rules_found", "message": "no rule definitions were recognized"})
    if not tables:
        checks.append({"code": "no_points_table_found", "message": "no points table was recognized"})
    for table in tables:
        flagged = [r["label"] for r in table["rows"] if set(r["flags"]) & UNCERTAIN_ROW_FLAGS]
        if flagged:
            checks.append({"code": "table_rows_need_review", "table": table["table"], "page": table["page"],
                           "rows": flagged})
    return {"stage_version": STAGE_VERSION, "manual_sha256": extraction["manual_sha256"],
            "season": extraction["season"], "extraction_processor": extraction["processor_version"],
            "document": detect_document(pages, extraction.get("identity", {})),
            "rule_families": dict(sorted(families.items())), "rules": rules, "conflicts": conflicts,
            "scoring_tables": tables, "ocr": ocr, "checks": checks, "authoritative": False,
            "status": UNVERIFIED,
            "note": "Machine-extracted from the manual's own text by fixed patterns. Every rule, value and relation "
                    "is unverified until a person checks it against the cited page; only an approved GameSpec is "
                    "authoritative."}


STALE_LOCK = mp.STALE_LOCK  # the same 30 minutes as v1


def structure(store_dir: Path, manual: dict[str, Any]) -> dict[str, Any] | None:
    """The stored structure of this file, whatever season it was built for (see `structure_state`)."""
    path = stage_dir(store_dir, manual["content_sha256"]) / "structure.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _lock_path(store_dir: Path, sha256: str) -> Path:
    return stage_dir(store_dir, sha256) / "lock"


def _lock_is_live(path: Path) -> bool:
    try:
        lock = json.loads(path.read_text(encoding="utf-8"))
        return mp._now() - datetime.fromisoformat(lock["started_at"]) <= STALE_LOCK  # noqa: SLF001
    except (OSError, ValueError, KeyError):
        return False


def acquire_lock(store_dir: Path, sha256: str, holder: str) -> bool:
    """Claim the structuring of a file (one run at a time); a lock older than 30 minutes is stale and taken over."""
    path = _lock_path(store_dir, sha256)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if _lock_is_live(path):
            return False
        path.unlink(missing_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump({"started_at": mp._now().isoformat(), "holder": holder, "pid": os.getpid()}, handle)  # noqa: SLF001
    return True


def release_lock(store_dir: Path, sha256: str) -> None:
    _lock_path(store_dir, sha256).unlink(missing_ok=True)


def structure_state(store_dir: Path, manual: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
    """(state, structure) for this upload: `structured`, `structuring` (a run holds the lock), `not_structured`, or
    `wrong_season`. The ledger is keyed by the file's sha256, so the same PDF uploaded under a second season finds the
    first season's structure: that is `wrong_season`, and its rules are never served as this season's (review finding,
    2026-11-28)."""
    built = structure(store_dir, manual)
    if built is not None:
        return ("structured" if built.get("season") == manual["season"] else "wrong_season"), built
    if _lock_is_live(_lock_path(store_dir, manual["content_sha256"])):
        return "structuring", None
    return "not_structured", None


def season_structure(store_dir: Path, manual: dict[str, Any]) -> dict[str, Any] | None:
    """The structure, only when it was built for this upload's own season."""
    state, built = structure_state(store_dir, manual)
    return built if state == "structured" else None


def _write_once(path: Path, content: bytes) -> None:
    """Write-once and atomic, safe against a concurrent writer: each writer uses its own temporary file, and a
    second writer finding the file already present accepts it only if it holds exactly these bytes."""
    if path.exists():
        if path.read_bytes() != content:
            raise StructureError("storage_integrity", f"{path.name} exists with different content: write-once")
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
            raise StructureError("storage_integrity", f"{path.name} exists with different content: write-once") from None
    durable_store.persisted(path)


def ensure_structure(database, store_dir: Path, manual_id: int, *, lock_held: bool = False) -> dict[str, Any]:
    """Build and store the structure of a successfully processed manual (write-once; idempotent; one run at a time).
    `lock_held` is for a caller that already claimed the lock (the processing task claims it before processing, so
    the page never sees a gap between "processed" and "structuring")."""
    manual = mp.manual_meta(database, manual_id)
    state, existing = structure_state(store_dir, manual)
    if state == "wrong_season":
        raise StructureError("wrong_season", f"this file was processed as the {existing.get('season')} manual, not "
                                             f"{manual['season']}: upload the season's own manual")
    if existing is not None:
        return existing
    data = mp.extraction(store_dir, manual)
    if data is None:
        raise StructureError("not_processed", "the manual has not been processed successfully yet")
    if data.get("season") != manual["season"]:
        raise StructureError("wrong_season", f"this file was processed as the {data.get('season')} manual, not "
                                             f"{manual['season']}: upload the season's own manual")
    sha = manual["content_sha256"]
    if not lock_held and not acquire_lock(store_dir, sha, f"manual {manual_id}"):
        raise StructureError("structuring", "the manual is being structured now; check again shortly")
    try:
        existing = structure(store_dir, manual)  # a concurrent run may have finished while we waited for the lock
        if existing is not None:
            return existing
        content = mp._manual_content(database, manual_id)  # noqa: SLF001 -- fail-closed sha256 check
        built = build_structure(content, data)
        _write_once(stage_dir(store_dir, sha) / "structure.json", _canonical(built))
        return built
    finally:
        if not lock_held:
            release_lock(store_dir, sha)


def summary(built: dict[str, Any]) -> dict[str, Any]:
    """Counts and checks, without the rule texts."""
    return {k: built[k] for k in ("stage_version", "manual_sha256", "season", "document", "rule_families", "checks",
                                  "authoritative", "status", "note")} | {
        "rules": len(built["rules"]), "conflicts": len(built["conflicts"]),
        "scoring_tables": [{k: t[k] for k in ("table", "caption", "page", "columns", "flags")} | {"rows": len(t["rows"])}
                           for t in built["scoring_tables"]],
        "ocr": {k: v for k, v in built["ocr"].items() if k != "pages"}}


__all__ = ["STAGE_VERSION", "UNCERTAIN_ROW_FLAGS", "StructureError", "acquire_lock", "boilerplate_lines", "build_structure",
           "detect_document", "ensure_structure", "extract_rules", "extract_tables", "line_stream", "classify_pages",
           "release_lock", "season_structure", "stage_dir", "structure", "structure_state", "summary"]
