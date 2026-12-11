"""Text widths from the bundled TrueType fonts, with no packages.

Reads only what width needs: 'head' (units per em), 'hhea' and 'hmtx' (advance
widths) and 'cmap' (character -> glyph, formats 4 and 12). Kerning is ignored,
so callers keep a small safety margin.
"""
from __future__ import annotations

import struct
from functools import lru_cache
from pathlib import Path

from . import fonts


class Font:
    def __init__(self, path: Path):
        self.data = Path(path).read_bytes()
        self.tables = self._tables()
        self.upm = struct.unpack_from(">H", self.data, self.tables["head"] + 18)[0]
        n_metrics = struct.unpack_from(">H", self.data, self.tables["hhea"] + 34)[0]
        hmtx = self.tables["hmtx"]
        self.advances = [struct.unpack_from(">H", self.data, hmtx + 4 * i)[0] for i in range(n_metrics)]
        self.cmap = self._cmap()

    def _tables(self) -> dict:
        count = struct.unpack_from(">H", self.data, 4)[0]
        out = {}
        for i in range(count):
            tag, _check, offset, _length = struct.unpack_from(">4sIII", self.data, 12 + 16 * i)
            out[tag.decode("latin-1")] = offset
        return out

    def _cmap(self) -> dict:
        base = self.tables["cmap"]
        count = struct.unpack_from(">H", self.data, base + 2)[0]
        subtables = {}
        for i in range(count):
            plat, enc, off = struct.unpack_from(">HHI", self.data, base + 4 + 8 * i)
            subtables[(plat, enc)] = base + off
        for key in ((3, 10), (0, 4), (3, 1), (0, 3)):
            if key in subtables:
                at = subtables[key]
                fmt = struct.unpack_from(">H", self.data, at)[0]
                if fmt == 12:
                    return self._format12(at)
                if fmt == 4:
                    return self._format4(at)
        return {}

    def _format12(self, at: int) -> dict:
        groups = struct.unpack_from(">I", self.data, at + 12)[0]
        out = {}
        for g in range(groups):
            start, end, gid = struct.unpack_from(">III", self.data, at + 16 + 12 * g)
            for c in range(start, min(end, 0x2FFFF) + 1):
                out[c] = gid + (c - start)
        return out

    def _format4(self, at: int) -> dict:
        seg2 = struct.unpack_from(">H", self.data, at + 6)[0]
        ends, starts = at + 14, at + 16 + seg2
        deltas, ranges = starts + seg2, starts + 2 * seg2
        out = {}
        for i in range(seg2 // 2):
            end, start = (struct.unpack_from(">H", self.data, p + 2 * i)[0] for p in (ends, starts))
            delta = struct.unpack_from(">h", self.data, deltas + 2 * i)[0]
            roff = struct.unpack_from(">H", self.data, ranges + 2 * i)[0]
            for c in range(start, end + 1):
                if c == 0xFFFF:
                    continue
                if roff == 0:
                    gid = (c + delta) & 0xFFFF
                else:
                    gid = struct.unpack_from(">H", self.data, ranges + 2 * i + roff + 2 * (c - start))[0]
                    gid = (gid + delta) & 0xFFFF if gid else 0
                out[c] = gid
        return out

    def advance(self, char: str) -> int:
        gid = self.cmap.get(ord(char), 0)
        if gid >= len(self.advances):
            return self.advances[-1]
        return self.advances[gid] if gid else self.advances[self.cmap.get(ord("n"), 0)]

    def width_pt(self, text: str, size_pt: float) -> float:
        return sum(self.advance(ch) for ch in text) * size_pt / self.upm


@lru_cache(maxsize=4)
def font(style: str = "Regular") -> Font:
    return Font(fonts.font_files()[style])


def width_pt(text: str, size_pt: float, bold: bool = False) -> float:
    return font("Bold" if bold else "Regular").width_pt(text, size_pt)
