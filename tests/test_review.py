"""beast-review: the scope is complete, line numbers are true, and a finding without a real place in the code is left out."""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.update(GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="maintenance.auto", GIT_CONFIG_VALUE_0="false",  # Or a new Git still tidies up while a test deletes its folder
                  GIT_CONFIG_KEY_1="commit.gpgsign", GIT_CONFIG_VALUE_1="false")  # Or every commit asks a user who signs for a password
ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "beast-review" / "scripts" / "review.py"
sys.path.insert(0, str(SCRIPT.parent))
spec = importlib.util.spec_from_file_location("review", SCRIPT)
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)
sys.path.pop(0)


class Repo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.empty = Path(temp.name) / "empty"
        cls.empty.mkdir()
        for args in (("init", "-q", "-b", "main"), ("config", "core.autocrlf", "false"), ("config", "user.name", "T"), ("config", "user.email", "t@example.com")):
            subprocess.run(["git", *args], cwd=cls.empty, check=True, capture_output=True)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        self.repo = Path(temp.name).resolve() / "my repo é"
        shutil.copytree(self.empty, self.repo)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, text=True, encoding="utf-8").stdout

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def commit(self, message="work"):
        self.git("add", "-A")
        self.git("commit", "-qm", message)

    def review(self, *args, code=0, data=None, cwd=None):
        """Runs the script inside this process, which is faster than a new one."""
        out = io.StringIO()
        os.chdir(cwd or self.repo)
        with mock.patch.object(sys, "argv", ["review.py", *map(str, args)]), mock.patch.object(sys, "stdin", io.StringIO(data)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                got = review.main()
            except SystemExit as e:
                got = e.code if isinstance(e.code, int) else 1
                out.write(e.code if isinstance(e.code, str) else "")
        self.assertEqual(got, code, out.getvalue())
        return out.getvalue()

    def real(self, *args, **more):
        """Runs the script as Claude Code does. Returns the exit code and what it wrote about faults."""
        r = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.repo, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, stderr=subprocess.PIPE, **more)
        return r.returncode, r.stderr

    def shop(self):
        self.write("src/pricing.py", "VAT_RATE = 0.2\n\n\ndef net_total(lines, discount=0):\n    total = sum(x['price'] * x['qty'] for x in lines)\n    return total - discount\n")
        self.write("src/invoice.py", "from pricing import net_total\n\n\ndef invoice(order):\n    return net_total(order['lines'], order.get('discount', 0))\n")
        self.write("src/report.py", "from pricing import VAT_RATE\n\nprint(VAT_RATE)\n")
        self.commit("one")
        self.git("checkout", "-q", "-b", "feature")
        self.write("src/pricing.py", "STANDARD_VAT = 0.2\n\n\ndef net_total(lines, discount_percent=0):\n    total = sum(x['price'] * x['qty'] for x in lines)\n    return total * (1 - discount_percent / 100)\n")


