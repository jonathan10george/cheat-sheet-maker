"""The fit report's side detection and section matching, the build command line, exit codes,
and how LibreOffice failures are reported. Run from skill/tests:
python3 -I -m unittest discover -s . -p 'test_*.py' -v"""
import importlib.util
import inspect
import io
import json
import os
import shutil
import sys
import tempfile
import unicodedata
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parents[1] / "exam-reference-sheet"
sys.path.insert(0, str(SKILL / "scripts"))

import build_sheet  # noqa: E402
from sheet import fit as fitmod  # noqa: E402
from sheet import office  # noqa: E402
from sheet.content import ContentError  # noqa: E402
from sheet.docx_package import write_docx  # noqa: E402
from sheet.figures import FigureError  # noqa: E402
from sheet.fit import Fit, analyse, verdict  # noqa: E402
from sheet.layout import LayoutError, make_layout  # noqa: E402
from sheet.measure import Frag, MeasureError, PageText  # noqa: E402

TITLE = "ECON 101 MIDTERM"
TITLE_BASELINE, INDEX_BASELINE, BODY_BASELINE = 26.4, 39.0, 54.9  # where a letter sheet prints them


def installed(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def banner(page, label, subtitle="", legend=(), chips=(), title=TITLE):
    """One page's banner as the PDF reader sees it: the title row, then the index row."""
    row1 = [(18.0, title), (141.9, f"    {label}    "), (237.6, subtitle)]
    row1 += [(517.0 + 40 * i, f" {name} ") for i, name in enumerate(legend)]
    row2 = [(18.0 + 35 * i, f" {chip} ") for i, chip in enumerate(chips)]
    return ([Frag(page, x, TITLE_BASELINE, 12.5, t) for x, t in row1 if t]
            + [Frag(page, x, INDEX_BASELINE, 7.5, t) for x, t in row2])


def page_text(n_pages, frags):
    """A PageText with the fragments in scrambled order, as readers may return them."""
    return PageText(n_pages, ((612.0, 792.0),) * n_pages, tuple(reversed(frags)), ())


def sides_of(n_pages, frags, labels, title=TITLE, secs=()):
    return analyse(page_text(n_pages, frags), make_layout("letter"), labels, list(secs), title=title).page_side


COLUMN_X = (14.5, 210.0, 420.0)  # where each column of a letter sheet starts, give or take


def bar(page, col, row, num, printed):
    """A section bar as the PDF reader sees it: the number chip, then the title as printed."""
    base, x = BODY_BASELINE + 30 * row, COLUMN_X[col]
    return [Frag(page, x, base, 9.5, f" {num} "), Frag(page, x + 9.5, base, 9.5, printed)]


def section(num, title, side=0, tag=""):
    return dict(num=num, title=title, short=title[:8], tag=tag, unit="u1", side=side)


def where_of(frags, secs, n_pages=1):
    return analyse(page_text(n_pages, frags), make_layout("letter"), ["SIDE 1"], secs, title=TITLE).where


# Titles in smart caps: a run keeps its case when a capital follows its first letter or it holds a
# Greek letter, and it also holds a lowercase or Greek letter; every other run prints in capitals.
SMART_CAPS = (("McNemar’s test", " McNemar’s TEST"), ("HbA1c levels", " HbA1c LEVELS"),
              ("Isı ve sıcaklık", " ISI VE SICAKLIK"), ("β-galactosidase assay", " β-GALACTOSIDASE ASSAY"),
              ("Ka/Kb and NaCl", " KA/KB AND NaCl"), ("DNA’s role", " DNA’S ROLE"),
              ("mM vs μM, α and β", " mM VS μM, α AND β"))
# As a real build reads bars back: ı prints as I, and letters printed from a fallback font read
# back as another letter (CJK) or at the end of the line (ℝ, ℕ, 𝔼).
READ_BACK = (("Isı ve sıcaklık", " ISI VE SICAKLIK"), ("Hücre zarı", " HÜCRE ZARI"),
             ("Maps on ℝ and ℕ", " MAPS ON  AND ℝ ℕ"), ("细胞生物学", " 细细细细细"),
             ("Expectation 𝔼X rules", " EXPECTATION X RULES𝔼"), ("Supply and demand", " SUPPLY AND DEMAND"))


class SideDetection(unittest.TestCase):
    def test_norm_keeps_letters_and_digits_of_any_script(self):
        self.assertNotEqual(fitmod.norm("SIDE α"), fitmod.norm("SIDE β"))
        self.assertEqual(fitmod.norm("第一面"), "第一面")
        self.assertEqual(fitmod.norm("Km, Vmax and pH"), fitmod.norm("KM, VMAX AND PH"))
        self.assertEqual(fitmod.norm("Proﬁt in µM"), fitmod.norm("PROFIT IN μM"))
        self.assertEqual(fitmod.norm("Straße"), fitmod.norm("STRASSE"))

    def test_unit_names_that_repeat_the_labels_do_not_confuse_the_sides(self):
        legend = ("Midterm 1", "Midterm 2")
        frags = (banner(1, "MIDTERM 1", "Markets", legend, ("1", "Habits"))
                 + banner(2, "MIDTERM 2", "Costs", legend, ("4", "Costs")))
        self.assertEqual(sides_of(2, frags, ["MIDTERM 1", "MIDTERM 2"]), (0, 1))

    def test_a_label_inside_an_index_chip_does_not_match(self):
        frags = (banner(1, "A", "Markets", ("Weeks 1 to 3",), ("1", "Basics", "2", "B rules"))
                 + banner(2, "B", "Costs", ("Weeks 1 to 3",), ("4", "Costs")))
        self.assertEqual(sides_of(2, frags, ["A", "B"]), (0, 1))

    def test_greek_labels_are_told_apart(self):
        frags = banner(1, "SIDE α", "Markets") + banner(2, "SIDE β", "Costs")
        self.assertEqual(sides_of(2, frags, ["SIDE α", "SIDE β"]), (0, 1))

    def test_labels_the_pdf_cannot_read_back_fall_back_to_side_order(self):
        # LibreOffice drew the missing CJK glyphs as boxes that all read back as the first character.
        frags = banner(1, "第第第", "Markets") + banner(2, "第第第", "Costs")
        self.assertEqual(sides_of(2, frags, ["第一面", "第二面"]), (0, 1))

    def test_an_overflow_page_repeats_its_banner_and_stays_on_its_side(self):
        frags = banner(1, "SIDE 1", "Markets") + banner(2, "SIDE 1", "Markets") + banner(3, "SIDE 2", "Costs")
        self.assertEqual(sides_of(3, frags, ["SIDE 1", "SIDE 2"]), (0, 0, 1))
        boxes = banner(1, "第第第", "Markets") + banner(2, "第第第", "Markets") + banner(3, "第第第", "Costs")
        self.assertEqual(sides_of(3, boxes, ["第一面", "第二面"]), (0, 0, 1))

    def test_labels_that_normalize_alike_are_split_by_side_order(self):
        frags = banner(1, "Side 1", "same") + banner(2, "SIDE 1", "same")
        self.assertEqual(sides_of(2, frags, ["Side 1", "SIDE 1"]), (0, 1))

    def test_a_label_that_starts_another_label(self):
        frags = banner(1, "A", "Basics") + banner(2, "AB", "Costs")
        self.assertEqual(sides_of(2, frags, ["A", "AB"]), (0, 1))
        frags = banner(1, "SIDE 10", "Basics") + banner(2, "SIDE 1", "Costs")
        self.assertEqual(sides_of(2, frags, ["SIDE 10", "SIDE 1"]), (0, 1))

    def test_a_page_without_a_banner_is_unknown(self):
        frags = banner(1, "SIDE 1", "Markets") + [Frag(2, 14.5, BODY_BASELINE, 9.5, "body text only")]
        self.assertEqual(sides_of(2, frags, ["SIDE 1"]), (0, None))

    def test_section_titles_match_in_smart_caps_and_in_full_capitals(self):
        secs = [dict(num=1, title="Km, Vmax and pH", short="K", tag="", unit="u1", side=0),
                dict(num=2, title="mM vs μM, α and β", short="M", tag="", unit="u1", side=0),
                dict(num=3, title="mRNA, cDNA and mV, σ", short="R", tag="", unit="u1", side=0)]
        body = [(1, BODY_BASELINE, " KM, VMAX AND pH"), (1, BODY_BASELINE + 30, " mM VS μM, α AND β"),
                (1, BODY_BASELINE + 60, " MRNA, CDNA AND MV, Σ")]
        frags = banner(1, "SIDE 1", "Markets")
        for num, (page, base, text) in enumerate(body, 1):
            frags += [Frag(page, 14.5, base, 9.5, f" {num} "), Frag(page, 24.0, base, 9.5, text)]
        found = analyse(page_text(1, frags), make_layout("letter"), ["SIDE 1"], secs, title=TITLE).where
        self.assertEqual(found, {1: (1, 0), 2: (1, 0), 3: (1, 0)})

    def test_identical_banners_follow_the_page_each_side_opens_on(self):
        # Neither label reads back, so every page shows the same banner, and each side's first
        # section bar shows where the side starts. `opens` maps each side to that bar's page.
        def sides(n_pages, opens):
            frags = [f for page in range(1, n_pages + 1) for f in banner(page, "第第第", "同")]
            secs = [section(side + 1, f"Topic {side + 1}", side) for side in opens]
            for side, page in opens.items():
                frags += bar(page, 0, 0, side + 1, f" TOPIC {side + 1}")
            return sides_of(n_pages, frags, ["第一面", "第二面"], secs=secs)

        self.assertEqual(sides(3, {0: 1, 1: 2}), (0, 1, 1), "side 2 spills")
        self.assertEqual(sides(3, {0: 1, 1: 3}), (0, 0, 1), "side 1 spills")
        self.assertEqual(sides(4, {0: 1, 1: 3}), (0, 0, 1, 1), "both sides spill")


    def test_a_false_bar_on_a_spill_page_does_not_move_a_banner_that_names_its_side(self):
        # Page 2 repeats side 1's banner, which reads back, so a line wrongly taken for side 2's
        # first bar on that page must not make it side 2.
        labels = ["Side 1", "Side 2"]
        b1, b2 = (fitmod.norm(TITLE + label) for label in labels)
        self.assertEqual(fitmod.page_sides([b1, b1, b2], TITLE, labels, {2: 1}), (0, 0, 1))
        self.assertEqual(fitmod.page_sides([b1, b2, b2], TITLE, labels, {2: 1}), (0, 1, 1))


class SectionMatching(unittest.TestCase):
    def test_norm_matches_a_letter_with_the_capital_the_bar_prints(self):
        for typed, printed in (("Isı ve sıcaklık", "ISI VE SICAKLIK"), ("Kırılma indisi", "KIRILMA INDISI"),
                               ("McNemar’s test", "MCNEMAR’S TEST"), ("HbA1c levels", "HBA1C LEVELS")):
            with self.subTest(typed=typed):
                self.assertEqual(fitmod.norm(typed), fitmod.norm(printed))

    def test_smart_caps_titles_are_found(self):
        frags = banner(1, "SIDE 1", "Stats")
        secs = [section(num, title) for num, (title, _) in enumerate(SMART_CAPS, 1)]
        for num, (_, printed) in enumerate(SMART_CAPS, 1):
            frags += bar(1, 0, num - 1, num, printed)
        self.assertEqual(where_of(frags, secs), {num: (1, 0) for num in range(1, len(SMART_CAPS) + 1)})

    def test_titles_are_found_however_the_section_bar_prints_them(self):
        from sheet.docx_body import display_title  # the bar's own smart caps
        for title, _ in SMART_CAPS + READ_BACK:
            with self.subTest(title=title):
                frags = banner(1, "SIDE 1", "Stats") + bar(1, 1, 0, 1, " " + display_title(title))
                self.assertEqual(where_of(frags, [section(1, title)]), {1: (1, 1)})

    def test_titles_whose_letters_read_back_differently_are_found(self):
        places = ((1, 0), (1, 1), (1, 2), (2, 0), (2, 1), (2, 2))
        frags = banner(1, "SIDE 1", "Heat") + banner(2, "SIDE 1", "Heat")
        secs = [section(num, title) for num, (title, _) in enumerate(READ_BACK, 1)]
        for num, ((_, printed), (page, col)) in enumerate(zip(READ_BACK, places), 1):
            frags += bar(page, col, 0, num, printed)
        self.assertEqual(where_of(frags, secs, n_pages=2), dict(enumerate(places, 1)))

    def test_a_bar_is_looked_for_after_the_bar_before_it(self):
        # Only the number of section 3's bar reads back, so the line "3 ATP" in section 1, before
        # section 2's bar, must not be taken for it.
        secs = [section(1, "Membranes"), section(2, "Transport"), section(3, "细胞生物学")]
        frags = (banner(1, "SIDE 1", "Cells") + bar(1, 0, 0, 1, " MEMBRANES")
                 + [Frag(1, 14.5, BODY_BASELINE + 10, 9.5, "3 ATP:"), Frag(1, 40.0, BODY_BASELINE + 10, 9.5, " made")]
                 + bar(1, 1, 0, 2, " TRANSPORT") + bar(1, 2, 0, 3, " 细细细细细"))
        self.assertEqual(where_of(frags, secs), {1: (1, 0), 2: (1, 1), 3: (1, 2)})

    def test_a_number_inside_a_line_is_not_taken_for_a_bar(self):
        # Section 2's title is all CJK, so only its number is ASCII. Neither the item "第2声", whose
        # only ASCII character is that number, nor a line opening with 20 is its bar.
        secs = [section(1, "声调"), section(2, "复习")]
        frags = (banner(1, "SIDE 1", "Chinese") + bar(1, 0, 0, 1, " 声调")
                 + [Frag(1, 14.5, BODY_BASELINE + 10, 9.5, "第2声:"), Frag(1, 40.0, BODY_BASELINE + 10, 9.5, " falling")]
                 + [Frag(1, 14.5, BODY_BASELINE + 20, 9.5, "20 strokes:"), Frag(1, 60.0, BODY_BASELINE + 20, 9.5, " 森")]
                 + bar(1, 1, 0, 2, " 复复"))
        self.assertEqual(where_of(frags, secs), {1: (1, 0), 2: (1, 1)})

    def test_a_title_that_starts_with_a_digit_is_still_found_by_its_ascii_letters(self):
        frags = banner(1, "SIDE 1", "Chinese") + bar(1, 2, 0, 1, " 4 种种种")
        self.assertEqual(where_of(frags, [section(1, "4 种声调")]), {1: (1, 2)})

    # Body lines as they read back: a numbered list, item labels, a count, an all-Chinese item (typed
    # and as read), and the number alone or before a blank, as an indented line reads (its no-break
    # spaces read back as nothing). Only a section bar's number chip prints with a blank before it.
    BODY_LINES = (("1. tone one", "2. tone two", "3. tone three", "4. tone four", "5. neutral", "6. sandhi"),
                  ("4声: falling tone",), ("4. falling tone",), ("4th tone: falling",), ("40 strokes: 森",),
                  ("4 cases: 是, 不",), ("4声：全降调",), ("4声：全全全",),
                  ("4 去声，全降调",), ("4",))

    def test_body_lines_that_open_with_a_bar_number_are_not_its_bar(self):
        secs = [section(1, "声调"), section(2, "汉字"), section(3, "语法"), section(4, "复习")]
        head = banner(1, "SIDE 1", "Chinese")
        for num, printed in ((1, " 声声"), (2, " 汉汉"), (3, " 语语")):
            head += bar(1, 0, num - 1, num, printed)
        for lines in self.BODY_LINES:
            with self.subTest(lines=lines):
                body = [Frag(1, COLUMN_X[1], BODY_BASELINE + 12 * row, 9.5, text) for row, text in enumerate(lines)]
                frags = head + body + bar(1, 2, 0, 4, " 复复")
                self.assertEqual(where_of(frags, secs), {1: (1, 0), 2: (1, 0), 3: (1, 0), 4: (1, 2)})

    def test_a_body_line_that_reads_as_the_number_and_title_is_not_the_bar(self):
        secs = [section(3, "语法"), section(4, "声")]
        frags = (banner(1, "SIDE 1", "Chinese") + bar(1, 0, 0, 3, " 语语")
                 + [Frag(1, COLUMN_X[1], BODY_BASELINE, 9.5, "4声: falling tone")] + bar(1, 2, 0, 4, " 声"))
        self.assertEqual(where_of(frags, secs), {3: (1, 0), 4: (1, 2)})

    def test_a_line_with_the_bar_number_and_other_ascii_letters_is_not_an_all_cjk_bar(self):
        # Bar 4's title reads back as other letters, so its line's ASCII letters and digits, "4", must be
        # all the line holds: "4 cases" is not it, even after a blank.
        secs = [section(3, "语法"), section(4, "复习")]
        frags = (banner(1, "SIDE 1", "Chinese") + bar(1, 0, 0, 3, " 语语")
                 + bar(1, 1, 0, 4, "cases: 是, 不") + bar(1, 2, 0, 4, " 复复"))
        self.assertEqual(where_of(frags, secs), {3: (1, 0), 4: (1, 2)})

    def test_a_tagged_bar_whose_title_reads_back_as_other_letters_is_found_by_its_number_and_tag(self):
        # The tag prints at the column's right edge, so the bar reads " 4 复复L4": ASCII 4L4.
        frags = banner(1, "SIDE 1", "Chinese") + bar(1, 1, 0, 4, " 复复")
        frags.append(Frag(1, COLUMN_X[1] + 170, BODY_BASELINE, 8.5, "L4"))
        self.assertEqual(where_of(frags, [section(4, "复习", tag="L4")]), {4: (1, 1)})

    def test_a_title_that_starts_with_a_circled_number_is_found(self):
        # ① folds to 1, so the bar reads as "17 1" and its CJK as other letters; "17.①" is an item.
        secs = [section(16, "复习"), section(17, "①基础")]
        frags = (banner(1, "SIDE 1", "Chinese") + bar(1, 0, 0, 16, " 复复")
                 + [Frag(1, COLUMN_X[1], BODY_BASELINE, 9.5, "17.①基基")] + bar(1, 2, 0, 17, " ①基基"))
        self.assertEqual(where_of(frags, secs), {16: (1, 0), 17: (1, 2)})

    def test_a_title_with_a_line_break_is_found_by_its_first_line(self):
        # ı prints as I, a letter the ASCII match cannot pair with the title, so only the first line can.
        for title, first, second in (("Cells\nand signaling", " CELLS", "AND SIGNALING"),
                                     ("Hücre zarı\nve sinyal", " HÜCRE ZARI", "VE SINYAL")):
            with self.subTest(title=title):
                frags = banner(1, "SIDE 1", "Cells") + bar(1, 1, 0, 1, first)
                frags += [Frag(1, COLUMN_X[1], BODY_BASELINE + 11, 9.5, second)]
                self.assertEqual(where_of(frags, [section(1, title)]), {1: (1, 1)})


def run_main(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = build_sheet.main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


class Capacity(unittest.TestCase):
    def test_min_font_scales_the_space_like_the_content_rule(self):
        code, out, _ = run_main(["--capacity", "letter", "--min-font", "11"])
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "\n".join(build_sheet.capacity_lines(make_layout("letter", "typed", None, 11))))
        self.assertIn("body 11 pt", out)

    def test_capacity_without_min_font_prints_the_same_lines_as_before(self):
        code, out, _ = run_main(["--capacity", "a4", "--mode", "handwriting"])
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "\n".join(build_sheet.capacity_lines(make_layout("a4", "handwriting"))))

    def test_min_font_out_of_range_is_a_command_error(self):
        code, out, err = run_main(["--capacity", "letter", "--min-font", "40"])
        self.assertEqual(code, 2)
        self.assertIn("COMMAND ERROR", err)
        self.assertNotIn("Traceback", err)

    def test_min_font_and_mode_belong_to_capacity(self):
        for extra in (["--min-font", "9"], ["--mode", "handwriting"]):
            with self.subTest(extra=extra), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
                build_sheet.parse_args(["c.json"] + extra)
            self.assertEqual(ctx.exception.code, 2)


