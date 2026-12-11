"""Sheet content -> document body and banners (one section and one banner per side)."""
from __future__ import annotations

from .content import Sheet
from .docx_body import HEAD_FILL, Body
from .docx_package import banner, header_rid, sect_pr
from .figures import figure_key
from .layout import Layout


def table_widths(block: dict, colw: int) -> list:
    """Cell widths in twips from the block's fractions (equal widths if none given)."""
    ncol = len(block["rows"][0])
    fracs = block.get("widths") or [1 / ncol] * ncol
    widths = [int(round(colw * f)) for f in fracs]
    widths[-1] = colw - sum(widths[:-1])
    return widths


def _block(body: Body, sheet: Sheet, layout: Layout, figs: dict, b: dict, num: int) -> None:
    kind = b["type"]
    if kind == "section":
        unit = sheet.unit(b["unit"])
        body.section(num, b["title"], b.get("tag", ""), unit.fill, unit.ink, caps=b.get("caps", True) is not False)
    elif kind == "item":
        body.item(b["label"], b.get("text", ""), b.get("kind", "fact"), bool(b.get("keep_lines")))
    elif kind == "text":
        body.para(b["text"])
    elif kind == "box":
        body.box(b["text"])
    elif kind == "figure":
        body.figure(figs[figure_key(b)])
    elif kind == "rows":
        body.table([[r] for r in b["rows"]], [layout.colw], head=False, plain=True)
    elif kind == "table":
        head_fill = sheet.unit(b["unit"]).fill if b.get("unit") in sheet.units else HEAD_FILL
        body.table(b["rows"], table_widths(b, layout.colw), head=bool(b.get("head", True)),
                   plain=bool(b.get("plain", False)), head_fill=head_fill)
    elif kind == "colbreak":
        body.colbreak()


def compose(sheet: Sheet, layout: Layout, figs: dict, index: list, sizes=None, only_side: int | None = None) -> tuple:
    """Build (body, headers). sizes is a banner_fit.BannerSizes (None = preset sizes).
    With only_side, the document holds that side alone, still numbered as in the full sheet."""
    body = Body(layout)
    emitted = [si for si in range(len(sheet.sides)) if only_side is None or si == only_side]
    num = 0
    for si, side in enumerate(sheet.sides):
        emit = si in emitted
        for b in side.blocks:
            if b["type"] == "section":
                num += 1
            if emit:
                _block(body, sheet, layout, figs, b, num)
        if emit and si != emitted[-1]:
            body.end_side(sect_pr(layout, header_rid(emitted.index(si))))
    headers = [banner(body, sheet, si, index[si], sizes.index_hp[si] if sizes else None,
                      sizes.legend_hp if sizes else None) for si in emitted]
    return body, headers
