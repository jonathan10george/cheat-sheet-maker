#!/usr/bin/env python3
"""Build a page-fitted exam reference sheet (.docx and PDF) from a content JSON file.

    python3 build_sheet.py CONTENT.json [--out DIR] [--name NAME] [--no-previews]
    python3 build_sheet.py --capacity PAPER [--mode typed|handwriting] [--min-font PT]

It builds twice: the first pass measures where each section lands, the second
fills the banner's section index from those measurements. Then it prints the
fit report: pages per side, free lines in every column, and what to cut or add.

Exit codes: 0 built and no side runs over; 1 built but a side runs over; 2 content
or command-line error; 3 LibreOffice or PDF problem; 4 figure problem; 5 unexpected
internal error (a bug: the message and traceback say where).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sheet import figures, previews  # noqa: E402
from sheet.banner_fit import fit_banner  # noqa: E402
from sheet.checks import figure_font_warnings, wrap_warnings  # noqa: E402
from sheet.compose import compose  # noqa: E402
from sheet.content import ContentError, Sheet, load_sheet, sections  # noqa: E402
from sheet.docx_package import write_docx  # noqa: E402
from sheet.fit import analyse, index_columns, verdict  # noqa: E402
from sheet.layout import PRESETS, Layout, LayoutError, make_layout  # noqa: E402
from sheet.measure import MeasureError, read_pdf  # noqa: E402
from sheet.office import OfficeError, to_pdf  # noqa: E402

MAX_WARNINGS_SHOWN = 15
CHAR_WIDTH_EM = 0.42  # average Garamond character width, as a share of the type size
EXIT_OK, EXIT_OVER, EXIT_CONTENT, EXIT_OFFICE, EXIT_FIGURE, EXIT_INTERNAL = 0, 1, 2, 3, 4, 5
MODES = ("typed", "handwriting")
OUTPUT_ENDINGS = (".docx", ".pdf", "-sources.md", "-fit.json")  # after NAME


class CommandError(Exception):
    """A command-line value the build cannot use (exit 2)."""


class PassFailed(Exception):
    """LibreOffice or the PDF reader failed in build pass 1 or 2."""

    def __init__(self, pass_no: int, banner_notes: list, cause: Exception):
        super().__init__(f"pass {pass_no}: {cause}")
        self.pass_no = pass_no
        self.banner_notes = list(banner_notes)
        self.cause = cause


def parse_args(argv):
    ap = argparse.ArgumentParser(description="Build a page-fitted exam reference sheet.")
    ap.add_argument("content", nargs="?", help="the sheet's content JSON file")
    ap.add_argument("--out", help="output folder (default: build/ next to the content file)")
    ap.add_argument("--name", help="output file name without extension (default: the content file's name)")
    ap.add_argument("--no-previews", action="store_true", help="skip the page images")
    ap.add_argument("--capacity", metavar="PAPER", choices=sorted(PRESETS), help="print how much fits on one side and exit")
    ap.add_argument("--mode", choices=MODES, help="with --capacity: typed (the default) or handwriting")
    ap.add_argument("--min-font", metavar="PT", type=float,
                    help="with --capacity: the exam's minimum font size in points, as rules.min_font_pt")
    args = ap.parse_args(argv)
    if not args.capacity and not args.content:
        ap.error("give a content JSON file, or --capacity PAPER")
    if not args.capacity and (args.mode or args.min_font is not None):
        ap.error("--mode and --min-font go with --capacity; a build reads them from the content file's rules")
    if args.name is not None and (args.name in ("", ".", "..") or Path(args.name).name != args.name):
        ap.error(f"--name {args.name!r}: give a plain file name without a folder, e.g. bio-final")
    return args


def capacity_lines(layout: Layout) -> list:
    p = layout.preset
    per_col = int(layout.lines_per_column)
    chars = int(layout.colw_pt / (layout.body_pt * CHAR_WIDTH_EM))
    return [f"PAPER {p.name} ({p.label}), {layout.mode}",
            f"  {p.columns} columns of {layout.colw_pt / 72:.2f} in ({layout.colw_pt:.1f} pt); "
            f"body {layout.body_pt:g} pt on a {layout.line_pt:g} pt line",
            f"  about {per_col} lines per column, {per_col * p.columns} lines per side, "
            f"about {chars} characters per line",
            f"  figures: draw them {layout.colw_pt:.1f} units wide so 1 unit = 1 pt on paper"]


def capacity(args) -> int:
    """--capacity: the space on one side, with --min-font scaling it as rules.min_font_pt does."""
    try:
        layout = make_layout(args.capacity, args.mode or "typed", None, args.min_font)
    except LayoutError as exc:
        raise CommandError(f"--min-font: {exc}") from exc
    print("\n".join(capacity_lines(layout)))
    return EXIT_OK


def build_pass(sheet: Sheet, layout: Layout, figs: dict, index: list, sizes, docx: Path):
    body, headers = compose(sheet, layout, figs, index, sizes)
    write_docx(body, sheet, headers, docx)
    pdf = to_pdf(docx)
    secs = sections(sheet)
    return pdf, analyse(read_pdf(pdf), layout, [s.label for s in sheet.sides], secs, title=sheet.title)


def make_previews(sheet, layout, figs, index, sizes, pdf: Path, out: Path, name: str, pages: int) -> tuple:
    paths, used = previews.render_pdf(pdf, out, name, pages)
    if paths:
        return paths, used
    paths = []
    p = layout.preset
    with tempfile.TemporaryDirectory(prefix="sheet-side-") as tmp:
        for si in range(len(sheet.sides)):
            body, headers = compose(sheet, layout, figs, index, sizes, only_side=si)
            docx = write_docx(body, sheet, headers, Path(tmp) / f"side{si + 1}.docx")
            png = out / f"{name}-side{si + 1}.png"
            if previews.render_side_docx(docx, png, p.page_w / 20, p.page_h / 20):
                paths.append(png)
    return paths, ("libreoffice (first page of each side)" if paths else None)


MARKUP = re.compile(r"\*\*|!!|`|\[\[|\]\]|\u2060")
SOURCE_LINE_CHARS = 110


def _plain(text: str) -> str:
    """Inline marks removed, whitespace collapsed, and safe inside a Markdown table cell."""
    flat = " ".join(MARKUP.sub("", str(text)).replace("\u00a0", " ").split())
    flat = flat if len(flat) <= SOURCE_LINE_CHARS else flat[:SOURCE_LINE_CHARS - 1].rstrip() + "…"
    return flat.replace("|", "\\|")


def _cell(value) -> str:
    """A rows or table cell as written: text as it is, a number as the content file gave it."""
    return value if isinstance(value, str) else str(value)


def _claim(b: dict) -> str:
    """What a block says, in one line, for the sources table."""
    kind = b["type"]
    if kind == "item":
        return f"{b['label']}: {b.get('text', '')}"
    rows = b.get("rows") or []
    if kind == "rows":
        more = f" (+{len(rows) - 1} more rows)" if len(rows) > 1 else ""
        return (_cell(rows[0]) if rows else "") + more
    if kind == "table":
        head = " / ".join(_cell(c) for c in rows[0]) if rows else ""
        return f"table: {head} ({len(rows)} rows)"
    if kind == "figure":
        return "figure: " + (b.get("alt") or Path(b["src"]).name)
    return b.get("text", "")


def sources_report(sheet: Sheet, path: Path) -> int:
    """Write every block with its source tag; returns how many blocks have none."""
    rows, missing, num, section = ["| Side | Section | Line | Source |", "|---|---|---|---|"], 0, 0, ""
    for si, side in enumerate(sheet.sides, 1):
        for b in side.blocks:
            if b["type"] == "section":
                num += 1
                section = _plain(f"{num} {b['title']}")
                continue
            if b["type"] == "colbreak":
                continue
            src = b.get("source", "")
            missing += 0 if src else 1
            rows.append(f"| {si} | {section} | {_plain(_claim(b))} | {_plain(src) if src else '**untagged**'} |")
    path.write_text(f"# Sources for {sheet.doc_title}\n\nEvery line on the sheet and where it came from. "
                    "Check any line against its source before the exam.\n\n" + "\n".join(rows) + "\n",
                    encoding="utf-8")
    return missing


def report(sheet: Sheet, layout: Layout, fit, docx: Path, pdf: Path, verdicts: list) -> list:
    cols = layout.preset.columns
    out = [f"BUILT {docx}", f"      {pdf}"] + capacity_lines(layout)
    out.append(f"PAGES {fit.pages} for {len(sheet.sides)} side(s); the exam allows {sheet.sides_allowed}")
    for p in range(1, fit.pages + 1):
        side = fit.page_side[p - 1]
        label = f"side {side + 1}" if side is not None else "side ?"
        free = " | ".join(f"col {c + 1} free {fit.free_lines[(p, c)]:4.1f}" for c in range(cols))
        out.append(f"  page {p} ({label}): {free}  (lines)")
    out.append("SECTIONS")
    for s in sections(sheet):
        page, col = fit.where.get(s["num"], (None, None))
        title = s["title"].replace("\n", " ")[:36]  # a line break in a title would split the report line
        if page is None:
            out.append(f"  {s['num']:>2} {title:36s} side {s['side'] + 1} -> not found in the PDF")
            continue
        on_side = fit.page_side[page - 1]
        flag = "" if on_side == s["side"] and fit.side_pages(s["side"])[:1] == [page] else "   <-- MOVED OFF ITS SIDE'S PAGE"
        out.append(f"  {s['num']:>2} {title:36s} side {s['side'] + 1} -> page {page} col {col + 1}{flag}")
    out.append("VERDICT")
    out += ["  " + v for v in verdicts]
    return out


def fit_json(sheet: Sheet, layout: Layout, fit, verdict_lines: list, warnings: list) -> dict:
    return dict(
        pages=fit.pages, sides=len(sheet.sides), sides_allowed=sheet.sides_allowed,
        page_side=[None if s is None else s + 1 for s in fit.page_side],
        free_lines={f"page{p}-col{c + 1}": round(v, 2) for (p, c), v in sorted(fit.free_lines.items())},
        overflow_lines={f"side{s + 1}": round(v, 1) for s, v in fit.overflow_lines.items()},
        sections={str(n): dict(page=p, col=c + 1) for n, (p, c) in fit.where.items()},
        lines_per_column=round(layout.lines_per_column, 1), column_width_pt=round(layout.colw_pt, 1),
        verdict=verdict_lines, warnings=warnings,
    )


def fits(sheet: Sheet, fit) -> bool:
    """Every side on exactly one page, and no more pages than sides."""
    return fit.pages == len(sheet.sides) and all(len(fit.side_pages(s)) == 1 for s in range(len(sheet.sides)))


def checked_pass(pass_no: int, notes: list, build) -> tuple:
    """Run one build pass; a LibreOffice or PDF-reader failure is tagged with its pass and banner notes."""
    try:
        return build()
    except (OfficeError, MeasureError) as exc:
        raise PassFailed(pass_no, notes, exc) from exc


def build_fitted(sheet: Sheet, layout: Layout, figs: dict, docx: Path) -> tuple:
    """Pass 1 measures where each section lands; pass 2 fills the banner index from that.
    Returns (pdf, fit, index, banner sizes, banner notes). Raises PassFailed."""
    empty = [[[] for _ in range(layout.preset.columns)] for _ in sheet.sides]
    sizes, notes = fit_banner(sheet, layout, empty)
    pdf, fit = checked_pass(1, notes, lambda: build_pass(sheet, layout, figs, empty, sizes, docx))
    index = index_columns(fit, sections(sheet), len(sheet.sides), layout.preset.columns)
    if layout.has_index:
        sizes, notes = fit_banner(sheet, layout, index)
        pdf, fit = checked_pass(2, notes, lambda: build_pass(sheet, layout, figs, index, sizes, docx))
    return pdf, fit, index, sizes, notes


def warning_lines(warnings: list, name: str) -> list:
    if not warnings:
        return []
    out = [f"WARNINGS ({len(warnings)})"] + ["  " + w for w in warnings[:MAX_WARNINGS_SHOWN]]
    if len(warnings) > MAX_WARNINGS_SHOWN:
        out.append(f"  ... and {len(warnings) - MAX_WARNINGS_SHOWN} more in {name}-fit.json")
    return out


def failure_lines(docx: Path, failed: PassFailed, layout: Layout, warnings: list, sources: str) -> list:
    """What a build that stopped at LibreOffice or the PDF reader still left: any PDF beside the .docx,
    never measured, so never to be delivered as fitted; the capacity lines, which need no PDF; and every
    warning, since no fit file is written."""
    if failed.pass_no > 1:
        state = " (second pass)"
    else:
        state = " (first pass, so its banner index is blank)" if layout.has_index else ""
    pdf = docx.with_suffix(".pdf")
    out = [f"DOCX {docx}{state}; the fit was not measured"]
    if pdf.exists():
        out.append(f"PDF  {pdf} was not measured by this build, so it may not fit: do not deliver it as fitted")
    out += capacity_lines(layout)
    if warnings:
        out += [f"WARNINGS ({len(warnings)})"] + ["  " + w for w in warnings]
    return out + [sources]


def figure_lines(made: dict) -> list:
    drawn = {n: how for n, how in made.items() if how != "png"}
    return ["FIGURES " + ", ".join(f"{n} ({how})" for n, how in sorted(drawn.items()))] if drawn else []


def preview_lines(paths: list, used) -> list:
    if paths:
        return [f"PREVIEWS {', '.join(str(p) for p in paths)} ({used})"]
    return ["PREVIEWS none: no PDF renderer worked (pdftoppm, pypdfium2, PyMuPDF or LibreOffice)"]


def load(content: str) -> tuple:
    """The checked sheet and its layout. Raises ContentError or LayoutError."""
    try:
        sheet = load_sheet(content)
    except OSError as exc:
        raise ContentError(f"cannot read {exc.filename or content}: {exc.strerror or exc}") from exc
    except UnicodeDecodeError as exc:
        raise ContentError(f"{Path(content).name}: not UTF-8 text ({exc.reason} at byte {exc.start}); "
                           "save it as UTF-8") from exc
    try:
        return sheet, make_layout(sheet.paper, sheet.mode, sheet.layout, sheet.min_font_pt)
    except LayoutError:
        raise
    except (TypeError, ValueError) as exc:  # an override that is not a number
        raise LayoutError(f"layout: {exc}") from exc


def output_place(args) -> tuple:
    """The output folder (made if needed) and the base name of the files in it."""
    out = Path(args.out) if args.out else Path(args.content).resolve().parent / "build"
    try:
        out.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise CommandError(f"cannot make the output folder {out} ({exc.strerror or exc}); "
                           "choose another with --out") from exc
    if not os.access(out, os.W_OK):
        raise CommandError(f"the output folder {out} is not writable; choose another with --out")
    name = args.name or Path(args.content).stem
    for path in (out / f"{name}{end}" for end in OUTPUT_ENDINGS):
        if _same_file(path, args.content):
            raise CommandError(f"{path} is the content file, and the build would replace it; "
                               "choose another --name or --out")
    return out, name


def _same_file(path: Path, other: str) -> bool:
    """Whether `path` exists and is the file `other` (through any link or letter case)."""
    try:
        return path.exists() and os.path.samefile(path, other)
    except OSError:
        return False


def earlier_outputs(out: Path, name: str) -> list:
    """The fit file and page images (NAME-p1.png, NAME-side1.png, ...) a build with this name writes."""
    preview = re.compile(re.escape(name) + r"-(?:p|side)\d+\.png")
    try:
        images = sorted(p for p in out.iterdir() if preview.fullmatch(p.name))
    except OSError as exc:
        raise CommandError(f"cannot list the output folder {out} ({exc.strerror or exc}); "
                           "choose another with --out") from exc
    return [out / f"{name}-fit.json"] + images


def remove_earlier_outputs(out: Path, name: str) -> None:
    """Remove an earlier build's fit file and page images before this build writes anything, so a
    failed build never leaves them beside its own .docx and no stale page outlives a rebuild."""
    for path in earlier_outputs(out, name):
        try:
            path.unlink()
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise CommandError(f"cannot remove {path}, left by an earlier build ({exc.strerror or exc}); "
                               "close it in other programs, or choose another folder with --out") from exc


def run(args) -> int:
    sheet, layout = load(args.content)
    out, name = output_place(args)
    figs, fig_notes, made = figures.prepare(sheet, layout, out / "figures")
    # Written and gathered before LibreOffice runs, so they survive a LibreOffice failure. The warnings
    # that can drop an exam rule go first, so the report never cuts them (SKILL.md: fix those first).
    first = list(sheet.rule_warnings)
    rest = [w for w in sheet.warnings if w not in sheet.rule_warnings]
    early = fig_notes + figure_font_warnings(sheet, layout) + wrap_warnings(sheet, layout) + rest
    remove_earlier_outputs(out, name)
    untagged = sources_report(sheet, out / f"{name}-sources.md")
    sources = f"SOURCES {out / (name + '-sources.md')} ({untagged} untagged)"
    docx = out / f"{name}.docx"
    try:
        pdf, fit, index, sizes, banner_notes = build_fitted(sheet, layout, figs, docx)
    except PassFailed as failed:
        print("\n".join(failure_lines(docx, failed, layout, first + failed.banner_notes + early, sources)))
        return report_error(failed.cause)
    warnings = first + banner_notes + early
    verdicts = verdict(fit, len(sheet.sides), layout.preset.columns)
    lines = report(sheet, layout, fit, docx, pdf, verdicts) + figure_lines(made)
    lines += warning_lines(warnings, name) + [sources]
    if not args.no_previews:
        lines += preview_lines(*make_previews(sheet, layout, figs, index, sizes, pdf, out, name, fit.pages))
    (out / f"{name}-fit.json").write_text(json.dumps(fit_json(sheet, layout, fit, verdicts, warnings), indent=1),
                                          encoding="utf-8")
    print("\n".join(lines))
    return EXIT_OK if fits(sheet, fit) else EXIT_OVER


ERRORS = (((ContentError, LayoutError), "CONTENT ERROR", EXIT_CONTENT),
          ((CommandError,), "COMMAND ERROR", EXIT_CONTENT),
          ((figures.FigureError,), "FIGURE ERROR", EXIT_FIGURE),
          ((OfficeError, MeasureError), "BUILD ERROR", EXIT_OFFICE))


def report_error(exc: Exception) -> int:
    """Print an error and return its exit code. An error of no known kind is a bug: exit 5."""
    sys.stdout.flush()
    for kinds, label, code in ERRORS:
        if isinstance(exc, kinds):
            print(f"{label}: {exc}", file=sys.stderr)
            return code
    print(f"INTERNAL ERROR (a bug, please report it): {type(exc).__name__}: {exc}", file=sys.stderr)
    traceback.print_exception(type(exc), exc, exc.__traceback__, file=sys.stderr)
    return EXIT_INTERNAL


def main(argv=None) -> int:
    args = parse_args(argv)
    try:
        return capacity(args) if args.capacity else run(args)
    except Exception as exc:  # known errors keep their exit codes; SystemExit and Ctrl-C pass through
        return report_error(exc)


if __name__ == "__main__":
    sys.exit(main())
