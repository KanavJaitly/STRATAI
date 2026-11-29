"""Automated GameSpec verification against the source manual (data/game_spec_verification.py, 2026-11-28).

No database here (the API and workflow tests are in tests/test_manual_structure_api.py). Two kinds of evidence:
- **SYNTHETIC** documents (tests/test_manual_structure.synthetic_manual): an invented game, never a game manual. They
  pin each outcome: verified, a correctable discrepancy, an ambiguity that is never auto-corrected, a missing row, a
  wrong citation, a season mismatch, a marker left in place.
- **The official 2023-2026 FIRST manuals** (outside the repository; skipped when absent). The expected values are the
  manuals' own, read from the PDFs; they pin the table reader's continuation and label-column fixes, and that a
  deliberate error in a spec built from the 2025 table is caught and corrected to the printed value.

`machine_verified` is never approval. Nothing here approves anything.
"""

from __future__ import annotations

import copy
import hashlib
import json

import pytest

from data import game_spec_verification as gv
from data import manual_processing as mp
from data import manual_structure as ms
from data.game_spec import GameSpec
from data.game_spec_worksheet import build_worksheet
from tests.test_manual_structure import OFFICIAL, OFFICIAL_FILES, structure_without_char_positions, synthetic_manual

MANUAL = {"id": 1, "season": 2099, "game_name": "SYNTHETICA", "filename": "m.pdf", "content_sha256": "0" * 64}
SUGGESTIONS = [{"rule": "auto_seconds", "value": 15, "page": 1}, {"rule": "teleop_seconds", "value": 135, "page": 1}]


def _extraction(content: bytes, season: int, suggestions=()) -> dict:
    pages = mp.extract_pages(content)
    return {"pages": pages, "manual_sha256": hashlib.sha256(content).hexdigest(), "season": season,
            "processor_version": mp.PROCESSOR_VERSION, "suggestions": list(suggestions),
            "identity": {**mp.detect_identity(pages), "declared_season": season}}


@pytest.fixture(scope="module")
def synthetic() -> dict:
    content = synthetic_manual()
    extraction = _extraction(content, 2099, SUGGESTIONS)
    return {"content": content, "extraction": extraction, "built": ms.build_structure(content, extraction)}


def clean_worksheet_spec(worksheet_spec: dict) -> dict:
    """What a person enters from the synthetic table after checking it: only the rows the table reader placed reliably
    (SPIN and HOVER are left out), every marker replaced. SYNTHETIC values for a synthetic game."""
    spec = json.loads(json.dumps(worksheet_spec))
    spec["scoring_actions"] = [a for a in spec["scoring_actions"] if not a["name"].startswith(("SPIN", "HOVER"))]
    for action in spec["scoring_actions"]:
        action.update(unit="one piece", action_type="score_piece", manual_section="Table 6-1")
    for rule in spec["ranking_point_rules"]:
        rule["manual_section"] = "Table 6-1"
    spec["match_length"] = {"auto_seconds": 15, "teleop_seconds": 135, "endgame_seconds": 20}
    spec["source"] = {"manual_title": "SYNTHETICA", "manual_version": "TU03", "entered_by": "Synthetic Person",
                      "entry_started_at": "2099-01-05T10:00:00+00:00",
                      "entry_completed_at": "2099-01-05T12:00:00+00:00", "llm_used": False}
    return spec


def _clean_spec(built: dict) -> dict:
    return clean_worksheet_spec(build_worksheet(MANUAL, {"suggestions": []}, built)["spec_json"])


def _verify(synthetic: dict, spec: dict) -> dict:
    return gv.verify_spec(spec, MANUAL, synthetic["built"], synthetic["extraction"], synthetic["content"])


def _action(spec: dict, name: str, period: str) -> int:
    return next(i for i, a in enumerate(spec["scoring_actions"]) if a["name"] == name and a["period"] == period)


# --- synthetic: each outcome ---------------------------------------------------------------------------------------


