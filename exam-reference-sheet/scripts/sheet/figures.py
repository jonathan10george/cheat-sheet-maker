"""Figures: SVG drawings are turned into high-resolution PNGs for the .docx.

Renderers are tried in order of quality. LibreOffice is the last resort: its SVG
import substitutes fonts, so when it is the only renderer, draw figures with
matplotlib and give the builder the PNG instead.

A rendered PNG is cached under a hash of the SVG's bytes and its pixel width, so a
replaced drawing, two drawings that share a file name, and one drawing used at two
widths each print as they should.
"""
from __future__ import annotations

import hashlib
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree
from xml.parsers import expat

from .docx_body import Figure
from .layout import TWIPS_PER_INCH

FIGURE_DPI = 576
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
TIMEOUT_S = 120
CHROME = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
          "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
LIB_DIRS_MAC = "/opt/homebrew/lib:/usr/local/lib"
LABEL_FONT = "Liberation Sans"  # bundled in assets/fonts for figure labels
FONT_FAMILY = re.compile(r'font-family\s*=\s*"[^"]*"')
FONT_FAMILY_CSS = re.compile(r"font-family\s*:\s*[^;\"]*")
HASH_CHARS = 16   # hex digits of the SVG's SHA-256 in a cached PNG's name
STEM_CHARS = 60   # the start of the SVG's own name, kept in the cached PNG's name for people
NUMBER = r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?"
ENTITY_REF = re.compile(r"&([A-Za-z_:][\w.:-]*);")
XML_ENTITIES = frozenset({"amp", "lt", "gt", "quot", "apos"})
LENGTH = re.compile(rf"\s*({NUMBER})\s*([A-Za-z]*)\s*")
VIEW_BOX_SEP = re.compile(r"[\s,]+")
# CSS pixels per unit: an SVG without a viewBox draws in CSS pixels.
CSS_PX = {"": 1.0, "px": 1.0, "pt": 4 / 3, "pc": 16.0, "in": 96.0, "cm": 96 / 2.54, "mm": 96 / 25.4}


class FigureError(RuntimeError):
    pass


def png_size(path: Path) -> tuple:
    head = Path(path).read_bytes()[:24]
    if head[:8] != PNG_MAGIC:
        raise FigureError(f"{path} is not a PNG file")
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def svg_size(path: Path) -> tuple:
    """The drawing's width and height in its own units, from the root <svg> element only:
    its viewBox first, then its width and height."""
    root = _svg_root(Path(path))
    size = _view_box_size(root.get("viewBox")) or _width_height(root)
    if size is None:
        raise FigureError(f"{path}: give the <svg> a viewBox so its size is known")
    return size


def _svg_root(path: Path):
    """The file's root element. Only its start tag is read; nested elements never count."""
    try:
        with open(path, "rb") as f:
            _event, root = next(ElementTree.iterparse(f, events=("start",)))
    except ElementTree.ParseError as exc:
        raise FigureError(f"{path}: not a readable SVG file ({exc})") from exc
    except OSError as exc:
        raise FigureError(f"{path}: cannot be read ({exc.strerror or exc})") from exc
    tag = root.tag.rsplit("}", 1)[-1]
    if tag != "svg":
        raise FigureError(f"{path}: not an SVG drawing (its root element is <{tag}>, not <svg>)")
    return root


def _view_box_size(value) -> tuple | None:
    """(width, height) from a viewBox's four numbers; None if it is missing or unusable."""
    parts = [p for p in VIEW_BOX_SEP.split(value or "") if p]
    if len(parts) != 4 or not all(re.fullmatch(NUMBER, p) for p in parts):
        return None
    width, height = float(parts[2]), float(parts[3])
    return (width, height) if _usable(width) and _usable(height) else None


def _width_height(root) -> tuple | None:
    width, height = _length_px(root.get("width")), _length_px(root.get("height"))
    return (width, height) if width and height else None


def _length_px(value) -> float | None:
    """An absolute length in CSS pixels; None for a percentage, an em or no length at all."""
    match = LENGTH.fullmatch(value or "")
    unit = match.group(2).lower() if match else None
    if unit not in CSS_PX:
        return None
    px = float(match.group(1)) * CSS_PX[unit]
    return px if _usable(px) else None


def _usable(size: float) -> bool:
    return size > 0 and math.isfinite(size)


def _font_env(extra: dict | None = None) -> dict:
    """The environment for a renderer: on Linux, fontconfig also sees the bundled label font."""
    from .fonts import write_fontconfig

    env = dict(os.environ, **(extra or {}))
    if platform.system() == "Linux":
        env["FONTCONFIG_FILE"] = str(write_fontconfig())
    return env


