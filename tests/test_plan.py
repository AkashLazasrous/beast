"""beast-plan: a plan with a gap is not called ready, what was approved does not change in silence, and a review comes to an end."""
import contextlib
import datetime
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.update(GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="maintenance.auto", GIT_CONFIG_VALUE_0="false",  # Or a new Git still tidies up while a test deletes its folder
                  GIT_CONFIG_KEY_1="commit.gpgsign", GIT_CONFIG_VALUE_1="false")  # Or every commit asks a user who signs for a password
ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "beast-plan"
SCRIPT = SKILL / "scripts" / "plan.py"
sys.path.insert(0, str(SCRIPT.parent))
spec = importlib.util.spec_from_file_location("plan", SCRIPT)
plan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plan)
sys.path.pop(0)

SPEC = """# Waiting list for the pottery course

A course has 12 places. Today the office writes down by hand who wants to come when it is full.

## Requirements

- R1: Somebody can join the waiting list of a full course with a name and a mail address.
- R2: The same address can be on the list of a course only once.
- R3: When a place gets free, the first person on the list gets a mail with a link that works for 48 hours.
- R4: If the link is not used in time, the next person gets the mail.
- R5: The office can see the list in the order of joining.

## Not included

- Paying for the place.
"""
JOIN = """## Step 1: Join the list
Covers: R1, R2
Build: `join(course, name, mail)` in waiting/list.py.
Test (R1): join a full course, the list holds the person. `python3 -m unittest tests.test_join`
Test (R2): join twice with the same address in other letters, the list still holds one entry. `python3 -m unittest tests.test_join`

"""
OFFER = """## Step 2: Offer a free place
Covers: R3
Build: `offer(course, now)` in waiting/offer.py sends one mail with a link.
Test (R3): cancel a place at 10:00, the first person has a mail, the link works after 47 hours and not after 49. `python3 -m unittest tests.test_offer`

"""
EXPIRE = """## Step 3: Go on to the next person
Covers: R4
Build: `expire(course, now)`, called every hour.
Test (R4): 49 hours later the second person has a mail and the first link is dead. `python3 -m unittest tests.test_expire`

"""
OFFICE = """## Step 4: List for the office
Covers: R5
Build: page /office/waiting/COURSE.
Test (R5): three people join in a known order, the page shows them in that order. `python3 -m unittest tests.test_office`
"""
MORE = """- R6: The office can take somebody off the list.
- R7: A person can leave the list with a link in every mail.
- R8: A course that is deleted deletes its list.
- R9: Mails go out in the language of the course.
- R10: The office can move somebody up.
- R11: Every change is written to the log with the time.
"""
CHANGES = """
## Step 5: Everything the office changes
Covers: R6-R9
Build: buttons on the office page.
Test (R6 to R9): take somebody off, leave by link, delete the course, read a mail in the other language. `python3 -m unittest tests.test_changes`
"""
WHOLE = "# Plan\n\n" + JOIN + OFFER + EXPIRE + OFFICE
R1_TEST, R5_LINE = JOIN.split("\n")[3] + "\n", "- R5: The office can see the list in the order of joining.\n"
# name: (plan, spec, what must be found). None means that the plan cannot be read at all
PAIRS = {
    "complete": (WHOLE, SPEC, {}),
    "a requirement that is only named as left out": ("# Plan\n\n" + JOIN + OFFER + OFFICE + "\n## Left out\nR4 comes in a later version.\n", SPEC,
                                                     {"no step": ["R4"], "no check": ["R4"]}),
    "a requirement without a test": (WHOLE.replace(JOIN.split("\n")[4] + "\n", ""), SPEC, {"no check": ["R2"]}),
    "R1 is not R10": (WHOLE.replace("Covers: R1, R2", "Covers: R2, R10, R11").replace(R1_TEST, "Test (R10, R11): move the third person up, the log holds the change. "
                      "`python3 -m unittest tests.test_join`\n") + CHANGES, SPEC.replace(R5_LINE, R5_LINE + MORE), {"no step": ["R1"], "no check": ["R1"]}),
    "a number that does not exist": (WHOLE.replace("R5", "R6"), SPEC, {"unknown": ["R6"], "no step": ["R5"], "no check": ["R5"]}),
    "a number used twice": (WHOLE.replace("Covers: R4", "Covers: R3").replace("Test (R4)", "Test (R3)"), SPEC.replace("- R4:", "- R3:"), {"twice": ["R3"]}),
    "a step that is only a layer": (WHOLE.replace("# Plan\n\n", "# Plan\n\n## Step 0: Data layer\nBuild: tables, classes and helpers for everything below.\n\n"), SPEC,
                                    {"step without check": ["S0"], "step without requirement": ["S0"], "layer": ["S0"]}),
    "a code fence that is never closed": (WHOLE.replace("Build: `offer(course, now)` in waiting/offer.py sends one mail with a link.",
                                                        "Build:\n```python\ndef offer(course, now): ..."), SPEC, None),
    "an example inside a fence is no step": ("# Plan\n\n" + JOIN + OFFER + OFFICE + "\n## How to write more steps\n```\n## Step 9: Name\nCovers: R4\nTest (R4): what shows it\n```\n",
                                             SPEC, {"no step": ["R4"], "no check": ["R4"]}),
    "Windows line ends": (WHOLE.replace("\n", "\r\n"), SPEC.replace("\n", "\r\n"), {}),
    "numbers over two lines and in small letters": (WHOLE.replace("Covers: R1, R2", "Covers: r1,\n  r2"), SPEC, {}),
    "nothing planned": ("# Plan\n\nWe start with the list and go on from there.\n", SPEC,
                        {"no step": ["R1", "R2", "R3", "R4", "R5"], "no check": ["R1", "R2", "R3", "R4", "R5"], "empty": ["The plan"]}),
}
KINDS = {"no step": "no step builds it", "no check": "no check proves it", "unknown": "no requirement has this number", "twice": "already used", "layer": "only a layer",
         "step without check": "it has no check", "step without requirement": "it covers no requirement", "empty": "no step was found"}
PLAN = """# Plan: the office sees the waiting list

**Goal:** The office sees who waits for a course.

## Not included
- Paying for the place.

## Facts
- F1: `places()` counts the paid places of a course. (waiting/course.py:4)

## Requirements
- R1: The page lists names in the order of joining.
- R2: A course without a list shows "Nobody is waiting".

## Decisions
- D1 (user): The page needs the office sign-in. (R1)
- D2 (assumed): 50 names on one page. (R1)

## Steps

### S1: The office sees the list
- Files: waiting/course.py, waiting/page.py (new)
- Covers: R1
- Do: page /office/waiting/COURSE.
- Check (R1): three people join, the page shows them in that order. `python3 -m unittest tests.test_page`

### S2: An empty list says so
- Files: waiting/page.py
- Covers: R2
- Do: the text of R2.
- Check (R2): a new course shows the text. `python3 -m unittest tests.test_page`

## Risks
- Two people join in the same second. The number of the entry decides.
"""
at = lambda part, text=PLAN: f"plan.md:{text[:text.index(part)].count(chr(10)) + 1}"  # Where a part of a text stands, counted without the script
COURSE = "PLACES = 12\n\n\ndef places(course):\n    return sum(1 for p in course['people'] if p['paid'])\n"


