"""The skill's documents: house style, SKILL.md's limits and frontmatter, the two copies of
the study dossier prompt, the behavior the docs promise (every passage that needs course files waits
for the student to confirm sharing), that the schema's examples, limits and tables and the paper
table match the builder, and that every command and flag they give is real and runs. Run from skill/tests:
python3 -I -m unittest discover -s . -p 'test_*.py' -v"""
import importlib.util
import itertools
import json
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

SKILL = Path(__file__).resolve().parents[1] / "exam-reference-sheet"
SCRIPTS = SKILL / "scripts"
SKILL_MD = SKILL / "SKILL.md"
REFERENCES = SKILL / "references"
TEMPLATE = SKILL / "assets" / "templates" / "content-template.json"
# The repository README, beside the skill folder: it repeats the dossier prompt for students.
README = SKILL.parent / "README.md"
sys.path.insert(0, str(SCRIPTS))

import build_sheet  # noqa: E402
from sheet import content as sheet_content  # noqa: E402
from sheet import docx_body, docx_package, figures, office  # noqa: E402
from sheet import layout as sheet_layout  # noqa: E402
from sheet.content import ContentError, parse_sheet  # noqa: E402
from sheet.layout import PRESETS, LayoutError, make_layout  # noqa: E402

MAX_SKILL_LINES = 500
MAX_DESCRIPTION_CHARS = 1024
COMMAND_TIMEOUT_S = 60
BUILD_TIMEOUT_S = 240
COMPATIBILITY = ("Runs Python 3 scripts. Needs LibreOffice (soffice) and one of pypdf, pdfplumber or PyMuPDF "
                 "to make and measure the PDF. Draws SVG figures with cairosvg, rsvg-convert, Inkscape or "
                 "Chrome when present.")
PROMPT_OPENING = "I'm making an exam reference sheet for my exam from this conversation."
PROMPT_QUESTION_RULE = "If a graded exam or quiz question came up, state the rule it tested; do not copy the question."
DASH = re.compile("[\u2013\u2014]")
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]")
INVISIBLE = re.compile("[\u00a0\u2060]")
FLAG = re.compile(r"--[a-z][a-z-]*")
SCRIPT_NAME = re.compile(r"\b(build_sheet|chat_export)\.py")
COMMAND = re.compile(r"python3 scripts/(build_sheet|chat_export)\.py([^`\n#]*)")
PROMPT_BLOCK = re.compile(r"```text\n(.*?)```", re.S)
PRESET_RULE = "largest preset that fits inside it"
PRESET_PAPER = " and prints on the student's paper"
NEVER_DROP = "never drop the key formulas of a topic not marked solid"
SKELETON_LAYOUT = {"body_pt": 10, "line_pt": 11}
# The section-title examples the smart caps rule was settled with; the schema's table must show them all.
CAPS_RULE_EXAMPLES = {"McNemar’s test", "HbA1c levels", "β-galactosidase assay", "Ka/Kb and NaCl",
                      "mM vs μM, α and β", "Cloning"}
CAPS_ROW = re.compile(r"^\| (?!Title as written )(.+?) \| (.+?) \|$")
# Before the student confirms course files may be shared (SKILL.md step 1): what the agent may work from, the
# one place that says this rule wins, and what a dossier's heading 7 is cut down to.
BEFORE_SHARING = ("work only from what the student gives you without them: what they type in their own words, the "
                  "study chats they pick, without attached files (leave out `--attachments` until they confirm), and "
                  "a dossier whose heading 7 (MATERIALS) they cut down to file names before pasting it")
SHARING_WINS = ("this rule wins over every later step and reference that mentions course files, slides, answer keys, "
                "graded work or attachments")
CUT_MATERIALS = "cut heading 7 (MATERIALS) down to the file names"
# A doc line that sends the agent to course files or graded work, and the words that make it wait for the
# student to confirm sharing or hand the check to the student.
SENDS_TO_FILES = re.compile(r"against (?:the |its |their )?(?:course files|course's own materials|slides?|syllabus)"
                            r"|course figure|answer key|graded exam, quiz or problem set|grader's comments"
                            r"|--attachments|the course files and this procedure|its slides|the slide's"
                            r"|in its source", re.I)
WAITS_FOR_SHARING = re.compile(r"may (?:not )?be shared|(?:until|once) (?:they|the student) confirm|own notes"
                               r"|their notes|have the student (?:check|confirm)", re.I)
FILE_PASSAGE_DOCS = {"SKILL.md", "fact-check.md", "figures.md", "dossier-prompt.md", "weak-spots.md"}
SENTENCE_END = re.compile(r"(?<=[.;:])\s+(?=[A-Z(`*-])")
TABLE_KEY = re.compile(r"^\| `(\w+)` \|")
PAPER_ROW = re.compile(r"^\| `([\w-]+)` \| [^|]+ \| ([^|]+) \| ([^|]+) \|$")
PAPER_CELL = re.compile(r"(\d+) columns?, ([\d.]+) pt, about (\d+) lines")
# How figures.md names each SVG renderer, and SKILL.md and format.md each card.
RENDERER_WORDS = {"cairosvg": "cairosvg", "rsvg-convert": "rsvg-convert", "inkscape": "Inkscape",
                  "chrome": "headless Chrome", "libreoffice": "LibreOffice"}
CARD_WORDS = {"index-5x8": "5x8", "index-4x6": "4x6", "index-3x5": "3x5"}
WARNINGS_LEAD = "\nWarnings let the build finish"
# The one inline mark that also works outside text, rows and cells, and where it must not go (content-schema.md).
NEWLINE_RULE = ("the one exception is `\\n`, which also breaks the line in a section title, its tag and an item label",
                "a section's index name, when it comes from the title, shows the break as a space",
                "keep `\\n` out of the banner (`title`, side labels and subtitles, unit names and `short`): the "
                "banner's rows have a fixed height, so a break there hides the text after it")