def _run(cmd: list, env=None, cwd=None) -> bool:
    try:
        return subprocess.run(cmd, capture_output=True, timeout=TIMEOUT_S, env=env or _font_env(),
                              cwd=cwd).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _cairosvg(svg: Path, png: Path, width: int, height: int) -> bool:
    """cairosvg in a child Python. A child started with -c imports from its working folder first, so it
    runs in the PNG's folder (the builder's own), never in the folder the build was started from."""
    if not sys.executable:
        return False
    svg, png = Path(svg).resolve(), Path(png).resolve()
    env = _font_env({"DYLD_FALLBACK_LIBRARY_PATH": LIB_DIRS_MAC} if platform.system() == "Darwin" else None)
    code = ("import sys, cairosvg; cairosvg.svg2png(url=sys.argv[1], write_to=sys.argv[2], "
            "output_width=int(sys.argv[3]), output_height=int(sys.argv[4]), background_color='white')")
    return _run([sys.executable, "-c", code, str(svg), str(png), str(width), str(height)], env, cwd=str(png.parent))


def _rsvg(svg: Path, png: Path, width: int, height: int) -> bool:
    exe = shutil.which("rsvg-convert")
    return bool(exe) and _run([exe, "-w", str(width), "-h", str(height), "-b", "white", "-o", str(png), str(svg)])


def _inkscape(svg: Path, png: Path, width: int, height: int) -> bool:
    exe = shutil.which("inkscape")
    return bool(exe) and _run([exe, str(svg), "--export-type=png", f"--export-filename={png}",
                               f"--export-width={width}", f"--export-height={height}", "--export-background=white"])


def _chrome(svg: Path, png: Path, width: int, height: int) -> bool:
    exe = next((c for c in (shutil.which(n) or n for n in CHROME) if os.path.exists(c)), None)
    if not exe:
        return False
    w, h = svg_size(svg)
    css_w, css_h = 1000, max(1, round(1000 * h / w))
    with tempfile.TemporaryDirectory(prefix="sheet-fig-") as tmp:
        page = Path(tmp) / "fig.html"
        page.write_text(f'<!doctype html><meta charset="utf-8"><body style="margin:0;background:#fff">'
                        f'<img src="{svg.resolve().as_uri()}" style="display:block;width:{css_w}px;height:{css_h}px">', encoding="utf-8")
        ok = _run([exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                   "--no-default-browser-check", "--allow-file-access-from-files", f"--user-data-dir={tmp}/profile",
                   f"--force-device-scale-factor={width / css_w}", f"--window-size={css_w},{css_h}",
                   f"--screenshot={png}", page.as_uri()])
    return ok


def _libreoffice(svg: Path, png: Path, width: int, height: int) -> bool:
    from .office import OfficeError, run_convert

    with tempfile.TemporaryDirectory(prefix="sheet-fig-") as tmp:
        copy = Path(tmp) / "fig.svg"
        text = svg.read_text(encoding="utf-8", errors="replace")
        text = FONT_FAMILY_CSS.sub("font-family: Liberation Sans", FONT_FAMILY.sub('font-family="Liberation Sans"', text))
        copy.write_text(text, encoding="utf-8")
        target = ('png:draw_png_Export:{"PixelWidth":{"type":"long","value":"%d"},'
                  '"PixelHeight":{"type":"long","value":"%d"}}' % (width, height))
        try:
            run_convert(copy, Path(tmp), target)
        except (OfficeError, subprocess.TimeoutExpired):
            return False
        out = Path(tmp) / "fig.png"
        if not out.exists():
            return False
        shutil.move(str(out), str(png))
    return True


RENDERERS = (("cairosvg", _cairosvg), ("rsvg-convert", _rsvg), ("inkscape", _inkscape),
             ("chrome", _chrome), ("libreoffice", _libreoffice))


def renderers() -> tuple:
    """Best first. On a Mac, Chrome draws bold labels; cairo there cannot find the label font."""
    if platform.system() == "Darwin":
        return tuple(sorted(RENDERERS, key=lambda r: r[0] != "chrome"))
    return RENDERERS


def _check_well_formed(svg: Path) -> None:
    """Chrome draws a broken-image icon for malformed XML and reports success, so the whole file is
    read first. expat builds no tree, so a large drawing costs little."""
    declared = set(XML_ENTITIES)
    parser = expat.ParserCreate(namespace_separator=" ")  # namespace-aware, as the renderers are
    parser.SkippedEntityHandler = lambda name, is_parameter: _undefined_entity(svg, name, is_parameter)
    parser.EntityDeclHandler = lambda name, is_parameter, *_: is_parameter or declared.add(name)
    # Expand, not plain DefaultHandler, so declared entities still expand; start tags arrive as written.
    parser.DefaultHandlerExpand = lambda data: _attribute_entities(svg, data, declared)
    # Text, CDATA included, goes here, so only markup reaches the default handler: a CDATA line such as
    # "<p>price&nbsp;P</p>" is text, not a start tag. An undefined entity in text still raises above.
    parser.CharacterDataHandler = lambda data: None
    try:
        with open(svg, "rb") as f:
            parser.ParseFile(f)
    except expat.ExpatError as exc:
        raise FigureError(f"{svg}: not a readable SVG file ({exc})") from exc


