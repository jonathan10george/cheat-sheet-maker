"""Content blocks -> WordprocessingML body paragraphs and tables.

Hand-written XML, so the builder needs no Python packages. Inline marks in text:
**bold**, !!red warning!!, `monospace`, [[chip]]. A newline starts a new line
inside the same item. Blanks typed at the start of a line print as no-break spaces
(see hold_indent), so only a section bar's number chip opens a line with a blank.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from itertools import groupby

from .layout import ITEM_INDENT, Layout

WHITE, DARK = "FFFFFF", "111111"
TRAP_FILL, TRAP_INK, METHOD_INK = "FBD0D0", "B01212", "154C9C"
TABLE_RULE, TABLE_FILL, HEAD_FILL = "9A9A9A", "F3F3F3", "E4E4E4"
BOX_FILL, BOX_RULE = "EDEDED", "7A7A7A"
MONO = "Courier New"
EMU_PER_TWIP = 635
# Reference sizes from the 9.5 pt letter sheet; other presets scale them.
REF_BODY_HP = 19
SECTION_BEFORE, SECTION_AFTER, SECTION_EXTRA_LINE = 36, 14, 8
TAG_DROP_HP = 2  # a section bar's lesson tag prints this much smaller than the body (but never below the minimum)
FIGURE_SPACE = 24
TABLE_LINE_TRIM = 10
SPACER_LINE = 40
BREAK_LINE = 20  # a paragraph that only carries a column break is this thin (twips)
COLUMN_BREAK = '<w:r><w:br w:type="column"/></w:r>'
MICRO_SIGN = "\u00b5"  # often typed for the Greek mu in units such as µM
NBSP = "\u00a0"  # a no-break space: as wide as a blank, but it reads back from the PDF as nothing
CHIP_PAD = NBSP  # one each side of a [[chip]]
# Blanks or tabs that start a printed line, past any opening ** !! or ` mark: at the start of a text,
# or after a line break typed in it (BREAK_BLANKS: only there).
LINE_START_BLANKS = re.compile(r"(^|\n)((?:\*\*|!!|`)*)([ \t]+)")
BREAK_BLANKS = re.compile(r"(\n)((?:\*\*|!!|`)*)([ \t]+)")
EDGE_BLANKS = re.compile(r"^[ \t]+|[ \t]+$")
APOSTROPHES = "'\u2019"  # ' and ’ join a run of letters in a title: McNemar’s, DNA’s
# The start of a run up to an apostrophe inside it: the part that decides the run's case.
STEM = re.compile(f"[{APOSTROPHES}]*[^{APOSTROPHES}]*")
INVALID_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
TOKEN = re.compile(r"(\*\*.+?\*\*|!!.+?!!|`.+?`|\[\[.+?\]\])")


def esc(text: str) -> str:
    text = INVALID_XML.sub("", text)
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def hold_indent(text: str, starts_line: bool = True) -> str:
    """The text with each blank or tab that starts a printed line as a no-break space: at its start
    (unless starts_line is False, for text that follows other text on its line) and after each line
    break. It prints just as wide, but reads back from the PDF as nothing, so no body line opens with a
    blank and a number the way a section bar's number chip does (fit.BAR_CHIP)."""
    pattern = LINE_START_BLANKS if starts_line else BREAK_BLANKS
    return pattern.sub(lambda m: m.group(1) + m.group(2) + NBSP * len(m.group(3)), text)


def chip_text(inner: str) -> str:
    """A [[chip]] as printed: its no-break pads, and blanks or tabs at either end of its text as no-break
    spaces too, so a line that wraps at a chip never opens with a blank."""
    return CHIP_PAD + EDGE_BLANKS.sub(lambda m: NBSP * len(m.group()), inner) + CHIP_PAD


def esc_attr(text: str) -> str:
    """esc() for an attribute value, which also needs its quotes escaped."""
    return esc(text).replace('"', "&quot;").replace("'", "&apos;")


def _is_greek(char: str) -> bool:
    return char == MICRO_SIGN or unicodedata.name(char, "").startswith("GREEK")


