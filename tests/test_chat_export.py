"""chat_export.py and its chats package: ChatGPT and Claude exports, filters, signals, limits. Run from skill/tests:
python3 -I -m unittest -v"""
import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "exam-reference-sheet" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import chat_export as ce  # noqa: E402
from chats import formats, loading, render, signals, writing  # noqa: E402

UTC = timezone.utc
ROW = re.compile(r"^\s*(\d+)\s+(\d{4}-\d{2}-\d{2}|no date)\s+\d+ msgs?\s+(?:ChatGPT|Claude)\s+(\S.*)$")
CUT_NOTE = r"\n\[… ([\d,]+) more characters cut\]\n"
PARTIAL_NOTE = re.compile(r"\[… (?![\d,]+ more characters cut\]|rest of this message cut\])")
FILE_LINE = re.compile(r"^> attachment quiz\d+\.pdf(?::|, [\d,]+ characters, left out; --attachments adds it once the "
                       r"student confirms files may be shared)$")
IS_ROOT = hasattr(os, "geteuid") and os.geteuid() == 0
SCRIPT_TIMEOUT_S = 60
TOO_LONG_NAME = "a" * 300  # over the 255-character limit for one file name
DEEP = 100_000  # levels of nesting: too deep for str() to print, and for older json to read
DEEPER = 10 * DEEP  # too deep for the newer json that reads DEEP, which stops by 300,000 levels
NOT_BEFORE_SHARING = ("add --attachments", "course files", "run --list", "drop a filter")
NO_CHATS = "No conversations with messages in this export.\n"


def gpt_node(nid, parent, role, parts, t, children=(), **extra):
    content = {"content_type": extra.pop("ctype", "text"), "parts": parts}
    if "text" in extra:  # code messages keep their text in content.text, not parts
        content = {"content_type": content["content_type"], "language": "json", "text": extra.pop("text")}
    msg = None if role is None else {
        "author": {"role": role}, "create_time": t, "recipient": extra.pop("recipient", "all"),
        "content": content, "metadata": extra.pop("meta", {})}
    return nid, {"id": nid, "message": msg, "parent": parent, "children": list(children)}


def gpt_chat():
    """Root -> system (hidden) -> user q1 -> two answers (regenerated); current branch is the second."""
    nodes = dict([
        gpt_node("root", None, None, [], None, ["sys"]),
        gpt_node("sys", "root", "system", ["You are ChatGPT"], 1.0, ["u1"], meta={"is_visually_hidden_from_conversation": True}),
        gpt_node("u1", "sys", "user", ["I don't understand the difference between a p-value and alpha"], 1_700_000_000, ["a1", "a2"]),
        gpt_node("a1", "u1", "assistant", ["OLD BRANCH answer"], 1_700_000_010),
        gpt_node("a2", "u1", "assistant", ["A p-value is computed; alpha is chosen first."], 1_700_000_020, ["th"]),
        gpt_node("th", "a2", "assistant", ["private reasoning"], 1_700_000_030, ["u2"], ctype="thoughts"),
        gpt_node("u2", "th", "user", ["So p = 0.03 means H0 is false?",
                                      {"content_type": "image_asset_pointer", "asset_pointer": "file-service://file-AbC"}],
                 1_700_000_040, ["tool"], ctype="multimodal_text"),
        gpt_node("tool", "u2", "assistant", ["print(1)"], 1_700_000_050, ["a3"], recipient="python", ctype="code"),
        gpt_node("a3", "tool", "assistant", ["Not quite: a p-value is never the probability H0 is true."], 1_700_000_060),
    ])
    return {"title": "Hypothesis tests", "create_time": 1_700_000_000, "update_time": 1_700_000_060,
            "mapping": nodes, "current_node": "a3", "conversation_id": "gpt-1"}


def gpt_linear(turns, title="Linear", cid="g-lin", t0=1_764_500_000):
    """A one-branch ChatGPT conversation from (role, parts, extra) turns; current_node is the last."""
    nodes, prev = [gpt_node("root", None, None, [], None)], "root"
    for i, (role, parts, extra) in enumerate(turns):
        nodes.append(gpt_node(f"n{i}", prev, role, parts, t0 + 10 * i, **dict(extra)))
        prev = f"n{i}"
    mapping = dict(nodes)
    for nid, node in mapping.items():
        if node["parent"]:
            mapping[node["parent"]]["children"].append(nid)
    return {"title": title, "create_time": t0, "update_time": t0 + 10 * len(turns), "mapping": mapping,
            "current_node": prev, "conversation_id": cid}


def claude_chat(uuid="cl-1", day="2026-12-01"):
    return {"uuid": uuid, "name": "Logistic odds", "created_at": f"{day}T10:00:00Z", "updated_at": f"{day}T11:00:00.5Z",
            "chat_messages": [
                {"sender": "human", "text": "fallback", "created_at": f"{day}T10:00:00Z",
                 "content": [{"type": "text", "text": "Why is e^b1 a factor on the odds?"}],
                 "attachments": [{"file_name": "slides.pdf", "extracted_content": "Lecture 9 odds ratio"}]},
                {"sender": "assistant", "text": "", "created_at": f"{day}T10:00:05Z",
                 "content": [{"type": "thinking", "thinking": "secret"}, {"type": "text", "text": "Because log-odds are linear."}]},
                {"sender": "human", "text": "", "content": [], "created_at": f"{day}T10:01:00Z"}]}


def claude_simple(uuid, name, pairs, day="2026-12-01"):
    """A Claude conversation from (sender, text) pairs, one minute apart."""
    msgs = [{"sender": s, "text": t, "content": [], "created_at": f"{day}T10:{i // 60:02d}:{i % 60:02d}Z"}
            for i, (s, t) in enumerate(pairs)]
    return {"uuid": uuid, "name": name, "created_at": f"{day}T10:00:00Z", "updated_at": f"{day}T11:00:00Z",
            "chat_messages": msgs}


def write_zip(folder: Path, payload, extra=None) -> Path:
    path = folder / "export.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("conversations.json", json.dumps(payload))
        z.writestr("user.json", json.dumps({"email": "x"}))
        for name, body in (extra or {}).items():
            z.writestr(name, body)
    return path


def run_main(argv):
    """(exit code, stdout, stderr) of chat_export.main; argparse errors and --help count as exits."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = ce.main([str(a) for a in argv])
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def run_main_strict_console(argv):
    """main with a strict UTF-8 stdout, like a real terminal; returns (code, stdout, stderr)."""
    raw, err = io.BytesIO(), io.StringIO()
    out = io.TextIOWrapper(raw, encoding="utf-8")
    with redirect_stdout(out), redirect_stderr(err):
        code = ce.main([str(a) for a in argv])
    out.flush()
    return code, raw.getvalue().decode("utf-8"), err.getvalue()


def run_script(argv, cwd, stdout=subprocess.PIPE):
    """chat_export.py run the way the docs run it: python3 -I, from a folder of its own."""
    return subprocess.run([sys.executable, "-I", str(SCRIPTS / "chat_export.py"), *map(str, argv)], cwd=str(cwd),
                          stdout=stdout, stderr=subprocess.PIPE, text=True, timeout=SCRIPT_TIMEOUT_S)


def case_insensitive(folder: Path) -> bool:
    """True when the disk under folder ignores letter case in file names (the macOS default)."""
    probe = folder / "case-probe"
    probe.write_text("")
    try:
        return (folder / "CASE-PROBE").exists()
    finally:
        probe.unlink()


def cut_note(text, who):
    """(the text shown, the count in its note) for the cut-down message of who in a written file."""
    found = re.search(r"\*\*" + who + r"\*\* \(\d{4}-\d\d-\d\d\): (.*)" + CUT_NOTE, text, re.S)
    return found.group(1), int(found.group(2).replace(",", ""))


def one_chat(*messages):
    """An undated Chat from (role, text) pairs."""
    return formats.Chat("Claude", "x", "t", None, None, tuple(formats.Message(r, t, None) for r, t in messages))


def asked(text):
    """The "asked" signal line for one student message, or None."""
    lines = [s for s in signals.signals([(1, one_chat(("student", text)))]) if " asked: " in s]
    return lines[0] if lines else None


def corrected(student, reply, user_only=False):
    """The "corrected after" signal line for a student message and the reply, or None."""
    chat = one_chat(("student", student), ("assistant", reply))
    lines = [s for s in signals.signals([(1, chat)], user_only=user_only) if " corrected after: " in s]
    return lines[0] if lines else None


def list_rows(stdout):
    """(number, title) for each row of a --list printout."""
    rows = [ROW.match(line) for line in stdout.splitlines()]
    return [(int(m.group(1)), m.group(3).strip()) for m in rows if m]


def json_reads(text):
    """True when this Python's json reads text; newer versions read nesting that older ones stop at."""
    try:
        json.loads(text)
    except RecursionError:
        return False
    return True


