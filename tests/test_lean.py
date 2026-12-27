"""beast-lean: less code is counted, and a check that went missing with it is called out."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.update(GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="maintenance.auto", GIT_CONFIG_VALUE_0="false",  # Or a new Git still tidies up while a test deletes its folder
                  GIT_CONFIG_KEY_1="commit.gpgsign", GIT_CONFIG_VALUE_1="false")  # Or every commit asks a user who signs for a password
ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "beast-lean" / "scripts" / "lean.py"

UPLOAD = '''import os


def save_upload(name, data, folder):
    if not name or "/" in name:
        raise ValueError("bad name")
    if len(data) > 5_000_000:
        raise ValueError("too large")
    try:
        with open(os.path.join(folder, name), "wb") as f:
            f.write(data)
    except OSError as e:
        logger.error("upload failed: %s", e)
        raise
    return name
'''


class Repo(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name).resolve() / "my repo é"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "T")
        self.git("config", "user.email", "t@example.com")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, text=True, encoding="utf-8").stdout

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "work")

    def lean(self, *args, code=0):
        r = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], cwd=self.repo, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                           capture_output=True, text=True, encoding="utf-8")
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn(r.returncode, (0, 1) if code is None else (code,), r.stdout + r.stderr)
        return r.stdout + r.stderr


class Measure(Repo):
    def test_a_simplification_that_drops_the_checks_is_called_out(self):
        self.write("upload.py", UPLOAD)
        self.commit()
        self.write("upload.py", 'import os\n\n\ndef save_upload(name, data, folder):\n    open(os.path.join(folder, name), "wb").write(data)\n    return name\n')
        out = self.lean("measure", "--working", code=1)
        self.assertIn("REMOVED CHECKS", out)
        self.assertIn('raise ValueError("bad name")', out)
        self.assertIn("len(data) > 5_000_000", out)
        self.assertIn("logger.error", out)

    def test_moving_or_rewording_a_check_is_no_loss(self):
        self.write("upload.py", UPLOAD)
        self.commit()
        self.write("upload.py", UPLOAD.replace('    if not name or "/" in name:\n        raise ValueError("bad name")\n', "    check_name(name)\n"))
        self.write("names.py", 'def check_name(name):\n    if not name or "/" in name:\n        raise ValueError("bad name")\n')
        self.assertNotIn("REMOVED CHECKS", self.lean("measure", "--working"))
        self.write("upload.py", UPLOAD.replace("5_000_000", "9_000_000"))
        self.assertNotIn("REMOVED CHECKS", self.lean("measure", "--working"))

    REFUND = ("def refund(o, cents):\n    if cents > o.paid:\n        raise ValueError(\"more than was paid\")\n    if not o.open:\n        raise ValueError(\"order is closed\")\n    o.paid -= cents\n\n\n"
              "def note(o, text):\n    o.notes.append(text)\n")

    def lost(self, before, after, name="orders.py"):
        """What `measure` names as removed after this change of a file."""
        self.write(name, before)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "before")
        self.write(name, after)
        out = self.lean("measure", "--working", code=None)
        return [line.strip() for line in out.split("REMOVED CHECKS. Each needs a reason, or it comes back\n")[1].splitlines()] if "REMOVED CHECKS" in out else []

    def test_a_new_check_in_another_function_does_not_hide_a_lost_one(self):
        after = self.REFUND.replace('    if cents > o.paid:\n        raise ValueError("more than was paid")\n', "").replace("    o.notes", '    if not text:\n        raise ValueError("the note is empty")\n    o.notes')
        self.assertEqual(self.lost(self.REFUND, after), ['error handling: orders.py, in refund: raise ValueError("more than was paid")'])

    def test_of_two_checks_the_one_that_is_gone_is_named_and_not_the_reworded_one(self):
        for new in ('raise ValueError("this order is closed")', 'raise ValueError(\n            "order is closed"\n        )'):
            after = self.REFUND.replace('    if cents > o.paid:\n        raise ValueError("more than was paid")\n', "").replace('raise ValueError("order is closed")', new)
            self.assertEqual(self.lost(self.REFUND, after), ['error handling: orders.py, in refund: raise ValueError("more than was paid")'], new)

    def test_a_common_line_elsewhere_does_not_stand_for_a_lost_one(self):
        """In Go every function has `if err != nil`."""
        load = "package a\n\nfunc load(p string) ([]byte, error) {\n\tdata, err := os.ReadFile(p)\n\tif err != nil {\n\t\treturn nil, err\n\t}\n\treturn data, nil\n}\n"
        save = "\nfunc save(p string, d []byte) error {\n\terr := os.WriteFile(p, d, 0600)\n\tif err != nil {\n\t\treturn err\n\t}\n\treturn nil\n}\n"
        after = load.replace("data, err :=", "data, _ :=").replace("\tif err != nil {\n\t\treturn nil, err\n\t}\n", "") + save
        self.assertEqual(self.lost(load, after, "a.go"), ["error handling: a.go, in load: if err != nil {"])

    def test_a_check_that_moved_or_got_other_words_or_other_line_breaks_is_not_lost(self):
        helper = "def check_open(order):\n    if not order.open:\n        raise ValueError(\"order is closed\")\n\n\n"
        for name, after in (("moved into a function of its own", helper + self.REFUND.replace('    if not o.open:\n        raise ValueError("order is closed")\n', "    check_open(o)\n")),
                            ("over several lines", self.REFUND.replace('raise ValueError("more than was paid")', 'raise ValueError(\n            "more than was paid"\n        )')),
                            ("another name for the function", self.REFUND.replace("def refund", "def pay_back")),
                            ("another name", self.REFUND.replace("not o.open", "not order.open").replace("def refund(o", "def refund(order")),
                            ("another place in the file", self.REFUND.split("def note")[0].join(["def note" + self.REFUND.split("def note")[1] + "\n\n", ""]))):
            with self.subTest(name):
                self.assertEqual(self.lost(self.REFUND, after), [])

    COPY = "import subprocess\n\n\ndef read(root, name):\n    done = subprocess.run(['git', 'show', name], cwd=root, capture_output=True, timeout=60)\n    if done.returncode:\n        raise ValueError(f'%s: could not read {name}')\n    return done.stdout\n"

    def test_two_copies_that_became_one_shared_function_have_lost_nothing(self):
        for name in ("zip", "site"):
            self.write(f"{name}.py", self.COPY % name + f"\n\nprint(read('.', '{name}'))\n")
        self.commit()
        for name in ("zip", "site"):
            self.write(f"{name}.py", f"from common import read\n\nprint(read('.', '{name}'))\n")
        self.write("common.py", self.COPY.replace("def read(root, name)", "def read(root, name, prog='build')").replace("%s", "{prog}"))
        self.assertNotIn("REMOVED CHECKS", self.lean("measure", "--working"))
        self.write("common.py", "\n".join(line for line in (self.repo / "common.py").read_text(encoding="utf-8").split("\n") if "returncode" not in line and "raise" not in line))
        self.assertEqual(self.lean("measure", "--working", code=1).count("could not read"), 2, "one for each copy")

    def test_a_second_copy_that_went_while_the_first_one_stays_has_lost_nothing(self):
        for name in ("a", "b"):
            self.write(f"{name}.py", self.COPY % "git" + f"\n\ndef total_{name}(items):\n    if not items:\n        raise ValueError('no items')\n    return sum(items)\n")
        self.commit()
        rest = (self.repo / "b.py").read_text(encoding="utf-8").split("\n\n\n")[-1]
        self.write("b.py", "from a import read\n\n\n" + rest)
        self.assertNotIn("REMOVED CHECKS", self.lean("measure", "--working"))
        self.write("b.py", "from a import read\n\n\ndef total_b(items):\n    return sum(items)\n")
        self.assertIn("in total_b: raise ValueError('no items')", self.lean("measure", "--working", code=1))
        self.write("b.py", (self.COPY % "git").replace("    if done.returncode:\n        raise ValueError(f'git: could not read {name}')\n", "") + "\n\n" + rest)
        self.assertIn("in read: raise ValueError(f'git: could not read {name}')", self.lean("measure", "--working", code=1))

    def test_prose_and_tables_hold_no_checks(self):
        for name, text in (("SKILL.md.tmpl", "Permissions are required.\nValidate the input. A timeout must be set.\n"), ("rules.csv", "1,Trust & Authority,required,accessibility\n2,Forms,validate,role\n")):
            self.assertEqual(self.lost(text + "one\n", "one\n", name), [], name)

    def test_the_encoding_of_a_file_is_no_security_check(self):
        before = "def load(p, x):\n    text = p.read_text(encoding='utf-8')\n    data = text.encode('utf-8')\n    return data\n"
        self.assertEqual(self.lost(before, "def load(p, x):\n    return p.read_bytes()\n"), [])
        self.assertEqual(self.lost("const a = read(p, { encoding: 'utf8' });\nlet b = 1;\n", "let b = 1;\n", "a.js"), [])
        self.assertEqual(self.lost("const a = encodeURIComponent(p);\nlet b = 1;\n", "let b = 1;\n", "b.js"), ["security check: b.js: const a = encodeURIComponent(p);"])

    @unittest.skipIf(os.name == "nt", "links and names")
    def test_every_file_is_compared_with_its_own_old_version(self):
        """Among them names that git quotes, a rename, a file that became a link, and one that went."""
        names = ["a b.py", "é.py", 'quo"te.py', "tab\there.py", "old name.py", "link.py", "gone.py", "zz.py"]
        for name in names:
            self.write(name, f"def total(items):\n    if not items:\n        raise ValueError('no items in {names.index(name)}')\n    return sum(items)\n" + "x = 1\n" * 20)
        self.commit()
        for name in names:
            self.write(name, "def total(items):\n    return sum(items)\n" + "x = 1\n" * 20)
        for name in ("link.py", "gone.py"):
            (self.repo / name).unlink()
        os.symlink("zz.py", self.repo / "link.py")
        self.git("mv", "old name.py", "new name.py")
        out = self.lean("measure", "--working", code=1)
        for number, name in enumerate(names):
            self.assertRegex(out, rf"error handling: [^:]+, in total: raise ValueError\('no items in {number}'\)", name)

    def test_a_note_behind_a_line_does_not_matter(self):
        before = "def load(p):\n    f = open(p)\n    try:\n        return f.read()\n    finally:  # noqa: B012\n        f.close()\n"
        self.assertEqual(self.lost(before, before.replace("  # noqa: B012", "  # Windows needs it").replace("return f.read()", "return f.read().strip()")), [])

    def test_a_text_about_checks_is_no_check(self):
        before = 'def total(items):\n    """Adds up.\n\n    Raises ValueError if an item is not valid.\n    A timeout is required.\n    """\n    return sum(items)\n'
        self.assertEqual(self.lost(before, "def total(items):\n    return sum(items)\n"), [])
        self.assertEqual(self.lost("/*\n assert that the token is valid\n */\nlet a = 1;\n", "let a = 1;\n", "a.js"), [])

    def test_accessibility_and_security_in_other_languages(self):
        self.write("form.html", '<label for="a">Name</label>\n<img src="x.png" alt="Logo">\n')
        self.write("Api.cs", "[Authorize(Roles = \"Admin\")]\npublic class Api {\n}\n")
        self.commit()
        self.write("form.html", '<img src="x.png">\n')
        self.write("Api.cs", "public class Api {\n}\n")
        out = self.lean("measure", "--working", code=1)
        self.assertIn("accessibility: form.html", out)
        self.assertIn("security check: Api.cs: [Authorize", out)

    def test_new_packages_in_every_common_file(self):
        self.write("package.json", '{"dependencies": {"left": "1"}}\n')
        self.write("requirements.txt", "requests==2.0\n")
        self.write("pyproject.toml", '[project]\nname = "x"\ndependencies = [\n  "httpx>=0.2",\n]\n')
        self.write("src/App.csproj", '<Project>\n<PackageReference Include="Serilog" Version="3.0.0" />\n</Project>\n')
        self.write("go.mod", "module example.com/a\n\nrequire (\n\tgithub.com/a/b v1.0.0\n)\n")
        self.write("Cargo.toml", '[package]\nname = "x"\n[dependencies]\nserde = "1"\n')
        self.commit()
        self.write("package.json", '{"dependencies": {"left": "1", "date-kit": "2"}, "devDependencies": {"lint-kit": "1"}}\n')
        self.write("requirements.txt", "requests==2.0\n# note\npandas>=2\n")
        self.write("pyproject.toml", '[project]\nname = "x"\ndependencies = [\n  "httpx>=0.2",\n  "tenacity",\n]\n')
        self.write("src/App.csproj", '<Project>\n<PackageReference Include="Serilog" Version="3.0.0" />\n<PackageReference Include="Polly" Version="8.0.0" />\n</Project>\n')
        self.write("go.mod", "module example.com/a\n\nrequire (\n\tgithub.com/a/b v1.0.0\n\tgithub.com/c/d v2.0.0\n)\n")
        self.write("Cargo.toml", '[package]\nname = "x"\n[dependencies]\nserde = "1"\ntokio = { version = "1" }\n')
        out = self.lean("measure", "--working")
        for name in ("date-kit in package.json", "lint-kit in package.json", "pandas in requirements.txt", "tenacity in pyproject.toml", "Polly in src/App.csproj", "github.com/c/d in go.mod", "tokio in Cargo.toml"):
            self.assertIn(name, out)
        for name in ("left in", "requests in", "httpx in", "Serilog in", "serde in"):
            self.assertNotIn("  " + name, out)

    def test_names_used_never_once_or_only_by_tests(self):
        self.write("app.py", "x = 1\n")
        self.commit()
        self.write("helpers.py", "def used_a_lot(a):\n    return a\n\n\ndef used_once(a):\n    return a\n\n\ndef never_used(a):\n    return a\n\n\ndef only_tested(a):\n    return a\n")
        self.write("app.py", "from helpers import used_a_lot, used_once\n\nprint(used_a_lot(1))\nprint(used_a_lot(2))\nprint(used_once(3))\n")
        self.write("tests/test_h.py", "from helpers import only_tested\n\nassert only_tested(1)\n")
        out = self.lean("measure", "--working")
        self.assertRegex(out, r"NOT USED ANYWHERE[^\n]*\n  never_used \(helpers.py:9\)\n")
        self.assertRegex(out, r"USED ONLY BY TESTS\n  only_tested")
        self.assertRegex(out, r"USED ONCE[^\n]*\n  used_once \(helpers.py:5, used at app.py:5\)")
        self.assertNotIn("used_a_lot (", out)

    def test_two_uses_in_one_line_are_two_and_a_comment_is_none(self):
        self.write("a.py", "x = 1\n")
        self.commit()
        self.write("a.py", "def euro(cents):\n    return cents / 100\n\n\ndef gram(x):\n    return x\n\n\n# gram is not in use yet\nprint(euro(1), euro(2))\n")
        out = self.lean("measure", "--working")
        self.assertNotIn("USED ONCE", out)
        self.assertRegex(out, r"NOT USED ANYWHERE[^\n]*\n  gram \(a.py:5\)\n")

    def test_all_lines_of_a_longer_comment_are_counted_and_a_text_that_is_data_is_not(self):
        self.write("a.py", "x = 1\n")
        self.commit()
        self.write("a.py", 'def euro(c):\n    """Cents as text.\n\n    Two decimals, as the office\n    wants them on each form.\n    """\n    return c / 100\n\n\nPAGE = """\n# Title\n"""\n')
        self.write("b.js", "/* Cents\n   as text */\nconst files = glob('src/*.js');\nconst one = 1;\n")
        self.assertIn("code: +16 -1 in 2 file(s), 6 of the new lines are comments", self.lean("measure", "--working"))

    @unittest.skipIf(os.name == "nt", "pipes")
    def test_a_reader_that_stops_early_gets_no_error(self):
        self.write("a.py", "def total(items):\n    return sum(items)\n")
        child = subprocess.Popen([sys.executable, str(SCRIPT), "find", "total"], cwd=self.repo, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        child.stdout.close()  # As with `| head`
        self.assertEqual(child.stderr.read(), b"")
        child.stderr.close()
        self.assertEqual(child.wait(timeout=60), 3)

    def test_code_that_was_already_there(self):
        body = "    total = 0\n    for line in order['lines']:\n        price = line['price'] * line['quantity']\n        price -= line.get('discount', 0)\n        total += price\n    return round(total, 2)\n"
        self.write("invoice.py", "def invoice_total(order):\n" + body)
        self.commit()
        self.write("report.py", "def report_total(order):\n" + body)
        self.assertIn("report.py:2 is like invoice.py:2", self.lean("measure", "--working"))

    def test_counts_by_kind_and_the_base(self):
        self.write("a.py", "x = 1\n")
        self.commit()
        self.git("checkout", "-q", "-b", "feature")
        self.write("b.py", "# why\nb = 1\nc = 2\n")
        self.write("tests/test_b.py", "assert 1\n")
        self.write("package-lock.json", "{}\n" * 500)
        self.commit()
        self.write("README.md", "text\n")
        out = self.lean("measure")
        self.assertIn("SINCE main, uncommitted work included", out)
        self.assertIn("code: +3 -0 in 1 file(s), 1 of the new lines are comments", out)
        self.assertIn("test: +1 -0", out)
        self.assertIn("docs: +1 -0", out)
        self.assertIn("generated: +500 -0", out)
        self.assertIn("NEW CODE FILES: b.py (3)", out)

    def test_nothing_changed_and_no_repository(self):
        self.write("a.py", "x = 1\n")
        self.commit()
        self.assertIn("Nothing has changed", self.lean("measure", code=3))
        self.assertIn("This base was not found", self.lean("measure", "--base", "nowhere", code=1))
        with tempfile.TemporaryDirectory() as other:
            self.repo = Path(other)
            self.assertIn("not a git repository", self.lean("measure", code=1))

    def test_a_large_project_stays_quick(self):
        for n in range(300):
            self.write(f"src/m{n}.py", "".join(f"def f{n}_{i}(value):\n    return value + {i}\n" for i in range(60)))
        self.commit()
        for n in range(30):
            self.write(f"src/n{n}.py", "".join(f"def g{n}_{i}(value):\n    return value + {i}\n" for i in range(60)))
        start = time.time()
        self.lean("measure", "--working")
        self.assertLess(time.time() - start, 60)


class Find(Repo):
    def test_finds_a_helper_under_another_name_form(self):
        self.write("src/dates.ts", "export function formatShortDate(d: Date): string {\n  return d.toISOString().slice(0, 10)\n}\n")
        self.write("src/other.ts", "export const limit = 5\n")
        self.write("package.json", '{"dependencies": {"date-kit": "2"}}\n')
        self.commit()
        out = self.lean("find", "format", "date")
        self.assertIn("src/dates.ts:1  export function formatShortDate", out)
        self.assertIn("date-kit", out)
        self.assertNotIn("other.ts", out)

    def test_another_word_for_the_same_thing(self):
        self.write("stock.py", "def parse_day(text):\n    return text\n\n\ndef weigh(box):\n    return 1\n")
        self.commit()
        out = self.lean("find", "read", "date")
        self.assertIn("stock.py:1  def parse_day", out)
        self.assertNotIn("weigh", out.split("PACKAGES")[0].split("Then")[0])

    def test_scripts_in_bin_and_build_and_everyday_names_are_found_but_no_installed_packages(self):
        self.write("bin/dates.py", "def iso_date(d):\n    return d.isoformat()\n")
        self.write("target/dates.py", "def target_date(d):\n    return d\n")
        self.commit()
        self.write("build/dates.py", "def build_date(d):\n    return d\n")
        self.write("venv/lib/dates.py", "def their_date(d):\n    return d\n")
        self.write("report.py", "import os\n\f\ndef export(orders):\n    return orders\n")
        out = self.lean("find", "date")
        for name in ("bin/dates.py:1", "build/dates.py:1", "target/dates.py:1"):
            self.assertIn(f"- {name}  def ", out)
        self.assertNotIn("their_date", out)
        self.assertIn("- report.py:3  def export(orders):", self.lean("find", "export", "orders"))

    def test_without_git_a_large_folder_of_packages_does_not_hide_the_own_files(self):
        with tempfile.TemporaryDirectory() as other:
            self.repo = Path(other)
            for n in range(30):
                self.write(f".venv/lib/m{n}.py", "def their_date(d):\n    return d\n")
            self.write("tools/bin/dates.py", "def iso_date(d):\n    return d.isoformat()\n")
            out = self.lean("find", "date")
        self.assertIn("ALREADY HERE? (1 files read)\n- tools/bin/dates.py:1  def iso_date(d):", out)

    def test_nothing_there(self):
        self.write("a.py", "x = 1\n")
        self.commit()
        self.assertIn("nothing with such a name", self.lean("find", "convert", "currency", code=3))

    def test_an_untracked_file_counts(self):
        self.write("a.py", "x = 1\n")
        self.commit()
        self.write("retry_helper.py", "def retry_with_backoff(call):\n    return call()\n")
        self.assertIn("retry_helper.py:1", self.lean("find", "retry", "backoff"))


class Later(Repo):
    def commit_from(self, days):
        self.git("add", "-A")
        self.git("commit", "-qm", "work", "--date", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - days * 86400 - 60)))

    def test_place_and_age_of_all_that_was_postponed_and_what_does_not_say_when_to_come_back(self):
        self.write("shop/price.py", "def total(x):\n    return round(x)  # shortcut: whole euros only\n")
        self.commit_from(400)
        self.write("app.js", "// shortcut: one currency,\n// until a second country comes\nrun()\n/*\n * TODO(anna): show the tax\n */\n")
        self.commit_from(20)
        self.write("shop/price.py", "def total(x):\n    return round(x)  # shortcut: whole euros only\n\n\n# FIXME slow\n")
        self.assertEqual(self.lean("later"), "SHORTCUTS THAT DO NOT SAY WHEN TO COME BACK (1)\n- shop/price.py:2 (13 months)  whole euros only\n"
                         "SHORTCUTS WITH A DATE, A CONDITION OR A TICKET (1)\n- app.js:1 (2 weeks)  one currency, until a second country comes\n"
                         "TODO, FIXME AND HACK (2)\n- app.js:5 (2 weeks)  TODO (anna): show the tax\n- shop/price.py:5  FIXME slow\n"
                         "The oldest first in each list. No age for 1: not committed yet.\nNot looked at: documents, data, generated files, code of others.\n")
        self.assertNotIn("app.js", self.lean("later", "shop"))

    def test_a_date_that_has_passed_stands_first(self):
        self.write("a.py", "# shortcut: one tenant, until 2020-01\n# TODO remove after 2021-05-03: the old login\n# shortcut: no pages, back in 2999-01\n# TODO(2020-01-05) sort\n# shortcut: rates from 2020-01 only\n")
        out = self.lean("later")
        self.assertIn("THE DATE TO COME BACK HAS PASSED (2)\n- a.py:1  one tenant, until 2020-01\n- a.py:2  TODO remove after 2021-05-03: the old login\nSHORTCUTS WITH A DATE", out)
        self.assertIn("\nTODO, FIXME AND HACK (1)\n- a.py:4  TODO (2020-01-05) sort\n", out)
        self.assertIn("A TICKET (2)\n- a.py:3  no pages, back in 2999-01\n- a.py:5  rates", out)

    def test_comments_of_every_language_count(self):
        files = {"a.ts": "const x = 'it\\'s', y = /[`'\"]/\n/** @todo mark */\nconst z = `z`", "a.css": "a {}\n/* TODO: mark */", "a.sql": "select '--'\n-- TODO: mark", "a.html": "<p>it's</p>\n<!-- TODO: mark -->",
                 "a.sh": "echo \"${x#y}\" it's\ntrue # TODO: mark", "a.ps1": "$x = 1\n<# TODO: mark #>", "a.bat": "echo x\nREM TODO: mark", "a.vb": "x = \"'\"\n' TODO: mark", "a.php": "$x = '#';\n# TODO: mark",
                 "a.lua": "x = 1\n-- TODO: mark", "a.ini": "[x]\n; TODO: mark", "Dockerfile": "FROM x\n# TODO: mark", "a.vue": "<b>//</b>\n  // TODO: mark", "a.go": "s := `\\`\n// TODO: mark", "CMakeLists.txt": "project(x)\n# TODO: mark",
                 "b.py": "# Generated with Clau" + "de Code\n# TODO: mark"}
        for name, text in files.items():
            self.write(name, text + "\n")
        out = self.lean("later")
        for name in files:
            with self.subTest(name=name):
                self.assertIn(f"- {name}:2  TODO mark\n", out)

    def test_texts_documents_and_files_of_others_do_not_count(self):
        no = "# TODO: no\n"
        for name, text in {"a.py": f"x = '# TODO: no'\ny = '''\n{no}'''\n\n\ndef f():\n    \"\"\"TODO: no\"\"\"\n", "a.js": "f(`\n// TODO: no\n`, '// FIXME: no', /[`]/)\n", "a.sh": f"cat <<EOF\n{no}EOF\n",
                           "keys.yml": "# shortcut: ctrl+k\n# shortcut: F5\nshortcut: no\n", "list.py": "# The todo list of TODO.md, and shortcuts: none\n", "README.md": no, "specs/plan.md": no, "tests/fixtures/x.py": no, "third_party/x.py": no,
                           "made.py": "# Generated by a tool\n" + no, "client.ts": "// @generated\n// TODO: no\n", "packed.js": "// TODO: no\n" + "f();" * 3000}.items():
            self.write(name, text)
        self.assertEqual(self.lean("later", code=3), "Nothing is marked as postponed (5 files read).\n")

    def test_odd_files_without_git(self):
        with tempfile.TemporaryDirectory() as other:
            self.repo = Path(other)
            for name, data in {"picture.py": b"# TODO: no\0\1\2", "end.py": b"x = 1  # TODO: the last line", "win.py": b"a = 1\r\n# shortcut: one user,\r\n# until a second one comes\r\n", "old.py": "# TODO: café\n".encode("cp1252"),
                               "open.js": b"/* TODO: never closed", "empty.py": b"", "node_modules/x/a.js": b"// TODO: no\n"}.items():
                self.write(name, "")
                (self.repo / name).write_bytes(data)
            try:
                os.symlink("end.py", self.repo / "link.py")
                os.symlink("nowhere", self.repo / "gone.py")
            except OSError:
                pass  # Windows allows links only to some
            self.assertEqual(self.lean("later"), "SHORTCUTS WITH A DATE, A CONDITION OR A TICKET (1)\n- win.py:2  one user, until a second one comes\n"
                             "TODO, FIXME AND HACK (3)\n- end.py:1  TODO the last line\n- old.py:1  TODO café\n- open.js:1  TODO never closed\nNot looked at: documents, data, generated files, code of others.\n")
            self.assertEqual(self.lean("later", "nowhere", code=1), "This folder was not found: nowhere\n")

    def test_a_shortened_history_gives_no_wrong_age(self):
        self.write("a.py", "# TODO: old\n")
        self.commit_from(400)
        with tempfile.TemporaryDirectory() as other:
            self.git("clone", "-q", "--depth", "1", self.repo.as_uri(), other)
            self.repo = Path(other)
            self.assertIn("- a.py:1  TODO old\nNo age for 1: this copy has only the newest part of the history.\n", self.lean("later"))

    def test_no_program_that_the_settings_of_a_project_name_is_started(self):
        self.write("a.py", "# TODO: one\n")
        self.commit_from(3)
        self.write(".gitattributes", "*.py diff=evil filter=evil\n")
        for name in ("diff.evil.textconv", "filter.evil.clean"):
            self.git("config", name, "touch ran.txt; cat")
        self.assertIn("- a.py:1 (3 days)  TODO one\n", self.lean("later"))
        self.assertFalse((self.repo / "ran.txt").exists())

    def test_a_long_list_and_a_long_remark(self):
        self.write("a.py", "# TODO: one\n" * 40 + "# shortcut: " + "reads the whole file into memory and sorts it there " * 4 + "; read it in parts when a file has over a million rows\n")
        out = self.lean("later", "--top", 10)
        self.assertIn("- a.py:10  TODO one\n  and 30 more: --top 40 shows them all\n", out)
        self.assertRegex(out, r"- a.py:41  reads the whole .{50,70}\.\.\. read it in parts when a file has over a million rows\n")