def _in_run(char: str) -> bool:
    """Letters, digits and apostrophes make up a run; anything else ends it."""
    return char.isalnum() or char in APOSTROPHES


def _keeps_case(run: str) -> bool:
    """Notation whose case carries meaning: a Greek letter (μM, α), or a capital after the first letter
    together with a lowercase letter (pH, mRNA, DNase, HbA1c), so DNA and H2O print in capitals. Letters
    after an apostrophe inside the run follow those before it: McNemar’s keeps its case, DNA’s does not."""
    letters = [c for c in STEM.match(run).group() if c.isalpha()]
    if any(_is_greek(c) for c in letters):
        return True
    return any(c.isupper() for c in letters[1:]) and any(c.islower() for c in letters)


def display_title(title: str, caps: bool = True) -> str:
    """A section title as its bar prints it: in capitals, except runs of letters, digits and apostrophes
    whose case carries meaning ("Km, Vmax and pH" -> "KM, VMAX AND pH"). With caps=False, as written."""
    if not caps:
        return title
    runs = ("".join(group) for _joined, group in groupby(title, key=_in_run))
    return "".join(run if _keeps_case(run) else run.upper() for run in runs)


def section_spacing(layout: Layout) -> tuple:
    """A section bar's (space before, line height, space after) in twips; they grow with the body size."""
    scale = layout.preset.body_hp / REF_BODY_HP
    before, after, extra = (int(round(twips * scale))
                            for twips in (SECTION_BEFORE, SECTION_AFTER, SECTION_EXTRA_LINE))
    return before, layout.preset.line + extra, after


@dataclass(frozen=True)
class Figure:
    path: str
    width_px: int
    height_px: int
    descr: str
    width_frac: float = 1.0


