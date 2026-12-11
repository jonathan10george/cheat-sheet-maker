"""The sheet builder: content checks, layout, fonts, .docx structure, metrics, warnings,
verdicts and (when LibreOffice is installed) full builds, including ones whose section bars
and side labels the PDF reads back differently. Run from skill/tests:
python3 -I -m unittest discover -s . -p 'test_*.py' -v"""
import copy
import io
import json
import shutil
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from xml.etree import ElementTree

SKILL = Path(__file__).resolve().parents[1] / "exam-reference-sheet"
sys.path.insert(0, str(SKILL / "scripts"))

import build_sheet  # noqa: E402
from sheet import checks, fonts, metrics, office  # noqa: E402
from sheet.compose import compose  # noqa: E402
from sheet.content import ContentError, parse_sheet, sections  # noqa: E402
from sheet.docx_package import write_docx  # noqa: E402
from sheet.fit import Fit, verdict  # noqa: E402
from sheet.layout import LayoutError, make_layout  # noqa: E402

SAMPLE = SKILL / "assets" / "examples" / "sample-course.json"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def raw_sheet(**over):
    raw = {"format": "exam-reference-sheet/1", "title": "TEST 101 FINAL",
           "rules": {"paper": "letter", "sides_allowed": 2},
           "units": [{"id": "u1", "name": "Unit 1"}, {"id": "u2", "name": "Unit 2", "color": "blue"}],
           "sides": [{"subtitle": "first", "blocks": [
                         {"type": "section", "title": "Alpha", "unit": "u1"},
                         {"type": "item", "label": "Fact", "text": "a **bold** word", "source": "L1"}]},
                     {"subtitle": "second", "blocks": [
                         {"type": "section", "title": "Beta", "unit": "u2"},
                         {"type": "table", "rows": [["a", "b"], ["c", "d"]], "widths": [0.4, 0.6], "source": "L2"}]}]}
    raw.update(over)
    return raw


def parse(raw, base="."):
    return parse_sheet(raw, Path(base))


class ContentChecks(unittest.TestCase):
    def test_valid_sheet_numbers_sections_across_sides(self):
        sheet = parse(raw_sheet())
        self.assertEqual([(s["num"], s["title"], s["side"]) for s in sections(sheet)], [(1, "Alpha", 0), (2, "Beta", 1)])
        self.assertEqual([s.label for s in sheet.sides], ["SIDE 1", "SIDE 2"])
        self.assertEqual(sheet.warnings, ())

    def assertContentError(self, raw, fragment):
        with self.assertRaises(ContentError) as ctx:
            parse(raw)
        self.assertIn(fragment, str(ctx.exception))

    def test_errors_name_the_place(self):
        bad_unit = raw_sheet()
        bad_unit["sides"][1]["blocks"][0]["unit"] = "u9"
        self.assertContentError(bad_unit, "sides[1].blocks[0].unit")
        widths = raw_sheet()
        widths["sides"][1]["blocks"][1]["widths"] = [0.4, 0.5]
        self.assertContentError(widths, "add up to 1")
        ragged = raw_sheet()
        ragged["sides"][1]["blocks"][1]["rows"] = [["a", "b"], ["c"]]
        self.assertContentError(ragged, "every row needs 2 cells")
        no_section = raw_sheet()
        no_section["sides"][0]["blocks"].reverse()
        self.assertContentError(no_section, "start each side with a section")
        self.assertContentError(raw_sheet(title=None) | {"title": 5}, "expected str")
        self.assertContentError({k: v for k, v in raw_sheet().items() if k != "title"}, "missing 'title'")

    def test_rule_errors(self):
        self.assertContentError(raw_sheet(rules={"sides_allowed": 1}), "allows 1")
        self.assertContentError(raw_sheet(rules={"sides_allowed": "two"}), "sides_allowed")
        self.assertContentError(raw_sheet(rules={"min_font_pt": "9"}), "min_font_pt")
        self.assertContentError(raw_sheet(layout=["body_pt", 9]), "layout")
        dup = raw_sheet()
        dup["sides"][1]["label"] = "SIDE 1"
        self.assertContentError(dup, "used twice")
        fig = raw_sheet()
        fig["sides"][0]["blocks"].append({"type": "figure", "src": "missing.svg"})
        self.assertContentError(fig, "file not found")
        typo = raw_sheet()
        typo["sides"][0]["blocks"].append({"type": "itme", "label": "x"})
        self.assertContentError(typo, "unknown type 'itme'")

    def test_style_warnings(self):
        raw = raw_sheet(rules={"sides_allowed": 3})
        raw["sides"][0]["blocks"] += [
            {"type": "item", "label": "Dash", "text": "one — two", "source": "L1"},
            {"type": "item", "label": "Emoji", "text": "good 🎉", "source": "L1"},
            {"type": "item", "label": "Marks", "text": "**unclosed", "source": "L1"},
            {"type": "item", "label": "No source", "text": "plain"}]
        joined = "\n".join(parse(raw).warnings)
        for fragment in ("em or en dash", "emoji", "unpaired", "no 'source'", "allows 3 sides"):
            self.assertIn(fragment, joined)


