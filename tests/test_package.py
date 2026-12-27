"""The uploads: only accepted keys, one SKILL.md, nothing missing, and the folded family still works."""
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("package_tool", ROOT / "tools" / "package.py")
package = importlib.util.module_from_spec(spec)
spec.loader.exec_module(package)
ALLOWED = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}


class Package(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="beast package é ")
        cls.out = Path(cls.temp.name).resolve()
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        for folder in ("one", "two"):
            subprocess.run([sys.executable, str(ROOT / "tools" / "package.py"), str(cls.out / folder)], check=True, capture_output=True, env=env)
        cls.boxes = sorted((cls.out / "one").glob("*.skill"))

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_only_what_an_upload_accepts(self):
        self.assertGreater(len(self.boxes), 5)
        for box in self.boxes:
            with zipfile.ZipFile(box) as z:
                names = z.namelist()
                self.assertEqual(names[0], f"{box.stem}/SKILL.md")
                self.assertEqual(sum(n.endswith("SKILL.md") for n in names), 1, box.name)
                self.assertFalse([n for n in names if re.search(r"/(?:evals|tests|__pycache__)/|\.pyc$|/\.|\\", n)], box.name)
                self.assertFalse([n for n in names if n.split("/")[0] != box.stem], box.name)
                text = z.read(names[0]).decode("utf-8")
            head, body = package.split(text)
            keys = set(re.findall(r"(?m)^([A-Za-z-]+):", head))
            self.assertLessEqual(keys, ALLOWED, box.name)
            self.assertIn(f"name: {box.stem}", head)
            about = re.search(r"(?m)^description: (.*)$", head).group(1)
            self.assertLessEqual(len(about), 1024)
            self.assertNotRegex(about, r"[<>]")
            self.assertNotIn('"$0"', body, box.name)
            self.assertNotIn("output-style", body, box.name)  # Only the plugin has a style

    def test_the_same_input_gives_the_same_file(self):
        for box in self.boxes:
            self.assertEqual(box.read_bytes(), (self.out / "two" / box.name).read_bytes(), box.name)

    def test_the_folded_family_works(self):
        with zipfile.ZipFile(self.out / "one" / "beast.skill") as z:
            z.extractall(self.out / "used")
        script = self.out / "used" / "beast" / "scripts" / "beast.py"
        env = {**os.environ, "HOME": str(self.out), "USERPROFILE": str(self.out), "PYTHONDONTWRITEBYTECODE": "1"}
        run = lambda *a: subprocess.run([sys.executable, str(script), *a], env=env, cwd=self.out, capture_output=True, text=True, encoding="utf-8")
        for name in package.members():
            r = run("use", name)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("${CLAUDE_SKILL_DIR}", r.stdout)
            self.assertNotIn("output-style", r.stdout)
            for path in re.findall(r"\"([^\"\n]*?/scripts/\w+\.py)\"", r.stdout):
                self.assertTrue(Path(path).resolve().is_file(), (name, path))
        self.assertIn("beast-review", run("find", "review my changes").stdout)

    def test_files_that_the_text_names_are_in_the_package(self):
        for box in self.boxes:
            with zipfile.ZipFile(box) as z:
                names = set(z.namelist())
                text = z.read(f"{box.stem}/SKILL.md").decode("utf-8")
            for path in re.findall(r"\$\{CLAUDE_SKILL_DIR\}/((?:scripts|references)/[\w./-]+\w)", text) + re.findall(r"`(references/[\w./-]+\.md)`", text):
                self.assertIn(f"{box.stem}/{path}", names, box.name)


if __name__ == "__main__":
    unittest.main()
