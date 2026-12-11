"""Paper presets and the page geometry built from them.

All lengths are in twips (1 pt = 20 twips, 1 in = 1440 twips). Font sizes are in
half-points, which is the unit Word uses for w:sz (19 = 9.5 pt).
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, replace

TWIPS_PER_PT = 20
TWIPS_PER_INCH = 1440

# Space between the banner and the first body line.
BANNER_GAP = 56
# Hanging indent for items, so wrapped lines sit under the label's text.
ITEM_INDENT = 86
TITLE_ROW_PAD = 62       # twips the banner's title row needs above the title size
CHIP_ROW_PAD = 90        # twips the index row needs above the chip size
MIN_FONT_RANGE = (4, 24) # sane minimum-font rules, in points


@dataclass(frozen=True)
class Preset:
    """One paper size with the type and banner sizes that suit it."""

    name: str
    page_w: int
    page_h: int
    margin: int
    gutter: int
    columns: int
    body_hp: int
    line: int
    title_hp: int
    row1: int
    row2: int  # height of the section-index strip; 0 leaves the strip out
    chip_hp: int
    legend: bool
    label: str


PRESETS: dict[str, Preset] = {
    "letter": Preset("letter", 12240, 15840, 288, 216, 3, 19, 200, 25, 312, 240, 15, True,
                     "US Letter, 8.5 x 11 in"),
    "a4": Preset("a4", 11906, 16838, 288, 216, 3, 19, 200, 25, 312, 240, 15, True,
                 "A4, 210 x 297 mm"),
    "index-5x8": Preset("index-5x8", 11520, 7200, 216, 180, 3, 16, 170, 20, 260, 0, 13, True,
                        "5 x 8 in index card, landscape"),
    "index-4x6": Preset("index-4x6", 8640, 5760, 180, 144, 2, 15, 160, 18, 240, 0, 12, False,
                        "4 x 6 in index card, landscape"),
    "index-3x5": Preset("index-3x5", 7200, 4320, 144, 144, 2, 14, 150, 16, 220, 0, 11, False,
                        "3 x 5 in index card, landscape"),
}

# A copy-by-hand master: type about as dense as small, neat handwriting, so the
# content that fits is content a student can really write out.
HANDWRITING = {
    "letter": dict(columns=2, body_hp=24, line=280),
    "a4": dict(columns=2, body_hp=24, line=280),
    "index-5x8": dict(columns=2, body_hp=18, line=220),
    "index-4x6": dict(columns=2, body_hp=18, line=220),
    "index-3x5": dict(columns=1, body_hp=18, line=220),
}

MODES = ("typed", "handwriting")

# Limits for the overrides a content file may set, and an example of each for error messages.
MIN_BODY_PT, MAX_BODY_PT = 5.0, 16.0
MAX_LINE_PT = 2 * MAX_BODY_PT
MAX_COLUMNS = 4
MIN_MARGIN_IN, MAX_MARGIN_IN = 0.1, 1.0
OVERRIDE_EXAMPLES = {"body_pt": 9, "line_pt": 10, "columns": 3, "margin_in": 0.25}
LAYOUT_KEYS = tuple(OVERRIDE_EXAMPLES)  # the only keys "layout" may hold
SHOWN_CHARS = 24  # a value quoted in an error message is cut to this many characters


@dataclass(frozen=True)
class Layout:
    """The resolved page geometry for one build."""

    preset: Preset
    mode: str
    colw: int
    textw: int
    top: int
    min_hp: int  # no run is set smaller than this (0 = no minimum)

    @property
    def body_pt(self) -> float:
        return self.preset.body_hp / 2

    @property
    def line_pt(self) -> float:
        return self.preset.line / TWIPS_PER_PT

    @property
    def colw_pt(self) -> float:
        return self.colw / TWIPS_PER_PT

    @property
    def has_index(self) -> bool:
        return self.preset.row2 > 0

    @property
    def body_top_pt(self) -> float:
        return self.top / TWIPS_PER_PT

    @property
    def body_bottom_pt(self) -> float:
        return (self.preset.page_h - self.preset.margin) / TWIPS_PER_PT

    @property
    def lines_per_column(self) -> float:
        return (self.body_bottom_pt - self.body_top_pt) / self.line_pt

    def column_of(self, x_pt: float) -> int:
        """Which column (0-based) a line starting at x_pt belongs to."""
        unit = (self.colw + self.preset.gutter) / TWIPS_PER_PT
        col = int((x_pt - self.preset.margin / TWIPS_PER_PT + 3) // unit)
        return max(0, min(self.preset.columns - 1, col))


class LayoutError(ValueError):
    """A paper, mode or override the builder cannot use."""


def finite(number) -> bool:
    """Whether an int or float is neither NaN nor infinite. An int too large for a float counts as infinite
    (math.isfinite would raise OverflowError on it)."""
    try:
        return math.isfinite(number)
    except OverflowError:
        return False


def _shown(value) -> str:
    """A value for an error message: a number as the content file wrote it, cut short if it is long."""
    try:
        text = getattr(value, "written", "") or json.dumps(value, ensure_ascii=False, default=str)
    except ValueError:  # an int with more digits than Python 3.11+ turns into text
        text = "a very long whole number"
    return text if len(text) <= SHOWN_CHARS else text[:SHOWN_CHARS - 1] + "…"


def _override(over: dict, key: str) -> float | None:
    """One content-file override as a float, or None when it is absent or null."""
    value = over.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not finite(value):
        raise LayoutError(f"layout.{key}: give a number such as {OVERRIDE_EXAMPLES[key]}, not {_shown(value)}")
    return float(value)


def _checked_overrides(over: dict) -> dict:
    """Turn content-file overrides (pt, in) into preset fields (half-points, twips)."""
    out = {}
    pt = _override(over, "body_pt")
    if pt is not None:
        if not MIN_BODY_PT <= pt <= MAX_BODY_PT:
            raise LayoutError(f"layout.body_pt must be between {MIN_BODY_PT:g} and {MAX_BODY_PT:g}, got {pt:g}")
        out["body_hp"] = int(round(pt * 2))
    line = _override(over, "line_pt")
    if line is not None:
        if line > MAX_LINE_PT:
            raise LayoutError(f"layout.line_pt must be at most {MAX_LINE_PT:g}, got {line:g}")
        if line < MIN_BODY_PT:  # the exact lower bound, the body size, is checked once the body is known
            raise LayoutError(f"layout.line_pt must be at least the body size, got {line:g}")
        out["line"] = int(round(line * TWIPS_PER_PT))
    cols = _override(over, "columns")
    if cols is not None:
        if cols != int(cols) or not 1 <= cols <= MAX_COLUMNS:
            raise LayoutError(f"layout.columns must be a whole number from 1 to {MAX_COLUMNS}, got {cols:g}")
        out["columns"] = int(cols)
    inch = _override(over, "margin_in")
    if inch is not None:
        if not MIN_MARGIN_IN <= inch <= MAX_MARGIN_IN:
            raise LayoutError(f"layout.margin_in must be {MIN_MARGIN_IN:g} to {MAX_MARGIN_IN:g}, got {inch:g}")
        out["margin"] = int(round(inch * TWIPS_PER_INCH))
    return out


def _respect_min_font(preset: Preset, min_hp: int) -> Preset:
    """An exam's minimum font size raises the body, its line and the banner rows to match,
    so nothing set at the minimum is clipped by an exact line or row height."""
    if min_hp <= 0:
        return preset
    body_hp = max(preset.body_hp, min_hp)
    line = max(preset.line, int(round(preset.line * body_hp / preset.body_hp)))
    row1 = max(preset.row1, max(preset.title_hp, min_hp) * 10 + TITLE_ROW_PAD)
    row2 = max(preset.row2, max(preset.chip_hp, min_hp) * 10 + CHIP_ROW_PAD) if preset.row2 else 0
    return replace(preset, body_hp=body_hp, line=line, row1=row1, row2=row2)


def make_layout(paper: str = "letter", mode: str = "typed", overrides: dict | None = None,
                min_font_pt: float | None = None) -> Layout:
    """Build the layout for a paper preset, a mode and optional overrides."""
    if paper not in PRESETS:
        raise LayoutError(f"unknown paper '{paper}'; use one of: {', '.join(PRESETS)}")
    if mode not in MODES:
        raise LayoutError(f"unknown mode '{mode}'; use 'typed' or 'handwriting'")
    preset = PRESETS[paper]
    if mode == "handwriting":
        preset = replace(preset, **HANDWRITING[paper])
    preset = replace(preset, **_checked_overrides(overrides or {}))
    if min_font_pt is not None and not MIN_FONT_RANGE[0] <= min_font_pt <= MIN_FONT_RANGE[1]:
        raise LayoutError(f"min_font_pt {min_font_pt} is outside {MIN_FONT_RANGE[0]} to {MIN_FONT_RANGE[1]} pt")
    preset = _respect_min_font(preset, int(round(min_font_pt * 2)) if min_font_pt else 0)
    if preset.line < preset.body_hp * 10:
        raise LayoutError(f"line_pt ({preset.line / 20}) must be at least the body size ({preset.body_hp / 2})")
    textw = preset.page_w - 2 * preset.margin
    colw = (textw - (preset.columns - 1) * preset.gutter) // preset.columns
    top = preset.margin + preset.row1 + preset.row2 + BANNER_GAP
    min_hp = int(round(min_font_pt * 2)) if min_font_pt else 0
    return Layout(preset=preset, mode=mode, colw=colw, textw=textw, top=top, min_hp=min_hp)