class Layouts(unittest.TestCase):
    def test_letter_geometry(self):
        lay = make_layout("letter")
        self.assertEqual((lay.colw, lay.top, lay.preset.columns), (3744, 896, 3))
        self.assertAlmostEqual(lay.lines_per_column, 73.28, places=1)

    def test_handwriting_is_bigger_and_wider(self):
        lay = make_layout("letter", "handwriting")
        self.assertEqual((lay.preset.columns, lay.body_pt), (2, 12))
        self.assertEqual(make_layout("index-3x5", "handwriting").preset.columns, 1)

    def test_min_font_raises_type_line_and_banner(self):
        lay = make_layout("letter", min_font_pt=11)
        self.assertEqual(lay.body_pt, 11)
        self.assertGreaterEqual(lay.line_pt, 11.5)
        self.assertGreaterEqual(lay.preset.row2, 22 * 10 + 90)
        self.assertGreaterEqual(lay.preset.row1, 25 * 10 + 62)
        self.assertEqual(make_layout("letter", min_font_pt=8).body_pt, 9.5)

    def test_bad_overrides(self):
        for kwargs in ({"paper": "legal"}, {"mode": "cursive"}, {"overrides": {"body_pt": 30}},
                       {"overrides": {"columns": 5}}, {"overrides": {"line_pt": 6}}, {"min_font_pt": 40}):
            with self.subTest(kwargs=kwargs), self.assertRaises(LayoutError):
                make_layout(**kwargs)


class Fonts(unittest.TestCase):
    def test_obfuscation_round_trip(self):
        data = bytes(range(64)) * 3
        key = fonts.font_key("Regular")
        self.assertRegex(key, r"^\{[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}\}$")
        hidden = fonts.obfuscate(data, key)
        self.assertNotEqual(hidden[:32], data[:32])
        self.assertEqual(hidden[32:], data[32:])
        self.assertEqual(fonts.obfuscate(hidden, key), data)

    def test_bundled_fonts_and_licenses(self):
        files = fonts.font_files()
        self.assertTrue(all(Path(p).is_file() for p in files.values()))
        font_dir = SKILL / "assets" / "fonts"
        for name in ("OFL-EBGaramond.txt", "OFL-LiberationSans.txt", "LiberationSans-Regular.ttf"):
            self.assertTrue((font_dir / name).is_file(), name)


class Docx(unittest.TestCase):
    def build(self, embed=True):
        sheet = parse(raw_sheet())
        layout = make_layout()
        index = [[[] for _ in range(3)] for _ in sheet.sides]
        body, headers = compose(sheet, layout, {}, index)
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        return write_docx(body, sheet, headers, tmp / "t.docx", embed_fonts=embed)

    def test_every_part_is_well_formed_xml(self):
        with zipfile.ZipFile(self.build()) as z:
            for name in z.namelist():
                if name.endswith((".xml", ".rels")):
                    ElementTree.fromstring(z.read(name))
            doc = ElementTree.fromstring(z.read("word/document.xml"))
            self.assertEqual(len(doc.findall(f".//{W}sectPr")), 2)  # one section per side
            self.assertEqual(sorted(n for n in z.namelist() if n.startswith("word/header")),
                             ["word/header1.xml", "word/header2.xml"])
            self.assertIn("obfuscatedFont", z.read("[Content_Types].xml").decode())

    def test_embedded_fonts_decode_to_truetype(self):
        with zipfile.ZipFile(self.build()) as z:
            table = ElementTree.fromstring(z.read("word/fontTable.xml"))
            rels = ElementTree.fromstring(z.read("word/_rels/fontTable.xml.rels"))
            targets = {r.get("Id"): r.get("Target") for r in rels}
            embeds = [e for e in table.iter() if e.tag.startswith(f"{W}embed")]
            self.assertEqual(len(embeds), 4)
            for e in embeds:
                data = z.read("word/" + targets[e.get(f"{R}id")])
                self.assertEqual(fonts.obfuscate(data, e.get(f"{W}fontKey"))[:4], b"\x00\x01\x00\x00")

    def test_without_embedding(self):
        with zipfile.ZipFile(self.build(embed=False)) as z:
            self.assertFalse(any(n.endswith(".odttf") for n in z.namelist()))


