"""Load a sheet's content JSON, check it, and fill in defaults.

The content file is data written by Claude (or by hand). Problems that would
break the build are errors; problems that only hurt the sheet are warnings.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from . import metrics
from .fit import norm
from .layout import LAYOUT_KEYS, finite

FORMAT_ID = "exam-reference-sheet/1"

# Unit colors: (pastel fill, dark ink).
PALETTE = {
    "yellow": ("FFEF9A", "6B5500"),
    "green": ("C9EDC4", "1D5E20"),
    "blue": ("C8DFFB", "174A8C"),
    "orange": ("FFD7B0", "8A4300"),
    "purple": ("E2D2F8", "4B2A86"),
    "teal": ("C4ECEA", "0E5E5A"),
    "gray": ("E4E4E4", "333333"),
}
DEFAULT_COLORS = ("yellow", "green", "blue", "orange", "purple", "teal", "gray")

# Required fields of each block type, in the order they are checked.
BLOCK_FIELDS = {
    "section": ("title", "unit"),
    "item": ("label",),
    "rows": ("rows",),
    "table": ("rows",),
    "figure": ("src",),
    "text": ("text",),
    "box": ("text",),
    "colbreak": (),
}
# Block fields that must be strings wherever they appear; null is an error too.
TEXT_KEYS = ("text", "label", "title", "tag", "short", "alt", "source")
# Block fields that must be true or false wherever they appear; "no", 0 and null are errors.
FLAG_KEYS = ("caps", "head", "plain", "keep_lines")
NOTE_PREFIX = "_"  # keys that start with this are the writer's notes, never settings
RULE_KEYS = ("paper", "sides_allowed", "mode", "min_font_pt")  # the only keys "rules" may hold
TOP_KEYS = ("format", "title", "doc_title", "rules", "layout", "units", "sides")  # the only top-level keys
# Characters EB Garamond lacks are named one by one up to this many; the rest are counted, so a
# sheet in a script it does not cover (CJK, Thai) gets a short report, not one line per character.
GLYPHS_NAMED = 12
GLYPHS_SAMPLED = 8
ITEM_KINDS = ("fact", "trap", "method")
SOURCE_TYPES = ("item", "rows", "table", "figure", "text", "box")
FIGURE_SUFFIXES = (".svg", ".png")
MAX_SIDES = 8
WIDTHS_SLACK = 0.02  # table widths may add up to 1 give or take this
MARK = re.compile(r"(\*\*|!!|`|\[\[|\]\])")
EMOJI = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0000FE0F]")
DASHES = ("\N{EM DASH}", "\N{EN DASH}")

# How a text field prints: with inline marks, exactly as typed, in capitals, or not on the sheet.
MARKED, TYPED, CAPS, HIDDEN = "marked", "typed", "caps", "hidden"
BLOCK_TEXTS = {
    "section": (("title", CAPS), ("short", TYPED), ("tag", TYPED)),
    "item": (("label", TYPED), ("text", MARKED)),
    "text": (("text", MARKED),),
    "box": (("text", MARKED),),
    "figure": (("alt", HIDDEN),),
}
# A mark in a field printed as typed. A lone "!!" is punctuation, so only a pair counts.
TYPED_MARK = re.compile(r"\*\*|`|\[\[|\]\]|!!.+?!!")
# Fields that print in the banner, whose rows have a fixed height: a line break there hides the rest.
BANNER_PLACE = re.compile(r"title|units\[\d+\]\.name|sides\[\d+\]\.(?:label|subtitle)"
                          r"|sides\[\d+\]\.blocks\[\d+\]\.short")
# The renderer's inline tokens; a `code` token prints in a mono font, not EB Garamond.
INLINE_TOKEN = re.compile(r"(\*\*.+?\*\*|!!.+?!!|`.+?`|\[\[.+?\]\])")
NO_GLYPH_NEEDED = ("\N{NO-BREAK SPACE}", "\N{WORD JOINER}")
CONTROL_CATEGORIES = ("Cc", "Cf")


class ContentError(ValueError):
    """The content file cannot be built; the message says where and why."""


@dataclass(frozen=True)
class Unit:
    id: str
    name: str
    fill: str
    ink: str
    legend: bool


@dataclass(frozen=True)
class Side:
    label: str
    subtitle: str
    blocks: tuple


@dataclass(frozen=True)
class Sheet:
    title: str
    doc_title: str
    paper: str
    mode: str
    sides_allowed: int
    min_font_pt: float | None
    layout: dict
    units: dict
    sides: tuple
    base_dir: Path
    warnings: tuple = field(default=())
    # The warnings about keys that can drop an exam rule (an unknown top-level key or rule). They also
    # start `warnings`; the build report prints them ahead of every other warning.
    rule_warnings: tuple = field(default=())

    def unit(self, uid: str) -> Unit:
        return self.units[uid]


class _WrittenInt(int):
    """A whole number from the content file that remembers how it was written."""

    written = ""


class _WrittenFloat(float):
    """A number from the content file that remembers how it was written, so 1.960 stays 1.960."""

    written = ""


def _written(kind: type, text: str):
    number = kind(text)
    number.written = text
    return number


def _whole_number(text: str):
    """A whole number as written. One with more digits than Python turns into an int (over 4300 since
    Python 3.11) is kept as an infinite float: a cell still prints it as written, and as a setting it is
    out of range, an error that names its key."""
    try:
        return _written(_WrittenInt, text)
    except ValueError:
        return _written(_WrittenFloat, text)


def _decode(text: str):
    """Parse JSON so every number keeps its spelling for the cells that print it."""
    return json.loads(text, parse_int=_whole_number,
                      parse_float=lambda s: _written(_WrittenFloat, s),
                      parse_constant=lambda s: _written(_WrittenFloat, s))


def _json_kind(value) -> str:
    """How a value reads in JSON, for error messages."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return "a number"
    if isinstance(value, str):
        return "a string"
    if isinstance(value, list):
        return "a list"
    return "an object" if isinstance(value, dict) else type(value).__name__