def ref(name: str) -> Path:
    return REFERENCES / name


def doc_files() -> list:
    return [SKILL_MD, *sorted(REFERENCES.glob("*.md"))]


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def flat(path: Path) -> str:
    """The text in lower case with every run of whitespace collapsed, so phrases match across wraps."""
    return " ".join(read(path).split()).lower()


def section_text(path: Path, heading: str) -> str:
    """The text under `## heading`, up to the next `## ` heading."""
    parts = read(path).split(f"\n## {heading}\n", 1)
    if len(parts) != 2:
        raise AssertionError(f"{path.name} has no '## {heading}' section")
    return parts[1].split("\n## ", 1)[0]


def caps_examples() -> dict:
    """Title as written -> as printed, from the table in the schema's Section titles section."""
    rows = (CAPS_ROW.match(line) for line in section_text(ref("content-schema.md"), "Section titles").splitlines())
    return {m.group(1): m.group(2) for m in rows if m}


def joined(words, last: str = "and") -> str:
    """Words as the docs list them: "a", "a and b", "a, b and c"."""
    words = list(words)
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} {last} {words[-1]}"


def prose_lines(path: Path) -> list:
    """The doc's lines outside ``` blocks, where the examples and the dossier prompt live."""
    out, fenced = [], False
    for line in read(path).splitlines():
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced:
            out.append(line)
    return out


def table_rows_after(path: Path, heading: str) -> list:
    """The rows of the first table after a heading line."""
    parts = read(path).split(f"\n{heading}\n", 1)
    if len(parts) != 2:
        raise AssertionError(f"{path.name} has no '{heading}' heading")
    rows = itertools.dropwhile(lambda line: not line.startswith("|"), parts[1].splitlines())
    return list(itertools.takewhile(lambda line: line.startswith("|"), rows))


def table_keys(path: Path, heading: str) -> tuple:
    """The backticked keys in the first column of the first table after a heading line."""
    return tuple(m.group(1) for m in map(TABLE_KEY.match, table_rows_after(path, heading)) if m)


def paper_table() -> dict:
    """Paper -> (typed cell, handwriting cell), from SKILL.md's Paper sizes table."""
    rows = (PAPER_ROW.match(line) for line in table_rows_after(SKILL_MD, "## Paper sizes"))
    return {m.group(1): (m.group(2), m.group(3)) for m in rows if m and PAPER_CELL.search(m.group(2))}


def warning_bullets(path: Path) -> list:
    """The bullets of the list after the doc's "Warnings let the build finish" line, flattened, in lower case."""
    parts = read(path).split(WARNINGS_LEAD, 1)
    if len(parts) != 2:
        raise AssertionError(f"{path.name} has no warnings list")
    lines = itertools.takewhile(lambda line: line.startswith("- ") or not line.strip(), parts[1].splitlines()[1:])
    return [" ".join(line.split()).lower() for line in lines if line.startswith("- ")]


def template_copy() -> dict:
    """A fresh copy of the content template, safe to change."""
    return json.loads(read(TEMPLATE))


def documented_layout_limits() -> dict:
    """Each layout key with its limits as the schema words them, from the builder's constants."""
    lay = sheet_layout
    return {"body_pt": f"({lay.MIN_BODY_PT:g} to {lay.MAX_BODY_PT:g})",
            "line_pt": f"(at least the body size and at most {lay.MAX_LINE_PT:g})",
            "columns": f"(1 to {lay.MAX_COLUMNS})",
            "margin_in": f"({lay.MIN_MARGIN_IN:.1f} to {lay.MAX_MARGIN_IN:.1f})"}


def frontmatter() -> dict:
    head = read(SKILL_MD).split("---")[1]
    return dict(line.split(": ", 1) for line in head.strip().splitlines())


def dossier_prompt(path: Path) -> str:
    blocks = PROMPT_BLOCK.findall(read(path))
    if len(blocks) != 1:
        raise AssertionError(f"{path.name}: expected one ```text block, found {len(blocks)}")
    return blocks[0]


def run_script(script: str, args: list, cwd: Path, timeout: int = COMMAND_TIMEOUT_S):
    return subprocess.run([sys.executable, "-I", str(SCRIPTS / f"{script}.py"), *args], cwd=str(cwd),
                          capture_output=True, text=True, timeout=timeout)


def script_options(script: str) -> set:
    """The options a script's --help lists, without --help itself."""
    with tempfile.TemporaryDirectory() as d:
        done = run_script(script, ["--help"], Path(d))
    if done.returncode != 0:
        raise AssertionError(f"{script}.py --help failed: {done.stderr}")
    return set(FLAG.findall(done.stdout)) - {"--help"}


def documented_commands(script: str) -> list:
    """The arguments of every `python3 scripts/SCRIPT.py ...` command written in SKILL.md."""
    return [shlex.split(m.group(2)) for m in COMMAND.finditer(read(SKILL_MD)) if m.group(1) == script]


def value_after(args: list, flag: str) -> str:
    return args[args.index(flag) + 1]


def flags_after_script_names(line: str) -> list:
    """(script, flag) for each --flag written after a script's name and before the next one."""
    hits = list(SCRIPT_NAME.finditer(line))
    out = []
    for i, hit in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else len(line)
        out += [(hit.group(1), flag) for flag in FLAG.findall(line[hit.end():end])]
    return out