class Scope(Repo):
    def test_a_test_that_was_changed_is_a_question_and_a_new_one_is_not(self):
        self.write("src/fees.py", "def blocked(fee):\n    return fee > 0\n")
        self.write("tests/test_fees.py", "from fees import blocked\n\n\ndef test_an_open_fee_blocks():\n    assert blocked(250)\n")
        self.commit("one")
        self.git("checkout", "-q", "-b", "parts")
        self.write("src/fees.py", "def blocked(fee, paid=0):\n    return paid and fee - paid > 0\n")
        self.write("tests/test_more.py", "def test_new():\n    assert True\n")
        self.assertNotIn("OLD TESTS", self.review("scope"))
        self.write("tests/test_fees.py", "from fees import blocked\n\n\ndef test_an_open_fee_blocks():\n    assert blocked(250, 100)\n")
        out = self.review("scope")
        self.assertRegex(out, r"OLD TESTS THAT WERE CHANGED OR REMOVED\. .*\n  git show [0-9a-f]{12}:tests/test_fees\.py\n")
        self.assertNotIn("test_more.py\n  git", out)
        old = subprocess.run(["git", *out.split("\n  git ", 1)[1].split("\n", 1)[0].split()], cwd=self.repo, capture_output=True, text=True).stdout
        self.assertIn("blocked(250)\n", old)

    def test_committed_staged_unstaged_untracked_and_renamed_are_all_there(self):
        body = "".join(f"value_{n} = {n}\n" for n in range(30))
        self.write("a.py", "a = 1\n")
        self.write("b.py", "b = 1\n")
        self.write("old.py", body)
        self.commit("one")
        self.git("checkout", "-q", "-b", "feature")
        self.write("committed.py", "c = 1\n")
        self.commit("two")
        self.write("a.py", "a = 2\n")
        self.git("add", "a.py")
        self.write("b.py", "b = 2\n")
        self.git("mv", "old.py", "new.py")
        self.write("untracked é.py", "u = 1\n")
        out = self.review("scope")
        for text in ("everything that main does not have", "A committed.py", "M a.py", "M b.py", "R old.py -> new.py", "A untracked é.py  +1 -0  (untracked)", "== untracked é.py"):
            self.assertIn(text, out)

    def test_line_numbers_are_those_of_the_new_file(self):
        self.write("long.py", "".join(f"line_{n} = {n}\n" for n in range(1, 101)))
        self.commit("one")
        text = (self.repo / "long.py").read_text(encoding="utf-8").splitlines()
        text[79] = "line_80 = 'changed'"
        text.insert(10, "added = True")
        self.write("long.py", "\n".join(text) + "\n")
        out = self.review("scope", "--working")
        self.assertIn("   11 + added = True", out)
        self.assertIn("   81 + line_80 = 'changed'", out)
        self.assertEqual(text[80], "line_80 = 'changed'")

    def test_code_outside_the_change_is_pointed_out(self):
        self.shop()
        out = self.review("scope")
        self.assertRegex(out, r"STILL USED\n  VAT_RATE \(was in src/pricing.py\): src/report.py:1, src/report.py:3")
        self.assertRegex(out, r"read these places too\)\n  net_total \(in src/pricing.py\): src/invoice.py:1, src/invoice.py:5")

    def test_callers_are_named_when_only_the_inside_of_a_function_changed(self):
        self.write("discounts.py", "def volume_discount(total):\n    rate = 5\n    if total > 100:\n        rate = 10\n    return total - total * rate // 100\n\n\ndef other(x):\n    return x\n")
        self.write("statement.py", "from discounts import volume_discount\n\nprint(volume_discount(500))\n")
        self.write("unrelated.py", "from discounts import other\n\nprint(other(1))\n")
        self.commit("one")
        text = (self.repo / "discounts.py").read_text(encoding="utf-8")
        self.write("discounts.py", text.replace("return total - total * rate // 100", "return total * rate // 100"))
        out = self.review("scope", "--working")
        self.assertRegex(out, r"read these places too\)\n  volume_discount \(in discounts.py\): statement.py:1, statement.py:3")
        self.assertNotIn("unrelated.py", out)

    def test_a_renamed_setting_that_code_still_reads(self):
        self.write("settings.json", '{\n  "timeoutSeconds": 30\n}\n')
        self.write("client.py", "wait = cfg['timeoutSeconds']\n")
        self.commit("one")
        self.write("settings.json", '{\n  "timeout_seconds": 30\n}\n')
        self.assertIn("timeoutSeconds (was in settings.json): client.py:1", self.review("scope", "--working"))

    def test_a_function_that_moved_is_not_called_missing(self):
        self.write("a.py", "def handle_order(x):\n    return x\n")
        self.write("c.py", "from a import handle_order\n")
        self.commit("one")
        self.write("a.py", "from b import handle_order\n")
        self.write("b.py", "def handle_order(x):\n    return x\n")
        self.assertNotIn("STILL USED", self.review("scope", "--working"))

    def test_a_document_that_still_names_what_is_gone(self):
        self.write("rates.py", "def rate_for(country):\n    return 25\n")
        self.write("README.md", "# Rates\n\nCall `rate_for(\"NO\")`.\n")
        self.write("CHANGELOG.md", "- adds rate_for\n")
        self.commit("one")
        self.write("rates.py", "def rate_of(country):\n    return 25\n")
        self.assertIn("BUT A DOCUMENT STILL NAMES IT\n  rate_for: README.md:3\n", self.review("scope", "--working"))

    def test_callers_are_named_although_another_file_defines_the_same_name(self):
        self.write("core/date.js", "export function formatDate(d) { return 1; }\n")
        self.write("core/orders.js", "exports.loadOrder = function (id) { return id; };\n")
        self.write("admin/date.js", "export function formatDate(d) { return 2; }\nformatDate(3);\n")
        self.write("web/a.js", "import { formatDate } from '../core/date.js';\nformatDate(1);\n")
        self.write("web/job.js", "require('../core/orders').loadOrder(1);\n")
        self.commit("one")
        self.write("core/date.js", "export function formatDay(d) { return 1; }\n")
        self.write("core/orders.js", "exports.fetchOrder = function (id) { return id; };\n")
        self.assertIn("BUT STILL USED\n  loadOrder (was in core/orders.js): web/job.js:1\n"
                      "  formatDate (was in core/date.js): web/a.js:1, web/a.js:2. Also defined in admin/date.js, so look which one is meant\n", self.review("scope", "--working"))

    def test_an_everyday_name_counts_where_it_is_called_imported_or_read(self):
        self.write("report.py", "def export(orders, out):\n    out.write(str(orders))\n\n\nclass Config:\n    vat = 25\n\n\ndef main():\n    export([], 1)\n")
        self.write("app.py", "import report\n\nreport.export([1], report.Config)\n")
        self.write("other.py", "from report import (export,\n    Config)\n\n# Config and export are written by hand\nexport = 1\n\n\ndef main():\n    pass\n\n\nmain()\n")
        self.write("web/list.js", "function show(rows) {\n  const result = rows.length;\n  for (const row of rows) {\n    draw(row);\n  }\n  return result;\n}\n")
        self.write("web/other.js", "show(answer.result);\nfor (const x of y) {\n}\n")
        self.commit("one")
        self.write("report.py", "def write(orders, out):\n    out.write(str(orders))\n\n\nclass Settings:\n    vat = 25\n\n\ndef start():\n    write([], 1)\n")
        self.write("web/list.js", "function show(rows) {\n  rows.forEach(draw);\n  return rows.length;\n}\n")
        out = self.review("scope", "--working")
        self.assertIn("BUT STILL USED\n  export (was in report.py): app.py:3, other.py:1\n  Config (was in report.py): app.py:3\n", out)
        self.assertNotRegex(out, r"\n  (?:main|result|for) \(")

    def test_callers_are_searched_in_the_version_under_review(self):
        self.write("a.py", "def subtotal(x):\n    return x\n")
        self.write("b.py", "from a import subtotal\n")
        self.commit("one")
        self.write("a.py", "def net(x):\n    return x\n")
        self.git("add", "a.py")
        self.write("b.py", "from a import net\n")  # Repaired too, but nobody staged it
        self.assertIn("subtotal (was in a.py): b.py:1", self.review("scope", "--staged"))
        self.assertNotIn("STILL USED", self.review("scope", "--working"))
        self.git("checkout", "-q", "b.py")
        self.git("checkout", "-q", "-b", "feature")
        self.git("commit", "-qm", "two")
        self.git("checkout", "-q", "main")
        self.write("b.py", "")
        self.assertIn("subtotal (was in a.py): b.py:1", self.review("scope", "--commit", "feature"))

    def test_a_branch_that_is_not_checked_out_can_be_reviewed_in_a_worktree(self):
        self.shop()
        self.commit("two")
        self.git("checkout", "-q", "main")
        self.git("worktree", "add", "-q", "--detach", self.repo.parent / "their work", "feature")
        out = self.review("scope", cwd=self.repo.parent / "their work")
        self.assertIn("everything that main does not have", out)
        self.assertIn("VAT_RATE (was in src/pricing.py): src/report.py:1, src/report.py:3", out)

    def test_a_private_key_is_hidden_in_all_its_lines(self):
        self.write("notes.txt", "one\n")
        self.commit("one")
        lines = [f"{n}AbCdEfGhIjKlMnOpQrStUvWxYz+/{n}" * 2 for n in range(10, 36)]
        key = lambda rows: "-----BEGIN PRIV" + "ATE KEY-----\n" + "\n".join(rows) + "\n-----END PRIV" + "ATE KEY-----\n"
        self.write("deploy_key.pem", key(lines))
        self.write("notes.txt", "one\n" + key(lines) + "two\n")
        out = self.review("scope", "--working")
        self.assertIn("deploy_key.pem:1  private key", out)
        self.assertIn("    1 + [hidden: private key]\n", out)
        self.assertIn("   30 + two\n", out)
        self.commit("two")
        self.write("deploy_key.pem", key([x[::-1] for x in lines]))  # A new key between the same two marks
        self.write("notes.txt", "one\n" + key(lines) + "two\nthree\n")  # The end of the key stands beside the change
        for context in (0, 6):
            out += self.review("scope", "--working", "--context", context)
        self.assertIn("   31 + three\n", out)
        self.assertEqual([x for x in lines if x in out or x[::-1] in out], [])

    def test_a_key_in_a_very_long_line_is_reported(self):
        self.write("a.py", "x = 1\n")
        self.commit("one")
        self.write("data.json", "x" * 21_000 + ' k = "gh' + "p_" + "aB3dE5fG7hJ9" * 3 + '"\n')
        self.assertIn("data.json:1  GitHub token", self.review("scope", "--working"))

    def test_colours_and_other_settings_of_the_user_hide_nothing(self):
        self.write("a.py", "def total(x):\n\n    return x\n\n\nlast = 1\n")
        self.write("b.py", "from a import total\n")
        self.commit("one")
        for name, value in (("color.diff", "always"), ("color.grep", "always"), ("diff.suppressBlankEmpty", "true"), ("diff.noprefix", "true")):
            self.git("config", name, value)
        self.write("a.py", "def summed(x):\n\n    return x\n\n\nlast = 2\n")
        out = self.review("scope", "--working")
        self.assertIn("total (was in a.py): b.py:1", out)
        self.assertIn("    1 + def summed(x):\n    2\n    3       return x\n", out)
        self.assertIn("    6 + last = 2\n", out)

    def test_a_form_feed_does_not_shift_the_line_numbers(self):
        self.write("a.py", "import os\n\f\ndef a():\n    return 1\n\f\ndef b():\n    return 2\n")
        self.commit("one")
        self.write("a.py", "import os\n\f\ndef a():\n    return 1\n\f\ndef b():\n    return 22\n")
        self.write("new.py", "a = 1\n\f\nb = 'x\u2028y'\nlast = 4\n")
        out = self.review("scope", "--working")
        self.assertIn("    7 +     return 22\n", out)
        self.assertIn("    4 + last = 4\n", out)
        finding = {**Check.GOOD, "file": "a.py", "line": 7, "code": "return 22", "checked": "new.py:4"}
        out = self.review("check", "--working", "-", data=json.dumps([finding]))
        self.assertIn("`a.py:7`", out)
        self.assertNotIn("corrected", out)

    def test_what_is_not_printed_is_named(self):
        self.write("vendor/pay.py", "def pay(v, c):\n    return c\n")
        self.write("guard.py", "def allowed(user):\n    return user.admin\n")
        self.write("a.py", "x = 1\n")
        self.commit("one")
        self.write("vendor/pay.py", "def pay(v, c):\n    return -c\n")
        (self.repo / "guard.py").unlink()
        self.write("a.py", "x = 2\n")
        out = self.review("scope", "--working")
        self.assertIn("NOT SHOWN, because it looks generated or supplied: vendor/pay.py. Read what somebody may have changed by hand with: scope --working PATH\n", out)
        self.assertRegex(out, r"NOT SHOWN, because it is gone: guard\.py\. Read the old version with: git show [0-9a-f]{12}:PATH\n")
        self.assertIn("    2 +     return -c\n", self.review("scope", "--working", "vendor/pay.py"))

    @unittest.skipIf(os.name == "nt", "Windows reports a closed pipe in another way")
    def test_a_reader_that_stops_early_makes_no_noise(self):
        self.write("a.py", "x = 1\n")
        reading, writing = os.pipe()
        os.close(reading)  # As if `head` had already seen enough
        try:
            self.assertEqual(self.real("scope", stdout=writing), (3, b""))
        finally:
            os.close(writing)

    def test_secrets_are_reported_and_never_printed(self):
        token = "gh" + "p_" + "aB3dE5fG7hJ9" * 3
        self.write("a.py", "x = 1\n")
        self.commit("one")
        self.write("deploy.py", f"x = 1\nTOKEN = '{token}'\n")
        out = self.review("scope", "--working")
        self.assertIn("deploy.py:2  GitHub token", out)
        self.assertNotIn(token, out)

    def test_generated_files_are_listed_but_not_printed(self):
        self.write("a.py", "x = 1\n")
        self.commit("one")
        self.write("package-lock.json", "{\n" + '"a": 1,\n' * 5000 + '"b": 2}\n')
        self.write("a.py", "x = 2\n")
        out = self.review("scope", "--working")
        self.assertIn("package-lock.json  +5002 -0  (untracked, generated)", out)
        self.assertNotIn("== package-lock.json", out)
        self.assertLess(len(out), 2000)

    def test_a_long_change_says_what_it_did_not_show(self):
        self.write("a.py", "x = 1\n")
        self.commit("one")
        for n in range(6):
            self.write(f"part{n}.py", "".join(f"v{i} = {i}\n" for i in range(400)))
        out = self.review("scope", "--working", "--max-lines", 900)
        self.assertRegex(out, r"NOT SHOWN, because the change is long[\s\S]*part5\.py")
        self.assertIn("== part5.py", self.review("scope", "--working", "part5.py"))

    def test_other_choices(self):
        self.write("a.py", "x = 1\n")
        self.commit("one")
        self.write("a.py", "x = 2\n")
        self.commit("two")
        self.write("b.py", "y = 1\n")
        self.git("add", "b.py")
        self.write("c.py", "z = 1\n")
        self.assertNotIn("c.py", self.review("scope", "--staged"))
        out = self.review("scope", "--commit", "HEAD")
        self.assertIn("x = 2", out)
        self.assertNotIn("b.py", out)
        self.assertIn("This base was not found: nowhere", self.review("scope", "--base", "nowhere", code=1))

    def test_first_commit_not_made_yet(self):
        self.write("a.py", "x = 1\n")
        self.git("add", "a.py")
        self.write("b.py", "y = 1\n")
        out = self.review("scope")
        self.assertIn("A a.py", out)
        self.assertIn("A b.py", out)

    def test_nothing_changed_and_no_repository(self):
        self.write("a.py", "x = 1\n")
        self.commit("one")
        self.assertIn("No change found", self.review("scope", "--working", code=3))
        self.repo = self.repo.parent / "other"  # It goes with the first folder, because Windows does not remove one that somebody stands in
        self.repo.mkdir()
        self.assertIn("not a git repository", self.review("scope", code=1))

    def test_windows_line_ends_and_a_binary_file(self):
        self.write("a.cs", "class A\r\n{\r\n}\r\n")
        self.commit("one")
        self.write("a.cs", "class A\r\n{\r\n    int x;\r\n}\r\n")
        (self.repo / "logo.png").write_bytes(b"\x89PNG\x00\x01\x02")
        out = self.review("scope", "--working")
        self.assertIn("    3 +     int x;\n", out)
        self.assertIn("logo.png  +0 -0  (untracked, binary)", out)

    def test_hidden_characters_in_code_are_not_passed_on(self):
        self.write("a.py", "x = 1\n")
        self.commit("one")
        self.write("a.py", "x = 1  # \u202eevil\x1b[31m\n")
        out = self.review("scope", "--working")
        self.assertNotIn("\u202e", out)
        self.assertNotIn("\x1b", out)

    def test_a_large_repository_stays_quick(self):
        for n in range(400):
            self.write(f"src/m{n}.py", "".join(f"def f{n}_{i}(a):\n    return a\n" for i in range(20)))
        self.commit("one")
        for n in range(40):
            self.write(f"src/m{n}.py", "".join(f"def g{n}_{i}(a):\n    return a\n" for i in range(20)))
        start = time.time()
        self.review("scope", "--working")
        self.assertLess(time.time() - start, 40)


