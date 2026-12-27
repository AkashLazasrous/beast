"""beast-prove: a check counts only if it really ran, and only until the files change."""
import contextlib
import hashlib
import importlib.util
import io
import json
import locale
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

os.environ.update(GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="maintenance.auto", GIT_CONFIG_VALUE_0="false",  # Or a new Git still tidies up while a test deletes its folder
                  GIT_CONFIG_KEY_1="commit.gpgsign", GIT_CONFIG_VALUE_1="false")  # Or every commit asks a user who signs for a password
ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "beast-prove" / "scripts" / "prove.py"
sys.path.insert(0, str(SCRIPT.parent))
spec = importlib.util.spec_from_file_location("prove", SCRIPT)
prove = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prove)
sys.path.pop(0)
PY = sys.executable
TOKEN = "gh" + "p_" + "aB3dE5fG7hJ9" * 3
KEY = "-----BEGIN RSA PRIVATE" + " KEY-----\n" + "\n".join(f"{n:02}" + "MIIEowIBAAKCAQEAt7pQ" * 3 for n in range(24)) + "\n-----END RSA PRIVATE" + " KEY-----"

# name: (output, exit code, verdict, passed, failed, skipped)
OUTPUTS = {
    "pytest": ("....\n===== 120 passed, 2 skipped, 3 warnings in 3.21s =====\n", 0, "PASSED", 120, 0, 2),
    "pytest long run": ("===== 7 passed in 75.10s (0:01:15) =====\n", 0, "PASSED", 7, 0, 0),
    "pytest quiet": ("...   [100%]\n3 passed in 0.01s\n", 0, "PASSED", 3, 0, 0),
    "pytest failing": ("FAILED tests/test_a.py::test_x - assert 1 == 2\n==== 1 failed, 3 passed in 0.12s ====\n", 1, "FAILED", 3, 1, 0),
    "pytest 9 with parts of tests": ("uuu..   [100%]\n2 passed, 3 subtests passed in 0.02s\n", 0, "PASSED", 2, 0, 0),
    "pytest in colour, all skipped": ("\x1b[33ms\x1b[0m\x1b[33m   [100%]\x1b[0m\n\x1b[33m\x1b[33m\x1b[1m1 skipped\x1b[0m\x1b[33m in 0.01s\x1b[0m\x1b[0m\n", 0, "UNCLEAR", 0, 0, 1),
    "pytest that only lists": ("tests/test_a.py::test_x\n\n1 test collected in 0.01s\n", 0, "UNCLEAR", None, None, None),
    "pytest behind a pipe": ("==== 1 failed, 3 passed in 0.12s ====\n", 0, "FAILED", 3, 1, 0),
    "pytest with nothing": ("collected 0 items\n\n==== no tests ran in 0.01s ====\n", 0, "UNCLEAR", None, None, None),
    "pytest all left out": ("==== 5 deselected in 0.02s ====\n", 0, "UNCLEAR", 0, 0, 5),
    "pytest with a name that nothing has": ("5 deselected in 0.02s\n", 5, "UNCLEAR", 0, 0, 5),
    "pytest with a file that is not there": ("ERROR: file or directory not found: x.py\n\nno tests ran in 0.00s\n", 4, "UNCLEAR", None, None, None),
    "pytest that cannot read a test": ("ERROR tests/test_a.py - ImportError: x\n1 error in 0.10s\n", 2, "FAILED", 0, 1, 0),
    "unittest": ("..s\n---\nRan 3 tests in 0.001s\n\nOK (skipped=1)\n", 0, "PASSED", 2, 0, 1),
    "unittest failing": ("F\n---\nRan 4 tests in 0.001s\n\nFAILED (failures=1, errors=1)\n", 1, "FAILED", 2, 2, 0),
    "unittest with a failure that is expected": ("..x\n---\nRan 3 tests in 0.001s\n\nOK (expected failures=1)\n", 0, "PASSED", 3, 0, 0),
    "unittest with a success that is not": ("u\n---\nRan 2 tests in 0.001s\n\nFAILED (expected failures=1, unexpected successes=1)\n", 0, "FAILED", 1, 1, 0),
    "unittest with nothing": ("\n---\nRan 0 tests in 0.000s\n\nOK\n", 0, "UNCLEAR", 0, 0, 0),
    "jest": ("Test Suites: 1 failed, 2 passed, 3 total\nTests:       1 failed, 12 passed, 13 total\nSnapshots:   0 total\nTime:        2.1 s\n", 1, "FAILED", 12, 1, 0),
    "jest that finds nothing": ("No tests found, exiting with code 1\n", 1, "UNCLEAR", None, None, None),
    "jest that cannot read a test": ("FAIL a.test.js\n  Test suite failed to run\n\nTest Suites: 1 failed, 1 total\nTests:       0 total\n", 1, "FAILED", 0, 0, 0),
    "npm without a test script": ("> echo \"Error: no test specified\" && exit 1\n\nError: no test specified\n", 1, "UNCLEAR", None, None, None),
    "jest all skipped": ("Tests:       4 skipped, 4 total\n", 0, "UNCLEAR", 0, 0, 4),
    "vitest": (" Test Files  3 passed (3)\n      Tests  12 passed | 1 skipped (13)\n   Start at  10:00:00\n", 0, "PASSED", 12, 0, 1),
    "mocha": ("  12 passing (30ms)\n  1 pending\n", 0, "PASSED", 12, 0, 1),
    "mocha failing": ("  2 passing (30ms)\n  1 failing\n", 1, "FAILED", 2, 1, 0),
    "node": ("\u2139 tests 5\n\u2139 suites 0\n\u2139 pass 4\n\u2139 fail 0\n\u2139 cancelled 0\n\u2139 skipped 1\n\u2139 todo 0\n\u2139 duration_ms 52\n", 0, "PASSED", 4, 0, 1),
    "tap totals": ("# tests 3\n# pass 3\n# fail 0\n", 0, "PASSED", 3, 0, 0),
    "bats": ("1..3\nok 1 starts\nnot ok 2 stops\nok 3 waits # skip no network\n", 1, "FAILED", 1, 1, 1),
    "go": ("ok  \texample.com/a\t0.012s\n?   \texample.com/b\t[no test files]\n", 0, "PASSED", 1, 0, 0),
    "go without tests": ("?   \texample.com/b\t[no test files]\n", 0, "UNCLEAR", None, None, None),
    "go with names, all skipped": ("=== RUN   TestA\n    a_test.go:5: needs a database\n--- SKIP: TestA (0.00s)\n--- PASS: TestB (0.00s)\n    --- SKIP: TestB/one (0.00s)\nPASS\nok  \texample.com/a\t0.009s\n", 0, "UNCLEAR", 0, 0, 2),
    "go with names": ("--- FAIL: TestC (0.00s)\n    --- PASS: TestC/one (0.00s)\n    --- FAIL: TestC/two (0.00s)\n        --- FAIL: TestC/two/deep (0.00s)\n--- PASS: TestD (0.00s)\nFAIL\nFAIL\texample.com/a\t0.01s\nok  \texample.com/b\t0.01s\n", 1, "FAILED", 2, 1, 0),
    "go nothing matched": ("testing: warning: no tests to run\nPASS\nok  \texample.com/a\t0.01s [no tests to run]\n", 0, "UNCLEAR", 0, 0, 0),
    "go from the cache": ("ok  \texample.com/a\t(cached)\n", 0, "UNCLEAR", 1, 0, 0),
    "go with one part from the cache": ("ok  \texample.com/a\t0.012s\nok  \texample.com/b\t(cached)\n", 0, "PASSED", 2, 0, 0),
    "go failing": ("--- FAIL: TestX (0.00s)\nFAIL\nFAIL\texample.com/a\t0.01s\n", 1, "FAILED", 0, 1, 0),
    "cargo": ("test result: ok. 3 passed; 0 failed; 1 ignored; 0 measured; 0 filtered out\n\ntest result: ok. 2 passed; 0 failed; 0 ignored; 0 measured\n", 0, "PASSED", 5, 0, 1),
    "dotnet": ("Passed!  - Failed:     0, Passed:    12, Skipped:     1, Total:    13, Duration: 1 s - Orders.Tests.dll (net8.0)\n", 0, "PASSED", 12, 0, 1),
    "dotnet two projects": ("Passed!  - Failed: 0, Passed: 2, Skipped: 0, Total: 2\nFailed!  - Failed: 1, Passed: 3, Skipped: 0, Total: 4\n", 1, "FAILED", 5, 1, 0),
    "dotnet new platform": ("Test run summary: Passed!\n  total: 5\n  failed: 0\n  succeeded: 5\n  skipped: 0\n  duration: 1s\n", 0, "PASSED", 5, 0, 0),
    "dotnet nothing matched": ("No test matches the given testcase filter `Name~X` in /a/b.dll\n", 0, "UNCLEAR", None, None, None),
    "maven": ("[INFO] Tests run: 5, Failures: 0, Errors: 0, Skipped: 1, Time elapsed: 0.1 s - in com.x.OrderTest\n[INFO] Results:\n[INFO] Tests run: 5, Failures: 0, Errors: 0, Skipped: 1\n", 0, "PASSED", 4, 0, 1),
    "gradle not run again": ("> Task :test UP-TO-DATE\n\nBUILD SUCCESSFUL in 1s\n", 0, "UNCLEAR", None, None, None),
    "gradle without tests": ("> Task :test NO-SOURCE\n\nBUILD SUCCESSFUL in 1s\n", 0, "UNCLEAR", None, None, None),
    "gradle failing": ("10 tests completed, 1 failed\n", 1, "FAILED", 9, 1, 0),
    "nx": (" >  NX   Successfully ran target test\n   Nx read the output from the cache instead of running the command\n", 0, "UNCLEAR", None, None, None),
    "rspec": ("12 examples, 0 failures, 1 pending\n", 0, "PASSED", 11, 0, 1),
    "phpunit": ("OK (5 tests, 10 assertions)\n", 0, "PASSED", 5, 0, 0),
    "phpunit failing": ("Tests: 5, Assertions: 9, Failures: 1, Skipped: 1.\n", 1, "FAILED", 3, 1, 1),
    "minitest": ("5 runs, 10 assertions, 0 failures, 0 errors, 1 skips\n", 0, "PASSED", 4, 0, 1),
    "swift": ("Executed 10 tests, with 0 failures (0 unexpected) in 0.1 (0.2) seconds\n", 0, "PASSED", 10, 0, 0),
    "pester": ("Tests Passed: 10, Failed: 0, Skipped: 1, Inconclusive: 0, NotRun: 0\n", 0, "PASSED", 10, 0, 1),
    "bun": (" 12 pass\n 0 fail\n 30 expect() calls\nRan 12 tests across 3 files. [50.00ms]\n", 0, "PASSED", 12, 0, 0),
    "deno": ("ok | 3 passed | 0 failed (12ms)\n", 0, "PASSED", 3, 0, 0),
    "playwright": ("  1 flaky\n    [chromium] a.spec.ts:3:1\n  10 passed (12.3s)\n", 0, "PASSED", 10, 0, 0),
    "make with an empty target": ("make: Nothing to be done for 'test'.\n", 0, "UNCLEAR", None, None, None),
    "make beside a folder called test": ("make: 'test' is up to date.\n", 0, "UNCLEAR", None, None, None),
    "make that builds": ("make: Nothing to be done for 'all'.\n", 0, "PASSED", None, None, None),
    "turbo without a task": (" WARNING  No tasks were executed as part of this run.\n\n Tasks:    0 successful, 0 total\n", 0, "UNCLEAR", None, None, None),
    "a plan of no tests": ("1..0\n", 0, "UNCLEAR", None, None, None),
    "a build": ("Build succeeded.\n    0 Warning(s)\n    0 Error(s)\n", 0, "PASSED", None, None, None),
    "a script that prints an error": ("starting\nError: connection refused\n", 0, "PASSED", None, None, None),
}