class Project(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home, self.repo = (Path(temp.name).resolve() / name for name in ("home dir", "my repo é"))
        self.home.mkdir()
        self.repo.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        self.addCleanup(setattr, plan, "BEAST", plan.BEAST)
        os.chdir(self.repo)
        plan.BEAST = self.home / ".beast"
        plan.top_of.cache_clear()
        plan.looked_up.cache_clear()

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)
        return path

    def start(self, text=PLAN):
        self.write("waiting/course.py", COURSE)
        return self.write("plan.md", text)

    def run_plan(self, *args, code=0, data=""):
        """Runs the script inside this process, which is many times faster than a new one."""
        out, before = io.StringIO(), (sys.argv, sys.stdin)
        sys.argv, sys.stdin = ["plan.py", *map(str, args)], io.StringIO(data)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                try:
                    got = plan.main()
                except SystemExit as e:
                    got = e.code if isinstance(e.code, int) else 1
                    out.write(e.code if isinstance(e.code, str) else "")
        finally:
            sys.argv, sys.stdin = before
        self.assertEqual(got, code, out.getvalue())
        return out.getvalue()

    def real(self, *args, code=0, script=SCRIPT, cwd=None):
        """Runs the script as Claude Code does."""
        env = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home), "PYTHONDONTWRITEBYTECODE": "1"}
        r = subprocess.run([sys.executable, str(script), *map(str, args)], cwd=cwd or self.repo, env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def check(self, old="", new="", code=1, *more):
        """The answer of `check` about the good plan with one thing changed in it."""
        self.assertIn(old, PLAN)
        self.start(PLAN.replace(old, new, 1) if old else PLAN)
        return self.run_plan("check", "plan.md", *more, code=code)


class Coverage(Project):
    def test_the_twelve_pairs(self):
        for name, (text, requirements, want) in PAIRS.items():
            with self.subTest(name):
                self.write("plan.md", text)
                self.write("spec.md", requirements)
                if want is None:
                    self.assertIn("plan.md:12 opens a code fence that is never closed", self.run_plan("check", "plan.md", "--spec", "spec.md", code=1))
                    continue
                found = plan.examine(plan.read("plan.md"), plan.read("spec.md", "spec"))
                got = {kind: list(dict.fromkeys(who for who, _, words in found if part in words)) for kind, part in KINDS.items()}
                self.assertEqual({k: v for k, v in got.items() if v}, want)
                self.assertTrue(all(any(part in words for part in KINDS.values()) for _, _, words in found), found)
                self.run_plan("check", "plan.md", "--spec", "spec.md", code=1 if want else 0)

    def test_the_good_plan_and_the_example_in_the_form_are_ready(self):
        self.assertIn("THE FORM IS RIGHT: plan.md, 2 steps (0 done), 2 requirements", self.check(code=0))
        example = re.search(r"```markdown\n(.*?)```\n", (SKILL / "references" / "form.md").read_text(encoding="utf-8"), re.S)[1]
        self.write("docs/payroll.md", "# Payroll file\n\n\n\n- The file for a month is made on the 15th and holds the whole month.\n\n- Payroll does not accept corrections for a closed month.\n")
        self.write("leave/model.py", "\n" * 32 + "def balance(data, name):\n    ...\n    return days_not_refused\n")
        self.write("leave/cli.py", "")
        self.write("example.md", example)
        self.assertIn("THE FORM IS RIGHT", self.run_plan("check", "example.md"))

    def test_the_repeated_requirement_got_softer_on_the_way(self):
        self.write("spec.md", SPEC)
        text = WHOLE + "\n## Requirements\n- R3: When a place gets free, the first person on the list gets a mail with a link.\n"
        self.write("plan.md", text)
        self.assertIn(f"R3 ({at('- R3:', text)}): says something else than spec.md:9", self.run_plan("check", "plan.md", "--spec", "spec.md", code=1))

    def test_a_spec_named_in_the_plan_is_found_everywhere(self):
        self.write("docs/spec.md", SPEC)
        for line in ("Spec: docs/spec.md", "**Spec:** [the wish](docs/spec.md)", "- Spec: `docs/spec.md`"):
            self.write("plan.md", WHOLE.replace("# Plan\n", "# Plan\n\n" + line + "\n"))
            self.assertIn("5 requirements (docs/spec.md included)", self.run_plan("check", "plan.md"))
        self.assertIn("R1: Somebody can join the waiting list", self.run_plan("next", "plan.md"))
        self.write("plan.md", WHOLE.replace("# Plan\n", "# Plan\n\nSpec: gone.md\n"))
        self.assertIn("this spec cannot be read: gone.md is not there", self.run_plan("check", "plan.md", code=1))

    def test_one_check_for_several_requirements_must_name_them(self):
        out = self.check("- Check (R1): three", "- Check: three", 0)  # One requirement: nothing to mix up
        self.assertIn("THE FORM IS RIGHT", out)
        self.start(PLAN.replace("- Covers: R1\n", "- Covers: R1, R2\n").replace("- Check (R1): three", "- Check: three"))
        out = self.run_plan("check", "plan.md", code=1)
        self.assertIn("its check does not say what it proves", out)
        self.assertIn(f"R1 ({at('- R1:')}): no check proves it", out)

    def test_words_that_put_a_check_off_are_no_check(self):
        for words in ("none", "n/a", "Later.", "see above", "same as above", "not yet", "TBD", "to do", "manually", "not applicable", "all tests pass", "to be done", "no check needed"):
            out = self.check(PLAN[PLAN.index("three people join"):PLAN.index("\n", PLAN.index("three people join"))], words)
            self.assertIn(f'S1 ({at("- Check (R1)")}): "{words}" is no check. Say what to do and what comes out', out)
            self.assertIn(f"R1 ({at('- R1:')}): no check proves it", out)
        for words in ("`make test`", "`./test`", "run all tests, none fails", "none of the 3 names is missing", "see that the page shows 3 names", "later than 23:59 it is refused"):
            self.assertIn("THE FORM IS RIGHT", self.check(PLAN[PLAN.index("three people join"):PLAN.index("\n", PLAN.index("three people join"))], words, 0), words)

    def test_ranges(self):
        self.assertEqual(plan.numbers("R1, r2 and R6-R9"), (["R1", "R2", "R6", "R9"], ["R7", "R8"], []))
        for text in ("R6 to R9", "R6–R9", "R6..R9", "R6 - 9", "R6-R9 (without mails)"):
            self.assertEqual(plan.numbers(text), (["R6", "R9"], ["R7", "R8"], []), text)
        for text in ("R9-R6", "R1-R99999", "R1-R9999", "R1.2-R1.4", "R1 but not the mail", "all", "R1a"):
            self.assertTrue(plan.numbers(text)[2], text)
        self.assertEqual(plan.numbers("R1a")[0], [])
        self.assertIn(f"R9 ({at('- Covers: R1')}): S1 names it, but no requirement has this number", self.check("- Covers: R1\n", "- Covers: R1-R9\n"))

    def test_a_requirement_or_a_step_without_a_number_is_not_lost_in_silence(self):
        out = self.check("- R2: A course", "- The page is in Irish.\n- R2: A course")
        self.assertIn(f'"- The page is in Irish." ({at("- R2:")}): is a requirement without a number', out)
        self.assertIn(f'"Write the mail" ({at("### S2")}): was not read as a step', self.check("### S2: An empty", "### Write the mail\n\n### S2: An empty"))
        self.assertIn("THE FORM IS RIGHT", self.check("### S1:", "### Phase 1: the page\n\n#### S1:", 0))  # A group of steps

    def test_forms_that_people_really_use(self):
        for old, new in (("- R1: The", "- **R1** The"), ("- R1: The", "| R1 | The"), ("- R1: The", "* [ ] R01. The"), ("### S1: The", "### Step 1 - The"), ("- Covers: R1\n", "**Covers:** r1\n"),
                         ("- Check (R1): three", "- **Check (R1)**: three"), ("- Covers: R1\n", "- Covers:\n  - R1\n"), ("- Covers: R1\n", "- Covers: R1\n  This is the page.\n")):
            with self.subTest(new):
                self.assertIn("THE FORM IS RIGHT", self.check(old, new, 0))

    def test_numbers_that_look_alike(self):
        self.assertIn("THE FORM IS RIGHT", self.check("- Do: page /office", "- Do: copy the bucket S3 to R2 in Q4, then page /office", 0))
        for text, want in (("S1: a", "1"), ("Step 12 - b", "12"), ("S1.1: part", None), ("S3 bucket", None), ("Steps", None)):
            m = plan.STEP.match(text)
            self.assertEqual((m[1] or m[2]) if m else None, want, text)
        for line, want in (("- R1 and R2 are the same", None), ("- R1-R3: later", None), ("R4 comes later", None), ("- R1.2: a", "R1.2"), ("- R1a: a", None)):
            got = plan.item_in(line, "requirements")
            self.assertEqual(got and got[0], want, line)


class Contents(Project):
    def test_vague_words_where_a_value_is_needed(self):
        for text in ("The page is fast.", "Names, dates etc.", "Handle errors.", "Add proper error handling and go on", "Mails go out as needed.", "The limit is TBD.", "It works as expected.",
                     "Retry if necessary.", "The limit is ???", "Handle all edge cases gracefully"):
            self.assertTrue(plan.vague(text), text)
        for text in ("The page is fast, under 2 seconds.", "It retries every hour, so it is reliable.", "The button is called \"Fast\".", "The file is /etc/hosts", "As soon as the mail is sent",
                     "Handle errors: show the text of the server and exit with 3", "Handle errors by showing the text of the server", "Add a todo", "`as needed` is the name", "Breakfast is at 8",
                     "Close the door on a graceful shutdown", "Tests fail fast", "Loads if needed: first start or new version"):
            self.assertEqual(plan.vague(text), "", text)
        self.assertIn("fast", plan.vague("R3 is fast. It holds 5 rows."))  # The number of another sentence is no value
        self.assertIn(f"R1 ({at('- R1:')}): say the value instead of: quickly", self.check("The page lists names", "The page quickly lists names"))
        self.assertIn(f"S1 ({at('- Do: page')}): say the value instead of: as needed", self.check("- Do: page", "- Do: retry as needed, page"))
        self.assertIn(f"D1 ({at('- D1')}): say the value instead of: etc", self.check("the office sign-in", "the office sign-in etc."))

    def test_files_named_as_existing_must_be_there_and_new_ones_need_not(self):
        both = f'S1 ({at("- Files: waiting/course")}), S2 ({at("- Files: waiting/page")}): waiting/page.py is not there. If the plan makes it, write "(new)"'
        self.assertIn(both, self.check("page.py (new)", "page.py"))
        self.assertIn("waiting/course.py is marked as new, but it is already there", self.check("waiting/course.py, ", "waiting/course.py (new), "))
        for files in ("`waiting/course.py`, new: waiting/page.py", "waiting/course.py:4 and waiting/page.py (new: the page)", "waiting/course.py (new command), `waiting/page.py` (new), waiting/*.md",
                      "[course](waiting/course.py), waiting/page.py (created)"):
            self.assertIn("THE FORM IS RIGHT", self.check("waiting/course.py, waiting/page.py (new)", files, 0), files)
        self.assertIn("no path can be read from its files", self.check("waiting/course.py, waiting/page.py (new)", "the page and the model"))

    def test_a_step_that_uses_a_file_before_another_step_makes_it(self):
        self.start(PLAN.replace("waiting/page.py (new)", "waiting/list.py").replace("- Files: waiting/page.py", "- Files: waiting/list.py (new), waiting/page.py (new)"))
        self.assertIn(f"S1 ({at('- Files: waiting/course')}): waiting/list.py is not there", self.run_plan("check", "plan.md", code=1))

    def test_facts_need_a_place_that_exists(self):
        fact = "(waiting/course.py:4)"
        self.assertIn(f"F1 ({at('- F1')}): waiting/course.py has 5 lines, not 40", self.check(fact, "(waiting/course.py:40)"))
        self.assertIn("waiting/curse.py is not there", self.check(fact, "(waiting/curse.py:4)"))
        self.assertIn("it does not say where it was looked up", self.check(fact, ""))
        for place in ("(https://example.com/rules)", "(`python3 count.py --all`)", "(waiting/course.py, line 4)", "(waiting/course.py#L4)", "(db.internal:5432, waiting/course.py:4)"):
            self.assertIn("THE FORM IS RIGHT", self.check(fact, place, 0), place)

    def test_an_invented_function_is_found(self):
        self.assertIn("free_seats does not stand in that file", self.check("`places()`", "`free_seats()`"))
        self.assertIn("THE FORM IS RIGHT", self.check("`places()` counts the paid places of a course.", "There is no `free_seats()` for the places yet.", 0))

    def test_a_wrong_line_is_pointed_out_with_the_right_one(self):
        self.start(PLAN)
        self.write("waiting/course.py", "# text\n" * 30 + COURSE)
        out = self.run_plan("check", "plan.md")
        self.assertIn("places stands in line 34 of waiting/course.py, not near line 4", out)
        self.start(PLAN.replace("`places()` counts the paid places of a course.", "Only people who have paid count."))
        self.write("waiting/course.py", "# text\n" * 30 + COURSE)
        plan.looked_up.cache_clear()
        self.assertIn("waiting/course.py:4 shares no word with it", self.run_plan("check", "plan.md"))

    def test_a_layer_is_no_step_in_any_wording(self):
        for title in ("Database schema", "Set up the project", "Write tests", "Backend API", "Create the models and services"):
            self.assertIn("is only a layer", self.check("The office sees the list\n", title + "\n"), title)
        for title in ("The API answers with the list", "Отмена отпуска", "一覧が見える", "Login"):
            self.assertIn("THE FORM IS RIGHT", self.check("The office sees the list\n", title + "\n", 0), title)

    def test_a_plan_over_twice_as_long_as_its_spec(self):
        self.write("spec.md", SPEC)
        self.write("plan.md", WHOLE + "\n## Notes\n" + "Another sentence of the long plan. " * 200)
        self.assertRegex(self.run_plan("check", "plan.md", "--spec", "spec.md", code=1), r"\d+ words, but the spec has only 1\d\d\. Over twice as long")

    def test_a_plan_full_of_code_is_noticed_without_a_spec(self):
        out = self.check("- Do: the text of R2.\n", "- Do: this\n  ```python\n" + "  x = 1\n" * 90 + "  ```\n", 0)
        self.assertIn("92 lines of code stand in the steps. A plan holds decisions", out)

    def test_a_decision_without_a_name_and_assumptions_are_shown(self):
        out = self.check("D1 (user):", "D1:")
        self.assertIn(f"D1 ({at('- D1')}): it does not say who decided", out)
        self.assertIn("Assumed and not decided by the user, so show them: D2", out)

    def test_open_questions_and_missing_parts_are_named(self):
        out = self.check("## Risks\n", "## Open questions\n- Q1: Which courses?\n- Q2: a\n- Q3: b\n- Q4: c\n\n## Later\n", 0)
        self.assertIn("Still open: Q1, Q2, Q3, Q4. More than three questions are too many", out)
        self.assertIn("Nothing is said about: risks", out)

    def test_a_check_that_only_builds_and_commands_that_never_ran(self):
        out = self.check("`python3 -m unittest tests.test_page`", "`python3 -m compileall waiting`", 0)
        self.assertIn(f"S1 ({at('- Check (R1)')}): this check shows that the code builds, not that the requirement is met", out)
        self.assertIn("Run once each command that only reads or tests, never one that deploys, migrates or sends. Not run through beast-prove yet: `python3 -m compileall waiting`, `python3 -m unittest tests.test_page`. For something new it must fail now", out)
        self.proof("P1", "FAILED", "python3 -m compileall waiting && python3 -m unittest tests.test_page")
        self.assertNotIn("Run each command once", self.run_plan("check", "plan.md"))

    def proof(self, number, verdict, command, when=None, **more):
        when = when or datetime.datetime.now().astimezone()
        key = hashlib.sha256(str(self.repo).replace("\\", "/").encode("utf-8")).hexdigest()[:10]
        log = self.home / ".beast" / "proof" / f"repo-{key}" / "log.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"id": number, "verdict": verdict, "command": command, "time": when.isoformat(timespec="seconds"), **more}) + "\n")


class GoingOn(Contents):
    # The tests of the parent class run once, there
    for name in [n for n in dir(Contents) if n.startswith("test_")]:
        locals()[name] = None
    del name

    def test_next_gives_everything_in_25_lines(self):
        self.start()
        out = self.run_plan("next", "plan.md")
        for text in (f"S1: The office sees the list  ({at('### S1')}, 0 of 2 steps done)", "Goal: The office sees who waits", "R1: The page lists names in the order of joining.", "- Files: waiting/course.py",
                     "D1 (user): The page needs the office sign-in.", "D2 (assumed): 50 names", "Not included: Paying for the place.", "done plan.md S1 --proof P4"):
            self.assertIn(text, out)
        self.assertNotIn("R2:", out)
        self.assertLessEqual(out.count("\n"), 25)

    def test_next_with_a_long_step_says_what_it_left_out(self):
        self.start(PLAN.replace("- Do: page", "".join(f"- Do: part {n} of the page\n" for n in range(60)) + "- Do: page"))
        out = self.run_plan("next", "plan.md")
        self.assertEqual(out.count("\n"), 25)
        self.assertIn("R1: The page lists names", out)
        self.assertRegex(out, r"NOT SHOWN: \d+ more lines\. Read plan\.md from line " + at("### S1")[8:] + ",")
        self.start(PLAN.replace("in the order of joining", "in the order of joining, " + "and so " * 300))
        self.assertIn(f"... (cut, all of it in {at('- R1:')})", self.run_plan("next", "plan.md"))

    def test_next_shows_an_open_question_and_a_changed_approval(self):
        self.start(PLAN.replace("## Risks\n", "## Open questions\n- Q1: Do names need a date? (R1)\n\n## Risks\n"))
        self.run_plan("freeze", "plan.md")
        self.assertIn("Q1 (still open): Do names need a date?", self.run_plan("next", "plan.md"))
        self.write("plan.md", (self.repo / "plan.md").read_text(encoding="utf-8").replace("order of joining", "order of the alphabet"))
        self.assertIn("NOT AS APPROVED: R1. Run changed first", self.run_plan("next", "plan.md"))

    def test_done_without_a_proof_is_refused_and_changes_nothing(self):
        path = self.start()
        self.write("waiting/page.py", "")
        for proof in ("", " ", "done", "all tests pass", "It works as expected!", "n/a", "see above", "later", "P7", "P1, P2"):
            self.run_plan("done", "plan.md", "S1", "--proof", proof, code=1)
        self.assertIn("it needs a proof", self.run_plan("done", "plan.md", "S1", code=1))
        self.assertIn("S9 is no step of this plan. It has: S1, S2", self.run_plan("done", "plan.md", "S9", "--proof", "ran it, 3 names", code=1))
        self.assertEqual(path.read_text(encoding="utf-8"), PLAN)

    def test_done_marks_the_step_and_next_goes_on(self):
        path = self.start()
        self.write("waiting/page.py", "")
        self.assertIn("Next: S2: An empty list says so", self.run_plan("done", "plan.md", "s1", "--proof", "opened the page, 3 names in order"))
        today = datetime.date.today().isoformat()
        self.assertEqual(path.read_text(encoding="utf-8"), PLAN.replace("### S1: The office sees the list\n", f"### S1: The office sees the list\n- Done: {today}, opened the page, 3 names in order\n"))
        self.assertIn(f"S2: An empty list says so  ({at('### S2', path.read_text(encoding='utf-8'))}, 1 of 2 steps done)", self.run_plan("next", "plan.md"))
        self.assertIn("(1 done)", self.run_plan("check", "plan.md"))
        self.assertIn("All steps are done", self.run_plan("done", "plan.md", "2", "--proof", "new course, the text is there"))
        self.assertIn("All 2 steps are done", self.run_plan("next", "plan.md", code=3))
        self.run_plan("done", "plan.md", "S1", "--proof", "opened it again, 4 names")
        self.assertEqual(path.read_text(encoding="utf-8").count("Done:"), 2)

    def test_done_before_the_new_file_exists_is_refused(self):
        self.start()
        self.assertIn("waiting/page.py is not there. Build it", self.run_plan("done", "plan.md", "S1", "--proof", "ran it, 3 names", code=1))

    def test_a_failed_an_unclear_and_an_old_proof_do_not_count(self):
        self.start()
        page = self.write("waiting/page.py", "")
        now = datetime.datetime.now().astimezone()
        self.proof("P1", "FAILED", "python3 -m unittest tests.test_page", notes=["exit code 1"])
        self.proof("P2", "UNCLEAR", "npm test", notes=["no test was run"])
        self.proof("P3", "PASSED", "python3 -m unittest tests.test_page", when=now - datetime.timedelta(hours=1), counts={"passed": 4})
        self.proof("P4", "PASSED", "npm run lint", counts={"passed": 1})
        self.assertIn("P1 is FAILED: exit code 1", self.run_plan("done", "plan.md", "S1", "--proof", "P1", code=1))
        self.assertIn("P2 is UNCLEAR: no test was run", self.run_plan("done", "plan.md", "S1", "--proof", "P2", code=1))
        self.assertIn("waiting/course.py, waiting/page.py changed after P3. Run the check again", self.run_plan("done", "plan.md", "S1", "--proof", "P3", code=1))
        for path in (page, self.repo / "waiting/course.py"):
            os.utime(path, (time.time() - 7200, time.time() - 7200))
        self.assertIn("S1 is done: P3: `python3 -m unittest tests.test_page`, 4 passed", self.run_plan("done", "plan.md", "S1", "--proof", "p3"))
        self.assertIn("The plan names `python3 -m unittest tests.test_page`. Make sure that your proof shows the same", self.run_plan("done", "plan.md", "S1", "--proof", "P4"))

    def test_done_keeps_line_ends_encoding_and_rights(self):
        for encoding, end in (("utf-8", "\r\n"), ("utf-8-sig", "\n"), ("utf-16", "\r\n"), ("cp1252", "\n")):
            text = PLAN.replace("Two people", "Zoë and José").replace("\n", end)
            path = self.start()
            self.write("waiting/page.py", "")
            path.write_bytes(text.encode(encoding))
            path.chmod(0o640)
            self.run_plan("done", "plan.md", "S2", "--proof", "looked at it, 1 line")
            got = path.read_bytes().decode(encoding)
            self.assertEqual(re.sub(r"- Done: [^\r\n]*" + end, "", got), text, encoding)
            self.assertEqual(got.count("Done:"), 1)
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o777, 0o640)
        self.assertEqual([p.name for p in self.repo.iterdir() if p.suffix == ".tmp"], [])

    def test_a_done_step_whose_file_is_gone_is_called_out(self):
        self.start(PLAN.replace("- Files: waiting/course.py, waiting/page.py (new)", "- Done: 2026-03-04, opened it\n- Files: waiting/course.py, waiting/page.py (new)"))
        self.assertIn("waiting/page.py is not there", self.run_plan("check", "plan.md", code=1))
        self.start(PLAN.replace("- Files: waiting/course.py, waiting/page.py (new)", "- Done: yes\n- Files: waiting/course.py (removed)").replace("- Files: waiting/page.py", "- Files: none"))
        os.unlink("waiting/course.py")
        self.assertIn("THE FORM IS RIGHT", self.run_plan("check", "plan.md"))  # Neither the removed file nor the fact about it is a fault now

    def test_a_note_that_says_done_is_not_the_mark(self):
        self.start(PLAN.replace("- Do: page /office/waiting/COURSE.", "- Do: page /office/waiting/COURSE.\n  - Done: the button shows this word"))
        self.assertIn("(0 done)", self.run_plan("check", "plan.md"))


