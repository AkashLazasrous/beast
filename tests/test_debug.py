"""beast-debug: how often a fault shows, which commit brought it and where it sits. What did not run is never a result."""
import contextlib
import hashlib
import importlib.util
import io
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.update(GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="maintenance.auto", GIT_CONFIG_VALUE_0="false",  # Or a new Git still tidies up while a test deletes its folder
                  GIT_CONFIG_KEY_1="commit.gpgsign", GIT_CONFIG_VALUE_1="false")  # Or every commit asks a user who signs for a password
ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "beast-debug"
SCRIPT = SKILL / "scripts" / "debug.py"
sys.path.insert(0, str(SCRIPT.parent))
spec = importlib.util.spec_from_file_location("debug", SCRIPT)
debug = importlib.util.module_from_spec(spec)
spec.loader.exec_module(debug)
sys.path.pop(0)
PY = sys.executable
TOKEN = "gh" + "p_" + "aB3dE5fG7hJ9" * 3
KEY = "-----BEGIN RSA PRIVATE" + " KEY-----\n" + "\n".join(f"{n:02}" + "MIIEowIBAAKCAQEAt7pQ" * 3 for n in range(24)) + "\n-----END RSA PRIVATE" + " KEY-----"


class Project(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name).resolve()
        self.home, self.repo = self.temp / "home dir", self.temp / "my repo é"
        self.home.mkdir()
        self.repo.mkdir()

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n") if sys.version_info >= (3, 10) else path.write_bytes(text.encode("utf-8"))

    def git(self, *args, data=None, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, check=True, capture_output=True, input=data).stdout.decode("utf-8")

    def history(self, *commits):
        """Writes commits in one go: (first line of the message, {file: text}). A name as third part becomes a tag."""
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "T")
        self.git("config", "user.email", "t@example.com")
        out = []
        for n, (message, files, *tag) in enumerate(commits):
            who, text = f"T <t@example.com> {1_780_000_000 + n * 86_400} +0000", message.encode("utf-8")
            out.append(f"commit refs/heads/main\nauthor {who}\ncommitter {who}\ndata {len(text)}\n".encode() + text + b"\n")
            for name, body in files.items():
                body = body.encode("utf-8")
                out.append(f"M 100644 inline {name}\ndata {len(body)}\n".encode("utf-8") + body + b"\n")
            if tag:
                out.append(f"reset refs/tags/{tag[0]}\nfrom refs/heads/main\n\n".encode())
        self.git("fast-import", "--quiet", data=b"".join(out))
        self.git("checkout", "-q", "-f", "main")

    def program(self, *args, code=0, cwd=None, script=SCRIPT):
        """The script as a program of its own."""
        env = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home), "PYTHONDONTWRITEBYTECODE": "1"}
        r = subprocess.run([PY, str(script), *map(str, args)], cwd=cwd or self.repo, env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertNotIn("Traceback (most recent call last)", r.stderr)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def debug(self, *args, code=0, data="", cwd=None):
        """The same without starting Python again, which would take most of the time. A search that comes to its copy needs a program of its own."""
        if args[0] == "search" and code != "refused":
            return self.program(*args, code=code, cwd=cwd)
        code = 1 if code == "refused" else code
        out, back, stdin = io.StringIO(), os.getcwd(), SimpleNamespace(isatty=lambda: False, buffer=io.BytesIO(data.encode("utf-8")))
        os.chdir(cwd or self.repo)
        try:
            with mock.patch.object(debug, "HOME", self.home / ".beast" / "debug"), mock.patch.object(sys, "argv", ["debug.py", *map(str, args)]), mock.patch.object(sys, "stdin", stdin), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                got = debug.main()
        except SystemExit as e:
            got = e.code if isinstance(e.code, int) else print(e.code, file=out) or 1
        finally:
            os.chdir(back)
        self.assertEqual(got, code, out.getvalue())
        return out.getvalue()

    def saved(self):
        return [p for p in self.home.rglob("*") if p.is_file()]


# ---------- repeat ----------

# Fails in every third run. The message changes from run to run in everything that is not the message
FLAKY = """import pathlib, random, sys
count = pathlib.Path(sys.argv[1])
n = len(count.read_text()) + 1 if count.exists() else 1
count.write_text("x" * n)
if n % 3 == 0:
    names = ["Ada", "Ben", "Cleo", "Dina"]
    random.shuffle(names)
    raise AssertionError(f"order {n * 1000} not found in {names} at 0x{n * 7919:x} after 12:0{n % 10}:01")
print("ok", n)
"""


class Repeat(Project):
    def flaky(self):
        self.write("flaky.py", FLAKY)
        return ["--", PY, "flaky.py", self.temp / "count.txt"]

    def test_a_fault_that_shows_only_sometimes_is_counted_grouped_and_kept(self):
        command = self.flaky()
        out = self.debug("repeat", 9, *command, code=1)
        self.assertIn("FAILS SOMETIMES: 3 of 9 runs (33%)", out)
        self.assertRegex(out, r"\n  3x AssertionError: order 3000 not found in .*\[runs 3, 6, 9\]")
        self.assertIn("After the repair it takes 8 good runs in a row", out)
        self.assertRegex(out, r"Time for one run: good [\d.]+(?: to [\d.]+)? s, failing [\d.]+")
        self.assertIn("Run 3, the first that failed:", out)
        kept = Path(re.search(r"All of it: (.+)", out).group(1))
        self.assertIn("order 3000 not found", kept.read_text(encoding="utf-8"))
        self.assertTrue(str(kept).startswith(str(self.home)))

    def test_good_runs_after_a_repair_are_measured_against_the_rate_before_it(self):
        command = self.flaky()
        self.debug("repeat", 3, *command, code=1)
        self.write("flaky.py", "print('ok')\n")
        self.assertRegex(self.debug("repeat", 4, *command), r"GOOD: 4 of 4 runs\. Earlier \([^)]+\) this command failed in 1 of 3 runs\. At that rate, 4 good in a row still happen by luck 20% of the time\. "
                                                              r"For 95% certainty it takes 8 good runs in a row, 4 more\.")
        self.assertIn("by luck 4% of the time. That is enough for 95% certainty.", self.debug("repeat", 8, *command))

    def test_one_good_run_says_something_if_it_failed_every_time_before(self):
        self.write("a.py", "raise SystemExit(1)\n")
        self.debug("repeat", 2, "--", PY, "a.py", code=1)
        self.write("a.py", "print('ok')\n")
        self.assertRegex(self.debug("repeat", 1, "--", PY, "a.py"), r"GOOD: 1 of 1 runs\. Earlier \([^)]+\) this command failed in 2 of 2 runs, so something has changed\.")

    def test_what_good_runs_are_worth(self):
        self.assertEqual(debug.worth(12, None), "A fault that shows in 1 of 8 runs would still be missed 20% of the time. For 95% certainty it takes 23 good runs in a row, 11 more.")
        self.assertIn("1 of 2 runs would still be missed 50% of the time", debug.worth(1, None))
        for good in (1, 7, 30, 1000, 100_000):
            self.assertIn("For 95% certainty", debug.worth(good, None))
        self.assertEqual(debug.needed(1 / 8), 23)

    def test_until_fail_stops_at_the_first_failure(self):
        out = self.debug("repeat", 50, "--until-fail", *self.flaky(), code=1)
        self.assertIn("FAILS SOMETIMES: 1 of 3 runs", out)
        self.assertIn("One failure says little about how often", out)

    def test_every_time_is_told_apart_from_sometimes(self):
        out = self.debug("repeat", 3, "--", PY, "-c", "import nothing_like_this", code=1)
        self.assertIn("FAILS EVERY TIME: 3 of 3 runs.", out)
        self.assertRegex(out, r"  3x ModuleNotFoundError: No module named 'nothing_like_this'\n")

    def test_different_messages_stay_apart(self):
        self.write("two.py", FLAKY.replace("raise AssertionError", "raise (KeyError if n % 2 else ValueError)"))
        out = self.debug("repeat", 9, "--", PY, "two.py", self.temp / "count.txt", code=1)
        self.assertIn("  2x KeyError:", out)
        self.assertIn("  1x ValueError:", out)

    def test_nothing_ran_is_its_own_result_and_never_a_pass(self):
        self.write("tests/__init__.py", "")
        self.write("tests/test_a.py", "import unittest\n\n\nclass T(unittest.TestCase):\n    @unittest.skip('later')\n    def test_a(self):\n        pass\n")
        for command, reason in ((["no-such-program", "-x"], "could not start no-such-program"),
                                ([PY, "-m", "unittest", "tests.test_a"], "no test was run, 1 were skipped"),
                                ([PY, "-m", "unittest", "-k", "nothing_like_this"], "no test was run")):
            with self.subTest(command[-1]):
                out = self.debug("repeat", 5, "--", *command, code=3)
                self.assertIn("NO RESULT. Run 1 is neither good nor bad: ", out)
                self.assertIn(reason, out)
                self.assertNotIn("GOOD", out)

    def test_a_probe_that_crashed_is_not_a_sign_that_all_is_well(self):
        weigh = lambda line, code, text: debug.weigh([line], code, text, False, 60)[0]
        crash = "Traceback (most recent call last):\n  File \"p.py\", line 1, in <module>\nModuleNotFoundError: No module named 'shop'\n"
        self.assertEqual(weigh("python3 p.py || true", 0, crash), "none")
        self.assertEqual(weigh("python3 p.py", 0, "bash: line 1: jq: command not found\n"), "none")
        for hidden in ("python3 p.py 2>/dev/null || true", "python3 p.py || echo no", "a\nb || :"):
            self.assertEqual(weigh(hidden, 0, ""), "none", hidden)
        for honest in ("python3 p.py", "python3 p.py 2>/dev/null || exit 125", "echo a | grep a"):
            self.assertEqual(weigh(honest, 0, "fine\n"), "good", honest)

    @unittest.skipUnless(shutil.which("bash") and os.name != "nt", "needs bash")
    def test_what_stands_behind_a_failure_in_a_line_does_not_cover_it(self):
        for rest in ("2>/dev/null; echo done", "2>/dev/null; echo \"exit $?\"", "| tail -1"):
            self.assertIn("FAILS: 1 of 1 run", self.debug("repeat", 1, "--", f"'{PY}' -c 'import nothing_like_this' {rest}", code=1), rest)

    @unittest.skipUnless(shutil.which("bash") and os.name != "nt", "needs bash")
    def test_a_line_behind_bash_c_is_seen_through_too(self):
        for shell in ("bash", "sh"):
            self.assertIn("FAILS: 1 of 1 run", self.debug("repeat", 1, "--", shell, "-c", f"'{PY}' -c 'import nothing_like_this' | tail -1", code=1), shell)
        self.assertIn("the line hides a failure", self.debug("repeat", 1, "--", "bash", "-c", f"'{PY}' -c 'import nothing_like_this' || true", code=3))

    def test_a_failure_that_the_test_expects_is_no_fault(self):
        self.write("test_a.py", "import unittest\n\n\nclass T(unittest.TestCase):\n    @unittest.expectedFailure\n    def test_known(self):\n        self.fail()\n")
        self.assertIn("GOOD: 2 of 2 runs", self.debug("repeat", 2, "--", PY, "-m", "unittest", "test_a"))

    @unittest.skipUnless(shutil.which("bash") and os.name != "nt", "needs bash")
    def test_a_reader_that_closes_the_pipe_early_does_not_make_a_failure(self):
        self.write("many.py", "for n in range(20_000):\n    print('row', n)\n")
        self.assertIn("GOOD: 2 of 2 runs", self.debug("repeat", 2, "--", f"'{PY}' many.py | grep -q 'row 7'"))
        self.assertIn("FAILS: 1 of 1 run", self.debug("repeat", 1, "--", f"'{PY}' many.py | grep -q 'row x'", code=1))
        self.assertIn("1x ModuleNotFoundError", self.debug("repeat", 1, "--", f"'{PY}' -c 'import nothing_like_this' | grep -q x", code=1))

    def test_a_result_from_a_cache_does_not_count_as_another_run(self):
        self.write("cached.py", "import pathlib, sys\np = pathlib.Path(sys.argv[1])\nprint('ok  \\texample.com/a\\t' + ('(cached)' if p.exists() else '0.01s'))\np.write_text('x')\n")
        out = self.debug("repeat", 5, "--", PY, "cached.py", self.temp / "seen", code=3)
        self.assertIn("GOOD: 1 of 1 runs", out)
        self.assertIn("Run 2 is neither good nor bad: the result came from a cache", out)

    def test_a_command_that_hangs_is_stopped_and_counted(self):
        start = time.time()
        out = self.debug("repeat", 2, "--timeout", 3, "--", PY, "-c", "import time; print('waiting', flush=True); time.sleep(60)", code=1)
        self.assertIn("2x it did not end within the time limit", out)
        self.assertIn("  | waiting", out)
        self.assertLess(time.time() - start, 20)

    @unittest.skipIf(os.name == "nt", "process groups")
    def test_what_a_run_leaves_running_does_not_disturb_the_next_one(self):
        self.write("server.py", "import pathlib, subprocess, sys\nchild = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\npathlib.Path(sys.argv[1]).write_text(str(child.pid))\n")
        self.debug("repeat", 1, "--", PY, "server.py", self.temp / "pid")
        self.gone((self.temp / "pid").read_text())

    def gone(self, pid):
        for _ in range(100):
            state = subprocess.run(["ps", "-o", "stat=", "-p", pid], capture_output=True, text=True).stdout.strip()
            if not state or state.startswith("Z"):
                return
            time.sleep(0.1)
        self.fail("still running: " + state)

    @unittest.skipIf(os.name == "nt", "signals")
    def test_a_run_that_is_stopped_from_outside_still_tells_what_it_knows(self):
        self.write("slow.py", "import os, pathlib, sys, time\np = pathlib.Path(sys.argv[1])\nif p.exists():\n    pathlib.Path(sys.argv[1] + '2').write_text(str(os.getpid()))\n    time.sleep(60)\np.write_text('x')\n")
        env = {**os.environ, "HOME": str(self.home), "PYTHONDONTWRITEBYTECODE": "1"}
        child = subprocess.Popen([PY, str(SCRIPT), "repeat", "9", "--", PY, "slow.py", str(self.temp / "seen")], cwd=self.repo, env=env, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        while not (self.temp / "seen2").exists() or not (self.temp / "seen2").read_text():
            time.sleep(0.02)
        child.send_signal(signal.SIGTERM)
        child.send_signal(signal.SIGHUP)  # Some tools send one after the other
        out = child.communicate(timeout=60)[0]
        self.assertEqual(child.returncode, 3, out)
        self.gone((self.temp / "seen2").read_text())
        self.assertIn("GOOD: 1 of 1 runs", out)
        self.assertIn("Stopped from outside during run 2 of 9", out)

    @unittest.skipIf(os.name == "nt", "pipes")
    def test_a_reader_that_stops_early_gets_no_error_and_the_result_is_kept(self):
        env = {**os.environ, "HOME": str(self.home), "PYTHONDONTWRITEBYTECODE": "1"}
        child = subprocess.Popen([PY, str(SCRIPT), "repeat", "1", "--", "false"], cwd=self.repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        child.stdout.close()  # As with `| head`
        self.assertEqual(child.stderr.read(), b"")
        child.stderr.close()
        child.wait(timeout=60)
        self.assertIn("failed in 1 of 1 runs", self.debug("guess", "list"))

    def test_without_the_skill_beside_it_the_exit_code_decides_and_that_is_said(self):
        alone = self.temp / "alone" / "scripts"
        shutil.copytree(SCRIPT.parent, alone, ignore=shutil.ignore_patterns("__pycache__"))
        out = self.program("repeat", 2, "--", PY, "-c", "print('Ran 0 tests in 0.0s')", script=alone / "debug.py")
        self.assertIn("GOOD: 2 of 2 runs", out)
        self.assertIn("only the exit code counted", out)

    def test_secrets_are_hidden_on_screen_and_on_disk(self):
        out = self.program("repeat", 1, "--", PY, "-c", "import sys; sys.exit('login failed with gh' + 'p_' + 'aB3dE5fG7hJ9' * 3)", code=1)
        self.assertIn("login failed with [hidden: GitHub token]", out)
        self.assertTrue(self.saved())
        for text in [out] + [p.read_text(encoding="utf-8") for p in self.saved()]:
            self.assertNotIn(TOKEN, text)

    def test_nothing_is_written_into_the_project(self):
        self.history(("one", {"a.py": "print('ok')\n"}))
        self.debug("repeat", 2, "--", PY, "a.py")
        self.assertEqual(self.git("status", "--porcelain", "--ignored"), "")

    def test_wrong_use(self):
        self.assertIn("put the command after --", self.debug("repeat", 5, code=2))
        self.assertIn("must be above 0", self.debug("repeat", 0, "--", PY, code=2))


class Messages(unittest.TestCase):
    """What the output of test programs is boiled down to."""
    OUTPUTS = {
        "unittest": ("F.\n======\nFAIL: test_sum (tests.test_a.T.test_sum)\n------\nTraceback (most recent call last):\n  File \"/x/test_a.py\", line 5, in test_sum\n    self.assertEqual(1, 2)\n"
                     "AssertionError: 1 != 2\n\n------\nRan 2 tests in 0.001s\n\nFAILED (failures=1)\n", [("test_sum", "AssertionError: 1 != 2")]),
        "pytest": ("E       AssertionError: assert 1 == 2\n==== short test summary info ====\nFAILED tests/test_a.py::test_x - AssertionError: assert 1 == 2\nERROR tests/test_b.py\n",
                   [("tests/test_a.py::test_x", "AssertionError: assert 1 == 2"), ("tests/test_b.py", "")]),
        "node, tap": ("TAP version 13\n# Subtest: counts days\nnot ok 1 - counts days\n  ---\n  duration_ms: 1.2\n  type: 'test'\n  location: '/x/a.test.js:7:1'\n  failureType: 'testCodeFailure'\n"
                      "  error: |-\n    Expected values to be strictly equal:\n  code: 'ERR_ASSERTION'\n  ...\n1..1\n", [("counts days", "Expected values to be strictly equal:")]),
        "node, spec": ("\u2716 counts days (1.3ms)\n\u2139 tests 1\n\u2139 fail 1\n\n\u2716 failing tests:\n\ntest at a.test.js:7:1\n\u2716 counts days (1.3ms)\n  AssertionError [ERR_ASSERTION]: 2 == 3\n",
                       [("counts days", "AssertionError [ERR_ASSERTION]: 2 == 3")]),
        "jest": ("  \u25cf Cart \u203a adds up\n\n    expect(received).toBe(expected) // Object.is equality\n\n    Expected: 5\n    Received: 4\n\nTests:       1 failed, 1 total\n",
                 [("Cart \u203a adds up", "expect(received).toBe(expected) // Object.is equality")]),
        "go": ("--- FAIL: TestName (0.00s)\n    a_test.go:7: got 1, want 2\n--- FAIL: TestSum (0.00s)\npanic: runtime error: index out of range [5] with length 2\n\ngoroutine 7 [running]:\n",
               [("TestName", "a_test.go:7: got 1, want 2"), ("TestSum", "panic: runtime error: index out of range [5] with length 2")]),
        "dotnet": ("  Failed Shop.Tests.OrderTests.Total [12 ms]\n  Error Message:\n   Assert.Equal() Failure: Values differ\nExpected: 5\nActual:   4\n  Stack Trace:\n     at Shop.Tests.OrderTests.Total() in /x/OrderTests.cs:line 9\n",
                   [("Shop.Tests.OrderTests.Total", "Assert.Equal() Failure: Values differ")]),
        "gradle": ("OrderTest > total() FAILED\n    org.opentest4j.AssertionFailedError: expected: <5> but was: <4>\n        at OrderTest.java:12\n", [("OrderTest > total()", "org.opentest4j.AssertionFailedError: expected: <5> but was: <4>")]),
        "cargo": ("test tests::adds ... FAILED\n\nfailures:\n\n---- tests::adds stdout ----\n\nthread 'tests::adds' (299) panicked at src/lib.rs:5:17:\nassertion `left == right` failed\n  left: 4\n\nerror: test failed, to rerun pass `--lib`\n",
                  [("tests::adds", "assertion `left == right` failed")]),
        "a python script": ("reading\nTraceback (most recent call last):\n  File \"/x/a.py\", line 3, in <module>\n    main()\nshop.errors.PriceMissing: K-10\n", [("", "shop.errors.PriceMissing: K-10")]),
        "a node script": ("/x/a.js:1\nconst x = require('./nope');\n          ^\n\nError: Cannot find module './nope'\nRequire stack:\n- /x/a.js\n    at Module.require (node:internal/x:15:12) {\n  code: 'MODULE_NOT_FOUND'\n}\n\nNode.js v22\n",
                          [("", "Error: Cannot find module './nope'")]),
        "java": ("Exception in thread \"main\" java.lang.IllegalStateException: no total\n\tat shop.Main.main(Main.java:3)\nCaused by: java.lang.NumberFormatException: For input string: \"x1\"\n\t... 1 more\n",
                 [("", "Caused by: java.lang.NumberFormatException: For input string: \"x1\"")]),
        "typescript": ("src/a.ts(1,7): error TS2322: Type 'string' is not assignable to type 'number'.\n", [("", "src/a.ts(1,7): error TS2322: Type 'string' is not assignable to type 'number'.")]),
        "a probe that only speaks": ("columns: 5\nwrong in line 5\n", [("", "exit code 1: wrong in line 5")]),
        "silence": ("", [("", "exit code 1: no output")]),
        "our own repeat": ("FAILS SOMETIMES: 1 of 7 runs (14%).\n  1x test_owner: AssertionError: 'Ada' not found in ['Ben']  [runs 7]\nTime for one run: good 0.06 s\nRun 7, the first that failed:\n  | FAIL: test_owner (x)\n",
                           [("test_owner", "AssertionError: 'Ada' not found in ['Ben']")]),
    }

    def test_the_name_and_the_message_are_found(self):
        for name, (text, expected) in self.OUTPUTS.items():
            with self.subTest(name):
                self.assertEqual([f[:2] for f in debug.faults(text, 1)], expected)

    def test_numbers_addresses_times_and_lists_do_not_make_a_new_message(self):
        for a, b in (("timeout after 31 ms", "timeout after 1,204 ms"), ("object at 0x7f3a10", "object at 0x7ffe99c1"), ("2026-12-25T09:30:01.123Z lost", "2026-12-26 10:00 lost"),
                     ("'Ada' not found in ['Ben', 'Cleo']", "'Ada' not found in ['Cleo', 'Ben', 'Dina']"), ("no order 3f2a1b9c-0000-4aaa-8bbb-0123456789ab", "no order 9d2a1b9c-1111-4aaa-8bbb-0123456789ab"),
                     ("/tmp/tmpab12cd/x missing", "/tmp/tmpzz98_q/x missing"), ("port 127.0.0.1:41234", "port 127.0.0.1:9")):
            self.assertEqual(debug.plain(a), debug.plain(b))
        for a, b in (("KeyError: 'price'", "KeyError: 'stock'"), ("error CS0103: x", "error CS0246: x"), ("test_1 failed", "test_2 failed")):
            self.assertNotEqual(debug.plain(a), debug.plain(b))

    def test_a_crash_is_another_fault_than_a_failed_check(self):
        fault = lambda text, code=1: debug.faults(text, code)[0]
        check, crash = fault("AssertionError: got 'a,b'\n"), fault("ModuleNotFoundError: No module named 'x'\n")
        self.assertTrue(debug.same(check, fault("AssertionError: got 'c,d,e'\n")))
        self.assertFalse(debug.same(check, crash))
        self.assertFalse(debug.same(fault("wrong\n"), crash))
        self.assertTrue(debug.same(fault("wrong: K-1\n"), fault("wrong: K-1, K-2\n")))
        self.assertFalse(debug.same(fault("wrong\n"), fault("wrong\n", 2)))

    def test_hostile_output_is_read_quickly(self):
        size = 200_000
        for text in ("a" * size, "a." * (size // 2), "a..b::" * (size // 6), " " * size, "FAILED " * (size // 7), "[" * size, "{[" * (size // 2), "0x" * (size // 2), "\n" * size, "Error" * (size // 5), "\u2716 " * (size // 2),
                     "x (y:1)\n" * (size // 8), "File \"" * (size // 6), ".py:1" * (size // 5), "at a.b(" * (size // 7), "|| " * (size // 3), "1) x\n" * (size // 5), ": error: " * (size // 9), "Traceback (most recent call last):\n" * 5000,
                     ("w" * 990 + "\n") * 200):
            start = time.time()
            for f in debug.faults(text, 1):
                debug.told(f), debug.plain(f[1])
            debug.places(text), debug.CRASH.search(text), debug.CLOSES.search(text), debug.excerpt(text, "x")
            self.assertLess(time.time() - start, 10, text[:20])


# ---------- search ----------

PRICE = "def price(cents):\n    return f\"{cents / 100:.2f}\"\n"
SETTINGS = "import settings\n\n\n" + PRICE
SHOP = [
    ("First version", {"shop.py": PRICE, "data.json": "[450, 1995]\n", "README.md": "Shop\n"}),
    ("Version 1", {"VERSION": "1\n"}, "v1"),
    ("Explain the shop", {"README.md": "Shop, explained\n"}),
    ("New price for the jug", {"data.json": "[450, 2150]\n"}),
    ("Read the name from the settings", {"shop.py": SETTINGS}),
    ("Show the name", {"README.md": "Shop, with a name\n"}),  # Right in the middle, where the search looks first
    ("Add the settings that were forgotten", {"settings.py": "NAME = 'Bean'\n"}),
    ("Easier to read prices", {"shop.py": SETTINGS.replace(":.2f", ":,.2f")}),
    ("Add the big machine", {"data.json": "[450, 2150, 124900]\n"}),
    ("Tidy", {"README.md": "Shop, tidy\n"}),
]
PROBE = "import shop\ntext = shop.price(124900)\nassert ',' not in text, text\n"


class Search(Project):
    def test_a_version_that_does_not_start_is_not_taken_for_the_guilty_one(self):
        self.history(*SHOP)
        (self.temp / "probe.py").write_text(PROBE, encoding="utf-8")
        out = self.debug("search", "--good", "v1", "--input", self.temp / "probe.py", "--", PY, "probe.py")
        self.assertRegex(out, r"THE FAULT, as \w+ 2026-06-06 Tidy shows it:\n  AssertionError: 1,249\.00\n")
        self.assertRegex(out, r"\n  skip \w+ 2026-06-02 Show the name\n       it fails in another way: ModuleNotFoundError: No module named 'settings'")
        self.assertRegex(out, r"\nFOUND, the fault came with this commit:\n  \w+, 2026-06-04 20:26 \+0000\n  Easier to read prices\n  Files: shop\.py \+1 -1\n  Without this change the newest version is good\.\n")
        self.assertRegex(self.debug("guess", "list"), r"the search found \w+ 2026-06-04 Easier to read prices")

    def test_data_that_changes_with_the_history_does_not_hide_the_guilty_commit(self):
        self.history(*SHOP)
        out = self.debug("search", "--good", "v1", "--", PY, "-c", "import json, shop; assert not any(',' in shop.price(c) for c in json.load(open('data.json')))")
        self.assertRegex(out, r"\n  bad  \w+ 2026-06-05 Add the big machine\n")
        self.assertIn("Add the big machine brought other data (data.json). With it the version before has the fault too", out)
        self.assertRegex(out, r"\nFOUND, the fault came with this commit:\n  .*\n  Easier to read prices\n")
        self.assertRegex(out, r"It showed only since \w+ 2026-06-05 Add the big machine, which brought the data for it")

    def test_a_data_file_that_is_the_cause_itself_is_not_explained_away(self):
        self.history(("one", {"limit.txt": "30\n"}, "v1"), ("Shorter limit", {"limit.txt": "3\n"}))
        out = self.debug("search", "--good", "v1", "--", PY, "-c", "assert int(open('limit.txt').read()) == 30")
        self.assertRegex(out, r"FOUND.*\n.*\n  Shorter limit\n")
        self.assertIn("The good version as well, so either that is the cause, or the code could never handle it.", out)

    def test_candidates_are_named_when_the_guilty_one_cannot_be_tested(self):
        rate = lambda n, broken: ("import later\n" if broken else "") + f"RATE = {n}\n"
        self.history(("one", {"calc.py": rate(2, False)}, "v1"), ("two", {"a.txt": "a\n"}), ("Use the later module", {"calc.py": rate(2, True)}), ("New rate", {"calc.py": rate(3, True)}),
                     ("Add the later module", {"later.py": "X = 1\n"}), ("six", {"b.txt": "b\n"}))
        self.write("probe.py", "import sys\ntry:\n    import calc\nexcept ImportError:\n    sys.exit(125)\nsys.exit(calc.RATE != 2)\n")
        out = self.debug("search", "--good", "v1", "--input", "probe.py", "--", PY, "probe.py", code=3)
        self.assertRegex(out, r"NOT DECIDED, the fault came with one of these 3 commits, because some cannot be tested:\n  .*\n  Use the later module\n[\s\S]*\n  New rate\n[\s\S]*\n  Add the later module\n")
        self.assertIn("Not tested: the command says that it cannot be tested (exit code 125)", out)
        self.assertRegex(out, r"Most likely \w+ \S+ New rate: only without this one the newest version is good")

    def test_the_users_repository_stays_as_it_was_even_if_the_command_deletes_and_commits(self):
        self.history(("one", {"app.py": "RATE = 2\n", ".gitignore": "node_modules/\n"}, "v1"), ("two", {"a.txt": "a\n"}), ("three", {"app.py": "RATE = 3\n"}), ("four", {"a.txt": "b\n"}))
        self.write("node_modules/lib/index.js", "1\n")
        self.write("a.txt", "stashed\n")
        self.git("stash", "-q")
        self.write("app.py", "RATE = 4\n")
        self.git("add", "app.py")
        self.write("a.txt", "not staged\n")
        self.write("new é.txt", "untracked\n")
        look = lambda: {p.relative_to(self.repo).as_posix(): (hashlib.sha256(p.read_bytes()).hexdigest(), 0 if "objects" in p.parts else p.stat().st_mtime_ns)
                        for p in self.repo.rglob("*") if p.is_file()}
        self.git("status")
        before = look()
        command = ("import os, shutil, subprocess, app\nshutil.rmtree('node_modules', ignore_errors=True)\nos.remove('a.txt') if os.path.exists('a.txt') else None\n"
                   "subprocess.run(['git', '-c', 'user.name=x', '-c', 'user.email=x@example.com', 'commit', '-qam', 'mine'])\nsubprocess.run(['git', 'push', '-q'], stderr=subprocess.DEVNULL)\nassert app.RATE == 2")
        out = self.debug("search", "--good", "v1", "--", PY, "-c", command)
        self.assertRegex(out, r"FOUND.*\n.*\n  three\n")
        after = look()
        self.assertEqual({k for k in {*before, *after} if before.get(k) != after.get(k)}, set())
        self.assertEqual(self.git("worktree", "list").count("\n"), 1)

    @unittest.skipIf(os.name == "nt", "links")
    def test_an_input_is_never_written_through_a_link_that_leads_out_of_the_copy(self):
        outside = self.temp / "shared"
        outside.mkdir()
        (outside / "items.json").write_text("theirs\n", encoding="utf-8")
        self.history(("one", {"app.py": "RATE = 2\n"}, "v1"))
        os.symlink(outside, self.repo / "data")
        self.git("add", "-A")
        self.git("commit", "-qm", "link the data")
        (self.repo / "data").unlink()
        self.write("data/items.json", "mine\n")
        self.write("app.py", "RATE = 3\n")
        self.git("commit", "-qam", "three")
        out = self.debug("search", "--good", "v1", "--input", "data/items.json", "--", PY, "-c", "import app; assert app.RATE == 2", code=3)
        self.assertIn("  skip ", out)
        self.assertIn("data is a link that leads out of the copy", out)
        self.assertEqual((outside / "items.json").read_text(encoding="utf-8"), "theirs\n")

    def test_a_command_that_names_the_users_own_folder_is_refused(self):
        self.history(("one", {"app.py": "1\n"}, "v1"), ("two", {"app.py": "2\n"}))
        for command in ([PY, self.repo / "app.py"], [f"cd '{self.repo}' && {PY} app.py"]):
            self.assertIn("The command names your own folder", self.debug("search", "--good", "v1", "--", *command, code="refused"))

    def test_not_shown_here_is_not_called_no_fault(self):
        self.history(("one", {"app.py": "print(1)\n"}, "v1"), ("two", {"b.txt": "2\n"}))
        self.write("app.py", "raise SystemExit(1)\n")
        out = self.debug("search", "--good", "v1", "--", PY, "app.py", code=1)
        self.assertRegex(out, r"NO SEARCH: the fault does not show in \w+ \S+ two: the command ends with exit code 0 there\.\n- app\.py is changed, but not committed")
        self.assertIn("If it shows in your folder, the cause is in what is not committed", out)

    def test_a_file_that_no_version_has_is_named(self):
        self.history(("one", {"app.py": "print(1)\n"}, "v1"), ("two", {"b.txt": "2\n"}))
        self.write("probe.py", "import app\n")
        out = self.debug("search", "--good", "v1", "--", PY, "probe.py", code=1)
        self.assertIn("- probe.py is not in git, so no version has it as it is now. Add --input probe.py", out)
        self.assertIn("cannot be the good end", out)

    def test_a_fault_that_shows_only_sometimes_is_found_with_repeat_inside(self):
        good = "print('ok')\n"
        self.history(("one", {"app.py": good}, "v1"), ("Shorter", {"app.py": FLAKY.replace("sys.argv[1]", "'count.txt'")}), ("three", {"b.txt": "3\n"}))
        self.assertIn("If it shows only sometimes, let `repeat N --until-fail` run inside the search", self.debug("search", "--good", "v1", "--", PY, "app.py", code=1))
        out = self.debug("search", "--good", "v1", "--", PY, SCRIPT, "repeat", 3, "--until-fail", "--", PY, "app.py")
        self.assertRegex(out, r"FOUND.*\n.*\n  Shorter\n")
        self.assertEqual(len(list((self.home / ".beast" / "debug").iterdir())), 1, "the repeat inside must leave no notes of its own")

    def test_what_a_plain_program_said_is_told_when_repeat_runs_inside(self):
        self.history(("one", {"app.py": "print('ok')\n"}, "v1"), ("two", {"app.py": "import sys\nprint('wrong total: 5 of 7')\nsys.exit(1)\n"}))
        out = self.debug("search", "--good", "v1", "--", PY, SCRIPT, "repeat", 2, "--until-fail", "--", PY, "app.py")
        self.assertRegex(out, r"THE FAULT, as \w+ \S+ two shows it:\n  exit code 1: \| wrong total: 5 of 7\n")

    def test_an_installation_in_the_search_never_changes_the_real_environment(self):
        """`pip install -e .` writes the folder that it runs in, and the copy is gone afterwards."""
        tool = ("import os, sys, sysconfig\nfor kind in ('purelib', 'scripts', 'data'):\n    with open(os.path.join(sysconfig.get_path(kind), 'installed.txt'), 'a') as f:\n        f.write(os.getcwd() + '\\n')\n"
                "import extra\nprint('ok')\n")
        self.history(("one", {"app.py": tool, ".gitignore": ".venv/\n"}, "v1"), ("two", {"app.py": tool, "b.py": "1\n"}), ("three", {"app.py": tool + "raise ValueError('wrong total')\n"}))
        for folder, how in ((self.home / "env", ()), (self.repo / ".venv", ()), (self.repo / ".venv", ("--input", ".venv"))):  # Twice switched on, then given to every version
            subprocess.run([PY, "-m", "venv", "--without-pip", str(folder)], check=True, capture_output=True)
            packages = next(iter([*folder.glob("lib/python*/site-packages"), *folder.glob("Lib/site-packages")]))
            (packages / "extra.py").write_text("X = 1\n", encoding="utf-8")
            programs = folder / ("Scripts" if os.name == "nt" else "bin")
            files = lambda: {(str(path), hashlib.sha256(path.read_bytes()).hexdigest()) for path in folder.rglob("*") if path.is_file()}
            before = files()
            with mock.patch.dict(os.environ, {} if how else {"VIRTUAL_ENV": str(folder), "PATH": str(programs) + os.pathsep + os.environ["PATH"]}):
                out = self.debug("search", "--good", "v1", *how, "--", (Path(".venv") / programs.name / "python") if how else "python", "app.py")
            self.assertRegex(out, r"FOUND, the fault came with this commit:\n  \w+, .*\n  three\n")
            self.assertEqual(sorted(files() ^ before), [])

    def test_settings_that_git_ignores_are_named_whatever_the_error_is_called(self):
        read = "import os\nenv = dict(x.strip().split('=') for x in open('.env')) if os.path.exists('.env') else {}\nprint(env['RATE'])\n"
        self.history(("one", {"app.py": "print('ok')\n", ".gitignore": ".env\n.venv/\n"}, "v1"), ("Read the rate", {"app.py": read}))
        self.write(".env", "RATE=2\n")
        self.write(".venv/pyvenv.cfg", "x\n")
        out = self.debug("search", "--good", "v1", "--", PY, "app.py")
        self.assertIn("  KeyError: 'RATE'\nIf this is not the fault you are looking for, correct the command.\n- .env is not in git, so no version has it as it is now. Add --input .env\nIt works in ", out)

    def test_branches_and_a_good_version_on_another_one(self):
        self.history(("one", {"a.py": "A = 1\n", "b.py": "B = 1\n"}))
        self.git("checkout", "-q", "-b", "other")
        self.write("o.txt", "o\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "other work")
        self.git("checkout", "-q", "main")
        self.git("checkout", "-q", "-b", "side")
        self.write("b.py", "B = 2\n")
        self.git("commit", "-qam", "Change on the side")
        self.git("checkout", "-q", "main")
        self.write("a.py", "A = 1  # same\n")
        self.git("commit", "-qam", "Change on main")
        self.git("merge", "-q", "--no-edit", "side")
        self.write("c.txt", "c\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "last")
        out = self.debug("search", "--good", "other", "--", PY, "-c", "import a, b; assert a.A == b.B")
        self.assertIn("one, where both branches part", out)
        self.assertRegex(out, r"FOUND.*\n.*\n  Change on the side\n")

    def test_from_a_subfolder_of_a_second_working_folder_of_a_shallow_clone(self):
        self.history(("zero", {"web/x.txt": "0\n"}), ("one", {"web/app.py": "RATE = 2\n"}), ("two", {"web/app.py": "RATE = 3\n"}), ("three", {"web/x.txt": "3\n"}))
        self.git("clone", "-q", "--depth", "3", self.repo.as_uri(), str(self.temp / "shallow"))
        self.git("worktree", "add", "-q", "--detach", str(self.temp / "second"), cwd=self.temp / "shallow")
        command, folder = ("--", PY, "-c", "import app; assert app.RATE == 2"), self.temp / "second" / "web"
        self.assertRegex(self.debug("search", "--good", "HEAD~2", *command, cwd=folder), r"FOUND.*\n.*\n  two\n")
        self.assertIn("holds only the last part of the history", self.debug("search", "--good", "HEAD~3", *command, cwd=folder, code=1))

    def test_wrong_use(self):
        self.history(("one", {"a.py": "1\n"}, "v1"), ("two", {"a.py": "2\n"}))
        command = ("--", PY, "a.py")
        self.assertIn("must be an older version", self.debug("search", "--good", "HEAD", "--bad", "v1", *command, code="refused"))
        self.assertIn("This version was not found: v9. Tags here: v1", self.debug("search", "--good", "v9", *command, code="refused"))
        self.assertIn("This input was not found: no.json", self.debug("search", "--good", "v1", "--input", "no.json", *command, code="refused"))
        self.assertIn("not for the whole project", self.debug("search", "--good", "v1", "--input", ".", *command, code="refused"))
        self.assertIn("needs a git repository", self.debug("search", "--good", "v1", *command, code="refused", cwd=self.home))

    @unittest.skipIf(os.name == "nt", "signals")
    def test_a_search_that_is_stopped_says_how_to_go_on(self):
        self.history(("one", {"app.py": "RATE = 2\n"}, "v1"), *((f"c{n}", {"n.txt": f"{n}\n"}) for n in range(6)), ("bad", {"app.py": "RATE = 3\n"}))
        self.write("probe.py", f"import app, pathlib, time\np = pathlib.Path({str(self.temp / 'runs')!r})\np.write_text(p.read_text() + 'x' if p.exists() else 'x')\ntime.sleep(60 if len(p.read_text()) == 4 else 0)\nassert app.RATE == 2\n")
        env = {**os.environ, "HOME": str(self.home), "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": str(self.temp)}
        child = subprocess.Popen([PY, str(SCRIPT), "search", "--good", "v1", "--input", "probe.py", "--", PY, "probe.py"], cwd=self.repo, env=env, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        while not (self.temp / "runs").exists() or (self.temp / "runs").stat().st_size < 4:
            time.sleep(0.02)
        child.send_signal(signal.SIGTERM)
        out = child.communicate(timeout=60)[0]
        self.assertEqual(child.returncode, 3, out)
        self.assertRegex(out, r"STOPPED from outside\. So far the fault came after \w+ \S+ c\d, and not later than \w+ \S+ bad\.\nGo on with --good \w{12} --bad \w{12}")
        self.assertEqual(list(self.temp.glob("beast-search-*")), [])


# ---------- trace ----------

class Trace(Project):
    FILES = ["src/shop/orders.py", "src/server.js", "index.js", "client/src/cart/Cart.tsx", "src/Shop.Orders/OrderTotals.cs", "app/src/main/java/com/example/shop/OrderService.java", "Main.java", "internal/cart/cart.go",
             "web/utils.js", "api/utils.js", "public/index.php", "lib/order.rb", "src/a b.py"]

    def found(self, text):
        by_name = {}
        for name in self.FILES:
            by_name.setdefault(name.rsplit("/", 1)[-1], []).append(name)
        return [(debug.locate(path, "", by_name, self.repo), line) for path, line, _ in debug.places(text)]

    def test_places_from_other_machines_and_languages(self):
        for name, text, expected in (
                ("python, innermost last", 'File "/srv/app/src/shop/orders.py", line 12, in total\n    x\nFile "/srv/app/src/shop/orders.py", line 40, in price\n    y\n', [("src/shop/orders.py", 40), ("src/shop/orders.py", 12)]),
                ("python, name with a space", 'File "/srv/src/a b.py", line 3, in x\n', [("src/a b.py", 3)]),
                ("node", "    at total (/usr/src/app/src/server.js:12:9)\n    at async file:///usr/src/app/index.js:3:1\n", [("src/server.js", 12), ("index.js", 3)]),
                ("browser", "    at Cart (webpack-internal:///./src/cart/Cart.tsx:4:14)\nCart@http://localhost:5173/src/cart/Cart.tsx?t=1766650000000:5:14\n", [("client/src/cart/Cart.tsx", 4), ("client/src/cart/Cart.tsx", 5)]),
                ("dotnet, built on windows", "   at Shop.Orders.OrderTotals.Total(Order order) in D:\\a\\1\\s\\src\\Shop.Orders\\OrderTotals.cs:line 9\n", [("src/Shop.Orders/OrderTotals.cs", 9)]),
                ("dotnet, german", "   bei Shop.Orders.OrderTotals.Total() in C:\\Projekte\\src\\Shop.Orders\\OrderTotals.cs:Zeile 9.\n", [("src/Shop.Orders/OrderTotals.cs", 9)]),
                ("java", "\tat com.example.shop.OrderService.total(OrderService.java:42)\n\tat app//com.example.shop.OrderService$Line.sum(OrderService.java:51)\n", [(self.FILES[5], 42), (self.FILES[5], 51)]),
                ("go", "main.Sum(...)\n\t/home/ci/shop/internal/cart/cart.go:3 +0x1d\n", [("internal/cart/cart.go", 3)]),
                ("php", "PHP Fatal error:  Uncaught Exception: x in /var/www/public/index.php:2\n#0 /var/www/public/index.php(7): total()\n  thrown in /var/www/public/index.php on line 2\n", [("public/index.php", 2), ("public/index.php", 7)]),
                ("ruby", "/srv/lib/order.rb:14:in 'Order#total': undefined method (NoMethodError)\n", [("lib/order.rb", 14)]),
                ("a compiler", "src/server.js(4,2): error TS2322: x\nsrc/server.js:8:1 - error TS1005\n", [("src/server.js", 4), ("src/server.js", 8)])):
            with self.subTest(name):
                self.assertEqual(self.found(text), [([f], n) for f, n in expected])

    def test_code_of_packages_is_not_mistaken_for_the_project(self):
        self.assertEqual(self.found("    at next (/app/node_modules/express/index.js:9:1)\n    at com.sun.tools.javac.launcher.Main.run(Main.java:208)\n    at node:internal/main/index.js:3:1\n"
                                    'File "/usr/lib/python3.11/orders.py", line 3, in x\n'), [([], 3), ([], 9), ([], 208), ([], 3)])
        self.assertEqual(self.found("at x (/srv/other/utils.js:3:1)"), [([], 3)])
        self.assertEqual(self.found("utils.js:3"), [(["web/utils.js", "api/utils.js"], 3)])

    def test_the_lines_and_the_last_changes_to_them_newest_first(self):
        body = [f"line_{n} = {n}\n" for n in range(1, 31)]
        changed = body[:19] + ["line_20 = 'twenty'\n"] + body[20:]
        self.history(("First version", {"src/app.py": "".join(body), "package.json": "{}\n"}), ("Spell out twenty", {"src/app.py": "".join(changed)}), ("Elsewhere", {"src/app.py": "line_1 = 'one'\n" + "".join(changed[1:])}),
                     ("Bump a package", {"package.json": '{"dependencies": {"left": "2"}}\n'}))
        self.write("src/app.py", "# note\n" * 10 + "line_1 = 'one'\n" + "".join(changed[1:]))  # Not committed: every line moves down by ten
        self.write(".env", "SECRET_TOKEN=" + TOKEN + "\n")
        self.write("error.txt", f'Traceback (most recent call last):\n  File "/srv/live/src/app.py", line 30, in <module>\n    line_20 = \'twenty\'\nValueError: bad \x1b[31mtoken {TOKEN}\n')
        out = self.debug("trace", "error.txt")
        self.assertIn("ERROR: ValueError: bad token [hidden: GitHub token]\nPLACES IN THIS PROJECT (1)", out)
        self.assertRegex(out, r"\n    29 \| line_19 = 19\n>   30 \| line_20 = 'twenty'\n    31 \| line_21 = 21\n")
        self.assertRegex(out, r"Last changes here: \w+ 2026-05-29 Spell out twenty\n +\w+ 2026-05-28 First version\n")
        self.assertRegex(out, r"CHANGED LATELY \(a lead, no proof\)\n  \.env: not in git, changed on this machine .*\n  package\.json: \w+ 2026-05-31 Bump a package")
        self.assertNotIn(TOKEN, out)
        self.assertNotIn("\x1b", out)
        self.write("src/app.py", "".join(changed[:19]) + "line_20 = None\n" + "".join(changed[20:]))
        self.assertIn("Last changes here: changed in your working tree, not committed\n", self.debug("trace", "-", data="src/app.py:20: ValueError"))

    def test_an_installed_copy_of_the_project_is_recognised_and_told_apart(self):
        self.write("src/shop/orders.py", "a = 1\nb = 2\n")
        out = self.debug("trace", data='  File "/usr/lib/python3/dist-packages/shop/orders.py", line 2, in x\n    b = 2\nKeyError: 1\n')
        self.assertIn("== src/shop/orders.py:2\n   LOOK: an installed copy failed (/usr/lib/python3/dist-packages/shop/orders.py), not this file.", out)

    def test_a_key_beside_the_fault_is_hidden_whole(self):
        self.write("load.py", f"TEXT = \"\"\"\n{KEY}\n\"\"\"\nload(TEXT)\n")
        for line in (4, 12, 25, 28):  # From the middle of a key nobody can tell what it is
            out = self.debug("trace", data=f"load.py:{line}: Error: bad\n")
            self.assertRegex(out, rf"(?m)^> +{line} \|")
            self.assertEqual([x for x in KEY.split("\n")[1:-1] if x[:20] in out], [], line)

    def test_a_form_feed_is_no_line_end(self):
        self.write("old.py", "import os\n\f\ndef a():\n    return 1\n\f\ndef b():\n    return 2\n")
        self.assertIn(">    7 |     return 2", self.debug("trace", data="old.py:7: Error: bad\n"))

    def test_an_error_from_another_version_or_another_copy_is_pointed_out(self):
        self.history(("one", {"menu/show.py": "import os\n\n\ndef read(name):\n    return open(name)\n"}))
        trace = lambda path, line, code: self.debug("trace", data=f'  File "{path}", line {line}, in x\n    {code}\nOSError: no\n')
        self.assertIn("The line has moved since then, from 2 to 5.", trace("/srv/menu/show.py", 2, "return open(name)"))
        self.assertIn("LOOK: the error comes from another version of this file. There the line reads: return json.load(f)", trace("/srv/menu/show.py", 5, "return json.load(f)"))
        self.assertIn("another version of this file. Here it has only 5 lines", self.debug("trace", data="menu/show.py:80: OSError"))
        live = self.temp / "live" / "menu" / "show.py"
        live.parent.mkdir(parents=True)
        live.write_text("def read(name):\n    return open(name)\n", encoding="utf-8")
        self.assertRegex(trace(live, 2, "return open(name)"), r"LOOK: the program that failed ran from .*live/menu/show\.py\. That file differs from the one here")

    def test_a_line_that_was_only_taken_away_is_found_too(self):
        lines = [f"a{n}\n" for n in range(12)]
        self.history(("one", {"a.py": "".join(lines)}), ("Remove the check", {"a.py": "".join(lines[:5] + lines[6:])}), ("other", {"b.txt": "b\n"}))
        self.assertRegex(self.debug("trace", data="a.py:5: Error"), r"Last changes here: \w+ \S+ Remove the check\n")

    def test_without_a_repository_without_a_place_without_a_text(self):
        self.write("a.py", "x = 1\n")
        self.assertIn(">    1 | x = 1", self.debug("trace", data="/srv/a.py:1: Error\n"))
        self.assertIn("NO PLACE of this project", self.debug("trace", data="it is broken\n", code=3))
        self.assertIn("NO TEXT was given", self.debug("trace", data="", code=3))
        (self.repo / "x.bin").write_bytes(bytes(range(256)) * 50)
        self.assertIn("This is not a text", self.debug("trace", "x.bin", code=3))
        self.assertIn("could not be read", self.debug("trace", "missing.txt", code=1))

    def test_a_very_long_log(self):
        self.write("a.py", "x = 1\n")
        with open(self.repo / "big.log", "wb") as f:
            for _ in range(50):
                f.write(b"2026-12-25 09:30:01 INFO nothing happened here\n" * 21_000)
            f.write(b'Traceback (most recent call last):\n  File "/srv/a.py", line 1, in x\n    x = 1\nValueError: at the very end\n')
        start = time.time()
        out = self.debug("trace", "big.log")
        self.assertIn("Only the last 5 MB of this file were read.\nERROR: ValueError: at the very end", out)
        self.assertLess(time.time() - start, 20)


# ---------- guess ----------

class Guess(Project):
    def test_after_three_rejected_guesses_it_says_stop_also_in_a_new_session(self):
        for n, text in enumerate(("The report adds up wrongly", "The store reads the wrong van", "The file holds the parcel twice"), 1):
            self.assertIn(f"Guess {n} noted.", self.debug("guess", "add", text, "--predicts", "a wrong sum"))
            out = self.debug("guess", "result", n, "rejected", "--because", f"reason {n}")
            self.assertEqual("STOP" in out, n == 3, out)
        for word in ("shared state", "wrong layer", "wrong copy", "wrong input"):
            self.assertIn(word, out)
        out = self.debug("guess", "list")
        self.assertIn("2 rejected: The store reads the wrong van\n   predicts: a wrong sum\n   because: reason 2", out)
        self.assertIn("STOP: 3 guesses in a row were wrong", out)
        self.assertIn("STOP: 3", self.debug("guess", "add", "The memo mixes up two vans", "--predicts", "one key for both"))
        out = self.debug("guess", "result", 4, "confirmed", "--because", "gone with a tuple as key, back without it")
        self.assertIn("Confirmed means that you saw both", out)
        self.assertNotIn("STOP", out + self.debug("guess", "list"))

    def test_nothing_is_tried_twice(self):
        self.debug("guess", "add", "The cache returns an old price", "--predicts", "x")
        self.assertIn("ALREADY THERE as guess 1, open", self.debug("guess", "add", "the cache returns an old price.", code=1))
        self.debug("guess", "result", 1, "rejected", "--because", "it is switched off")
        self.assertIn("ALREADY THERE as guess 1, rejected: The cache returns an old price\nBecause: it is switched off", self.debug("guess", "add", "The cache returns an OLD price", code=1))
        out = self.debug("guess", "add", "The clock of the server is wrong")
        self.assertIn("It predicts nothing yet", out)
        self.assertIn("Still open: 2. Test one at a time.", self.debug("guess", "add", "The time zone is wrong", "--predicts", "one hour"))

    def test_a_guess_that_somebody_else_adds_at_the_same_moment_gets_another_number(self):
        real, others = debug.note, ["The clock of the server is wrong"]

        def note(where, *args, **row):
            if others:
                real(where, what="guess", text=others.pop(), predicts="")
            return real(where, *args, **row)
        with mock.patch.object(debug, "note", note):
            self.assertIn("Guess 2 noted.\nStill open: 1. ", self.debug("guess", "add", "The cache returns an old price", "--predicts", "x"))
        self.assertIn("2 open: The cache returns an old price", self.debug("guess", "list"))

    def test_the_log_belongs_to_the_project_and_can_start_afresh(self):
        self.history(("one", {"web/a.py": "1\n"}))
        self.debug("guess", "add", f"The token {TOKEN} is wrong", "--predicts", "x")
        self.assertIn("1 open: The token [hidden: GitHub token] is wrong", self.debug("guess", "list", cwd=self.repo / "web"))
        self.assertIn("Nothing is noted", self.debug("guess", "list", cwd=self.home, code=3))
        with mock.patch.object(debug.os, "replace", side_effect=PermissionError(13, "Permission denied")):  # Windows says so if another program holds the file
            self.assertRegex(self.debug("guess", "clear", code=1), r"^Not cleared: .+/log\.jsonl could not be put aside, Permission denied\n$")
        self.assertIn("Put aside: 1 guesses", self.debug("guess", "clear"))
        self.assertIn("Nothing is noted", self.debug("guess", "list", code=3))
        self.assertIn("nothing to clear", self.debug("guess", "clear"))
        self.assertEqual([p for p in self.saved() if TOKEN in p.read_text(encoding="utf-8")], [])

    def test_a_damaged_log_is_survived(self):
        self.debug("guess", "add", "One", "--predicts", "x")
        log = next(p for p in self.saved() if p.name == "log.jsonl")
        log.write_text('not json\n[]\n{"what": "guess"}\n{"what": ["guess"]}\n\x00\n' + log.read_text(encoding="utf-8"), encoding="utf-8")
        self.assertIn("1 open: One", self.debug("guess", "list"))

    def test_an_unknown_number(self):
        self.assertIn("There is no guess 3", self.debug("guess", "result", 3, "rejected", "--because", "x", code=1))


if __name__ == "__main__":
    unittest.main()