def flags_after_script_names_in(path: Path) -> list:
    return [pair for line in read(path).splitlines() for pair in flags_after_script_names(line)]


def write_export(folder: Path, count: int, word: str, day: date) -> Path:
    """A small Claude export: `count` chats with `word` in the title, all updated on `day`."""
    stamp = f"{day.isoformat()}T12:00:00Z"
    chats = [{"uuid": f"chat-{n}", "name": f"{word} practice {n}", "created_at": stamp, "updated_at": stamp,
              "chat_messages": [{"sender": "human", "text": f"What is {word}?", "created_at": stamp},
                                {"sender": "assistant", "text": "A rule from the course.", "created_at": stamp}]}
             for n in range(1, count + 1)]
    path = folder / "conversations.json"
    path.write_text(json.dumps(chats), encoding="utf-8")
    return path


class HouseStyle(unittest.TestCase):
    def house_texts(self) -> list:
        texts = [(p.name, read(p)) for p in doc_files() + [TEMPLATE]]
        return texts + ([("README dossier prompt", dossier_prompt(README))] if README.is_file() else [])

    def test_no_em_or_en_dashes_or_emoji_in_any_doc(self):
        for name, text in self.house_texts():
            with self.subTest(doc=name):
                self.assertEqual(DASH.findall(text), [])
                self.assertEqual(EMOJI.findall(text), [])

    def test_invisible_characters_are_written_as_json_escapes(self):
        for path in doc_files():
            with self.subTest(doc=path.name):
                self.assertEqual(INVISIBLE.findall(read(path)), [])
        for path in (ref("content-schema.md"), ref("patterns.md")):
            with self.subTest(doc=path.name):
                self.assertIn("\\u00a0", read(path))
                self.assertIn("|\\u2060", read(path))

    def test_skill_md_stays_under_500_lines(self):
        self.assertLess(len(read(SKILL_MD).splitlines()), MAX_SKILL_LINES)

    def test_frontmatter_keeps_its_name_and_a_valid_description(self):
        meta = frontmatter()
        self.assertEqual(set(meta), {"name", "description", "compatibility"})
        self.assertEqual(meta["name"], "exam-reference-sheet")
        self.assertLessEqual(len(meta["description"]), MAX_DESCRIPTION_CHARS)
        for bad in ("<", ">", ": "):
            self.assertNotIn(bad, meta["description"])

    def test_compatibility_names_the_pdf_readers_and_svg_renderers(self):
        self.assertEqual(frontmatter()["compatibility"], COMPATIBILITY)


class DossierPrompt(unittest.TestCase):
    def test_prompt_names_the_reference_sheet_and_keeps_exam_questions_out(self):
        prompt = dossier_prompt(ref("dossier-prompt.md"))
        self.assertTrue(prompt.startswith(PROMPT_OPENING), prompt[:80])
        self.assertIn(PROMPT_QUESTION_RULE, prompt)

    @unittest.skipUnless(README.is_file(), "the project README is not next to the skill")
    def test_readme_copy_matches_the_reference(self):
        self.assertEqual(dossier_prompt(README), dossier_prompt(ref("dossier-prompt.md")))