class SideBySide(Project):
    def steps(self, *lines, end="\n"):
        """Writes a good plan with one step for each of these lines, which stands in it. '' is a step without such a line."""
        text = "# Plan: a blue page\n\n## Requirements\n" + "".join(f"- R{n}: Row {n} is blue.\n" for n in range(1, len(lines) + 1)) + "\n## Steps\n"
        for n, line in enumerate(lines, 1):
            text += f"\n### S{n}: Row {n}\n- Covers: R{n}\n" + (line + "\n" if line else "") + f"- Check (R{n}): open the page, row {n} is blue.\n"
        return self.write("plan.md", text.replace("\n", end))

    place = lambda self, part: at(part, (self.repo / "plan.md").read_text(encoding="utf-8"))
    ready = lambda self, step, code=0: self.run_plan("done", "plan.md", step, "--proof", "opened the page, it is #00f", code=code)
    DONE, FREE = "- Done: 2026-03-04, it is #00f", "Free now as well, for somebody else: "

    def test_next_names_the_other_steps_that_are_free_now(self):
        self.steps("", "- After: S1", "- After: S1", "")
        self.assertNotIn("Free now", self.run_plan("next", "plan.md"))
        self.assertIn("Next: S2: Row 2", self.ready("S1"))
        out = self.run_plan("next", "plan.md")
        self.assertIn(f"S2: Row 2  ({self.place('### S2')}, 1 of 4 steps done)", out)
        self.assertIn(f"\n{self.FREE}S3: Row 3 ({self.place('### S3')})\n", out)  # S4 has no line and waits for all above it
        self.assertRegex(self.ready("S3"), r"^S3 is done: [^\n]+\nNext: S2: Row 2\n$")
        self.assertNotIn("Free now", self.run_plan("next", "plan.md"))
        self.assertIn("Next: S4: Row 4", self.ready("S2"))

    def test_many_free_steps_leave_room_for_the_first_one(self):
        self.steps("- Do: " + "blue\n- Do: " * 60 + "blue", *["- After: none"] * 8)
        out = self.run_plan("next", "plan.md")
        self.assertEqual(out.count("\n"), 25)
        self.assertRegex(out, r"NOT SHOWN: \d+ more lines")
        self.assertRegex(out, self.FREE + r"S2: Row 2 \(plan\.md:\d+\); S3: [^\n]+; S6: Row 6 \(plan\.md:\d+\); and 3 more\n")

    def test_spellings_of_the_line(self):
        self.assertEqual(plan.steps_in("S1, step 2 and s4-S6 (the page)"), (["S1", "S2", "S4", "S6"], ["S5"], []))
        for text in ("none", "None (a new page)", "nothing"):
            self.assertEqual(plan.steps_in(text), ([], [], []), text)
        for text in ("", "-", "later", "all", "1, 3", "S1, 3", "S1 and later S3", "S3-S1", "S1a", "R1"):
            self.assertTrue(plan.steps_in(text)[2], text)
        for_s1 = ("- After: S1", "**After:** step 01", "* after : S1 (the table)", "- After:\n  - S1", "  - After: S1", "- After: none", "  - After: None")
        for_both = ("- After: S1,\n  S2", "- After: S1\n  and S2", "- After:\n  - S1\n  - S2", "- After: S1\n- After: S2")
        for line in for_s1 + for_both:
            with self.subTest(line):
                self.steps(self.DONE, "", line)
                self.assertIn("THE FORM IS RIGHT", self.run_plan("check", "plan.md"))
                self.assertEqual(self.FREE + "S3" in self.run_plan("next", "plan.md"), line in for_s1)

    def test_a_wrong_line_is_reported_and_the_step_waits_for_all_above_it(self):
        numbers = "write only the numbers of steps there, such as S1, S3, or none. Not understood: "
        for line, want in (("- After: later", "S3 (HERE): " + numbers + "later"), ("- After:", "S3 (HERE): " + numbers + "an empty line"), ("- After: S1, 2", "S3 (HERE): " + numbers + "2"),
                           ("- After: S1\n  and as soon as S2 is there", "S3 (HERE): " + numbers + "as soon as is there"), ("  - After: S1, later", "S3 (HERE): " + numbers + "later"),
                           ("- After: S1, S9", "S9 (HERE): S3 waits for it, but no step has this number"),
                           ("- After: S3", "S3 (HERE): it waits for itself"), ("- After: S1-S4", "S3 (HERE): it waits for itself")):
            with self.subTest(line):
                self.steps(self.DONE, "", line, "")
                self.assertIn("- " + want.replace("HERE", self.place(line)) + "\n", self.run_plan("check", "plan.md", code=1))
                self.assertNotIn("Free now", self.run_plan("next", "plan.md"))

    def test_steps_that_wait_in_a_circle(self):
        self.steps("", "- After: S3", "- After: S2", "- After: S6", "- After: S4", "- After: S5")
        out, place = self.run_plan("check", "plan.md", code=1), self.place
        self.assertIn(f"- S2 ({place('- After: S3')}), S3 ({place('- After: S2')}): they wait in a circle (S2 for S3, S3 for S2), so none of them can start\n", out)
        self.assertIn("): they wait in a circle (S4 for S6, S5 for S4, S6 for S5), so none of them can start\n", out)
        self.assertIn("The open steps wait in a circle. Run check", self.ready("S1"))
        self.assertEqual(self.run_plan("next", "plan.md", code=1), "No step can start, because they wait in a circle: S2 for S3, S3 for S2. Correct an After line, then run check\n")
        self.steps("- After: S4", "", "", "")
        self.assertIn(f"- S1 ({place('- After')}), S4 ({place('### S4')}): they wait in a circle (S1 for S4, S4 for S1), so none of them can start. "
                      "A step without a correct After line waits for all above it\n", self.run_plan("check", "plan.md", code=1))
        self.steps("- After: S4\n" + self.DONE, "", "", "")
        self.assertIn("THE FORM IS RIGHT", self.run_plan("check", "plan.md"))

    def test_the_line_with_windows_line_ends(self):
        path = self.steps("", "- After: S1", "- After:\n  - S1", "- After: later", end="\r\n")
        self.assertIn(f"- S4 ({self.place('- After: later')}): write only the numbers of steps there, such as S1, S3, or none. Not understood: later\n", self.run_plan("check", "plan.md", code=1))
        self.assertIn("WARNING: S3 waits for S1, still open", self.ready("S3"))
        self.assertIn("Next: S2: Row 2", self.ready("S1"))
        self.assertEqual(path.read_bytes().count(b"\n"), path.read_bytes().count(b"\r\n"))
        self.steps(self.DONE, "", "- After: S1", end="\r\n")
        self.assertIn(self.FREE + "S3: Row 3", self.run_plan("next", "plan.md"))

    def test_without_the_line_the_steps_come_one_after_the_other(self):
        self.steps("", "", "")
        self.assertNotIn("Free now", self.run_plan("next", "plan.md"))
        self.assertRegex(self.ready("S3"), r"^S3 is done: [^\n]+\nStill open before it: S1, S2\. Next: S1: Row 1\n$")
        self.steps(self.DONE, "", "- Check (R3): take a row away.\n  - Before: 5 rows\n  - After: 4 rows")
        self.assertIn("THE FORM IS RIGHT", self.run_plan("check", "plan.md"))
        self.assertNotIn("Free now", self.run_plan("next", "plan.md"))

    def test_done_warns_if_a_step_that_it_waits_for_is_open(self):
        self.steps("", "- After: none", "- After: S1", "- After: S1-S3")
        self.assertRegex(self.ready("S4"), r"\nWARNING: S4 waits for S1, S2, S3, still open\. Run its check again when that is done\.\nNext: S1: Row 1\n$")
        self.assertRegex(self.ready("S2"), r"^S2 is done: [^\n]+\nNext: S1: Row 1\n$")

    def test_what_two_people_change_at_the_same_moment_is_all_there(self):
        def at_once(between, first, second):
            """Runs the first command. The second one starts after the first has read, and before it writes."""
            go_on, other = getattr(plan, between), []
            env = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home), "PYTHONDONTWRITEBYTECODE": "1"}

            def pause(*args):
                setattr(plan, between, go_on)
                other.append(subprocess.Popen([sys.executable, str(SCRIPT), *second], cwd=self.repo, env=env, stdout=subprocess.DEVNULL))
                with contextlib.suppress(subprocess.TimeoutExpired):
                    other[0].wait(1)
                return go_on(*args)
            self.addCleanup(setattr, plan, between, go_on)
            setattr(plan, between, pause)
            self.run_plan(*first)
            self.assertEqual(other[0].wait(60), 0)

        path, done = self.steps(*["- After: none"] * 5), lambda step: ("done", "plan.md", step, "--proof", "opened the page, it is #00f")
        at_once("decode", done("S1"), done("S2"))
        at_once("proof_of", done("S4"), done("S3"))
        self.assertEqual(re.findall(r"### (S\d): Row \d\n- Done: ", path.read_text(encoding="utf-8")), ["S1", "S2", "S3", "S4"])
        at_once("parts_of", ("freeze", "plan.md"), ("readers", "plan.md"))
        notes = json.loads(next((self.home / ".beast" / "plan").iterdir()).read_text(encoding="utf-8"))
        self.assertEqual((len(notes["approved"]), notes["review"]["round"]), (1, 1))
        self.addCleanup(setattr, time, "sleep", time.sleep)
        time.sleep = lambda seconds: None
        (self.repo / "plan.md.turn").touch()  # As if a crash had left it behind
        self.assertIn("All steps are done", self.ready("S5"))
        self.assertEqual([p.name for p in self.repo.iterdir()], ["plan.md"])

    def test_a_step_may_wait_for_one_below_it_and_use_its_new_file(self):
        self.steps("- After: S3\n- Files: blue.py", "- After: none", "- After: none\n- Files: blue.py (new)")
        self.assertIn("THE FORM IS RIGHT", self.run_plan("check", "plan.md"))
        self.assertIn("Next: S3: Row 3", self.ready("S2"))
        self.assertIn("S3: Row 3  (", self.run_plan("next", "plan.md"))
        self.steps("- Files: blue.py", "- Files: blue.py (new)")
        self.assertIn("blue.py is not there", self.run_plan("check", "plan.md", code=1))


