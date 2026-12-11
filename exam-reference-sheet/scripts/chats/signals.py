"""Confusion signals: where the student said they were stuck, or the assistant opened by correcting them."""
from __future__ import annotations

import re

from .formats import FLOOR, Chat, Message
from .text import excerpt, flatten, format_day

EXCERPT_CHARS = 220
PROMPT_EXCERPT_CHARS = 160
REPLY_EXCERPT_CHARS = 120
TITLE_EXCERPT_CHARS = 60
CONCESSION_WINDOW = 120      # "my mistake" this early marks a reply that fixes its own slip
BLAME_LOOKBACK = 30          # characters before "got ... wrong" searched for "you"
APOSTROPHES = str.maketrans({"\u2019": "'", "\u2018": "'", "\u02bc": "'"})  # iPhone and modifier apostrophes
ANY_APOSTROPHE = "['\u2019\u2018\u02bc]"  # the patterns below also match raw, unnormalized text


def _pattern(text: str) -> re.Pattern:
    """Compile ignoring case; each straight apostrophe in text also matches curly and modifier ones."""
    return re.compile(text.replace("'", ANY_APOSTROPHE), re.I)


CONFUSION_PHRASES = (
    r"i don'?t (get|understand)", r"don'?t understand", r"confus(?!ion[\s-]+matri)", r"i'?m lost",
    r"still (don'?t|not sure)", r"what'?s the difference", r"difference between",
    r"why (is|does|do|did|would|isn'?t|can'?t|not)\b", r"how do (i|you) know",
    r"got (it|this|that|them|.{0,30}) wrong", r"lost (\d+ )?points?",
    r"(keep|always) (getting|mixing|confusing)", r"mix(ed|ing)? (it |them )?up", r"makes? no sense",
    r"doesn'?t make sense", r"explain\b.{0,40}\bagain\b", r"explain (it |this |that )?(simpler|more simply|like)",
    r"so is it", r"which one", r"when do (i|you) use", r"is it .{1,40} or ",
    r"stuck", r"no idea\b", r"idk\b", r"not sure how\b", r"struggl")
CONFUSION = _pattern(r"\b(" + "|".join(CONFUSION_PHRASES) + ")")
# "you got", "youve got", "you totally got" ... wrong; not "thank you I got", where the one word between
# is I or we (or "ive" or "weve"); apostrophes are optional, as typed on a phone
BLAMES_ASSISTANT = _pattern(r"\b(?:you|u)(?:'?ve| have)?(?:\s+(?!(?:i|ive|we|weve)\b)\w+)?\s+$")
I_THOUGHT = _pattern(r"\bi thought\b")  # confusion only in a message that asks something
CORRECTION = _pattern(
    r"^\W*(not quite|close,? but|almost|that'?s not (quite )?(right|correct)|incorrect|"
    r"actually,|careful|small (mistake|error|slip)|one (mistake|error|issue)|you'?re mixing|"
    r"(a )?common (mistake|confusion|mix-?up)|good (try|attempt),? but|partly right|no,)")
HEDGES = r"(?:not|partly|partially|half|only|mostly|almost|nearly|somewhat)\b"  # "you're partly right" still corrects
SELF_FIX_PHRASES = (
    r"should(?:n'?t)?(?:'ve| have)", r"made", r"was (?:wrong|mistaken|incorrect)", r"misread", r"misspoke",
    r"misunderstood", r"miscalculated", r"miscounted", r"misstated", r"erred", r"mixed", r"meant",
    r"need to correct", r"apologi[sz]e", r"stand corrected")
