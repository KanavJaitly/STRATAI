"""OCR of a game manual's image-only pages and figures (2026-11-29). No LLM; a separate, versioned stage.

**What it reads.**
- **Image-only pages** (no extractable text, but something drawn: `data.manual_structure.classify_pages`): the whole
  page is rendered and read. Blank pages hold nothing and are never read or reported as unsearched.
- **Figures:** each distinct raster image covering at least `MIN_FIGURE_AREA` of its page, read once even when it is
  printed on several pages. An image printed on `REPEATED_ON_PAGES` or more pages is a banner or logo and is skipped.
  Only the image itself is read, so text the PDF draws over it (already in the text layer) is not read twice.

Words below `MIN_WORD_CONFIDENCE` are dropped. Every result carries its page, its kind (page or figure), the engine and
model that read it, and the label `ocr_text_unverified`: OCR text is evidence for a person to check, never a ruling.

**The engine** is Tesseract through the `tesserocr` wheel, which bundles the library, with the English model vendored
in `deploy/tessdata` and pinned by sha256 (`TESSDATA_SHA256`). Without the wheel or the model, OCR is reported
`ocr_unavailable` and nothing is invented.

**Budget.** A run stops after `budget_seconds` (default `DEFAULT_BUDGET_SECONDS`): what was read is kept, what was not
is listed. Only a complete run is stored write-once (`ocr.json`); an incomplete one is stored as `ocr.partial.json`,
replaced by the next run, so a later run with more time can finish it. Results are deterministic for the same file,
engine and model, so the stored record never depends on timing.

Storage: `<artifact_store_dir>/manual_processing/<sha256>/manual-ocr-v1/`, beside the extraction and structure.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import time
import uuid
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from data import durable_store
from data import manual_processing as mp
from data import manual_structure as ms

STAGE_VERSION = "manual-ocr-v1"
OCR_STATUS = ms.OCR_STATUS  # "ocr_text_unverified"
MIN_FIGURE_AREA = 0.02  # a figure covers at least this share of its page
REPEATED_ON_PAGES = 3  # an image on this many pages or more is a banner or logo
MIN_WORD_CONFIDENCE = 70  # Tesseract's per-word confidence, 0-100
RENDER_DPI = 200  # image-only pages; enough for printed text, and half the memory of 300 dpi
MIN_FIGURE_WIDTH_PX = 1600  # small images are enlarged to this width before reading
MAX_FIGURE_WIDTH_PX = 2400  # large ones are reduced to it, and to at most MAX_FIGURE_PIXELS: the hosted instance
MAX_FIGURE_PIXELS = 4_000_000  # has 512 MB, and Tesseract reading a full-size 8-megapixel figure took the process from
#                                250 MB to 450 MB (measured on the 2025 manual's cover)
DEFAULT_BUDGET_SECONDS = 900
TESSDATA_DIR = Path(__file__).resolve().parent.parent / "deploy" / "tessdata"
TESSDATA_SHA256 = "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"

Engine = Callable[[Any], list[tuple[str, float]]]  # PIL image -> [(word, confidence 0-100)]


class OcrError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class TesseractEngine:
    """Tesseract through tesserocr, one API instance per run (initialising it costs more than reading a figure)."""

    name = "tesseract"

    def __init__(self, tessdata_dir: Path) -> None:
        import tesserocr

        self._tesserocr = tesserocr
        self.version = tesserocr.tesseract_version().split()[1]
        self.model_sha256 = TESSDATA_SHA256
        self._api = tesserocr.PyTessBaseAPI(path=str(tessdata_dir), lang="eng")

    def __call__(self, image) -> list[tuple[str, float]]:
        api, level = self._api, self._tesserocr.RIL.WORD
        api.SetImage(image)
        api.Recognize()
        words: list[tuple[str, float]] = []
        iterator = api.GetIterator()
        try:
            for word in [] if iterator is None else self._tesserocr.iterate_level(iterator, level):
                try:
                    text = word.GetUTF8Text(level)
                except RuntimeError:  # tesserocr's "No text returned": an element with no text, not an error
                    continue
                if text and text.strip():
                    words.append((text.strip(), float(word.Confidence(level))))
        except RuntimeError:  # the same, raised by the iterator on an image with no text at all
            pass
        finally:
            api.Clear()  # free this image's recognition results before the next one
        return words

    def close(self) -> None:
        self._api.End()


def default_engine(tessdata_dir: Path | None = None) -> TesseractEngine | None:
    """The installed engine with the pinned model, or None (OCR unavailable, and said so)."""
    directory = Path(tessdata_dir or os.environ.get("STRATAI_TESSDATA_DIR") or TESSDATA_DIR)
    model = directory / "eng.traineddata"
    try:
        if hashlib.sha256(model.read_bytes()).hexdigest() != TESSDATA_SHA256:
            return None  # an unknown model is never used
        return TesseractEngine(directory)
    except (ImportError, OSError, RuntimeError):
        return None


def engine_available(tessdata_dir: Path | None = None) -> bool:
    engine = default_engine(tessdata_dir)
    if engine is None:
        return False
    engine.close()
    return True


@functools.lru_cache(maxsize=4)
def _engine_installed(tessdata_dir: str | None = None) -> bool:
    """engine_available, remembered for the process (checking starts the engine, about 0.2 s)."""
    return engine_available(Path(tessdata_dir) if tessdata_dir else None)


def _text(words: list[tuple[str, float]]) -> tuple[str, float, int]:
    kept = [(w, c) for w, c in words if c >= MIN_WORD_CONFIDENCE]
    confidence = round(sum(c for _, c in kept) / len(kept) / 100, 3) if kept else 0.0
    return " ".join(w for w, _ in kept), confidence, len(kept)


def _figures(document, pdfium_raw) -> list[dict[str, Any]]:
    """Distinct figure images: their first page, every page they appear on, and their data hash."""
    seen: dict[str, dict[str, Any]] = {}
    pages_of: dict[str, set[int]] = defaultdict(set)
    for index in range(len(document)):
        page = document[index]
        width, height = page.get_size()
        for obj in page.get_objects(filter=[pdfium_raw.FPDF_PAGEOBJ_IMAGE], max_depth=3):
            left, bottom, right, top = obj.get_bounds()
            if max(0.0, right - left) * max(0.0, top - bottom) / (width * height) < MIN_FIGURE_AREA:
                continue
            key = hashlib.sha256(obj.get_data(decode_simple=False)).hexdigest()
            pages_of[key].add(index + 1)
            seen.setdefault(key, {"image_sha256": key, "page": index + 1, "_index": index})
    return [{**figure, "pages": sorted(pages_of[key])} for key, figure in seen.items()]


def read_document(content: bytes, structure: dict[str, Any], engine: Engine | None, *,
                  budget_seconds: float = DEFAULT_BUDGET_SECONDS, clock: Callable[[], float] = time.monotonic,
                  engine_info: dict[str, Any] | None = None) -> dict[str, Any]:
    """The OCR record for one structured manual (pure apart from the clock that enforces the budget)."""
    pages_block = structure.get("ocr") or {}
    image_only = list(pages_block.get("image_only_pages", []))
    base = {"stage_version": STAGE_VERSION, "manual_sha256": structure["manual_sha256"],
            "season": structure["season"], "blank_pages": list(pages_block.get("blank_pages", [])),
            "image_only_pages": image_only, "status_label": OCR_STATUS}
    if engine is None:
        return {**base, "status": "ocr_unavailable", "complete": True, "results": [], "skipped": [],
                "unprocessed": [{"kind": "page", "page": n} for n in image_only], "figures_found": None,
                "note": "no OCR engine is installed: image-only pages and figures are not searchable, and no text "
                        "was invented"}
    try:
        import pypdfium2
        import pypdfium2.raw as pdfium_raw
    except ImportError:
        return {**base, "status": "ocr_unavailable", "complete": True, "results": [], "skipped": [],
                "unprocessed": [{"kind": "page", "page": n} for n in image_only], "figures_found": None,
                "note": "pypdfium2 is not installed, so pages cannot be rendered for OCR"}
    started = clock()
    results: list[dict[str, Any]] = []
    unprocessed: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    with ms.PDFIUM_LOCK:
        document = pypdfium2.PdfDocument(content)
        try:
            figures = _figures(document, pdfium_raw)
        finally:
            document.close()
    work = [{"kind": "page", "page": n} for n in image_only]
    for figure in sorted(figures, key=lambda f: (f["page"], f["image_sha256"])):
        if set(figure["pages"]) <= set(image_only):
            continue  # printed only on image-only pages, which are read whole: never read twice
        if len(figure["pages"]) >= REPEATED_ON_PAGES:
            skipped.append({"kind": "figure", "page": figure["page"], "pages": figure["pages"],
                            "image_sha256": figure["image_sha256"], "reason": "repeated_banner_or_logo"})
        else:
            work.append({"kind": "figure", **figure})
    for item in work:
        if clock() - started > budget_seconds:
            unprocessed.append({k: v for k, v in item.items() if not k.startswith("_")})
            continue
        try:
            with ms.PDFIUM_LOCK:
                document = pypdfium2.PdfDocument(content)
                try:
                    if item["kind"] == "page":
                        image = document[item["page"] - 1].render(scale=RENDER_DPI / 72).to_pil()
                    else:
                        image = _figure_image(document, item, pdfium_raw)
                finally:
                    document.close()
            if image is None:
                raise OcrError("figure_not_found", "the figure could not be rendered")
            if item["kind"] == "figure":
                image = _sized(image)
            image = image.convert("RGB")
            text, confidence, words = _text(engine(image))
            error = None
            del image  # one image in memory at a time
        except Exception as exc:  # noqa: BLE001 -- one unreadable page or figure is recorded, never fatal
            text, confidence, words, error = "", 0.0, 0, f"{type(exc).__name__}: {exc}"
        results.append({"kind": item["kind"], "page": item["page"], "pages": item.get("pages", [item["page"]]),
                        "image_sha256": item.get("image_sha256"), "text": text, "confidence": confidence,
                        "words": words, "error": error, "status": OCR_STATUS})
    return {**base, "status": "ocr_applied", "complete": not unprocessed, "results": results, "skipped": skipped,
            "unprocessed": unprocessed, "figures_found": len(figures),
            "engine": engine_info or {"name": getattr(engine, "name", "custom"),
                                      "version": getattr(engine, "version", None),
                                      "model_sha256": getattr(engine, "model_sha256", None)},
            "thresholds": {"min_figure_area": MIN_FIGURE_AREA, "repeated_on_pages": REPEATED_ON_PAGES,
                           "min_word_confidence": MIN_WORD_CONFIDENCE, "render_dpi": RENDER_DPI,
                           "figure_width_px": [MIN_FIGURE_WIDTH_PX, MAX_FIGURE_WIDTH_PX],
                           "max_figure_pixels": MAX_FIGURE_PIXELS},
            "note": "OCR text is machine-read and unverified: check the cited page before relying on it"}


def _sized(image):
    """A figure enlarged to MIN_FIGURE_WIDTH_PX when small, reduced to MAX_FIGURE_WIDTH_PX and MAX_FIGURE_PIXELS when
    large (proportions kept)."""
    width, height = image.width, max(image.height, 1)
    if width < MIN_FIGURE_WIDTH_PX:
        target = MIN_FIGURE_WIDTH_PX
    else:
        target = min(width, MAX_FIGURE_WIDTH_PX, int((MAX_FIGURE_PIXELS * width / height) ** 0.5))
    if target == width:
        return image
    return image.resize((target, max(1, round(height * target / width))))


def _figure_image(document, item: dict[str, Any], pdfium_raw):
    """The figure image alone (its own pixels with its mask), from its first page."""
    page = document[item["page"] - 1]
    for obj in page.get_objects(filter=[pdfium_raw.FPDF_PAGEOBJ_IMAGE], max_depth=3):
        if hashlib.sha256(obj.get_data(decode_simple=False)).hexdigest() == item["image_sha256"]:
            return obj.get_bitmap(render=True).to_pil()
    return None


# --- storage and the stage -----------------------------------------------------------------------------------------


def stage_dir(store_dir: Path, sha256: str) -> Path:
    return mp.ledger_dir(store_dir, sha256).parent / STAGE_VERSION


def record(store_dir: Path, manual: dict[str, Any]) -> dict[str, Any] | None:
    """The stored OCR record for this file: the complete one, else the latest partial one, else None."""
    directory = stage_dir(store_dir, manual["content_sha256"])
    for name in ("ocr.json", "ocr.partial.json"):
        path = directory / name
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    return None


def _replace(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_bytes(content)
    os.replace(temporary, path)
    durable_store.persisted(path, "replaceable")


def ensure_ocr(database, store_dir: Path, manual_id: int, *, engine: Engine | None = None,
               use_default_engine: bool = True, budget_seconds: float = DEFAULT_BUDGET_SECONDS,
               tessdata_dir: Path | None = None) -> dict[str, Any]:
    """Run (or finish) the OCR stage for a structured manual and store its record. A complete record is write-once
    and returned as is; `ocr_unavailable` is never stored, so installing an engine later lets the stage run."""
    manual = mp.manual_meta(database, manual_id)
    structure = ms.season_structure(store_dir, manual)
    if structure is None:
        raise OcrError("not_structured", "the manual has not been structured yet")
    existing = record(store_dir, manual)
    if existing is not None and existing.get("complete"):
        return existing
    directory = stage_dir(store_dir, manual["content_sha256"])
    if not _claim(directory, manual_id):
        raise OcrError("ocr_running", "OCR of this manual is running now; check again shortly")
    owned = engine is None and use_default_engine
    active = default_engine(tessdata_dir) if owned else engine
    try:
        content = mp._manual_content(database, manual_id)  # noqa: SLF001 -- fail-closed sha256 check
        result = read_document(content, structure, active, budget_seconds=budget_seconds)
    finally:
        if owned and active is not None:
            active.close()
        (directory / "running").unlink(missing_ok=True)
    if result["status"] == "ocr_unavailable":
        return result
    payload = ms._canonical(result)  # noqa: SLF001 -- the same canonical JSON as the structure stage
    if result["complete"]:
        ms._write_once(directory / "ocr.json", payload)  # noqa: SLF001
        (directory / "ocr.partial.json").unlink(missing_ok=True)
        durable_store.removed(directory / "ocr.partial.json")
    else:
        _replace(directory / "ocr.partial.json", payload)
    return result


def _claim(directory: Path, manual_id: int) -> bool:
    """One OCR run per file at a time (a marker older than the shared 30-minute limit is stale and taken over)."""
    directory.mkdir(parents=True, exist_ok=True)
    marker = directory / "running"
    if marker.exists():
        if _running(directory):
            return False
        marker.unlink(missing_ok=True)
    try:
        fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump({"started_at": mp._now().isoformat(), "holder": f"manual {manual_id}"}, handle)  # noqa: SLF001
    return True


def _running(directory: Path) -> bool:
    try:
        marker = json.loads((directory / "running").read_text(encoding="utf-8"))
        return mp._now() - datetime.fromisoformat(marker["started_at"]) <= mp.STALE_LOCK  # noqa: SLF001
    except (OSError, ValueError, KeyError):
        return False


def state(store_dir: Path, manual: dict[str, Any], structure: dict[str, Any] | None) -> dict[str, Any]:
    """What the pages and the search say about OCR for this manual: its status and coverage."""
    running = _running(stage_dir(store_dir, manual["content_sha256"]))
    stored = record(store_dir, manual)
    pages_block = (structure or {}).get("ocr") or {}
    if stored is None:
        needs = bool(pages_block.get("image_only_pages"))
        idle = "not_run" if _engine_installed() else "ocr_unavailable"
        return {"status": "running" if running else idle, "complete": False, "image_only_pages": pages_block.get("image_only_pages", []),
                "blank_pages": pages_block.get("blank_pages", []), "figures_read": 0, "figures_with_text": 0,
                "unprocessed_pages": pages_block.get("image_only_pages", []), "needs_ocr_for_pages": needs}
    figures = [r for r in stored["results"] if r["kind"] == "figure"]
    page_results = {r["page"]: r for r in stored["results"] if r["kind"] == "page"}
    unread = [n for n in stored["image_only_pages"] if not (page_results.get(n) or {}).get("text")]
    return {"status": "running" if running else stored["status"], "complete": stored["complete"],
            "engine": stored.get("engine"),
            "image_only_pages": stored["image_only_pages"], "blank_pages": stored["blank_pages"],
            "figures_found": stored.get("figures_found"), "figures_read": len(figures),
            "figures_with_text": sum(1 for r in figures if r["text"]),
            "figures_unprocessed": sum(1 for u in stored["unprocessed"] if u["kind"] == "figure"),
            "unprocessed_pages": unread, "needs_ocr_for_pages": bool(unread)}


__all__ = ["DEFAULT_BUDGET_SECONDS", "OcrError", "STAGE_VERSION", "TESSDATA_SHA256", "TesseractEngine",
           "default_engine", "engine_available", "ensure_ocr", "read_document", "record", "state"]