def _shown(value) -> str:
    """A number as written, anything else by its JSON kind."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return getattr(value, "written", "") or repr(value)
    return _json_kind(value)


def _is_number(value, must_be_finite: bool = True) -> bool:
    """An int or float that is not a bool and, unless must_be_finite is False, not NaN or infinite
    (an int too large for a float counts as infinite)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return not must_be_finite or finite(value)


def _req(obj: dict, key: str, where: str, kind=str):
    if key not in obj:
        raise ContentError(f"{where or 'top level'}: missing '{key}'")
    val = obj[key]
    if not isinstance(val, kind):
        place = f"{where}.{key}" if where else key
        raise ContentError(f"{place}: expected {kind.__name__}, got {_json_kind(val)}")
    return val


def _opt_str(obj: dict, key: str, where: str, default):
    """An optional text field: the default when it is absent, else it must be a string."""
    return _req(obj, key, where) if key in obj else default


def _check_flags(obj: dict, keys: tuple, where: str) -> None:
    """Flags such as head and legend must be true or false when present: "no" would read as true."""
    for key in keys:
        if key in obj and not isinstance(obj[key], bool):
            raise ContentError(f"{where}.{key}: give true or false, not {_shown(obj[key])}")


def _units(raw: list) -> dict:
    if not isinstance(raw, list) or not raw:
        raise ContentError("units: give at least one unit, e.g. [{\"id\": \"u1\", \"name\": \"Midterm 1\"}]")
    out = {}
    for i, u in enumerate(raw):
        where = f"units[{i}]"
        if not isinstance(u, dict):
            raise ContentError(f"{where}: expected an object")
        uid = _req(u, "id", where)
        if uid in out:
            raise ContentError(f"{where}: duplicate unit id '{uid}'")
        out[uid] = _unit(u, uid, i, where)
    return out


def _unit(u: dict, uid: str, index: int, where: str) -> Unit:
    color = u.get("color", DEFAULT_COLORS[index % len(DEFAULT_COLORS)])
    if not isinstance(color, str) or color not in PALETTE:
        raise ContentError(f"{where}.color: '{color}' is not one of {', '.join(PALETTE)}")
    fill, ink = PALETTE[color]
    _check_flags(u, ("legend",), where)
    return Unit(uid, _opt_str(u, "name", where, uid), fill, ink, u.get("legend", True))


