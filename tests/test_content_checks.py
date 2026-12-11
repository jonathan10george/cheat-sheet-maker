"""Content checks: number cells, field types, layout overrides, dash and emoji warnings in
every field, marks in labels, characters EB Garamond lacks, and figures taller than a
column. Run from skill/tests: python3 -I -m unittest discover -s . -p 'test_*.py' -v"""
import copy
import io
import json
import re
import shutil
import struct
import sys
import tempfile
import unittest
import zlib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "exam-reference-sheet"
sys.path.insert(0, str(SKILL / "scripts"))

from sheet import checks, office  # noqa: E402
from sheet.compose import compose  # noqa: E402
from sheet.content import ContentError, load_sheet, parse_sheet, sections  # noqa: E402
from sheet.layout import LayoutError, make_layout  # noqa: E402

SAMPLE = SKILL / "assets" / "examples" / "sample-course.json"
TEMPLATE = SKILL / "assets" / "templates" / "content-template.json"
TOP_KEYS = "format, title, doc_title, rules, layout, units and sides"
SAMPLE_SVG = SKILL / "assets" / "examples" / "figures" / "supply-demand.svg"
FALLBACK = "is not in EB Garamond; it prints from a fallback font, so check it in the preview"
SECTION, ITEM, ROWS, TABLE, BOX = range(5)


def base_raw(**top) -> dict:
    """One side: a section, an item, a rows block, a table and a box, each with a source."""
    raw = {"format": "exam-reference-sheet/1", "title": "TEST 101 FINAL",
           "units": [{"id": "u1", "name": "Unit 1"}],
           "sides": [{"label": "SIDE 1", "subtitle": "first", "blocks": [
               {"type": "section", "title": "Alpha", "unit": "u1"},
               {"type": "item", "label": "Fact", "text": "plain words", "source": "L1"},
               {"type": "rows", "rows": ["cue → answer"], "source": "L1"},
               {"type": "table", "rows": [["n", "df"], ["a", "b"]], "source": "L1"},
               {"type": "box", "text": "a boxed rule", "source": "L1"}]}]}
    raw.update(top)
    return raw


def blocks(raw: dict) -> list:
    return raw["sides"][0]["blocks"]


def parse(raw: dict, base=".") -> object:
    return parse_sheet(raw, Path(base))


