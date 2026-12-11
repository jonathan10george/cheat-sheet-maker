"""Rendering: the figure cache, SVG sizes, the cairosvg child process, section bar titles,
XML escaping, table properties and column breaks. Run from skill/tests:
python3 -I -m unittest discover -s . -p 'test_*.py' -v"""
import importlib.util
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree

SKILL = Path(__file__).resolve().parents[1] / "exam-reference-sheet"
sys.path.insert(0, str(SKILL / "scripts"))

from sheet import docx_body, figures, office  # noqa: E402
from sheet.compose import compose  # noqa: E402
from sheet.content import parse_sheet  # noqa: E402
from sheet.docx_package import write_docx  # noqa: E402
from sheet.layout import make_layout  # noqa: E402

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
DC = "{http://purl.org/dc/elements/1.1/}"
LAYOUT = make_layout()
SVG_OPEN = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 187 104">'
RED = SVG_OPEN + '<rect width="187" height="104" fill="#cc0000"/></svg>'
BLUE = SVG_OPEN + '<rect width="187" height="104" fill="#0000cc"/></svg>'
DOCTYPE = ('<?xml version="1.0"?><!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" '
           '"http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">')
# CT_TblPr in ECMA-376: the order its children must appear in.
TBL_PR_ORDER = ("tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize", "tblStyleColBandSize",
                "tblW", "jc", "tblCellSpacing", "tblInd", "tblBorders", "shd", "tblLayout", "tblCellMar",
                "tblLook", "tblCaption", "tblDescription")


def raw_sheet(side1: list, side2=None, **top) -> dict:
    """A small content file; each side opens with its own section."""
    sides = [{"blocks": [{"type": "section", "title": "Alpha", "unit": "u1"}] + side1}]
    if side2 is not None:
        sides.append({"blocks": [{"type": "section", "title": "Beta", "unit": "u1"}] + side2})
    raw = {"title": "TEST 101 FINAL", "units": [{"id": "u1", "name": "Unit 1"}], "sides": sides}
    raw.update(top)
    return raw


def figure(src: str, **more) -> dict:
    return dict({"type": "figure", "src": src, "alt": "a drawing", "source": "L1"}, **more)


def item(label: str, text: str = "some words") -> dict:
    return {"type": "item", "label": label, "text": text, "source": "L1"}


def text_block(kind: str, text: str) -> dict:
    return {"type": kind, "text": text, "source": "L1"}


