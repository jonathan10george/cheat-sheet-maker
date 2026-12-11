"""The upload zip: the skill folder at the top, caches and evals left out, and clear errors.
Run from skill/tests: python3 -I -m unittest discover -s . -p 'test_*.py' -v"""
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

PACKAGER = Path(__file__).resolve().parents[1] / "package_zip.py"


def run(*args):
    return subprocess.run([sys.executable, "-I", str(PACKAGER), *map(str, args)],
                          capture_output=True, text=True, timeout=60)


def make_skill(root: Path) -> Path:
    skill = root / "demo-skill"
    files = {
        "SKILL.md": "---\nname: demo-skill\n---\n",
        "scripts/tool.py": "print('hi')\n",
        "scripts/__pycache__/tool.cpython-312.pyc": "x",
        "scripts/stray.pyc": "x",
        ".DS_Store": "x",
        "evals/evals.json": "{}",
        "references/evals/notes.md": "kept: only a root-level evals/ is left out\n",
    }
    for rel, text in files.items():
        path = skill / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return skill


class PackageZip(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.skill = make_skill(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_zip_holds_the_skill_folder_without_caches_or_evals(self):
        result = run(self.skill, self.root / "dist")
        self.assertEqual(result.returncode, 0, result.stderr)
        with zipfile.ZipFile(self.root / "dist" / "demo-skill.zip") as z:
            names = sorted(z.namelist())
        self.assertEqual(names, ["demo-skill/SKILL.md", "demo-skill/references/evals/notes.md",
                                 "demo-skill/scripts/tool.py"])

    def test_no_arguments_prints_usage_and_exits_2(self):
        result = run()
        self.assertEqual(result.returncode, 2)
        self.assertIn("usage:", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_folder_without_skill_md_is_refused(self):
        result = run(self.root, self.root / "dist")
        self.assertEqual(result.returncode, 2)
        self.assertIn("no SKILL.md", result.stderr)

    def test_out_dir_inside_the_skill_is_refused(self):
        result = run(self.skill, self.skill / "dist")
        self.assertEqual(result.returncode, 2)
        self.assertIn("inside the skill folder", result.stderr)
        self.assertFalse((self.skill / "dist").exists())

    def other_spellings(self) -> dict:
        """Paths of the skill folder that differ from it as text: in other letter case on a volume that
        ignores case (macOS, Windows), and through the data volume that macOS links its folders from."""
        found = {"letter case": self.root / "DEMO-SKILL",
                 "data volume": Path("/System/Volumes/Data") / str(self.skill.resolve()).lstrip("/")}
        return {kind: path for kind, path in found.items() if path.exists() and path.samefile(self.skill)}

    def test_out_dir_inside_the_skill_by_another_spelling_is_refused(self):
        spellings = self.other_spellings()
        if not spellings:
            self.skipTest("this volume spells each folder one way only")
        for kind, folder in spellings.items():
            with self.subTest(kind=kind):
                result = run(self.skill, folder / "dist")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("inside the skill folder", result.stderr)
                self.assertFalse((self.skill / "dist").exists())

    def test_out_dir_through_a_link_into_the_skill_is_refused(self):
        (self.root / "linked").symlink_to(self.skill / "scripts", target_is_directory=True)
        result = run(self.skill, self.root / "linked" / "dist")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("inside the skill folder", result.stderr)
        self.assertFalse((self.skill / "scripts" / "dist").exists())

    def test_rebuilding_replaces_the_old_zip(self):
        self.assertEqual(run(self.skill, self.root / "dist").returncode, 0)
        (self.skill / "scripts" / "tool.py").unlink()
        self.assertEqual(run(self.skill, self.root / "dist").returncode, 0)
        with zipfile.ZipFile(self.root / "dist" / "demo-skill.zip") as z:
            self.assertNotIn("demo-skill/scripts/tool.py", z.namelist())


if __name__ == "__main__":
    unittest.main()