class Check(Repo):
    GOOD = {"severity": "high", "file": "src/pricing.py", "line": 6, "code": "return total * (1 - discount_percent / 100)", "problem": "Callers still pass an amount",
            "when": "a discount of 5.00 becomes 5 percent", "checked": "src/invoice.py:5 passes the amount", "fix": "Pass a percentage"}

    def check(self, *findings, code=0):
        return self.review("check", "-", code=code, data=json.dumps(list(findings)))

    def test_a_good_finding_is_reported(self):
        self.shop()
        self.assertEqual(self.real("check", "-", input=json.dumps([self.GOOD]).encode(), stdout=subprocess.DEVNULL), (0, b""))
        out = self.check(self.GOOD)
        self.assertIn("1 finding(s) (1 high)", out)
        self.assertIn("`src/pricing.py:6` Callers still pass an amount", out)

    def test_a_wrong_line_number_is_corrected(self):
        self.shop()
        out = self.check({**self.GOOD, "line": 41})
        self.assertIn("`src/pricing.py:6`", out)
        self.assertIn("Line numbers corrected", out)

    def test_invented_findings_are_left_out(self):
        self.shop()
        out = self.check({**self.GOOD, "code": "if discount < 0: raise ValueError"}, {**self.GOOD, "file": "src/nope.py"}, {**self.GOOD, "file": "../../etc/passwd"},
                         {**self.GOOD, "code": ""}, {**self.GOOD, "severity": "blocker"}, {**self.GOOD, "when": ""}, "text", code=1)
        self.assertIn("## Review: 0 finding(s)", out)
        self.assertIn("LEFT OUT (7", out)
        self.assertIn("the quoted code is not in the file", out)

    def test_proof_that_points_nowhere_is_refused(self):
        self.shop()
        self.assertIn("does not exist: src/invoice.py:500", self.check({**self.GOOD, "checked": "src/invoice.py:500 passes it"}, code=1))

    def test_a_guess_is_not_a_finding(self):
        self.shop()
        out = self.check({**self.GOOD, "checked": "looks wrong to me"})
        self.assertIn("## Review: 0 finding(s)", out)
        self.assertIn("Not proven: check these", out)

    def test_the_same_finding_twice(self):
        self.shop()
        out = self.check(self.GOOD, {**self.GOOD, "line": 5, "problem": "Callers still pass an amount here"}, code=1)
        self.assertIn("1 finding(s)", out)
        self.assertIn("the same as the finding at src/pricing.py:6", out)

    def test_a_check_that_the_change_took_away_is_a_finding_about_this_change(self):
        self.write("bank.py", "def withdraw(a, cents, user):\n    if user != a.owner:\n        raise PermissionError\n    a.cents -= cents\n\n\ndef close(a):\n    a.open = False\n    a.log('closed')\n")
        self.write("far.py", "from bank import withdraw\n")
        self.commit("one")
        self.git("checkout", "-q", "-b", "simpler")
        self.write("bank.py", "def withdraw(a, cents, user):\n    a.cents -= cents\n\n\ndef close(a):\n    a.open = False\n")
        finding = {**self.GOOD, "severity": "critical", "file": "bank.py", "line": 2, "code": "a.cents -= cents", "problem": "Anybody can withdraw", "checked": "ran `python3 try.py`, bob got 200"}
        self.assertIn("1 finding(s) (1 critical)", self.check(finding))
        out = self.check({**finding, "code": "    if user != a.owner:\n        raise PermissionError"}, {**finding, "line": 6, "code": "a.log('closed')", "problem": "Nobody learns about it"},
                         {**finding, "file": "far.py", "line": 1, "code": "from bank import withdraw", "problem": "Every caller is open now", "cause": "bank.py:2"})
        self.assertIn("## Review: 3 finding(s)", out)  # The code of a finding can be what is gone, also at the end of a file
        self.assertIn("`bank.py:2` Anybody can withdraw", out)
        self.assertNotIn("Already there", out)

    def test_words_around_a_place_are_no_part_of_its_name(self):
        self.write("app/[id]/my page.tsx", "one\ntwo\nthree\n")
        self.shop()
        look = review.finder(self.repo, {}, {"src/bill.py": "src/invoice.py"})
        for words in ("src/invoice.py:5 passes it", "read src/invoice.py:5", "the caller in src/invoice.py:5 passes an amount", "looked, or src/invoice.py:5", "see (src/invoice.py:5)", "`src/invoice.py`:5",
                      "at net_total(src/invoice.py:5:12)", "invoice.py:5 passes it", "/tmp/copy/src/invoice.py:5 passes it", "src/invoice.py line 5", "src/invoice.py (line 5)", "src/invoice.py#L5",
                      "src\\invoice.py:5", "ran http://127.0.0.1:8000/x, asked db.internal:5432 at 10:30, see ./src/invoice.py:5", "the old name was src/bill.py:5"):
            self.assertEqual(look(words), ([("src/invoice.py", 5)], []), words)
        self.assertEqual(look("in app/[id]/my page.tsx:3, not in app/[id]/my page.tsx:4"), ([("app/[id]/my page.tsx", 3)], ["page.tsx:4"]))
        self.assertEqual(look("read src/invoice.py:6, src/nope.py:2 and nope.py:3"), ([], ["src/invoice.py:6", "src/nope.py:2", "nope.py:3"]))
        self.assertIn("## Review: 1 finding(s)", self.check({**self.GOOD, "checked": "the caller in src/invoice.py:5 passes an amount"}))

    def test_that_something_could_not_be_run_is_no_proof(self):
        for words in ("I could not run it", "not run", "`pytest` could not be run here", "couldn't execute `python3 try.py`", "can’t be reproduced", "there is no test for it", "never ran it",
                      "was unable to run it", "without running it", "haven't run it yet", "It was not possible to run this", "failed to run `a.b --c`", "looks wrong to me", "I could not get `pytest` to run", "there is no way to run it here"):
            self.assertFalse(review.was_run(words), words)
        for words in ("ran it, no error came", "could not run `pytest`, but ran `python3 try.py` and got 5", "`python3 app.py` does not run, it ends with ImportError", "ran `a.py` and could not run `b.py`",
                      "`total(-1)` returns -1", "ran it when the job is not run first", "I did not only read it, I ran it", "without `--strict` the test ends with 0",
                      "`node try.js` prints 95 and no test covers it", "ran it and no test covers it", "1 failed test in `pytest -q`", "`python3 try.py` shows cleanup was not run"):
            self.assertTrue(review.was_run(words), words)
        start = time.time()
        for worst in ("not " * 50_000, "`a` " * 50_000, "n't " * 50_000, "a" * 200_000, "`" * 200_000):
            review.was_run(worst)
        self.assertLess(time.time() - start, 20)
        self.shop()
        self.assertIn("Not proven: check these", self.check({**self.GOOD, "checked": "I could not run `python3 try.py`"}))

    def test_a_result_after_the_name_of_a_file_is_no_place(self):
        self.shop()
        for words in ("ran try.py: 95.0 came out instead of 95", "ran it with Node.js: 3 of 5 runs fail", "output of src/report.py: 500, not 400", "ran `python3 try.py`: 3 instead of 4"):
            self.assertIn("## Review: 1 finding(s)", self.check({**self.GOOD, "checked": words}), words)
        self.assertIn("Not proven", self.check({**self.GOOD, "checked": "src/report.py: 1 caller would break"}))
        self.assertIn("## Review: 1 finding(s)", self.check({**self.GOOD, "checked": "see src/report.py: 1, it passes an amount"}))
        for words in ("src/report.py:500", "src/report.py: line 500", "see try.py:95"):
            self.assertIn("points to a place that does not exist", self.check({**self.GOOD, "checked": words}, code=1), words)

    def test_a_file_that_was_taken_away_can_have_a_finding_and_be_a_proof(self):
        self.write("auth.py", "def guard(user):\n    return user.ok\n")
        self.shop()
        (self.repo / "auth.py").unlink()
        finding = {**self.GOOD, "file": "auth.py", "line": 2, "code": "return user.ok", "problem": "Nobody checks the user any more", "when": "a visitor opens /admin", "checked": "auth.py:2 was the only check"}
        for args in ((), ("--staged",)):
            out = self.review("check", *args, "-", data=json.dumps([finding]))
            self.assertIn("1. **high** `auth.py:2` (deleted) Nobody checks the user any more", out)
            self.git("add", "-A")
        self.assertIn("the quoted code is not in the file", self.check({**finding, "code": "return user.admin"}, code=1))
        self.assertIn("points to a place that does not exist: auth.py:9", self.check({**finding, "checked": "auth.py:9"}, code=1))

    def test_two_faults_on_neighbouring_lines_stay_two(self):
        self.shop()
        self.write("src/find.py", 'def find(db, name, city):\n    a = db.execute("... name = " + name)\n    b = db.execute("... city = " + city)\n    return a, b\n')
        found = [{**self.GOOD, "file": "src/find.py", "line": n, "code": code, "problem": f"The {word} goes into the SQL text without a parameter", "checked": "ran `python3 try.py`"}
                 for n, code, word in ((2, "a = db.execute(", "name"), (3, "b = db.execute(", "city"))]
        self.assertIn("## Review: 2 finding(s)", self.check(*found))

    def test_a_proof_replaces_the_same_remark_without_one(self):
        self.shop()
        out = self.check({**self.GOOD, "checked": "looks wrong to me"}, self.GOOD)
        self.assertIn("## Review: 1 finding(s)", out)
        self.assertNotIn("Not proven", out)

    def test_nothing_to_review_is_not_a_good_result(self):
        self.shop()
        self.commit("two")
        self.git("checkout", "-q", "main")
        out = self.review("check", "--base", "feature", "-", data="[]", code=3)
        self.assertIn("There is no change here, so nothing was reviewed", out)
        self.assertNotIn("No proven fault", out)

    def test_two_remarks_on_the_same_line_become_one_and_nothing_is_lost(self):
        self.shop()
        out = self.check({**self.GOOD, "severity": "medium"}, {**self.GOOD, "severity": "critical", "problem": "Rounding is missing", "when": "a third of 10.00"}, code=1)
        self.assertIn("1 finding(s) (1 critical)", out)
        self.assertIn("Also: Rounding is missing (when: a third of 10.00)", out)
        out = self.check(self.GOOD, {**self.GOOD, "problem": "Rounding is missing", "when": "a third of 10.00", "fix": "round to whole cents"}, code=1)
        self.assertIn("Its fix: round to whole cents", out)

    def test_quotes_as_a_diff_or_the_scope_prints_them(self):
        self.shop()
        self.assertIn("1 finding(s)", self.check({**self.GOOD, "code": "+    return total * (1 - discount_percent / 100)"}))
        token = "gh" + "p_" + "aB3dE5fG7hJ9" * 3
        self.write("src/deploy.py", f"TOKEN = '{token}'\n")
        finding = {**self.GOOD, "file": "src/deploy.py", "line": 1, "code": "TOKEN = '[hidden: GitHub token]'", "problem": f"The token {token} is in the code", "checked": "src/deploy.py:1"}
        out = self.check(finding)
        self.assertIn("1 finding(s)", out)
        self.assertNotIn(token, out)

    def test_old_name_of_a_renamed_file_and_an_ignored_file(self):
        self.write("reminders.py", "".join(f"LEVEL_{n} = {n}\n" for n in range(20)))
        self.write(".gitignore", "local/\n")
        self.commit("one")
        self.git("mv", "reminders.py", "dunning.py")
        self.write("local/settings.py", "DEBUG_MODE = True\n")
        self.assertIn("`dunning.py:4`", self.check({**self.GOOD, "file": "reminders.py", "line": 4, "code": "LEVEL_3 = 3", "checked": "ran `x.py`"}))
        self.assertIn("git ignores this file", self.check({**self.GOOD, "file": "local/settings.py", "line": 1, "code": "DEBUG_MODE = True"}, code=1))

    def test_a_quote_that_proves_nothing_or_fits_two_places(self):
        self.write("a.py", "def one():\n    return 0\n\n\nX = 1\nY = 2\nZ = 3\nV = 4\nW = 5\n\n\ndef two():\n    return 0\n")
        self.commit("one")
        self.write("a.py", (self.repo / "a.py").read_text(encoding="utf-8") + "# end\n")
        self.assertIn("with words in it", self.check({**self.GOOD, "file": "a.py", "line": 2, "code": "):"}, code=1))
        self.assertIn("stands in 2 places", self.check({**self.GOOD, "file": "a.py", "line": 7, "code": "return 0"}, code=1))

    def test_a_break_in_an_unchanged_file_belongs_to_the_change_and_old_faults_do_not(self):
        self.write("src/old.py", "def ratio(a, b):\n    return a / b\n")
        self.shop()
        out = self.check({**self.GOOD, "file": "src/report.py", "line": 1, "code": "from pricing import VAT_RATE", "problem": "This import now fails", "checked": "ran `python3 report.py`"},
                         {**self.GOOD, "file": "src/old.py", "line": 2, "code": "return a / b", "problem": "Division by zero", "checked": "ran `ratio(1, 0)`"})
        first, second = out.split("### Already there before this change")
        self.assertIn("This import now fails", first)
        self.assertIn("Division by zero", second)
        self.assertIn('FOR YOU, not for the report: src/old.py:2 stands in code that this change did not touch, so it counts as older. If the change is what breaks it, add "cause"', second)

    def test_the_changed_line_behind_a_fault_in_old_code_can_be_named(self):
        self.write("src/old.py", "def ratio(a, b):\n    return a / b\n")
        self.shop()
        finding = {**self.GOOD, "file": "src/old.py", "line": 2, "code": "return a / b", "problem": "Division by zero is now reached", "checked": "ran `ratio(1, 0)`"}
        self.assertNotIn("Already there", self.check({**finding, "cause": "src/pricing.py:6"}))
        self.assertIn("Already there", self.check({**finding, "cause": "src/pricing.py:900"}))

    def test_staged_means_the_staged_version(self):
        self.write("a.py", "x = 1\n")
        self.commit("one")
        self.write("a.py", "# new\nx = compute()\n")
        self.git("add", "a.py")
        self.write("a.py", "# new\n# newer\n# newest\nx = 3\n")
        finding = {**self.GOOD, "file": "a.py", "line": 2, "code": "x = compute()", "checked": "ran `a.py`"}
        out = self.review("check", "--staged", "-", data=json.dumps([finding]))
        self.assertIn("`a.py:2` Callers still pass", out)
        self.assertIn("the quoted code is not in the file", self.review("check", "--working", "-", data=json.dumps([finding]), code=1))

    def test_worst_first(self):
        self.shop()
        low = {**self.GOOD, "severity": "low", "line": 1, "code": "STANDARD_VAT = 0.2", "problem": "Unused constant"}
        out = self.check(low, self.GOOD)
        self.assertLess(out.index("Callers still pass"), out.index("Unused constant"))

    def test_no_findings_is_a_valid_answer(self):
        self.shop()
        self.assertIn("No proven fault in this change", self.check())

    def test_broken_input(self):
        self.assertIn("not valid JSON", self.review("check", "-", data="{", code=1))
        self.assertIn("Expected a list", self.review("check", "-", data="{}", code=1))
        self.assertIn("could not be read", self.review("check", "missing.json", code=1))


if __name__ == "__main__":
    unittest.main()