def png_bytes(width: int, height: int, note: bytes = b"") -> bytes:
    """A PNG signature and header (all png_size reads), then a note naming the drawing."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    crc = struct.pack(">I", zlib.crc32(b"IHDR" + ihdr) & 0xFFFFFFFF)
    return figures.PNG_MAGIC + struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr + crc + note


def png_width(data: bytes) -> int:
    return int.from_bytes(data[16:20], "big")


class FakeRenderer:
    """Stands in for Chrome or cairosvg: the PNG it writes carries the SVG's bytes. One that fails still
    leaves a file with a valid PNG header, as an interrupted or timed-out render can."""

    def __init__(self, works: bool = True):
        self.works = works
        self.calls = 0

    def __call__(self, svg, png, width, height):
        self.calls += 1
        Path(png).write_bytes(png_bytes(width, height, Path(svg).read_bytes() if self.works else b"half a pict"))
        return self.works


def build_docx(sheet, figs: dict, folder: Path) -> Path:
    index = [[[] for _ in range(LAYOUT.preset.columns)] for _ in sheet.sides]
    body, headers = compose(sheet, LAYOUT, figs, index)
    return write_docx(body, sheet, headers, folder / "t.docx", embed_fonts=False)


def document(docx: Path):
    with zipfile.ZipFile(docx) as z:
        return ElementTree.fromstring(z.read("word/document.xml"))


def media(docx: Path) -> list:
    """The pictures in the order they print."""
    with zipfile.ZipFile(docx) as z:
        names = [n for n in z.namelist() if n.startswith("word/media/")]
        return [z.read(n) for n in sorted(names, key=lambda n: int(re.sub(r"\D", "", n)))]


def texts(root) -> str:
    return "".join(t.text or "" for t in root.iter(f"{W}t"))


class TempDirCase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="test-render-"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def write(self, rel: str, data) -> Path:
        path = self.dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            path.write_bytes(data)
        else:
            path.write_text(data, encoding="utf-8")
        return path


class FigureCache(TempDirCase):
    def setUp(self):
        super().setUp()
        self.fake = FakeRenderer()
        patcher = mock.patch.object(figures, "renderers", return_value=(("fake", self.fake),))
        patcher.start()
        self.addCleanup(patcher.stop)

    def prepare(self, raw: dict) -> tuple:
        sheet = parse_sheet(raw, self.dir)
        figs, notes, made = figures.prepare(sheet, LAYOUT, self.dir / "build" / "figures")
        return sheet, figs, notes, made

    def test_same_file_name_in_two_folders_prints_each_drawing(self):
        self.write("figures/shift.svg", RED)
        self.write("figures/unit2/shift.svg", BLUE)
        sheet, figs, _, made = self.prepare(raw_sheet([figure("figures/shift.svg")],
                                                      [figure("figures/unit2/shift.svg")]))
        pictures = media(build_docx(sheet, figs, self.dir))
        self.assertIn(b"#cc0000", pictures[0])
        self.assertIn(b"#0000cc", pictures[1])
        self.assertEqual(sorted(made), ["figures/shift.svg", "figures/unit2/shift.svg"])

    def test_replaced_drawing_is_drawn_again_even_with_an_older_date(self):
        svg = self.write("figures/shift.svg", RED)
        raw = raw_sheet([figure("figures/shift.svg")])
        self.prepare(raw)
        svg.write_text(BLUE, encoding="utf-8")
        os.utime(svg, (1_000_000_000, 1_000_000_000))  # an old date, as cp -p or unzip leave
        sheet, figs, _, made = self.prepare(raw)
        self.assertEqual(made, {"figures/shift.svg": "fake"})
        self.assertIn(b"#0000cc", media(build_docx(sheet, figs, self.dir))[0])

    def test_unchanged_drawing_comes_from_the_cache(self):
        self.write("figures/shift.svg", RED)
        raw = raw_sheet([figure("figures/shift.svg")])
        self.prepare(raw)
        _, _, _, made = self.prepare(raw)
        self.assertEqual(made, {"figures/shift.svg": "cached"})
        self.assertEqual(self.fake.calls, 1)

    def test_damaged_cached_picture_is_drawn_again(self):
        self.write("figures/shift.svg", RED)
        raw = raw_sheet([figure("figures/shift.svg")])
        self.prepare(raw)
        for png in (self.dir / "build" / "figures").glob("*.png"):
            png.write_bytes(b"not a picture")
        _, _, _, made = self.prepare(raw)
        self.assertEqual(made, {"figures/shift.svg": "fake"})

    def test_failed_drawing_leaves_nothing_that_counts_as_cached(self):
        self.write("figures/shift.svg", RED)
        raw = raw_sheet([figure("figures/shift.svg")])
        self.fake.works = False
        with self.assertRaises(figures.FigureError):
            self.prepare(raw)
        self.fake.works = True
        _, _, _, made = self.prepare(raw)
        self.assertEqual(made, {"figures/shift.svg": "fake"})

    def test_one_drawing_at_two_widths_prints_at_both(self):
        self.write("figures/shift.svg", RED)
        sheet, figs, _, _ = self.prepare(raw_sheet([figure("figures/shift.svg")],
                                                   [figure("figures/shift.svg", width=0.5)]))
        docx = build_docx(sheet, figs, self.dir)
        extents = [int(e.get("cx")) for e in document(docx).iter(f"{WP}extent")]
        self.assertEqual(len(extents), 2)
        self.assertAlmostEqual(extents[1] / extents[0], 0.5, places=2)
        widths = [png_width(p) for p in media(docx)]
        self.assertAlmostEqual(widths[1] / widths[0], 0.5, places=2)

    def test_one_png_at_two_widths_prints_at_both(self):
        self.write("figures/plot.png", png_bytes(600, 300))
        sheet, figs, _, made = self.prepare(raw_sheet([figure("figures/plot.png", width=0.4)],
                                                      [figure("figures/plot.png")]))
        extents = [int(e.get("cx")) for e in document(build_docx(sheet, figs, self.dir)).iter(f"{WP}extent")]
        self.assertAlmostEqual(extents[0] / extents[1], 0.4, places=2)
        self.assertEqual(made, {"figures/plot.png": "png"})

    def test_malformed_drawing_is_a_figure_error_not_a_broken_picture(self):
        # Chrome screenshots a broken-image icon for these and reports success.
        drawings = [SVG_OPEN + body + "</svg>" for body in ("<text>&nbsp;</text>", '<use xlink:href="#a"/>',
                                                            "<g><rect/></svg>")]
        drawings.append(DOCTYPE + SVG_OPEN + "<text>Price&nbsp;P</text></svg>")
        drawings.append(DOCTYPE + SVG_OPEN + "<desc><![CDATA[<p>a</p>]]></desc><text>Price&nbsp;P</text></svg>")
        drawings.append(DOCTYPE + SVG_OPEN + '<rect fill="&bg;" width="9" height="9"/></svg>')
        for drawing in drawings:
            with self.subTest(drawing=drawing):
                self.write("figures/bad.svg", drawing)
                with self.assertRaises(figures.FigureError) as ctx:
                    self.prepare(raw_sheet([figure("figures/bad.svg")]))
                self.assertIn("not a readable SVG file", str(ctx.exception))
        self.assertIn("undefined entity &bg;", str(ctx.exception))
        self.assertEqual(self.fake.calls, 0)

    def test_an_undefined_entity_in_text_names_the_entity(self):
        self.write("figures/bad.svg", DOCTYPE + SVG_OPEN + "<text>Price&nbsp;P</text></svg>")
        with self.assertRaises(figures.FigureError) as ctx:
            self.prepare(raw_sheet([figure("figures/bad.svg")]))
        self.assertIn("undefined entity &nbsp;", str(ctx.exception))

    def test_a_doctype_with_known_entities_is_drawn(self):
        external_with_subset = DOCTYPE.replace('.dtd">', '.dtd" [<!ENTITY c "#fff">]>')
        self.assertNotEqual(external_with_subset, DOCTYPE)
        for drawing in (DOCTYPE + SVG_OPEN + "<text>&amp; &#160; &lt;</text></svg>",
                        '<!DOCTYPE svg [<!ENTITY nb "&#160;">]>' + SVG_OPEN + "<text>a&nb;b</text></svg>",
                        DOCTYPE + SVG_OPEN + '<rect fill="#fff" stroke="&quot;" width="9" height="9"/></svg>',
                        external_with_subset + SVG_OPEN + '<rect fill="&c;" width="9" height="9"/></svg>',
                        DOCTYPE + SVG_OPEN + "<!-- pasted &nbsp; from a web page --><text>ok</text></svg>",
                        # CDATA is text, even a line in it that opens like a tag, so its "&" is no entity
                        DOCTYPE + SVG_OPEN + "<desc><![CDATA[\n<p>Demand: price&nbsp;P</p>\n]]></desc></svg>",
                        DOCTYPE + SVG_OPEN + "<style><![CDATA[<b x='&bg;'>.a{fill:red}]]></style></svg>"):
            with self.subTest(drawing=drawing):
                self.write("figures/ok.svg", drawing)
                _, _, _, made = self.prepare(raw_sheet([figure("figures/ok.svg")]))
                self.assertEqual(made, {"figures/ok.svg": "fake"})

    def test_libreoffice_note_names_the_figure_as_written(self):
        self.write("figures/unit2/shift.svg", RED)
        with mock.patch.object(figures, "renderers", return_value=(("libreoffice", self.fake),)):
            _, _, notes, _ = self.prepare(raw_sheet([figure("figures/unit2/shift.svg")]))
        self.assertEqual(len(notes), 1)
        self.assertTrue(notes[0].startswith("figures/unit2/shift.svg: rendered by LibreOffice"), notes[0])


class SvgSize(TempDirCase):
    def size_of(self, text: str) -> tuple:
        return figures.svg_size(self.write("f.svg", text))

    def test_root_view_box_in_single_quotes_wins_over_a_marker(self):
        svg = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 187 104'><defs>"
               '<marker id="a" viewBox="0 0 10 10"><path d="M0,0 L10,5 L0,10 z"/></marker></defs></svg>')
        self.assertEqual(self.size_of(svg), (187.0, 104.0))

    def test_single_quoted_root_view_box_alone(self):
        self.assertEqual(self.size_of("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 187 104'/>"),
                         (187.0, 104.0))

    def test_view_box_with_commas_and_decimals(self):
        self.assertEqual(self.size_of('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0,0, 187.2,52.5"/>'),
                         (187.2, 52.5))

    def test_root_width_and_height_when_there_is_no_view_box(self):
        svg = ("<svg xmlns='http://www.w3.org/2000/svg' width='187px' height=\"104\">"
               '<marker viewBox="0 0 10 10"/><svg width="5" height="5"/></svg>')
        self.assertEqual(self.size_of(svg), (187.0, 104.0))

    def test_root_width_and_height_in_inches_are_css_pixels(self):
        self.assertEqual(self.size_of('<svg xmlns="http://www.w3.org/2000/svg" width="2in" height="1in"/>'),
                         (192.0, 96.0))

    def test_no_size_on_the_root_is_a_figure_error(self):
        for svg in ('<svg xmlns="http://www.w3.org/2000/svg"><marker viewBox="0 0 10 10"/></svg>',
                    '<svg xmlns="http://www.w3.org/2000/svg" width="100%" height="100%"/>',
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 0 0"/>'):
            with self.subTest(svg=svg):
                with self.assertRaises(figures.FigureError) as ctx:
                    self.size_of(svg)
                self.assertIn("give the <svg> a viewBox", str(ctx.exception))

    def test_unreadable_or_foreign_file_is_a_figure_error(self):
        for text in ("this is not XML", '<html viewBox="0 0 10 10"></html>'):
            with self.subTest(text=text), self.assertRaises(figures.FigureError):
                self.size_of(text)


class CairoChild(TempDirCase):
    def test_cairosvg_py_in_the_start_folder_is_not_imported(self):
        start = self.dir / "start"
        marker = self.dir / "planted-module-ran.txt"
        self.write("start/cairosvg.py", f"import pathlib\npathlib.Path({str(marker)!r}).write_text('ran')\n")
        svg = self.write("in/f.svg", RED)
        (self.dir / "out").mkdir()
        old = os.getcwd()
        os.chdir(start)
        self.addCleanup(os.chdir, old)
        figures._cairosvg(svg, self.dir / "out" / "f.png", 40, 22)
        self.assertFalse(marker.exists(), "the child imported cairosvg.py from the folder the build started in")

    def test_child_gets_absolute_paths_and_runs_in_the_png_folder(self):
        old = os.getcwd()
        os.chdir(self.dir)
        self.addCleanup(os.chdir, old)
        (self.dir / "out").mkdir()
        with mock.patch.object(figures.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            figures._cairosvg(Path("in/f.svg"), Path("out/f.png"), 40, 22)
        cmd, kwargs = run.call_args[0][0], run.call_args[1]
        self.assertEqual(cmd[:2], [sys.executable, "-c"])
        self.assertEqual(Path(cmd[3]), (self.dir / "in" / "f.svg").resolve())
        self.assertEqual(Path(cmd[4]), (self.dir / "out" / "f.png").resolve())
        self.assertEqual(Path(kwargs["cwd"]), (self.dir / "out").resolve())

    @unittest.skipUnless(importlib.util.find_spec("cairosvg"), "needs cairosvg")
    def test_cairosvg_draws_relative_paths_from_another_folder(self):
        self.write("in/f.svg", RED)
        (self.dir / "out").mkdir()
        old = os.getcwd()
        os.chdir(self.dir)
        self.addCleanup(os.chdir, old)
        self.assertTrue(figures._cairosvg(Path("in/f.svg"), Path("out/f.png"), 40, 22))
        self.assertEqual(figures.png_size(self.dir / "out" / "f.png"), (40, 22))


class SectionTitles(unittest.TestCase):
    def test_capitals_keep_the_case_of_notation(self):
        cases = {"mM vs μM, α and β": "mM VS μM, α AND β",
                 "Km, Vmax and pH": "KM, VMAX AND pH",
                 "mRNA, cDNA and DNase": "mRNA, cDNA AND DNase",
                 "pKa of a weak acid": "pKa OF A WEAK ACID",
                 "Dose in µg (micro sign)": "DOSE IN µg (MICRO SIGN)",
                 "Cloning": "CLONING",
                 "McNemar’s test": "McNemar’s TEST",
                 "McFadden’s R²": "McFadden’s R²",
                 "HbA1c levels": "HbA1c LEVELS",
                 "β-galactosidase assay": "β-GALACTOSIDASE ASSAY",
                 "Ka/Kb and NaCl": "KA/KB AND NaCl",
                 "IκB and NF-κB": "IκB AND NF-κB",
                 "Na2CO3 and H2O": "Na2CO3 AND H2O"}
        for title, printed in cases.items():
            with self.subTest(title=title):
                self.assertEqual(docx_body.display_title(title), printed)

    def test_ordinary_titles_print_as_before(self):
        for title in ("Read the question", "PCR + primers", "lac + trp operons", "9 levels: which step?",
                      "Stat doctor: what’s wrong?", "t-test and ANOVA", "H2O and CO2", "Straße"):
            with self.subTest(title=title):
                self.assertEqual(docx_body.display_title(title), title.upper())

    def test_an_apostrophe_joins_a_run_and_the_letters_before_it_decide(self):
        cases = {"DNA’s structure": "DNA’S STRUCTURE",
                 "DNA's role": "DNA'S ROLE",
                 "mRNA’s cap": "mRNA’s CAP",
                 "O’Brien’s rule": "O’BRIEN’S RULE",
                 "Bayes’ theorem": "BAYES’ THEOREM",
                 "5' cap and 3' tail": "5' CAP AND 3' TAIL",
                 "'pH' and 'Km'": "'pH' AND 'KM'",
                 "’70s data": "’70S DATA"}
        for title, printed in cases.items():
            with self.subTest(title=title):
                self.assertEqual(docx_body.display_title(title), printed)

    def test_caps_false_prints_the_title_as_written(self):
        self.assertEqual(docx_body.display_title("Km and pH, as written", caps=False), "Km and pH, as written")

    def test_section_bars_in_the_document(self):
        raw = raw_sheet([item("one")], [item("two")])
        raw["sides"][0]["blocks"][0]["title"] = "Km, Vmax and pH"
        raw["sides"][1]["blocks"][0].update(title="Beta testing, as typed", caps=False)
        with tempfile.TemporaryDirectory() as d:
            text = texts(document(build_docx(parse_sheet(raw, Path(d)), {}, Path(d))))
        self.assertIn(" KM, VMAX AND pH", text)
        self.assertIn(" Beta testing, as typed", text)


class XmlEscaping(TempDirCase):
    def test_quotes_in_alt_text_and_document_title_stay_well_formed(self):
        alt = 'Demand shifts from "D1" to \'D2\' & <back>'
        title = 'Econ "101" & <friends>'
        self.write("plot.png", png_bytes(600, 300))
        sheet = parse_sheet(raw_sheet([figure("plot.png", alt=alt)], doc_title=title), self.dir)
        figs, _, _ = figures.prepare(sheet, LAYOUT, self.dir / "cache")
        docx = build_docx(sheet, figs, self.dir)
        with zipfile.ZipFile(docx) as z:
            for name in z.namelist():
                if name.endswith((".xml", ".rels")):
                    ElementTree.fromstring(z.read(name))
            core = ElementTree.fromstring(z.read("docProps/core.xml"))
        self.assertEqual([d.get("descr") for d in document(docx).iter(f"{WP}docPr")], [alt])
        self.assertEqual(core.find(f"{DC}title").text, title)

    def test_attribute_escape_covers_both_quotes(self):
        self.assertEqual(docx_body.esc_attr('a "b" \'c\' & <d>'), "a &quot;b&quot; &apos;c&apos; &amp; &lt;d&gt;")


class TableProperties(unittest.TestCase):
    def test_table_properties_follow_the_schema_order(self):
        raw = raw_sheet([{"type": "table", "rows": [["a", "b"], ["c", "d"]], "source": "L1"},
                         {"type": "rows", "rows": ["one", "two"], "source": "L1"}])
        with tempfile.TemporaryDirectory() as d:
            docx = build_docx(parse_sheet(raw, Path(d)), {}, Path(d))
            with zipfile.ZipFile(docx) as z:
                parts = [ElementTree.fromstring(z.read(n)) for n in z.namelist()
                         if n == "word/document.xml" or n.startswith("word/header")]
        props = [p for part in parts for p in part.iter(f"{W}tblPr")]
        self.assertEqual(len(props), 3)  # the table, the rows block and the banner
        for p in props:
            tags = [child.tag.replace(W, "") for child in p]
            self.assertEqual(tags, sorted(tags, key=TBL_PR_ORDER.index))
        body_tables = [[c.tag.replace(W, "") for c in p] for p in parts[0].iter(f"{W}tblPr")]
        self.assertEqual(body_tables[0], ["tblW", "tblBorders", "tblLayout", "tblCellMar"])


class TableCells(unittest.TestCase):
    def test_number_cells_print_as_written(self):
        body = docx_body.Body(LAYOUT)
        body.table([["n", "alpha"], [30, 0.05]], [1872, 1872])
        xml = f'<w:body xmlns:w="{W[1:-1]}">{"".join(body.parts)}</w:body>'
        cells = [texts(tc) for tc in ElementTree.fromstring(xml).iter(f"{W}tc")]
        self.assertEqual(cells, ["n", "alpha", "30", "0.05"])


NBSP = "\u00a0"


def printed_lines(paragraph) -> list:
    """A paragraph's lines as typed into it: its text, with each line break (not a column break) starting
    a new line."""
    lines = [""]
    for el in paragraph.iter():
        if el.tag == f"{W}t":
            lines[-1] += el.text or ""
        elif el.tag == f"{W}br" and el.get(f"{W}type") is None:
            lines.append("")
    return lines


class LineStarts(unittest.TestCase):
    """A blank or tab typed at the start of a line prints as a no-break space, which reads back from the
    PDF as nothing, so only a section bar's number chip opens a line with a blank (fit.BAR_CHIP)."""

    HELD = {" 4 去声": NBSP + "4 去声", "\t4": NBSP + "4", "四声：\n 4 去声": "四声：\n" + NBSP + "4 去声",
            "a\n\t 4\n\n 5": f"a\n{NBSP * 2}4\n\n{NBSP}5", "** 4** bold": f"**{NBSP}4** bold",
            "!!\t4!! and ` 4`": f"!!{NBSP}4!! and ` 4`", "x 4 y\nz  5": "x 4 y\nz  5"}

    def test_blanks_that_start_a_line_become_no_break_spaces_one_for_one(self):
        for typed, held in self.HELD.items():
            with self.subTest(typed=typed):
                self.assertEqual(docx_body.hold_indent(typed), held)
                self.assertEqual(held.replace(NBSP, " "), typed.replace("\t", " "))  # each as wide as before
        self.assertEqual(docx_body.hold_indent(" 4\n 5", starts_line=False), " 4\n" + NBSP + "5")

    def test_blanks_at_either_end_of_a_chip_become_no_break_spaces(self):
        for inner, printed in ((" 4 ", NBSP * 2 + "4" + NBSP * 2), ("\t4", NBSP * 2 + "4" + NBSP),
                               ("a b", NBSP + "a b" + NBSP)):
            with self.subTest(inner=inner):
                self.assertEqual(docx_body.chip_text(inner), printed)

    def test_no_body_line_opens_with_a_blank(self):
        blocks = [text_block("text", "四声：\n 4 去声"), text_block("box", "\t4 boxed"),
                  text_block("text", "** 4** bold"), text_block("text", "[[ 4 ]] chip"),
                  item("", " 4 x"), item(" 4", "y"), item("Tones", "a\n 4 b"),
                  {"type": "rows", "rows": [" 4 row", "\t5 row"], "source": "L1"},
                  {"type": "table", "rows": [["n", " 4"], ["\t5", "a\n 6"]], "source": "L1"},
                  {"type": "section", "title": "Cells\n 4 more", "tag": "L1\n 5", "unit": "u1"}]
        with tempfile.TemporaryDirectory() as d:
            root = document(build_docx(parse_sheet(raw_sheet(blocks), Path(d)), {}, Path(d)))
        lines = [line for p in root.iter(f"{W}p") for line in printed_lines(p)]
        opened = [line.split()[0] for line in lines if line[:1] in " \t" and line.strip()]  # not the table spacer
        self.assertEqual(opened, ["1", "2"], lines)  # the two section bars' number chips
        self.assertIn(f"{NBSP}4 去声", lines)
        self.assertIn(f"{NBSP * 2}4{NBSP * 2} chip", lines)