def test_a_spec_that_agrees_with_both_readings_is_machine_verified_and_says_it_is_not_approval(synthetic):
    spec = _clean_spec(synthetic["built"])
    GameSpec.model_validate(spec)  # a real, complete GameSpec
    report = _verify(synthetic, spec)
    assert report["result"] == "machine_verified", report
    assert report["discrepancies"] == [] and report["ambiguous"] == [] and report["markers_remaining"] is False
    points = {v["item"] for v in report["verified"] if v["item"].endswith(".points")}
    assert len(points) == len(spec["scoring_actions"])  # every action's points: spec == method A, and in method B
    assert all(v["page"] == 7 and v["table"] == "6-1" for v in report["verified"] if v["item"].endswith(".points"))
    assert {"season", "source.manual_version", "match_length.auto_seconds", "match_length.teleop_seconds"} <= {
        v["item"] for v in report["verified"]}
    assert "not approval" in report["note"]
    # The printed cap cannot live in a GameSpec: listed for the season configuration, with its citation, not blocking.
    caps = [m for m in report["missing"] if m.get("condition")]
    assert {m["condition"] for m in caps} == {"max. 3 per ALLIANCE"} and caps[0]["page"] == 7
    # Classifications a table cannot show are named for the reviewer, never claimed as verified.
    assert any(u["item"].endswith(".action_type") for u in report["unsupported_interpretations"])
    assert any(u["item"] == "match_length.endgame_seconds" for u in report["unsupported_interpretations"])


def test_the_report_is_deterministic(synthetic):
    spec = _clean_spec(synthetic["built"])
    assert json.dumps(_verify(synthetic, spec), sort_keys=True) == json.dumps(_verify(synthetic, spec), sort_keys=True)


def test_a_wrong_value_both_readings_contradict_gets_a_correction_and_needs_review(synthetic):
    spec = _clean_spec(synthetic["built"])
    index = _action(spec, "WIDGET scored low", "teleop")
    spec["scoring_actions"][index]["points"] = 9  # a deliberate error: the table prints 1
    report = _verify(synthetic, spec)
    assert report["result"] == "needs_review"
    [found] = report["discrepancies"]
    assert found["spec"] == 9 and found["source"] == 1 and found["page"] == 7
    assert found["correction"] == {"path": ["scoring_actions", index, "points"], "from": 9, "to": 1}
    assert report["recommended_corrections"] == [found["correction"]]


def test_a_wrong_value_that_is_printed_elsewhere_on_the_row_is_ambiguous_and_never_auto_corrected(synthetic):
    spec = _clean_spec(synthetic["built"])
    spec["scoring_actions"][_action(spec, "WIDGET scored low", "teleop")]["points"] = 2  # the AUTO value: a column slip
    report = _verify(synthetic, spec)
    assert report["result"] == "needs_review" and report["recommended_corrections"] == []
    [item] = [a for a in report["ambiguous"] if a["item"].endswith(".points")]
    assert item["spec"] == 2 and item["method_a"] == 1 and item["method_b_numbers"] == [2.0, 1.0]


def test_a_row_the_table_reader_flagged_is_ambiguous_whatever_the_spec_says(synthetic):
    spec = _clean_spec(synthetic["built"])
    spin = {**spec["scoring_actions"][0], "action_id": "spin_auto", "name": "SPIN in AUTO", "period": "auto",
            "points": 3}
    spec["scoring_actions"].append(spin)
    report = _verify(synthetic, spec)
    assert report["result"] == "needs_review" and report["recommended_corrections"] == []
    [item] = [a for a in report["ambiguous"] if "spin_auto" in a["item"]]
    assert item["flags"] == ["column_by_order"]


def test_an_action_with_no_matching_row_and_a_citation_that_does_not_exist_are_reported(synthetic):
    spec = _clean_spec(synthetic["built"])
    spec["scoring_actions"].append({**spec["scoring_actions"][0], "action_id": "teleport", "name": "TELEPORT the DUCK"})
    spec["scoring_actions"][0]["manual_section"] = "Table 9-9"
    report = _verify(synthetic, spec)
    assert report["result"] == "needs_review"
    assert any("teleport" in m["item"] and "no row" in m["note"] for m in report["missing"])
    [citation] = [d for d in report["discrepancies"] if d["item"].endswith(".manual_section")]
    assert citation["spec"] == "Table 9-9" and citation["correction"] is None


def test_a_season_mismatch_and_a_remaining_marker_block_machine_verification(synthetic):
    spec = _clean_spec(synthetic["built"])
    report = gv.verify_spec(spec, {**MANUAL, "season": 2098}, synthetic["built"], synthetic["extraction"],
                            synthetic["content"])
    assert report["result"] == "needs_review" and report["discrepancies"][0]["item"] == "season"
    marked = _clean_spec(synthetic["built"])
    marked["scoring_actions"][0]["manual_section"] = "UNVERIFIED (machine-extracted: Table 6-1, p. 7)"
    report = _verify(synthetic, marked)
    assert report["result"] == "needs_review" and report["markers_remaining"] is True


def test_a_match_length_the_manual_does_not_state_is_ambiguous(synthetic):
    spec = _clean_spec(synthetic["built"])
    spec["match_length"]["teleop_seconds"] = 140
    report = _verify(synthetic, spec)
    [item] = [a for a in report["ambiguous"] if a["item"] == "match_length.teleop_seconds"]
    assert item["source_candidates"] == [135]


