"""The banner on each side, the section properties, and the .docx package itself."""
from __future__ import annotations

import zipfile
from pathlib import Path

from . import fonts
from .content import Sheet
from .docx_body import DARK, WHITE, Body, esc
from .layout import Layout

NAVY, GOLD, STRIP = "1E2A44", "FFD966", "F1F1F1"
SUBTITLE_DROP_HP = 5     # subtitle is this much smaller than the title
LEGEND_TAB_INSET = 150   # right tab for the legend, in from the text edge
LINE_END = "\u2060"      # word joiner: keeps the last chip's padding from counting as trailing blanks
HEADER_TAIL_LINE = 20
FOOTER_DIST = 200
TAB_STOP = 360
ZOOM = 140

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
NS = f'xmlns:w="{W}" xmlns:r="{R}" xmlns:wp="{WP}"'
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
XML_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'


def index_widths(layout: Layout) -> list:
    """Index-strip cell widths that line up with the body columns below them."""
    n, colw, gut = layout.preset.columns, layout.colw, layout.preset.gutter
    if n == 1:
        return [layout.textw]
    widths = [colw + gut // 2] + [colw + gut] * (n - 2) + [colw + gut // 2]
    widths[-1] += layout.textw - sum(widths)
    return widths


def banner(body: Body, sheet: Sheet, side_index: int, index_cols: list, index_hp: tuple | None = None,
           legend_hp: int | None = None) -> str:
    """Header XML for one side: the navy title bar and (if the preset has it) the section index.

    index_hp gives each index cell's chip size and legend_hp the legend's (see banner_fit).
    """
    lay, p = body.layout, body.layout.preset
    side = sheet.sides[side_index]
    title_hp = max(p.title_hp, lay.min_hp)
    chip = max(p.chip_hp, lay.min_hp)
    widths = index_widths(lay)
    mar = ('<w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="70" w:type="dxa"/>'
           '<w:bottom w:w="0" w:type="dxa"/><w:right w:w="40" w:type="dxa"/></w:tblCellMar>')
    x = [f'<w:tbl><w:tblPr><w:tblW w:w="{lay.textw}" w:type="dxa"/><w:tblLayout w:type="fixed"/>{mar}</w:tblPr>'
         "<w:tblGrid>" + "".join(f'<w:gridCol w:w="{w}"/>' for w in widths) + "</w:tblGrid>"]
    title = (body.run(sheet.title, b=True, color=WHITE, sz=title_hp)
             + body.run(f"    {side.label}    ", b=True, color=GOLD, sz=title_hp)
             + body.run(side.subtitle, b=True, color=WHITE, sz=title_hp - SUBTITLE_DROP_HP))
    tabs = None
    legend = [u for u in sheet.units.values() if u.legend] if p.legend else []
    if legend:
        tabs = [("right", lay.textw - LEGEND_TAB_INSET)]
        # LibreOffice lets trailing blanks overhang a right tab, which pushed the last chip past the
        # tab and clipped its final letter. A word joiner (zero width, not a blank) ends the line.
        # No-break spaces also work but leave hairline seams inside the shaded chips.
        size = legend_hp or chip
        title += "<w:r><w:tab/></w:r>" + body.run(" ", sz=size).join(
            body.run(f" {u.name} ", b=True, color=DARK, shd=u.fill, sz=size) for u in legend
        ) + body.run(LINE_END, sz=size)
    span = f'<w:gridSpan w:val="{len(widths)}"/>' if len(widths) > 1 else ""
    x.append(f'<w:tr><w:trPr><w:trHeight w:val="{p.row1}" w:hRule="exact"/></w:trPr><w:tc><w:tcPr>'
             f'<w:tcW w:w="{lay.textw}" w:type="dxa"/>{span}<w:shd w:val="clear" w:color="auto" w:fill="{NAVY}"/>'
             f'<w:vAlign w:val="center"/></w:tcPr><w:p>{body.ppr(line=title_hp * 10 + 30, tabs=tabs)}{title}</w:p></w:tc></w:tr>')
    if lay.has_index:
        x.append(f'<w:tr><w:trPr><w:trHeight w:val="{p.row2}" w:hRule="exact"/></w:trPr>')
        for ci, w in enumerate(widths):
            hp = index_hp[ci] if index_hp and ci < len(index_hp) else chip
            chips = "".join(
                body.run(f" {num} ", b=True, color=WHITE, shd=sheet.unit(uid).ink, sz=hp)
                + body.run(f" {short}  ", b=True, color=DARK, shd=sheet.unit(uid).fill, sz=hp) + body.run(" ", sz=hp)
                for num, short, uid in (index_cols[ci] if ci < len(index_cols) else []))
            x.append(f'<w:tc><w:tcPr><w:tcW w:w="{w}" w:type="dxa"/><w:shd w:val="clear" w:color="auto" w:fill="{STRIP}"/>'
                     f'<w:vAlign w:val="center"/></w:tcPr><w:p>{body.ppr(line=chip * 10 + 50)}{chips}</w:p></w:tc>')
        x.append("</w:tr>")
    x.append("</w:tbl>")
    tail = f'<w:p>{body.ppr(line=HEADER_TAIL_LINE)}{body.run(" ", sz=2)}</w:p>'
    return f"{XML_HEAD}<w:hdr {NS}>{''.join(x)}{tail}</w:hdr>"


def sect_pr(layout: Layout, header_rid: str) -> str:
    p = layout.preset
    orient = ' w:orient="landscape"' if p.page_w > p.page_h else ""
    return (f'<w:sectPr><w:headerReference w:type="default" r:id="{header_rid}"/><w:type w:val="nextPage"/>'
            f'<w:pgSz w:w="{p.page_w}" w:h="{p.page_h}"{orient}/>'
            f'<w:pgMar w:top="{layout.top}" w:right="{p.margin}" w:bottom="{p.margin}" w:left="{p.margin}" '
            f'w:header="{p.margin}" w:footer="{FOOTER_DIST}" w:gutter="0"/>'
            f'<w:cols w:num="{p.columns}" w:space="{p.gutter}" w:equalWidth="1"/></w:sectPr>')


def header_rid(side_index: int) -> str:
    return f"rIdHdr{side_index + 1}"


def _styles(layout: Layout) -> str:
    f, sz = fonts.FAMILY, layout.preset.body_hp
    return (f"{XML_HEAD}<w:styles {NS}><w:docDefaults><w:rPrDefault><w:rPr>"
            f'<w:rFonts w:ascii="{f}" w:hAnsi="{f}" w:eastAsia="{f}" w:cs="{f}"/><w:sz w:val="{sz}"/>'
            f'<w:szCs w:val="{sz}"/><w:lang w:val="en-US"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr>'
            f'<w:spacing w:before="0" w:after="0" w:line="{layout.preset.line}" w:lineRule="exact"/></w:pPr>'
            '</w:pPrDefault></w:docDefaults><w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
            '<w:name w:val="Normal"/><w:qFormat/></w:style><w:style w:type="paragraph" w:styleId="Header">'
            '<w:name w:val="header"/><w:basedOn w:val="Normal"/></w:style></w:styles>')


def _settings(embed: bool) -> str:
    emb = "<w:embedTrueTypeFonts/>" if embed else ""
    return (f'{XML_HEAD}<w:settings {NS}><w:zoom w:percent="{ZOOM}"/>{emb}<w:defaultTabStop w:val="{TAB_STOP}"/>'
            '<w:compat><w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" '
            'w:val="15"/></w:compat></w:settings>')


def _font_table(embed: bool) -> tuple:
    """fontTable.xml, its relationships, and the obfuscated font parts."""
    tags = {"Regular": "embedRegular", "Bold": "embedBold", "Italic": "embedItalic", "BoldItalic": "embedBoldItalic"}
    entries, rels, parts = [], [], []
    if embed:
        for i, (style, path) in enumerate(fonts.font_files().items(), 1):
            key = fonts.font_key(style)
            entries.append(f'<w:{tags[style]} r:id="rIdFont{i}" w:fontKey="{key}"/>')
            rels.append(f'<Relationship Id="rIdFont{i}" Type="{REL}/font" Target="fonts/font{i}.odttf"/>')
            parts.append((f"word/fonts/font{i}.odttf", fonts.obfuscate(path.read_bytes(), key)))
    table = (f'{XML_HEAD}<w:fonts {NS}><w:font w:name="{fonts.FAMILY}"><w:charset w:val="00"/>'
             f'<w:family w:val="roman"/><w:pitch w:val="variable"/>{"".join(entries)}</w:font></w:fonts>')
    rel_xml = f'{XML_HEAD}<Relationships xmlns="{PKG_REL}">{"".join(rels)}</Relationships>'
    return table, rel_xml, parts


def _content_types(n_headers: int, embed: bool) -> str:
    base = "application/vnd.openxmlformats-officedocument.wordprocessingml"
    over = [("/word/document.xml", f"{base}.document.main+xml"), ("/word/styles.xml", f"{base}.styles+xml"),
            ("/word/settings.xml", f"{base}.settings+xml"), ("/word/fontTable.xml", f"{base}.fontTable+xml"),
            ("/docProps/core.xml", "application/vnd.openxmlformats-package.core-properties+xml")]
    over += [(f"/word/header{i + 1}.xml", f"{base}.header+xml") for i in range(n_headers)]
    font_ct = '<Default Extension="odttf" ContentType="application/vnd.openxmlformats-officedocument.obfuscatedFont"/>' if embed else ""
    overrides = "".join(f'<Override PartName="{part}" ContentType="{ctype}"/>' for part, ctype in over)
    return (f'{XML_HEAD}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
            f'{font_ct}{overrides}</Types>')


def write_docx(body: Body, sheet: Sheet, headers: list, path: Path, embed_fonts: bool = True) -> Path:
    """Write the package. `body.parts` must already hold every side, each closed with end_side."""
    last_sect = sect_pr(body.layout, header_rid(len(headers) - 1))
    document = f'{XML_HEAD}<w:document {NS}><w:body>{"".join(body.parts)}{last_sect}</w:body></w:document>'
    rels = [f'<Relationship Id="rIdStyles" Type="{REL}/styles" Target="styles.xml"/>',
            f'<Relationship Id="rIdSettings" Type="{REL}/settings" Target="settings.xml"/>',
            f'<Relationship Id="rIdFonts" Type="{REL}/fontTable" Target="fontTable.xml"/>']
    rels += [f'<Relationship Id="{header_rid(i)}" Type="{REL}/header" Target="header{i + 1}.xml"/>' for i in range(len(headers))]
    rels += [f'<Relationship Id="{rid}" Type="{REL}/image" Target="media/{name}"/>' for rid, name, _ in body.media]
    table, table_rels, font_parts = _font_table(embed_fonts)
    core = (f'{XML_HEAD}<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            f'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{esc(sheet.doc_title)}</dc:title></cp:coreProperties>')
    path = Path(path)
    tmp = path.with_suffix(".docx.part")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _content_types(len(headers), embed_fonts))
        z.writestr("_rels/.rels", f'{XML_HEAD}<Relationships xmlns="{PKG_REL}">'
                   f'<Relationship Id="rId1" Type="{REL}/officeDocument" Target="word/document.xml"/>'
                   f'<Relationship Id="rId2" Type="{PKG_REL}/metadata/core-properties" Target="docProps/core.xml"/></Relationships>')
        z.writestr("docProps/core.xml", core)
        z.writestr("word/document.xml", document)
        z.writestr("word/styles.xml", _styles(body.layout))
        z.writestr("word/settings.xml", _settings(embed_fonts))
        z.writestr("word/fontTable.xml", table)
        if embed_fonts:
            z.writestr("word/_rels/fontTable.xml.rels", table_rels)
        for i, hdr in enumerate(headers):
            z.writestr(f"word/header{i + 1}.xml", hdr)
        z.writestr("word/_rels/document.xml.rels", f'{XML_HEAD}<Relationships xmlns="{PKG_REL}">{"".join(rels)}</Relationships>')
        for name, data in font_parts:
            z.writestr(name, data)
        for _, name, src in body.media:
            z.write(src, f"word/media/{name}")
    tmp.replace(path)
    return path