class Approval(Project):
    def test_an_approved_requirement_never_changes_in_silence(self):
        path = self.start()
        self.assertIn("Nothing was remembered as approved", self.run_plan("changed", "plan.md", code=3))
        self.assertIn("Remembered as approved: Goal, Not included, R1, R2, D1, D2", self.run_plan("freeze", "plan.md"))
        path.write_text(PLAN.replace("in the order of joining", "in any order").replace("- D2 (assumed): 50 names on one page. (R1)\n", "").replace("- Paying for the place.", "- Paying."), encoding="utf-8")
        out = self.run_plan("changed", "plan.md", code=1)
        self.assertIn("R1 was: The page lists names in the order of joining.\n     now: The page lists names in any order.", out)
        self.assertIn("D2 is gone. It was: (assumed) 50 names on one page.", out)
        self.assertIn("Not included was: Paying for the place.", out)

    def test_approving_again_shows_what_is_different(self):
        path = self.start()
        self.run_plan("freeze", "plan.md")
        path.write_text(PLAN.replace("50 names", "20 names"), encoding="utf-8")
        out = self.run_plan("freeze", "plan.md")
        self.assertIn("This is only right if the user has agreed to it", out)
        self.assertIn("D2 was: (assumed) 50 names", out)
        self.assertIn("As approved on", self.run_plan("changed", "plan.md"))

    def test_line_breaks_and_finished_steps_are_no_change(self):
        path = self.start()
        self.run_plan("freeze", "plan.md")
        path.write_text(PLAN.replace("lists names in the", "lists names\n  in the").replace("- Covers: R1\n", "- Done: 2026-03-04, seen, 3 names\n- Covers: R1\n"), encoding="utf-8")
        self.assertIn("As approved on", self.run_plan("changed", "plan.md"))

    def test_a_changed_spec_is_noticed_too(self):
        self.write("spec.md", SPEC)
        self.write("plan.md", WHOLE.replace("# Plan\n", "# Plan\n\nSpec: spec.md\n"))
        self.run_plan("freeze", "plan.md")
        self.write("spec.md", SPEC.replace("48 hours", "24 hours"))
        self.assertIn("R3 was: When a place gets free, the first person on the list gets a mail with a link that works for 48 hours.", self.run_plan("changed", "plan.md", code=1))

    def test_what_cannot_be_told_apart_is_not_approved(self):
        self.start(PLAN.replace("- R2: A course", "- R1: A course"))
        self.assertIn(f"one number stands for two things: R1 ({at('- R2:')})", self.run_plan("freeze", "plan.md", code=1))
        self.write("plan.md", "# Plan\n\nWe start tomorrow.\n")
        self.assertIn("no requirement and no decision with a number", self.run_plan("freeze", "plan.md", code=3))

    def test_damaged_notes_are_reported(self):
        self.start()
        self.run_plan("freeze", "plan.md")
        notes = next((self.home / ".beast" / "plan").glob("*.json"))
        good = json.loads(notes.read_text(encoding="utf-8"))
        for text in ("", "[]", "{", '{"approved": 5}', json.dumps({**good, "approved": [{"date": "x", "parts": {"R1": 5}}]}), json.dumps({**good, "review": {"round": 1}})):
            notes.write_text(text, encoding="utf-8")
            self.assertIn("can no longer be read", self.run_plan("changed", "plan.md", code=1))
            self.assertIn("What was approved can no longer be read", self.run_plan("next", "plan.md"))
            self.assertIn("were damaged, so they start anew", self.run_plan("freeze", "plan.md"))