class ColumnBreaks(unittest.TestCase):
    def breaks(self, blocks: list) -> int:
        with tempfile.TemporaryDirectory() as d:
            root = document(build_docx(parse_sheet(raw_sheet(blocks), Path(d)), {}, Path(d)))
        return sum(1 for br in root.iter(f"{W}br") if br.get(f"{W}type") == "column")

    def test_one_break_ends_the_column(self):
        self.assertEqual(self.breaks([item("a"), {"type": "colbreak"}, item("b")]), 1)

    def test_two_breaks_in_a_row_leave_an_empty_column(self):
        self.assertEqual(self.breaks([item("a"), {"type": "colbreak"}, {"type": "colbreak"}, item("b")]), 2)

    def test_two_breaks_before_a_table_leave_an_empty_column(self):
        table = {"type": "table", "rows": [["a", "b"]], "source": "L1"}
        self.assertEqual(self.breaks([item("a"), {"type": "colbreak"}, {"type": "colbreak"}, table]), 2)

    def test_breaks_at_the_end_of_a_side_are_dropped(self):
        self.assertEqual(self.breaks([item("a"), {"type": "colbreak"}, {"type": "colbreak"}]), 0)


def pdf_reader_installed() -> bool:
    return any(importlib.util.find_spec(m) for m in ("pypdf", "pdfplumber", "fitz"))