class Copies(Repo):
    LOAD = "def load(path):\n    with open(path) as f:\n        text = f.read()\n    rows = text.split(';')\n    rows = [r.strip() for r in rows]\n    rows = [r for r in rows if r]\n    return sorted(rows)\n"
    LAST = "Only equal lines count. Left out: comments, imports, documents, data, generated files, code of others.\n"

    def steps(self, first, last):
        return "".join(f"step_{n} = work({n}, total)\n" for n in range(first, last))

    def test_each_passage_once_with_all_its_places_and_its_length(self):
        self.write("a.py", "x = 1\n\n\n" + self.LOAD + "\n\n" + self.steps(0, 6) + "y = 2\n" + self.steps(0, 6))
        self.write("src/b.py", "# How it is read\n" + self.LOAD.replace("    rows = text", "\n    # Parts\n    rows = text"))
        self.write("src/c.py", "class C:\n    z = 3\n" + "".join("    " + line for line in self.LOAD.splitlines(True)))
        self.assertEqual(self.lean("copies"), "EQUAL PASSAGES in 3 files, the most repeated lines first (2)\n- 7 lines, 3 times: a.py:4, src/{b.py:2, c.py:3}\n    def load(path):\n"
                         "- 6 lines, 2 times: a.py:13,20\n    step_0 = work(0, total)\n" + self.LAST)
        self.assertIn("- 9 lines, 2 times: src/{b.py:2, c.py:3}\n", self.lean("copies", "src"))  # With the blank line and the comment that b.py has in it

    def test_a_part_in_one_more_place_stands_with_the_larger_passage(self):
        for name, last in (("a.py", 20), ("b.py", 20), ("c.py", 8)):
            self.write(name, f"{name[0]} = 1\n" + self.steps(0, last) + f"{name[0]} = 2\n")
        self.assertIn("(1)\n- 20 lines, 2 times: a.py:2, b.py:2\n    step_0 = work(0, total)\n    parts of it also in c.py:2\n", self.lean("copies"))

    def test_whole_files_and_folders(self):
        for folder in ("one", "two", "in/three"):
            for n in range(3):
                self.write(f"{folder}/tool/m{n}.py", self.steps(n * 30, n * 30 + 29))
        self.write("a.py", self.LOAD)
        self.write("lib/b.py", self.LOAD)
        self.write("one/c.py", "c = 1\n" + self.steps(0, 7))
        self.write("lib/d.py", "d = 1\n" + self.steps(0, 7))
        self.assertEqual(self.lean("copies"), "EQUAL PASSAGES in 13 files, the most repeated lines first (2)\n- 3 whole files, 87 lines, 3 times: in/three/, one/, two/\n    tool/{m0.py, m1.py, m2.py}\n    parts of it also in lib/d.py:2\n"
                         "- the whole file, 7 lines, 2 times: a.py, lib/b.py\n    def load(path):\n" + self.LAST)

    def test_copies_in_tests_stand_apart(self):
        self.write("tests/test_a.py", self.steps(0, 9) + "a = 1\n" + self.steps(0, 9))
        self.assertTrue(self.lean("copies").startswith("ONLY IN TESTS, where a copy often does no harm (1)\n- 9 lines, 2 times: tests/test_a.py:1,11\n"))

    def test_what_is_equal_in_every_project_does_not_count(self):
        licence = "".join(f"# Line {n} of a licence that stands in every file\n" for n in range(12))
        picture = "".join(f"{'Ab3' * 25}{n}\n" for n in range(9))
        for n in "ab":
            self.write(f"{n}.py", f'{licence}"""{licence}"""\nfrom x import (\n' + "".join(f"    name_{k},\n" for k in range(9)) + f")\n{n} = 1\n")
            self.write(f"{n}.ts", "import {\n" + "".join(f"  name{k},\n" for k in range(9)) + f"}} from 'x'\n{'})' * 9}\n" + "}\n" * 9 + f"run('{n}')\n")
            self.write(f"{n}.html", f"<b>{n}</b>\n<img src='data:\n{picture}'>\n")
            self.write(f"{n}.go", "// Code generated by x. DO NOT EDIT.\n" + self.steps(0, 9))
            for name in (f"{n}.json", f"fixtures/{n}.py", f"{n}.md"):
                self.write(name, self.steps(0, 9))
        self.assertEqual(self.lean("copies", code=3), "No passage of 6 lines or more stands in two places (6 files read).\n")

    def test_odd_files_without_git(self):
        with tempfile.TemporaryDirectory() as other:
            self.repo = Path(other)
            for name, data in {"a.py": self.LOAD.encode().rstrip(), "b.py": b"x = 1\n" + self.LOAD.encode(), "win.py": b"y = 1\r\n" + self.LOAD.replace("\n", "\r\n").encode(), "picture.py": self.LOAD.encode() + b"\0", "empty.py": b"",
                               "same.py": b"same = 1\n" * 100_000, "long.py": b"z = '" + b"x" * 500_000 + b"'\n"}.items():
                (self.repo / name).write_bytes(data)
            self.assertIn("- 7 lines, 3 times: a.py:1, b.py:2, win.py:2\n    def load(path):\n", self.lean("copies"))

    def test_large_and_hostile_projects_stay_quick(self):
        with tempfile.TemporaryDirectory() as other:
            self.repo = Path(other)
            for n in range(2_000):
                self.write(f"m{n // 100}/f{n}.py", "".join(f"value_{n}_{k} = {k}\n" for k in range(40)) + (self.LOAD if n % 100 == 0 else "") + f"# TODO: {n}\n")
            for name, text in {"a.js": "import {\n" * 20_000, "b.sh": "cat <<A1\n" * 20_000, "c.js": "/*\n" + " " * 200_000 + "\n" + "*" * 200_000 + "\n*/\n", "d.js": "x=/[" * 50_000, "e.js": "\n" * 200_000 + "// node_modules/a\n",
                               "f.py": "x = 1\n" * 50_000 + "'''" * 50_001, "g.js": "`" * 99_999 + "\n" + "a\n" * 200_000, "h.py": "".join(f"a{k} = 1\nb = 1\n" for k in range(50_000))}.items():
                self.write(name, text)
            start = time.time()
            self.assertIn("TODO, FIXME AND HACK (2000)", self.lean("later"))
            self.assertIn("- 7 lines, 20 times: m0/f0.py:41, m1/f100.py:41,", self.lean("copies"))
        self.assertLess(time.time() - start, 60)


if __name__ == "__main__":
    unittest.main()