def nested(levels):
    """A list inside a list, levels deep, built without recursion."""
    value = []
    for _ in range(levels):
        value = [value]
    return value


def graded_quiz(words, *sizes):
    """For render.render: a chat whose newest message, the student's words with graded files of these sizes
    attached, follows a reply; then an older chat. When that message is cut down, the earlier-cut marker and
    the left-out note use the room set aside for them, so the file is as long as it ever gets."""
    when = datetime(2026, 12, 1, tzinfo=UTC)
    files = tuple((f"quiz{k}.pdf", "Quiz text. " * (size // 11)) for k, size in enumerate(sizes))
    first = formats.Chat("Claude", "a", "Graded quiz", when, when, (
        formats.Message("assistant", "Here is the rule.", when), formats.Message("student", words, when, files)))
    older = formats.Chat("Claude", "b", "Older chat", when, when, (formats.Message("student", "hi", when),))
    return [(1, first), (2, older)]


def render_capped(picked, cap, attachments=True):
    args = SimpleNamespace(max_chars=cap, user_only=False, attachments=attachments)
    return render.render(picked, len(picked), args).text


class ChatGPTExport(unittest.TestCase):
    def test_follows_current_branch_and_skips_hidden_thoughts_and_tool_calls(self):
        chat = formats.chats_from([[gpt_chat()]])[0]
        texts = [m.text for m in chat.messages]
        self.assertEqual(len(texts), 4)
        self.assertNotIn("OLD BRANCH answer", texts)
        self.assertFalse(any("private reasoning" in t or "You are ChatGPT" in t or "print(1)" in t for t in texts))
        self.assertIn("[image file-AbC]", texts[2])
        self.assertEqual([m.role for m in chat.messages], ["student", "assistant", "student", "assistant"])

    def test_missing_current_node_falls_back_to_latest_leaf(self):
        c = gpt_chat()
        c["current_node"] = "gone"
        texts = [m.text for m in formats.chats_from([[c]])[0].messages]
        self.assertTrue(texts[-1].startswith("Not quite"))

    def test_parent_cycle_does_not_hang(self):
        c = gpt_chat()
        c["mapping"]["root"]["parent"] = "a3"
        self.assertTrue(formats.chats_from([[c]])[0].messages)

    def test_upload_names_become_attachment_lines(self):
        files = {"meta": {"attachments": [{"id": "file-1", "name": "Midterm2_graded.pdf", "mime_type": "application/pdf"}]}}
        photo = {"meta": {"attachments": [{"id": "file-2", "name": "IMG_2041.jpeg"}]}}
        g = gpt_linear([("user", ["why did I lose points here?"], files), ("assistant", ["On part 3..."], {}),
                        ("user", [""], photo)])
        msgs = formats.chats_from([[g]])[0].messages
        self.assertEqual(msgs[0].attachments, (("Midterm2_graded.pdf", ""),))
        self.assertEqual(msgs[2].attachments, (("IMG_2041.jpeg", ""),))  # an upload alone still counts
        with tempfile.TemporaryDirectory() as d:
            z, out = write_zip(Path(d), [g]), Path(d) / "o.md"
            run_main([z, "--out", out])
            self.assertIn("> attachment Midterm2_graded.pdf\n", out.read_text())

    def test_canvas_document_is_kept_with_or_without_a_recipient(self):
        doc = json.dumps({"name": "lac_guide", "type": "document", "content": "lac operon: OFF when glucose is high"})
        for recipient in ("canmore.create_textdoc", None, "absent"):
            with self.subTest(recipient=recipient):
                g = gpt_linear([("user", ["make me a study guide in canvas"], {}),
                                ("assistant", [], {"ctype": "code", "text": doc, "recipient": recipient}),
                                ("assistant", ["I made a study guide in the canvas."], {})])
                if recipient == "absent":  # 2026 exports leave recipient out
                    del g["mapping"]["n1"]["message"]["recipient"]
                msgs = formats.chats_from([[g]])[0].messages
                self.assertEqual(msgs[1].text, "[canvas] lac operon: OFF when glucose is high")
                self.assertEqual(msgs[1].role, "assistant")

    def test_code_that_is_not_a_canvas_document_is_still_left_out(self):
        g = gpt_linear([("user", ["run it"], {}),
                        ("assistant", [], {"ctype": "code", "text": "import scipy", "recipient": "python"}),
                        ("assistant", [], {"ctype": "code", "text": '{"updates": [{"pattern": "a"}]}'}),
                        ("assistant", ["Done."], {})])
        self.assertEqual([m.text for m in formats.chats_from([[g]])[0].messages], ["run it", "Done."])

    def test_long_canvas_is_clipped_like_other_assistant_text(self):
        doc = json.dumps({"name": "guide", "type": "document", "content": "x" * (render.MAX_ASSISTANT_CHARS + 500)})
        g = gpt_linear([("user", ["guide please"], {}), ("assistant", [], {"ctype": "code", "text": doc})])
        with tempfile.TemporaryDirectory() as d:
            z, out = write_zip(Path(d), [g]), Path(d) / "o.md"
            run_main([z, "--out", out])
            text = out.read_text()
            self.assertIn("[canvas] xxx", text)
            self.assertIn("more characters cut]", text)
            self.assertNotIn("x" * (render.MAX_ASSISTANT_CHARS + 1), text)

    def test_null_recipient_counts_as_all(self):
        g = gpt_linear([("user", ["why is alpha fixed?"], {}), ("assistant", ["Because it is chosen first."], {"recipient": None})])
        self.assertEqual([m.role for m in formats.chats_from([[g]])[0].messages], ["student", "assistant"])


class ClaudeExport(unittest.TestCase):
    def test_text_blocks_only_and_attachments(self):
        chat = formats.chats_from([[claude_chat()]])[0]
        self.assertEqual(chat.source, "Claude")
        self.assertEqual(chat.messages[0].text, "Why is e^b1 a factor on the odds?")
        self.assertEqual(chat.messages[1].text, "Because log-odds are linear.")
        self.assertEqual(chat.messages[0].attachments, (("slides.pdf", "Lecture 9 odds ratio"),))
        self.assertEqual(len(chat.messages), 2)  # the empty third message is dropped

    def test_attachment_text_only_with_flag(self):
        with tempfile.TemporaryDirectory() as d:
            z = write_zip(Path(d), [claude_chat()])
            out = Path(d) / "o.md"
            run_main([z, "--out", out])
            self.assertIn("\n> attachment slides.pdf, 20 characters, left out; --attachments adds it once the "
                          "student confirms files may be shared\n", out.read_text())
            run_main([z, "--out", out, "--attachments"])
            self.assertIn("> Lecture 9 odds ratio", out.read_text())

    def test_artifact_content_is_kept_and_edits_without_content_are_not(self):
        c = claude_chat()
        c["chat_messages"][1]["content"] += [
            {"type": "tool_use", "name": "artifacts", "input": {"command": "create", "id": "g", "title": "Lac guide",
                                                                 "content": "ARTIFACT: lac operon OFF when glucose high"}},
            {"type": "tool_use", "name": "artifacts", "input": {"command": "update", "id": "g", "old_str": "a", "new_str": "b"}},
            {"type": "tool_use", "name": "web_search", "input": {"query": "lac operon", "content": "SEARCH"}}]
        text = formats.chats_from([[c]])[0].messages[1].text
        self.assertEqual(text, "Because log-odds are linear.\n[artifact] ARTIFACT: lac operon OFF when glucose high")

    def test_null_text_block_is_ignored(self):
        c = claude_chat()
        c["chat_messages"][0]["content"] = [{"type": "text", "text": None}, {"type": "text", "text": "kept"}]
        self.assertEqual(formats.chats_from([[c]])[0].messages[0].text, "kept")

    def test_fractional_seconds_parse_on_every_python(self):
        chat = formats.chats_from([[claude_chat()]])[0]  # updated_at ends T11:00:00.5Z
        self.assertEqual(chat.updated, datetime(2026, 12, 1, 11, 0, 0, 500_000, tzinfo=UTC))


class Loading(unittest.TestCase):
    def test_zip_folder_and_file_give_the_same_chats(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            z = write_zip(d, [gpt_chat(), claude_chat()])
            (d / "unzipped").mkdir()
            (d / "unzipped" / "conversations.json").write_text(json.dumps([gpt_chat(), claude_chat()]))
            from_zip = formats.chats_from(loading.load_raw(z))
            from_dir = formats.chats_from(loading.load_raw(d / "unzipped"))
            from_file = formats.chats_from(loading.load_raw(d / "unzipped" / "conversations.json"))
            self.assertEqual([c.id for c in from_zip], [c.id for c in from_dir])
            self.assertEqual([c.id for c in from_zip], [c.id for c in from_file])
            self.assertEqual([c.id for c in from_zip], ["cl-1", "gpt-1"])  # newest first

    def test_zip_without_conversations_is_a_clear_error(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "other.zip"
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("notes.txt", "hi")
            code, _, err = run_main([path, "--list"])
            self.assertEqual(code, 2)
            self.assertIn("no conversations.json", err)

    def test_bad_json_is_a_clear_error(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "conversations.json"
            path.write_text("{not json")
            code, _, err = run_main([path, "--list"])
            self.assertEqual(code, 2)
            self.assertIn("not valid JSON", err)

    def test_json_nested_too_deep_is_a_clear_error_or_is_read(self):
        """Older json stops at DEEP levels; newer json reads DEEP and stops at DEEPER. A file too deep for this
        Python's json is refused, never read as an export with no chats."""
        for levels in (DEEP, DEEPER):
            deep = "[" * levels + "]" * levels
            with self.subTest(levels=levels), tempfile.TemporaryDirectory() as d:
                path = Path(d) / "conversations.json"
                path.write_text(deep)
                code, out, err = run_main([path, "--list"])
                if json_reads(deep):  # there is no conversation in it
                    self.assertEqual((code, out, err), (0, NO_CHATS, ""))
                else:  # json stops at its recursion or stack limit
                    self.assertEqual((code, out), (2, ""))
                    self.assertTrue(err.startswith("ERROR conversations.json is not valid JSON ("), err)

    def test_a_value_nested_too_deep_to_print_skips_only_its_conversation(self):
        """Where json reads the export, str() of the deep title then runs until the stack overflows, a second or
        two, so one case goes through the command line; elsewhere the parser gets each deep value directly."""
        raw = json.dumps([claude_chat("ok"), {"uuid": "t", "name": "@", "chat_messages": []}])
        raw = raw.replace('"@"', "[" * DEEP + "]" * DEEP)
        if json_reads(raw):
            with tempfile.TemporaryDirectory() as d:
                path = Path(d) / "conversations.json"
                path.write_text(raw)
                code, out, err = run_main([path, "--list"])
            self.assertEqual((code, list_rows(out), err), (0, [(1, "Logistic odds")],
                                                           "NOTE skipped 1 unreadable conversation\n"))
            return
        title, file_name, kind = claude_chat("title"), claude_chat("file"), gpt_chat()
        title["name"] = file_name["chat_messages"][0]["attachments"][0]["file_name"] = nested(DEEP)
        kind["mapping"]["u1"]["message"]["content"]["content_type"] = nested(DEEP)
        for bad in (title, file_name, kind):
            with self.subTest(chat=bad.get("uuid", "content_type")):
                chats, skipped = formats.parse_chats([[bad, claude_chat("ok")]])
                self.assertEqual(([c.id for c in chats], skipped), (["ok"], 1))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no named pipes on this system")
    def test_a_folder_export_whose_conversations_json_is_a_pipe_is_refused_without_waiting(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / "export"
            folder.mkdir()
            os.mkfifo(str(folder / "conversations.json"))
            done = run_script([folder, "--list"], d)  # a separate process, so a read that waits hits the timeout
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(done.stderr, f"ERROR {folder / 'conversations.json'} is not a file; pass the export .zip, "
                                      "its folder or conversations.json\n")

    def test_a_path_that_is_not_a_file_or_folder_is_a_clear_error(self):
        if not os.path.exists("/dev/null"):
            self.skipTest("no /dev/null on this system")
        code, _, err = run_main(["/dev/null", "--list"])
        self.assertEqual(code, 2)
        self.assertIn("is not a file or a folder", err)

    def test_cut_off_zip_says_it_looks_incomplete(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            data = write_zip(d, [gpt_chat(), claude_chat()] * 40).read_bytes()
            partial, named = d / "partial.bin", d / "export (1).zip"
            partial.write_bytes(data[: len(data) // 2])  # starts with PK\x03\x04
            named.write_bytes(b"<html>expired link</html>")
            for path in (partial, named):
                with self.subTest(path=path.name):
                    code, _, err = run_main([path, "--list"])
                    self.assertEqual(code, 2)
                    self.assertIn("looks like an incomplete .zip", err)
                    self.assertIn("download the export again, or unzip it and pass conversations.json", err)

    def test_encrypted_zip_is_a_clear_error(self):
        with tempfile.TemporaryDirectory() as d:
            z = write_zip(Path(d), [claude_chat()])
            data = bytearray(z.read_bytes())
            for signature, flag_offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
                i = data.find(signature)
                while i != -1:
                    data[i + flag_offset] |= 1  # the "encrypted" bit
                    i = data.find(signature, i + 4)
            z.write_bytes(bytes(data))
            code, _, err = run_main([z, "--list"])
            self.assertEqual(code, 2)
            self.assertIn("ERROR conversations.json in the .zip is password-protected", err)

    def test_bad_timestamps_become_no_date(self):
        for value in (1e20, float("inf"), 1_764_500_000_000, True, "next tuesday"):
            with self.subTest(value=value):
                c = gpt_chat()
                c["update_time"] = value
                self.assertIsNone(formats.chats_from([[c]])[0].updated)

    def test_unreadable_conversation_is_skipped_with_a_note(self):
        bad = gpt_chat()
        bad["current_node"], bad["conversation_id"] = ["not", "an", "id"], "bad"
        odd = gpt_chat()
        odd["mapping"]["u1"]["message"]["author"], odd["conversation_id"] = "user", "odd"
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "conversations.json"
            path.write_text(json.dumps([bad, odd, claude_chat()]))
            code, out, err = run_main([path, "--list"])
            self.assertEqual(code, 0)
            self.assertEqual([t for _, t in list_rows(out)], ["Logistic odds", "Hypothesis tests"])
            self.assertEqual(err.strip().splitlines()[-1], "NOTE skipped 1 unreadable conversation")


class Filters(unittest.TestCase):
    def setUp(self):
        self.chats = formats.chats_from([[gpt_chat(), claude_chat("cl-1", "2026-12-01"), claude_chat("cl-2", "2026-11-01")]])

    def test_ids_by_number_or_id(self):
        self.assertEqual([c.id for _, c in formats.select(self.chats, {"2"}, None, None, None)], ["cl-2"])
        self.assertEqual([n for n, _ in formats.select(self.chats, {"gpt-1"}, None, None, None)], [3])

    def test_dates_and_grep(self):
        picked = formats.select(self.chats, set(), None, date(2026, 11, 15), date(2026, 12, 31))
        self.assertEqual([c.id for _, c in picked], ["cl-1"])
        self.assertEqual([c.id for _, c in formats.select(self.chats, set(), re.compile("p-VALUE", re.I), None, None)], ["gpt-1"])

    def test_evening_chat_is_dated_by_its_utc_day(self):
        t0 = datetime(2026, 12, 9, 2, 30, tzinfo=UTC).timestamp()  # Dec 8, 9:30 pm in New York
        evening = claude_simple("ny", "Evening", [("human", "why is the CI wider?")], day="2026-12-08")
        evening["created_at"] = evening["updated_at"] = "2026-12-08T21:30:00.5-05:00"  # the same moment, in ISO
        for chats in (formats.chats_from([[gpt_linear([("user", ["why is the CI wider?"], {})], t0=t0)]]),
                      formats.chats_from([[evening]])):
            with self.subTest(source=chats[0].source):
                self.assertEqual(formats.select(chats, set(), None, date(2026, 12, 8), date(2026, 12, 8)), [])
                self.assertEqual(len(formats.select(chats, set(), None, date(2026, 12, 9), date(2026, 12, 9))), 1)
                self.assertIn("  2026-12-09  ", render.list_chats(formats.select(chats, set(), None, None, None), 1))


class ListFilters(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.export = Path(self.tmp.name) / "conversations.json"
        self.export.write_text(json.dumps([
            claude_simple("c-op", "Operons late night", [("human", "lac operon?"), ("assistant", "Sure.")], "2026-12-05"),
            claude_simple("c-mito", "Mitochondria and ATP", [("human", "ATP yield?"), ("assistant", "32.")], "2026-12-03"),
            claude_simple("c-es", "Spanish essay", [("human", "Revise my essay"), ("assistant", "Done.")], "2026-11-10")]))

    def tearDown(self):
        self.tmp.cleanup()

    def test_list_without_filters_shows_every_chat_and_the_count(self):
        code, out, _ = run_main([self.export, "--list"])
        self.assertEqual(code, 0)
        self.assertEqual(list_rows(out), [(1, "Operons late night"), (2, "Mitochondria and ATP"), (3, "Spanish essay")])
        self.assertEqual(out.strip().splitlines()[-1], "3 of 3 conversations")

    def test_list_honors_filters_and_keeps_original_numbers(self):
        cases = [(["--grep", "mitochondria"], [(2, "Mitochondria and ATP")]),
                 (["--since", "2026-12-04"], [(1, "Operons late night")]),
                 (["--until", "2026-11-30"], [(3, "Spanish essay")]),
                 (["--ids", "3,c-op"], [(1, "Operons late night"), (3, "Spanish essay")])]
        for extra, rows in cases:
            with self.subTest(extra=extra):
                code, out, _ = run_main([self.export, "--list", *extra])
                self.assertEqual(code, 0)
                self.assertEqual(list_rows(out), rows)
                self.assertEqual(out.strip().splitlines()[-1], f"{len(rows)} of 3 conversations")

    def test_list_with_no_match_says_so(self):
        code, out, err = run_main([self.export, "--list", "--grep", "zzz-no-match"])
        self.assertEqual(code, 1)
        self.assertEqual(list_rows(out), [])
        self.assertEqual(out.strip().splitlines()[-1], "0 of 3 conversations")
        self.assertIn("No conversations matched", err)

    def test_unknown_ids_warn_and_the_rest_is_still_written(self):
        out = Path(self.tmp.name) / "o.md"
        code, _, err = run_main([self.export, "--ids", "1,7,c-mitoX", "--out", out])
        self.assertEqual(code, 0)
        self.assertIn("WARNING no conversation 7 (the list has 3)", err)
        self.assertIn("WARNING no conversation c-mitoX (the list has 3)", err)
        self.assertIn("## [1] Operons late night", out.read_text())
        code, _, err = run_main([self.export, "--list", "--ids", "9"])
        self.assertEqual(code, 1)
        self.assertIn("WARNING no conversation 9 (the list has 3)", err)

    def test_dates_are_labelled_utc(self):
        _, listing, _ = run_main([self.export, "--list"])
        self.assertIn("(UTC)", listing.splitlines()[0])
        _, help_text, _ = run_main([self.export, "--help"])
        flat = " ".join(help_text.split())
        self.assertIn("on or after YYYY-MM-DD (UTC)", flat)
        self.assertIn("on or before YYYY-MM-DD (UTC)", flat)
        out = Path(self.tmp.name) / "o.md"
        run_main([self.export, "--out", out])
        self.assertIn("(UTC)", "".join(out.read_text().splitlines()[:3]))


class Signals(unittest.TestCase):
    def test_confusion_and_corrections(self):
        picked = list(enumerate(formats.chats_from([[gpt_chat()]]), 1))
        sig = signals.signals(picked)
        self.assertTrue(any("asked:" in s and "difference between a p-value" in s for s in sig))
        self.assertTrue(any("corrected after:" in s and "H0 is false" in s for s in sig))

    def test_no_false_alarm_on_plain_question(self):
        chat = formats.Chat("Claude", "x", "t", None, None, (formats.Message("student", "List the steps of PCR.", None),
                                                        formats.Message("assistant", "Denature, anneal, extend.", None)))
        self.assertEqual(signals.signals([(1, chat)]), [])

    def test_curly_apostrophes_count_like_straight_ones(self):
        for text in ["I don’t understand why lac is off", "this doesn’t make sense", "I’m lost on part b",
                     "what’s the difference?", "why isn’t lac on?", "I still don‘t see it", "I donʼt get it"]:
            with self.subTest(text=text):
                self.assertIsNotNone(asked(text))
        for reply in ["That’s not right: alpha is chosen first.", "You’re mixing up odds and probability."]:
            with self.subTest(reply=reply):
                self.assertIsNotNone(corrected("so p is P(H0)?", reply))
        self.assertTrue(signals.CONFUSION.search("why can’t the repressor bind?"))  # the patterns work on raw text too
        self.assertTrue(signals.CORRECTION.search("That’s not right"))

    def test_stuck_phrases_count_as_confusion(self):
        for text in ["I'm stuck on how to set up the null hypothesis", "idk how to do part c",
                     "I have no idea how to start this", "I'm not sure how to start this one",
                     "I'm struggling with Hardy-Weinberg", "can you explain the odds ratio again",
                     "please explain what a frameshift does one more time, again"]:
            with self.subTest(text=text):
                self.assertIsNotNone(asked(text))
        self.assertIsNone(asked("Explain the lac operon with all of its regulatory proteins, then summarize it again"))

    def test_confusion_matrix_is_a_topic_not_confusion(self):
        self.assertIsNone(asked("How do I read a confusion matrix for this classifier?"))
        self.assertIsNone(asked("Make a confusion-matrix table for the spam filter"))
        self.assertIsNotNone(asked("I'm confused by the confusion matrix"))

    def test_student_correcting_the_assistant_is_not_confusion(self):
        for text in ["You got that wrong, the slides say 32 ATP per glucose.",
                     "I think you’ve got it wrong: the slides say 32.",
                     "You totally got that wrong, the slides say 32.", "u got that wrong", "You have got it wrong",
                     "You guys got it wrong", "youve got that wrong, the slides say 32", "uve got it wrong",
                     "i think uve totally got that wrong"]:
            with self.subTest(text=text):
                self.assertIsNone(asked(text))
        for text in ["I got the sign wrong again on the midterm", "Did you see I got it wrong?",
                     "thank you i got it wrong on the quiz because of the sign", "ok thank u i got it wrong",
                     "I told you I got it wrong twice already", "like you we got that wrong too",
                     "thank you ive got it wrong on the quiz because of the sign", "thank u weve got that wrong"]:
            with self.subTest(text=text):
                self.assertIsNotNone(asked(text))
        self.assertIn("now I'm confused about", asked("You got that wrong, and now I'm confused about the yield"))

    def test_i_thought_counts_only_with_a_question_mark(self):
        self.assertIsNone(asked("I thought this explanation was really clear, thanks"))
        self.assertIsNotNone(asked("I thought cAMP went up when glucose is high?"))

    def test_assistant_conceding_or_fixing_itself_is_not_a_correction(self):
        for reply in ["Actually, you're right: our course counts 32 ATP, not 36.",
                      "No, you’re right, I made an arithmetic error.",
                      "No, you are absolutely right.",
                      "Actually, I should have used Welch's test since the variances differ.",
                      "Actually, my mistake: the sum is 14.",
                      "No, my mistake: the sum is 14.",
                      "Correction: I misread your numbers; the sum is 14.",
                      "Actually, that’s correct.", "No, that is correct.",
                      "Actually, I made an arithmetic error.", "Actually, I was wrong: the sum is 14.",
                      "Actually, I misspoke: it is 14.", "Actually, I should’ve said 14.",
                      "Actually, the sum is 14, my mistake.",
                      "Actually, I'm wrong: the sum is 14.", "Actually, I’m mistaken: it is 14.",
                      "Actually, I am wrong here.", "Actually, I was incorrect earlier: it is 14.",
                      "Actually, I miscounted: there are 14.", "Actually, I misstated that: it is 14.",
                      "Actually, I erred: the sum is 14.", "Actually, I'm incorrect: the total is 14.",
                      "No, I'm wrong: the total is 14, I added a column twice.", "No, I am mistaken: it is 14.",
                      "No, I was wrong: it is 14.", "Correction: I’m incorrect, it is 14.",
                      "Actually, I am in error: it is 14."]:
            with self.subTest(reply=reply):
                self.assertIsNone(corrected("Isn't it 32 ATP in our course?", reply))

    def test_real_corrections_of_the_student_still_count(self):
        for reply in ["Not quite: a p-value is never the probability H0 is true.",
                      "Actually, the course counts 32 ATP per glucose.",
                      "No, that’s not right: alpha is chosen before the data.",
                      "No, I think your course uses 32.",
                      "Actually, it is 32 in this course.",
                      "Actually, I'm not wrong here: it is 32.", "No, I was checking your step 2: it is 32.",
                      "Actually, I was incorrectly assuming you knew: it is 32."]:
            with self.subTest(reply=reply):
                self.assertIsNotNone(corrected("So it's 36 ATP?", reply))

    def test_polite_corrections_of_the_student_still_count(self):
        for reply in ["Actually, I think you're mixing up odds and probability.",
                      "Actually, I’m afraid that’s not right: it is 32.",
                      "Actually, I should point out that the course counts 32.",
                      "Actually, you're partly right: only CAP binds.",
                      "No, you're half right: the sign is wrong.",
                      "No, you’re almost right: the sign flips.",
                      "Not quite: you swapped them (my mistake for not saying so earlier)."]:
            with self.subTest(reply=reply):
                self.assertIsNotNone(corrected("So it's 36 ATP?", reply))

    def test_correction_after_an_upload_names_the_file(self):
        upload = {"meta": {"attachments": [{"id": "f1", "name": "Quiz3_graded.pdf"}]}}
        g = gpt_linear([("user", [""], upload), ("assistant", ["Not quite: odds, not probability."], {})])
        lines = signals.signals(list(enumerate(formats.chats_from([[g]]), 1)), user_only=True)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].endswith("corrected after: “[attachment Quiz3_graded.pdf]”"), lines[0])

    def test_asked_excerpt_starts_near_the_matched_words(self):
        notes = "Lecture 14 notes. The lac operon has three structural genes, transcribed from one promoter. " * 8
        line = asked(notes + "I don't understand why lac is OFF when glucose is high even with lactose present")
        self.assertIn("I don't understand why lac is OFF", line)
        self.assertIn("asked: “…", line)
        self.assertEqual(asked("I don't understand why lac is off").split("asked: ")[1], "“I don't understand why lac is off”")

    def test_signals_are_listed_newest_first(self):
        chat = formats.Chat("Claude", "x", "t", None, None, (
            formats.Message("student", "I don't understand alleles", datetime(2026, 11, 1, tzinfo=UTC)),
            formats.Message("assistant", "Alleles are versions of a gene.", datetime(2026, 11, 1, 0, 1, tzinfo=UTC)),
            formats.Message("student", "I don't understand Hardy-Weinberg", datetime(2026, 12, 1, tzinfo=UTC))))
        lines = signals.signals([(1, chat)])
        self.assertEqual(len(lines), 2)
        self.assertIn("Hardy-Weinberg", lines[0])
        self.assertIn("alleles", lines[1])

    def test_each_question_comes_just_before_its_correction(self):
        t = [datetime(2026, 12, 1, 10, minute, tzinfo=UTC) for minute in range(4)]
        chat = formats.Chat("Claude", "x", "t", None, None, (
            formats.Message("student", "Why is lac off with glucose?", t[0]), formats.Message("assistant", "Not quite: cAMP falls.", t[1]),
            formats.Message("student", "So is it CAP that binds?", t[2]), formats.Message("assistant", "Not quite: CAP-cAMP binds.", t[3])))
        kinds = [(" asked: " in s, "CAP" in s.split("“t”", 1)[1].split("→")[0]) for s in signals.signals([(1, chat)])]
        self.assertEqual(kinds, [(True, True), (False, True), (True, False), (False, False)])

    def test_user_only_keeps_the_assistant_out_of_signals(self):
        line = corrected("So is it the probability?", "Not quite: e^b1 multiplies the odds. ASSISTANT-WORDS", user_only=True)
        self.assertTrue(line.endswith("corrected after: “So is it the probability?”"))
        with tempfile.TemporaryDirectory() as d:
            exp, out = Path(d) / "c.json", Path(d) / "o.md"
            exp.write_text(json.dumps([claude_simple("u1", "Odds", [
                ("human", "So is it the probability that gets multiplied by e^b1?"),
                ("assistant", "Not quite: e^b1 multiplies the odds, not the probability. ASSISTANT-WORDS")])]))
            self.assertEqual(run_main([exp, "--user-only", "--out", out])[0], 0)
            text = out.read_text()
            self.assertIn("corrected after: “So is it the probability", text)
            self.assertNotIn("ASSISTANT-WORDS", text)


def confused_chats(count, turns=4):
    """Claude chats where every student turn is a confusion signal and every reply a correction."""
    chats = []
    for i in range(count):
        pairs = []
        for k in range(turns):
            pairs.append(("human", f"I don't understand step {k} of operon question {i}. " + "More context here. " * 5))
            pairs.append(("assistant", "Not quite: the lac repressor binds the operator. " * 3))
        chats.append(claude_simple(f"cl-{i}", f"Operons {i}", pairs, day=f"2026-{9 + i % 3:02d}-{1 + i % 28:02d}"))
    return chats


LONG_ANSWER = ("Here is the next step of the derivation in full. " * 70).strip()  # 3,429 characters


def long_chat(exchanges=150):
    turns = []
    for k in range(exchanges):
        turns.append(("user", [f"Question {k}: can you walk me through the next part of the derivation?"], {}))
        turns.append(("assistant", [LONG_ANSWER], {}))
    return gpt_linear(turns, title="Long derivation", cid="g-long")


class Budget(unittest.TestCase):
    def write_and_run(self, payload, *extra):
        with tempfile.TemporaryDirectory() as d:
            exp, out = Path(d) / "conversations.json", Path(d) / "o.md"
            exp.write_text(json.dumps(payload))
            code, stdout, err = run_main([exp, "--out", out, *extra])
            self.assertEqual(code, 0, err)
            return out.read_text(encoding="utf-8"), stdout

    def test_many_signals_stay_within_max_chars(self):
        text, _ = self.write_and_run(confused_chats(120), "--max-chars", "20000")
        self.assertLessEqual(len(text), 20_000)
        section = text[text.index("## Confusion signals"):text.index("\n## [")]
        self.assertLessEqual(len(section), 20_000 // 3)
        self.assertRegex(section, r"\n\[[\d,]+ more signals not shown; narrow with --ids or --grep\]\n")
        self.assertIn("## [1] ", text)

    def test_one_long_chat_keeps_its_newest_messages(self):
        for extra, cap in (((), ce.DEFAULT_MAX_CHARS), (("--max-chars", "5000"), 5000)):
            with self.subTest(cap=cap):
                text, _ = self.write_and_run([long_chat()], *extra)
                self.assertLessEqual(len(text), cap)
                self.assertIn("\n[earlier messages cut]\n", text)
                self.assertIn("Here is the next step", text.rsplit("Question 149:", 1)[1])
                self.assertNotIn("Question 0:", text)

    def test_small_cap_still_lists_what_was_left_out(self):
        with tempfile.TemporaryDirectory() as d:
            z, o = write_zip(Path(d), [gpt_chat(), claude_chat("cl-1"), claude_chat("cl-2", "2026-10-01")]), Path(d) / "o.md"
            self.assertEqual(run_main([z, "--out", o, "--max-chars", "1000"])[0], 0)
            text = o.read_text(encoding="utf-8")
            self.assertLessEqual(len(text), 1000)
            self.assertIn("more conversations not included", text)

    def test_newest_message_too_long_for_the_room_is_cut_down(self):
        text, _ = self.write_and_run([long_chat()], "--max-chars", "2500")
        self.assertLessEqual(len(text), 2500)
        self.assertIn("\n[earlier messages cut]\n\n**ChatGPT**", text)
        self.assertNotIn("Question 149:", text)  # only the start of the last answer fits
        shown, cut = cut_note(text, "ChatGPT")
        self.assertEqual(len(shown) + cut, len(LONG_ANSWER))  # the note counts every character left out

    def test_one_message_chat_cut_to_fit_says_how_much_was_cut(self):
        paste = ("I don't understand this: " + "Lecture notes on operons. " * 400).strip()  # over 8,000 characters
        for cap in ("3000", "8200", "9000"):
            with self.subTest(cap=cap):
                chat = claude_simple("one", "Pasted notes", [("human", paste)])
                text, _ = self.write_and_run([chat], "--max-chars", cap)
                body = text.split("## [1] Pasted notes")[1]
                self.assertLessEqual(len(text), int(cap))
                self.assertNotIn("[earlier messages cut]", body)
                shown, cut = cut_note(body, "Student")
                self.assertTrue(paste.startswith(shown))
                self.assertEqual(len(shown) + cut, len(paste))

    def test_a_newest_message_with_a_long_attachment_is_cut_not_dropped(self):
        chat = claude_simple("att", "Graded quiz", [("assistant", "Here is the rule."),
                                                    ("human", "Why did I lose points on question 2?")])
        chat["chat_messages"][1]["attachments"] = [{"file_name": "Quiz3_graded.pdf",
                                                    "extracted_content": "Quiz text. " * 1500}]
        older = claude_simple("old", "Older chat", [("human", "hi")], day="2026-11-01")
        text, stdout = self.write_and_run([chat, older], "--attachments", "--max-chars", "10000")
        self.assertLessEqual(len(text), 10_000)  # the earlier-cut marker and the left-out note leave no slack
        self.assertIn("1 of 2 matching conversations", stdout)
        self.assertIn("\n[earlier messages cut]\n\n**Student** (2026-12-01): Why did I lose points on question 2?\n"
                      "> attachment Quiz3_graded.pdf:\n> Quiz text. ", text)
        self.assertIn("\n[… rest of this message cut]\n\n[1 more conversation not included", text)

    def test_a_cut_down_message_keeps_its_words_before_its_files_and_every_note_whole(self):
        reasons = ("Why did I lose points on question 2? " + "Here is my reasoning step by step. " * 60).strip()
        for words, sizes, with_files, caps in (
                (reasons, (16_500,), True, range(3_000, 20_000, 50)),  # the words always fit
                ("w" * 10_000, (16_500,), True, range(8_200, 9_200, 5)),  # around the words' own note
                ("w" * 300, (25_000, 5_000), True, range(20_800, 21_300)),  # a file's note, then the next file
                (reasons, (900,) * 12, False, range(2_900, 3_900, 5))):  # file names only, each a long line
            for cap in caps:
                text = render_capped(graded_quiz(words, *sizes), cap, attachments=with_files)
                with self.subTest(words=len(words), cap=cap):
                    self.assertLessEqual(len(text), cap)
                    self.assertNotRegex(text, PARTIAL_NOTE)
                    self.assertNotRegex(text, r"\n> ?\n\[… rest of this message cut\]")  # no bare quote mark
                    self.assertEqual("[earlier messages cut]" in text, "Here is the rule." not in text)
                    for line in (x for x in text.splitlines() if x.startswith("> attachment")):
                        self.assertRegex(line, FILE_LINE)  # never a part, such as "--attachments adds it"
                    if "): " + words[:render.MAX_STUDENT_CHARS] not in text:  # the words do not fit as usual
                        part, cut = cut_note(text, "Student")
                        self.assertEqual(len(part) + cut, len(words))
                        self.assertIn(f"[… {cut:,} more characters cut]\n[… rest of this message cut]\n", text)
                        self.assertNotIn("> attachment", text)  # the files make way for the words, never the reverse

    def test_max_chars_below_the_minimum_is_a_usage_error(self):
        with tempfile.TemporaryDirectory() as d:
            z = write_zip(Path(d), [gpt_chat()])
            for value in ("100", "lots"):
                with self.subTest(value=value):
                    code, _, err = run_main([z, "--out", Path(d) / "o.md", "--max-chars", value])
                    self.assertEqual(code, 2)
                    self.assertIn("--max-chars: must be a whole number of at least 1,000", err)
            self.assertEqual(run_main([z, "--out", Path(d) / "o.md", "--max-chars", "20,000"])[0], 0)


class Mistakes(unittest.TestCase):
    """Bad commands and odd exports end in one clear ERROR line and exit 2, never a traceback."""

    def test_bad_dates_and_regex_are_usage_errors(self):
        with tempfile.TemporaryDirectory() as d:
            z = write_zip(Path(d), [gpt_chat()])
            code, _, err = run_main([z, "--list", "--since", "2026-13-01"])
            self.assertEqual(code, 2)
            self.assertIn("'2026-13-01' is not a date; use YYYY-MM-DD", err)
            code, _, err = run_main([z, "--list", "--grep", "(unclosed"])
            self.assertEqual(code, 2)
            self.assertIn("ERROR --grep is not a valid regex", err)

    def test_missing_or_empty_exports_are_explained(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "empty").mkdir()
            (d / "dict.json").write_text(json.dumps({"user": "x"}))
            (d / "none.json").write_text(json.dumps([{"title": "not a chat"}]))
            cases = [(d / "gone.zip", 2, "does not exist"), (d / "empty", 2, "no conversations.json in"),
                     (d / "dict.json", 2, "does not hold a list of conversations"),
                     (d / "none.json", 0, "No conversations with messages in this export.")]
            for path, code, message in cases:
                with self.subTest(path=path.name):
                    got, out, err = run_main([path, "--list"])
                    self.assertEqual(got, code)
                    self.assertIn(message, out + err)

    def test_oversized_export_is_refused_before_parsing(self):
        with tempfile.TemporaryDirectory() as d:
            exp = Path(d) / "conversations.json"
            exp.write_text(json.dumps([claude_chat()]))
            with mock.patch.object(loading, "MAX_JSON_BYTES", 100):
                code, _, err = run_main([exp, "--list"])
            self.assertEqual(code, 2)
            self.assertIn("conversations.json is over 0 MB; export a shorter date range", err)

    def test_damaged_zip_member_says_download_again(self):
        with tempfile.TemporaryDirectory() as d:
            z = Path(d) / "export.zip"
            with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("conversations.json", json.dumps([claude_chat()] * 50))
            data = bytearray(z.read_bytes())
            start = data.find(b"conversations.json") + len("conversations.json")
            data[start + 40:start + 400] = bytes(360)  # zero out part of the compressed stream
            z.write_bytes(bytes(data))
            code, _, err = run_main([z, "--list"])
            self.assertEqual(code, 2)
            self.assertIn("ERROR export.zip could not be read", err)
            self.assertIn("download the export again", err)

    def test_messages_the_student_never_saw_are_left_out(self):
        g = gpt_linear([("user", ["q?"], {}), ("assistant", ["searching"], {"recipient": "web.run"}),
                        ("assistant", [""], {}), ("user", [{"content_type": "audio_transcription", "text": "spoken q"}], {})])
        self.assertEqual([m.text for m in formats.chats_from([[g]])[0].messages], ["q?", "spoken q"])
        c = claude_chat()
        c["chat_messages"] += [{"sender": "system", "text": "hidden"}, "not a message"]
        self.assertEqual(len(formats.chats_from([[c]])[0].messages), 2)


class Output(unittest.TestCase):
    def test_list_user_only_and_budget(self):
        with tempfile.TemporaryDirectory() as d:
            z = write_zip(Path(d), [gpt_chat(), claude_chat("cl-1"), claude_chat("cl-2", "2026-10-01")])
            code, out, _ = run_main([z, "--list"])
            self.assertEqual(code, 0)
            self.assertIn("Hypothesis tests", out)
            o = Path(d) / "o.md"
            run_main([z, "--out", o, "--user-only", "--ids", "3"])
            text = o.read_text()
            self.assertNotIn("**ChatGPT**", text)
            self.assertIn("**Student**", text)
            run_main([z, "--out", o, "--max-chars", "1000"])
            self.assertIn("more conversations not included", o.read_text())

    def test_no_match_exit_code(self):
        with tempfile.TemporaryDirectory() as d:
            z = write_zip(Path(d), [gpt_chat()])
            code, _, err = run_main([z, "--grep", "mitochondria", "--out", Path(d) / "o.md"])
            self.assertEqual(code, 1)
            self.assertIn("No conversations matched", err)

    def test_an_export_with_no_chats_says_so_instead_of_blaming_the_filters(self):
        """With no chat to match, neither the filters nor other words can help: writing says what --list says."""
        no_messages = {"uuid": "x", "name": "Empty chat", "chat_messages": []}
        for payload, filters in (([], ()), ([no_messages], ()), ([no_messages], ("--grep", "odds"))):
            with self.subTest(chats=len(payload), filters=filters), tempfile.TemporaryDirectory() as d:
                path, out = Path(d) / "conversations.json", Path(d) / "o.md"
                path.write_text(json.dumps(payload))
                self.assertEqual(run_main([path, *filters, "--out", out]), (1, "", NO_CHATS))
                self.assertEqual(run_main([path, *filters, "--list"]), (0, NO_CHATS, ""))
                self.assertFalse(out.exists())

    def test_the_file_and_the_hints_wait_for_the_student_to_confirm_sharing(self):
        """SKILL.md steps 1 and 2: no --attachments and no course files until the student confirms files may
        be shared, and after no match, other words or an earlier date rather than a list of every chat."""
        with tempfile.TemporaryDirectory() as d:
            z, out = write_zip(Path(d), [gpt_chat(), claude_chat()]), Path(d) / "o.md"
            self.assertEqual(run_main([z, "--out", out])[0], 0)
            text = out.read_text()
            listed = run_main([z, "--list", "--grep", "mitochondria"])
            written = run_main([z, "--grep", "mitochondria", "--out", out])
        self.assertIn("newest first. Check each in its chat before it shapes the sheet.\n", text)
        self.assertEqual(ce.ASK_AGAIN, "ask the student for other words or an earlier date")
        self.assertEqual((listed[0], listed[2]), (1, f"No conversations matched; {ce.ASK_AGAIN}.\n"))
        self.assertEqual((written[0], written[2]),
                         (1, f"No conversations matched; check the filters, or {ce.ASK_AGAIN}.\n"))
        for said in (text, listed[2], written[2]):
            for phrase in NOT_BEFORE_SHARING:
                self.assertNotIn(phrase, said)

    def test_out_that_is_the_export_is_refused_and_the_export_kept(self):
        with tempfile.TemporaryDirectory() as d:
            exp = Path(d) / "conversations.json"
            exp.write_text(json.dumps([claude_chat()]))
            before = exp.read_text()
            code, _, err = run_main([exp, "--out", Path(d) / "." / "conversations.json"])
            self.assertEqual(code, 2)
            self.assertIn("is the export", err)
            self.assertEqual(exp.read_text(), before)

    def test_out_naming_the_export_in_other_letter_case_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            if not case_insensitive(d):
                self.skipTest("this disk tells letter case apart in file names")
            z, exp = write_zip(d, [claude_chat()]), d / "conversations.json"
            shard = d / "folder" / "conversations-000.json"
            shard.parent.mkdir()
            for path in (exp, shard):
                path.write_text(json.dumps([claude_chat()]))
            for export, out, kept in ((exp, d / "Conversations.json", exp), (z, d / "EXPORT.ZIP", z),
                                      (shard.parent, shard.parent / "Conversations-000.json", shard)):
                with self.subTest(out=out.name):
                    before = kept.read_bytes()
                    code, _, err = run_main([export, "--out", out])
                    self.assertEqual(code, 2)
                    self.assertIn("is the export itself", err)
                    self.assertEqual(kept.read_bytes(), before)

    @unittest.skipIf(IS_ROOT, "root can read and write anywhere")
    def test_paths_that_cannot_be_read_or_are_too_long_are_clear_errors(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            ok, locked, unlisted, too_long = d / "ok.json", d / "locked", d / "unlisted", d / f"{TOO_LONG_NAME}.md"
            ok.write_text(json.dumps([claude_chat()]))
            for folder in (locked, unlisted):
                folder.mkdir()
                (folder / "conversations.json").write_text(json.dumps([claude_chat()]))
            cases = [([locked / "conversations.json", "--out", d / "o.md"], "Permission denied"),
                     ([unlisted, "--out", d / "o.md"], f"ERROR cannot read {unlisted}: Permission denied\n"),
                     ([d / f"{TOO_LONG_NAME}.json", "--out", d / "o.md"], "File name too long"),
                     ([ok, "--out", locked / "o.md"], f"ERROR cannot write {locked / 'o.md'}: Permission denied"),
                     ([ok, "--out", too_long], f"ERROR cannot write {too_long}: File name too long")]
            locked.chmod(0o600)  # no search permission, so nothing inside can even be looked up
            unlisted.chmod(0)  # not even the names inside can be listed, which glob takes for an empty folder
            try:
                for argv, message in cases:
                    with self.subTest(export=argv[0].name[:12], out=argv[2].name[:12]):
                        code, _, err = run_main(argv)
                        self.assertEqual(code, 2)
                        self.assertTrue(err.startswith("ERROR "), err)
                        self.assertIn(message, err)
            finally:
                locked.chmod(0o700)
                unlisted.chmod(0o700)

    @unittest.skipUnless(os.path.exists("/dev/stdout"), "no /dev/stdout on this system")
    def test_out_dev_stdout_prints_the_markdown_to_a_pipe_or_a_file(self):
        with tempfile.TemporaryDirectory() as d:
            z, redirected = write_zip(Path(d), [gpt_chat()]), Path(d) / "redirected.md"
            piped = run_script([z, "--out", "/dev/stdout"], d)
            with redirected.open("w") as f:
                to_file = run_script([z, "--out", "/dev/stdout"], d, stdout=f)
            for done, text in ((piped, piped.stdout), (to_file, redirected.read_text())):
                with self.subTest(stdout="pipe" if done is piped else "file"):
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertTrue(text.startswith("# Study chats\n"), text[:80])

    @unittest.skipIf(IS_ROOT, "root can write anywhere")
    def test_read_only_out_is_refused_and_kept(self):
        with tempfile.TemporaryDirectory() as d:
            z, out = write_zip(Path(d), [gpt_chat()]), Path(d) / "o.md"
            out.write_text("KEEP ME")
            out.chmod(0o444)
            code, _, err = run_main([z, "--out", out])
            self.assertEqual(code, 2)
            self.assertIn(f"ERROR cannot write {out}: Permission denied", err)
            self.assertEqual(out.read_text(), "KEEP ME")

    @unittest.skipIf(IS_ROOT, "root can write anywhere")
    def test_a_writable_file_in_a_read_only_folder_is_written_in_place(self):
        with tempfile.TemporaryDirectory() as d:
            z, folder = write_zip(Path(d), [gpt_chat()]), Path(d) / "ro"
            folder.mkdir()
            out = folder / "o.md"
            out.write_text("OLD")
            out.chmod(0o644)
            folder.chmod(0o555)
            try:
                code, _, err = run_main([z, "--out", out])
                self.assertEqual(code, 0, err)
                self.assertTrue(out.read_text().startswith("# Study chats\n"))
                self.assertEqual(sorted(p.name for p in folder.iterdir()), ["o.md"])  # no scratch file left
            finally:
                folder.chmod(0o755)

    def test_out_that_is_a_symlink_is_written_through(self):
        with tempfile.TemporaryDirectory() as d:
            z, real, link = write_zip(Path(d), [gpt_chat()]), Path(d) / "real.md", Path(d) / "link.md"
            real.write_text("OLD")
            link.symlink_to(real)
            self.assertEqual(run_main([z, "--out", link])[0], 0)
            self.assertTrue(link.is_symlink())
            self.assertTrue(real.read_text().startswith("# Study chats\n"))

    def test_out_folder_is_created_when_missing(self):
        with tempfile.TemporaryDirectory() as d:
            z, out = write_zip(Path(d), [gpt_chat()]), Path(d) / "new" / "deeper" / "o.md"
            self.assertEqual(run_main([z, "--out", out])[0], 0)
            self.assertIn("# Study chats", out.read_text())

    def test_out_that_is_a_folder_is_a_clear_error(self):
        with tempfile.TemporaryDirectory() as d:
            z = write_zip(Path(d), [gpt_chat()])
            code, _, err = run_main([z, "--out", d])
            self.assertEqual(code, 2)
            self.assertIn("is a folder", err)
            self.assertNotIn("Traceback", err)

    @unittest.skipIf(IS_ROOT, "root can write anywhere")
    def test_unwritable_out_is_a_clear_error(self):
        with tempfile.TemporaryDirectory() as d:
            z, locked = write_zip(Path(d), [gpt_chat()]), Path(d) / "locked"
            locked.mkdir()
            locked.chmod(0o500)
            try:
                code, _, err = run_main([z, "--out", locked / "o.md"])
            finally:
                locked.chmod(0o700)
            self.assertEqual(code, 2)
            self.assertIn(f"ERROR cannot write {locked / 'o.md'}: Permission denied", err)

    def test_failed_write_leaves_the_old_output_whole(self):
        with tempfile.TemporaryDirectory() as d:
            z, out = write_zip(Path(d), [gpt_chat()]), Path(d) / "o.md"
            out.write_text("PREVIOUS GOOD OUTPUT")
            with mock.patch.object(writing.os, "replace", side_effect=OSError(28, "No space left on device")):
                code, _, err = run_main([z, "--out", out])
            self.assertEqual(code, 2)
            self.assertIn(f"ERROR cannot write {out}: No space left on device", err)
            self.assertEqual(out.read_text(), "PREVIOUS GOOD OUTPUT")
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["export.zip", "o.md"])

    def test_written_file_keeps_the_usual_permissions(self):
        with tempfile.TemporaryDirectory() as d:
            z, new, old = write_zip(Path(d), [gpt_chat()]), Path(d) / "new.md", Path(d) / "old.md"
            old.write_text("PREVIOUS")
            old.chmod(0o640)
            umask = os.umask(0)
            os.umask(umask)
            self.assertEqual(run_main([z, "--out", new])[0], 0)
            self.assertEqual(run_main([z, "--out", old])[0], 0)
            self.assertEqual(stat.S_IMODE(new.stat().st_mode), 0o666 & ~umask)
            self.assertEqual(stat.S_IMODE(old.stat().st_mode), 0o640)

    def test_lone_surrogates_do_not_crash_list_or_write(self):
        raw = json.dumps([claude_chat()]).replace('"Logistic odds"', '"Logistic odds \\ud83d"')
        raw = raw.replace('"Why is e^b1 a factor on the odds?"', '"Why is e^b1 a factor \\ud83d on the odds?"')
        with tempfile.TemporaryDirectory() as d:
            exp, out = Path(d) / "conversations.json", Path(d) / "o.md"
            exp.write_text(raw)
            code, listing, _ = run_main_strict_console([exp, "--list"])
            self.assertEqual(code, 0)
            self.assertIn("Logistic odds ?", listing)
            out.write_text("PREVIOUS GOOD OUTPUT")
            code, _, _ = run_main_strict_console([exp, "--out", out])
            self.assertEqual(code, 0)
            self.assertIn("Why is e^b1 a factor ? on the odds?", out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