@unittest.skipUnless(office.find_soffice() and pdf_reader_installed(), "needs LibreOffice and a PDF reader")
class FullBuild(TempDirCase):
    """The sample course with every case above in it still builds, and each case prints right."""

    def edge_case_content(self) -> Path:
        raw = json.loads((SKILL / "assets" / "examples" / "sample-course.json").read_text(encoding="utf-8"))
        shutil.copytree(SKILL / "assets" / "examples" / "figures", self.dir / "figures")
        self.write("figures/unit2/supply-demand.svg", BLUE)
        side1, side2 = raw["sides"][0]["blocks"], raw["sides"][1]["blocks"]
        side1[2]["title"] = "Supply, demand and pH"
        side1[3]["alt"] = 'Demand shifts from "D1" to "D2"'
        side2[1:1] = [figure("figures/unit2/supply-demand.svg"), figure("figures/supply-demand.svg", width=0.5)]
        at = next(i for i, b in enumerate(side2) if b.get("title") == "Perfect competition")
        side2[at:at] = [{"type": "colbreak"}, {"type": "colbreak"}]
        return self.write("edge.json", json.dumps(raw))

    def test_sample_course_with_every_edge_case_builds_and_prints_each(self):
        import build_sheet  # noqa: imported here, so the unit tests above do not need it

        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            code = build_sheet.main([str(self.edge_case_content()), "--out", str(self.dir / "build"),
                                     "--no-previews"])
        report = buf.getvalue()
        self.assertEqual(code, 0, report)
        fit = json.loads((self.dir / "build" / "edge-fit.json").read_text(encoding="utf-8"))
        where = {num: (s["page"], s["col"]) for num, s in fit["sections"].items()}
        self.assertEqual(where.get("2"), (1, 1), "the pH title was not found on side 1")
        self.assertEqual(where.get("5"), (2, 3), "two column breaks did not leave column 2 empty")
        self.assertIn("figures/unit2/supply-demand.svg (", report)
        docx = self.dir / "build" / "edge.docx"
        pictures = media(docx)
        self.assertEqual(len(pictures), 3)
        self.assertNotEqual(pictures[0], pictures[1], "side 2 printed side 1's drawing")
        self.assertAlmostEqual(png_width(pictures[2]) / png_width(pictures[0]), 0.5, places=2)
        self.assertIn(" SUPPLY, DEMAND AND pH", texts(document(docx)))


if __name__ == "__main__":
    unittest.main()