def _unit_ref(uid, where: str, units: dict) -> None:
    if not isinstance(uid, str):
        raise ContentError(f"{where}: expected str, got {_json_kind(uid)}; use a unit id ({', '.join(units)})")
    if uid not in units:
        raise ContentError(f"{where}: '{uid}' is not a unit id ({', '.join(units)})")


def _cell_text(value, where: str, what: str = "cell") -> str:
    """A table or rows cell as printed text; a number prints as written in the file."""
    if isinstance(value, str):
        return value
    if _is_number(value, must_be_finite=False):
        return _shown(value)
    raise ContentError(f"{where}: a {what} must be text or a number, not {_json_kind(value)}")


def _rows_block_rows(rows: list, where: str) -> list:
    if not rows:
        raise ContentError(f"{where}.rows: give at least one row, e.g. [\"what you see: the answer\"]")
    return [_cell_text(row, f"{where}.rows[{ri}]", "row") for ri, row in enumerate(rows)]


def _table_rows(rows: list, where: str) -> list:
    if not rows:
        raise ContentError(f"{where}.rows: give at least one row, e.g. [[\"term\", \"meaning\"]]")
    out = []
    for ri, row in enumerate(rows):
        if not isinstance(row, list) or not row:
            raise ContentError(f"{where}.rows[{ri}]: give each row as a list of cells, e.g. [\"term\", \"meaning\"]")
        out.append([_cell_text(cell, f"{where}.rows[{ri}][{ci}]") for ci, cell in enumerate(row)])
    ncol = len(out[0])
    for ri, row in enumerate(out):
        if len(row) != ncol:
            raise ContentError(f"{where}.rows[{ri}]: every row needs {ncol} cells, as the first does; "
                               f"this one has {len(row)}")
    return out


def _check_widths(widths, ncol: int, where: str) -> None:
    if widths is None:
        return
    if not isinstance(widths, list) or len(widths) != ncol or not all(_is_number(w) and w > 0 for w in widths):
        raise ContentError(f"{where}.widths: give a list of {ncol} positive fractions of the column width")
    total = sum(widths)
    if abs(total - 1) > WIDTHS_SLACK:
        shown = f"{total:.2f}" if finite(total) else "far more than 1"  # whole numbers can add up past a float
        raise ContentError(f"{where}.widths: fractions must add up to 1 (they add up to {shown})")


def _figure_path(base: Path, src: str, where: str) -> Path:
    try:
        path = (base / src).resolve()
        found = path.is_file()
    except (OSError, ValueError) as exc:
        raise ContentError(f"{where}.src: '{src}' is not a usable file path ({exc})") from exc
    if path.suffix.lower() not in FIGURE_SUFFIXES:
        raise ContentError(f"{where}.src: use a .svg or .png file")
    if not found:
        raise ContentError(f"{where}.src: file not found: {path}")
    return path


def _check_section(b: dict, where: str, units: dict, base: Path) -> dict:
    _unit_ref(b["unit"], f"{where}.unit", units)
    return dict(b)


def _check_item(b: dict, where: str, units: dict, base: Path) -> dict:
    if b.get("kind", "fact") not in ITEM_KINDS:
        raise ContentError(f"{where}.kind: use one of {', '.join(ITEM_KINDS)}")
    return dict(b)


def _check_rows(b: dict, where: str, units: dict, base: Path) -> dict:
    return {**b, "rows": _rows_block_rows(b["rows"], where)}


def _check_table(b: dict, where: str, units: dict, base: Path) -> dict:
    rows = _table_rows(b["rows"], where)
    _check_widths(b.get("widths"), len(rows[0]), where)
    if b.get("unit") is not None:
        _unit_ref(b["unit"], f"{where}.unit", units)
    return {**b, "rows": rows}


def _check_figure(b: dict, where: str, units: dict, base: Path) -> dict:
    width = b.get("width", 1)
    if not (_is_number(width) and 0 < width <= 1):
        raise ContentError(f"{where}.width: give a fraction of the column width above 0 and at most 1, "
                           f"such as 0.8, not {_shown(width)}")
    return {**b, "src_path": str(_figure_path(base, b["src"], where))}


BLOCK_CHECKS = {"section": _check_section, "item": _check_item, "rows": _check_rows,
                "table": _check_table, "figure": _check_figure}