class Metrics(unittest.TestCase):
    def test_widths_add_up_and_nbsp_matches_space(self):
        self.assertAlmostEqual(metrics.width_pt("ab", 10), metrics.width_pt("a", 10) + metrics.width_pt("b", 10))
        self.assertEqual(metrics.width_pt("\u00a0", 9), metrics.width_pt(" ", 9))
        self.assertNotEqual(metrics.width_pt("Wide", 10, True), metrics.width_pt("Wide", 10))

    def test_matches_fonttools(self):
        try:
            from fontTools.ttLib import TTFont
        except ImportError:
            self.skipTest("fontTools not installed")
        path = fonts.font_files()["Regular"]
        tt = TTFont(str(path), lazy=True)
        cmap, hmtx, upm = tt.getBestCmap(), tt["hmtx"], tt["head"].unitsPerEm
        text = "Exam reference sheet: e^(b0 + b1x) → 32 ATP"
        expected = sum(hmtx[cmap[ord(c)]][0] for c in text) / upm * 10
        self.assertAlmostEqual(metrics.width_pt(text, 10), expected, places=6)


class Warnings(unittest.TestCase):
    def test_wrap_warning_for_unbreakable_text(self):
        raw = raw_sheet()
        raw["sides"][0]["blocks"].append({"type": "item", "label": "Long", "source": "L1",
                                          "text": "x\u00a0" * 60 + "y"})
        raw["sides"][1]["blocks"].append({"type": "table", "rows": [["h", "i"], ["supercalifragilistic", "ok"]],
                                          "widths": [0.1, 0.9], "source": "L2"})
        found = checks.wrap_warnings(parse(raw), make_layout())
        self.assertTrue(any("wider than the column" in w for w in found))
        self.assertTrue(any("table cell (row 2, column 1)" in w for w in found))
        self.assertEqual(checks.wrap_warnings(parse(raw_sheet()), make_layout()), [])

    def test_an_indent_typed_at_the_start_of_a_line_counts_toward_the_word_after_it(self):
        # The indent prints as no-break spaces, glued to the word: 23 m fit the line, six blanks more do not.
        word, cell = "m" * 23, "m" * 12
        cases = (({"type": "text", "text": word}, 0), ({"type": "text", "text": "\t" * 6 + word}, 1),
                 ({"type": "box", "text": "x\n" + " " * 6 + word}, 1),
                 ({"type": "item", "label": "", "text": " " * 6 + word}, 1),
                 ({"type": "item", "label": "Fact", "text": " " * 6 + word}, 0),  # after the label, not a line start
                 ({"type": "table", "rows": [["a", cell]], "widths": [0.5, 0.5]}, 0),
                 ({"type": "table", "rows": [["a", " " * 6 + cell]], "widths": [0.5, 0.5]}, 1))
        for block, warned in cases:
            with self.subTest(block=block):
                raw = raw_sheet()
                raw["sides"][0]["blocks"].append(dict(block, source="L1"))
                self.assertEqual(len(checks.wrap_warnings(parse(raw), make_layout())), warned)

    def test_figure_label_floor(self):
        with tempfile.TemporaryDirectory() as d:
            svg = Path(d) / "f.svg"
            svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 187.2 50">'
                           '<text x="2" y="10" font-size="7">ok</text><text x="2" y="20" font-size="4">tiny</text></svg>')
            raw = raw_sheet()
            raw["sides"][0]["blocks"].append({"type": "figure", "src": "f.svg", "source": "L1"})
            found = checks.figure_font_warnings(parse(raw, d), make_layout())
            self.assertEqual(len(found), 1)
            self.assertIn("4.0 pt", found[0])
            svg.write_text(svg.read_text().replace('font-size="4"', 'font-size="6"'))
            self.assertEqual(checks.figure_font_warnings(parse(raw, d), make_layout()), [])
            raw["rules"]["min_font_pt"] = 9
            self.assertIn("under the 9 pt floor", checks.figure_font_warnings(parse(raw, d), make_layout())[0])


