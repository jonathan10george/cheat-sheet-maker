"""Convert the .docx to PDF (and page images) with LibreOffice.

In claude.ai's sandbox, Anthropic's docx skill ships a helper that makes
LibreOffice work when AF_UNIX sockets are blocked. When it is present we call
it at run time (we never copy it). Otherwise, or when the helper itself fails,
we run soffice directly. Every failure to start LibreOffice is an OfficeError.
"""
from __future__ import annotations

import atexit
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from . import fonts

SANDBOX_HELPER_DIRS = ("/mnt/skills/public/docx/scripts",)
MAC_SOFFICE = ("/Applications/LibreOffice.app/Contents/MacOS/soffice", "/opt/homebrew/bin/soffice", "/usr/local/bin/soffice")
TIMEOUT_S = 240
STDERR_TAIL = 800
TIMEOUT_MESSAGE = (f"LibreOffice took longer than {TIMEOUT_S} s and was stopped. Close other LibreOffice "
                   "windows and try again.")
NOT_INSTALLED = ("LibreOffice (soffice) is not installed{why}. Install it, or open the .docx in Word and save it "
                 "as PDF; the build report needs the PDF to measure the fit.")


class OfficeError(RuntimeError):
    """LibreOffice is missing or failed; the message says what to do."""


def find_soffice() -> str | None:
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    return next((p for p in MAC_SOFFICE if os.path.exists(p)), None)


def _sandbox_helper() -> tuple:
    """(Anthropic's run_soffice or None, why it could not be loaded or None)."""
    override = os.environ.get("SHEET_SOFFICE_HELPER_DIR")
    for folder in ((override,) if override else ()) + SANDBOX_HELPER_DIRS:
        if folder and os.path.exists(os.path.join(folder, "office", "soffice.py")):
            if folder not in sys.path:
                sys.path.insert(0, folder)
            try:
                from office.soffice import run_soffice  # type: ignore
                return run_soffice, None
            except Exception as exc:  # an incompatible helper: plain soffice may still work
                return None, f"the sandbox helper could not be loaded: {type(exc).__name__}: {exc}"
    return None, None


@contextmanager
def _font_env():
    """Point fontconfig (Linux) at the skill's fonts for the duration of a call."""
    old = os.environ.get("FONTCONFIG_FILE")
    if platform.system() == "Linux":
        os.environ["FONTCONFIG_FILE"] = str(fonts.write_fontconfig())
    try:
        yield
    finally:
        if platform.system() == "Linux":
            if old is None:
                os.environ.pop("FONTCONFIG_FILE", None)
            else:
                os.environ["FONTCONFIG_FILE"] = old


@lru_cache(maxsize=1)
def _profile_dir() -> Path:
    """A LibreOffice profile for this process. Every conversion in one build reuses it, but it
    is never shared with another build: LibreOffice locks its profile, so two builds running at
    once on one shared profile would fail. It is removed when the process exits."""
    path = Path(tempfile.mkdtemp(prefix="exam-reference-sheet-lo-"))
    atexit.register(shutil.rmtree, path, True)
    return path


def _with_note(result: subprocess.CompletedProcess, note: str | None) -> subprocess.CompletedProcess:
    """The result, with why the helper was skipped added to the end of its output."""
    if not note:
        return result
    stdout = _text(result.stdout) + f"\n({note}; plain soffice was used instead)"
    return subprocess.CompletedProcess(result.args, result.returncode, stdout, _text(result.stderr))


def _run_plain(args: list, note: str | None) -> subprocess.CompletedProcess:
    """soffice run directly with this process's own profile. `note` says why the helper was not used."""
    soffice = find_soffice()
    if soffice is None:
        raise OfficeError(NOT_INSTALLED.format(why=f" ({note})" if note else ""))
    env = dict(os.environ)
    if platform.system() == "Linux":
        env["SAL_USE_VCLPLUGIN"] = "svp"
    profile = f"-env:UserInstallation={_profile_dir().as_uri()}"
    after = f" ({note})" if note else ""
    try:
        result = subprocess.run([soffice, profile] + args, capture_output=True, text=True, timeout=TIMEOUT_S, env=env)
    except subprocess.TimeoutExpired as exc:
        raise OfficeError(TIMEOUT_MESSAGE + after) from exc
    except OSError as exc:
        raise OfficeError(f"LibreOffice ({soffice}) could not be started: {exc}{after}") from exc
    return _with_note(result, note)


def run_convert(src: Path, outdir: Path, target: str) -> subprocess.CompletedProcess:
    """Run one LibreOffice --convert-to call. `target` is e.g. 'pdf' or a png filter string.
    Raises OfficeError, carrying the original message, when LibreOffice cannot be run."""
    args = ["--headless", "--norestore", "--convert-to", target, "--outdir", str(outdir), str(src)]
    helper, note = _sandbox_helper()
    with _font_env():
        if helper is not None:
            try:
                # The helper sets its own environment: never pass env to it.
                return helper(args, capture_output=True, text=True, timeout=TIMEOUT_S)
            except subprocess.TimeoutExpired as exc:
                raise OfficeError(TIMEOUT_MESSAGE) from exc
            except Exception as exc:  # FileNotFoundError, a failed shim compile, ...: try plain soffice
                note = f"the sandbox helper failed: {type(exc).__name__}: {exc}"
        return _run_plain(args, note)


def _text(output) -> str:
    if isinstance(output, bytes):
        return output.decode("utf-8", errors="replace")
    return output or ""


def _remove_old(pdf: Path) -> None:
    """An older PDF (an earlier pass or build) must never pass for this conversion's."""
    try:
        pdf.unlink()
    except FileNotFoundError:
        return
    except OSError as exc:
        raise OfficeError(f"cannot replace {pdf} ({exc.strerror or exc}); close it in other programs and "
                          "build again") from exc


def to_pdf(docx: Path) -> Path:
    """Convert docx -> pdf beside it. Raises OfficeError with LibreOffice's exit code and output on failure."""
    docx = Path(docx).resolve()
    pdf = docx.with_suffix(".pdf")
    _remove_old(pdf)
    result = run_convert(docx, docx.parent, "pdf")
    if not pdf.is_file() or pdf.stat().st_size == 0:
        tail = (_text(result.stderr) + _text(result.stdout))[-STDERR_TAIL:].strip()
        raise OfficeError(f"LibreOffice did not write {pdf.name} (exit {result.returncode}). Output: {tail or 'none'}")
    return pdf