class Judge(unittest.TestCase):
    def test_known_outputs(self):
        for name, (text, code, verdict, passed, failed, skipped) in OUTPUTS.items():
            with self.subTest(name):
                got, notes, counts = prove.judge(code, text, [], False, [])
                self.assertEqual(got, verdict, (notes, counts))
                if passed is None:
                    self.assertIsNone(counts)
                else:
                    self.assertEqual((counts["passed"], counts["failed"], counts["skipped"]), (passed, failed, skipped))

    def test_the_command_matters_too(self):
        node = "TAP version 13\n# Subtest: test/vat.test.js\nok 1 - test/vat.test.js\n1..1\n# tests 1\n# pass 1\n# fail 0\n"
        more = "# Subtest: my test/vat.test.js\nok 1 - my test/vat.test.js\n# Subtest: reads config.js\nok 2 - reads config.js\n1..2\n# tests 2\n# pass 2\n# fail 0\n"
        for name, command, text, verdict, form in (
                ("a name filter that matched nothing", "node --test --test-name-pattern=rounding", node, "UNCLEAR", False),
                ("the same, started by npm", "npm run test:rounding", "> node --test --test-name-pattern=rounding\n" + node, "UNCLEAR", False),
                ("a file whose tests are commented out", "node --test", node, "UNCLEAR", False),
                ("the same with a list for people", "node --test", "\u2714 test/vat.test.js (35.1ms)\n\u2139 tests 1\n\u2139 pass 1\n\u2139 fail 0\n", "UNCLEAR", False),
                ("such a file beside a real test", "node --test", more, "PASSED", False),
                ("a failure that is thrown away", "npm run e2e || true", "clicked 4 buttons\n", "UNCLEAR", False),
                ("the same with a good count", "npm test || true", "3 passing\n", "UNCLEAR", False),
                ("the line prints its own exit code", 'python3 check.py; echo "exit: $?"', "checking\nexit: 1\n", "FAILED", False),
                ("and a good one", 'python3 check.py; echo "exit: $?"', "checking\nexit: 0\n", "PASSED", False),
                ("a number that is no exit code", "python3 total.py", "sum\ncode: 7\n", "PASSED", False),
                ("a silent test file", "python3 tests/test_total.py", "", "UNCLEAR", False),
                ("a test file by itself, and another module talks", "python3 test_app.py", "config: defaults\n", "UNCLEAR", False),
                ("a script that counts by itself", "python3 run_tests.py", "adds ... ok\n5 passed, 0 failed\n", "PASSED", False),
                ("in other words", "bash tests/run_tests.sh", "Passed: 5\nFailed: 0\n", "PASSED", False),
                ("and one of its tests fails, with exit code 0", "python3 run_tests.py", "adds ... ok\n4 passed, 1 failed\n", "FAILED", False),
                ("the same as a share", "./run_tests.sh", "4/5 passed\n", "FAILED", False),
                ("a number that belongs to the name of a test", "bash test.sh", "PASS: 200 is returned\n", "PASSED", False),
                ("a shell test that says ok", "bash test.sh", "ok: adds\nok: zero\n", "PASSED", False),
                ("one with check marks", "node calc.test.js", "  \u2713 adds\n", "PASSED", False),
                ("one that says not ok, with exit code 0", "bash test.sh", "ok: adds\nnot ok: zero\n", "UNCLEAR", False),
                ("one that leaves its tests out", "bash test.sh", "skipped: docker is not installed\n", "UNCLEAR", False),
                ("the same without the name of the language", "cd web && ./test_app.py", "config: defaults\n", "UNCLEAR", False),
                ("packages without a test script", "npm test --workspaces --if-present", "", "UNCLEAR", False),
                ("the output went into a file", "npm test > log.txt", "", "UNCLEAR", False),
                ("a question of the shell", "cd web && test -f index.html", "", "PASSED", False),
                ("a comparison with a file of the tests", "diff out.txt tests/out.txt", "", "PASSED", False),
                ("pnpm, all skipped", "pnpm -r test", "packages/web test$ node --test\npackages/web test: # tests 1\npackages/web test: # pass 0\npackages/web test: # skipped 1\npackages/web test: Done\n", "UNCLEAR", False),
                ("turbo, all good", "npx turbo run test", "@s/web:test: # tests 2\n@s/web:test: # pass 2\n@s/web:test: # skipped 0\n", "PASSED", False),
                ("a report that is not about tests", "python3 import.py", "import: 3 skipped\nimport: 40 rows\n", "PASSED", False),
                ("a silent program", "python3 make_report.py", "", "PASSED", False),
                ("a name that only sounds like a test", "python3 latest.py", "", "PASSED", False),
                ("a compiler", "tsc --noEmit", "", "PASSED", True),
                ("a linter through npm", "npm run lint", "> eslint .\n", "PASSED", True),
                ("tests and a build", "npm run build && npm test", "3 passing\n", "PASSED", False)):
            with self.subTest(name):
                got, notes, counts = prove.judge(0, text, [], False, [], [command])
                self.assertEqual((got, prove.form_only(counts, [], [command])), (verdict, form), notes)
        self.assertEqual(prove.judge(0, more, [], False, [], ["node --test"])[1:], (["no test in my test/vat.test.js"], {"passed": 1, "failed": 0, "skipped": 0, "flaky": 0}))
        self.assertEqual(prove.judge(0, "all fine\n", [], False, [], ["bash", "-c", "python3 check.py || true"])[0], "UNCLEAR")
        self.assertEqual(prove.judge(141, "a\n", [], False, [], ["npm test | head -3"])[0], "UNCLEAR")
        self.assertIn("rest of the line", prove.judge(1, "a\n", [], False, [], ["npm test; npm run e2e"])[1][0])

    def test_reasons_are_given(self):
        note = lambda name, code=0: " ".join(prove.judge(code, OUTPUTS[name][0], [], False, [])[1])
        self.assertIn("1 failed, although the exit code is 0", note("pytest behind a pipe"))
        self.assertIn("no test was run, 4 were skipped", note("jest all skipped"))
        self.assertIn("2 skipped, so those are not proven", note("pytest"))
        self.assertIn("came from a cache", note("go from the cache"))
        self.assertIn("Error: connection refused", note("a script that prints an error"))
        self.assertIn("only after a retry", note("playwright"))
        self.assertIn("only the exit code speaks for it", " ".join(prove.judge(0, "", [], False, [])[1]))

    def test_an_expected_text_speaks_for_checks_without_a_test_program(self):
        for command, text in (("python3 test_app.py", "14 checks read\n"), ("node --test", "# 14 checks read\n# Subtest: test/a.test.js\nok 1 - test/a.test.js\n# tests 1\n# pass 1\n")):
            self.assertEqual(prove.judge(0, text, [], False, [], [command])[0], "UNCLEAR")
            self.assertEqual(prove.judge(0, text, ["14 checks"], False, [], [command])[0], "PASSED")
        self.assertEqual(prove.judge(0, "web test: # tests 2\nweb test: # pass 2\n", ["web test: # pass 2"], False, [], ["pnpm -r test"])[0], "PASSED")

    def test_expected_text(self):
        self.assertEqual(prove.judge(0, "status: healthy", ["healthy"], False, [])[0], "PASSED")
        self.assertEqual(prove.judge(0, "status: starting", ["healthy"], False, [])[0], "FAILED")

    def test_a_plan_that_takes_something_away_is_no_pass(self):
        """`terraform plan` ends with exit code 0, also if it is going to destroy a queue with everything in it."""
        judge = lambda text, command, *expect: prove.judge(0, text, list(expect), False, [], [command])
        plan = "  # azurerm_servicebus_queue.orders {}\n\nPlan: {} to add, 0 to change, {} to destroy.\n"
        for command in ("terraform plan", "terraform -chdir=infra plan -out next", "tofu plan"):
            verdict, why, _ = judge(plan.format("must be replaced", 1, 1), command)
            self.assertEqual(verdict, "UNCLEAR", command)
            self.assertIn("queue.orders must be replaced", why[0])
            self.assertEqual(judge(plan.format("will be created", 1, 0), command)[:2], ("PASSED", ["this shows what would change, not that it was done"]), command)
        changes = "Resource and property changes are indicated with these symbols:\n  - Delete\n  + Create\n\nResource changes: {}.\n"
        for command in ("az deployment group what-if -g rg -f main.bicep", "az deployment sub create --what-if -f main.bicep", "New-AzResourceGroupDeployment -TemplateFile main.bicep -WhatIf"):
            self.assertEqual(judge(changes.format("1 to create, 1 to delete"), command)[0], "UNCLEAR", command)
            self.assertEqual(judge(changes.format("1 to create"), command)[0], "PASSED", command)
        self.assertEqual(judge(plan.format("will be destroyed", 0, 1), "terraform plan", "0 to change, 1 to destroy")[0], "PASSED")  # Named beforehand, so it is wanted
        self.assertEqual(judge("the old one will be deleted\n", "grep -rn what-if docs")[0], "PASSED")

    def test_rewritten_expected_results_are_not_a_pass(self):
        self.assertEqual(prove.judge(0, "Tests:       3 passed, 3 total", [], False, ["a/__snapshots__/x.snap"])[0], "UNCLEAR")

    def test_a_key_that_goes_over_many_lines_is_hidden_whole(self):
        shown = "\n".join(prove.highlights(f"reading\n{KEY}\nError: cannot read it\n", 60))
        self.assertIn("reading\n[hidden: private key]", shown)
        self.assertIn("Error: cannot read it", shown)
        self.assertEqual([line for line in KEY.split("\n")[1:-1] if line in shown], [])

    def test_long_output_is_cut_to_the_lines_that_matter(self):
        text = "\n".join([f"ok step {n}" for n in range(3000)] + ["AssertionError: 2 != 6"] + [f"cleanup {n}" for n in range(500)] + ["1 failed"])
        shown = prove.highlights(text, 30)
        self.assertLessEqual(len(shown), 36)
        self.assertTrue(any("AssertionError: 2 != 6" in x for x in shown))
        self.assertEqual(shown[-1], "1 failed")

    def test_hostile_output_is_read_quickly(self):
        for text in ("1 passed, " * 50_000, " " * 300_000, "Tests: " + "1 " * 100_000, "=" * 300_000, "ok 1" * 50_000, ("1 failed, " * 200 + "x\n") * 100, "a" * 300_000, "python a/" * 30_000, "ok 1 - a.js" * 30_000, "|| " * 100_000,
                     "ok 1 - a.js\n" * 20_000, "# Subtest: " + "test/" * 50_000 + "a.js\nok 1 - " + "test/" * 50_000 + "a.js", "npm test: " * 30_000, "--- PASS: a\n" * 20_000, "x y: \n" * 40_000, "'test" * 50_000):
            start = time.time()
            prove.judge(0, text, [], False, [], [text])
            prove.highlights(text, 30)
            self.assertLess(time.time() - start, 6, text[:20])


