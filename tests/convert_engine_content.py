"""Turn one of the Mac engine's content modules (Python data) into the skill's content JSON.

Test-fixture maker only: python3 -I convert_engine_content.py content16 bio-final 19 200
Never point it at make8.py or make9.py: importing those rewrites other content files.
"""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[2] / "engine"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
FIG_REL = "../../../engine/fig"
COLORS = {"u0": "gray", "u1": "yellow", "u2": "green", "u3": "blue", "u4": "orange", "u5": "purple"}
BIO_HEAD = "BIO ### FINAL"
BIO_LEGEND = [("Midterm 1", "u1"), ("Midterm 2", "u2"), ("Midterm 3", "u3"), ("Lab", "u4"), ("Paper", "u5")]


def block(t: tuple) -> dict:
    kind = t[0]
    if kind == "sec":
        _, title, short, tag, unit = t
        return {"type": "section", "title": title, "short": short, "tag": tag, "unit": unit}
    if kind == "it":
        out = {"type": "item", "label": t[1], "text": t[2], "kind": t[3] if len(t) > 3 else "fact"}
        return {**out, **(t[4] if len(t) > 4 else {})}
    if kind in ("p", "box"):
        return {"type": "text" if kind == "p" else "box", "text": t[1]}
    if kind == "fig":
        return {"type": "figure", "src": f"{FIG_REL}/{t[1]}.png", **({"alt": t[2]} if len(t) > 2 else {})}
    if kind == "tbl":
        return {"type": "table", "rows": t[1], "widths": t[2], **(t[3] if len(t) > 3 else {})}
    if kind == "rows":
        return {"type": "rows", "rows": t[1], **(t[2] if len(t) > 2 else {})}
    if kind == "colbreak":
        return {"type": "colbreak"}
    raise ValueError(f"unknown block {kind}")


def convert(modname: str, sz: int, line: int) -> dict:
    if not modname.startswith("content"):
        raise SystemExit("only content*.py modules")
    sys.path.insert(0, str(ENGINE))
    mod = importlib.import_module(modname)
    legend = getattr(mod, "LEGEND", BIO_LEGEND)
    used = {b[4] for side in mod.SIDES for b in side if b[0] == "sec"}
    units = [{"id": uid, "name": name, "color": COLORS[uid]} for name, uid in legend]
    units += [{"id": uid, "name": "General", "color": COLORS[uid], "legend": False}
              for uid in sorted(used - {u for _, u in legend})]
    sides = [{"label": t1, "subtitle": t2, "blocks": [block(b) for b in side]}
             for side, (t1, t2) in zip(mod.SIDES, mod.TITLES)]
    head = getattr(mod, "HEAD", BIO_HEAD)
    return {"format": "exam-reference-sheet/1", "title": head,
            "doc_title": getattr(mod, "DOC_TITLE", head.title() + " notes"),
            "rules": {"paper": "letter", "sides_allowed": len(sides), "mode": "typed"},
            "layout": {"body_pt": sz / 2, "line_pt": line / 20}, "units": units, "sides": sides}


if __name__ == "__main__":
    mod, out, sz, line = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
    FIXTURES.mkdir(exist_ok=True)
    path = FIXTURES / f"{out}.json"
    path.write_text(json.dumps(convert(mod, sz, line), ensure_ascii=False, indent=1), encoding="utf-8")
    print(path)
