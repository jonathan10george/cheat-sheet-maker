"""Read where text and pictures landed in the PDF.

Coordinates are in points from the top-left of the page. pypdf is tried first,
then pdfplumber, then PyMuPDF; whichever is installed is used.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

# Without real glyph boxes, a line's ink is taken as 80% above the baseline and
# 20% below it, the split LibreOffice uses for exact line spacing.
ASCENT, DESCENT = 0.8, 0.2
SAME_LINE_PT = 1.2


@dataclass(frozen=True)
class Frag:
    page: int
    x: float
    baseline: float
    size: float
    text: str


@dataclass(frozen=True)
class Box:
    page: int
    x: float
    top: float
    bottom: float


@dataclass(frozen=True)
class PageText:
    pages: int
    sizes: tuple   # (width, height) per page
    frags: tuple   # Frag
    images: tuple  # Box


class MeasureError(RuntimeError):
    pass


def _mat_mul(a, b):
    return [a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3],
            a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
            a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5]]


def _with_pypdf(path: Path) -> PageText:
    from pypdf import PdfReader  # noqa: import inside so other readers can be tried

    reader = PdfReader(str(path))
    frags, images, sizes = [], [], []
    for pno, page in enumerate(reader.pages, 1):
        box = page.mediabox
        h = float(box.height)
        sizes.append((float(box.width), h))

        def on_text(text, cm, tm, _font, size, pno=pno, h=h):
            if not text or not text.strip():
                return
            m = _mat_mul(tm, cm)
            scale = math.hypot(m[2], m[3]) or 1.0
            frags.append(Frag(pno, m[4], h - m[5], float(size) * scale, text))

        def on_op(op, args, cm, _tm, pno=pno, h=h):
            if op == b"Do":
                top, bottom = h - (cm[5] + cm[3]), h - cm[5]
                images.append(Box(pno, cm[4], min(top, bottom), max(top, bottom)))

        page.extract_text(visitor_text=on_text, visitor_operand_before=on_op)
    return PageText(len(reader.pages), tuple(sizes), tuple(frags), tuple(images))


def _with_pdfplumber(path: Path) -> PageText:
    import pdfplumber  # type: ignore

    frags, images, sizes = [], [], []
    with pdfplumber.open(str(path)) as pdf:
        for pno, page in enumerate(pdf.pages, 1):
            sizes.append((float(page.width), float(page.height)))
            for w in page.extract_words(extra_attrs=["size"], keep_blank_chars=True):
                size = float(w.get("size") or (w["bottom"] - w["top"]))
                frags.append(Frag(pno, float(w["x0"]), float(w["bottom"]) - DESCENT * size, size, w["text"]))
            for im in page.images:
                images.append(Box(pno, float(im["x0"]), float(im["top"]), float(im["bottom"])))
        return PageText(len(pdf.pages), tuple(sizes), tuple(frags), tuple(images))


def _with_pymupdf(path: Path) -> PageText:
    import fitz  # type: ignore

    frags, images, sizes = [], [], []
    with fitz.open(str(path)) as doc:
        for pno, page in enumerate(doc, 1):
            sizes.append((float(page.rect.width), float(page.rect.height)))
            for block in page.get_text("dict")["blocks"]:
                if block.get("type") == 1:
                    x0, y0, _x1, y1 = block["bbox"]
                    images.append(Box(pno, x0, y0, y1))
                    continue
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        if span["text"].strip():
                            frags.append(Frag(pno, span["origin"][0], span["origin"][1], span["size"], span["text"]))
        return PageText(doc.page_count, tuple(sizes), tuple(frags), tuple(images))


READERS = (("pypdf", _with_pypdf), ("pdfplumber", _with_pdfplumber), ("pymupdf", _with_pymupdf))


def read_pdf(path: str | Path) -> PageText:
    """Positions of every text run and picture. Raises MeasureError if no reader works."""
    errors = []
    for name, reader in READERS:
        try:
            return reader(Path(path))
        except ImportError:
            errors.append(f"{name} not installed")
        except Exception as exc:  # a reader that chokes on this PDF: try the next one
            errors.append(f"{name}: {exc}")
    raise MeasureError("cannot read the PDF (" + "; ".join(errors) + "). Install pypdf: pip install pypdf")


@dataclass(frozen=True)
class Line:
    page: int
    col: int
    x: float
    top: float
    bottom: float
    text: str


def group_lines(pt: PageText, column_of) -> list:
    """Join runs that share a baseline in the same column into lines, top to bottom."""
    keyed = sorted(pt.frags, key=lambda f: (f.page, column_of(f.x), round(f.baseline, 1), f.x))
    lines, cur = [], []
    for f in keyed:
        if cur and (f.page != cur[0].page or column_of(f.x) != column_of(cur[0].x)
                    or abs(f.baseline - cur[0].baseline) > SAME_LINE_PT):
            lines.append(_line(cur, column_of))
            cur = []
        cur.append(f)
    if cur:
        lines.append(_line(cur, column_of))
    return lines


def _line(frags: list, column_of) -> Line:
    frags = sorted(frags, key=lambda f: f.x)
    size = max(f.size for f in frags)
    base = max(f.baseline for f in frags)
    return Line(frags[0].page, column_of(frags[0].x), frags[0].x, base - ASCENT * size, base + DESCENT * size,
                "".join(f.text for f in frags))
