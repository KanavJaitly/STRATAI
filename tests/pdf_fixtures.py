"""SYNTHETIC PDF fixtures for the Game Manual Manager tests: valid, multi-page PDFs with real extractable text,
written from raw PDF syntax (no PDF library needed). They are not game manuals and are never evidence."""

from __future__ import annotations


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(pages: list[str]) -> bytes:
    """A PDF with one page per string; each line of a string is a text line on that page."""
    objects: list[bytes] = []
    font_id = 3
    page_ids = [4 + 2 * i for i in range(len(pages))]
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i, text in enumerate(pages):
        lines = text.split("\n")
        stream = "BT /F1 11 Tf 14 TL 50 760 Td " + " ".join(f"({_escape(line)}) Tj T*" for line in lines) + " ET"
        content = stream.encode("latin-1")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 {font_id} "
                       f"0 R >> >> /Contents {page_ids[i] + 1} 0 R >>".encode())
        objects.append(b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream")
    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def manual_pages(season: int = 2027, game: str = "SYNTHETICA") -> list[str]:
    """A SYNTHETIC miniature 'manual' exercising every extraction rule."""
    return [
        f"{season} FIRST Robotics Competition {game}\nGame Manual\nRevision 1.0\nJanuary 6, {season}",
        "5 ARENA\n5.1 Overview\nThe ARENA includes the FIELD and the scoring elements.",
        "6 MATCH Play\n6.1 Match periods\nThe AUTO period lasts 15 seconds.\nThe TELEOP period lasts 2 minutes and "
        "15 seconds.",
        "6.2 Scoring\nCORAL in the trough: 3 points\nALGAE in the net: 4 points\nLEAVE: 2 points\nThe ENDGAME begins "
        "with 20 seconds remaining.",
        "6.3 Ranking Points\nA team earns 3 Ranking Points for a win.\nThe AUTO RP is earned when every robot leaves.",
        "11 Tournaments\n11.1 Alliance Selection\nEight (8) ALLIANCES are formed in Alliance Selection.\n11.2 "
        "Playoffs\nThe playoff tournament is double-elimination with Finals best-of-three.",
    ]


def make_positioned_pdf(pages: list[list[tuple[float, float, str]]]) -> bytes:
    """A PDF whose text runs are drawn at given points: one (x, y, text) per run, y measured from the bottom. For
    tables, whose columns are known only by position. SYNTHETIC, like every fixture here."""
    objects: list[bytes] = []
    page_ids = [4 + 2 * i for i in range(len(pages))]
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i, runs in enumerate(pages):
        stream = " ".join(f"BT /F1 10 Tf {x} {y} Td ({_escape(text)}) Tj ET" for x, y, text in runs)
        content = stream.encode("latin-1")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> "
                       f">> /Contents {page_ids[i] + 1} 0 R >>".encode())
        objects.append(b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream")
    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def _word_image(words: str, width: int = 1400, height: int = 260):
    """A raster image of `words` in large black type on white (SYNTHETIC; for OCR tests)."""
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    draw.text((40, 70), words, fill="black", font=ImageFont.load_default(size=96))
    return image


def with_images(pdf: bytes, *, image_pages: list[str] = (), figures: list[tuple[int, str]] = (),
                banner_pages: list[int] = ()) -> bytes:
    """`pdf` with images added through pypdfium2 (SYNTHETIC): a new page per `image_pages` entry holding only an image
    of those words; a figure of the given words on each (page number, words) of `figures`; and one identical banner
    image on every page of `banner_pages` (the kind of repeated image the OCR stage skips)."""
    import io

    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(pdf)

    def place(page, image, left: float, bottom: float, width: float, height: float) -> None:
        obj = pdfium.PdfImage.new(document)
        obj.set_bitmap(pdfium.PdfBitmap.from_pil(image))
        obj.set_matrix(pdfium.PdfMatrix().scale(width, height).translate(left, bottom))
        page.insert_obj(obj)
        page.gen_content()

    for words in image_pages:
        page = document.new_page(612, 792)
        place(page, _word_image(words), 60, 400, 490, 91)
    for number, words in figures:
        place(document[number - 1], _word_image(words), 60, 200, 490, 91)
    banner = _word_image("BANNER", 900, 120)
    for number in banner_pages:
        place(document[number - 1], banner, 50, 730, 512, 60)
    out = io.BytesIO()
    document.save(out)
    document.close()
    return out.getvalue()