def fit(pages, page_side, free, overflow=None):
    return Fit(pages, tuple(page_side), {}, free, {}, overflow or {}, {}, 10.0, 73.3)


class Verdicts(unittest.TestCase):
    def test_fits_full_gap_and_over(self):
        free = {(1, 0): 0.3, (1, 1): 0.2, (1, 2): 5.0, (2, 0): 0.5, (2, 1): 0.9, (2, 2): 1.0}
        v = verdict(fit(2, [0, 1], free), 2, 3)
        self.assertIn("5 free lines at the end", v[0])
        self.assertIn("FULL", v[1])
        gap = dict(free) | {(1, 0): 10.0}
        self.assertIn("column(s) [1] end early", verdict(fit(2, [0, 1], gap), 2, 3)[0])
        over = verdict(fit(3, [0, 0, 1], free | {(3, 0): 0, (3, 1): 0, (3, 2): 0}, {0: 18.0}), 2, 3)
        self.assertIn("OVER by about 18 lines", over[0])
        self.assertFalse(build_sheet.fits(parse(raw_sheet()), fit(3, [0, 0, 1], free)))
        self.assertTrue(build_sheet.fits(parse(raw_sheet()), fit(2, [0, 1], free)))


class SourcesReport(unittest.TestCase):
    def test_marks_removed_and_pipes_escaped(self):
        self.assertEqual(build_sheet._plain("P(Z = 1 |\u2060 X) is **key**"), "P(Z = 1 \\| X) is key")
        block = {"type": "table", "rows": [["a", "b"], ["c", "d"]]}
        self.assertEqual(build_sheet._claim(block), "table: a / b (2 rows)")


def pdf_reader_installed() -> bool:
    import importlib.util
    return any(importlib.util.find_spec(m) for m in ("pypdf", "pdfplumber", "fitz"))


@unittest.skipUnless(office.find_soffice() and pdf_reader_installed(), "needs LibreOffice and a PDF reader")
class FullBuild(unittest.TestCase):
    def run_build(self, content, out):
        buf, err = io.StringIO(), io.StringIO()
        with redirect_stdout(buf), redirect_stderr(err):
            code = build_sheet.main([str(content), "--out", str(out), "--no-previews"])
        return code, buf.getvalue() + err.getvalue()

    def test_sample_course_builds_and_fits(self):
        with tempfile.TemporaryDirectory() as d:
            code, text = self.run_build(SKILL / "assets" / "examples" / "sample-course.json", d)
            self.assertEqual(code, 0, text)
            fit_json = json.loads((Path(d) / "sample-course-fit.json").read_text())
            self.assertEqual((fit_json["pages"], fit_json["page_side"]), (2, [1, 2]))
            self.assertEqual({k: v["page"] for k, v in fit_json["sections"].items()},
                             {"1": 1, "2": 1, "3": 1, "4": 2, "5": 2})
            self.assertIn("(0 untagged)", text)

    def test_overfull_side_exits_1(self):
        with tempfile.TemporaryDirectory() as d:
            raw = json.loads((SKILL / "assets" / "examples" / "sample-course.json").read_text())
            raw["rules"]["paper"] = "index-3x5"
            filler = {"type": "item", "label": "Filler", "text": "words to fill the card " * 12, "source": "test"}
            raw["sides"][0]["blocks"] += [filler] * 5
            shutil.copytree(SKILL / "assets" / "examples" / "figures", Path(d) / "figures")
            (Path(d) / "over.json").write_text(json.dumps(raw))
            code, text = self.run_build(Path(d) / "over.json", Path(d) / "build")
            self.assertEqual(code, 1, text)
            self.assertIn("OVER by about", text)