class Flags(unittest.TestCase):
    def test_no_embed_fonts_flag_is_gone(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
            build_sheet.parse_args(["c.json", "--no-embed-fonts"])
        self.assertEqual(ctx.exception.code, 2)
        self.assertNotIn("no-embed-fonts", build_sheet.__doc__)

    def test_write_docx_still_takes_embed_fonts(self):
        self.assertIn("embed_fonts", inspect.signature(write_docx).parameters)

    def test_a_name_with_a_folder_in_it_is_a_command_error(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
            build_sheet.parse_args(["c.json", "--name", "sub/sheet"])
        self.assertEqual(ctx.exception.code, 2)


def small_raw():
    """A one-side sheet with no figures, a dash and an untagged line (two warnings)."""
    return {"format": "exam-reference-sheet/1", "title": "TEST 101 FINAL",
            "rules": {"paper": "letter", "sides_allowed": 1},
            "units": [{"id": "u1", "name": "Unit 1"}],
            "sides": [{"label": "SIDE 1", "subtitle": "only", "blocks": [
                {"type": "section", "title": "Alpha", "unit": "u1"},
                {"type": "item", "label": "Dash", "text": "one \u2014 two", "source": "L1"},
                {"type": "item", "label": "Untagged", "text": "no source here"}]}]}


CRASHING_HELPER = '''
import subprocess


def run_soffice(args, **kwargs):
    return subprocess.CompletedProcess(["soffice"] + list(args), 139, "", "soffice crashed (stand-in)")
'''

UNREADABLE_PDF_HELPER = '''
import subprocess
from pathlib import Path


def run_soffice(args, **kwargs):
    args = list(args)
    src, outdir = Path(args[-1]), Path(args[args.index("--outdir") + 1])
    (outdir / (src.stem + ".pdf")).write_bytes(b"this is not a PDF")
    return subprocess.CompletedProcess(["soffice"] + args, 0, "", "")
'''

RECORDING_HELPER = '''
import subprocess
from pathlib import Path

SEEN = []


def run_soffice(args, **kwargs):
    SEEN.append(dict(kwargs))
    args = list(args)
    src, outdir = Path(args[-1]), Path(args[args.index("--outdir") + 1])
    (outdir / (src.stem + ".pdf")).write_bytes(b"%PDF-1.4 stand-in")
    return subprocess.CompletedProcess(["soffice"] + args, 0, "", "")
'''


SECOND_PASS_CRASH_HELPER = '''
import subprocess
from pathlib import Path

CALLS = []


def run_soffice(args, **kwargs):
    args = list(args)
    CALLS.append(args)
    if len(CALLS) > 1:
        return subprocess.CompletedProcess(["soffice"] + args, 139, "", "crashed on pass 2 (stand-in)")
    from pypdf import PdfWriter
    src, outdir = Path(args[-1]), Path(args[args.index("--outdir") + 1])
    writer = PdfWriter()
    writer.add_blank_page(612, 792)
    with open(outdir / (src.stem + ".pdf"), "wb") as handle:
        writer.write(handle)
    return subprocess.CompletedProcess(["soffice"] + args, 0, "", "")
'''


def raising_helper(expr):
    return f'''
import subprocess


def run_soffice(args, **kwargs):
    raise {expr}
'''


FAKE_SOFFICE = '''#!{python}
import sys
from pathlib import Path

args = sys.argv[1:]
src, outdir = Path(args[-1]), Path(args[args.index("--outdir") + 1])
(outdir / (src.stem + ".pdf")).write_bytes(b"%PDF-1.4 plain soffice stand-in")
'''


class HelperCase(unittest.TestCase):
    """Runs LibreOffice calls through a stand-in for the claude.ai helper (office/soffice.py)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fit-cli-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        saved_path = list(sys.path)
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), saved_path))
        self.addCleanup(self.forget_helper)
        self.forget_helper()

    @staticmethod
    def forget_helper():
        for name in [n for n in sys.modules if n == "office" or n.startswith("office.")]:
            del sys.modules[name]

    def use_helper(self, source):
        folder = self.tmp / "helper"
        (folder / "office").mkdir(parents=True, exist_ok=True)
        (folder / "office" / "__init__.py").write_text("", encoding="utf-8")
        (folder / "office" / "soffice.py").write_text(source, encoding="utf-8")
        patcher = mock.patch.dict(os.environ, {"SHEET_SOFFICE_HELPER_DIR": str(folder)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def without_plain_soffice(self):
        patcher = mock.patch.object(office, "find_soffice", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_soffice(self, executable=True):
        path = self.tmp / "soffice-stand-in"
        path.write_text(FAKE_SOFFICE.format(python=sys.executable), encoding="utf-8")
        path.chmod(0o755 if executable else 0o644)
        patcher = mock.patch.object(office, "find_soffice", return_value=str(path))
        patcher.start()
        self.addCleanup(patcher.stop)
        return path

    def docx(self):
        path = self.tmp / "sheet.docx"
        path.write_bytes(b"stand-in docx")
        return path


class RunConvert(HelperCase):
    def assertOfficeError(self, *fragments):
        with self.assertRaises(office.OfficeError) as ctx:
            office.to_pdf(self.docx())
        for fragment in fragments:
            self.assertIn(fragment, str(ctx.exception))
        return ctx.exception

    def test_helper_that_cannot_find_soffice_becomes_an_office_error(self):
        self.use_helper(raising_helper("FileNotFoundError(2, 'No such file or directory', 'soffice')"))
        self.without_plain_soffice()
        self.assertOfficeError("FileNotFoundError", "No such file or directory")

    def test_shim_compile_failure_becomes_an_office_error(self):
        self.use_helper(raising_helper("subprocess.CalledProcessError(1, ['gcc', 'shim.c'])"))
        self.without_plain_soffice()
        self.assertOfficeError("CalledProcessError", "gcc")

    def test_helper_that_fails_to_import_becomes_an_office_error(self):
        self.use_helper("raise ImportError('the shim module is missing')\n")
        self.without_plain_soffice()
        self.assertOfficeError("ImportError", "the shim module is missing")

    def test_a_timeout_keeps_its_own_message_and_does_not_retry(self):
        self.use_helper(raising_helper("subprocess.TimeoutExpired('soffice', 240)"))
        with mock.patch.object(office, "find_soffice") as find:
            self.assertOfficeError(f"took longer than {office.TIMEOUT_S} s")
        find.assert_not_called()

    def test_a_helper_that_raises_falls_back_to_plain_soffice(self):
        self.use_helper(raising_helper("OSError('the helper broke')"))
        self.fake_soffice()
        pdf = office.to_pdf(self.docx())
        self.assertEqual(pdf.read_bytes(), b"%PDF-1.4 plain soffice stand-in")

    def test_plain_soffice_that_cannot_start_becomes_an_office_error(self):
        self.use_helper(raising_helper("OSError('the helper broke')"))
        self.fake_soffice(executable=False)
        self.assertOfficeError("could not be started", "the helper broke")

    def test_the_helper_never_gets_an_env_argument(self):
        self.use_helper(RECORDING_HELPER)
        office.to_pdf(self.docx())
        seen = sys.modules["office.soffice"].SEEN
        self.assertEqual(len(seen), 1)
        self.assertNotIn("env", seen[0])
        self.assertEqual(seen[0].get("timeout"), office.TIMEOUT_S)


class ToPdf(HelperCase):
    def test_a_failed_conversion_does_not_reuse_an_older_pdf(self):
        self.use_helper(CRASHING_HELPER)
        docx = self.docx()
        old = docx.with_suffix(".pdf")
        old.write_bytes(b"%PDF-1.4 from the first pass")
        with self.assertRaises(office.OfficeError) as ctx:
            office.to_pdf(docx)
        self.assertIn("exit 139", str(ctx.exception))
        self.assertIn("soffice crashed (stand-in)", str(ctx.exception))
        self.assertFalse(old.exists())

    def test_a_clean_exit_without_a_pdf_is_a_failure(self):
        self.use_helper('import subprocess\n\n\ndef run_soffice(args, **kwargs):\n'
                        '    return subprocess.CompletedProcess(["soffice"], 0, "converted?", "")\n')
        with self.assertRaises(office.OfficeError) as ctx:
            office.to_pdf(self.docx())
        self.assertIn("exit 0", str(ctx.exception))
        self.assertIn("converted?", str(ctx.exception))


class FailedBuilds(HelperCase):
    def build(self, paper="letter"):
        raw = small_raw()
        raw["rules"]["paper"] = paper
        content = self.tmp / "small.json"
        content.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        return run_main([content, "--out", self.tmp / "build", "--no-previews"])

    def test_a_card_has_no_banner_index_to_mention(self):
        self.use_helper(CRASHING_HELPER)
        code, out, err = self.build(paper="index-3x5")
        self.assertEqual(code, 3, out + err)
        self.assertIn("small.docx; the fit was not measured", out)
        self.assertNotIn("banner index", out)

    @unittest.skipUnless(installed("pypdf"), "needs pypdf")
    def test_a_second_pass_failure_says_so_and_leaves_no_pdf(self):
        self.use_helper(SECOND_PASS_CRASH_HELPER)
        code, out, err = self.build()
        self.assertEqual(code, 3, out + err)
        self.assertIn("(second pass); the fit was not measured", out)
        self.assertIn("crashed on pass 2 (stand-in)", err)
        self.assertFalse((self.tmp / "build" / "small.pdf").exists())

    def test_a_libreoffice_failure_still_leaves_the_docx_sources_and_warnings(self):
        self.use_helper(CRASHING_HELPER)
        code, out, err = self.build()
        self.assertEqual(code, 3, out + err)
        self.assertTrue((self.tmp / "build" / "small.docx").is_file())
        self.assertTrue((self.tmp / "build" / "small-sources.md").is_file())
        self.assertFalse((self.tmp / "build" / "small.pdf").exists())
        self.assertNotIn("not measured by this build", out)
        self.assertIn("PAPER letter (US Letter", out)  # the capacity lines need no PDF
        self.assertIn("first pass", out)
        self.assertIn("WARNINGS", out)
        self.assertIn("em or en dash", out)
        self.assertIn("SOURCES", out)
        self.assertIn("BUILD ERROR", err)
        self.assertIn("exit 139", err)
        self.assertNotIn("Traceback", err)

    def test_a_pdf_reader_failure_exits_3_with_the_same_outputs(self):
        self.use_helper(UNREADABLE_PDF_HELPER)
        code, out, err = self.build()
        self.assertEqual(code, 3, out + err)
        self.assertTrue((self.tmp / "build" / "small.docx").is_file())
        self.assertTrue((self.tmp / "build" / "small-sources.md").is_file())
        self.assertIn("WARNINGS", out)
        self.assertIn("cannot read the PDF", err)
        self.assertIn("small.pdf was not measured by this build, so it may not fit: do not deliver it as fitted", out)
        self.assertIn("PAPER letter (US Letter", out)

    def test_warnings_that_drop_an_exam_rule_come_first_in_the_report_and_the_fit_file(self):
        raw = small_raw()
        raw["rules"]["min_font"], raw["rule"] = 10, {"mode": "handwriting"}
        raw["sides"][0]["blocks"] += [{"type": "item", "label": f"W{i}", "text": "x" * 90, "source": "L1"}
                                      for i in range(16)]  # 16 words wider than a column
        content = self.tmp / "small.json"
        content.write_text(json.dumps(raw), encoding="utf-8")
        self.use_helper(RECORDING_HELPER)
        with mock.patch.object(build_sheet, "read_pdf", return_value=PageText(1, ((612.0, 792.0),), (), ())):
            code, out, err = run_main([content, "--out", self.tmp / "build", "--no-previews"])
        warnings = json.loads((self.tmp / "build" / "small-fit.json").read_text(encoding="utf-8"))["warnings"]
        self.assertEqual([w.split(":")[0] for w in warnings[:2]], ["rule", "rules.min_font"], out + err)
        shown = out.split("WARNINGS (")[1].splitlines()
        self.assertEqual([w.split(":")[0].strip() for w in shown[1:3]], ["rule", "rules.min_font"], out)

    def test_a_failed_build_prints_the_warnings_that_drop_an_exam_rule_first(self):
        raw = small_raw()  # its dash and untagged-line warnings would come first otherwise
        raw["rules"]["min_font"] = 10
        content = self.tmp / "small.json"
        content.write_text(json.dumps(raw), encoding="utf-8")
        self.use_helper(CRASHING_HELPER)
        code, out, err = run_main([content, "--out", self.tmp / "build", "--no-previews"])
        self.assertEqual(code, 3, out + err)
        shown = out.split("WARNINGS (")[1].splitlines()
        self.assertTrue(shown[1].strip().startswith("rules.min_font: "), out)

    STALE = ("small-fit.json", "small-p1.png", "small-p12.png", "small-side1.png", "small-side2.png")
    NOT_OURS = ("small-p1.png.bak", "small-pretty.png", "other-p1.png", "small-p.png", "notes.txt")

    def earlier_build(self):
        """A build folder holding a fit file and previews from an earlier build, and other files."""
        folder = self.tmp / "build"
        folder.mkdir()
        for name in self.STALE + self.NOT_OURS:
            (folder / name).write_text("from an earlier build", encoding="utf-8")
        return folder

    def test_a_failed_rebuild_leaves_no_fit_file_or_previews_from_an_earlier_build(self):
        folder = self.earlier_build()
        self.use_helper(CRASHING_HELPER)
        code, out, err = self.build()
        self.assertEqual(code, 3, out + err)
        left = {p.name for p in folder.iterdir()}
        self.assertEqual(left & set(self.STALE), set())
        self.assertLessEqual(set(self.NOT_OURS) | {"small.docx", "small-sources.md"}, left)

    def test_a_rebuild_without_previews_removes_the_earlier_ones(self):
        folder = self.earlier_build()
        self.use_helper(RECORDING_HELPER)
        blank_page = PageText(1, ((612.0, 792.0),), (), ())
        with mock.patch.object(build_sheet, "read_pdf", return_value=blank_page):
            code, out, err = self.build()
        self.assertIn(code, (0, 1), out + err)
        left = {p.name for p in folder.iterdir()}
        self.assertEqual(left & set(self.STALE), {"small-fit.json"})
        self.assertNotEqual((folder / "small-fit.json").read_text(encoding="utf-8"), "from an earlier build")
        self.assertLessEqual(set(self.NOT_OURS), left)

    def test_only_this_names_fit_file_and_page_images_count_as_earlier_outputs(self):
        folder = self.tmp / "out"
        folder.mkdir()
        ours = ("bio[1]+x-p1.png", "bio[1]+x-p10.png", "bio[1]+x-side2.png")
        for name in ours + ("bio1+x-p1.png", "bio[1]+x-p1.png.bak", "bio[1]+x-page1.png", "bio[1]+x-sources.md"):
            (folder / name).write_text("x", encoding="utf-8")
        found = build_sheet.earlier_outputs(folder, "bio[1]+x")
        self.assertEqual([p.name for p in found], ["bio[1]+x-fit.json"] + sorted(ours))

    def test_a_build_that_would_replace_its_content_file_is_a_command_error(self):
        content = self.tmp / "bio-fit.json"
        content.write_text(json.dumps(small_raw()), encoding="utf-8")
        self.use_helper(CRASHING_HELPER)
        code, out, err = run_main([content, "--name", "bio", "--out", self.tmp, "--no-previews"])
        self.assertEqual(code, 2, out + err)
        self.assertIn("content file", err)
        self.assertEqual(json.loads(content.read_text(encoding="utf-8")), small_raw())

    def test_an_earlier_output_that_cannot_be_removed_is_a_command_error(self):
        (self.tmp / "build" / "small-fit.json").mkdir(parents=True)
        self.use_helper(CRASHING_HELPER)
        code, out, err = self.build()
        self.assertEqual(code, 2, out + err)
        self.assertIn("COMMAND ERROR", err)
        self.assertIn("small-fit.json", err)
        self.assertNotIn("Traceback", err)


class ExitCodes(unittest.TestCase):
    def test_an_unexpected_error_exits_5_with_its_message_and_traceback(self):
        with mock.patch.object(build_sheet, "run", side_effect=ZeroDivisionError("boom")):
            code, out, err = run_main(["c.json"])
        self.assertEqual(code, 5)
        self.assertIn("INTERNAL ERROR (a bug, please report it): ZeroDivisionError: boom", err)
        self.assertIn("Traceback", err)

    def test_an_error_inside_the_build_exits_5(self):
        with tempfile.TemporaryDirectory() as d:
            content = Path(d) / "small.json"
            content.write_text(json.dumps(small_raw(), ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(build_sheet, "compose", side_effect=RuntimeError("compose broke")):
                code, _, err = run_main([content, "--out", Path(d) / "build", "--no-previews"])
        self.assertEqual(code, 5, err)
        self.assertIn("RuntimeError: compose broke", err)

    def test_known_errors_keep_their_codes(self):
        cases = ((ContentError("bad block"), 2), (LayoutError("bad layout"), 2), (office.OfficeError("no soffice"), 3),
                 (MeasureError("bad pdf"), 3), (FigureError("bad svg"), 4))
        for exc, expected in cases:
            with self.subTest(exc=type(exc).__name__), mock.patch.object(build_sheet, "run", side_effect=exc):
                code, _, err = run_main(["c.json"])
            self.assertEqual(code, expected)
            self.assertNotIn("Traceback", err)
            self.assertIn(str(exc), err)

    def test_interrupts_are_not_swallowed(self):
        with mock.patch.object(build_sheet, "run", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            run_main(["c.json"])

    def test_unreadable_content_is_a_content_error(self):
        with tempfile.TemporaryDirectory() as d:
            missing = Path(d) / "missing.json"
            code, _, err = run_main([missing])
            self.assertEqual((code, "CONTENT ERROR" in err), (2, True), err)
            latin = Path(d) / "latin.json"
            latin.write_bytes('{"title": "café"}'.encode("latin-1"))
            code, _, err = run_main([latin])
            self.assertEqual((code, "CONTENT ERROR" in err), (2, True), err)

    def test_an_output_folder_that_cannot_be_made_is_a_command_error(self):
        with tempfile.TemporaryDirectory() as d:
            content = Path(d) / "small.json"
            content.write_text(json.dumps(small_raw()), encoding="utf-8")
            blocker = Path(d) / "taken"
            blocker.write_text("a file, not a folder", encoding="utf-8")
            code, _, err = run_main([content, "--out", blocker, "--no-previews"])
        self.assertEqual(code, 2, err)
        self.assertIn("COMMAND ERROR", err)


def free_cols(page, values):
    return {(page, c): v for c, v in enumerate(values)}


class Verdicts(unittest.TestCase):
    def test_a_column_that_ends_early_names_a_section_bar(self):
        free = free_cols(1, (10.0, 0.4, 0.2))
        line = verdict(Fit(1, (0,), {}, free, {}, {}, {}, 10.0, 73.3), 1, 3)[0]
        self.assertIn("column(s) [1] end early", line)
        self.assertIn("section bar, which stays with its first line", line)
        self.assertIn("add or cut about one line above it", line)
        self.assertTrue(line.startswith("Side 1: fits; "))

    def test_full_fits_and_over_keep_their_words(self):
        full = verdict(Fit(1, (0,), {}, free_cols(1, (0.3, 0.2, 0.9)), {}, {}, {}, 10.0, 73.3), 1, 3)[0]
        self.assertIn("FULL", full)
        room = verdict(Fit(1, (0,), {}, free_cols(1, (0.3, 0.2, 5.0)), {}, {}, {}, 10.0, 73.3), 1, 3)[0]
        self.assertIn("fits; 5 free lines at the end", room)
        over = verdict(Fit(2, (0, 0), {}, {**free_cols(1, (0, 0, 0)), **free_cols(2, (60, 73, 73))}, {},
                           {0: 13.0}, {}, 10.0, 73.3), 1, 3)[0]
        self.assertIn("OVER by about 13 lines", over)


class SourcesReport(unittest.TestCase):
    def test_number_cells_are_listed_as_written(self):
        self.assertEqual(build_sheet._claim({"type": "table", "rows": [["n", "df"], [30, 0.05]]}),
                         "table: n / df (2 rows)")
        self.assertEqual(build_sheet._claim({"type": "table", "rows": [[30, 0.05]]}), "table: 30 / 0.05 (1 rows)")
        self.assertEqual(build_sheet._claim({"type": "rows", "rows": [30, "x"]}), "30 (+1 more rows)")

    def test_marks_and_invisible_glue_are_left_out(self):
        self.assertEqual(build_sheet._plain("**K**\u00a0=\u00a0x|\u2060y"), "K = x\\|y")


def hidden_characters(text):
    """Characters that do not show: format and unassigned ones, spaces other than U+0020, and
    controls other than a tab."""
    out = []
    for num, line in enumerate(text.split("\n"), 1):
        for ch in line:
            kind = unicodedata.category(ch)
            if kind in ("Cf", "Cn", "Co", "Zl", "Zp") or (kind == "Zs" and ch != " ") or (kind == "Cc" and ch != "\t"):
                out.append(f"line {num}: U+{ord(ch):04X}")
    return out


class SourceText(unittest.TestCase):
    def test_the_build_command_writes_invisible_characters_as_escapes(self):
        scripts = SKILL / "scripts"
        for path in (scripts / "build_sheet.py", scripts / "sheet" / "fit.py", scripts / "sheet" / "office.py",
                     Path(__file__)):
            with self.subTest(file=path.name):
                self.assertEqual(hidden_characters(path.read_text(encoding="utf-8")), [])


if __name__ == "__main__":
    unittest.main()
