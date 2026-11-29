"""Game Manual structuring (data/manual_structure.py), the GameSpec worksheet and search ranking (2026-11-28).

Two kinds of evidence:
- **SYNTHETIC documents** (`synthetic_manual`): generated test PDFs with an invented game, never game manuals. They
  pin each extraction behaviour: rule boundaries, violations, penalties, references, conflicts, table columns,
  ambiguity flags, OCR handling and determinism.
- **The official 2023-2026 FIRST manuals**, downloaded from FIRST's own CDN to
  `C:/Dev/StratAI-artifacts/manuals/official/` (outside the repository; `SHA256SUMS.txt` there). Their expected
  values were read from the PDFs themselves (the rule titles and point values below are the manuals' own). These
  tests skip when the files are absent.

No database is used here; the API and GameSpec workflow tests are in tests/test_manual_structure_api.py.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from data import manual_processing as mp
from data import manual_structure as ms
from data.game_spec import GameSpec
from data.game_spec_worksheet import MARKER, build_worksheet, has_marker
from tests.pdf_fixtures import make_positioned_pdf

OFFICIAL = Path("C:/Dev/StratAI-artifacts/manuals/official")
OFFICIAL_FILES = {2023: "2023_2023FRCGameManual.pdf", 2024: "2024_2024GameManual.pdf",
                  2025: "2025_2025GameManual.pdf", 2026: "2026_2026GameManual.pdf"}
FOOTER = "Section 7 Game Rules Version: {version}"


def _text_page(lines: list[str], footer: str | None) -> list[tuple[float, float, str]]:
    runs = [(50.0, 760.0 - 14 * i, line) for i, line in enumerate(lines)]
    if footer:
        runs.append((50.0, 30.0, footer))
    return runs


def synthetic_manual(*, version: str = "TU03", g102: str = "G102 Score fairly. A ROBOT must not hold more than 1 "
                     "GAME PIECE, see G101 and G999.", high_points: str = "5", duplicate: bool = True,
                     periods: bool = False, blank_page: bool = False) -> bytes:
    """A SYNTHETIC miniature manual: six text pages of rules with a repeated footer, then a positioned points table.
    `periods` adds two period-length sentences to the notes page (no page number moves), for the verification tests;
    `blank_page` adds a page with no text after the table (page 8), as an image-only page reads."""
    footer = FOOTER.format(version=version)
    rules = [
        "7 Game Rules", "7.1 General Safety",
        "G101 *Stay safe. ROBOTS may not leave the FIELD unless a REFEREE allows it",
        "during AUTO.",
        "Violation: MINOR FOUL. YELLOW CARD if REPEATED.",
        "This box explains the rule and refers to G102.",
        g102, "Violation: MAJOR FOUL.",
        "G103 Hang on. A ROBOT may climb during the ENDGAME if the HUMAN PLAYER is clear.",
        "R101 Lonely rule. A family with one definition is not a rule family.",
    ]
    pages = [_text_page(["2099 FIRST Robotics Competition SYNTHETICA", "Game Manual"], footer),
             _text_page(rules, footer),
             _text_page(["7.2 More Rules", "G104 Mind the gap. A ROBOT must not cross the LINE before 5",
                         "seconds have passed in TELEOP.", "Violation: MINOR FOUL per item."], footer),
             _text_page(["7.3 Notes", "Ordinary text that is not a rule."]
                        + (["The AUTO period is 15 seconds long.", "The TELEOP period is 2 minutes and 15 seconds long."]
                           if periods else []), footer),
             _text_page(["7.4 Repeat"] + (["G102 Score twice. Different text entirely."] if duplicate else []),
                        footer),
             _text_page(["8 Other", "Nothing here."], footer)]
    table = [(200, 720, "Table 6-1 SYNTHETICA point values"),
             (350, 690, "AUTO"), (420, 690, "TELEOP"), (480, 690, "Ranking Points"),
             (60, 660, "WIDGET scored low"), (355, 660, "2"), (430, 660, "1"),
             (60, 640, "WIDGET scored high (max. 3 per ALLIANCE)"), (355, 640, high_points), (430, 640, "4"),
             (60, 620, "PARK"), (430, 620, "2"),
             (60, 600, "HOVER above PAD 7"),
             (60, 580, "SPIN in AUTO 3 6"),
             (60, 560, "WIN RP"), (495, 560, "2"),
             (60, 520, "7.9 After the table"), (60, 30, footer)]
    return make_positioned_pdf([*pages, table, *([[]] if blank_page else [])])


def _structure(content: bytes, season: int = 2099, ocr=None) -> dict:
    pages = mp.extract_pages(content)
    extraction = {"pages": pages, "manual_sha256": hashlib.sha256(content).hexdigest(), "season": season,
                  "processor_version": mp.PROCESSOR_VERSION,
                  "identity": {**mp.detect_identity(pages), "declared_season": season}}
    return ms.build_structure(content, extraction, ocr)


@pytest.fixture(scope="module")
def synthetic() -> dict:
    return _structure(synthetic_manual())


def _rule(built: dict, rule_id: str) -> dict:
    return next(r for r in built["rules"] if r["rule_id"] == rule_id)


# --- rules (synthetic) ---------------------------------------------------------------------------------------------


def test_rules_keep_their_text_violation_penalties_section_and_pages(synthetic):
    g101 = _rule(synthetic, "G101")
    assert g101["title"] == "Stay safe." and g101["marked"] is True
    assert "may not leave the FIELD unless a REFEREE allows it during AUTO." in g101["text"]
    assert g101["violation"] == "MINOR FOUL. YELLOW CARD if REPEATED."
    assert g101["penalty_terms"] == ["MINOR FOUL", "YELLOW CARD"]  # REPEATED is not a penalty
    assert g101["notes"] == "This box explains the rule and refers to G102."
    assert g101["section"] == {"number": "7.1", "title": "General Safety"}
    assert g101["top_section"] == {"number": "7", "title": "Game Rules"}
    assert g101["page"] == 2 and g101["confidence"] == "high"


def test_modality_exceptions_conditions_and_periods_are_cues_not_rulings(synthetic):
    g101, g103 = _rule(synthetic, "G101"), _rule(synthetic, "G103")
    assert g101["modality"]["prohibition"] is True
    assert any("unless a REFEREE allows it" in clause for clause in g101["exceptions"])
    assert "AUTO" in g101["periods"]
    assert g103["modality"]["permission"] is True and "ENDGAME" in g103["periods"]
    assert any("if the HUMAN PLAYER is clear" in clause for clause in g103["conditions"])
    assert g101["status"] == ms.UNVERIFIED


def test_a_rule_continues_across_pages_and_ends_at_the_next_definition_or_heading(synthetic):
    g104 = _rule(synthetic, "G104")
    assert g104["text"].endswith("before 5 seconds have passed in TELEOP.")  # a trailing number does not end a rule
    assert g104["penalty_terms"] == ["MINOR FOUL"]
    assert "Ordinary text" not in (g104["notes"] or "")


def test_references_both_ways_and_an_undefined_reference_is_a_conflict(synthetic):
    assert _rule(synthetic, "G102")["references"] == ["G101", "G999"]
    assert "G102" in _rule(synthetic, "G101")["referenced_by"]
    assert {"kind": "undefined_reference", "rule_id": "G102", "reference": "G999"}.items() <= next(
        c for c in synthetic["conflicts"] if c["kind"] == "undefined_reference").items()


def test_two_different_definitions_of_one_rule_are_both_kept_and_neither_chosen(synthetic):
    conflict = next(c for c in synthetic["conflicts"] if c["kind"] == "multiple_definitions")
    assert conflict["rule_id"] == "G102" and len(conflict["pages"]) == 2
    g102 = _rule(synthetic, "G102")
    assert "multiple_definitions" in g102["flags"] and g102["conflicted"] is True and g102["confidence"] == "low"
    assert g102["other_definitions"][0]["title"] == "Score twice."  # the other text is kept, not dropped


def test_a_same_title_redefinition_with_other_text_is_a_conflict_too():
    built = _structure(synthetic_manual(g102="G102 Score twice. A ROBOT must not hold more than 1 GAME PIECE."))
    assert any(c["kind"] == "multiple_definitions" and c["rule_id"] == "G102" for c in built["conflicts"])


def test_a_wrapped_reference_is_never_a_rule_definition():
    stream = [(1, "7.1 Safety"),
              (1, "G101 Stay safe. ROBOTS may not leave the FIELD."),
              (1, "G102 Score fairly. A ROBOT holding a GAME PIECE breaks the rule, see"),
              (1, "G101 ROBOTS that do so are DISABLED."),  # continues the sentence above: a reference, not G101 again
              (1, "Violation: MAJOR FOUL."),
              (1, "G103 Hang on. A ROBOT may climb.")]
    rules, conflicts = ms.extract_rules(stream)
    assert [r["rule_id"] for r in rules] == ["G101", "G102", "G103"] and conflicts == []
    g102 = _rule({"rules": rules}, "G102")
    assert "DISABLED" in g102["text"] and g102["violation"] == "MAJOR FOUL."


def test_rule_families_come_from_the_document_never_a_fixed_list(synthetic):
    assert synthetic["rule_families"] == {"G": 4}  # R101 alone is not a family (fewer than 3 definitions)


def test_the_document_version_comes_from_the_footers(synthetic):
    assert synthetic["document"]["version"] == "TU03"
    assert synthetic["document"]["document_type"] == "game_manual"


# --- scoring tables (synthetic) ------------------------------------------------------------------------------------


def _row(built: dict, label_start: str) -> dict:
    return next(r for t in built["scoring_tables"] for r in t["rows"] if r["label"].startswith(label_start))


def test_values_are_placed_in_their_columns_by_position(synthetic):
    table = synthetic["scoring_tables"][0]
    assert table["table"] == "6-1" and table["columns"] == ["AUTO", "TELEOP", "RANKING_POINTS"]
    assert _row(synthetic, "WIDGET scored low")["values"] == {"AUTO": 2, "TELEOP": 1}
    high = _row(synthetic, "WIDGET scored high")
    assert high["values"] == {"AUTO": 5, "TELEOP": 4} and high["conditions"] == ["max. 3 per ALLIANCE"]
    assert _row(synthetic, "PARK")["values"] == {"TELEOP": 2}
    assert _row(synthetic, "WIN RP")["values"] == {"RANKING_POINTS": 2}
    assert not any(r["label"].startswith("7.9") for r in table["rows"])  # a heading ends the table


def test_values_without_a_position_are_ordered_or_left_unassigned_never_guessed(synthetic):
    spin = _row(synthetic, "SPIN in AUTO")
    assert spin["values"] == {"AUTO": 3, "TELEOP": 6} and spin["flags"] == ["column_by_order"]
    hover = _row(synthetic, "HOVER above PAD")
    assert hover["values"] == {} and hover["unassigned_values"] == ["7"]
    assert hover["flags"] == ["column_ambiguous"] and hover["confidence"] == "low"
    check = next(c for c in synthetic["checks"] if c["code"] == "table_rows_need_review")
    assert any(label.startswith("HOVER") for label in check["rows"])


# --- OCR, determinism and failure --------------------------------------------------------------------------------


def test_image_only_pages_are_listed_and_never_invented_without_an_ocr_engine():
    content = make_positioned_pdf([[(50, 700, "2099 FIRST Robotics Competition Game Manual")], [], []])
    pages = mp.extract_pages(content)
    result = ms.ocr_pages(content, pages, None)
    assert result == {"image_only_pages": [2, 3], "status": "ocr_unavailable", "pages": [],
                      "note": "no OCR engine is installed; these pages' content is not searchable and was not invented"}


def test_an_ocr_engine_is_used_when_available_and_its_text_labelled_unverified():
    content = make_positioned_pdf([[(50, 700, "text")], []])
    calls = []
    result = ms.ocr_pages(content, mp.extract_pages(content), lambda image: calls.append(image) or ("x", 0.9))
    assert result["status"] == "ocr_applied" and result["image_only_pages"] == [2]
    assert result["pages"][0]["status"] == ms.OCR_STATUS and result["pages"][0]["text"] == ""  # no images to read
    assert calls == []


def test_structure_artifacts_are_write_once_and_safe_for_a_second_identical_writer(tmp_path):
    target = tmp_path / "structure.json"
    ms._write_once(target, b"one")  # noqa: SLF001
    ms._write_once(target, b"one")  # noqa: SLF001 -- a concurrent run with the same result is accepted
    with pytest.raises(ms.StructureError) as caught:
        ms._write_once(target, b"two")  # noqa: SLF001
    assert caught.value.code == "storage_integrity" and target.read_bytes() == b"one"
    assert not list(tmp_path.glob("*.tmp"))  # no temporary file is left behind


def test_the_structure_is_deterministic():
    content = synthetic_manual()
    first, second = _structure(content), _structure(content)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_a_document_with_no_rules_or_tables_says_so():
    built = _structure(make_positioned_pdf([[(50, 700, "2099 FIRST Robotics Competition Game Manual")]]))
    assert {c["code"] for c in built["checks"]} >= {"no_rules_found", "no_points_table_found"}
    assert built["authoritative"] is False


# --- the GameSpec worksheet ----------------------------------------------------------------------------------------


def test_the_worksheet_prefills_a_marked_gamespec_draft_and_holds_back_ambiguous_rows(synthetic):
    manual = {"id": 1, "season": 2099, "game_name": "SYNTHETICA", "filename": "m.pdf", "content_sha256": "0" * 64}
    sheet = build_worksheet(manual, {"suggestions": [{"rule": "auto_seconds", "value": 15, "page": 1}]}, synthetic)
    spec = sheet["spec_json"]
    actions = {(a["name"], a["period"]): a["points"] for a in spec["scoring_actions"]}
    assert actions[("WIDGET scored low", "auto")] == 2 and actions[("WIDGET scored low", "teleop")] == 1
    assert actions[("SPIN in AUTO", "auto")] is None  # placed by order: left empty for the person to enter
    assert not any(name.startswith("HOVER") for name, _ in actions)  # column ambiguous: never included
    assert {r["row"] for r in sheet["needs_attention"] if r["row"]} >= {"HOVER above PAD", "SPIN in AUTO"}
    assert spec["ranking_point_rules"][0]["ranking_points"] == 2
    assert spec["match_length"] == {"auto_seconds": None, "teleop_seconds": None, "endgame_seconds": None}
    assert sheet["match_length_evidence"][0]["candidates"] == {15: 1}  # evidence for the person, not a prefill
    assert has_marker(spec) and sheet["markers"] > 0 and sheet["saved"] is False
    assert has_marker({"x": "unverified (MACHINE-EXTRACTED: edited case)"})  # any letter case is still a marker
    assert all(a["manual_section"].startswith(MARKER) for a in spec["scoring_actions"])


def test_a_worksheet_draft_becomes_a_valid_gamespec_only_after_a_person_completes_it(synthetic):
    manual = {"id": 1, "season": 2099, "game_name": "SYNTHETICA", "filename": "m.pdf", "content_sha256": "0" * 64}
    spec = build_worksheet(manual, {"suggestions": []}, synthetic)["spec_json"]
    with pytest.raises(ValueError):
        GameSpec.model_validate({**spec, "source": {**spec["source"], "entered_by": "x"}})  # incomplete as prefilled
    completed = json.loads(json.dumps(spec))
    completed["match_length"] = {"auto_seconds": 15, "teleop_seconds": 135, "endgame_seconds": 20}
    for action in completed["scoring_actions"]:
        action.update(unit="one piece", action_type="score_piece", manual_section="6.1")
        action["points"] = action["points"] or 3  # the person enters what the worksheet left empty
    for rule in completed["ranking_point_rules"]:
        rule["manual_section"] = "6.1"
    completed["source"] = {"manual_title": "SYNTHETICA", "manual_version": "TU03", "entered_by": "Synthetic Person",
                           "entry_started_at": "2099-01-05T10:00:00+00:00",
                           "entry_completed_at": "2099-01-05T12:00:00+00:00", "llm_used": False}
    assert not has_marker(completed)
    assert len(GameSpec.model_validate(completed).sha256()) == 64


# --- the official manuals ------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def official() -> dict:
    found = {season: OFFICIAL / name for season, name in OFFICIAL_FILES.items() if (OFFICIAL / name).exists()}
    if len(found) < 4:
        pytest.skip("the official 2023-2026 manuals are not in C:/Dev/StratAI-artifacts/manuals/official")
    return {season: _structure(path.read_bytes(), season) for season, path in found.items()}


@pytest.mark.parametrize(("season", "families"), [
    (2023, {"G": 29, "H": 34, "I": 7, "R": 93, "T": 13}),
    (2024, {"E": 47, "G": 50, "I": 7, "R": 95, "T": 12}),
    (2025, {"E": 52, "G": 55, "I": 7, "R": 97, "T": 16}),
    (2026, {"E": 55, "G": 47, "I": 7, "R": 99, "T": 16}),
])
def test_every_rule_of_each_official_manual_is_found_with_no_conflict(official, season, families):
    built = official[season]
    assert built["rule_families"] == families  # equal, family by family, to the manual's rule-ID tokens (2026-11-28)
    assert built["conflicts"] == []


@pytest.mark.parametrize(("season", "rule_id", "title"), [
    (2023, "G101", "Dangerous ROBOTS: not allowed."),
    (2024, "G101", "Humans, stay off the FIELD until green."),
    (2025, "G101", "Humans, stay off the FIELD until green."),
    (2026, "G101", "Humans, remain outside the FIELD."),
])
def test_official_rule_titles_are_read_exactly(official, season, rule_id, title):
    assert _rule(official[season], rule_id)["title"] == title


def test_official_cross_references_and_penalties(official):
    assert "R402" in _rule(official[2023], "G103")["references"]
    assert _rule(official[2025], "G101")["penalty_terms"] == ["VERBAL WARNING", "YELLOW CARD"]
    assert _rule(official[2025], "G202")["title"].startswith("Don")  # a definition line ending in a number


def test_official_versions_are_read_from_the_footers(official):
    assert official[2026]["document"]["version"] == "TU22"
    sections = official[2023]["document"]["section_versions"]
    assert official[2023]["document"]["version"] is None and sections["6"] == {"title": "MATCH Play",
                                                                               "version": "V4"}


@pytest.mark.parametrize(("season", "label", "values"), [
    (2023, "scored on a top ROW", {"AUTO": 6, "TELEOP": 5}),
    (2023, "Each ROBOT (1 ROBOT max in AUTO) ENGAGED", None),
    (2024, "SPEAKER NOTE (not AMPLIFIED)", {"AUTO": 5, "TELEOP": 2}),
    (2024, "LEAVE", {"AUTO": 2}),
    (2025, "LEAVE", {"AUTO": 3}),
    (2025, "CORAL scored on L4 BRANCH", {"AUTO": 7, "TELEOP": 5}),
    (2025, "scored in NET", {"AUTO": 4, "TELEOP": 4}),
    (2026, "FUEL scored in an active HUB", {"AUTO": 1, "TELEOP": 1}),
    (2026, "Each ROBOT at LEVEL 1 (2 ROBOTS max in AUTO)", {"AUTO": 15, "TELEOP": 10}),
    (2026, "Each ROBOT at LEVEL 3", {"TELEOP": 30}),
])
def test_official_point_values_are_read_in_their_columns(official, season, label, values):
    rows = [r for t in official[season]["scoring_tables"] for r in t["rows"] if r["label"].replace("( ", "(")
            .startswith(label.split(" (")[0])]
    assert rows, label
    if values is not None:
        assert any(r["values"] == values for r in rows), [r["values"] for r in rows]


def test_an_official_value_whose_column_cannot_be_read_is_held_back(official):
    shallow = next(r for t in official[2025]["scoring_tables"] for r in t["rows"] if "shallow CAGE" in r["label"])
    assert shallow["values"] == {} and shallow["unassigned_values"] == ["6"] and "column_ambiguous" in shallow["flags"]


def test_an_official_worksheet_is_marked_and_names_what_is_missing(official):
    manual = {"id": 1, "season": 2026, "game_name": "REBUILT", "filename": "2026GameManual.pdf",
              "content_sha256": "0" * 64}
    sheet = build_worksheet(manual, {"suggestions": []}, official[2026])
    actions = {(a["name"], a["period"]): a["points"] for a in sheet["spec_json"]["scoring_actions"]}
    assert actions[("FUEL scored in an active HUB", "auto")] == 1  # the group is not repeated when the label has it
    assert actions[("TOWER Each ROBOT at LEVEL 1 (2 ROBOTS max in AUTO)", "auto")] == 15
    assert sheet["spec_json"]["source"]["manual_version"] == "TU22"
    assert "field_elements" in sheet["not_extracted"] and sheet["markers"] > 0


# --- search coverage and OCR text (data/manual_search.py) ----------------------------------------------------------


def test_ocr_text_is_searched_labelled_unverified_and_a_failed_ocr_page_is_not():
    from data import manual_search as msr

    extraction = {"pages": [{"page": 1, "text": "WIDGETS are scored in the GOAL during AUTO for points.", "chars": 52}]}
    ocr = {"status": "ocr_applied", "image_only_pages": [2, 3], "pages": [
        {"page": 2, "text": "A HOVER above the PAD earns points once per MATCH.", "error": None, "status": ms.OCR_STATUS},
        {"page": 3, "text": "", "error": "OSError: unreadable image", "status": ms.OCR_STATUS}]}
    passages = msr._passages(extraction, ocr)  # noqa: SLF001
    assert [(page, evidence) for page, _, evidence in passages] == [(1, "manual_text"), (2, ms.OCR_STATUS)]


def test_coverage_names_every_page_that_was_not_searched(tmp_path):
    from data import manual_search as msr

    manual = {"content_sha256": "0" * 64}  # no stored extraction: only the structure's OCR record is used
    unavailable = {"ocr": {"status": "ocr_unavailable", "image_only_pages": [2, 3], "pages": []}}
    assert msr._coverage(tmp_path, manual, unavailable)["unsearchable_pages"] == [2, 3]  # noqa: SLF001
    partial = {"ocr": {"status": "ocr_applied", "image_only_pages": [2, 3], "pages": [
        {"page": 2, "text": "read", "error": None}, {"page": 3, "text": "", "error": None}]}}
    coverage = msr._coverage(tmp_path, manual, partial)  # noqa: SLF001
    assert coverage["ocr_pages_searched"] == [2] and coverage["unsearchable_pages"] == [3]
    assert msr._coverage(tmp_path, manual, {"ocr": {"status": "not_needed", "image_only_pages": [],  # noqa: SLF001
                                                    "pages": []}})["unsearchable_pages"] == []