def _undefined_entity(svg: Path, name: str, is_parameter: bool) -> None:
    """With an external DOCTYPE, expat skips an entity it does not know instead of failing, but the
    renderers do not read the DTD either, so &nbsp; and the like still break the drawing."""
    if not is_parameter:
        raise FigureError(f"{svg}: not a readable SVG file (undefined entity &{name};)")


def _attribute_entities(svg: Path, data: str, declared: set) -> None:
    """With an external DOCTYPE, expat also drops an unknown entity inside an attribute value
    (fill="&bg;") without telling any handler, so each start tag is read as written. Comments and
    processing instructions are not entity-parsed, so they are left alone."""
    if not data.startswith("<") or data.startswith(("<!", "<?")):
        return
    for name in ENTITY_REF.findall(data):
        if name not in declared:
            raise FigureError(f"{svg}: not a readable SVG file (undefined entity &{name};)")


def _is_png(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(len(PNG_MAGIC)) == PNG_MAGIC
    except OSError:
        return False


def svg_to_png(svg: Path, png: Path, width_px: int) -> str:
    """Render svg -> png at width_px. Returns the renderer used; raises FigureError if none works.
    Renderers write a scratch file that replaces png only once it holds a PNG, so a failed or
    interrupted render never leaves a file that a later build would take as cached."""
    svg, png = Path(svg).resolve(), Path(png).resolve()
    _check_well_formed(svg)
    w, h = svg_size(svg)
    height_px = max(1, round(width_px * h / w))
    png.parent.mkdir(parents=True, exist_ok=True)
    part = png.with_name(f"{png.stem}.{os.getpid()}.part.png")
    try:
        for name, render in renderers():
            part.unlink(missing_ok=True)
            if render(svg, part, width_px, height_px) and _is_png(part):
                os.replace(part, png)
                return name
    finally:
        part.unlink(missing_ok=True)
    raise FigureError(f"no SVG renderer worked for {svg.name}. Draw it with matplotlib instead and point the "
                      "figure's src at the PNG (save at 600 dpi, as wide as the column).")


def figure_key(block: dict) -> tuple:
    """How prepare() files a figure block: by file and width, so one file at two widths gives two pictures."""
    return block["src_path"], float(block.get("width", 1.0))


def cached_png(svg: Path, cache: Path, width_px: int) -> Path:
    """Where the PNG of this SVG at this pixel width is cached: named by a hash of the SVG's bytes."""
    digest = hashlib.sha256(Path(svg).read_bytes()).hexdigest()[:HASH_CHARS]
    return Path(cache) / f"{Path(svg).stem[:STEM_CHARS]}-{digest}-{width_px}.png"


def _picture(src: Path, cache: Path, width_px: int) -> tuple:
    """(PNG path, how it was made) for one figure file at one pixel width."""
    if src.suffix.lower() == ".png":
        return src, "png"
    png = cached_png(src, cache, width_px)
    if _is_png(png):
        return png, "cached"
    return png, svg_to_png(src, png, width_px)


def _figure(block: dict, cache: Path, column_px: int) -> tuple:
    """(Figure, how its PNG was made) for one figure block."""
    frac = figure_key(block)[1]
    try:
        png, used = _picture(Path(block["src_path"]), cache, max(1, round(column_px * frac)))
        w, h = png_size(png)
    except OSError as exc:
        raise FigureError(f"{block['src']}: {exc.strerror or exc}") from exc
    return Figure(str(png), w, h, block.get("alt", ""), frac), used


def prepare(sheet, layout, cache: Path) -> tuple:
    """Every figure block -> Figure (PNG ready). Returns (figures by figure_key, notes, and how each
    file was made, by its src as written in the content file)."""
    figs, notes, made = {}, [], {}
    column_px = round(layout.colw / TWIPS_PER_INCH * FIGURE_DPI)
    for block in (b for side in sheet.sides for b in side.blocks if b["type"] == "figure"):
        key, src = figure_key(block), block["src"]
        if key in figs:
            continue
        figs[key], used = _figure(block, cache, column_px)
        if made.get(src, "cached") == "cached":
            made[src] = used  # a file drawn at two widths reports its renderer over "cached"
        note = (f"{src}: rendered by LibreOffice, whose SVG fonts are approximate; check it, "
                "or redraw it with matplotlib")
        if used == "libreoffice" and note not in notes:
            notes.append(note)
    return figs, notes, made