def _check_block(b: dict, where: str, units: dict, base: Path) -> dict:
    """A new block dict: fields checked, table and rows cells turned into text."""
    btype = b.get("type")
    if not isinstance(btype, str) or btype not in BLOCK_FIELDS:
        raise ContentError(f"{where}: unknown type '{btype}'; use one of {', '.join(BLOCK_FIELDS)}")
    for key in BLOCK_FIELDS[btype]:
        _req(b, key, where, list if key == "rows" else str)
    for key in TEXT_KEYS:
        if key in b and not isinstance(b[key], str):
            raise ContentError(f"{where}.{key}: expected str, got {_json_kind(b[key])}")
    _check_flags(b, FLAG_KEYS, where)
    check = BLOCK_CHECKS.get(btype)
    return check(b, where, units, base) if check else dict(b)


def _side(s, si: int, units: dict, base: Path) -> Side:
    where = f"sides[{si}]"
    if not isinstance(s, dict):
        raise ContentError(f"{where}: expected an object")
    label = _opt_str(s, "label", where, f"SIDE {si + 1}")
    subtitle = _opt_str(s, "subtitle", where, "")
    blocks = _req(s, "blocks", where, list)
    checked = tuple(_check_block(b if isinstance(b, dict) else {}, f"{where}.blocks[{bi}]", units, base)
                    for bi, b in enumerate(blocks))
    if not checked or checked[0]["type"] != "section":
        raise ContentError(f"{where}.blocks: start each side with a section")
    return Side(label, subtitle, checked)


def _sides(raw: list, units: dict, base: Path) -> tuple:
    if not isinstance(raw, list) or not raw:
        raise ContentError("sides: give at least one side with blocks")
    if len(raw) > MAX_SIDES:
        raise ContentError(f"sides: at most {MAX_SIDES} sides")
    out = []
    for si, s in enumerate(raw):
        side = _side(s, si, units, base)
        _check_label(side.label, si, [o.label for o in out])
        out.append(side)
    return tuple(out)


def _check_label(label: str, si: int, earlier: list) -> None:
    """A side's label must not print like an earlier side's: the build tells sides apart by their
    banners, and labels that differ only in case, spacing or punctuation read back the same."""
    if label in earlier:
        raise ContentError(f"sides[{si}].label: '{label}' is used twice; each side needs its own label")
    key = norm(label)
    oi = next((oi for oi, other in enumerate(earlier) if norm(other) == key), None)
    if oi is not None:
        raise ContentError(f"sides[{si}].label: '{label}' prints like sides[{oi}].label '{earlier[oi]}'; "
                           "side labels must differ in more than case, spacing or punctuation")


def _block_texts(block: dict, where: str) -> list:
    """(place, text, how it prints) for every text field of one block."""
    out = [(f"{where}.{key}", block[key], how) for key, how in BLOCK_TEXTS.get(block["type"], ()) if key in block]
    if block["type"] == "rows":
        out += [(f"{where}.rows[{ri}]", row, MARKED) for ri, row in enumerate(block["rows"])]
    elif block["type"] == "table":
        out += [(f"{where}.rows[{ri}][{ci}]", cell, MARKED)
                for ri, row in enumerate(block["rows"]) for ci, cell in enumerate(row)]
    return out


def _sheet_texts(title: str, doc_title, units: dict, sides: tuple) -> list:
    """Every text field of the sheet in file order, with its place and how it prints."""
    out = [("title", title, TYPED)]
    if doc_title is not None:
        out.append(("doc_title", doc_title, HIDDEN))
    out += [(f"units[{i}].name", u.name, TYPED) for i, u in enumerate(units.values())]
    for si, side in enumerate(sides):
        out += [(f"sides[{si}].label", side.label, TYPED), (f"sides[{si}].subtitle", side.subtitle, TYPED)]
        for bi, block in enumerate(side.blocks):
            out += _block_texts(block, f"sides[{si}].blocks[{bi}]")
    return out