def png_bytes(width: int, height: int) -> bytes:
    """A PNG signature and header chunk: all a size check reads."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    crc = struct.pack(">I", zlib.crc32(b"IHDR" + ihdr) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr + crc


def svg_text(width: float, height: float) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">'
            f'<text x="2" y="10" font-size="7">label</text></svg>')


class TempDirCase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="test-content-"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def write(self, rel: str, data) -> Path:
        path = self.dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            path.write_bytes(data)
        else:
            path.write_text(data, encoding="utf-8")
        return path

    def assertContentError(self, raw: dict, *fragments):
        with self.assertRaises(ContentError) as ctx:
            parse_sheet(raw, self.dir)
        for fragment in fragments:
            self.assertIn(fragment, str(ctx.exception))
        return str(ctx.exception)


class NumberCells(TempDirCase):
    def test_number_cells_print_exactly_as_written_in_the_file(self):
        text = json.dumps(base_raw(), ensure_ascii=False)
        text = text.replace('[["n", "df"], ["a", "b"]]', '[["n", "z"], [30, 1.960], [0.05, 1e-3], [-0, 2.50]]')
        text = text.replace('["cue → answer"]', '["cue → answer", 12, 0.10]')
        path = self.write("sheet.json", text)
        sheet = load_sheet(path)
        table, rows = sheet.sides[0].blocks[TABLE], sheet.sides[0].blocks[ROWS]
        self.assertEqual(table["rows"], [["n", "z"], ["30", "1.960"], ["0.05", "1e-3"], ["-0", "2.50"]])
        self.assertEqual(rows["rows"], ["cue → answer", "12", "0.10"])

    def test_a_number_cell_too_long_for_python_to_read_as_an_int_prints_as_written(self):
        long = "1" + "0" * 5000
        text = json.dumps(base_raw()).replace('["a", "b"]', f'["a", {long}]')
        self.assertEqual(load_sheet(self.write("sheet.json", text)).sides[0].blocks[TABLE]["rows"][1], ["a", long])

    def test_number_cells_from_python_print_plainly(self):
        raw = base_raw()
        blocks(raw)[TABLE]["rows"] = [["n", "p"], [30, 0.05]]
        blocks(raw)[ROWS]["rows"] = [7]
        sheet = parse(raw)
        self.assertEqual(sheet.sides[0].blocks[TABLE]["rows"], [["n", "p"], ["30", "0.05"]])
        self.assertEqual(sheet.sides[0].blocks[ROWS]["rows"], ["7"])
        self.assertEqual(sheet.warnings, ())

    def test_number_cells_reach_the_document_as_written(self):
        text = json.dumps(base_raw()).replace('[["n", "df"], ["a", "b"]]', '[["n", "df"], [30, 1.960]]')
        sheet = load_sheet(self.write("sheet.json", text))
        layout = make_layout()
        body, _headers = compose(sheet, layout, {}, [[[] for _ in range(layout.preset.columns)]])
        xml = "".join(body.parts)
        self.assertIn(">30<", xml)
        self.assertIn(">1.960<", xml)

    def test_other_cell_values_are_errors_naming_block_row_and_column(self):
        for bad, kind in ((None, "null"), (True, "true"), ([1], "a list"), ({"a": 1}, "an object")):
            with self.subTest(bad=bad):
                raw = base_raw()
                blocks(raw)[TABLE]["rows"] = [["n", "df"], [bad, 29]]
                self.assertContentError(raw, "sides[0].blocks[3].rows[1][0]", kind)
                raw = base_raw()
                blocks(raw)[ROWS]["rows"] = ["fine", bad]
                self.assertContentError(raw, "sides[0].blocks[2].rows[1]", kind)

    def test_rows_and_tables_need_at_least_one_row(self):
        for index in (ROWS, TABLE):
            with self.subTest(block=index):
                raw = base_raw()
                blocks(raw)[index]["rows"] = []
                self.assertContentError(raw, f"sides[0].blocks[{index}].rows", "at least one row")

    def test_a_table_row_must_be_a_list_of_cells(self):
        for bad in ([], "a, b", 5):
            with self.subTest(bad=bad):
                raw = base_raw()
                blocks(raw)[TABLE]["rows"] = [["n", "df"], bad]
                self.assertContentError(raw, "sides[0].blocks[3].rows[1]")

    def test_parsing_leaves_the_content_unchanged(self):
        raw = base_raw()
        blocks(raw)[TABLE]["rows"] = [["n", "p"], [30, 0.05]]
        before = copy.deepcopy(raw)
        parse(raw)
        self.assertEqual(raw, before)


class FieldTypes(TempDirCase):
    def figure_raw(self, **figure) -> dict:
        self.write("figures/f.svg", svg_text(187.2, 50))
        raw = base_raw()
        blocks(raw).append(dict({"type": "figure", "src": "figures/f.svg", "alt": "a drawing", "source": "L1"},
                                **figure))
        return raw

    def test_text_fields_must_be_strings_and_null_names_the_field(self):
        cases = [(SECTION, "title"), (SECTION, "tag"), (SECTION, "short"), (ITEM, "label"), (ITEM, "text"),
                 (ITEM, "source"), (BOX, "text"), (5, "alt"), (5, "source")]
        for index, key in cases:
            for bad, kind in ((None, "null"), (5, "a number"), (["x"], "a list")):
                with self.subTest(block=index, key=key, bad=bad):
                    raw = self.figure_raw()
                    blocks(raw)[index][key] = bad
                    self.assertContentError(raw, f"sides[0].blocks[{index}].{key}", "expected str", kind)

    def test_banner_text_must_be_strings(self):
        raw = base_raw(doc_title=None)
        self.assertContentError(raw, "doc_title", "null")
        for where, edit in (("sides[0].label", lambda r: r["sides"][0].update(label=None)),
                            ("sides[0].subtitle", lambda r: r["sides"][0].update(subtitle=2024)),
                            ("units[0].name", lambda r: r["units"][0].update(name=None))):
            with self.subTest(where=where):
                raw = base_raw()
                edit(raw)
                self.assertContentError(raw, where, "expected str")

    def test_figure_width_must_be_above_0_and_at_most_1(self):
        for bad in (1.5, 0, -0.5, True, "0.5", None, float("nan")):
            with self.subTest(width=bad):
                self.assertContentError(self.figure_raw(width=bad), "sides[0].blocks[5].width")
        for good in (1, 0.5, 0.01):
            with self.subTest(width=good):
                sheet = parse_sheet(self.figure_raw(width=good), self.dir)
                self.assertEqual(sheet.sides[0].blocks[5]["width"], good)

    def test_table_widths_must_be_a_list_of_numbers(self):
        for bad in (0.5, "0.5, 0.5", [0.5, "0.5"], [True, 0.0], {"a": 1}, [0.5, float("nan")]):
            with self.subTest(widths=bad):
                raw = base_raw()
                blocks(raw)[TABLE]["widths"] = bad
                self.assertContentError(raw, "sides[0].blocks[3].widths")

    def test_caps_must_be_true_or_false(self):
        for bad in ("no", 0, None):
            with self.subTest(caps=bad):
                raw = base_raw()
                blocks(raw)[SECTION]["caps"] = bad
                self.assertContentError(raw, "sides[0].blocks[0].caps", "true or false")
        raw = base_raw()
        blocks(raw)[SECTION]["caps"] = False
        self.assertIs(parse(raw).sides[0].blocks[SECTION]["caps"], False)

    def test_block_flags_must_be_true_or_false_and_name_the_field(self):
        for index, key in ((TABLE, "head"), (TABLE, "plain"), (ITEM, "keep_lines")):
            for bad, kind in (("no", "a string"), ("false", "a string"), (0, "0"), (None, "null"), ([True], "a list")):
                with self.subTest(key=key, bad=bad):
                    raw = base_raw()
                    blocks(raw)[index][key] = bad
                    self.assertContentError(raw, f"sides[0].blocks[{index}].{key}", "give true or false", kind)

    def test_unit_legend_must_be_true_or_false(self):
        for bad in ("no", 1, None):
            with self.subTest(legend=bad):
                raw = base_raw()
                raw["units"][0]["legend"] = bad
                self.assertContentError(raw, "units[0].legend", "give true or false")

    def test_true_and_false_flags_are_kept(self):
        for value in (True, False):
            with self.subTest(value=value):
                raw = base_raw()
                raw["units"][0]["legend"] = value
                blocks(raw)[ITEM]["keep_lines"] = value
                blocks(raw)[TABLE].update(head=value, plain=value)
                sheet = parse(raw)
                table = sheet.sides[0].blocks[TABLE]
                self.assertIs(sheet.unit("u1").legend, value)
                self.assertIs(sheet.sides[0].blocks[ITEM]["keep_lines"], value)
                self.assertEqual((table["head"], table["plain"]), (value, value))

    def test_unit_references_must_be_known_unit_ids(self):
        cases = ((SECTION, ["u1"]), (SECTION, None), (TABLE, {"id": "u1"}), (TABLE, "u9"))
        for index, bad in cases:
            with self.subTest(block=index, unit=bad):
                raw = base_raw()
                blocks(raw)[index]["unit"] = bad
                self.assertContentError(raw, f"sides[0].blocks[{index}].unit")
        raw = base_raw()
        blocks(raw)[TABLE]["unit"] = "u1"
        self.assertEqual(parse(raw).sides[0].blocks[TABLE]["unit"], "u1")

    def test_a_figure_path_the_system_cannot_use_is_a_content_error(self):
        raw = base_raw()
        blocks(raw).append({"type": "figure", "src": "fig\x00.svg", "source": "L1"})
        self.assertContentError(raw, "sides[0].blocks[5].src", "not a usable file path")

    def test_a_file_that_is_not_utf8_is_a_content_error(self):
        path = self.write("latin1.json", json.dumps(base_raw()).encode("ascii").replace(b"TEST", b"T\xc9ST"))
        with self.assertRaises(ContentError) as ctx:
            load_sheet(path)
        self.assertIn("not UTF-8 text", str(ctx.exception))

    def two_sides(self, first: str, second) -> dict:
        raw = base_raw()
        raw["sides"][0]["label"] = first
        raw["sides"].append({"blocks": [{"type": "section", "title": "Beta", "unit": "u1"}]})
        if second is not None:
            raw["sides"][1]["label"] = second
        return raw

    def test_side_labels_that_print_alike_are_a_content_error(self):
        for first, second in (("SIDE 1", "Side 1"), ("SIDE 1", "Side-1"), ("Front", "FRONT."), ("Side 2", None),
                              ("SIDE A", "side  a")):
            with self.subTest(first=first, second=second):
                message = self.assertContentError(self.two_sides(first, second), "sides[1].label",
                                                  f"prints like sides[0].label '{first}'",
                                                  "case, spacing or punctuation")
                self.assertNotIn("used twice", message)

    def test_the_same_side_label_twice_is_still_used_twice(self):
        self.assertContentError(self.two_sides("SIDE 1", "SIDE 1"), "sides[1].label", "used twice")

    def test_side_labels_that_differ_in_a_letter_or_digit_are_fine(self):
        for first, second in (("SIDE 1", "SIDE 2"), ("SIDE 1", None), ("Front", "Back"), ("SIDE 1", "SIDE 1B")):
            with self.subTest(first=first, second=second):
                labels = [side.label for side in parse(self.two_sides(first, second)).sides]
                self.assertEqual(labels, [first, second or "SIDE 2"])

    def test_unhashable_names_are_content_errors(self):
        raw = base_raw()
        raw["units"][0]["color"] = ["yellow"]
        self.assertContentError(raw, "units[0].color")
        raw = base_raw()
        blocks(raw)[ITEM]["type"] = ["item"]
        self.assertContentError(raw, "sides[0].blocks[1]", "unknown type")


class LayoutOverrides(TempDirCase):
    def test_non_number_override_is_a_layout_error_naming_the_key(self):
        cases = (("body_pt", "9pt"), ("line_pt", "10"), ("columns", True), ("margin_in", [0.3]),
                 ("body_pt", float("nan")), ("line_pt", float("inf")), ("columns", float("nan")))
        for key, bad in cases:
            with self.subTest(key=key, value=bad):
                with self.assertRaises(LayoutError) as ctx:
                    make_layout(overrides={key: bad})
                self.assertIn(f"layout.{key}", str(ctx.exception))

    def test_fractional_column_count_is_a_layout_error(self):
        with self.assertRaises(LayoutError) as ctx:
            make_layout(overrides={"columns": 2.5})
        self.assertIn("layout.columns", str(ctx.exception))
        self.assertEqual(make_layout(overrides={"columns": 2.0}).preset.columns, 2)

    def test_number_overrides_still_apply(self):
        lay = make_layout(overrides={"body_pt": 9, "line_pt": 9.5, "margin_in": 0.25, "columns": None})
        self.assertEqual((lay.body_pt, lay.line_pt, lay.preset.margin, lay.preset.columns), (9, 9.5, 360, 3))

    def test_line_pt_above_32_is_a_layout_error(self):
        for bad in (1e308, 1e300, 1000, 32.5):
            with self.subTest(line_pt=bad):
                with self.assertRaises(LayoutError) as ctx:
                    make_layout(overrides={"line_pt": bad})
                self.assertIn("layout.line_pt must be at most 32", str(ctx.exception))
        self.assertEqual(make_layout(overrides={"body_pt": 16, "line_pt": 32}).line_pt, 32)

    def test_a_line_pt_below_any_body_size_is_a_layout_error(self):
        for bad in (-1e308, -1, 0, 4.9):
            with self.subTest(line_pt=bad):
                with self.assertRaises(LayoutError) as ctx:
                    make_layout(overrides={"line_pt": bad})
                self.assertIn("layout.line_pt must be at least the body size", str(ctx.exception))

    def build(self, raw) -> tuple:
        """(exit code, report) of building a content dict, or the text of a content file."""
        import build_sheet  # noqa: imported here, so the checks above do not need the CLI

        path = self.write("sheet.json", raw if isinstance(raw, str) else json.dumps(raw))
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = build_sheet.main([str(path), "--out", str(self.dir / "build"), "--no-previews"])
        return code, out.getvalue()

    def test_build_reports_a_unit_in_an_override_as_a_content_error(self):
        code, out = self.build(base_raw(layout={"body_pt": "9pt"}))
        self.assertEqual(code, 2, out)
        self.assertIn("layout.body_pt", out)
        self.assertNotIn("Traceback", out)

    def test_build_reports_a_huge_line_pt_as_a_content_error(self):
        code, out = self.build(base_raw(layout={"line_pt": 1e308}))
        self.assertEqual(code, 2, out)
        self.assertIn("CONTENT ERROR: layout.line_pt must be at most 32", out)
        self.assertNotIn("Traceback", out)

    def test_build_reports_a_huge_negative_line_pt_as_a_content_error(self):
        code, out = self.build(base_raw(layout={"line_pt": -1e308}))
        self.assertEqual(code, 2, out)
        self.assertIn("CONTENT ERROR: layout.line_pt must be at least the body size", out)
        self.assertNotIn("Traceback", out)

    def test_build_reports_an_integer_too_large_for_a_float_as_a_content_error_naming_the_key(self):
        huge, long = 10 ** 400, "1" + "0" * 5000  # long: more digits than Python 3.11+ reads as an int
        cases = [(f"layout.{key}", json.dumps(base_raw(layout={key: sign * huge})))
                 for key in ("body_pt", "line_pt", "columns", "margin_in") for sign in (1, -1)]
        cases += [("rules.min_font_pt", json.dumps(base_raw(rules={"min_font_pt": huge}))),
                  ("layout.line_pt", json.dumps(base_raw(layout={"line_pt": 7777})).replace("7777", long)),
                  ("rules.min_font_pt", json.dumps(base_raw(rules={"min_font_pt": 7777})).replace("7777", long))]
        wide = base_raw()  # two table widths, each a float, that add up past the float range
        blocks(wide)[TABLE]["widths"] = [10 ** 308, 10 ** 308]
        cases.append(("sides[0].blocks[3].widths: fractions must add up to 1", json.dumps(wide)))
        for n, (place, text) in enumerate(cases):
            with self.subTest(case=n, place=place):
                code, out = self.build(text)
                self.assertEqual(code, 2, out[-400:])
                self.assertIn(f"CONTENT ERROR: {place}", out)
                self.assertNotIn("Traceback", out)
        self.assertIn("not 10000000000000000000000…", self.build(cases[2][1])[1])  # as written, cut short

    def test_an_unknown_top_level_key_warns_and_names_the_keys(self):
        warnings = parse(base_raw(notes="study hard", _help="a note")).warnings
        self.assertEqual(warnings, (f"notes: not a top-level key, so it is ignored; the keys are {TOP_KEYS}",))

    def test_exam_rules_under_a_misspelled_top_level_key_are_named_as_not_applied(self):
        for key in ("rule", "Rules"):
            with self.subTest(key=key):
                sheet = parse(base_raw(**{key: {"paper": "index-3x5", "sides_allowed": 1, "min_font_pt": 10}}))
                self.assertEqual((sheet.paper, sheet.min_font_pt), ("letter", None))
                self.assertEqual(sheet.warnings, (
                    f"{key}: not a top-level key, so it is ignored and the exam rules in it (paper, sides_allowed "
                    f"and min_font_pt) are NOT applied; put them in rules. The keys are {TOP_KEYS}",))
                self.assertEqual(sheet.rule_warnings, sheet.warnings)

    def test_the_template_and_the_sample_give_no_warnings(self):
        for path in (TEMPLATE, SAMPLE):
            with self.subTest(path=path.name):
                self.assertEqual(load_sheet(path).warnings, ())

    def test_a_misspelled_rule_warns_that_the_exam_rule_is_not_applied(self):
        raw = base_raw()
        raw["rules"] = {"paper": "letter", "sides": 1, "mode": "typed", "min_font": 10, "_why": "a note"}
        found = [w for w in parse(raw).warnings if w.startswith("rules.")]
        self.assertEqual([w.split(":")[0] for w in found], ["rules.sides", "rules.min_font"], found)
        for warning in found:
            self.assertIn("NOT applied", warning)
            self.assertIn("paper, sides_allowed, mode and min_font_pt", warning)

    def test_known_rules_do_not_warn(self):
        raw = base_raw()
        raw["rules"] = {"paper": "letter", "sides_allowed": 1, "mode": "typed", "min_font_pt": None}
        self.assertEqual([w for w in parse(raw).warnings if w.startswith("rules.")], [])

    def test_an_unknown_layout_key_warns_and_names_the_four_settings(self):
        warnings = parse(base_raw(layout={"body_size": 9, "body_pt": 9})).warnings
        found = [w for w in warnings if w.startswith("layout.")]
        self.assertEqual(len(found), 1, warnings)
        self.assertTrue(found[0].startswith("layout.body_size: "), found[0])
        self.assertIn("body_pt, line_pt, columns and margin_in", found[0])

    def test_known_layout_keys_and_notes_do_not_warn(self):
        raw = base_raw(layout={"body_pt": 9, "line_pt": 9.5, "columns": 3, "margin_in": 0.25, "_why": "a note"})
        self.assertEqual(parse(raw).warnings, ())


class DashAndEmojiWarnings(TempDirCase):
    def dashed_raw(self) -> dict:
        self.write("figures/f.svg", svg_text(187.2, 50))
        raw = base_raw(title="ECON 101 MIDTERM – FALL", doc_title="Econ 101 – fall")
        raw["units"][0]["name"] = "Weeks 1–3"
        raw["sides"][0].update(label="SIDE 1 — A", subtitle="Lectures 2–6")
        blocks(raw)[SECTION].update(short="D—S", tag="L2–3")
        blocks(raw).append({"type": "figure", "src": "figures/f.svg", "alt": "a — b", "source": "L1"})
        return raw

    def test_dashes_outside_blocks_are_flagged_where_they_are(self):
        warnings = parse_sheet(self.dashed_raw(), self.dir).warnings
        dashed = [w for w in warnings if "em or en dash" in w]
        places = ("title", "doc_title", "units[0].name", "sides[0].label", "sides[0].subtitle",
                  "sides[0].blocks[0].short", "sides[0].blocks[0].tag", "sides[0].blocks[5].alt")
        for place in places:
            with self.subTest(place=place):
                self.assertIn(f"{place}: em or en dash; use a comma, colon or 'to' instead", dashed)
        self.assertEqual(len(dashed), len(places))

    def test_emoji_outside_blocks_are_flagged_where_they_are(self):
        raw = base_raw(title="FINAL 🎉")
        raw["sides"][0]["subtitle"] = "Week 1 ✅"
        raw["units"][0]["name"] = "Unit 🧪"
        warnings = parse(raw).warnings
        for place in ("title", "sides[0].subtitle", "units[0].name"):
            with self.subTest(place=place):
                self.assertIn(f"{place}: emoji; the sheet uses plain words", warnings)

    def test_block_text_rows_and_cells_are_flagged_with_their_field(self):
        raw = base_raw()
        blocks(raw)[ITEM]["text"] = "one — two"
        blocks(raw)[ROWS]["rows"] = ["cue – answer"]
        blocks(raw)[TABLE]["rows"] = [["n", "df"], ["a – b", "c"]]
        dashed = [w.split(":")[0] for w in parse(raw).warnings if "em or en dash" in w]
        self.assertEqual(dashed, ["sides[0].blocks[1].text", "sides[0].blocks[2].rows[0]",
                                  "sides[0].blocks[3].rows[1][0]"])

    def test_a_derived_document_title_is_not_flagged_twice(self):
        warnings = parse(base_raw(title="TEST – FINAL")).warnings
        self.assertEqual([w for w in warnings if "dash" in w],
                         ["title: em or en dash; use a comma, colon or 'to' instead"])


class LabelMarks(unittest.TestCase):
    def label_warnings(self, label: str) -> list:
        raw = base_raw()
        blocks(raw)[ITEM]["label"] = label
        return [w for w in parse(raw).warnings if w.startswith("sides[0].blocks[1].label:")]

    def test_marks_in_a_label_warn_that_labels_print_as_typed(self):
        for label, mark in (("**Bold** label", "**"), ("`lm()` output", "`"), ("[[L7]] Odds", "[["),
                            ("!!Stop!! here", "!!"), ("half **bold", "**")):
            with self.subTest(label=label):
                found = self.label_warnings(label)
                self.assertEqual(len(found), 1, found)
                self.assertIn(f"'{mark}'", found[0])
                self.assertIn("exactly as typed", found[0])
                self.assertIn("move", found[0])

    def test_plain_labels_and_a_lone_double_exclamation_do_not_warn(self):
        for label in ("Odds", "Careful!!", "P(A | B)", "x * y"):
            with self.subTest(label=label):
                self.assertEqual(self.label_warnings(label), [])

    def test_marks_in_text_rows_and_cells_do_not_warn(self):
        raw = base_raw()
        blocks(raw)[ITEM]["text"] = "**bold** `code` [[L7]] !!red!!"
        blocks(raw)[ROWS]["rows"] = ["**bold** → `x`"]
        blocks(raw)[TABLE]["rows"] = [["**n**", "[[df]]"], ["!!a!!", "`b`"]]
        self.assertEqual(parse(raw).warnings, ())

    def test_marks_in_section_titles_and_tags_also_print_as_typed(self):
        raw = base_raw()
        blocks(raw)[SECTION].update(title="**Key** ideas", tag="[[L7]]")
        warnings = parse(raw).warnings
        self.assertTrue(any(w.startswith("sides[0].blocks[0].title: '**'") for w in warnings), warnings)
        self.assertTrue(any(w.startswith("sides[0].blocks[0].tag: '[['") for w in warnings), warnings)


class BannerLineBreaks(unittest.TestCase):
    def test_a_line_break_in_a_banner_field_warns_where_it_is(self):
        raw = base_raw(title="ECON 101\nFINAL")
        raw["units"][0]["name"] = "Weeks\n1 to 3"
        raw["sides"][0].update(label="SIDE\n1", subtitle="Lectures\n2 to 6")
        blocks(raw)[SECTION]["short"] = "Supply\nDemand"
        found = [w for w in parse(raw).warnings if "line break in the banner" in w]
        self.assertEqual([w.split(":")[0] for w in found], ["title", "units[0].name", "sides[0].label",
                                                             "sides[0].subtitle", "sides[0].blocks[0].short"])
        self.assertTrue(all(w.endswith("hides the text after it, because the banner's rows have a fixed "
                                       "height; use a space") for w in found), found)

    def test_a_line_break_in_a_title_tag_label_or_text_does_not_warn(self):
        raw = base_raw(doc_title="Econ\n101")
        blocks(raw)[SECTION].update(title="Alpha\nbeta", tag="L1\nL2")
        blocks(raw)[ITEM].update(label="Fa\nct", text="one\ntwo")
        blocks(raw)[ROWS]["rows"] = ["cue\nanswer"]
        self.assertEqual(parse(raw).warnings, ())


def glyph_warnings(sheet) -> list:
    return [w for w in sheet.warnings if FALLBACK in w]


class MissingGlyphs(TempDirCase):
    def test_a_missing_character_is_named_once_with_its_code_point_and_first_place(self):
        raw = base_raw()
        blocks(raw)[ITEM]["text"] = "P(A ∪ B) = P(A) + P(B) − P(A ∩ B)"
        blocks(raw)[TABLE]["rows"] = [["n", "df"], ["A ∪ B", "b"]]
        self.assertEqual(glyph_warnings(parse(raw)),
                         [f"sides[0].blocks[1].text: ‘∪’ (U+222A) {FALLBACK}",
                          f"sides[0].blocks[1].text: ‘∩’ (U+2229) {FALLBACK}"])

    def test_every_printed_field_is_checked(self):
        raw = base_raw(title="SETS ∀")
        raw["units"][0]["name"] = "Logic ∃"
        raw["sides"][0].update(label="SIDE ∧", subtitle="∨ rules")
        blocks(raw)[SECTION].update(title="≡ classes", short="⊂ sets", tag="∝")
        blocks(raw)[ITEM].update(label="⊆ subset", text="x ∉ S")
        blocks(raw)[ROWS]["rows"] = ["A ≅ B"]
        blocks(raw)[TABLE]["rows"] = [["n", "df"], ["⇔", "b"]]
        blocks(raw)[BOX]["text"] = "ℝ is the reals"
        expected = [("title", "∀"), ("units[0].name", "∃"), ("sides[0].label", "∧"), ("sides[0].subtitle", "∨"),
                    ("sides[0].blocks[0].title", "≡"), ("sides[0].blocks[0].short", "⊂"),
                    ("sides[0].blocks[0].tag", "∝"), ("sides[0].blocks[1].label", "⊆"),
                    ("sides[0].blocks[1].text", "∉"), ("sides[0].blocks[2].rows[0]", "≅"),
                    ("sides[0].blocks[3].rows[1][0]", "⇔"), ("sides[0].blocks[4].text", "ℝ")]
        self.assertEqual(glyph_warnings(parse(raw)),
                         [f"{place}: ‘{ch}’ (U+{ord(ch):04X}) {FALLBACK}" for place, ch in expected])

    def test_unprinted_fields_and_code_spans_are_not_checked(self):
        self.write("figures/f.svg", svg_text(187.2, 50))
        raw = base_raw(doc_title="∠ notes")
        blocks(raw)[ITEM]["text"] = "member: `x ∈ S`"
        blocks(raw)[TABLE]["rows"] = [["n", "df"], ["`A ∩ B`", "b"]]
        blocks(raw).append({"type": "figure", "src": "figures/f.svg", "alt": "⊥ lines", "source": "L1"})
        self.assertEqual(glyph_warnings(parse_sheet(raw, self.dir)), [])

    def test_code_marks_in_a_label_print_in_garamond_so_are_checked(self):
        raw = base_raw()
        blocks(raw)[ITEM]["label"] = "`x ∈ S`"
        self.assertEqual(glyph_warnings(parse(raw)), [f"sides[0].blocks[1].label: ‘∈’ (U+2208) {FALLBACK}"])

    def test_whitespace_joiners_and_control_characters_are_skipped(self):
        raw = base_raw()
        blocks(raw)[ITEM]["text"] = "a\N{NARROW NO-BREAK SPACE}b\N{NO-BREAK SPACE}c\N{WORD JOINER}d\te\x07f\N{ZERO WIDTH SPACE}g\nh"
        self.assertEqual(glyph_warnings(parse(raw)), [])

    def test_emoji_get_only_the_emoji_warning(self):
        raw = base_raw()
        blocks(raw)[ITEM]["text"] = "good 🎉 ✓"
        warnings = parse(raw).warnings
        self.assertEqual(glyph_warnings(parse(raw)), [])
        self.assertIn("sides[0].blocks[1].text: emoji; the sheet uses plain words", warnings)

    def test_common_symbols_are_in_eb_garamond(self):
        raw = base_raw()
        blocks(raw)[ITEM]["text"] = "→ ← ≤ ≥ ≠ ≈ ± × μ σ α β Δ √ ∞ ∑ “quotes” ‘and’ ½ ² ₀ …"
        self.assertEqual(parse(raw).warnings, ())

    def test_an_unreadable_font_is_reported_as_a_warning(self):
        from unittest import mock

        from sheet import metrics

        raw = base_raw()
        blocks(raw)[ITEM]["text"] = "A ∪ B"
        with mock.patch.object(metrics, "font", side_effect=FileNotFoundError("missing font EBGaramond-Regular.ttf")):
            warnings = parse(raw).warnings
        self.assertEqual(warnings, ("fonts: could not read EB Garamond, so its characters were not checked "
                                    "(missing font EBGaramond-Regular.ttf)",))

    def test_a_sheet_in_a_script_the_font_lacks_names_twelve_then_counts_the_rest(self):
        raw = base_raw()
        hanzi = "的一是不了人我在有他这中大来上国个到说们为子和你地出道也时年得就那要下以生会自着去"
        blocks(raw)[ITEM]["text"] = hanzi
        warnings = parse(raw).warnings
        named = glyph_warnings(parse(raw))
        self.assertEqual([w.split("‘")[1][0] for w in named], list(hanzi[:12]))
        summary = [w for w in warnings if w.startswith(f"{len(hanzi) - 12} more characters are not in EB Garamond")]
        self.assertEqual(len(summary), 1, warnings)
        self.assertIn("‘" + "’ ‘".join(hanzi[12:20]) + "’ …", summary[0])

    def test_section_titles_are_checked_in_capitals_too(self):
        raw = base_raw()
        blocks(raw)[SECTION]["title"] = "ɡ test"
        self.assertEqual(glyph_warnings(parse(raw)), [f"sides[0].blocks[0].title: ‘Ɡ’ (U+A7AC) {FALLBACK}"])


FRACTION = re.compile(r'"width": (\d\.\d\d)')
PAPERS = (("letter", "typed"), ("letter", "handwriting"), ("index-5x8", "typed"), ("index-3x5", "typed"),
          ("index-3x5", "handwriting"))  # the last has one column


class TallFigures(TempDirCase):
    def figure_sheet(self, src: str, **figure):
        raw = base_raw()
        blocks(raw).append(dict({"type": "figure", "src": src, "alt": "a drawing", "source": "L1"}, **figure))
        return parse_sheet(raw, self.dir)

    def test_a_line_break_in_a_title_or_tag_starts_a_new_bar_line(self):
        layout = make_layout("index-3x5", "handwriting")
        self.assertEqual(checks.bar_lines(layout, 1, "Membrane transport\nand cell signaling"), 2)
        self.assertEqual(checks.bar_lines(layout, 1, "Cells\nand\nsignals"), 3)
        self.assertEqual(checks.bar_lines(layout, 1, "Cells", "Lecture 1\nLab 2"), 2)
        self.assertEqual(checks.bar_lines(layout, 1, "Cells\tand signals"), 1)  # a tab prints as a space

    def test_a_line_break_in_a_title_is_a_space_in_its_index_name(self):
        raw = base_raw()
        blocks(raw)[SECTION]["title"] = "Cells\nand signaling"
        self.assertEqual(sections(parse(raw))[0]["short"], "Cells and signaling")

    def test_a_tag_is_measured_at_the_size_it_prints_when_min_font_raises_the_body(self):
        layout = make_layout("index-3x5", "typed", {"columns": 1}, 9)  # the tag prints at 9 pt, not 8
        title = "Membrane transport and signaling " + "i" * 26
        self.assertEqual(checks.bar_lines(layout, 1, title, "Lectures 12, 13 and 14, Lab 5 and 6", caps=False), 2)

    def test_a_long_title_and_tag_wrap_the_section_bar(self):
        layout = make_layout("index-3x5", "handwriting")
        self.assertEqual(checks.bar_lines(layout, 1, "Signaling", "Lectures 12 to 14"), 1)
        self.assertEqual(checks.bar_lines(layout, 1, "Membrane transport, receptors and cell signaling pathways", "Lectures 12 to 14"), 2)
        one, two = checks.figure_room_pt(layout, 1), checks.figure_room_pt(layout, 2)
        from sheet.docx_body import section_spacing

        self.assertAlmostEqual(one - two, section_spacing(layout)[1] / 20, places=3)  # one bar line, in pt
        self.assertEqual(checks.figure_room_pt(make_layout("letter"), 2), checks.figure_room_pt(make_layout("letter")))

    def tall_warnings(self, sheet, layout) -> list:
        return [w for w in checks.figure_font_warnings(sheet, layout) if "taller than a column" in w]

    def test_sample_figure_on_a_3x5_card_in_handwriting_is_taller_than_the_column(self):
        shutil.copy(SAMPLE_SVG, self.write("figures/supply-demand.svg", ""))
        sheet = self.figure_sheet("figures/supply-demand.svg")
        found = checks.figure_font_warnings(sheet, make_layout("index-3x5", "handwriting"))
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith("sides[0].blocks[5]: figures/supply-demand.svg prints 192 pt tall"),
                        found[0])
        # One column: the side's first section bar (13.75 pt) always sits above the figure.
        self.assertIn("taller than a column can hold (172 pt)", found[0])
        self.assertEqual(FRACTION.search(found[0]).group(1), "0.89")
        self.assertEqual(checks.figure_font_warnings(sheet, make_layout("letter")), [])

    def test_tall_png_is_measured_from_its_pixels(self):
        self.write("plot.png", png_bytes(100, 400))
        found = self.tall_warnings(self.figure_sheet("plot.png"), make_layout("letter"))
        self.assertEqual(len(found), 1, found)
        self.assertIn("plot.png prints 749 pt tall", found[0])
        self.assertEqual(FRACTION.search(found[0]).group(1), "0.97")

    def test_a_narrowed_figure_that_is_still_too_tall_gets_a_smaller_width(self):
        self.write("tall.svg", svg_text(100, 1000))
        found = self.tall_warnings(self.figure_sheet("tall.svg", width=0.5), make_layout("letter"))
        self.assertEqual(len(found), 1, found)
        self.assertEqual(FRACTION.search(found[0]).group(1), "0.39")

    def test_the_width_named_always_fits_the_room_a_column_has_for_a_figure(self):
        for paper, mode in PAPERS:
            layout = make_layout(paper, mode)
            room = checks.figure_room_pt(layout)
            for height in (room + 0.5, room + 5, 1.5 * room, 4 * room, 20.9 * room):
                with self.subTest(paper=paper, mode=mode, height=height):
                    self.write("tall.svg", svg_text(layout.colw_pt, height))
                    found = self.tall_warnings(self.figure_sheet("tall.svg"), layout)
                    self.assertEqual(len(found), 1, found)
                    frac = float(FRACTION.search(found[0]).group(1))
                    self.assertLessEqual(frac * height, room)
                    self.assertGreater((frac + 0.01) * height, room - 1)

    def test_a_figure_exactly_a_column_tall_warns(self):
        for paper, mode in PAPERS:
            with self.subTest(paper=paper, mode=mode):
                layout = make_layout(paper, mode)
                self.write("exact.svg", svg_text(layout.colw_pt, layout.lines_per_column * layout.line_pt))
                found = self.tall_warnings(self.figure_sheet("exact.svg"), layout)
                self.assertEqual(len(found), 1, found)
                self.assertLess(float(FRACTION.search(found[0]).group(1)), 1)

    def test_a_figure_as_tall_as_the_room_does_not_warn(self):
        for paper, mode in PAPERS:
            with self.subTest(paper=paper, mode=mode):
                layout = make_layout(paper, mode)
                self.write("room.svg", svg_text(layout.colw_pt, checks.figure_room_pt(layout)))
                self.assertEqual(self.tall_warnings(self.figure_sheet("room.svg"), layout), [])

    def test_figures_that_spilled_in_libreoffice_warn_and_those_that_fit_do_not(self):
        # Measured with LibreOffice: how far below the column height each figure ended, and whether it fit.
        cases = (("letter", "typed", 1.6, False), ("letter", "typed", 2.0, True),
                 ("letter", "handwriting", 2.2, False), ("letter", "handwriting", 2.4, True),
                 ("index-5x8", "typed", 1.3, False), ("index-5x8", "typed", 2.5, True),
                 ("index-3x5", "typed", 1.2, False), ("index-3x5", "typed", 1.5, True),
                 ("index-3x5", "handwriting", 14.0, False), ("index-3x5", "handwriting", 15.6, True))
        for paper, mode, gap, fits in cases:
            with self.subTest(paper=paper, mode=mode, gap=gap):
                layout = make_layout(paper, mode)
                self.write("tall.svg", svg_text(layout.colw_pt, layout.lines_per_column * layout.line_pt - gap))
                found = self.tall_warnings(self.figure_sheet("tall.svg"), layout)
                self.assertEqual(len(found), 0 if fits else 1, found)

    def test_a_figure_with_no_readable_size_is_left_to_the_figure_step(self):
        self.write("nosize.svg", '<svg xmlns="http://www.w3.org/2000/svg"><text font-size="3">x</text></svg>')
        self.write("broken.png", b"not a picture")
        for src in ("nosize.svg", "broken.png"):
            with self.subTest(src=src):
                self.assertEqual(checks.figure_font_warnings(self.figure_sheet(src), make_layout()), [])


def pdf_reader_installed() -> bool:
    import importlib.util

    return any(importlib.util.find_spec(m) for m in ("pypdf", "pdfplumber", "fitz"))


@unittest.skipUnless(office.find_soffice() and pdf_reader_installed(), "needs LibreOffice and a PDF reader")
class FullBuild(TempDirCase):
    def test_sample_with_number_cells_builds(self):
        import build_sheet  # noqa: imported here, so the checks above do not need the CLI

        raw = json.loads(SAMPLE.read_text(encoding="utf-8"))
        raw["sides"][0]["blocks"].append({"type": "table", "source": "L9", "rows": [["n", "df"], [30, 29]]})
        shutil.copytree(SAMPLE.parent / "figures", self.dir / "figures")
        path = self.write("numbers.json", json.dumps(raw, ensure_ascii=False))
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = build_sheet.main([str(path), "--out", str(self.dir / "build"), "--no-previews"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertNotIn("Traceback", out.getvalue())

    def card_raw(self, width: float, paper: str, mode: str, title: str = "Alpha", tag: str = "") -> dict:
        """One side of an index card: a section and the figure in tall.svg."""
        raw = base_raw(rules={"paper": paper, "mode": mode, "sides_allowed": 1})
        raw["sides"][0]["blocks"] = [{"type": "section", "title": title, "unit": "u1", "tag": tag},
                                     {"type": "figure", "src": "tall.svg", "width": width, "alt": "a", "source": "L1"}]
        return raw

    def build(self, raw: dict, name: str) -> tuple:
        """(exit code, report) of a real build."""
        import build_sheet  # noqa: imported here, so the checks above do not need the CLI

        path = self.write(f"{name}.json", json.dumps(raw))
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = build_sheet.main([str(path), "--out", str(self.dir / name), "--no-previews"])
        return code, out.getvalue()

    def test_a_figure_just_under_a_column_warns_and_the_width_it_names_prints_on_one_page(self):
        layout = make_layout("index-5x8")
        self.write("tall.svg", svg_text(layout.colw_pt, layout.lines_per_column * layout.line_pt - 1))
        code, report = self.build(self.card_raw(1, "index-5x8", "typed"), "too-tall")
        self.assertEqual(code, 1, report)  # LibreOffice cannot fit it, as the warning says
        self.assertIn("taller than a column can hold", report)
        width = float(FRACTION.search(report).group(1))
        code, report = self.build(self.card_raw(width, "index-5x8", "typed"), "narrowed")
        self.assertEqual(code, 0, report)
        self.assertIn("PAGES 1 for 1 side(s)", report)
        self.assertNotIn("taller than a column", report)

    def test_the_width_named_on_a_one_column_card_prints_on_one_page(self):
        shutil.copy(SAMPLE_SVG, self.write("tall.svg", ""))
        sheet = parse_sheet(self.card_raw(1, "index-3x5", "handwriting"), self.dir)
        found = checks.figure_font_warnings(sheet, make_layout("index-3x5", "handwriting"))
        self.assertEqual(len(found), 1, found)
        width = float(FRACTION.search(found[0]).group(1))
        code, report = self.build(self.card_raw(width, "index-3x5", "handwriting"), "one-column")
        self.assertEqual(code, 0, report)
        self.assertIn("PAGES 1 for 1 side(s)", report)

    def test_on_one_column_a_wrapped_first_bar_leaves_less_room_and_the_named_width_still_fits(self):
        layout = make_layout("index-3x5", "handwriting")
        self.write("tall.svg", svg_text(1000, 503.47))  # 174 pt tall at the full column width
        raw = self.card_raw(1, "index-3x5", "handwriting", title="Membrane transport, receptors and cell signaling pathways", tag="Lectures 12 to 14")
        found = [w for w in checks.figure_font_warnings(parse_sheet(raw, self.dir), layout)
                 if "taller than a column" in w]
        self.assertEqual(len(found), 1, found)
        width = float(FRACTION.search(found[0]).group(1))
        code, report = self.build(self.card_raw(width, "index-3x5", "handwriting", title="Membrane transport, receptors and cell signaling pathways",
                                                tag="Lectures 12 to 14"), "wrapped-bar")
        self.assertEqual(code, 0, report)
        self.assertIn("PAGES 1 for 1 side(s)", report)

    def test_a_line_break_in_the_first_title_leaves_less_room_and_the_named_width_still_fits(self):
        self.write("tall.svg", svg_text(1000, 1400))
        raw = self.card_raw(1, "index-3x5", "handwriting", title="Membrane transport\nand cell signaling")
        layout = make_layout("index-3x5", "handwriting")
        found = [w for w in checks.figure_font_warnings(parse_sheet(raw, self.dir), layout) if "taller than a column" in w]
        self.assertEqual(len(found), 1, found)
        blocks(raw)[1]["width"] = float(FRACTION.search(found[0]).group(1))
        code, report = self.build(raw, "line-break")
        self.assertEqual(code, 0, report)
        self.assertIn("PAGES 1 for 1 side(s)", report)
        self.assertIn("MEMBRANE TRANSPORT AND CELL", report.upper())
        self.assertNotIn("\nand cell signaling", report)  # the title stays on its report line


if __name__ == "__main__":
    unittest.main()
