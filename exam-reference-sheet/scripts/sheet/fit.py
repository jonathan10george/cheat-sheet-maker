"""Turn measured positions into the fit report: which side each page holds, where each
section starts, how full each column is, and what to cut or add."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .layout import Layout
from .measure import PageText, group_lines

# A column with at most this many free lines counts as full.
FULL_LINES = 1.2
# Section titles are matched on this many leading letters, so a wrapped title still matches.
TITLE_PREFIX = 14
HEADER_SLACK_PT = 2.0
# Banner fragments whose baselines are this close share a row.
BANNER_ROW_PT = 1.2
NOT_ASCII_ALNUM = re.compile(r"[^0-9A-Z]")
# A section bar's first line starts with its number chip, printed with a blank on each side (" 4 ").
# A body line never starts with a blank: one typed there prints as a no-break space, which reads back
# as nothing (docx_body.hold_indent). So "4.", "4th", "40", "4 cases", "4声" and an indented " 4 去声"
# never look like a bar.
BAR_CHIP = re.compile(r" +([0-9]+)(?:\s|$)")


def norm(text: str) -> str:
    """Letters and digits of any script, compatibility-normalized and compared without case, so
    text as typed and text as printed compare equal (smart caps, ligatures, the micro sign). It
    takes capitals before folding, so a letter matches the capital printed for it (ı prints as I)."""
    folded = unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", str(text)).upper().casefold())
    return "".join(ch for ch in folded if ch.isalnum())


def ascii_key(text: str) -> str:
    """Only the ASCII letters and digits, in capitals. Letters printed from a fallback font can read
    back from the PDF as other letters or out of order (CJK, Thai, ℝ); ASCII ones read back as printed."""
    return NOT_ASCII_ALNUM.sub("", str(text).upper())


@dataclass(frozen=True)
class Fit:
    pages: int
    page_side: tuple          # side index per page (None if unknown)
    fill: dict                # (page, col) -> lowest ink in pt from the top
    free_lines: dict          # (page, col) -> free lines below the last line
    where: dict               # section num -> (page, col)
    overflow_lines: dict      # side -> lines that spilled past the side's first page
    unused_lines: dict        # side -> free lines on the side's first page
    line_pt: float
    lines_per_column: float

    def side_pages(self, side: int) -> list:
        return [p for p, s in enumerate(self.page_side, 1) if s == side]


def _reading_order(frags: list) -> str:
    """One page's fragments joined row by row, top to bottom, each row left to right."""
    rows = []
    for f in sorted(frags, key=lambda f: f.baseline):
        if rows and f.baseline - rows[-1][0].baseline <= BANNER_ROW_PT:
            rows[-1].append(f)
        else:
            rows.append([f])
    return "".join(f.text for row in rows for f in sorted(row, key=lambda f: f.x))


def banner_texts(pt: PageText, layout: Layout) -> list:
    """Each page's banner text, normalized ("" for a page with no banner)."""
    header_bottom = layout.body_top_pt - HEADER_SLACK_PT
    per_page = [[] for _ in range(pt.pages)]
    for f in pt.frags:
        if f.baseline < header_bottom and 1 <= f.page <= pt.pages:
            per_page[f.page - 1].append(f)
    return [norm(_reading_order(frags)) for frags in per_page]


def _side_of(text: str, prev: str | None, cur: int, keys: list, must_advance: bool,
             opens: int | None = None) -> int | None:
    """The side one page holds, given the side `cur` of the page before it. `opens` is the side whose
    first section bar is on this page, if one is."""
    if not text:
        return None
    hits = [s for s, key in enumerate(keys) if key and text.startswith(key)]
    if text == prev and opens is not None and opens > cur and (opens in hits or not hits):
        return opens  # the banner repeats without naming a side, but a later side starts on this page
    # A side's overflow pages repeat its banner, unless every page left must start a new side.
    if text == prev and cur >= 0 and not must_advance and (cur in hits or not hits):
        return cur
    ahead = [s for s in hits if s > cur]
    if ahead:
        return ahead[0]  # pages run in side order, so a tie goes to the next side
    if hits:
        return cur if cur in hits else hits[0]
    # A banner whose label did not read back (glyphs the font lacks): the next side in order.
    return cur + 1 if cur + 1 < len(keys) else None


def page_sides(banners: list, title: str, labels: list, openings: dict | None = None) -> tuple:
    """The side each page holds. A page is identified by its own banner start: the title and the
    side's label as printed, normalized together. Ties are broken by side order, and a banner that
    repeats by `openings` ({page: side} for the page each side's first section bar is on)."""
    keys = [norm(f"{title}{label}") for label in labels]
    openings = openings or {}
    out, cur, prev = [], -1, None
    for i, text in enumerate(banners):
        must_advance = len(banners) - i <= len(keys) - 1 - cur
        side = _side_of(text, prev, cur, keys, must_advance, openings.get(i + 1))
        out.append(side)
        prev = text or prev
        cur = cur if side is None else side
    return tuple(out)


def side_openings(where: dict, secs: list) -> dict:
    """{page: side} for each side whose first section bar was found. Every side starts with a
    section, so that page is the side's first page. A page claimed twice keeps the earlier side."""
    first = {}
    for s in secs:
        first.setdefault(s["side"], s["num"])
    out = {}
    for side, num in first.items():
        if num in where:
            out.setdefault(where[num][0], side)
    return out


