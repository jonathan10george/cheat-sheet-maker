"""Zip the skill folder for upload (Settings > Capabilities > Skills > Upload skill).

Same layout and exclusions as the skill-creator's packager: the folder itself at the top of
the archive, without __pycache__, *.pyc, .DS_Store or a root-level evals/ folder.
Usage: python3 -I package_zip.py SKILL_DIR OUT_DIR   (OUT_DIR must be outside SKILL_DIR)
"""
import fnmatch
import hashlib
import sys
import zipfile
from pathlib import Path

EXCLUDE_DIRS = {"__pycache__", "node_modules"}
EXCLUDE_FILES = {".DS_Store"}
EXCLUDE_GLOBS = ("*.pyc",)
ROOT_EXCLUDE_DIRS = {"evals"}
USAGE = "usage: python3 -I package_zip.py SKILL_DIR OUT_DIR"


def excluded(rel: Path) -> bool:
    parts = rel.parts
    if any(p in EXCLUDE_DIRS for p in parts):
        return True
    if len(parts) > 1 and parts[1] in ROOT_EXCLUDE_DIRS:
        return True
    return rel.name in EXCLUDE_FILES or any(fnmatch.fnmatch(rel.name, g) for g in EXCLUDE_GLOBS)


def _is_folder(path: Path, folder: Path) -> bool:
    """Whether path is that folder on disk, however it is spelled: in other letter case on a
    case-insensitive volume (macOS, Windows), or through a link."""
    try:
        return path.exists() and path.samefile(folder)
    except OSError:
        return False


def inside(out: Path, skill: Path) -> bool:
    """Whether out is the skill folder or a folder in it. Each part of out that exists is compared with
    the skill folder by file identity, not by its text."""
    return any(_is_folder(p, skill) for p in (out, *out.parents))


def main(skill_dir: str, out_dir: str) -> int:
    skill = Path(skill_dir).resolve()
    if not (skill / "SKILL.md").is_file():
        print(f"no SKILL.md in {skill}", file=sys.stderr)
        return 2
    out = Path(out_dir).resolve()
    if inside(out, skill):
        print(f"OUT_DIR {out} is inside the skill folder; the zip would pack itself next time", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{skill.name}.zip"
    files = sorted(p for p in skill.rglob("*") if p.is_file() and not excluded(p.relative_to(skill.parent)))
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.relative_to(skill.parent))
    with zipfile.ZipFile(target) as z:
        bad = z.testzip()
        names = z.namelist()
    if bad:
        print(f"corrupt member {bad}", file=sys.stderr)
        return 1
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    print(f"{target} {target.stat().st_size / 1e6:.2f} MB, {len(names)} files, sha256 {digest[:16]}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(USAGE, file=sys.stderr)
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2]))
