"""Layout checks that need the page geometry: text that cannot wrap and will be cut
or broken mid-word because one unbreakable piece is wider than its line, figure labels
that print too small, and figures taller than a column."""
from __future__ import annotations

import math
import re
from pathlib import Path

from .content import Sheet
from .docx_body import TAG_DROP_HP, display_title, hold_indent, section_spacing
from .layout import ITEM_INDENT, TWIPS_PER_PT, Layout
from .metrics import width_pt

MARKS = re.compile(r"\*\*|!!|\[\[|\]\]")
MONO_EM = 0.6           # Courier/Liberation Mono advance, in em
TABLE_CELL_PAD = 70     # left + right cell margins in body tables, twips
SAFETY = 0.98


def _pieces(text: str) -> list:
    """Unbreakable pieces: split at ordinary spaces and newlines, never at no-break spaces."""
    return [p for p in re.split(r"[ \n\t]+", text) if p]


def _piece_width(piece: str, size_pt: float, bold: bool) -> float:
    total = 0.0
    for i, chunk in enumerate(piece.split("`")):
        clean = MARKS.sub("", chunk)
        if i % 2:  # inside backticks: monospace, 1.5 pt smaller
            total += len(clean) * MONO_EM * (size_pt - 1.5)
        else:
            total += width_pt(clean, size_pt, bold)
    return total


def _too_wide(text: str, size_pt: float, avail_pt: float, bold: bool) -> list:
    return [p for p in _pieces(text) if _piece_width(p, size_pt, bold) > avail_pt * SAFETY]


def wrap_warnings(sheet: Sheet, layout: Layout) -> list:
    """Words wider than their line, measured as they print: a blank typed at the start of a line prints as
    a no-break space (docx_body.hold_indent), so it widens the word after it."""
    line_w = (layout.colw - 2 * ITEM_INDENT) / TWIPS_PER_PT
    out = []
    for si, side in enumerate(sheet.sides):
        for bi, b in enumerate(side.blocks):
            where = f"sides[{si}].blocks[{bi}]"
            if b["type"] in ("item", "text", "box"):
                text = hold_indent(b.get("text", ""), starts_line=not (b["type"] == "item" and b["label"]))
                out += [f"{where}: '{piece[:40]}' is wider than the column and will break mid-word; "
                        "add a normal space inside it" for piece in _too_wide(text, layout.body_pt, line_w, False)]
            elif b["type"] in ("table", "rows"):
                out += _cell_wrap_warnings(b, where, layout)
    return out


def _cell_wrap_warnings(b: dict, where: str, layout: Layout) -> list:
    """Words wider than their cell in a table or rows block."""
    from .compose import table_widths

    rows = [[r] for r in b["rows"]] if b["type"] == "rows" else b["rows"]
    widths = [layout.colw] if b["type"] == "rows" else table_widths(b, layout.colw)
    plain = b["type"] == "rows" or b.get("plain", False)
    head = b["type"] == "table" and b.get("head", True)
    out = []
    for ri, row in enumerate(rows):
        for ci, cell in enumerate(row):
            avail = (widths[ci] - TABLE_CELL_PAD) / TWIPS_PER_PT
            bold = (head and ri == 0) or (ci == 0 and not plain)
            out += [f"{where}: '{piece[:40]}' is wider than its table cell (row {ri + 1}, column {ci + 1}); "
                    "widen that column or shorten the word"
                    for piece in _too_wide(hold_indent(cell), layout.body_pt - 0.5, avail, bold)]
    return out


FONT_SIZE = re.compile(r"font-size\s*[:=]\s*[\"']?\s*(\d+(?:\.\d*)?|\.\d+)\s*(px|pt)?", re.I)
MIN_LABEL_PT = 5.5      # below this, figure labels are hard to read on paper
LABEL_SLACK_PT = 0.05   # rounding allowance before a label counts as under the floor
PT_UNIT = 4 / 3         # a "pt" font size in SVG is 4/3 user units
HEIGHT_SLACK_PT = 0.01  # rounding allowance before a figure counts as taller than a column
FIT_MARGIN_PT = 0.5     # room kept for pixel and twip rounding when naming a width that fits
# LibreOffice sets a figure at the top of a column a little below the column's top edge: 0.18 to
# 0.19 em of the body size, measured on letter and index cards, typed and handwriting, and with
# larger body sizes. A figure fits a column only if it is shorter than the column by that much.
FIGURE_OVERHEAD_EM = 0.2
WIDTH_STEPS = 100       # suggested widths are whole hundredths of the column
TAB_MIN_GAP_PT = 3.0    # the least room a section bar's right tab leaves before its lesson tag
LINE_BREAK = None       # among a section bar's pieces: a line break typed in its title or tag


def figure_font_warnings(sheet: Sheet, layout: Layout) -> list:
    """Figures that print badly: an SVG whose smallest label prints below the exam's minimum
    (or 5.5 pt), and any figure taller than a column, which can never fit. A figure is scaled
    to its share of the column width, so its own units shrink or grow with it."""
    floor = max(MIN_LABEL_PT, sheet.min_font_pt or 0)
    first_bars = _first_bar_lines(sheet, layout)
    out = []
    for si, side in enumerate(sheet.sides):
        for bi, b in enumerate(side.blocks):
            if b["type"] == "figure":
                out += _figure_warnings(b, f"sides[{si}].blocks[{bi}]", layout, floor, first_bars[si])
    return out