def test_rule_check_finds_each_rule_on_its_page_and_names_an_undefined_reference(synthetic):
    check = gv.rule_check(synthetic["built"], synthetic["extraction"])
    assert check["rules"] == len(synthetic["built"]["rules"])
    assert {"rule_id": "G102", "reference": "G999", "problem": "undefined_reference"} in check["problems"]
    assert not [p for p in check["problems"] if p["problem"] in ("id_not_on_page", "text_not_on_pages")]


# --- states and storage --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("row", "report", "state"), [
    ({"status": "draft"}, None, "draft"),
    ({"status": "draft"}, {"result": "machine_verified"}, "machine_verified"),
    ({"status": "draft"}, {"result": "needs_review"}, "needs_review"),
    ({"status": "draft", "reviewed_by": "R", "review_note": "fix 6.1"}, {"result": "machine_verified"}, "rejected"),
    ({"status": "awaiting_review"}, {"result": "machine_verified"}, "awaiting_review"),
    ({"status": "approved"}, None, "approved"),
    ({"status": "approved"}, {"result": "needs_review"}, "approved"),  # the human decision is never overridden
    ({"status": "superseded"}, None, "superseded"),
])
def test_verification_states_keep_machine_verified_apart_from_human_approval(row, report, state):
    assert gv.verification_state(row, report) == state


def test_report_paths_are_named_by_id_and_full_hashes_only(tmp_path):
    good = gv.report_dir(tmp_path, 7, "a" * 64, "b" * 64)
    assert good == tmp_path / "gamespec_verification" / "spec-7" / ("a" * 64) / ("b" * 64) / (
        f"{gv.VERIFIER_VERSION}--{ms.STAGE_VERSION}")
    for spec_id, spec_sha, manual_sha in [(0, "a" * 64, "b" * 64), (True, "a" * 64, "b" * 64),
                                          (7, "../x", "b" * 64), (7, "a" * 64, "B" * 64)]:
        with pytest.raises(gv.VerificationError) as caught:
            gv.report_dir(tmp_path, spec_id, spec_sha, manual_sha)
        assert caught.value.code == "invalid_input"


# --- the official manuals ------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def official() -> dict:
    found = {season: OFFICIAL / name for season, name in OFFICIAL_FILES.items() if (OFFICIAL / name).exists()}
    if len(found) < 4:
        pytest.skip("the official 2023-2026 manuals are not in C:/Dev/StratAI-artifacts/manuals/official")
    out = {}
    for season, path in found.items():
        content = path.read_bytes()
        extraction = _extraction(content, season)
        out[season] = {"content": content, "extraction": extraction,
                       "built": ms.build_structure(content, extraction)}
    return out


def _official_rows(built: dict) -> list[dict]:
    return [{**r, "table": t["table"], "table_pages": t.get("pages")} for t in built["scoring_tables"] for r in t["rows"]]


def test_official_2023_ranking_rows_continued_on_the_next_page_are_read_and_marked(official):
    rows = _official_rows(official[2023]["built"])
    continued = [r for r in rows if "continued_from_previous_page" in r["flags"]]
    assert {r["page"] for r in continued} == {48} and continued[0]["table_pages"] == [47, 48]
    win = next(r for r in continued if "more Win" in r["label"])
    activation = next(r for r in continued if r["group"] == "ACTIVATION")
    assert win["values"] == {"QUAL": 2} and activation["values"] == {"QUAL": 1}  # the manual's 2 and 1 RP


def test_official_2025_coopertition_bonus_is_placed_in_its_own_column_by_character_positions(official):
    [coop] = [r for r in _official_rows(official[2025]["built"]) if r["group"] == "Coopertition"]
    assert coop["values"] == {"COOPERTITION": 1} and "placed_by_character_position" in coop["flags"]


def test_official_2025_coopertition_bonus_is_held_back_without_character_positions():
    path = OFFICIAL / OFFICIAL_FILES[2025]
    if not path.exists():
        pytest.skip("the official 2025 manual is not in C:/Dev/StratAI-artifacts/manuals/official")
    built = structure_without_char_positions(path.read_bytes(), 2025)
    [coop] = [r for r in _official_rows(built) if r["group"] == "Coopertition"]
    assert coop["values"] == {} and coop["unassigned_values"] == ["1"]
    assert {"column_ambiguous", "column_label_mismatch"} <= set(coop["flags"])