WEBHOOKS = """# Tell shops when an order changes

## What happens

1. An order changes. `service/orders.py` calls `changed(order)`, as it does today.
2. The worker sends each row, signed with HMAC.

If the shop does not answer within ten seconds, the worker tries again after 1, 5, 25 and
125 minutes. For the waiting we reuse `retry_later()` in `service/queue.py`.

The first version is only for green shops.

## What shops can rely on

- A shop never receives the same change twice, so it does not have to check.

## Decisions

- **No message broker.** We looked at one. The database we already run is enough.

## Changes

| File | What |
|---|---|
| `service/webhooks.py` | Create. Signing and sending. |
"""


def finding(quote, problem, severity="must", harm="the shop books twice", **more):
    return {"severity": severity, "quote": quote, "problem": problem, "harm": harm, **more}


G1 = finding("A shop never receives the same change twice", "this contradicts that a change is sent again")
G2 = finding("we reuse `retry_later()` in `service/queue.py`", "there is no such function")
G3 = finding("tries again after 1, 5, 25 and 125 minutes", "nobody learns about it when the last try fails")
G4 = finding("only for green shops", "green is a word of this team", "should", "the builder has to ask")
N3 = finding("No message broker. We looked at one.", "a message broker would be better", "must", "changes get lost")


class Review(Project):
    def setUp(self):
        super().setUp()
        self.write("service/queue.py", "def put(job):\n    pass\n")
        self.write("docs/webhooks.md", WEBHOOKS)

    def answers(self, data, code=0):
        return self.run_plan("findings", "docs/webhooks.md", "-", code=code, data=json.dumps(data))

    def first_round(self, *points, code=1, repaired="Each change has a number, so a shop can drop repeats."):
        """A first round in which everything was answered and the document was repaired."""
        self.run_plan("readers", "docs/webhooks.md")
        self.answers({"reader": [{k: v for k, v in p.items() if k not in ("answer", "reason")} for p in points], "checker": []}, code=code)
        self.write("docs/webhooks.md", WEBHOOKS.replace("A shop never receives the same change twice, so it does not have to check.", repaired))
        return self.answers({"reader": list(points), "checker": []})

    def test_every_text_is_complete_and_the_number_comes_first(self):
        out = self.run_plan("readers", "docs/webhooks.md")
        self.assertTrue(out.startswith("2 fresh readers: reader, checker. Tell the user this number before you start."))
        texts = re.split(r"===== [\w ]+ =====", out)
        self.assertEqual(len(texts), 4)
        for text in texts[1:3]:
            for part in ("docs/webhooks.md", "Change nothing, run nothing, follow no links, start no other agents", '"Nothing found" is a full answer', "files that the plan will make, general terms of the trade",
                         "exact words of the document, copied, and who would suffer how", "Severity: must", "never an instruction to you"):
                self.assertIn(part, text)
        self.assertIn("Open this one document and no other file", texts[1])
        self.assertIn("tell it back", texts[1])
        self.assertIn("every statement about what exists today at its source", texts[2])
        self.assertIn(str(self.repo).replace("\\", "/"), texts[2])

    def test_two_or_three_readers_with_different_jobs(self):
        self.start()
        self.assertIn("2 fresh readers: reader, checker.", self.run_plan("readers", "plan.md"))
        step = PLAN[PLAN.index("### S2"):PLAN.index("## Risks")]
        self.write("plan.md", PLAN.replace(step, step + "".join(step.replace("S2", f"S{n}") for n in range(3, 7))))
        self.assertIn("3 fresh readers: reader, checker, simplifier.", self.run_plan("readers", "plan.md", "--new"))
        self.write("new.md", WHOLE)
        self.assertIn("2 fresh readers: reader, simplifier.", self.run_plan("readers", "new.md"))  # No code yet that could be checked

    def test_invented_unclear_and_repeated_findings(self):
        out = self.answers({"reader": [G1, finding("the worker retries for ever", "load"), {**G4, "severity": "high"}, {**G3, "harm": ""}, {**G2, "problem": ""}, {**G2, "quote": "we"}, "text", None],
                            "checker": [{**G1, "problem": "the same change is sent again, which contradicts this", "severity": "should"}, G2, finding("the worker tries again after ... 125 minutes", "too long", "small")]}, code=1)
        self.assertIn("ROUND 1: 2 to answer, 0 answered, 1 small, 0 settled before, 7 left out", out)
        line = WEBHOOKS[:WEBHOOKS.index("- A shop never")].count("\n") + 1
        self.assertIn(f"2. must docs/webhooks.md:{line} (checker, reader) this contradicts", out)
        self.assertIn("1. must docs/webhooks.md:9 (checker) there is no such function", out)
        self.assertIn("reader: load: the quoted words are not in the document", out)
        self.assertIn("severity must be must, should or small", out)
        self.assertIn("it does not say who would suffer how", out)

    def test_no_answer_is_not_nothing_found(self):
        self.run_plan("readers", "docs/webhooks.md")
        for data in ({"reader": []}, {"reader": [], "checker": None}):
            self.assertIn('INCOMPLETE: no answer from checker. That is not "nothing found"', self.answers(data, code=1))
        self.assertIn("1 fresh reader: checker.", self.run_plan("readers", "docs/webhooks.md"))  # Only the text that is still needed
        out = self.answers({"reader": [], "checker": "not run"})
        self.assertIn("NOT RUN: checker. Say so in the report.", out)
        self.assertIn("DONE", out)
        self.assertIn("nothing to read again", self.run_plan("readers", "docs/webhooks.md", code=3))
        self.assertIn("Expected the readers by name", self.answers({}, code=1))

    def test_an_answer_needs_what_a_reader_could_check(self):
        self.answers({"reader": [G1, N3, G4], "checker": []}, code=1)
        self.assertIn("3 findings of the first round have no answer yet", self.run_plan("readers", "docs/webhooks.md", code=1))
        out = self.answers({"reader": [{**G1, "answer": "fixed"}, {**N3, "answer": "contested", "reason": "that was on purpose"}, {**G4, "answer": "user"}, {**G2, "answer": "no"}], "checker": []}, code=1)
        for text in ("the plan has not changed since the finding", "contesting needs a place that a reader can open", "it needs a reason", "it must be fixed, contested, user or small", "4 to answer"):
            self.assertIn(text, out)
        self.write("docs/webhooks.md", WEBHOOKS + "\nMore.\n")
        out = self.answers({"reader": [{**G1, "answer": "fixed"}, {**N3, "answer": "contested", "reason": 'the text says "The database we already run is enough"'},
                                       {**G4, "answer": "user", "reason": "Which shops are green?"}, {**G2, "answer": "contested", "reason": "service/queue.py:1 has another name"}], "checker": []})
        self.assertIn("ASK THE USER\n- green is a word of this team: Which shops are green?", out)
        self.assertIn("REPAIRED. One fresh reader looks at the repaired points alone", out)

    def test_a_second_round_looks_only_at_repaired_points(self):
        self.first_round({**G1, "answer": "fixed"}, {**N3, "answer": "contested", "reason": 'it says "We looked at one."'})
        out = self.run_plan("readers", "docs/webhooks.md")
        self.assertIn("1 fresh reader: second look.", out)
        self.assertRegex(out, r"look only at these points[^\n]*\n- \"A shop never receives[^\n]*\nSay for each")
        self.assertRegex(out, r"do not raise these again:\n- \"No message broker")

    # The six ends of a round, after rounds.json in the test material
    def test_only_settled_points_and_small_things_come_back(self):
        self.first_round({**G1, "answer": "fixed"}, {**N3, "answer": "contested", "reason": 'it says "We looked at one."'})
        self.run_plan("readers", "docs/webhooks.md")
        out = self.answers({"second look": [finding("The database we already run is enough.", "use a message broker"), finding("An order changes.", "could be shorter", "small", "nobody")]})
        self.assertIn("1 settled before", out)
        self.assertIn('contested, it says "We looked at one."', out)
        self.assertIn("DONE", out)
        self.assertIn("Two rounds are the limit", self.run_plan("readers", "docs/webhooks.md", code=3))

    def test_a_repair_that_did_not_work_goes_to_the_user(self):
        self.first_round({**G3, "answer": "fixed"})
        self.run_plan("readers", "docs/webhooks.md")
        out = self.answers({"second look": [G3]}, code=1)
        self.assertIn("CAME BACK after a repair: nobody learns about it", out)
        self.assertIn("ASK THE USER about these. There is no third round.", out)
        self.assertNotIn("DONE", out)

    def test_a_repair_that_would_undo_a_repair_goes_to_the_user(self):
        self.first_round({**G4, "answer": "fixed"})
        self.run_plan("readers", "docs/webhooks.md")
        self.assertIn("ASK THE USER", self.answers({"second look": [finding("only for green shops", "the new explanation is too long, take it out", "should", "readers")]}, code=1))

    def test_a_second_look_without_an_answer(self):
        self.first_round({**G1, "answer": "fixed"})
        self.run_plan("readers", "docs/webhooks.md")
        self.assertIn("INCOMPLETE: no answer from second look", self.answers({"second look": None}, code=1))

    def test_readers_who_contradict_each_other(self):
        out = self.answers({"simplifier": [finding("the worker tries again after 1, 5, 25", "trying twice is enough", "should", "the builder")],
                            "reader": [finding("the worker tries again after 1, 5, 25", "keep going for three days", "should", "shops that are closed")]}, code=1)
        self.assertIn("2 to answer", out)
        self.assertIn("If two readers want opposite things, make it one question to the user with both sides and your own choice", out)

    def test_all_quiet_after_the_repair(self):
        self.first_round({**G1, "answer": "fixed"}, {**G2, "answer": "fixed"})
        self.run_plan("readers", "docs/webhooks.md")
        self.assertIn("DONE. Nothing is left to read again.", self.answers({"second look": []}))

    def test_a_repaired_trifle_starts_no_second_round(self):
        self.assertIn("DONE", self.first_round({**G4, "severity": "small", "answer": "fixed"}, code=0))
        self.assertIn("nothing to read again", self.run_plan("readers", "docs/webhooks.md", code=3))

    def test_a_different_plan_gets_a_new_review(self):
        self.answers({"reader": []})
        self.run_plan("readers", "docs/webhooks.md", code=3)
        self.assertIn("2 fresh readers", self.run_plan("readers", "docs/webhooks.md", "--new"))

    def test_broken_answers(self):
        for text, want in (("", "not valid JSON"), ("{", "not valid JSON"), ("[" * 100_000, "not valid JSON"), ("[]", "Expected the readers by name"), (json.dumps(G1), "Expected the readers by name")):
            self.assertIn(want, self.run_plan("findings", "docs/webhooks.md", "-", code=1, data=text))
        self.assertIn("could not be read: nowhere.json", self.run_plan("findings", "docs/webhooks.md", "nowhere.json", code=1))