def _field_warnings(where: str, text: str, how: str) -> list:
    """House-style problems in one field: dashes, emoji, and inline marks that print as typed."""
    out = []
    if any(dash in text for dash in DASHES):
        out.append(f"{where}: em or en dash; use a comma, colon or 'to' instead")
    if EMOJI.search(text):
        out.append(f"{where}: emoji; the sheet uses plain words")
    mark = TYPED_MARK.search(text) if how in (TYPED, CAPS) else None
    if mark:
        out.append(f"{where}: '{mark.group()[:2]}' prints exactly as typed here; inline marks work only in "
                   "text, rows and table cells, so move it into the text or remove it")
    if how == MARKED and _unbalanced(text):
        out.append(f"{where}: an unpaired ** or !! or ` or [[ ]] mark will print as-is")
    if "\n" in text and BANNER_PLACE.fullmatch(where):
        out.append(f"{where}: a line break in the banner hides the text after it, because the banner's "
                   "rows have a fixed height; use a space")
    return out


def _unbalanced(text: str) -> bool:
    marks = MARK.findall(text)
    return (marks.count("**") % 2 or marks.count("!!") % 2 or marks.count("`") % 2
            or marks.count("[[") != marks.count("]]"))


def _needs_glyph(ch: str) -> bool:
    """Blanks, joiners and control characters need no glyph; emoji have their own warning."""
    return not (ch.isspace() or ch in NO_GLYPH_NEEDED or unicodedata.category(ch) in CONTROL_CATEGORIES
                or EMOJI.match(ch))


def _is_code(part: str) -> bool:
    return len(part) > 2 and part.startswith("`") and part.endswith("`")


def _garamond_chars(text: str, how: str) -> str:
    """The characters of a field that print in EB Garamond."""
    if how == HIDDEN:
        return ""
    if how == MARKED:
        text = "".join(part for part in INLINE_TOKEN.split(text) if not _is_code(part))
    elif how == CAPS:
        text = text + text.upper()
    return "".join(ch for ch in text if _needs_glyph(ch))


def _glyph_warnings(fields: list) -> list:
    """Characters EB Garamond lacks, each named once, where it first prints."""
    try:
        cmap = metrics.font("Regular").cmap
    except OSError as exc:
        return [f"fonts: could not read EB Garamond, so its characters were not checked ({exc})"]
    missing = {}  # character -> where it first prints, in print order
    for where, text, how in fields:
        for ch in _garamond_chars(text, how):
            if ch not in missing and not cmap.get(ord(ch)):
                missing[ch] = where
    chars = list(missing)
    out = [f"{missing[ch]}: ‘{ch}’ (U+{ord(ch):04X}) is not in EB Garamond; it prints from a fallback "
           "font, so check it in the preview" for ch in chars[:GLYPHS_NAMED]]
    rest = chars[GLYPHS_NAMED:]
    if rest:
        sample = " ".join(f"‘{ch}’" for ch in rest[:GLYPHS_SAMPLED]) + (" …" if len(rest) > GLYPHS_SAMPLED else "")
        out.append(f"{len(rest)} more characters are not in EB Garamond ({sample}); they print from a "
                   "fallback font, so check them in the preview")
    return out


def _source_warnings(sides: tuple) -> list:
    return [f"sides[{si}].blocks[{bi}]: no 'source'; tag the lecture, slide or page it came from"
            for si, side in enumerate(sides) for bi, block in enumerate(side.blocks)
            if block["type"] in SOURCE_TYPES and not block.get("source")]


def _unknown_keys(given: dict, known: tuple) -> list:
    """Keys an object does not know, other than notes (keys that start with "_")."""
    return [key for key in given if key not in known and not str(key).startswith(NOTE_PREFIX)]


