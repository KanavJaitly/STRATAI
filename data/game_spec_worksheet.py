"""A GameSpec worksheet: a P5-M8 game spec prefilled from a structured manual, for a person to verify (2026-11-28).

**What it is.** The same idea as the season-ruleset worksheet (`data.rulesets`), applied to the P5-M8 game spec
(`data.game_spec.GameSpec`, frozen). It turns the manual's extracted points table and period-length suggestions into a
GameSpec-shaped draft. **It is never saved, approves nothing, and uses no LLM.**

**Every machine-extracted value carries a marker.** Each one is labelled `UNVERIFIED (machine-extracted …)`, in the
string fields the frozen schema has: `manual_section`, `unit`, `action_type`. A point value read by its
printed column is prefilled (its action is marked, so a person must open it); a value placed only by order,
and the match lengths, are left empty for the person to enter.

**A person then:**
1. checks each value against the cited page, and replaces each marker with the manual section;
2. fills what cannot be extracted: field elements, the endgame length, action types, and the period of an action the
   table prints under TELEOP but the manual defines as ENDGAME;
3. saves the result as a draft (`POST /human-inputs/seasons/{season}/specs`).

`data.human_inputs` refuses to submit or approve a spec that still holds a marker (`unverified_content`), so a
prefilled value can become authoritative only through a person's check and a named reviewer's approval.

**Rows the table reader flagged** (a value whose column is ambiguous, or values placed by order) are listed in
`needs_attention` with the row as printed. They are never silently included.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from data.game_spec import SCHEMA_VERSION
from data.manual_structure import UNCERTAIN_ROW_FLAGS

MARKER = "UNVERIFIED (machine-extracted"
PERIODS = {"AUTO": "auto", "TELEOP": "teleop", "ENDGAME": "endgame"}
RP_COLUMNS = ("RANKING_POINTS", "QUAL")


def _slug(text: str) -> str:
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", text.lower())).strip("_")[:48] or "action"


def _marker(detail: str) -> str:
    return f"{MARKER}: {detail})"


def _match_length(extraction: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    suggestions = extraction.get("suggestions", [])
    auto = [s["value"] for s in suggestions if s["rule"] == "auto_seconds" and isinstance(s["value"], int)]
    teleop = [s["value"] for s in suggestions if s["rule"] in ("teleop_seconds", "teleop_minutes")
              and isinstance(s["value"], int)]
    evidence = [{"field": "match_length.auto_seconds", "candidates": dict(Counter(auto)),
                 "pages": sorted({s["page"] for s in suggestions if s["rule"] == "auto_seconds"})},
                {"field": "match_length.teleop_seconds", "candidates": dict(Counter(teleop)),
                 "pages": sorted({s["page"] for s in suggestions if s["rule"] in ("teleop_seconds", "teleop_minutes")})}]
    # Not prefilled: the candidates and their pages are evidence for the person, who enters the lengths from the
    # manual (an unmarked number cannot show it was checked; review finding, 2026-11-28).
    return {"auto_seconds": None, "teleop_seconds": None, "endgame_seconds": None}, evidence


def build_worksheet(manual: dict[str, Any], extraction: dict[str, Any], built: dict[str, Any]) -> dict[str, Any]:
    """The prefilled GameSpec draft for one structured manual, with everything a person must still check or add."""
    tables = [t for t in built["scoring_tables"] if set(t["columns"]) & set(PERIODS)]
    actions: list[dict[str, Any]] = []
    rp_rules: list[dict[str, Any]] = []
    attention: list[dict[str, Any]] = []
    used: set[str] = set()
    for table in tables:
        for row in table["rows"]:
            where = f"Table {table['table']}, p. {row.get('page', table['page'])}"
            label = " ".join(filter(None, [row["group"] if row["group"] and row["group"] not in row["label"] else None,
                                           row["label"]])).strip()
            if set(row["flags"]) & UNCERTAIN_ROW_FLAGS or row["unassigned_values"]:
                attention.append({"row": label, "page": row.get("page", table["page"]), "table": table["table"],
                                  "flags": row["flags"],
                                  "values": row["values"], "unassigned_values": row["unassigned_values"],
                                  "reason": "the table reader could not place every value reliably; enter this row "
                                            "from the manual"})
                if set(row["flags"]) & (UNCERTAIN_ROW_FLAGS - {"column_by_order"}):
                    continue
            by_order = "column_by_order" in row["flags"]
            for column, period in PERIODS.items():
                points = row["values"].get(column)
                if not isinstance(points, (int, float)) or points <= 0:
                    continue
                # A value placed by order (not by its printed position) is left empty: the spec stays incomplete
                # until a person types it from the manual (review finding, 2026-11-28).
                points = None if by_order else points
                base = _slug(f"{label}_{period}")
                action_id = base
                suffix = 2
                while action_id in used:
                    action_id, suffix = f"{base}_{suffix}", suffix + 1
                used.add(action_id)
                actions.append({"action_id": action_id, "name": label[:120], "period": period, "points": points,
                                "unit": _marker(f"one scoring of '{label[:80]}'"),
                                "field_element_id": None,
                                "action_type": _marker("choose the action type from the P5-D13 vocabulary"),
                                "manual_section": _marker(f"{where}; column {column}")})
            for column in RP_COLUMNS:
                points = row["values"].get(column)
                if isinstance(points, (int, float)) and points > 0:
                    rp_rules.append({"rule_id": _slug(label)[:40] or f"rp_{len(rp_rules) + 1}",
                                     "description": label[:300], "ranking_points": points,
                                     "manual_section": _marker(f"{where}; column {column}")})
    for table in tables:  # printed cells with no number can still change a value or threshold (2023's co-op bonus)
        for cell in table.get("text_cells", []):
            attention.append({"row": cell["text"], "page": cell["page"], "table": table["table"],
                              "flags": cell["flags"], "values": {}, "unassigned_values": [],
                              "reason": "a table cell printed as text, not a number: check whether it changes a value "
                                        "or a threshold, and record that in the season scoring configuration"})
    if tables and any(a["period"] == "teleop" for a in actions):
        attention.append({"row": None, "reason": "a points table's TELEOP column can include ENDGAME actions; set "
                                                 "each action's period from the manual's definitions"})
    match_length, length_evidence = _match_length(extraction)
    document = built.get("document") or {}
    version = document.get("version") or _marker("no single document version was found; enter the manual's "
                                                 "revision")
    spec = {"schema_version": SCHEMA_VERSION, "season": manual["season"], "game_name": manual["game_name"],
            "match_length": match_length, "scoring_actions": actions, "ranking_point_rules": rp_rules,
            "field_elements": [],
            "source": {"manual_title": document.get("title_line") or manual["filename"],
                       "manual_version": version}}
    markers = sum(str(v).count(MARKER) for v in _walk(spec))
    return {"spec_json": spec, "markers": markers, "needs_attention": attention,
            "match_length_evidence": length_evidence,
            "not_extracted": ["field_elements", "match_length (candidates in match_length_evidence)",
                              "points of rows placed by order (left empty)",
                              "scoring_actions[].field_element_id", "scoring_actions[].action_type"],
            "tables_used": [{k: t[k] for k in ("table", "caption", "page", "columns")} for t in tables],
            "manual_id": manual["id"], "manual_sha256": manual["content_sha256"],
            "status": "machine_prefilled_unverified", "saved": False,
            "note": "A worksheet only: it is not saved and approves nothing. Every marker must be replaced by a person "
                    "who checked the value against the manual; a spec with any marker left cannot be submitted or "
                    "approved."}


def _walk(value: Any):
    if isinstance(value, dict):
        for item in value.values():
            yield from _walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item)
    else:
        yield value


def has_marker(spec_json: Any) -> bool:
    """True when any string still holds the marker, in any letter case."""
    marker = MARKER.casefold()
    return any(isinstance(v, str) and marker in v.casefold() for v in _walk(spec_json))


__all__ = ["MARKER", "build_worksheet", "has_marker"]