def test_official_2024_melody_rp_is_placed_not_held(official):
    [melody] = [r for r in _official_rows(official[2024]["built"]) if r["group"] == "MELODY"]
    assert melody["values"] == {"RANKING_POINTS": 1} and "column_label_mismatch" not in melody["flags"]


def _official_2025_spec() -> dict:
    """A partial spec entered from the 2025 manual's Table 6-2 (the values are the manual's own: LEAVE 3 in AUTO, NET 4
    and 4, L2 BRANCH 3 in TELEOP). Partial on purpose: only the actions this test checks."""
    base = {"unit": "one", "action_type": "score_piece", "manual_section": "Table 6-2"}
    return {"season": 2025, "game_name": "REEFSCAPE", "match_length": {"auto_seconds": None},
            "scoring_actions": [
                {**base, "action_id": "leave_auto", "name": "LEAVE", "period": "auto", "points": 3},
                {**base, "action_id": "net_auto", "name": "ALGAE scored in NET", "period": "auto", "points": 4},
                {**base, "action_id": "net_teleop", "name": "ALGAE scored in NET", "period": "teleop", "points": 4},
                {**base, "action_id": "l2_teleop", "name": "CORAL scored on L2 BRANCH", "period": "teleop",
                 "points": 3}],
            "ranking_point_rules": [], "field_elements": [], "source": {}}


def test_official_2025_values_are_verified_by_both_readings_and_a_deliberate_error_is_corrected(official):
    data = official[2025]
    manual = {"id": 5, "season": 2025, "content_sha256": data["extraction"]["manual_sha256"]}
    spec = _official_2025_spec()
    report = gv.verify_spec(spec, manual, data["built"], data["extraction"], data["content"])
    points = {v["item"].split()[1].split(".")[0] for v in report["verified"] if v["item"].endswith(".points")}
    # NET is placed by its glyph positions (both 4s), so it is verified like the others.
    assert points == {"leave_auto", "net_auto", "net_teleop", "l2_teleop"}, report
    assert not [a for a in report["ambiguous"] if a["item"].endswith(".points")]
    # Without character positions the NET row is placed only by printed order: never machine-verified then.
    path = OFFICIAL / OFFICIAL_FILES[2025]
    visitor_only = structure_without_char_positions(path.read_bytes(), 2025)
    report_b = gv.verify_spec(spec, manual, visitor_only, data["extraction"], data["content"])
    held = {a["item"].split()[1].split(".")[0]: a for a in report_b["ambiguous"] if a["item"].endswith(".points")}
    assert set(held) == {"net_auto", "net_teleop"} and held["net_auto"]["flags"] == ["column_by_order"]
    assert held["net_auto"]["page"] == 50 and report_b["recommended_corrections"] == []
    wrong = copy.deepcopy(spec)
    wrong["scoring_actions"][0]["points"] = 2  # a deliberate error: the 2025 manual prints LEAVE as 3 points
    report = gv.verify_spec(wrong, manual, data["built"], data["extraction"], data["content"])
    [found] = [d for d in report["discrepancies"] if "leave_auto" in d["item"]]
    assert found["source"] == 3 and found["correction"]["to"] == 3 and report["result"] == "needs_review"


def test_official_2023_text_only_cell_is_kept_for_review_never_as_a_value(official):
    data = official[2023]
    [table] = data["built"]["scoring_tables"]
    [cell] = table["text_cells"]  # the only numberless cell in the four manuals' points tables
    assert cell["page"] == 48 and "reduced to 5 LINKS" in cell["text"] and cell["flags"] == ["text_only_cell"]
    assert "text_cells_need_review" in table["flags"] and len(table["rows"]) == 13  # no row was invented from it
    for season in (2024, 2025, 2026):
        assert all(t["text_cells"] == [] for t in official[season]["built"]["scoring_tables"])
    sheet = build_worksheet({"id": 1, "season": 2023, "game_name": "CHARGED UP", "filename": "m.pdf",
                             "content_sha256": "0" * 64}, {"suggestions": []}, data["built"])
    assert any("reduced to 5 LINKS" in (a["row"] or "") and a["page"] == 48 for a in sheet["needs_attention"])
    manual = {"id": 3, "season": 2023, "content_sha256": data["extraction"]["manual_sha256"]}
    report = gv.verify_spec({"season": 2023, "scoring_actions": [], "ranking_point_rules": [], "source": {},
                             "match_length": {}}, manual, data["built"], data["extraction"], data["content"])
    [listed] = [m for m in report["missing"] if m.get("text_cell")]
    assert listed["page"] == 48 and "reduced to 5 LINKS" in listed["text_cell"]
