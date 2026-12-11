"""Reading an export: the .zip, the folder it unzips to, or a conversations.json file, within size limits."""
from __future__ import annotations

import json
import os
import re
import stat
import zipfile
import zlib
from pathlib import Path

MAX_JSON_BYTES = 768 * 1024 * 1024
MEMBER = re.compile(r"(^|/)conversations[^/]*\.json$", re.I)
ZIP_MAGIC = b"PK\x03\x04"
ENCRYPTED_FLAG = 0x1
ZIP_ERRORS = (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error)


class ExportError(Exception):
    """The export could not be read; the message says what to do."""


def _check_size(size: int, name: str) -> None:
    if size > MAX_JSON_BYTES:
        raise ExportError(f"{name} is over {MAX_JSON_BYTES // 2**20} MB; export a shorter date range")


def _decode(data: bytes, name: str):
    _check_size(len(data), name)
    try:
        return json.loads(data.decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:  # bad UTF-8 or JSON, an integer too long, nesting too deep
        raise ExportError(f"{name} is not valid JSON ({exc}); use the file from the export as it came") from exc


def export_files(path: Path) -> list:
    """The conversations*.json files a folder export holds, or the export file itself."""
    if path.is_dir():
        return sorted({*path.glob("conversations*.json"), *path.glob("*/conversations*.json")})
    return [path]


def _looks_like_zip(path: Path) -> bool:
    with path.open("rb") as f:
        return path.suffix.lower() == ".zip" or f.read(len(ZIP_MAGIC)) == ZIP_MAGIC


def _read_member(z: zipfile.ZipFile, info: zipfile.ZipInfo):
    if info.flag_bits & ENCRYPTED_FLAG:
        raise ExportError(f"{info.filename} in the .zip is password-protected; unzip it with its password "
                          "and pass conversations.json")
    _check_size(info.file_size, info.filename)
    with z.open(info) as f:
        return _decode(f.read(MAX_JSON_BYTES + 1), info.filename)


def _load_zip(path: Path) -> list:
    try:
        with zipfile.ZipFile(path) as z:
            members = [i for i in z.infolist() if not i.is_dir() and MEMBER.search(i.filename)]
            if not members:
                raise ExportError(f"{path.name} has no conversations.json; is it a ChatGPT or Claude data export?")
            return [_read_member(z, info) for info in members]
    except ZIP_ERRORS as exc:  # damaged, password-protected or unusually compressed
        raise ExportError(f"{path.name} could not be read ({exc}); download the export again, "
                          "or unzip it and pass conversations.json") from exc


def _kind(path: Path) -> int:
    """The path's file mode. The real reason a path cannot be read (no search permission on a folder,
    a name too long) is reported as such: newer Pythons' Path.is_dir() and is_file() return False
    for those, which would read as "does not exist"."""
    try:
        return os.stat(path).st_mode
    except FileNotFoundError:
        raise ExportError(f"{path} does not exist") from None
    except OSError as exc:
        raise ExportError(f"cannot read {path}: {exc.strerror or exc}") from exc


def _folder_files(path: Path) -> list:
    """The conversations*.json files of a folder export, each a regular file within the size limit."""
    os.listdir(path)  # raises for a folder that cannot be listed, which glob would take for an empty one
    files = export_files(path)
    if not files:
        raise ExportError(f"no conversations.json in {path}; pass the export .zip or the folder it unzips to")
    for f in files:
        if not stat.S_ISREG(_kind(f)):  # reading a pipe would wait forever
            raise ExportError(f"{f} is not a file; pass the export .zip, its folder or conversations.json")
        _check_size(f.stat().st_size, f.name)
    return files


def _load_file(path: Path, mode: int) -> list:
    if not stat.S_ISREG(mode):
        raise ExportError(f"{path} is not a file or a folder; pass the export .zip, its folder or conversations.json")
    if zipfile.is_zipfile(path):
        return _load_zip(path)
    if _looks_like_zip(path):
        raise ExportError(f"{path.name} looks like an incomplete .zip: download the export again, "
                          "or unzip it and pass conversations.json")
    _check_size(path.stat().st_size, path.name)
    return [_decode(path.read_bytes(), path.name)]


def load_raw(path: Path) -> list:
    """The parsed contents of every conversations*.json in a zip, a folder or a single file."""
    mode = _kind(path)
    try:
        if stat.S_ISDIR(mode):
            return [_decode(f.read_bytes(), f.name) for f in _folder_files(path)]
        return _load_file(path, mode)
    except OSError as exc:  # no read permission on the folder or a file, or a disk error
        raise ExportError(f"cannot read {exc.filename or path}: {exc.strerror or exc}") from exc