def _fill(lines: list, pt: PageText, layout: Layout) -> dict:
    top = layout.body_top_pt - HEADER_SLACK_PT
    fill = {}
    for ln in lines:
        if ln.top > top and ln.text.strip():
            k = (ln.page, ln.col)
            fill[k] = max(fill.get(k, 0.0), ln.bottom)
    for im in pt.images:
        if im.top > top:
            k = (im.page, layout.column_of(im.x))
            fill[k] = max(fill.get(k, 0.0), im.bottom)
    return fill


def _first(count: int, start: int, matches) -> int | None:
    """The first index from `start` on (below `count`) for which `matches` is true."""
    return next((i for i in range(start, count) if matches(i)), None)


def _bar_chip(text: str) -> str | None:
    """The number on the section-bar chip a line starts with, or None when it does not start with one."""
    match = BAR_CHIP.match(text)
    return match.group(1) if match else None


def _where(lines: list, layout: Layout, secs: list) -> dict:
    """Where each section bar landed: the first body line after the bar found before it (bars print
    in section order) that starts with the section's number chip and then its title, up to any line
    break in it. They are compared as norm() keys, so the case the bar prints in does not matter. When
    no line matches (the title's letters read back as other letters: CJK, Thai, ℝ), the line's ASCII
    letters and digits must be the start of the bar's own: its number, title and tag."""
    top = layout.body_top_pt - HEADER_SLACK_PT
    body = [ln for ln in lines if ln.top > top]
    chips = [_bar_chip(ln.text) for ln in body]
    keys, plain = [norm(ln.text) for ln in body], [ascii_key(ln.text) for ln in body]
    out, start = {}, 0
    for s in secs:
        num = str(s["num"])
        want = norm(num + s["title"].split("\n", 1)[0])[:len(num) + TITLE_PREFIX]
        whole = ascii_key(f"{num}{s['title']}{s.get('tag', '')}")
        found = _first(len(body), start, lambda i: chips[i] == num and keys[i].startswith(want))
        if found is None:
            found = _first(len(body), start, lambda i: chips[i] == num and whole.startswith(plain[i]))
        if found is not None:
            out[s["num"]] = (body[found].page, body[found].col)
            start = found + 1
    return out


def analyse(pt: PageText, layout: Layout, labels: list, secs: list, title: str = "") -> Fit:
    lines = group_lines(pt, layout.column_of)
    where = _where(lines, layout, secs)
    page_side = page_sides(banner_texts(pt, layout), title, labels, side_openings(where, secs))
    fill = _fill(lines, pt, layout)
    cols = layout.preset.columns
    free = {}
    for p in range(1, pt.pages + 1):
        for c in range(cols):
            bottom = fill.get((p, c), layout.body_top_pt)
            free[(p, c)] = (layout.body_bottom_pt - bottom) / layout.line_pt
    overflow, unused = {}, {}
    for side in range(len(labels)):
        pages = [p for p, s in enumerate(page_side, 1) if s == side]
        if not pages:
            continue
        unused[side] = sum(max(0.0, free[(pages[0], c)]) for c in range(cols))
        spill = 0.0
        for p in pages[1:]:
            spill += sum(max(0.0, (fill.get((p, c), layout.body_top_pt) - layout.body_top_pt) / layout.line_pt)
                         for c in range(cols))
        overflow[side] = spill
    return Fit(pt.pages, page_side, fill, free, where, overflow, unused, layout.line_pt, layout.lines_per_column)


def index_columns(fit: Fit, secs: list, n_sides: int, n_cols: int) -> list:
    """For each side, the sections that start in each column (for the banner's index strip)."""
    out = [[[] for _ in range(n_cols)] for _ in range(n_sides)]
    for s in secs:
        page, col = fit.where.get(s["num"], (None, 0))
        out[s["side"]][col].append((s["num"], s["short"], s["unit"]))
    return out


EARLY_END = ("column(s) {gaps} end early: the next block (a section bar, which stays with its first line; "
             "a figure, table or keep-together item; or a column break) did not fit there: for a bar, add or "
             "cut about one line above it; otherwise shorten that block or move a smaller one up")


def _side_verdict(fit: Fit, side: int, cols: int) -> str:
    name = f"Side {side + 1}"
    pages = fit.side_pages(side)
    if not pages:
        return f"{name}: its banner was not found in the PDF; check the preview."
    if len(pages) > 1:
        over = fit.overflow_lines.get(side, 0.0)
        return (f"{name}: OVER by about {over:.0f} lines (spilled onto {len(pages) - 1} extra page). "
                "Cut or shorten at least that many lines on this side.")
    free = [fit.free_lines[(pages[0], c)] for c in range(cols)]
    used = [f < fit.lines_per_column - 0.5 for f in free]
    last = max((c for c in range(cols) if used[c]), default=0)
    gaps = [c + 1 for c in range(last) if free[c] > FULL_LINES]
    tail = free[last] + sum(free[last + 1:])
    share = round(100 * sum(free) / (cols * fit.lines_per_column))
    parts = []
    if gaps:
        parts.append(EARLY_END.format(gaps=gaps))
    if tail > FULL_LINES:
        parts.append(f"{tail:.0f} free lines at the end ({share}% of the side is empty); add content or give "
                     "the weakest topics more room")
    if not parts:
        return f"{name}: FULL, every column within {FULL_LINES} lines of the bottom."
    return f"{name}: fits; " + "; ".join(parts) + "."


def verdict(fit: Fit, n_sides: int, cols: int) -> list:
    """Plain-language lines: is each side the right length, and what to change."""
    return [_side_verdict(fit, side, cols) for side in range(n_sides)]