def build_raw(raw):
    """Build a content dict for real: (exit code, printed report, fit.json)."""
    with tempfile.TemporaryDirectory() as d:
        content = Path(d) / "sheet.json"
        content.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = build_sheet.main([str(content), "--out", str(Path(d) / "build"), "--no-previews"])
        out, err = out.getvalue(), err.getvalue()
        fit_file = Path(d) / "build" / "sheet-fit.json"
        fit_json = json.loads(fit_file.read_text(encoding="utf-8")) if fit_file.is_file() else {}
    return code, out + err, fit_json


def filler(n):
    return [{"type": "item", "label": f"Rule {i}", "text": f"short line number {i} here", "source": f"L{i}"}
            for i in range(n)]


@unittest.skipUnless(office.find_soffice() and pdf_reader_installed(), "needs LibreOffice and a PDF reader")
class FullBuildSections(unittest.TestCase):
    """A real build whose section titles print in smart caps or partly from a fallback font."""

    COLUMNS = (("McNemar’s test", "HbA1c levels"), ("细胞生物学", "Maps on ℝ and ℕ"),
               ("Isı ve sıcaklık", "Expectation 𝔼X rules"))

    def test_every_section_is_found_in_its_column(self):
        blocks = []
        for col, titles in enumerate(self.COLUMNS):
            blocks += [{"type": "colbreak"}] if col else []
            for title in titles:
                blocks += [{"type": "section", "title": title, "short": f"T{col}", "unit": "u1"}] + filler(3)
        raw = {"format": "exam-reference-sheet/1", "title": "BIO 101 FINAL",
               "rules": {"paper": "letter", "sides_allowed": 1}, "units": [{"id": "u1", "name": "Unit"}],
               "sides": [{"label": "SIDE 1", "subtitle": "cells", "blocks": blocks}]}
        code, text, fit_json = build_raw(raw)
        self.assertEqual(code, 0, text)
        self.assertNotIn("not found", text)
        cols = (1, 1, 2, 2, 3, 3)
        self.assertEqual(fit_json["sections"], {str(n): {"page": 1, "col": c} for n, c in enumerate(cols, 1)}, text)


