"""Page images of the finished sheet, for a visual check.

Tried in order: pdftoppm, pypdfium2, PyMuPDF (all render the PDF itself), then
LibreOffice, which can only draw the first page of a document, so it is given a
one-side copy of the sheet per side.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

PREVIEW_DPI = 150
TIMEOUT_S = 120


def _pdftoppm(pdf: Path, out: Path, base: str, pages: int) -> list:
    exe = shutil.which("pdftoppm")
    if not exe:
        return []
    with tempfile.TemporaryDirectory(prefix="sheet-prev-") as tmp:
        if subprocess.run([exe, "-png", "-r", str(PREVIEW_DPI), str(pdf), f"{tmp}/p"],
                          capture_output=True, timeout=TIMEOUT_S).returncode != 0:
            return []
        made = sorted(Path(tmp).glob("p-*.png"), key=lambda p: int(p.stem.split("-")[-1]))
        return [Path(shutil.move(str(src), str(out / f"{base}-p{i}.png"))) for i, src in enumerate(made, 1)]


def _pypdfium2(pdf: Path, out: Path, base: str, pages: int) -> list:
    import pypdfium2 as pdfium  # type: ignore

    doc = pdfium.PdfDocument(str(pdf))
    paths = []
    for i in range(len(doc)):
        path = out / f"{base}-p{i + 1}.png"
        doc[i].render(scale=PREVIEW_DPI / 72).to_pil().save(path)
        paths.append(path)
    return paths


def _pymupdf(pdf: Path, out: Path, base: str, pages: int) -> list:
    import fitz  # type: ignore

    paths = []
    with fitz.open(str(pdf)) as doc:
        for i, page in enumerate(doc, 1):
            path = out / f"{base}-p{i}.png"
            page.get_pixmap(dpi=PREVIEW_DPI).save(str(path))
            paths.append(path)
    return paths


PDF_RENDERERS = (("pdftoppm", _pdftoppm), ("pypdfium2", _pypdfium2), ("pymupdf", _pymupdf))


def render_pdf(pdf: Path, out: Path, base: str, pages: int) -> tuple:
    """(paths, renderer name). Empty paths if no PDF renderer is installed."""
    for name, render in PDF_RENDERERS:
        try:
            paths = render(pdf, out, base, pages)
        except ImportError:
            continue
        except Exception:  # a broken renderer: try the next one
            continue
        if paths:
            return paths, name
    return [], None


def render_side_docx(docx: Path, png: Path, page_w_pt: float, page_h_pt: float) -> bool:
    """Draw the first page of a one-side .docx with LibreOffice."""
    from .office import OfficeError, run_convert

    width = round(page_w_pt / 72 * PREVIEW_DPI)
    height = round(page_h_pt / 72 * PREVIEW_DPI)
    target = ('png:writer_png_Export:{"PixelWidth":{"type":"long","value":"%d"},'
              '"PixelHeight":{"type":"long","value":"%d"}}' % (width, height))
    try:
        run_convert(docx, docx.parent, target)
    except (OfficeError, subprocess.TimeoutExpired):
        return False
    made = docx.with_suffix(".png")
    if not made.exists():
        return False
    shutil.move(str(made), str(png))
    return True