class DocumentedFlags(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.options = {s: script_options(s) for s in ("build_sheet", "chat_export")}

    def test_every_flag_after_a_script_name_belongs_to_that_script(self):
        for path in doc_files():
            for script, flag in flags_after_script_names_in(path):
                with self.subTest(doc=path.name, script=script, flag=flag):
                    self.assertIn(flag, self.options[script])

    def test_every_flag_in_the_docs_exists(self):
        known = set().union(*self.options.values())
        for path in doc_files():
            for flag in sorted(set(FLAG.findall(read(path)))):
                with self.subTest(doc=path.name, flag=flag):
                    self.assertIn(flag, known)

    def test_removed_no_embed_fonts_flag_is_not_documented(self):
        for path in doc_files():
            self.assertNotIn("--no-embed-fonts", read(path), path.name)

    def test_files_section_lists_every_option_of_both_scripts(self):
        files = section_text(SKILL_MD, "Files")
        for script, options in self.options.items():
            line = next(x for x in files.splitlines() if f"scripts/{script}.py" in x)
            for flag in sorted(options):
                with self.subTest(script=script, flag=flag):
                    self.assertIn(flag, line)


class DocumentedCommands(unittest.TestCase):
    def test_capacity_commands_run(self):
        commands = [c for c in documented_commands("build_sheet") if "--capacity" in c]
        self.assertGreaterEqual(len(commands), 3, "letter, handwriting and an exam minimum")
        with tempfile.TemporaryDirectory() as d:
            for args in commands:
                done = run_script("build_sheet", args, Path(d))
                with self.subTest(args=args):
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertIn("lines per side", done.stdout)

    def test_min_font_flag_scales_like_the_content_rule(self):
        args = next(c for c in documented_commands("build_sheet") if "--min-font" in c)
        with tempfile.TemporaryDirectory() as d:
            done = run_script("build_sheet", args, Path(d))
        self.assertEqual(done.returncode, 0, done.stderr)
        layout = make_layout(value_after(args, "--capacity"), "typed", None, float(value_after(args, "--min-font")))
        for line in build_sheet.capacity_lines(layout):
            self.assertIn(line, done.stdout.splitlines())

    def test_chat_export_commands_run_on_a_small_export(self):
        commands = documented_commands("chat_export")
        listing = next(c for c in commands if "--list" in c)
        extract = next(c for c in commands if "--ids" in c)
        word = re.split(r"\W", value_after(listing, "--grep"))[0]
        day = date.fromisoformat(value_after(listing, "--since")) + timedelta(days=1)
        count = max(int(n) for n in value_after(extract, "--ids").split(","))
        with tempfile.TemporaryDirectory() as d:
            write_export(Path(d), count, word, day)
            listed = run_script("chat_export", listing, Path(d))
            self.assertEqual(listed.returncode, 0, listed.stderr)
            self.assertIn(f"{word} practice {count}", listed.stdout)
            done = run_script("chat_export", extract, Path(d))
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertTrue((Path(d) / value_after(extract, "--out")).is_file())


def pdf_reader_installed() -> bool:
    return any(importlib.util.find_spec(m) for m in ("pypdf", "pdfplumber", "fitz"))


@unittest.skipUnless(office.find_soffice() and pdf_reader_installed(), "needs LibreOffice and a PDF reader")
class DocumentedBuilds(unittest.TestCase):
    def build(self, content_name: str, raw: dict, folder: Path):
        args = next(c for c in documented_commands("build_sheet") if c and c[0] == content_name)
        (folder / content_name).write_text(json.dumps(raw), encoding="utf-8")
        extra = [] if "--no-previews" in args else ["--no-previews"]
        return run_script("build_sheet", args + extra, folder, BUILD_TIMEOUT_S)

    def test_template_builds_cleanly_with_exit_0(self):
        with tempfile.TemporaryDirectory() as d:
            done = self.build("content.json", json.loads(read(TEMPLATE)), Path(d))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("free lines at the end", done.stdout)
        self.assertNotIn("WARNINGS", done.stdout + done.stderr)

    def test_skeleton_build_reports_the_capacity_of_layout_overrides(self):
        """Step 4's skeleton, for a one-side and a two-side exam: the template with the exam's rules,
        the layout overrides, and only as many sides as the exam allows."""
        template = json.loads(read(TEMPLATE))
        for allowed in (1, 2):
            raw = dict(template, rules=dict(template["rules"], sides_allowed=allowed), layout=SKELETON_LAYOUT,
                       sides=template["sides"][:allowed])
            with self.subTest(sides_allowed=allowed), tempfile.TemporaryDirectory() as d:
                done = self.build("skeleton.json", raw, Path(d))
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                expected = build_sheet.capacity_lines(make_layout("letter", "typed", SKELETON_LAYOUT))
                self.assertIn("\n".join(expected), done.stdout)
                self.assertNotIn("WARNINGS", done.stdout + done.stderr)


class Promises(unittest.TestCase):
    """What the docs must tell the agent, one behavior per test."""

    def assertSays(self, path: Path, *phrases):
        text = flat(path)
        for phrase in phrases:
            with self.subTest(doc=path.name, phrase=phrase):
                self.assertTrue(" ".join(phrase.split()).lower() in text, f"{path.name} does not say: {phrase}")

    def assertNotSays(self, path: Path, *phrases):
        text = flat(path)
        for phrase in phrases:
            with self.subTest(doc=path.name, absent=phrase):
                self.assertFalse(" ".join(phrase.split()).lower() in text, f"{path.name} still says: {phrase}")

    def test_unsure_ai_or_sharing_policy_is_never_guessed(self):
        self.assertSays(SKILL_MD, "AI help and sharing course files are the exceptions",
                        "until the student confirms AI help is allowed, work in integrity mode",
                        "until they confirm course files and graded work may be shared, don't ask for them, "
                        "and work only from what they give you without them", "shared files cannot be unshared",
                        "whether course files and graded work may be shared with an AI tool",
                        "may not be shared with an AI tool, or not yet confirmed", BEFORE_SHARING,
                        "ask for course files and graded work only once the student confirms they may be shared")
        self.assertNotSays(SKILL_MD, "AI help is the exception:", "work only from what they type",
                           "work only from what the student types in their own words")
        self.assertSays(ref("handwriting.md"), "while the student is not sure whether AI help is allowed",
                        "neither this nor whether course files may be shared is a rule to guess",
                        "or the student is not sure it allows sharing", "don't ask for the files until they confirm",
                        "only from what the student gives you without those files: what they type in their own "
                        "words, their study chats without attached files, and a dossier with heading 7 (MATERIALS) "
                        "cut down to file names")
        self.assertNotSays(ref("handwriting.md"), "the one rule not to guess",
                           "only from what the student types in their own words")
        self.assertSays(ref("dossier-prompt.md"), "once the student confirms they may be shared")

    def test_the_sharing_rule_says_it_wins_in_one_place(self):
        """Chats and dossiers are fine before sharing is confirmed, without the files in them, and this one
        rule overrides every step that mentions course files or graded work."""
        self.assertSays(SKILL_MD, SHARING_WINS, "until the student confirms, never ask for them, and the student "
                        "does every check against them, using their own notes",
                        f"until they confirm files may be shared, they first {CUT_MATERIALS}")
        for path in doc_files()[1:]:
            self.assertNotSays(path, "rule wins over")
        self.assertSays(ref("dossier-prompt.md"), f"have them {CUT_MATERIALS} before pasting the answer here",
                        "files to ask for, once the student confirms they may be shared; until then, only their names")

    def test_every_passage_that_needs_course_files_waits_for_sharing(self):
        """Each sentence that sends the agent to course files carries the condition, or a later sentence of its
        paragraph does, so an instruction added after the condition is caught too."""
        docs = doc_files() + ([README] if README.is_file() else [])
        found = [(p.name, line) for p in docs for line in prose_lines(p) if SENDS_TO_FILES.search(line)]
        self.assertLessEqual(FILE_PASSAGE_DOCS, {name for name, _ in found}, "the scan no longer finds them")
        for name, line in found:
            sentences = SENTENCE_END.split(line)
            for at, sentence in enumerate(sentences):
                if SENDS_TO_FILES.search(sentence):
                    with self.subTest(doc=name, sentence=sentence[:90]):
                        self.assertRegex(" ".join(sentences[at:]), WAITS_FOR_SHARING)
        self.assertSays(ref("dossier-prompt.md"), "have the student confirm them against the syllabus",
                        "until the student confirms they may be shared, have the student check it against their notes")
        self.assertSays(ref("weak-spots.md"), "once the student confirms graded work may be shared (SKILL.md step 1); "
                        "until then, don't ask for it", "until graded work may be shared, ask the student what they "
                        "say", "until the student confirms they may be shared, have the student check them against "
                        "their notes")
        self.assertSays(ref("figures.md"), "use a course figure only once the student confirms course files may be "
                        "shared", "a photo of the student's own drawing needs only the diagram rule",
                        "until the student confirms course files may be shared, ask them what it is",
                        "don't ask for the slide: ask them how the course draws it")
        self.assertSays(ref("format.md"), "until the student confirms course files may be shared, the student does "
                        "that check against their own notes")

    def test_one_message_with_the_rules_gets_a_finished_sheet(self):
        self.assertIn("in one shot from a single request", frontmatter()["description"])
        self.assertNotIn("print-ready", frontmatter()["description"])
        self.assertSays(SKILL_MD, "ask in one short message for whatever the request has not already said",
                        "don't ask again: run steps 2 to 9 straight through and deliver",
                        "never open study chats the student has not picked",
                        "when course files may not be shared, the student checks the lines against their own notes",
                        "in a one-message request, put it in the delivery note instead of stopping")
        self.assertSays(SKILL_MD, "leave out `--no-previews` only on the build you expect to be final")

    @unittest.skipUnless(README.is_file(), "the project README is not next to the skill")
    def test_readme_adds_course_files_only_once_sharing_is_allowed(self):
        self.assertSays(README, "add your course files only if your course allows sharing them with an AI tool",
                        f"until you confirm that, {CUT_MATERIALS}")
        self.assertNotSays(README, "with the course files")

    def test_other_paper_sizes_use_the_largest_preset_that_prints_on_the_students_paper(self):
        self.assertSays(SKILL_MD,
                        f"build on the {PRESET_RULE}{PRESET_PAPER}, never a larger one, and tell the student",
                        "legal takes `letter` (A4 also fits inside legal, but it is taller than the letter paper "
                        "most students print on)")
        for path in (ref("content-schema.md"), ref("format.md")):
            self.assertSays(path, PRESET_RULE + PRESET_PAPER, "(legal takes `letter`; see SKILL.md step 1)")
        for path in doc_files():
            text = flat(path)
            for hit in re.finditer(PRESET_RULE, text):
                with self.subTest(doc=path.name, at=hit.start()):
                    self.assertTrue(text[hit.end():].startswith(PRESET_PAPER), text[hit.start():hit.end() + 60])

    def test_skeleton_keeps_only_the_sides_the_exam_allows(self):
        self.assertSays(SKILL_MD, "named `skeleton.json` (keep only as many sides as the exam allows)")
        self.assertIn("keep only as many sides as it allows", json.loads(read(TEMPLATE))["_help"])

    def test_chat_export_reads_only_the_chats_the_student_picks(self):
        self.assertSays(SKILL_MD, "--list --grep", "(dates are UTC)", "confirm which chats to use",
                        "never open, quote or mention a chat they did not pick",
                        "would rather not share their chat history")
        self.assertSays(ref("dossier-prompt.md"), "would rather not share their chat history")

    def test_ledger_ranks_untested_exam_topics(self):
        self.assertSays(SKILL_MD, "topics the exam covers with no graded or chat evidence yet", NEVER_DROP)
        self.assertSays(ref("weak-spots.md"), "## Not yet tested", "no graded or chat evidence yet",
                        "| Not yet tested | its key rules and formulas | 1 to 3 lines |",
                        "solid topics get no line unless space is left", NEVER_DROP)

    def test_never_drop_rule_spares_only_solid_topics(self):
        """A solid topic is also on the exam, so a never-drop rule for every exam topic would clash
        with dropping solid topics from a full card."""
        self.assertSays(ref("weak-spots.md"), "## Solid", "evidence that they know it")
        for path in (SKILL_MD, ref("weak-spots.md")):
            self.assertNotSays(path, "never drop the key formulas of a topic the exam covers")

    def test_budget_covers_exam_minimum_and_layout_overrides(self):
        self.assertSays(SKILL_MD, "--capacity letter --min-font", "the same way `rules.min_font_pt` does",
                        "budget from the capacity lines at the top of its report")

    def test_plain_words_rules_for_quotes_dashes_and_sources(self):
        for path in (SKILL_MD, ref("format.md"), ref("content-schema.md")):
            self.assertSays(path, "no em or en dashes", "curly quotes and apostrophes",
                            "as a prime, as in f'(x); keep straight quotes inside backtick code",
                            "never a question number")

    def test_fit_loop_checks_new_lines_and_never_pads(self):
        self.assertSays(SKILL_MD, "every line you add or reword while fitting", "recompute any new worked example",
                        "take the delivery note's counts from the final table", "move whole sections",
                        "course order still holds", "a bar always stays with its first line",
                        "stop adding", "never pad with generic or unsourced lines", "`layout.body_pt`")
        self.assertSays(ref("fact-check.md"), "added or reworded while fitting", "from the final table")

    def test_exit_codes_match_the_builder(self):
        codes = {"EXIT_OK": "0 built and no side runs over", "EXIT_OVER": "1 built but a side runs over",
                 "EXIT_CONTENT": "2 content or command-line error", "EXIT_OFFICE": "3 LibreOffice or PDF problem",
                 "EXIT_FIGURE": "4 figure problem", "EXIT_INTERNAL": "5 unexpected internal error"}
        self.assertSays(SKILL_MD, "every side's verdict says FULL", *codes.values())
        for name, phrase in codes.items():
            with self.subTest(code=name):
                self.assertEqual(getattr(build_sheet, name), int(phrase.split()[0]))

    def test_exit_3_keeps_the_capacity_lines_and_never_delivers_an_unmeasured_pdf(self):
        self.assertSays(SKILL_MD, "3 LibreOffice or PDF problem", "and the report still prints the capacity lines",
                        "names any `NAME.pdf` left beside it as not measured: never deliver that PDF as fitted",
                        "budget from the capacity lines at the top of its report; a build that stops with exit 3 "
                        "still prints them")

    def test_new_warnings_are_listed(self):
        for path in (SKILL_MD, ref("content-schema.md")):
            self.assertSays(path, "fallback font", "taller than a column can hold", "mark in a label", "unit names",
                            "an unknown key in `layout`, such as `body_size`",
                            "a line break in the banner", "which hides the text after it")

    def test_the_missing_glyph_cap_is_the_builders(self):
        named = sheet_content.GLYPHS_NAMED
        self.assertSays(SKILL_MD, f"(the first {named} are named, the rest counted)")
        self.assertSays(ref("content-schema.md"), f"the first {named} are named one by one and the rest are counted")
        for path in doc_files():
            for number in re.findall(r"the first (\d+) are named", flat(path)):
                with self.subTest(doc=path.name, number=number):
                    self.assertEqual(int(number), named)

    def test_unknown_layout_keys_warn_but_notes_do_not(self):
        self.assertSays(ref("content-schema.md"), "in `rules` and `layout`, any other unknown key also gets a warning",
                        "any other key, such as a misspelled `body_size`, is ignored with a warning that names "
                        "these four", "only notes, in keys that start with `_`, pass without one",
                        "a `line_pt` of 40, is an error that names the key")

    def test_a_misspelled_rule_is_flagged_as_a_rule_not_applied(self):
        self.assertSays(ref("content-schema.md"), "a misspelled rule means that exam rule is not applied",
                        "an unknown key in `rules`, such as `sides` for `sides_allowed`",
                        "any other key in `rules`, such as `sides` or `min_font`, gets a warning that the exam rule "
                        "it was meant to set is not applied")
        self.assertSays(SKILL_MD, "an unknown key in `rules`", "that exam rule is NOT applied")
        self.assertEqual(table_keys(ref("content-schema.md"), "### `rules`"), sheet_content.RULE_KEYS)

    def test_an_unknown_top_level_key_warns_and_the_rules_inside_it_are_not_applied(self):
        rules = joined((f"`{key}`" for key in sheet_content.RULE_KEYS), "or")
        ignored = "an unknown top-level key, such as `rule` for `rules`, which the build ignores"
        not_applied = f"when its value holds exam rules ({rules}), the warning says those exam rules are NOT applied"
        self.assertSays(SKILL_MD, ignored, not_applied)
        self.assertSays(ref("content-schema.md"), ignored, not_applied,
                        "at the top level and in `rules` and `layout`, any other unknown key also gets a warning",
                        f"an unknown top-level key whose value holds exam rules ({rules}), such as `rule` for "
                        "`rules`, gets a warning that those exam rules are NOT applied")
        self.assertEqual(table_keys(ref("content-schema.md"), "## Top level"), sheet_content.TOP_KEYS)

    def test_the_warnings_that_drop_exam_rules_print_first(self):
        for path in (SKILL_MD, ref("content-schema.md")):
            bullets = warning_bullets(path)
            with self.subTest(doc=path.name):
                self.assertTrue(bullets[0].startswith("- an unknown top-level key"), bullets[0])
                self.assertTrue(bullets[1].startswith("- an unknown key in `rules`"), bullets[1])
        self.assertSays(SKILL_MD, "the report prints the first two kinds ahead of every other warning, because a "
                        "misspelled key can drop an exam rule, so fix those keys before anything else")
        self.assertSays(ref("content-schema.md"), "a build's report prints the first two kinds ahead of every other "
                        "warning", "a build's report prints the top-level and `rules` key warnings first, ahead of "
                        "every other warning")

    def test_no_sharing_means_no_course_files_in_the_fact_check_or_the_chat_export(self):
        self.assertSays(SKILL_MD, "leave out `--attachments` until they confirm",
                        "the student checks each line against their own notes",
                        "each claim must be found in the source it cites, by you or by the student in their notes",
                        "fix or cut what neither of you can find",
                        "has it checked against the course files or the student's own notes",
                        "find it in its source (until the student confirms course files may be shared, they find it "
                        "in their own notes), recompute any new worked example")
        self.assertNotSays(SKILL_MD, "fix or cut what you cannot find")
        fact_check = ref("fact-check.md")
        self.assertSays(fact_check, "until the student confirms course files may be shared with an AI tool (SKILL.md "
                        "step 1), never ask for them: the student does every check below that needs them, using "
                        "their own notes, and each row's result comes from their answer",
                        "you still recompute every worked example and do steps 5 and 6 yourself",
                        "the course files (only once the student confirms they may be shared) and this procedure")
        self.assertEqual(flat(fact_check).count("the student does this step against their own notes"), 2,
                         "steps 1 and 4 each fall to the student")

    def test_attachments_flag_says_which_exports_carry_file_text(self):
        self.assertSays(SKILL_MD, "`--attachments` adds the text of attached files (Claude exports; ChatGPT exports "
                        "only name them), only once the student confirms files may be shared")

    def test_chat_export_output_is_described_not_quoted(self):
        """The chat reader's wording can change, so the docs describe its signals instead of quoting them."""
        self.assertSays(ref("weak-spots.md"), "lists two kinds of confusion signal: places where the student said "
                        "they were stuck", "places where the assistant opened its reply by correcting them")
        for path in doc_files():
            self.assertNotSays(path, '"asked"', '"corrected after"', "add --attachments to include it",
                               "check each against the course files before it shapes the sheet")

    def test_cards_name_what_they_leave_out_of_the_banner(self):
        self.assertEqual([name for name, preset in PRESETS.items() if preset.row2], ["letter", "a4"])
        no_legend = joined(CARD_WORDS[name] for name, preset in PRESETS.items() if not preset.legend)
        self.assertSays(SKILL_MD, "letter and a4 carry a section index in the banner; cards leave it out to save "
                        f"space, and {no_legend} cards leave out the legend too")
        self.assertSays(ref("format.md"),
                        f"one per unit whose `legend` is true; {no_legend} cards leave the legend out")

    def test_handwriting_master_columns_match_the_layouts(self):
        columns = {name: make_layout(name, "handwriting").preset.columns for name in PRESETS}
        self.assertEqual(set(columns.values()), {1, 2})
        phrase = f"two columns (one on a {joined(CARD_WORDS[name] for name, n in columns.items() if n == 1)} card)"
        self.assertSays(SKILL_MD, f"a larger master, in {phrase}")
        self.assertSays(ref("handwriting.md"), phrase)
        self.assertNotSays(SKILL_MD, "two-column master")

    def test_paper_table_matches_the_layouts(self):
        rows = paper_table()
        self.assertEqual(set(rows), set(PRESETS))
        for paper, cells in rows.items():
            for mode, cell in zip(sheet_layout.MODES, cells):
                lay = make_layout(paper, mode)
                with self.subTest(paper=paper, mode=mode):
                    found = PAPER_CELL.search(cell)
                    self.assertIsNotNone(found, cell)
                    self.assertEqual((int(found.group(1)), float(found.group(2)), int(found.group(3))),
                                     (lay.preset.columns, lay.body_pt, int(lay.lines_per_column) * lay.preset.columns))

    def test_the_files_list_names_every_script_folder(self):
        for folder in sorted(p.name for p in SCRIPTS.iterdir() if p.is_dir() and p.name != "__pycache__"):
            with self.subTest(folder=folder):
                self.assertSays(SKILL_MD, f"`scripts/{folder}/`")

    def test_card_printing_is_explained(self):
        self.assertSays(SKILL_MD, "card stock", "by hand for side 2", "short edge", "trim", "ruler")

    def test_outputs_go_to_a_working_folder(self):
        self.assertSays(SKILL_MD, "## Where files go", "full path", "read-only", "/mnt/user-data/outputs/")

    def test_schema_states_field_types_caps_widths_and_colbreaks(self):
        self.assertSays(ref("content-schema.md"), '"caps": false', "keeps its case", "numbers print as written",
                        "0 < width ≤ 1", "labels print exactly as typed", "two in a row leave an empty column",
                        "must be strings", '"9pt"', "∪ ∩ ∈ ∉ ⊂ ⊆ ≡ ∝ ≅ ∀ ∃ ∧ ∨ ⇔")

    def test_schema_states_the_flag_and_side_label_rules(self):
        self.assertSays(ref("content-schema.md"),
                        "`caps`, `head`, `plain` and `keep_lines` on a block, and `legend` on a unit, must be "
                        "`true` or `false` when present", 'a string such as `"no"` is an error that names the field',
                        "a flag such as `head` that is not true or false",
                        "labels that differ only in case, spacing or punctuation, such as `SIDE 1` and `Side-1`",
                        "side labels that are the same apart from case, spacing or punctuation",
                        "a `layout` value that is not a number or is out of range")

    def test_smart_caps_work_per_run(self):
        self.assertSays(ref("content-schema.md"), "(see Section titles below)",
                        "runs of letters, digits and apostrophes (' or ’)",
                        "a space, hyphen, slash or any other character ends a run",
                        "keeps its case when its letters have a capital after the first letter",
                        "(pH, mM, cDNA, DNase, McNemar’s, HbA1c) or include a Greek letter (μM, α)",
                        "and it also contains a lowercase or Greek letter",
                        "only the letters before an apostrophe inside a run decide, so McNemar’s keeps its case "
                        "and DNA’s still prints DNA’S",
                        "every other run prints in capitals", '`"caps": false` prints the title exactly as written')
        self.assertSays(ref("format.md"), "runs of letters, digits and apostrophes",
                        "a space, hyphen, slash or any other character ends a run",
                        "β-galactosidase prints β-GALACTOSIDASE", "`content-schema.md` has the full rule")
        self.assertNotSays(ref("content-schema.md"), "a word with a capital after its first letter")
        self.assertNotSays(ref("format.md"), "words whose case carries meaning")

    def test_smart_caps_examples_print_as_the_builder_prints_them(self):
        examples = caps_examples()
        self.assertLessEqual(CAPS_RULE_EXAMPLES, set(examples), "the schema's table lacks a settled example")
        for title, printed in examples.items():
            with self.subTest(title=title):
                self.assertEqual(docx_body.display_title(title), printed)

    def test_figures_doc_covers_bans_height_root_size_and_file_names(self):
        self.assertSays(ref("figures.md"), "bans printed diagrams", "taller than a column can hold",
                        "root `<svg>` element", "same file name in different folders",
                        "on a one-column card the side's first section bar stays above the figure",
                        "so a long title that wraps leaves less room, and the build counts its lines")

    def test_figures_doc_gives_the_builders_renderer_order(self):
        with mock.patch.object(figures.platform, "system", return_value="Linux"):
            usual = [RENDERER_WORDS[name] for name, _ in figures.renderers()]
        with mock.patch.object(figures.platform, "system", return_value="Darwin"):
            mac = [RENDERER_WORDS[name] for name, _ in figures.renderers()]
        self.assertEqual(mac[1:], [word for word in usual if word != mac[0]], "a Mac only moves one renderer up")
        self.assertSays(ref("figures.md"),
                        f"trying {', '.join(usual[:-1])} and then {usual[-1]}; on a Mac, {mac[0]} goes first")


class SchemaExamples(unittest.TestCase):
    """The schema's own examples of errors, warnings and limits do what it says, tried on the template."""

    def parse(self, raw: dict):
        return parse_sheet(raw, TEMPLATE.parent)

    def assertContentError(self, raw: dict, place: str):
        with self.assertRaises(ContentError) as ctx:
            self.parse(raw)
        self.assertIn(place, str(ctx.exception))

    def test_template_parses_without_warnings(self):
        self.assertEqual(self.parse(template_copy()).warnings, ())

    def test_a_flag_written_as_a_string_is_an_error_that_names_it(self):
        table = template_copy()
        table["sides"][0]["blocks"][1]["head"] = "no"
        self.assertContentError(table, "sides[0].blocks[1].head")
        unit = template_copy()
        unit["units"][0]["legend"] = "no"
        self.assertContentError(unit, "units[0].legend")

    def test_side_labels_that_differ_only_in_case_or_punctuation_are_an_error(self):
        raw = template_copy()
        raw["sides"][1]["label"] = "Side-1"
        self.assertContentError(raw, "sides[1].label")

    def test_an_unknown_top_level_key_is_ignored_and_says_when_exam_rules_are_lost(self):
        """The schema's example, `rule` for `rules`: ignored with its exam rules NOT applied. Any other
        unknown key is only ignored, and a note is silent."""
        misspelled = {("rule" if key == "rules" else key): value for key, value in template_copy().items()}
        lost = self.parse(misspelled).warnings
        self.assertEqual(len(lost), 1, lost)
        self.assertTrue(lost[0].startswith("rule: "), lost)
        self.assertIn("ignored", lost[0])
        self.assertIn("NOT applied", lost[0])
        ignored = self.parse(dict(template_copy(), notes="a note", _note="a note")).warnings
        self.assertEqual(len(ignored), 1, ignored)
        self.assertTrue(ignored[0].startswith("notes: "), ignored)
        self.assertIn("ignored", ignored[0])
        self.assertNotIn("NOT applied", ignored[0])

    def test_a_line_break_works_in_a_title_tag_and_label_but_the_banner_hides_it(self):
        """The one exception to the marks rule: a typed line break breaks the line in a section title, its tag
        and an item label, with no warning, and an index name taken from the title shows it as a space. Every
        banner row has a fixed height, which is why a break there hides the text after it."""
        schema = flat(ref("content-schema.md"))
        for phrase in NEWLINE_RULE:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, schema)
        raw = template_copy()
        bar, item = raw["sides"][0]["blocks"][2:4]
        bar.update(title="First\nsecond", tag="L1\nL2")
        del bar["short"]
        item["label"] = "Lab\nel"
        sheet = self.parse(raw)
        self.assertEqual(sheet.warnings, ())
        self.assertEqual(sheet_content.sections(sheet)[1]["short"], "First second")
        body = docx_body.Body(make_layout("letter"))
        body.section(2, bar["title"], bar["tag"], "FFFFFF", "000000")
        body.item(item["label"], item["text"])
        for first_line in ("FIRST", "L1", "Lab"):
            self.assertIn(f"{first_line}</w:t><w:br/>", "".join(body.parts))
        banner = docx_package.banner(docx_body.Body(make_layout("letter")), sheet, 0, [])
        heights = re.findall(r"<w:trHeight [^>]*>", banner)
        self.assertTrue(heights and all('w:hRule="exact"' in height for height in heights), heights)

    def test_an_unknown_layout_key_warns_with_the_keys_it_takes_but_a_note_does_not(self):
        sheet = self.parse(dict(template_copy(), layout={"body_size": 10, "_why": "a note"}))
        self.assertEqual(len(sheet.warnings), 1, sheet.warnings)
        for key in ("body_size", *sheet_layout.LAYOUT_KEYS):
            self.assertIn(key, sheet.warnings[0])

    def test_layout_keys_and_limits_match_the_builder(self):
        limits = documented_layout_limits()
        self.assertEqual(tuple(limits), sheet_layout.LAYOUT_KEYS)
        schema = read(ref("content-schema.md"))
        for key, words in limits.items():
            with self.subTest(key=key):
                self.assertIn(f"`{key}` {words}", schema)
        keys = sheet_layout.LAYOUT_KEYS
        listed = ", ".join(f"`{key}`" for key in keys[:-1]) + f" and `{keys[-1]}`"
        self.assertIn(f"can override only {listed}", read(SKILL_MD))
        with self.assertRaises(LayoutError) as ctx:
            make_layout("letter", "typed", {"line_pt": 40})
        self.assertIn("line_pt", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