class Project(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / "home dir"
        self.repo = Path(temp.name).resolve() / "my repo é"
        self.home.mkdir()
        self.repo.mkdir()

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, text=True, encoding="utf-8").stdout

    def start(self):
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "T")
        self.git("config", "user.email", "t@example.com")
        self.write("cart.py", "def total(items):\n    return sum(i['price'] for i in items)\n")
        self.write("tests/__init__.py", "")
        self.write("tests/test_cart.py", "import unittest\nfrom cart import total\n\n\nclass T(unittest.TestCase):\n"
                                         "    def test_sum(self):\n        self.assertEqual(total([{'price': 2, 'qty': 1}]), 2)\n")
        self.write("README.md", "Cart\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "one")

    def change(self, right=True, test=True):
        if right:
            self.write("cart.py", "def total(items):\n    return sum(i['price'] * i['qty'] for i in items)\n")
        if test:
            with open(self.repo / "tests/test_cart.py", "a", encoding="utf-8") as f:
                f.write("\n    def test_quantity(self):\n        self.assertEqual(total([{'price': 2, 'qty': 3}]), 6)\n")

    def env(self, **more):
        return {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home), "PYTHONDONTWRITEBYTECODE": "1", **more}

    def program(self, *args, code=0):
        """The script as a program of its own."""
        r = subprocess.run([PY, str(SCRIPT), *map(str, args)], cwd=self.repo, env=self.env(), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, r.stderr), (code, ""), r.stdout)
        return r.stdout

    def prove(self, *args, code=0):
        """The same without starting Python again, which would take most of the time."""
        out, back = io.StringIO(), os.getcwd()
        os.chdir(self.repo)
        try:
            with mock.patch.object(prove, "HOME", self.home / ".beast" / "proof"), mock.patch.dict(os.environ, self.env()), mock.patch.object(sys, "argv", ["prove.py", *map(str, args)]), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                got = prove.main()
        except SystemExit as e:
            got = e.code if isinstance(e.code, int) else print(e.code, file=out) or 1
        finally:
            os.chdir(back)
        self.assertEqual(got, code, out.getvalue())
        return out.getvalue()

    def gone(self, pid):
        """Waits until a process that was told to stop is no longer there."""
        for _ in range(100):
            state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
            if not state or state.startswith("Z"):
                return True
            time.sleep(0.1)
        return False

    TESTS = ("--", PY, "-m", "unittest", "discover", "-s", "tests", "-t", ".")


