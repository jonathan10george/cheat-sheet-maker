"""The ChatGPT and Claude export formats, read into Chat and Message; picking chats by number, id, day or text."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone

from .loading import ExportError

FLOOR = datetime.min.replace(tzinfo=timezone.utc)
SKIP_TYPES = {"thoughts", "reasoning_recap", "user_editable_context", "model_editable_context",
              "tether_browsing_display", "tether_quote", "system_error", "execution_output", "code",
              "computer_output"}
FRACTION = re.compile(r"(\d\d:\d\d:\d\d)\.(\d+)")
PARSE_ERRORS = (AttributeError, TypeError, ValueError, KeyError, IndexError,
                RecursionError)  # str() of a value nested too deep, which newer json reads


@dataclass(frozen=True)
class Message:
    role: str                 # "student" or "assistant"
    text: str
    when: datetime | None
    attachments: tuple = ()   # (file name, extracted text or "")


@dataclass(frozen=True)
class Chat:
    source: str               # "ChatGPT" or "Claude"
    id: str
    title: str
    created: datetime | None
    updated: datetime | None
    messages: tuple


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value) -> list:
    return value if isinstance(value, list) else []


def _str(value) -> str:
    return value if isinstance(value, str) else ""


def _ts(value) -> datetime | None:
    """A UTC datetime from epoch seconds or an ISO 8601 string; None when it cannot be converted."""
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            return datetime.fromtimestamp(value, tz=timezone.utc)
        if isinstance(value, str) and value.strip():
            return _iso(value.strip())
    except (OverflowError, ValueError, OSError):
        return None
    return None


def _iso(text: str) -> datetime:
    """ISO 8601 that Python 3.9 also reads: Z for UTC, and any number of fraction digits."""
    text = FRACTION.sub(lambda m: f"{m.group(1)}.{(m.group(2) + '000000')[:6]}", text.replace("Z", "+00:00"))
    parsed = datetime.fromisoformat(text)
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _parts_text(parts) -> str:
    out = []
    for p in _list(parts):
        if isinstance(p, str):
            out.append(p)
        elif isinstance(p, dict) and isinstance(p.get("text"), str):
            out.append(p["text"])
        elif isinstance(p, dict) and "image" in str(p.get("content_type", "")):
            pointer = str(p.get("asset_pointer", "")).rsplit("/", 1)[-1]
            out.append(f"[image {pointer}]".replace(" ]", "]"))
    return "\n".join(s for s in out if s.strip())


def _canvas_text(content: dict) -> str:
    """The document of a ChatGPT canvas (code holding JSON with a "content" string), or ""."""
    if content.get("content_type") != "code":
        return ""
    raw = content.get("text") if isinstance(content.get("text"), str) else _parts_text(content.get("parts"))
    try:
        doc = json.loads(raw)
    except (ValueError, RecursionError):
        return ""
    return _str(doc.get("content")).strip() if isinstance(doc, dict) else ""


def _chatgpt_message(m) -> Message | None:
    if not isinstance(m, dict):
        return None
    role, meta, content = _dict(m.get("author")).get("role"), _dict(m.get("metadata")), _dict(m.get("content"))
    if role not in ("user", "assistant") or meta.get("is_visually_hidden_from_conversation"):
        return None
    when = _ts(m.get("create_time"))
    canvas = _canvas_text(content) if role == "assistant" else ""
    if canvas:
        return Message("assistant", "[canvas] " + canvas, when)
    if meta.get("is_user_system_message") or str(content.get("content_type")) in SKIP_TYPES:
        return None
    if role == "assistant" and m.get("recipient") not in (None, "all"):
        return None
    text = (_parts_text(content.get("parts")) or _str(content.get("text"))).strip()
    attached = tuple((str(a.get("name") or "file"), "") for a in _list(meta.get("attachments")) if isinstance(a, dict))
    if not text and not attached:
        return None
    return Message("student" if role == "user" else "assistant", text, when, attached)


def _number(value) -> float:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and value == value  # not NaN
    return float(value) if ok else 0.0


def _last_leaf(mapping: dict):
    leaves = [(_number(_dict(_dict(n).get("message")).get("create_time")), k)
              for k, n in mapping.items() if not _dict(n).get("children")]
    return max(leaves)[1] if leaves else None


def _chatgpt(c: dict) -> Chat:
    """Walk the branch the student last saw: current_node up to the root, then reverse."""
    mapping = _dict(c.get("mapping"))
    node_id = c.get("current_node") if c.get("current_node") in mapping else _last_leaf(mapping)
    path, seen = [], set()
    while node_id in mapping and node_id not in seen:
        seen.add(node_id)
        node = _dict(mapping[node_id])
        path.append(node.get("message"))
        node_id = node.get("parent")
    msgs = tuple(m for m in (_chatgpt_message(x) for x in reversed(path)) if m)
    return Chat("ChatGPT", str(c.get("conversation_id") or c.get("id") or ""), str(c.get("title") or "Untitled"),
                _ts(c.get("create_time")), _ts(c.get("update_time")), msgs)


def _claude_block_text(block) -> str:
    """The words of one content block: its text, or the document of an artifact."""
    block = _dict(block)
    if block.get("type") == "text":
        return _str(block.get("text"))
    if block.get("type") == "tool_use" and block.get("name") == "artifacts":
        content = _str(_dict(block.get("input")).get("content")).strip()
        return "[artifact] " + content if content else ""
    return ""


def _claude_message(m) -> Message | None:
    if not isinstance(m, dict) or m.get("sender") not in ("human", "assistant"):
        return None
    text = "\n".join(t for t in map(_claude_block_text, _list(m.get("content"))) if t)
    text = (text or _str(m.get("text"))).strip()
    files = [a for a in _list(m.get("attachments")) + _list(m.get("files")) if isinstance(a, dict)]
    attached = tuple((str(a.get("file_name") or "file"), _str(a.get("extracted_content"))) for a in files)
    if not text and not attached:
        return None
    return Message("student" if m["sender"] == "human" else "assistant", text, _ts(m.get("created_at")), attached)


def _claude(c: dict) -> Chat:
    msgs = tuple(m for m in (_claude_message(x) for x in _list(c.get("chat_messages"))) if m)
    return Chat("Claude", str(c.get("uuid") or ""), str(c.get("name") or "Untitled"),
                _ts(c.get("created_at")), _ts(c.get("updated_at")), msgs)


def _conversations(raw) -> list:
    """The entries of one conversations.json that look like ChatGPT or Claude conversations."""
    items = raw.get("conversations", raw) if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        raise ExportError("conversations.json does not hold a list of conversations")
    return [c for c in items if isinstance(c, dict) and ("mapping" in c or "chat_messages" in c)]


def parse_chats(raws: list) -> tuple:
    """(chats with at least one message, newest first, as --list numbers them; how many
    conversations were too malformed to read and were skipped)."""
    chats, skipped = [], 0
    for c in (c for raw in raws for c in _conversations(raw)):
        try:
            chats.append(_chatgpt(c) if "mapping" in c else _claude(c))
        except PARSE_ERRORS:
            skipped += 1
    kept = [c for c in chats if c.messages]
    return sorted(kept, key=lambda c: (c.updated or c.created or FLOOR, c.id), reverse=True), skipped


def chats_from(raws: list) -> list:
    """Every readable chat with at least one message, newest first (the order --list numbers them in)."""
    return parse_chats(raws)[0]


def select(chats: list, ids: set, grep, since: date | None, until: date | None) -> list:
    """(number, chat) pairs that pass every filter; numbers match --list. Dates are UTC days."""
    picked = []
    for n, c in enumerate(chats, 1):
        when = (c.updated or c.created)
        if ids and str(n) not in ids and c.id not in ids:
            continue
        if since and (not when or when.date() < since) or until and (not when or when.date() > until):
            continue
        if grep and not (grep.search(c.title) or any(grep.search(m.text) for m in c.messages)):
            continue
        picked.append((n, c))
    return picked
