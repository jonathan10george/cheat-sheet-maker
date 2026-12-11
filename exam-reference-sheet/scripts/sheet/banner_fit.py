"""Size the banner so nothing in it is clipped: the index chips in each cell and the
legend chips beside the title. Rows have exact heights, so text that wraps is lost."""
from __future__ import annotations

from dataclasses import dataclass

from .content import Sheet
from .docx_package import LEGEND_TAB_INSET, SUBTITLE_DROP_HP, index_widths
from .layout import TWIPS_PER_PT, Layout
from .metrics import width_pt

CELL_PAD = 70 + 40          # left + right cell margins in the banner, twips
SAFETY = 0.96               # kerning and rounding allowance
MIN_CHIP_HP = 11            # chips never go below 5.5 pt
TITLE_LEGEND_GAP_PT = 8


@dataclass(frozen=True)
class BannerSizes:
    index_hp: tuple   # per side, per column: chip size in half-points
    legend_hp: int


def chips_width(entries: list, hp: int) -> float:
    pt = hp / 2
    return sum(width_pt(f" {num} ", pt, True) + width_pt(f" {short}  ", pt, True) + width_pt(" ", pt)
               for num, short, _unit in entries)


def _cell_size(entries: list, avail_pt: float, start_hp: int, floor_hp: int) -> int:
    hp = start_hp
    while hp > floor_hp and chips_width(entries, hp) > avail_pt:
        hp -= 1
    return hp


def _title_width(sheet: Sheet, side_index: int, title_hp: int) -> float:
    side = sheet.sides[side_index]
    pt = title_hp / 2
    return (width_pt(sheet.title, pt, True) + width_pt(f"    {side.label}    ", pt, True)
            + width_pt(side.subtitle, (title_hp - SUBTITLE_DROP_HP) / 2, True))


def legend_width(sheet: Sheet, hp: int) -> float:
    pt = hp / 2
    names = [u.name for u in sheet.units.values() if u.legend]
    gaps = width_pt(" ", pt) * max(len(names) - 1, 0)
    return sum(width_pt(f" {n} ", pt, True) for n in names) + gaps


def fit_banner(sheet: Sheet, layout: Layout, index: list) -> tuple:
    """(BannerSizes, notes). Shrinks crowded chips; notes say what still does not fit."""
    p, notes = layout.preset, []
    floor = max(MIN_CHIP_HP, layout.min_hp)
    chip = max(p.chip_hp, layout.min_hp)
    title_hp = max(p.title_hp, layout.min_hp)
    widths = index_widths(layout)
    sizes = []
    for si, cols in enumerate(index):
        row = []
        for ci, entries in enumerate(cols):
            avail = (widths[ci] - CELL_PAD) / TWIPS_PER_PT * SAFETY
            hp = _cell_size(entries, avail, chip, floor) if entries else chip
            if entries and chips_width(entries, hp) > avail:
                names = ", ".join(f"{n} {s}" for n, s, _ in entries)
                notes.append(f"banner index, side {si + 1} column {ci + 1}: too many sections start here to "
                             f"list ({names}); shorten their 'short' names")
            row.append(hp)
        sizes.append(tuple(row))
    legend_hp = chip
    if p.legend:
        avail = (layout.textw - LEGEND_TAB_INSET - CELL_PAD) / TWIPS_PER_PT * SAFETY - TITLE_LEGEND_GAP_PT
        need = max(_title_width(sheet, si, title_hp) for si in range(len(sheet.sides)))
        while legend_hp > floor and need + legend_width(sheet, legend_hp) > avail:
            legend_hp -= 1
        if need + legend_width(sheet, legend_hp) > avail:
            notes.append("banner title row is too full: shorten the title, a side label or subtitle, or set "
                         "\"legend\": false on some units")
    else:
        avail = (layout.textw - CELL_PAD) / TWIPS_PER_PT * SAFETY
        for si in range(len(sheet.sides)):
            if _title_width(sheet, si, title_hp) > avail:
                notes.append(f"banner title row, side {si + 1}: too long for the paper; shorten the title or subtitle")
    return BannerSizes(tuple(sizes), legend_hp), notes
