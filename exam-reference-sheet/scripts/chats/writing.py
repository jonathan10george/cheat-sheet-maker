"""Writing the output where a plain write would, without losing an old file to a failed run."""
from __future__ import annotations

import contextlib
import errno
import os
import stat
import tempfile
from pathlib import Path

NO_TEMP_ERRNOS = (errno.EACCES, errno.EPERM, errno.ENOENT)  # a folder that takes no new file


def _plain_write_mode(path: Path) -> int:
    """The permissions a plain write would leave: the old file's, else the default under the umask."""
    try:
        return stat.S_IMODE(path.stat().st_mode)
    except OSError:
        umask = os.umask(0)
        os.umask(umask)
        return 0o666 & ~umask


def _file_kind(path: Path) -> str:
    """Whether path is a regular "file", some "other" thing (a device, pipe or folder) or "missing"
    (it cannot be looked up)."""
    try:
        mode = os.stat(path).st_mode
    except OSError:
        return "missing"
    return "file" if stat.S_ISREG(mode) else "other"


def _write_in_place(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", errors="replace") as f:  # lone surrogates become "?"
        f.write(text)


def _rename_over(fd: int, tmp: str, target: Path, text: str) -> None:
    """Fill the temporary file tmp (open as fd), then rename it over target; on failure remove it."""
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="replace") as f:  # lone surrogates become "?"
            f.write(text)
        os.chmod(tmp, _plain_write_mode(target))  # mkstemp makes the file private (0600)
        os.replace(tmp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def write_atomic(path: Path, text: str) -> None:
    """Write text where a plain write would (through symlinks, straight into a device or pipe such as
    /dev/stdout, never over a read-only file), but replace a regular file through a temporary file in its
    folder, so a failed run leaves any old file whole."""
    kind = _file_kind(path)
    if kind == "other":
        _write_in_place(path, text)
        return
    if kind == "file" and not os.access(path, os.W_OK):
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(path))
    target = Path(os.path.realpath(path))
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp")
    except OSError as exc:
        if kind != "file" or exc.errno not in NO_TEMP_ERRNOS:
            raise
        _write_in_place(path, text)  # the folder takes no new file (/dev/fd on macOS): write the file itself
        return
    _rename_over(fd, tmp, target, text)