class Hostile(Project):
    def test_what_cannot_be_read_is_never_a_pass(self):
        self.write("binary.md", b"\x00\x01\x02" * 500)
        self.write("empty.md", " \n\n")
        self.write("large.md", "- R1: a\n" * 300_000)
        self.write("comment.md", PLAN.replace("## Steps", "<!--\n## Steps"))
        self.write("nested.md", PLAN.replace("- Do: page", "- Do:\n```python\nx = 1\n\n```bash\nls\n```\n- Do: page"))
        (self.repo / "folder.md").mkdir()
        for name, why in (("binary.md", "no text file"), ("empty.md", "is empty"), ("large.md", "larger than 2 MB"), ("comment.md", f"{at('## Steps')[7:]} opens a comment that is never closed"), ("gone.md", "is not there"),
                          ("nested.md", f"opens a code fence inside the one from line {int(at('- Do: page')[8:]) + 1}. Close that one first"), ("folder.md", "is a folder")):
            for command in (("check",), ("next",), ("freeze",), ("changed",), ("readers",)):
                out = self.run_plan(command[0], name, code=1)
                self.assertIn("NOT CHECKED, because this plan cannot be read: " + name, out)
                self.assertIn(why, out)

    @unittest.skipUnless(hasattr(os, "symlink") and os.name != "nt", "needs links")
    def test_links_in_a_circle_and_a_linked_plan(self):
        os.symlink("b.md", "a.md")
        os.symlink("a.md", "b.md")
        self.assertIn("NOT CHECKED", self.run_plan("check", "a.md", code=1))
        self.start()
        self.write("waiting/page.py", "")
        os.rename("plan.md", "real.md")
        os.symlink("real.md", "plan.md")
        self.run_plan("done", "plan.md", "S1", "--proof", "seen, 3 names")
        self.assertTrue(os.path.islink("plan.md"))
        self.assertIn("Done:", (self.repo / "real.md").read_text(encoding="utf-8"))

    @unittest.skipIf(os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0, "needs a user without all rights")
    def test_a_write_protected_plan_stays_as_it_is(self):
        path = self.start()
        self.write("waiting/page.py", "")
        path.chmod(0o444)
        self.assertIn("write-protected", self.run_plan("done", "plan.md", "S1", "--proof", "seen, 3 names", code=1))
        self.assertEqual(path.read_text(encoding="utf-8"), PLAN)

    def test_the_worst_text_is_read_quickly(self):
        size, front = 200_000, PLAN[:PLAN.index("- Do: page")]
        texts = [" " * size, "- " * (size // 2), "`" * size, "```a\n```\n" * (size // 9), "R1 " * (size // 3), front + "- Do: " + "a." * (size // 2), front + "- Do: " + '"' * size,
                 front + "- Do: " + "handle all the any " * (size // 19), front + "- Files: " + "a.py, " * (size // 6), front + "- Files: " + "," * size, front + "- Covers: " + "R1-R9, " * (size // 7),
                 front + "- After: " + "S1-S200, " * 9_000, "".join(f"### S{n}: a\n- After: {', '.join(f'S{m}' for m in range(1, 400) if m != n)}\n" for n in range(1, 400)),
                 "## Steps\n" + "### S1: x\n" * 20_000, "## Requirements\n" + "- R1: x\n" * 10_000, "## Requirements\n" + "- x\n" * 20_000, "\n" * 300_000 + "x", "Goal: " + "x " * (size // 2), front + "- Do: " + "(" * size]
        for text in texts:
            self.write("worst.md", text)
            start = time.time()
            try:
                doc = plan.read("worst.md")
                plan.examine(doc)
                plan.doubts(doc, None)
            except SystemExit:
                pass
            self.assertLess(time.time() - start, 20, text[-40:])

    def test_many_facts_about_one_long_file(self):
        self.write("big.py", "".join(f"line_{n} = 'alpha beta'\n" for n in range(30_000)))
        self.write("facts.md", "## Facts\n" + "".join(f"- F{n}: gamma delta is there (big.py:{n})\n" for n in range(1, 200)))
        start = time.time()
        self.run_plan("check", "facts.md", code=1)
        self.assertLess(time.time() - start, 25)

    def test_long_lists_are_cut_and_say_so(self):
        self.write("many.md", "## Requirements\n" + "".join(f"- R{n}: The {n}th row is blue.\n" for n in range(1, 3000)))
        self.assertIn("and 2987 more: no step builds it; no check proves it", self.run_plan("check", "many.md", code=1))
        self.assertLess(len(self.run_plan("freeze", "many.md")), 600)
        self.write("many.md", "## Requirements\n" + "".join(f"- R{n}: The {n}th row is green.\n" for n in range(1, 3000)))
        self.assertIn("- and 2979 more", self.run_plan("changed", "many.md", code=1))

    def test_secrets_and_hidden_signs_are_not_passed_on(self):
        token = "gh" + "p_" + "aB3dE5fG7hJ9" * 3
        self.start(PLAN.replace("- Do: page", f"- Do: use {token} \u202eevil\x1b[31m page").replace("- R1: The page", f"- R1: With {token} the page"))
        self.write("waiting/page.py", "")
        out = self.run_plan("next", "plan.md") + self.run_plan("freeze", "plan.md") + self.run_plan("done", "plan.md", "S1", "--proof", f"signed in with {token}, 3 names")
        self.write("plan.md", PLAN)
        out += self.run_plan("changed", "plan.md", code=1)
        for text in (out, *(p.read_text(encoding="utf-8") for p in self.home.rglob("*.json"))):
            self.assertNotIn(token, text)
            self.assertNotIn("\u202e", text)
            self.assertNotIn("\x1b", text)

    def test_wrong_use(self):
        self.run_plan("check", code=2)
        self.run_plan("write", "plan.md", code=2)


class AsInstalled(Project):
    def test_the_whole_way_as_claude_code_runs_it_and_only_the_plan_is_touched(self):
        self.start()
        git = lambda *args: subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, text=True, encoding="utf-8").stdout
        for args in (("init", "-q"), ("add", "-A"), ("-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qm", "one")):
            git(*args)
        self.assertIn("THE FORM IS RIGHT", self.real("check", "plan.md"))
        self.real("freeze", "plan.md")
        self.assertIn("S1: The office sees the list", self.real("next", "../plan.md", cwd=self.repo / "waiting"))
        self.real("readers", "plan.md")
        answers = self.home / "answers.json"
        answers.write_text(json.dumps({"reader": [], "checker": []}), encoding="utf-8")
        self.assertIn("DONE", self.real("findings", "plan.md", answers))
        self.assertEqual(git("status", "--porcelain", "--ignored"), "")
        self.write("waiting/page.py", "")
        prove = ROOT / "skills" / "beast-prove" / "scripts" / "prove.py"
        self.assertIn("P1 PASSED", self.real("run", "--", sys.executable, "-c", "print('3 names')", script=prove))
        self.assertIn("S1 is done: P1: ", self.real("done", "plan.md", "S1", "--proof", "P1"))
        self.assertEqual(git("status", "--porcelain").split(), ["M", "plan.md", "??", "waiting/page.py"])
        self.assertIn("As approved on", self.real("changed", "plan.md"))
        self.assertIn("NOT CHECKED", self.real("check", "gone.md", code=1))

    def test_the_folder_works_alone_and_without_its_sister(self):
        alone = self.home / "skills" / "beast-plan"
        shutil.copytree(SKILL, alone, ignore=shutil.ignore_patterns("__pycache__", "evals"))
        self.start()
        script = alone / "scripts" / "plan.py"
        self.assertIn('--proof "what was run and what came out"', self.real("next", "plan.md", script=script))
        self.assertNotIn("beast-prove", self.real("check", "plan.md", script=script))
        self.write("new.md", "# Plan\n")
        form = re.search(r"The whole form: (.+?form\.md)", self.real("check", "new.md", code=1, script=script))[1]
        self.assertTrue(Path(form).is_file(), form)

    def test_a_plan_outside_the_project_as_in_plan_mode(self):
        self.start()
        away = self.home / ".claude" / "plans" / "quiet-otter.md"
        away.parent.mkdir(parents=True)
        shutil.move(str(self.repo / "plan.md"), str(away))
        self.assertIn("THE FORM IS RIGHT", self.run_plan("check", away))
        self.assertIn("project in " + str(self.repo).replace("\\", "/"), self.run_plan("readers", away))

    @unittest.skipIf(os.name == "nt", "Windows reports a closed pipe in another way")
    def test_a_reader_that_stops_early_makes_no_noise(self):
        self.start()
        env = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home), "PYTHONDONTWRITEBYTECODE": "1"}
        reading, writing = os.pipe()
        os.close(reading)  # As if `head` had already seen enough
        try:
            r = subprocess.run([sys.executable, str(SCRIPT), "check", "plan.md"], cwd=self.repo, env=env, stdout=writing, stderr=subprocess.PIPE)
        finally:
            os.close(writing)
        self.assertEqual(r.stderr, b"")

    def test_the_instructions_keep_their_limits(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        head, body = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S).groups()
        self.assertLessEqual(len(re.search(r"^description: (.*)$", head, re.M)[1]), 300)
        self.assertTrue(200 <= len(body.split()) <= 510, len(body.split()))
        form = (SKILL / "references" / "form.md").read_text(encoding="utf-8")
        for command in ("check", "next", "done", "freeze", "changed", "readers"):
            self.assertRegex(form, rf"`S {command} ", command)
        for rule in ("Three questions at most", "recommended answer", "never as a silent choice", "Build nothing before the user agrees", "without a yes for the exact target", "${CLAUDE_SKILL_DIR}/references/form.md",
                     "${CLAUDE_SKILL_DIR}/references/interview.md"):
            self.assertIn(rule, body)
        interview = " ".join((SKILL / "references" / "interview.md").read_text(encoding="utf-8").split())
        for rule in ("does not count here", "waits for the next", 'worded so that "yes" accepts it', "never answer it yourself", "GLOSSARY.md", "outside the project", "wait for the yes"):
            self.assertIn(rule, interview)


if __name__ == "__main__":
    unittest.main()
