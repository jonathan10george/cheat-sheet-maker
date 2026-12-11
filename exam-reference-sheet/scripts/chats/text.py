"""Text helpers shared by the confusion signals, the Markdown file and the --list rows."""
from __future__ import annotations

from datetime import datetime

EXCERPT_LEAD = 60  # an excerpt starts about this many characters before the words that matched


def plural(count: int, noun: str) -> str:
    """The count and the noun, plural unless the count is 1: "1 chat", "1,200 chats"."""
    return f"{count:,} {noun}{'' if count == 1 else 's'}"


def format_day(when: datetime | None) -> str:
    """The day as YYYY-MM-DD (every date read from an export is UTC), or "no date"."""
    return when.strftime("%Y-%m-%d") if when else "no date"


def flatten(text: str) -> str:
    """The text on one line, each run of whitespace made one space."""
    return " ".join(text.split())


def excerpt(text: str, limit: int, at: int = 0) -> str:
    """About limit characters of the flattened text, from a little before position at of the
    flattened text; "…" marks each end that was cut."""
    flat = flatten(text)
    start = max(0, at - EXCERPT_LEAD)
    if start:
        space = flat.find(" ", start, at)  # begin on a whole word
        start = space + 1 if space != -1 else start
    lead, piece = ("…" if start else ""), flat[start:]
    room = limit - len(lead)
    return lead + (piece if len(piece) <= room else piece[:room - 1].rstrip() + "…")