def bar_lines(layout: Layout, num: int, title: str, tag: str = "", caps: bool = True) -> int:
    """How many lines a section bar takes: its number chip, its title as printed and its lesson tag,
    wrapped at spaces in the column as LibreOffice wraps it (a shade early, to be safe). A line break
    typed in the title or tag starts a new line, as it does on the sheet."""
    size = layout.body_pt
    tag_pt = max(layout.preset.body_hp - TAG_DROP_HP, layout.min_hp) / 2  # the tag's size as printed
    pieces = [width_pt(f" {num} ", size, True)] + _title_pieces(display_title(title, caps), size)
    pieces += _tag_pieces(tag, tag_pt) if tag else []
    lines, used = 1, 0.0
    for width in pieces:
        if width is LINE_BREAK:
            lines, used = lines + 1, 0.0
        elif used and used + width > layout.colw_pt * SAFETY:
            lines, used = lines + 1, width
        else:
            used += width
    return lines


def _title_pieces(title: str, size: float) -> list:
    """The width of each word of a printed title, with the space before it, and LINE_BREAK for each
    line break. A tab prints as a space."""
    out = []
    for k, line in enumerate(title.split("\n")):
        out += ([LINE_BREAK] if k else []) + [width_pt(" " + w, size, True) for w in re.split("[ \t]", line) if w]
    return out


def _tag_pieces(tag: str, size: float) -> list:
    """The lesson tag: its first line set at the right tab, at least TAB_MIN_GAP_PT past the title,
    and each line after a line break from the left edge."""
    first, *rest = tag.replace("\t", " ").split("\n")
    out = [TAB_MIN_GAP_PT + width_pt(first, size, True)]
    for line in rest:
        out += [LINE_BREAK, width_pt(line, size, True)]
    return out


def _first_bar_lines(sheet: Sheet, layout: Layout) -> list:
    """For each side, the lines its first section bar takes (sections are numbered across sides)."""
    out, num = [], 0
    for side in sheet.sides:
        bars = [b for b in side.blocks if b["type"] == "section"]
        first = bars[0] if bars else None
        out.append(bar_lines(layout, num + 1, first["title"], first.get("tag", ""), first.get("caps", True))
                   if first else 1)
        num += len(bars)
    return out


def _figure_warnings(b: dict, where: str, layout: Layout, floor: float, first_bar_lines: int = 1) -> list:
    path = Path(b["src_path"])
    size = _drawing_size(path)
    if size is None:
        return []  # figures.prepare reports a drawing whose size it cannot read
    frac = float(b.get("width", 1.0))
    out = _height_warnings(b["src"], where, layout, size, frac, first_bar_lines)
    if path.suffix.lower() == ".svg":
        out += _label_warnings(b["src"], where, path, layout.colw_pt * frac / size[0], floor)
    return out


def _drawing_size(path: Path):
    """(width, height): an SVG's own units or a PNG's pixels; None when it cannot be read."""
    from .figures import FigureError, png_size, svg_size

    try:
        width, height = png_size(path) if path.suffix.lower() == ".png" else svg_size(path)
    except (FigureError, OSError):
        return None
    return (width, height) if width > 0 and height > 0 else None


def figure_room_pt(layout: Layout, first_bar_lines: int = 1) -> float:
    """The tallest figure a side can hold: a column less LibreOffice's offset at the top of a column.
    With one column there is no next column to move to, so the side's first section bar, as many
    lines as it wraps to, stays above it."""
    room = layout.lines_per_column * layout.line_pt - FIGURE_OVERHEAD_EM * layout.body_pt
    if layout.preset.columns == 1:
        before, line, after = section_spacing(layout)
        room -= (before + first_bar_lines * line + after) / TWIPS_PER_PT
    return room


def _height_warnings(src: str, where: str, layout: Layout, size: tuple, frac: float,
                     first_bar_lines: int = 1) -> list:
    """A figure taller than a column can never fit, whatever else is cut; name the widest that does."""
    room = figure_room_pt(layout, first_bar_lines)
    full = layout.colw_pt * size[1] / size[0]  # printed height at the full column width
    printed = full * frac
    if printed <= room + HEIGHT_SLACK_PT:
        return []
    best = math.floor((room - FIT_MARGIN_PT) / full * WIDTH_STEPS) / WIDTH_STEPS
    fix = (f'give it "width": {best:.2f} (the largest that fits) or redraw it shorter' if best > 0
           else f'redraw it shorter: even "width": {1 / WIDTH_STEPS:.2f} is too tall')
    return [f"{where}: {src} prints {printed:.0f} pt tall, taller than a column can hold ({room:.0f} pt), "
            f"so it cannot fit anywhere; {fix}"]


def _label_warnings(src: str, where: str, path: Path, pt_per_unit: float, floor: float) -> list:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []  # figures.prepare reports a drawing it cannot read
    sizes = [float(m.group(1)) * (PT_UNIT if (m.group(2) or "").lower() == "pt" else 1)
             for m in FONT_SIZE.finditer(text) if float(m.group(1)) > 0]
    if not sizes:
        return []
    printed = min(sizes) * pt_per_unit
    if printed >= floor - LABEL_SLACK_PT:
        return []
    return [f"{where}: the smallest label in {src} prints at {printed:.1f} pt, under the {floor:g} pt floor; "
            "enlarge the labels or the figure"]
