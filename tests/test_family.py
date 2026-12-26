"""All skills of the family keep the same form: short, honest about helper files, and silent in a session that does not use them."""
import collections
import csv
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FAMILY = sorted(p for p in (ROOT / "skills").glob("beast-*") if (p / "SKILL.md").is_file())
SCRIPTS = sorted(p for p in (ROOT / "skills").glob("*/scripts/*.py"))


def parts(folder):
    head, body = re.match(r"---\n(.*?)\n---\n(.*)", (folder / "SKILL.md").read_text(encoding="utf-8"), re.S).groups()
    return dict(re.findall(r"^([\w-]+): (.*)$", head, re.M)), body


class Texts(unittest.TestCase):
    def test_there_are_twenty(self):
        self.assertEqual(len(FAMILY), 20)

    def test_head_and_length(self):
        for folder in FAMILY:
            with self.subTest(folder.name):
                head, body = parts(folder)
                self.assertEqual(head["name"], folder.name)
                self.assertEqual(head["disable-model-invocation"], "true")  # Nothing of it is loaded before the user or the manager asks
                self.assertLessEqual(set(head), {"name", "description", "argument-hint", "disable-model-invocation", "allowed-tools"})
                self.assertLessEqual(len(head["description"]), 300)
                self.assertTrue(200 <= len(body.split()) <= 510, len(body.split()))

    def test_every_path_in_a_text_exists(self):
        for folder in FAMILY:
            for path in re.findall(r"\$\{CLAUDE_SKILL_DIR\}/([\w./-]+\w)", (folder / "SKILL.md").read_text(encoding="utf-8")):
                with self.subTest(f"{folder.name}: {path}"):
                    self.assertTrue((folder / path).exists())

    def test_what_a_blind_reader_marked_down_stays_out(self):
        for folder in FAMILY:
            with self.subTest(folder.name):
                _, body = parts(folder)
                self.assertRegex(body, r"\*\*(Report|Return|Length:)\*\*")
                if "temporary" in body:  # A helper file in the user's project is litter
                    self.assertRegex(body, r"temporary (folder|copy)")
                self.assertNotRegex(body, "[\u2014\u2013]|\\bleverage|\\brobust|\\bseamless|\\bdelve")

    def test_every_program_starts_also_where_python_looks_in_no_folder_by_itself(self):
        """PYTHONSAFEPATH=1, a setting of careful people, keeps a program from finding the files beside it."""
        programs = [p for p in SCRIPTS if "argparse.ArgumentParser(" in p.read_text(encoding="utf-8")]
        self.assertGreater(len(programs), 18)
        env = {**os.environ, "PYTHONSAFEPATH": "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "ascii"}
        for path in programs:
            with self.subTest(path.name):
                r = subprocess.run([sys.executable, str(path), "--help"], capture_output=True, env=env)
                self.assertEqual((r.returncode, r.stderr), (0, b""))

    def test_only_the_brief_knows_a_way_to_the_network(self):
        for path in SCRIPTS:
            with self.subTest(path.name):
                self.assertNotRegex(path.read_text(encoding="utf-8"), r"(?m)^\s*(?:import|from) (?:.*\b)?(?:urllib\.request|http\.client|socket|ftplib|smtplib|requests|ssl)\b")


class Pages(unittest.TestCase):
    def test_a_text_in_the_code_page_of_windows_through_a_pipe(self):
        """PowerShell and cmd hand a file on as it is, and an old one is not UTF-8."""
        plan = "type: flow\ntitle: Gr\u00f6\u00dfe\nM\u00fcller -> K\u00f6ln: Stra\u00dfe\n"
        with tempfile.TemporaryDirectory() as folder:
            for encoding in ("cp1252", "utf-8", "utf-8-sig", "utf-16"):
                out = Path(folder) / f"{encoding}.svg"
                subprocess.run([sys.executable, str(ROOT / "skills/beast-draw/scripts/draw.py"), "make", "-", "--out", str(out)], input=plan.encode(encoding), capture_output=True, check=True, env={**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONDONTWRITEBYTECODE": "1"})
                self.assertIn("M\u00fcller", out.read_text(encoding="utf-8"), encoding)
        for path in ROOT.glob("skills/beast-*/scripts/*.py"):      # The same for every program that reads a text from a pipe
            self.assertEqual("sys.stdin.read()" in path.read_text(encoding="utf-8"), path.name == "shared.py", path)

    def test_the_written_commands_for_the_trial_cases_find_some(self):
        """Claude Code reads the cases of the folder that it is given, and of no folder below `skills` if that is the whole repository."""
        found = [(name, m) for name in ("README.md", "CONTRIBUTING.md", "skills/beast/references/improve.md") for m in re.findall(r"claude plugin eval (\S+)", (ROOT / name).read_text(encoding="utf-8"))]
        self.assertGreaterEqual(len(found), 2)
        for name, target in found:
            self.assertTrue(list((ROOT / target.replace("<copy>/", "") / "evals").glob("*/prompt.md")), (name, target))
        self.assertNotIn("evals", (ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))

    def test_the_comparison_with_other_skills_counts_right(self):
        with open(ROOT / "evidence/compare.csv", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        count, page = collections.Counter(r["covered"] for r in rows), (ROOT / "docs/compare.md").read_text(encoding="utf-8")
        self.assertIn(f"That makes {len(rows)} entries", page)
        for start, word in (("| Yes |", "yes"), ("that you may notice |", "partly"), ("| No |", "no"), ("such as its installer |", "only for itself")):
            self.assertIn(f"{start} {count[word]} |", page)
        self.assertEqual([r["skill"] for r in rows if r["covered"] in ("partly", "no") and not r["what is missing"]], [])
        names = {"manager", *(p.name[6:] for p in FAMILY)}
        self.assertEqual({x for r in rows for x in r["beast"].split("+") if x} - names, set())

    def test_the_marks_on_the_page_are_those_of_the_judges(self):
        with open(ROOT / "evidence/duels.csv", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        page, readme = ((ROOT / name).read_text(encoding="utf-8") for name in ("docs/compare.md", "README.md"))
        shown = lambda marks: f"{int(sum(marks) / len(marks) * 10 + .5) / 10:.1f}"
        last = [r for r in rows if r["round"] == max(x["round"] for x in rows if x["beast skill"] == r["beast skill"])]  # A corrected text was compared again
        for job in {r["beast skill"] for r in rows}:
            ours, theirs = (shown([float(r[k]) for r in last if r["beast skill"] == job]) for k in ("mark beast", "mark original"))
            self.assertRegex(page, rf"(?m)^\| `{job[6:]}`(?: \*)? \| {ours} \| .+ \| {theirs} \| ", job)
        ours, theirs = (shown([float(r[k]) for r in last]) for k in ("mark beast", "mark original"))
        first = collections.Counter(r["judge put first"] for r in last)
        self.assertIn(f"| **Average** | **{ours}** | | **{theirs}** | {first['beast']} to {first['original']}", page)
        self.assertIn(f"{ours} for beast and {theirs} for the originals on average. They put beast first {first['beast']} times, the original {first['original']} times", readme)


if __name__ == "__main__":
    unittest.main()