class Run(Project):
    def test_pass_then_out_of_date_then_still_valid_after_a_commit(self):
        self.start()
        self.assertIn("PASSED: 1 passed", self.program("run", "--claim", "tests pass, é", *self.TESTS))
        self.assertIn("HOLDS\n   tests pass, é: ", self.program("status"))
        self.change()
        out = self.prove("status", code=1)
        self.assertIn("OUT OF DATE: changed since then: cart.py, tests/test_cart.py", out)
        self.prove("run", "--claim", "tests pass, é", *self.TESTS)
        self.git("add", "-A")
        self.git("commit", "-qm", "two")
        self.assertIn("HOLDS", self.prove("status"))

    def test_notes_do_not_spoil_a_proof(self):
        self.start()
        self.prove("run", *self.TESTS)
        self.write("README.md", "Cart, explained\n")
        self.assertIn("HOLDS (only notes or pictures changed since)", self.prove("status"))

    def test_a_note_spoils_a_proof_that_is_about_notes(self):
        self.start()
        self.write("docs/use.md", "[a](a.md)\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "docs")
        self.prove("run", "--claim", "all is said", "--", PY, "-c", "print('ok')", "README.md")
        self.prove("run", "--claim", "every link in the docs leads somewhere", "--", PY, "-c", "print('ok')")
        self.prove("run", *self.TESTS)
        self.write("README.md", "Cart, explained\n")
        self.write("docs/use.md", "[a](b.md)\n")
        out = self.prove("status", code=1)
        self.assertIn("P1 OUT OF DATE: changed since then: README.md\n", out)
        self.assertIn("P2 OUT OF DATE: changed since then: README.md, docs/use.md\n", out)
        self.assertIn("P3 HOLDS (only notes or pictures changed since)", out)

    def test_what_programs_write_for_themselves_does_not_spoil_it(self):
        """Many small projects have no .gitignore."""
        self.start()
        self.prove("run", *self.TESTS)
        for name in ("__pycache__/cart.cpython-313.pyc", "tests/__pycache__/x.pyc", ".pytest_cache/v/nodeids"):
            self.write(name, "x\n")
        self.assertIn("P1 HOLDS\n", self.prove("status"))

    @unittest.skipIf(os.name == "nt", "rights")
    def test_a_program_that_may_no_longer_be_started_spoils_it(self):
        self.start()
        self.write("run.sh", "echo ok\n")
        (self.repo / "run.sh").chmod(0o755)
        self.prove("run", *self.TESTS)
        (self.repo / "run.sh").chmod(0o644)
        self.assertIn("OUT OF DATE: changed since then: run.sh", self.prove("status", code=1))

    def test_a_text_file_that_is_data_spoils_it(self):
        self.start()
        self.write("requirements.txt", "left==1\n")
        self.write("tests/pages/a.md", "one\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "data")
        self.prove("run", *self.TESTS)
        self.write("requirements.txt", "left\n")
        self.write("tests/pages/a.md", "two\n")
        self.assertIn("OUT OF DATE: changed since then: requirements.txt, tests/pages/a.md", self.prove("status", code=1))

    @unittest.skipIf(os.name == "nt", "links")
    def test_a_submodule_and_a_link_that_change_once_more_spoil_it(self):
        self.start()
        self.write("lib/a.txt", "one\n")
        for args in (("init", "-q"), ("add", "-A"), ("-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qm", "inner")):
            subprocess.run(["git", *args], cwd=self.repo / "lib", check=True, capture_output=True)
        os.symlink("tests", self.repo / "current")
        self.git("add", "-A")
        self.git("commit", "-qm", "both")
        for name, change in (("lib", lambda text: self.write("lib/a.txt", text)), ("current", lambda text: ((self.repo / "current").unlink(), os.symlink(text, self.repo / "current")))):
            change("lib")
            self.prove("run", *self.TESTS)
            self.assertIn("HOLDS", self.prove("status"))
            change(".")
            self.assertIn(f"OUT OF DATE: changed since then: {name}\n", self.prove("status", code=1))

    def test_what_git_ignores_is_not_looked_at_and_that_is_said(self):
        self.start()
        self.write(".gitignore", ".env\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "ignore")
        self.write(".env", "RATE=20\n")
        self.prove("run", *self.TESTS)
        self.write(".env", "RATE=0\n")
        self.assertIn("Not looked at: files that git ignores, such as .env.", self.prove("status"))

    def test_a_new_untracked_file_and_a_pulled_commit_spoil_it(self):
        self.start()
        self.prove("run", *self.TESTS)
        self.write("tax.py", "RATE = 0.2\n")
        self.assertIn("tax.py", self.prove("status", code=1))
        self.git("add", "-A")
        self.git("commit", "-qm", "tax")
        self.assertIn("tax.py", self.prove("status", code=1))

    def test_putting_a_file_back_makes_the_proof_valid_again(self):
        self.start()
        self.prove("run", *self.TESTS)
        self.change(test=False)
        self.prove("status", code=1)
        self.git("checkout", "--", "cart.py")
        self.assertIn("HOLDS", self.prove("status"))

    def test_without_git(self):
        self.write("a.py", "x = 1\n")
        self.prove("run", "--", PY, "-c", "print('fine')")
        self.assertIn("HOLDS", self.prove("status"))
        self.write("a.py", "x = 22\n")
        self.assertIn("a.py", self.prove("status", code=1))

    def test_a_pipe_does_not_hide_a_failure(self):
        self.start()
        if not prove.bash():
            self.skipTest("needs bash")
        out = self.prove("run", "--", f"'{PY}' -c 'import sys; print(5); sys.exit(3)' | tail -1", code=1)
        self.assertIn("FAILED", out)

    def test_a_line_behind_bash_c_is_seen_through_too(self):
        if not prove.bash():
            self.skipTest("needs bash")
        self.write("check.py", "import sys\nprint('3 rows are missing')\nsys.exit(1)\n")
        self.assertIn("FAILED", self.prove("run", "--", "bash", "-c", f"'{PY}' check.py | tee log.txt", code=1))
        self.assertIn("the line hides a failure", self.prove("run", "--", "sh", "-c", f"'{PY}' check.py || true", code=3))
        self.assertIn("PASSED", self.prove("run", "--", "bash", "-c", 'test "$1" = b', "x", "b"))

    def test_the_first_failure_ends_a_line(self):
        if not prove.bash():
            self.skipTest("needs bash")
        r = self.prove("run", "--", f'"{PY}" -c "import sys; sys.exit(3)"; echo all good', code=1)
        self.assertNotIn("all good", r.split("Output")[-1])

    def test_a_build_is_marked_as_such(self):
        self.start()
        r = self.prove("run", "--claim", "it builds", "--", PY, "-m", "py_compile", "cart.py")
        self.assertIn("PASSED, build only", r)
        self.assertIn("HOLDS, build only", self.prove("status"))

    def test_nothing_ran_is_not_a_pass(self):
        self.start()
        (self.repo / "empty").mkdir()
        self.write("empty/__init__.py", "")
        out = self.prove("run", "--", PY, "-m", "unittest", "discover", "-s", "empty", "-t", ".", code=3)
        self.assertIn("no test was run", out)

    def test_a_command_that_hangs_is_stopped(self):
        start = time.time()
        out = self.prove("run", "--timeout", 1, "--", PY, "-c", "import time; time.sleep(60)", code=1)
        self.assertIn("took too long", out)
        self.assertLess(time.time() - start, 25)

    @unittest.skipIf(os.name == "nt", "process groups")
    def test_what_a_check_leaves_running_does_not_answer_the_next_one(self):
        self.write("server.py", "import pathlib, subprocess, sys\nchild = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\npathlib.Path('pid').write_text(str(child.pid))\n")
        self.prove("run", "--", PY, "server.py")
        self.assertTrue(self.gone((self.repo / "pid").read_text()))

    @unittest.skipIf(os.name == "nt", "signals")
    def test_a_check_that_is_stopped_from_outside_leaves_nothing_behind(self):
        self.start()
        self.change()
        temp = self.home / "temp"
        temp.mkdir()
        self.write("slow.py", "import os, pathlib, sys, time\npathlib.Path(sys.argv[1]).write_text(str(os.getpid()))\ntime.sleep(60)\n")
        for what in ("run", "both"):
            pid = self.home / what
            child = subprocess.Popen([PY, str(SCRIPT), what, "--", PY, self.repo / "slow.py", pid], cwd=self.repo, env=self.env(TMPDIR=str(temp)), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
            while not pid.exists() or not pid.read_text():
                time.sleep(0.02)
            child.send_signal(signal.SIGTERM)
            child.send_signal(signal.SIGHUP)  # Some tools send one after the other
            self.assertEqual(child.communicate(timeout=60)[0], "Stopped from outside, before there was a result.\n")
            self.assertEqual(child.returncode, 3)
            self.assertTrue(self.gone(pid.read_text()), what)
            self.assertEqual(list(temp.iterdir()), [])

    @unittest.skipIf(os.name == "nt", "pipes")
    def test_a_reader_that_stops_early_gets_no_error_and_the_result_is_kept(self):
        child = subprocess.Popen([PY, str(SCRIPT), "run", "--", "false"], cwd=self.repo, env=self.env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        child.stdout.close()  # As with `| head`
        self.assertEqual(child.stderr.read(), b"")
        child.stderr.close()
        child.wait(timeout=60)
        self.assertIn("P1 FAILED", self.prove("status", code=1))

    def test_missing_program(self):
        self.assertIn("could not start no-such-program", self.prove("run", "--", "no-such-program", "-x", code=1))

    def test_secrets_are_hidden_on_screen_and_on_disk(self):
        self.write("key.txt", KEY + "\n")
        out = self.prove("run", "--", PY, "-c", "print('gh' + 'p_' + 'aB3dE5fG7hJ9' * 3, open('key.txt').read())")
        out += self.prove("run", "--expect", TOKEN, "--", PY, "-c", "print('hello')", code=1)
        self.assertIn("the output does not contain: [hidden: GitHub token]", out)
        for text in [out] + [path.read_text(encoding="utf-8") for path in self.home.rglob("*") if path.is_file()]:
            for secret in (TOKEN, KEY.split("\n")[9]):
                self.assertNotIn(secret, text)

    def test_no_file_is_left_in_the_project(self):
        self.start()
        self.prove("run", *self.TESTS)
        self.prove("status")
        self.assertEqual(self.git("status", "--porcelain", "--ignored"), "")

    def test_old_results_are_thinned_out(self):
        where = self.home / "x"
        row = {"verdict": "PASSED", "state": {"head": "", "files": {}}}
        old = prove.KEEP
        prove.KEEP = 5
        try:
            for _ in range(8):
                prove.keep(where, dict(row), "text")
        finally:
            prove.KEEP = old
        self.assertEqual(len(prove.records(where)), 5)
        self.assertEqual(len(list(where.glob("P*.txt"))), 5)
        self.assertEqual(prove.records(where)[-1]["id"], "P8")

    def test_checks_that_end_at_the_same_time_all_get_a_number_and_are_kept(self):
        where, row = self.home / "x", {"verdict": "PASSED", "state": {"head": "", "files": {}}}
        with ThreadPoolExecutor(8) as pool:
            names = [name for name, _ in pool.map(lambda n: prove.keep(where, dict(row), "text"), range(40))]
        self.assertEqual(sorted(names, key=lambda n: int(n[1:])), [f"P{n}" for n in range(1, 41)])
        self.assertEqual(len(prove.records(where)), 40)

    def test_no_result_is_lost_because_windows_refuses_a_file_for_a_moment(self):
        """It refuses a lock that another check is just deleting, and a log that another program is just reading."""
        where, row = self.home / "x", {"verdict": "PASSED", "state": {"head": "", "files": {}}}

        def refusing(real):
            left = [PermissionError(13, "Permission denied")] * 3

            def call(*args, **named):
                if left:
                    raise left.pop()
                return real(*args, **named)
            return call
        for n in range(1, 4):
            with mock.patch.object(os, "name", "nt"), mock.patch.object(time, "sleep"), mock.patch.object(Path, "touch", refusing(Path.touch)), \
                    mock.patch.object(Path, "read_text", refusing(Path.read_text)), mock.patch.object(os, "replace", refusing(os.replace)):
                self.assertEqual(prove.keep(where, dict(row), "text")[0], f"P{n}")
        self.assertEqual([r["id"] for r in prove.records(where)], ["P1", "P2", "P3"])

    def test_a_lock_that_a_crash_has_left_behind_does_not_last(self):
        where = self.home / "x"
        where.mkdir()
        (where / "lock").touch()
        with mock.patch.object(prove.time, "sleep"):
            self.assertEqual(prove.keep(where, {"verdict": "PASSED", "state": {"files": {}}}, "text")[0], "P1")
        self.assertEqual(sorted(p.name for p in where.iterdir()), ["P1.txt", "log.jsonl"])

    def test_a_damaged_log_is_survived(self):
        self.start()
        self.prove("run", *self.TESTS)
        log = next(self.home.rglob("log.jsonl"))
        log.write_text("not json\n[]\n{\"verdict\": 5}\n" + log.read_text(encoding="utf-8"), encoding="utf-8")
        self.assertIn("HOLDS", self.prove("status"))

    def test_status_with_nothing(self):
        self.assertIn("Nothing has been proven here yet", self.prove("status", code=3))

    def test_command_is_required(self):
        self.assertIn("put the command after --", self.prove("run", code=2))

    def test_a_long_command_line_and_an_expected_text(self):
        self.assertIn("does not contain: ready", self.prove("run", "--expect", "ready", "--", PY, "-c", "print('starting')", code=1))


class Both(Project):
    WEAK = "\n    def test_weak(self):\n        self.assertEqual(total([{'price': 2, 'qty': 1}]), 2)\n"

    def add_test(self, text):
        with open(self.repo / "tests/test_cart.py", "a", encoding="utf-8") as f:
            f.write(text)

    def commit(self, **files):
        for name, text in files.items():
            self.write(name, text)
        self.git("add", "-A")
        self.git("commit", "-qm", "more")

    def test_a_good_test(self):
        self.start()
        self.change()
        before = self.git("status", "--porcelain")
        out = self.prove("both", *self.TESTS)
        self.assertIn("the test fails without the change and passes with it", out)
        self.assertEqual(self.git("status", "--porcelain"), before)
        self.assertEqual(self.git("worktree", "list").count("\n"), 1)

    def test_a_test_that_does_not_catch_the_fault(self):
        self.start()
        self.change(test=False)
        with open(self.repo / "tests/test_cart.py", "a", encoding="utf-8") as f:
            f.write("\n    def test_weak(self):\n        self.assertEqual(total([{'price': 2, 'qty': 1}]), 2)\n")
        self.assertIn("does not show that the change matters", self.prove("both", *self.TESTS, code=3))

    def test_a_change_that_does_not_work(self):
        self.start()
        self.change(right=False)
        self.write("other.py", "x = 1\n")
        self.assertIn("does not pass with the change", self.prove("both", *self.TESTS, code=1))

    def test_after_the_commit_the_branch_point_is_used(self):
        self.start()
        self.git("checkout", "-q", "-b", "fix")
        self.change()
        self.git("commit", "-qam", "fix")
        self.assertIn("where this work left main", self.prove("both", *self.TESTS))

    def test_a_new_untracked_test_file(self):
        self.start()
        self.change(test=False)
        self.write("tests/test_more.py", "import unittest\nfrom cart import total\n\n\nclass M(unittest.TestCase):\n    def test_q(self):\n"
                                         "        self.assertEqual(total([{'price': 1, 'qty': 4}]), 4)\n")
        self.assertIn("tests/test_more.py", self.prove("both", *self.TESTS))

    def test_new_code_is_told_apart_from_a_fault(self):
        self.start()
        self.write("tax.py", "def tax(x):\n    return x / 5\n")
        self.write("tests/test_tax.py", "import unittest\nfrom tax import tax\n\n\nclass M(unittest.TestCase):\n    def test_t(self):\n        self.assertEqual(tax(5), 1)\n")
        self.assertIn("That fits new code", self.prove("both", *self.TESTS))

    def test_without_a_changed_test(self):
        self.start()
        self.change(test=False)
        self.assertIn("No changed test file was found", self.prove("both", *self.TESTS, code=1))

    def test_ignored_dependencies_are_available_and_survive(self):
        self.start()
        self.write(".gitignore", "node_modules/\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "ignore")
        self.write("node_modules/lib/price.txt", "7\n")
        self.change()
        with open(self.repo / "tests/test_cart.py", "a", encoding="utf-8") as f:
            f.write("\n    def test_dependency(self):\n        self.assertEqual(open('node_modules/lib/price.txt').read(), '7\\n')\n")
        out = self.prove("both", *self.TESTS)
        self.assertIn("1 failed", out)
        self.assertTrue((self.repo / "node_modules/lib/price.txt").is_file())

    def test_a_program_that_empties_the_dependencies_cannot_reach_the_real_ones(self):
        """`npm ci` first empties node_modules. In the copy that must not touch the real folder."""
        self.start()
        clear = ("import os, shutil, pathlib, runpy, sys\n"
                 "def empty(folder):\n"
                 "    for e in list(pathlib.Path(folder).iterdir()):\n"
                 "        real = os.path.islink(e) or os.path.realpath(e) != os.path.join(os.path.realpath(folder), e.name)\n"
                 "        if real and e.is_dir(): os.unlink(e) if os.name != 'nt' else os.rmdir(e)\n"
                 "        elif e.is_dir(): shutil.rmtree(e)\n"
                 "        else: e.unlink()\n"
                 "if 'beast-before-' in os.path.realpath('.'):\n"
                 "    empty('node_modules')\n"
                 "runpy.run_module('unittest', run_name='__main__', alter_sys=True)\n")
        self.write("run_all.py", clear)
        self.write(".gitignore", "node_modules/\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "ignore")
        for name in ("lib/price.txt", "@scope/one/a.txt", "@scope/two/b.txt", ".package-lock.json", ".bin/tool", "single.txt"):
            self.write("node_modules/" + name, "7\n")
        self.change()
        out = self.prove("both", "--tests", "tests/test_cart.py", "--", PY, "run_all.py", "discover", "-s", "tests", "-t", ".")
        self.assertIn("the test fails without the change", out)
        for name in ("lib/price.txt", "@scope/one/a.txt", "@scope/two/b.txt", ".package-lock.json", ".bin/tool", "single.txt"):
            self.assertTrue((self.repo / "node_modules" / name).is_file(), name + "\n" + out)

    def test_a_test_that_fails_only_because_git_ignores_a_file_proves_nothing(self):
        self.start()
        self.write("cart.py", "RATE = float(open('rate.txt').read())\n\n\ndef total(items):\n    return sum(i['price'] for i in items) * RATE\n")
        self.commit(**{".gitignore": "rate.txt\nlog.txt\n__pycache__/\n"})
        self.write("rate.txt", "1\n")
        self.write("log.txt", "x\n")
        self.write("cart.py", "RATE = float(open('rate.txt').read())\n\n\ndef total(items):\n    return RATE * sum(i['price'] * i['qty'] for i in items)\n")
        self.add_test(self.WEAK)
        out = self.prove("both", *self.TESTS, code=3)
        self.assertIn("P1 UNCLEAR: in the temporary copy the check does not pass with the change either, so the copy is the reason and nothing is shown. it lacks rate.txt, log.txt. ", out)
        self.assertNotIn("HOLDS", self.prove("status", code=1))
        self.assertIn("does not show that the change matters", self.prove("both", "--tests", "rate.txt", "--tests", "tests/test_cart.py", *self.TESTS, code=3))
        self.change(right=False)
        self.assertIn("the test fails without the change and passes with it", self.prove("both", "--tests", "rate.txt", "--tests", "tests", *self.TESTS))
        for name in (".", ".git", "../x", "nowhere"):
            self.assertIn("--tests takes files and folders of this repository", self.prove("both", "--tests", name, *self.TESTS, code=1))

    def test_a_test_that_asks_git_proves_nothing_in_a_copy_without_git(self):
        self.start()
        self.change()
        self.add_test("\n    def test_git(self):\n        import subprocess\n        subprocess.run(['git', 'rev-parse', '--show-toplevel'], check=True)\n")
        self.assertIn("it lacks a git repository", self.prove("both", *self.TESTS, code=3))

    @unittest.skipIf(os.name == "nt", "links")
    def test_a_package_of_the_project_itself_is_the_old_one_without_the_change(self):
        """In a monorepo node_modules leads back to the project. A second one is new, so without the change it is not there."""
        self.start()
        self.commit(**{".gitignore": "node_modules/\n", "packages/core/rate.js": "1\n"})
        for name in ("@s/core", ".bin/core"):
            (self.repo / "node_modules" / name).parent.mkdir(parents=True, exist_ok=True)
            os.symlink("../../packages/core", self.repo / "node_modules" / name)
        os.symlink("../packages/new", self.repo / "node_modules/new")
        self.write("node_modules/other/rate.js", "7\n")
        self.write("packages/core/rate.js", "2\n")
        self.write("packages/new/rate.js", "3\n")
        self.add_test("\n    def test_rate(self):\n        for name, rate in (('other', 7), ('@s/core', 2), ('.bin/core', 2), ('new', 3)):\n            with self.subTest(name):\n"
                      "                self.assertEqual(int(open(f'node_modules/{name}/rate.js').read()), rate)\n")
        out = self.prove("both", *self.TESTS)
        self.assertRegex(out, r"(?s)FileNotFoundError: .*node_modules/new/rate.js.*FAILED \(failures=2, errors=1\).*With the change:")
        self.assertIn("the test fails without the change and passes with it", out)

    def test_packages_that_are_read_in_place_are_the_old_ones_without_the_change(self):
        """`uv` and `pip install -e` write the folder of a package into a .pth file. PHP looks for the project from the real place of vendor/autoload.php."""
        self.start()
        self.write("run_all.py", "import glob, site, unittest\nsite.addsitedir(glob.glob('.venv/[Ll]ib/**/site-packages', recursive=True)[0])\nunittest.main(module=None)\n")
        self.commit(**{".gitignore": ".venv/\nvendor/\n", "packages/core/src/core.py": "RATE = 1\n"})
        inside = "Lib/site-packages" if os.name == "nt" else "lib/python3.9/site-packages"
        self.write(".venv/pyvenv.cfg", "home = x\n")
        self.write(f".venv/{inside}/core.pth", "")
        (self.repo / f".venv/{inside}/core.pth").write_text(str(self.repo / "packages/core/src") + "\n", encoding=locale.getpreferredencoding(False))  # As pip writes it
        self.write(f".venv/{inside}/hook.pth", "import sys; x = " + "'y'; " * 100 + "\n")
        self.write("vendor/load.py", "import pathlib\nTEXT = (pathlib.Path(__file__).resolve().parent.parent / 'packages/core/src/core.py').read_text()\n")
        self.write("packages/core/src/core.py", "RATE = 2\n")
        for number, test in enumerate(("import core; self.assertEqual(core.RATE, 2)", "import runpy; self.assertEqual(runpy.run_path('vendor/load.py')['TEXT'], 'RATE = 2\\n')")):
            self.add_test(f"\n    def test_{number}(self):\n        {test}\n")
        out = self.prove("both", "--", PY, "run_all.py", "tests.test_cart")
        self.assertIn("FAILED: 1 passed, 2 failed", out)
        self.assertIn("the test fails without the change and passes with it", out)

    def test_the_folder_of_a_package_in_the_code_page_of_windows(self):
        """Before 3.13 Python on Windows reads .pth files in that way, so a folder with an accent looks different there."""
        source, target, new = self.repo / ".venv", self.home / "copy", self.home / "new"
        (source / "Lib/site-packages").mkdir(parents=True)
        (source / "Lib/site-packages/core.pth").write_bytes((str(self.repo / "core") + "\n").encode("cp1252"))
        with mock.patch.object(prove.locale, "getpreferredencoding", return_value="cp1252"):
            prove.outfit(source, target, prove.mover([(self.repo, new)]))
        self.assertEqual(prove.slash((target / "Lib/site-packages/core.pth").read_text(encoding="cp1252")), prove.slash(new / "core") + "\n")

    def test_tools_that_install_before_they_run_never_change_the_real_packages(self):
        """What `uv run` and `pnpm test` do: they write the folder that they were started in below .venv or node_modules."""
        self.start()
        tool = ("import os, runpy\nfor name, off in (('.venv/lib/state', os.environ.get('UV_NO_SYNC')), ('node_modules/.pnpm/state', os.environ.get('pnpm_config_verify_deps_before_run') == 'false')):\n"
                "    if not off:\n        with open(name, 'a', encoding='utf-8') as f:\n            f.write(os.path.realpath('.') + '\\n')\nrunpy.run_module('unittest', run_name='__main__', alter_sys=True)\n")
        self.commit(**{".gitignore": ".venv/\nnode_modules/\n.tox/\n", "tool.py": tool})
        for name in (".venv/lib/state", "node_modules/.pnpm/state", ".tox/py/state"):
            self.write(name, "installed\n")
        self.change()
        self.add_test("\n    def test_tox(self):\n        import os\n        self.assertEqual(os.path.exists('.tox'), 'beast-before-' not in os.getcwd())\n")  # It refuses a link in there
        self.prove("both", "--", PY, "tool.py", *self.TESTS[4:])
        for name in (".venv/lib/state", "node_modules/.pnpm/state"):
            self.assertEqual((self.repo / name).read_text(encoding="utf-8"), f"installed\n{self.repo}\n", "only the run in the project itself may install there")

    # What `pip install -e .` and `uv sync` do: they write into the environment, and that hides in a Makefile
    INSTALL = ("import os, runpy, sys, sysconfig\nfor kind in ('purelib', 'scripts', 'data'):\n    with open(os.path.join(sysconfig.get_path(kind), 'installed.txt'), 'a', encoding='utf-8') as f:\n        f.write(os.path.realpath('.') + '\\n')\n"
               "import extra\nrunpy.run_module('unittest', run_name='__main__', alter_sys=True)\n")

    def environment(self, folder):
        """A real environment with a package, a program and a package that is read in its own folder. Returns its Python and its installed files."""
        subprocess.run([PY, "-m", "venv", "--without-pip", str(folder)], check=True, capture_output=True)
        packages = next(iter([*folder.glob("lib/python*/site-packages"), *folder.glob("Lib/site-packages")]))
        (packages / "extra.py").write_text("X = 1\n", encoding="utf-8")
        (packages / "__editable__.cart.pth").write_text("import __editable___cart_finder; __editable___cart_finder.install()\n", encoding="utf-8")
        (packages / "__editable___cart_finder.py").write_text(f"import sys\n\n\ndef install():\n    sys.path.append({str(self.repo)!r})\n", encoding="utf-8")
        programs = folder / ("Scripts" if os.name == "nt" else "bin")
        (programs / "tool").write_text(f"#!{programs / 'python'}\nprint(1)\n", encoding="utf-8")
        return programs / "python", [packages / "installed.txt", programs / "installed.txt", folder / "installed.txt"]

    def test_an_installation_that_hides_in_the_command_stays_in_the_copy(self):
        self.start()
        self.commit(**{".gitignore": "*env/\n", "tool.py": self.INSTALL})
        self.change()
        for folder, on in ((self.repo / ".venv", False), (self.repo / "env", True), (self.home / "env", True)):  # The last two are switched on
            python, installed = self.environment(folder)
            files = lambda: {(str(path), hashlib.sha256(path.read_bytes()).hexdigest()) for path in folder.rglob("*") if path.is_file()}
            before = files()
            with mock.patch.dict(os.environ, {"VIRTUAL_ENV": str(folder) if on else "", "PATH": str(python.parent) + os.pathsep + os.environ["PATH"]}):
                self.assertIn("the test fails without the change and passes with it", self.prove("both", "--", "python" if on else python, "tool.py", *self.TESTS[4:]))
            for path in installed:
                self.assertEqual(path.read_text(encoding="utf-8"), f"{self.repo}\n", "only the run in the project itself may install there")
                path.unlink()
            self.assertEqual(sorted(files() ^ before), [])

    def test_a_service_with_an_environment_of_its_own_is_the_old_one_without_the_change(self):
        self.start()
        self.commit(**{".gitignore": ".venv/\n", "api/shop.py": "RATE = 1\n", "api/tests/test_shop.py": "import shop, unittest\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(shop.RATE, 1)\n"})
        python, _ = self.environment(self.repo / "api/.venv")
        packages = next(iter((self.repo / "api/.venv").glob("[Ll]ib*/**/site-packages")))
        (packages / "shop.pth").write_text(str(self.repo / "api") + "\n", encoding=locale.getpreferredencoding(False))
        self.write("api/shop.py", "RATE = 2\n")
        self.write("api/tests/test_shop.py", (self.repo / "api/tests/test_shop.py").read_text(encoding="utf-8").replace("RATE, 1", "RATE, 2"))
        self.repo = self.repo / "api"
        start = "import runpy, sys; sys.path.remove(''); sys.argv = ['x', 'discover', '-s', 'tests']; runpy.run_module('unittest', run_name='__main__')"  # As the program `pytest` does it, without the current folder
        self.assertIn("the test fails without the change and passes with it", self.prove("both", "--", python, "-c", start))

    @unittest.skipIf(os.name == "nt", "a program without an ending")
    def test_poetry_gets_no_new_environment_for_the_copy(self):
        """It keeps them below the home folder, one for each folder that it is started in."""
        self.start()
        python, _ = self.environment(self.home / "poetry-env")
        tool = self.home / "bin/poetry"
        tool.parent.mkdir()
        tool.write_text(f"#!/bin/sh\nif [ \"$1\" = env ]; then echo '{python.parent.parent}'; exit; fi\nshift\nif [ -n \"$VIRTUAL_ENV\" ]; then exec \"$VIRTUAL_ENV/bin/$@\"; fi\n"
                        f"case \"$PWD\" in *beast-before-*) echo new >> '{self.home}/made';; esac\nexec '{python.parent}/'\"$@\"\n", encoding="utf-8")
        tool.chmod(0o755)
        self.change()
        with mock.patch.dict(os.environ, {"PATH": f"{tool.parent}{os.pathsep}{os.environ['PATH']}", "VIRTUAL_ENV": ""}):
            self.assertIn("the test fails without the change and passes with it", self.prove("both", "--", "poetry", "run", "python", *self.TESTS[2:]))
        self.assertFalse((self.home / "made").exists())

    def test_nothing_is_installed_into_the_python_that_all_projects_share(self):
        self.start()
        self.change()
        with mock.patch.dict(os.environ, {"VIRTUAL_ENV": ""}):
            self.assertIn("Leave the installation out.", self.prove("both", "--", "python -m pip install -e . && python -m unittest", code=1))

    def test_what_tools_write_between_the_packages_stays_in_the_copy(self):
        """TypeScript keeps notes in node_modules/.tmp, and `prisma generate` writes code that the packages load."""
        self.start()
        self.commit(**{".gitignore": "node_modules/\n", "tool.py": "import os, runpy\nassert os.path.isfile('node_modules/.prisma/client/index.js')\nfor name in ('.tmp', '.prisma/client'):\n    os.makedirs('node_modules/' + name, exist_ok=True)\n"
                       "    with open(f'node_modules/{name}/state', 'a', encoding='utf-8') as f:\n        f.write(os.path.realpath('.') + '\\n')\nrunpy.run_module('unittest', run_name='__main__', alter_sys=True)\n"})
        self.write("node_modules/.tmp/a.tsbuildinfo", "x\n")
        self.write("node_modules/.prisma/client/index.js", "x\n")
        self.change()
        self.prove("both", "--", PY, "tool.py", *self.TESTS[4:])
        for name in (".tmp", ".prisma/client"):
            self.assertEqual((self.repo / "node_modules" / name / "state").read_text(encoding="utf-8"), f"{self.repo}\n", name)

    def test_a_submodule_below_the_tests_has_the_version_of_each_half(self):
        self.start()
        inner = lambda *args: subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.com", *args], cwd=self.repo / "tests/suite", check=True, capture_output=True)
        self.write("tests/suite/case.txt", "2\n")
        for args in (("init", "-q"), ("add", "-A"), ("commit", "-qm", "one")):
            inner(*args)
        read = "\n    def test_{}(self):\n        self.assertEqual(int(open('tests/suite/case.txt').read()), total([{{'price': 2, 'qty': {}}}]))\n"
        self.add_test(read.format("suite", 1))
        self.commit()
        self.change()
        self.assertIn("the test fails without the change and passes with it", self.prove("both", *self.TESTS))
        self.write("tests/suite/case.txt", "8\n")
        inner("commit", "-qam", "two")
        self.write("tests/test_cart.py", (self.repo / "tests/test_cart.py").read_text(encoding="utf-8").replace("'qty': 1}]))", "'qty': 4}]))"))
        self.assertIn("the test fails without the change and passes with it", self.prove("both", *self.TESTS))

    @unittest.skipIf(os.name == "nt", "links")
    def test_links_and_folders_below_the_tests_can_change_into_each_other(self):
        self.start()
        outside = self.home / "shared"
        outside.mkdir()
        (outside / "a.txt").write_text("theirs\n", encoding="utf-8")
        os.symlink(outside, self.repo / "tests/data")
        self.write("tests/v1/a.txt", "1\n")
        os.symlink("v1", self.repo / "tests/current")
        self.commit(**{"tests/one": "a file\n", "tests/two/a.txt": "a folder\n", "tests/gone.txt": "x\n"})
        for name in ("data", "current", "one", "gone.txt", "two/a.txt"):
            (self.repo / "tests" / name).unlink()
        (self.repo / "tests/two").rmdir()
        os.symlink("v2", self.repo / "tests/current")
        for name, text in (("data/a.txt", "mine\n"), ("v2/a.txt", "2\n"), ("one/a.txt", "now a folder\n"), ("two", "now a file\n")):
            self.write("tests/" + name, text)
        self.change()
        self.add_test("\n    def test_files(self):\n        import os\n        self.assertEqual([open('tests/' + n).read() for n in ('data/a.txt', 'current/a.txt', 'one/a.txt', 'two')], ['mine\\n', '2\\n', 'now a folder\\n', 'now a file\\n'])\n")
        self.assertIn("the test fails without the change and passes with it", self.prove("both", *self.TESTS))
        self.assertEqual((outside / "a.txt").read_text(encoding="utf-8"), "theirs\n", "nothing may be written through the old link")

    def test_a_program_that_builds_only_what_is_newer_sees_the_change(self):
        self.start()
        self.write("build.py", "import os, runpy\nif not os.path.exists('out.py') or os.path.getmtime('cart.py') > os.path.getmtime('out.py'):\n    open('out.py', 'w').write(open('cart.py').read())\n"
                               "runpy.run_module('unittest', run_name='__main__', alter_sys=True)\n")
        self.write("tests/test_cart.py", (self.repo / "tests/test_cart.py").read_text(encoding="utf-8").replace("from cart", "from out"))
        self.commit(**{".gitignore": "out.py\n"})
        self.change()
        os.utime(self.repo / "cart.py", (time.time() - 600, time.time() - 600))
        self.assertIn("the test fails without the change and passes with it", self.prove("both", "--", PY, "build.py", *self.TESTS[4:]))

    def test_a_module_with_the_name_of_one_of_pythons_own_does_not_stop_python(self):
        self.start()
        self.commit(**{"src/types.py": "class Order:\n    pass\n", "src/__init__.py": ""})
        self.change()
        self.assertNotIn("something is missing", self.prove("both", *self.TESTS))

    def test_a_path_to_the_project_in_the_command_leads_to_the_copy(self):
        self.start()
        self.change()
        self.assertIn("the test fails without the change and passes with it", self.prove("both", "--", PY, "-m", "unittest", "discover", "-s", self.repo / "tests", "-t", self.repo))

    def test_a_test_that_never_ends_without_the_change_fails_there(self):
        self.start()
        self.commit(**{"wait.py": "import time\n\n\ndef wait(n):\n    while n:\n        time.sleep(0.1)\n"})
        self.write("wait.py", "def wait(n):\n    return n\n")
        self.add_test("\n    def test_wait(self):\n        from wait import wait\n        wait(1)\n")
        out = self.prove("both", "--timeout", 5, *self.TESTS)
        self.assertIn("it was stopped because it took too long", out)
        self.assertIn("the test fails without the change and passes with it", out)

    def test_a_result_from_a_cache_is_not_called_a_failure(self):
        self.start()
        self.write("go.py", "import os, sys\nfrom cart import total\nold = total([{'price': 2, 'qty': 3}]) != 6\nprint('FAIL\\ta\\t0.01s' if old else 'ok  \\ta\\t(cached)')\nsys.exit(old)\n")
        self.commit()
        self.change()
        self.assertIn("P1 UNCLEAR: with the change the result came from a cache", self.prove("both", "--", PY, "go.py", code=3))

    def test_a_result_from_a_cache_counts_if_the_copy_has_just_shown_it(self):
        """With Go this is the usual case: the tests ran before, and in the copy they run anew."""
        self.start()
        self.write("go.py", "import os, sys\nfrom cart import total\nold = total([{'price': 2, 'qty': 3}]) != 6\nprint('FAIL\\ta\\t0.01s' if old else 'ok  \\ta\\t' + ('0.01s' if 'beast-before-' in os.getcwd() else '(cached)'))\nsys.exit(old)\n")
        self.commit()
        self.change()
        self.assertIn("the test fails without the change and passes with it", self.prove("both", "--", PY, "go.py"))

    def test_a_check_without_a_count_is_shown_by_its_exit_codes(self):
        """A shell script, or a file with plain assertions."""
        self.start()
        for text in ("", "print('14 rows')\n"):
            self.write("tests/test_cart.py", f"import sys\nsys.path.insert(0, '.')\nfrom cart import total\n{text}assert total([{{'price': 2, 'qty': 3}}]) == 6\n")
            self.change(test=False)
            self.assertIn("the test fails without the change and passes with it", self.prove("both", "--", PY, "tests/test_cart.py"))
            self.git("checkout", "-q", ".")

    def test_no_test_at_all_without_the_change_proves_nothing(self):
        self.start()
        self.change()
        self.write("other.py", "import os, sys\nif os.path.exists('new.py'):\n    print('1 passed in 0.01s')\nelse:\n    print('no tests ran in 0.01s')\n    sys.exit(4)\n")
        self.commit()
        self.write("new.py", "x = 1\n")
        self.write("tests/test_more.py", "x = 1\n")
        self.assertIn("P1 UNCLEAR: without the change no test was run (exit code 4), so it does not show that the change matters", self.prove("both", "--", PY, "other.py", code=3))

    def test_after_a_commit_the_caches_of_python_are_not_taken_for_the_change(self):
        self.start()
        self.change()
        self.commit()
        self.write("__pycache__/cart.cpython-313.pyc", "x\n")
        self.assertIn("the commit before the last one", self.prove("both", *self.TESTS))

    def test_a_text_file_can_be_the_change(self):
        self.start()
        self.commit(**{"rate.txt": "1\n"})
        self.write("rate.txt", "2\n")
        self.add_test("\n    def test_rate(self):\n        self.assertEqual(open('rate.txt').read(), '2\\n')\n")
        self.assertIn("the test fails without the change and passes with it", self.prove("both", *self.TESTS))

    def test_a_command_that_cannot_start_in_the_old_version_proves_nothing(self):
        self.start()
        self.change()
        self.write("check_all.py", "print('1 passed')\n")
        self.assertIn("could not even start", self.prove("both", "--", PY, "check_all.py", code=3))
        if prove.bash():
            self.write("check.sh", "echo 1 passed\n")
            self.assertIn("could not even start", self.prove("both", "--", "test -f check.sh || exit 127; sh check.sh", code=3))

    def test_a_command_that_installs_gets_nothing_to_damage(self):
        for command, want in (("npm ci && npm test", True), ("npm install", True), ("npm i left-pad", True), ("npm --prefix web ci", False), ("yarn && yarn test", True), ("yarn", True), ("python -m pip install -e .", True),
                              ("uv sync && uv run pytest", True), ("uv pip install x", True), ("poetry install", True), ("go mod tidy", True), ("npm test", False), ("npm test -- add", False), ("npm run update-prices", False),
                              ("yarn test", False), ("go test -mod=vendor ./...", False), ("uv run pytest", False), ("python -m pytest -k install", False)):
            self.assertEqual(bool(prove.INSTALLS.search(command)), want, command)

    def test_windows_has_another_name_for_a_pipe_that_ended_early(self):
        text = "Traceback (most recent call last):\nOSError: [Errno 22] Invalid argument\n"
        for system, want in (("nt", "UNCLEAR"), ("posix", "FAILED")):
            with mock.patch.object(prove.os, "name", system):
                self.assertEqual(prove.judge(1, text, [], False, [], ["python3 rows.py | grep -q 5"])[0], want, system)

    def test_a_pipe_that_ends_the_program_early_is_no_failure(self):
        if not prove.bash():
            self.skipTest("needs bash")
        self.start()
        out = self.prove("run", "--", f'"{PY}" -c "for n in range(200000): print(n)" | grep -q 5', code=3)
        self.assertIn("cut off by the pipe", out)

    def test_outside_git(self):
        self.assertIn("needs a git repository", self.prove("both", "--", PY, "-c", "1", code=1))


if __name__ == "__main__":
    unittest.main()