@unittest.skipUnless(office.find_soffice() and pdf_reader_installed(), "needs LibreOffice and a PDF reader")
class FullBuildSides(unittest.TestCase):
    """Real builds whose side labels used to be misread."""

    @staticmethod
    def sample(labels, unit_names=None):
        raw = json.loads(SAMPLE.read_text(encoding="utf-8"))
        for side, label in zip(raw["sides"], labels):
            side["label"] = label
            side["blocks"] = [b for b in side["blocks"] if b["type"] != "figure"]
        for unit, name in zip(raw["units"], unit_names or ()):
            unit["name"] = name
        return raw

    def build(self, labels, unit_names=None):
        return build_raw(copy.deepcopy(self.sample(labels, unit_names)))

    def assertSidesFound(self, code, text, fit_json):
        self.assertEqual(code, 0, text)
        self.assertEqual(fit_json["page_side"], [1, 2], text)
        self.assertNotIn("MOVED OFF", text)
        self.assertNotIn("not found", text)

    def test_unit_names_that_repeat_the_side_labels(self):
        code, text, fit_json = self.build(["MIDTERM 1", "MIDTERM 2"], ["Midterm 1", "Midterm 2"])
        self.assertSidesFound(code, text, fit_json)
        heads = [text.index(h) for h in ("BUILT ", "PAPER ", "PAGES ", "SECTIONS", "VERDICT", "SOURCES ")]
        self.assertEqual(heads, sorted(heads), "the report keeps its order")

    def test_labels_in_a_script_the_font_lacks(self):
        self.assertSidesFound(*self.build(["第一面", "第二面"]))

    def test_a_card_whose_banners_read_back_alike_finds_the_side_that_spills(self):
        raw = self.sample(["第一面", "第二面"])
        raw["rules"]["paper"] = "index-3x5"
        for side in raw["sides"]:
            side["subtitle"] = "同"
        raw["sides"][1]["blocks"] += filler(50)
        code, text, fit_json = build_raw(raw)
        self.assertEqual(code, 1, text)
        self.assertEqual(fit_json["page_side"], [1, 2, 2], text)
        self.assertIn("Side 2: OVER", text)
        self.assertNotIn("Side 1: OVER", text)
        self.assertNotIn("MOVED OFF", text)

    @staticmethod
    def spilling_sheet(last: list, review: str = "复习") -> dict:
        """Side 1 spills onto a second page that ends with the blocks `last`; side 2 opens on page 3 with
        bar 4, `review`. When that title is all CJK, its bar is matched by its number."""
        def items(label, text, n=24):
            return [{"type": "item", "label": f"{label}{i}", "text": text, "source": "notes"} for i in range(n)]

        side1 = []
        for title, short, label, text in (("声调", "Tones", "T", "tone pair drill and contour"),
                                          ("汉字", "Chars", "C", "radical and stroke order"),
                                          ("语法", "Grammar", "G", "measure word pattern")):
            side1 += [{"type": "section", "title": title, "short": short, "unit": "u1"}] + items(label, text)
        side2 = [{"type": "section", "title": review, "short": "Review", "unit": "u1"}]
        side2 += items("R", "review drill", 6)
        return {"format": "exam-reference-sheet/1", "title": "CHINESE 101 FINAL",
                "rules": {"paper": "index-4x6", "mode": "typed", "sides_allowed": 2},
                "units": [{"id": "u1", "name": "Course"}],
                "sides": [{"label": "第一面", "subtitle": "first half", "blocks": side1 + last},
                          {"label": "第二面", "subtitle": "second half", "blocks": side2}]}

    def assertSideOneSpills(self, raw):
        code, text, fit_json = build_raw(raw)
        self.assertEqual(code, 1, text)
        self.assertEqual(fit_json["page_side"], [1, 1, 2], text)
        self.assertEqual(fit_json["sections"]["4"]["page"], 3, text)
        self.assertIn("Side 1: OVER", text)
        self.assertNotIn("MOVED OFF", text)

    def test_a_spilled_item_that_opens_with_the_next_bar_number_is_not_that_bar(self):
        # Taking the item "4声" on side 1's spill page for bar 4 called side 1 FULL.
        last = [{"type": "item", "label": "4声", "text": "全降调，从高降到低", "source": "notes"}]
        self.assertSideOneSpills(self.spilling_sheet(last))

    def test_spilled_lines_that_open_with_a_typed_blank_and_the_next_bar_number_are_not_that_bar(self):
        # A blank or tab typed at the start of a line printed like the bar's number chip, " 4 ". With an
        # all-CJK title the bar is matched by its number; with "Cases", by its number and title.
        for review, words in (("复习", "去声，全降调"), ("Cases", "cases, all falling")):
            with self.subTest(review=review):
                last = [{"type": "text", "text": f"四声：\n 4 {words}", "source": "notes"},
                        {"type": "item", "label": "", "text": f"\t4 {words}", "source": "notes"},
                        {"type": "rows", "rows": [f" 4 {words}"], "source": "notes"}]
                self.assertSideOneSpills(self.spilling_sheet(last, review))


FIXTURES = Path(__file__).resolve().parent / "fixtures"
ENGINE_FIGURES = Path(__file__).resolve().parents[2] / "engine" / "fig"


@unittest.skipUnless(office.find_soffice() and pdf_reader_installed() and ENGINE_FIGURES.is_dir(),
                     "needs LibreOffice, a PDF reader and the engine's figures")
class RealSheets(unittest.TestCase):
    """The two sheets this skill came from still fit, with every section on its own side."""

    def check(self, name, n_sections):
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with redirect_stdout(buf), redirect_stderr(buf):
                code = build_sheet.main([str(FIXTURES / name), "--out", d, "--no-previews"])
            self.assertEqual(code, 0, buf.getvalue())
            fit_json = json.loads((Path(d) / name.replace(".json", "-fit.json")).read_text())
            secs = sections(build_sheet.load_sheet(FIXTURES / name))
            self.assertEqual(len(secs), n_sections)
            for s in secs:
                self.assertEqual(fit_json["sections"][str(s["num"])]["page"], s["side"] + 1, s["title"])

    def test_bio_final(self):
        self.check("bio-final.json", 18)

    def test_stats_final(self):
        self.check("stats-final.json", 12)


if __name__ == "__main__":
    unittest.main()
