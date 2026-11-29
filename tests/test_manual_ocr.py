"""The OCR stage (data/manual_ocr.py, 2026-11-29). No database here; the API path is in
tests/test_manual_structure_api.py and the durable copy in tests/test_game_manual_production.py.

SYNTHETIC PDFs with real raster images of invented words (tests/pdf_fixtures.with_images). The real-engine tests use
the tesserocr wheel and the vendored, sha256-pinned model, and skip when either is missing; the others use a fake
engine, so they pin the stage's own rules: what is read, what is skipped, the budget, and that nothing is invented.
"""

from __future__ import annotations

import hashlib
import shutil

import pytest

from data import manual_ocr as mo
from data import manual_processing as mp
from data import manual_structure as ms
from tests.pdf_fixtures import make_positioned_pdf, with_images


def _document() -> tuple[bytes, dict]:
    base = make_positioned_pdf([[(50, 700, "2099 FIRST Robotics Competition Game Manual")],
                                [(50, 700, "A page with a figure")], [(50, 700, "Third page")], []])
    content = with_images(base, image_pages=["QUOKKA RAMP TOKEN"], figures=[(2, "SPIN ZONE MARKER")],
                          banner_pages=[1, 2, 3])
    pages = mp.extract_pages(content)
    structure = {"manual_sha256": hashlib.sha256(content).hexdigest(), "season": 2099,
                 "ocr": ms.classify_pages(content, pages)}
    return content, structure


class FakeEngine:
    name, version, model_sha256 = "fake", "1", None

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, image) -> list[tuple[str, float]]:
        self.calls += 1
        return [("WORD", 95.0), ("noise", 20.0)]  # the low-confidence word is dropped


def test_blank_pages_are_never_read_and_image_only_pages_and_figures_are():
    content, structure = _document()
    assert structure["ocr"]["blank_pages"] == [4] and structure["ocr"]["image_only_pages"] == [5]
    engine = FakeEngine()
    record = mo.read_document(content, structure, engine)
    kinds = [(r["kind"], r["page"]) for r in record["results"]]
    assert kinds == [("page", 5), ("figure", 2)]  # the image-only page's own image is not read a second time
    assert all(r["text"] == "WORD" and r["status"] == "ocr_text_unverified" for r in record["results"])
    assert [s["reason"] for s in record["skipped"]] == ["repeated_banner_or_logo"]  # the banner on pages 1-3
    assert record["complete"] is True and record["unprocessed"] == [] and engine.calls == 2


def test_without_an_engine_nothing_is_read_or_invented():
    content, structure = _document()
    record = mo.read_document(content, structure, None)
    assert record["status"] == "ocr_unavailable" and record["results"] == []
    assert record["unprocessed"] == [{"kind": "page", "page": 5}]


def test_the_budget_stops_the_run_and_lists_what_was_not_read():
    content, structure = _document()
    ticks = iter([0.0, 0.0, 99.0, 99.0, 99.0])
    record = mo.read_document(content, structure, FakeEngine(), budget_seconds=10, clock=lambda: next(ticks))
    assert record["complete"] is False
    assert [(r["kind"], r["page"]) for r in record["results"]] == [("page", 5)]
    assert [(u["kind"], u["page"]) for u in record["unprocessed"]] == [("figure", 2)]


def test_an_engine_error_on_one_item_is_recorded_and_the_rest_is_read():
    content, structure = _document()

    def flaky(image):
        flaky.calls += 1
        if flaky.calls == 1:
            raise OSError("unreadable image")
        return [("WORD", 90.0)]

    flaky.calls = 0
    record = mo.read_document(content, structure, flaky)
    assert record["results"][0]["error"] == "OSError: unreadable image" and record["results"][0]["text"] == ""
    assert record["results"][1]["text"] == "WORD"


def test_an_unknown_model_is_never_used(tmp_path):
    shutil.copy(mo.TESSDATA_DIR / "eng.traineddata", tmp_path / "eng.traineddata")
    with (tmp_path / "eng.traineddata").open("ab") as handle:
        handle.write(b"\0")  # one byte more: no longer the pinned model
    assert mo.default_engine(tmp_path) is None
    assert mo.default_engine(tmp_path / "missing") is None


def test_the_vendored_model_is_the_pinned_one():
    assert hashlib.sha256((mo.TESSDATA_DIR / "eng.traineddata").read_bytes()).hexdigest() == mo.TESSDATA_SHA256
    assert (mo.TESSDATA_DIR / "LICENSE").read_text(encoding="utf-8").lstrip().startswith("Apache License")


@pytest.fixture(scope="module")
def engine():
    found = mo.default_engine()
    if found is None:
        pytest.skip("no OCR engine (tesserocr and deploy/tessdata) on this machine")
    yield found
    found.close()


def test_the_real_engine_reads_the_words_of_an_image_only_page_and_a_figure(engine):
    content, structure = _document()
    record = mo.read_document(content, structure, engine)
    texts = {(r["kind"], r["page"]): r["text"] for r in record["results"]}
    assert texts[("page", 5)] == "QUOKKA RAMP TOKEN" and texts[("figure", 2)] == "SPIN ZONE MARKER"
    assert record["engine"]["name"] == "tesseract" and record["engine"]["model_sha256"] == mo.TESSDATA_SHA256
    assert all(r["confidence"] >= mo.MIN_WORD_CONFIDENCE / 100 for r in record["results"])


def test_the_record_is_deterministic(engine):
    content, structure = _document()
    first = ms._canonical(mo.read_document(content, structure, engine))  # noqa: SLF001
    second = ms._canonical(mo.read_document(content, structure, engine))  # noqa: SLF001
    assert first == second