class Body:
    """Collects the body XML for one document, side by side."""

    def __init__(self, layout: Layout):
        self.layout = layout
        self.sz = layout.preset.body_hp
        self.line = layout.preset.line
        self.scale = self.sz / REF_BODY_HP
        self.parts: list = []
        self.media: list = []  # (rel id, file name in the package, source path)
        self._breaks = 0  # column breaks waiting for the next block
        self._chip = DARK

    # ---------- runs
    def run(self, text, b=False, i=False, color=None, shd=None, sz=None, font=None, u=False) -> str:
        if text == "":
            return ""
        size = max(sz or self.sz, self.layout.min_hp)
        rp = []
        if font:
            rp.append(f'<w:rFonts w:ascii="{font}" w:hAnsi="{font}" w:cs="{font}"/>')
        if b:
            rp.append("<w:b/><w:bCs/>")
        if i:
            rp.append("<w:i/><w:iCs/>")
        if color:
            rp.append(f'<w:color w:val="{color}"/>')
        rp.append(f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>')
        if u:
            rp.append('<w:u w:val="single"/>')
        if shd:
            rp.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{shd}"/>')
        pieces = esc(text.replace("\t", " ")).split("\n")
        inner = '</w:t><w:br/><w:t xml:space="preserve">'.join(pieces)
        return f'<w:r><w:rPr>{"".join(rp)}</w:rPr><w:t xml:space="preserve">{inner}</w:t></w:r>'

    def rich(self, text: str, color=None, sz=None, b=False) -> str:
        sz = sz or self.sz
        out = []
        for part in TOKEN.split(text):
            if not part:
                continue
            if part.startswith("**") and part.endswith("**") and len(part) > 4:
                out.append(self.run(part[2:-2], b=True, color=color, sz=sz))
            elif part.startswith("!!") and part.endswith("!!") and len(part) > 4:
                out.append(self.run(part[2:-2], b=True, color=TRAP_INK, sz=sz))
            elif part.startswith("[[") and part.endswith("]]") and len(part) > 4:
                out.append(self.run(chip_text(part[2:-2]), b=True, color=WHITE, shd=self._chip, sz=sz - 1))
            elif part.startswith("`") and part.endswith("`") and len(part) > 2:
                out.append(self.run(part[1:-1], b=True, font=MONO, sz=sz - 3, color=color))
            else:
                out.append(self.run(part, b=b, color=color, sz=sz))
        return "".join(out)

    # ---------- paragraphs
    def ppr(self, before=0, after=0, line=None, rule="exact", left=0, hanging=0, shd=None, jc=None,
            keep=False, tabs=None, bdr=None, keep_lines=False) -> str:
        line = self.line if line is None else line
        x = ["<w:pPr>"]
        if keep:
            x.append("<w:keepNext/>")
        if keep_lines:
            x.append("<w:keepLines/>")
        x.append('<w:widowControl w:val="0"/>')
        if bdr:
            sides = "".join(f'<w:{s} w:val="single" w:sz="6" w:space="1" w:color="{bdr}"/>' for s in ("top", "left", "bottom", "right"))
            x.append(f"<w:pBdr>{sides}</w:pBdr>")
        if shd:
            x.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{shd}"/>')
        if tabs:
            x.append("<w:tabs>" + "".join(f'<w:tab w:val="{v}" w:pos="{p}"/>' for v, p in tabs) + "</w:tabs>")
        x.append(f'<w:spacing w:before="{before}" w:after="{after}" w:line="{line}" w:lineRule="{rule}"/>')
        if left or hanging:
            x.append(f'<w:ind w:left="{left}" w:hanging="{hanging}"/>')
        if jc:
            x.append(f'<w:jc w:val="{jc}"/>')
        x.append("</w:pPr>")
        return "".join(x)

    def _paragraph(self, ppr: str, runs: str) -> None:
        """A paragraph. The last waiting column break starts it; the others come first, each in a
        paragraph of its own, so two breaks in a row leave an empty column."""
        if self._breaks:
            self._flush_breaks(keep=1)
            runs = COLUMN_BREAK + runs
            self._breaks = 0
        self.parts.append(f"<w:p>{ppr}{runs}</w:p>")

    def _flush_breaks(self, keep: int = 0) -> None:
        """Turn all but `keep` waiting column breaks into hair-thin break-only paragraphs."""
        while self._breaks > keep:
            self.parts.append(f"<w:p>{self.ppr(line=BREAK_LINE)}{COLUMN_BREAK}</w:p>")
            self._breaks -= 1

    def colbreak(self) -> None:
        self._breaks += 1

    def _s(self, twips: int) -> int:
        return int(round(twips * self.scale))

    # ---------- blocks
    def section(self, num: int, title: str, tag: str, fill: str, ink: str, caps: bool = True) -> None:
        self._chip = ink
        tag_run = self.run(hold_indent(tag, starts_line=False), b=True, color=ink, sz=self.sz - TAG_DROP_HP)
        runs = (self.run(f" {num} ", b=True, color=WHITE, shd=ink)  # the only line that opens with a blank
                + self.run(" " + hold_indent(display_title(title, caps), starts_line=False), b=True, color=DARK)
                + (('<w:r><w:tab/></w:r>' + tag_run) if tag else ""))
        before, line, after = section_spacing(self.layout)
        ppr = self.ppr(before=before, after=after, line=line, shd=fill, keep=True,
                       tabs=[("right", self.layout.colw)])
        self._paragraph(ppr, runs)

    def item(self, label: str, text: str, kind: str = "fact", keep_lines: bool = False) -> None:
        colon = ":" if (text and label and label[-1] not in "?!:.") else ""
        shown = hold_indent(label) + colon
        if not label:
            lab = ""
        elif kind == "trap":
            lab = self.run(shown, b=True, color=TRAP_INK, shd=TRAP_FILL)
        elif kind == "method":
            lab = self.run(shown, b=True, color=METHOD_INK)
        else:
            lab = self.run(shown, b=True)
        body = self.rich((" " if label else "") + hold_indent(text, starts_line=not label)) if text else ""
        indent = self._s(ITEM_INDENT)
        self._paragraph(self.ppr(left=indent, hanging=indent, keep_lines=keep_lines), lab + body)

    def para(self, text: str, shd=None, bdr=None, after=0) -> None:
        self._paragraph(self.ppr(shd=shd, bdr=bdr, after=after), self.rich(hold_indent(text)))

    def box(self, text: str) -> None:
        self.para(text, shd=BOX_FILL, bdr=BOX_RULE, after=self._s(20))

    def figure(self, fig: Figure) -> None:
        n = len(self.media) + 1
        rid, name = f"rIdImg{n}", f"fig{n}.png"
        self.media.append((rid, name, fig.path))
        cx = int(self.layout.colw * fig.width_frac) * EMU_PER_TWIP
        cy = int(round(cx * fig.height_px / fig.width_px))
        self._paragraph(self.ppr(before=self._s(FIGURE_SPACE), after=self._s(FIGURE_SPACE), line=240, rule="auto", jc="center"),
                        f"<w:r>{_drawing(n, rid, name, cx, cy, fig.descr)}</w:r>")

    def table(self, rows: list, widths: list, head: bool = True, plain: bool = False, head_fill: str = HEAD_FILL) -> None:
        self._flush_breaks()
        sz = self.sz - 1
        borders = "".join(f'<w:{s} w:val="single" w:sz="4" w:space="0" w:color="{TABLE_RULE}"/>'
                          for s in ("top", "left", "bottom", "right", "insideH", "insideV"))
        # CT_TblPr order: tblW, tblBorders, tblLayout, tblCellMar.
        x = [f'<w:tbl><w:tblPr><w:tblW w:w="{sum(widths)}" w:type="dxa"/><w:tblBorders>{borders}</w:tblBorders>'
             '<w:tblLayout w:type="fixed"/>'
             '<w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="40" w:type="dxa"/>'
             '<w:bottom w:w="0" w:type="dxa"/><w:right w:w="30" w:type="dxa"/></w:tblCellMar></w:tblPr>'
             "<w:tblGrid>" + "".join(f'<w:gridCol w:w="{w}"/>' for w in widths) + "</w:tblGrid>"]
        for ri, row in enumerate(rows):
            x.append("<w:tr><w:trPr><w:cantSplit/></w:trPr>")
            for ci, cell in enumerate(row):
                is_head = head and ri == 0
                fill = head_fill if is_head else (TABLE_FILL if (ci == 0 and not plain) else None)
                shd = f'<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/>' if fill else ""
                bold = is_head or (ci == 0 and not plain)
                text = self.rich(hold_indent(str(cell)), sz=sz, b=bold)  # a number cell prints as written: 30, 0.05
                x.append(f'<w:tc><w:tcPr><w:tcW w:w="{widths[ci]}" w:type="dxa"/>{shd}</w:tcPr>'
                         f"<w:p>{self.ppr(line=self.line - self._s(TABLE_LINE_TRIM))}{text}</w:p></w:tc>")
            x.append("</w:tr>")
        x.append("</w:tbl>")
        self.parts.append("".join(x))
        self.parts.append(f'<w:p>{self.ppr(line=SPACER_LINE)}{self.run(" ", sz=2)}</w:p>')

    def end_side(self, sect_pr: str) -> None:
        """Close a side: a hair-thin paragraph carries the side's section properties. Column breaks
        still waiting have nothing after them on this side, so they are dropped."""
        self._breaks = 0
        self.parts.append(f'<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="20" w:lineRule="exact"/>{sect_pr}</w:pPr></w:p>')


def _drawing(n: int, rid: str, name: str, cx: int, cy: int, descr: str) -> str:
    a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    pic = "http://schemas.openxmlformats.org/drawingml/2006/picture"
    return (f'<w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{cx}" cy="{cy}"/>'
            f'<wp:effectExtent l="0" t="0" r="0" b="0"/><wp:docPr id="{n}" name="Figure {n}" descr="{esc_attr(descr)}"/>'
            f'<wp:cNvGraphicFramePr><a:graphicFrameLocks xmlns:a="{a}" noChangeAspect="1"/></wp:cNvGraphicFramePr>'
            f'<a:graphic xmlns:a="{a}"><a:graphicData uri="{pic}"><pic:pic xmlns:pic="{pic}">'
            f'<pic:nvPicPr><pic:cNvPr id="{n}" name="{name}"/><pic:cNvPicPr/></pic:nvPicPr>'
            f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic>'
            "</wp:inline></w:drawing>")