OPENER = r"(?:actually|no|correction)\W+"
AGREES = OPENER + r"(?:you(?:'re| are)|that(?:'s| is))\s+(?:(?!" + HEDGES + r")\w+\s+)?(?:right|correct)\b"
FIXES_ITSELF = r"(?:actually|correction)\W+(?:i(?:'ve| have)?\s+(?:" + "|".join(SELF_FIX_PHRASES) + r")\b|my\b)"
OWNS_ERROR = OPENER + r"i(?:'m| am| was)\s+(?:wrong|mistaken|incorrect|in error)\b"
# "No, you're right", "Actually, I should have", "Actually, my mistake", "No, I'm wrong"
CONCESSION = _pattern(r"^\W*(?:" + "|".join((AGREES, FIXES_ITSELF, OWNS_ERROR)) + ")")
OWN_MISTAKE = _pattern(r"\b(?:my (?:mistake|error|bad)|i made (?:a|an) (?:\w+ )?(?:mistake|error))\b")
SELF_FIX_OPENERS = ("actually,", "no,")  # after these, "my mistake" early on marks a reply fixing its own slip


def _normalized(text: str) -> str:
    """The flattened text with curly and modifier apostrophes made straight; positions match flatten."""
    return flatten(text).translate(APOSTROPHES)


def _blames_assistant(norm: str, found: re.Match) -> bool:
    """True for a "got ... wrong" said of the assistant ("you totally got that wrong"): the student
    correcting it, not confused."""
    before = norm[max(0, found.start() - BLAME_LOOKBACK):found.start()]
    return found.group(0).lower().startswith("got ") and BLAMES_ASSISTANT.search(before) is not None


def confusion_at(text: str) -> int | None:
    """Where, in the flattened text, the student says they are stuck; None when they do not."""
    norm = _normalized(text)
    found = next((f for f in CONFUSION.finditer(norm) if not _blames_assistant(norm, f)), None)
    if not found and "?" in norm:
        found = I_THOUGHT.search(norm)
    return found.start() if found else None


def is_correction(text: str) -> bool:
    """True when a reply opens by correcting the student, not by conceding or fixing its own slip."""
    norm = _normalized(text)
    opener = CORRECTION.search(norm)
    if not opener or CONCESSION.search(norm):
        return False
    fixes_own_slip = opener.group(1).lower() in SELF_FIX_OPENERS and OWN_MISTAKE.search(norm[:CONCESSION_WINDOW])
    return not fixes_own_slip


def _words_or_files(m: Message) -> str:
    """The text of a message, or the names of its attachments when it has none (an upload alone)."""
    return m.text or ", ".join(f"[attachment {name}]" for name, _ in m.attachments)


def _signal_line(head: str, m: Message, prev: Message | None, user_only: bool) -> str | None:
    if m.role == "student":
        at = confusion_at(m.text)
        return None if at is None else f"{head} asked: “{excerpt(m.text, EXCERPT_CHARS, at)}”"
    if prev is None or not is_correction(m.text):
        return None
    line = f"{head} corrected after: “{excerpt(_words_or_files(prev), PROMPT_EXCERPT_CHARS)}”"
    return line if user_only else f"{line} → “{excerpt(m.text, REPLY_EXCERPT_CHARS)}”"


def _chat_signals(n: int, c: Chat, user_only: bool) -> list:
    """(sort key, line) for each signal in one chat. A reply's key is that of the student message
    it answers, so newest first still shows each question just before its correction."""
    found, prompt, key = [], None, ()
    for i, m in enumerate(c.messages):
        if m.role == "student":
            prompt, key = m, (m.when or c.updated or FLOOR, -n, i)
        head = f"- [{n}] {format_day(m.when or c.updated)} “{excerpt(c.title, TITLE_EXCERPT_CHARS)}”"
        line = _signal_line(head, m, prompt, user_only)
        if line:
            found.append((key + (1 if m.role == "student" else 0,), line))
    return found


def signals(picked: list, user_only: bool = False) -> list:
    """Lines where the student said they were stuck, or the assistant opened with a correction,
    newest first. With user_only the assistant's words are left out."""
    found = [item for n, c in picked for item in _chat_signals(n, c, user_only)]
    return [line for _, line in sorted(found, key=lambda item: item[0], reverse=True)]