def _joined(names: tuple) -> str:
    """Names in a sentence: "a", "a and b", "a, b and c"."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _top_level_warnings(raw: dict) -> list:
    """A top-level key the builder does not know is ignored. When it holds exam rules, as "rule" or
    "Rules" for rules does, those rules are not applied, and the warning says so."""
    out = []
    for key in _unknown_keys(raw, TOP_KEYS):
        value = raw[key]
        held = tuple(k for k in value if k in RULE_KEYS) if isinstance(value, dict) else ()
        lost = (f" and the exam rules in it ({_joined(held)}) are NOT applied; put them in rules. The keys are "
                if held else "; the keys are ")
        out.append(f"{key}: not a top-level key, so it is ignored{lost}{_joined(TOP_KEYS)}")
    return out


def _layout_warnings(layout: dict) -> list:
    """A key "layout" does not know, such as a misspelled body_size, would be ignored without a word."""
    return [f"layout.{key}: not a layout setting, so it is ignored; the settings are {_joined(LAYOUT_KEYS)}"
            for key in _unknown_keys(layout, LAYOUT_KEYS)]


def _rules_warnings(rules: dict) -> list:
    """A misspelled rule (sides for sides_allowed, min_font for min_font_pt) would drop an exam rule."""
    return [f"rules.{key}: not a rule the builder knows, so the exam rule it was meant to set is NOT applied; "
            f"the rules are {_joined(RULE_KEYS)}" for key in _unknown_keys(rules, RULE_KEYS)]


def _style_warnings(fields: list, sides: tuple) -> list:
    """Things that print badly or break the house style, by location."""
    style = [w for where, text, how in fields for w in _field_warnings(where, text, how)]
    return style + _glyph_warnings(fields) + _source_warnings(sides)


def load_sheet(path: str | Path) -> Sheet:
    """Read and check a content file. Raises ContentError with a precise location."""
    path = Path(path)
    try:
        raw = _decode(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ContentError(f"{path.name}: not valid JSON (line {exc.lineno}, column {exc.colno}): {exc.msg}") from exc
    except UnicodeDecodeError as exc:
        raise ContentError(f"{path.name}: not UTF-8 text ({exc.reason} at byte {exc.start}); "
                           "save it as UTF-8") from exc
    if not isinstance(raw, dict):
        raise ContentError(f"{path.name}: the top level must be an object")
    return parse_sheet(raw, path.parent)


def _sides_allowed(rules: dict, n_sides: int) -> int:
    allowed = rules.get("sides_allowed", n_sides)
    if isinstance(allowed, bool) or not isinstance(allowed, int) or allowed < 1:
        raise ContentError("rules.sides_allowed: give the number of sides the exam allows, e.g. 2")
    if n_sides > allowed:
        raise ContentError(f"sides: the content has {n_sides} sides but the exam allows {allowed}")
    return allowed


def parse_sheet(raw: dict, base_dir: Path) -> Sheet:
    fmt = raw.get("format", FORMAT_ID)
    if fmt != FORMAT_ID:
        raise ContentError(f"format: expected '{FORMAT_ID}', got '{fmt}'")
    rules = raw.get("rules", {})
    if not isinstance(rules, dict):
        raise ContentError("rules: expected an object")
    units = _units(raw.get("units"))
    sides = _sides(raw.get("sides"), units, Path(base_dir))
    allowed = _sides_allowed(rules, len(sides))
    min_font = rules.get("min_font_pt")
    if min_font is not None and not _is_number(min_font):
        raise ContentError("rules.min_font_pt: give the exam's minimum font size in points, or null")
    layout = raw.get("layout", {})
    if not isinstance(layout, dict):
        raise ContentError("layout: expected an object such as {\"body_pt\": 9}")
    title = unicodedata.normalize("NFC", _req(raw, "title", ""))
    doc_title = _opt_str(raw, "doc_title", "", None)
    rule_warns = _top_level_warnings(raw) + _rules_warnings(rules)
    fewer = ([f"sides: the exam allows {allowed} sides but the content fills {len(sides)}"]
             if len(sides) < allowed else [])
    warns = (rule_warns + _layout_warnings(layout)
             + _style_warnings(_sheet_texts(title, doc_title, units, sides), sides) + fewer)
    return Sheet(
        title=title, doc_title=title.title() if doc_title is None else doc_title,
        paper=str(rules.get("paper", "letter")), mode=str(rules.get("mode", "typed")),
        sides_allowed=allowed, min_font_pt=min_font,
        layout=dict(layout), units=units, sides=sides,
        base_dir=Path(base_dir), warnings=tuple(warns), rule_warnings=tuple(rule_warns),
    )


def sections(sheet: Sheet) -> list:
    """Every section in print order with its number and side, numbered across sides. The index name
    defaults to the title, with any line break in it as a space: the banner's index row has an exact
    height, so a second line there would be cut off."""
    out = []
    for si, side in enumerate(sheet.sides):
        for b in side.blocks:
            if b["type"] == "section":
                short = b.get("short", b["title"].replace("\n", " "))
                out.append(dict(num=len(out) + 1, title=b["title"], short=short, tag=b.get("tag", ""),
                                unit=b["unit"], side=si))
    return out
