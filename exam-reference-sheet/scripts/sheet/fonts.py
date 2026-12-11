"""The sheet's fonts: where they live, how they are embedded, and how LibreOffice finds them.

EB Garamond is under the SIL Open Font License (assets/fonts/OFL-EBGaramond.txt)
and its fsType is 0, so embedding it in a .docx is allowed.
"""
from __future__ import annotations

import os
import tempfile
import uuid
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[2]
FONT_DIR = SKILL_ROOT / "assets" / "fonts"
FAMILY = "EB Garamond"
MONO = "Courier New"  # LibreOffice maps it to the metric-compatible Liberation Mono
LABEL_FAMILY = "Liberation Sans"  # figure labels; bundled, so SVG renderers on Linux find it
STYLES = {
    "Regular": "EBGaramond-Regular.ttf",
    "Bold": "EBGaramond-Bold.ttf",
    "Italic": "EBGaramond-Italic.ttf",
    "BoldItalic": "EBGaramond-BoldItalic.ttf",
}
# Word obfuscates the first 32 bytes of an embedded font with its 16-byte key.
OBFUSCATED_BYTES = 32
KEY_NAMESPACE = uuid.UUID("5d0c7f1e-6a4b-4f43-9b1e-3c2f0e8a7d21")
SYSTEM_FONTCONF = ("/etc/fonts/fonts.conf", "/opt/homebrew/etc/fonts/fonts.conf", "/usr/local/etc/fonts/fonts.conf")


def font_files() -> dict:
    """Style name -> font path. Raises FileNotFoundError naming the missing file."""
    out = {}
    for style, name in STYLES.items():
        path = FONT_DIR / name
        if not path.is_file():
            raise FileNotFoundError(f"missing font {path}; reinstall the skill")
        out[style] = path
    return out


def font_key(style: str) -> str:
    """A fixed GUID per style, so repeated builds produce the same file."""
    return "{" + str(uuid.uuid5(KEY_NAMESPACE, FAMILY + style)).upper() + "}"


def obfuscate(data: bytes, key: str) -> bytes:
    """XOR the first 32 bytes with the key's bytes in reverse order (ECMA-376 font obfuscation).

    The same call reverses it.
    """
    raw = bytes.fromhex(key.strip("{}").replace("-", ""))[::-1]
    head = bytes(b ^ raw[i % len(raw)] for i, b in enumerate(data[:OBFUSCATED_BYTES]))
    return head + data[OBFUSCATED_BYTES:]


def write_fontconfig(extra_dirs: tuple = ()) -> Path:
    """A fontconfig file that adds the skill's fonts to the system's, for LibreOffice on Linux."""
    work = Path(tempfile.gettempdir()) / "exam-reference-sheet-fonts"
    cache = work / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    includes = "".join(f'  <include ignore_missing="yes">{p}</include>\n' for p in SYSTEM_FONTCONF if os.path.exists(p))
    dirs = "".join(f"  <dir>{d}</dir>\n" for d in (FONT_DIR, *extra_dirs))
    conf = work / "fonts.conf"
    conf.write_text(
        '<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n<fontconfig>\n'
        f"{includes}{dirs}  <cachedir>{cache}</cachedir>\n</fontconfig>\n",
        encoding="utf-8",
    )
    return conf
