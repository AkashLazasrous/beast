"""The helpers that the family scripts share: hidden secrets, odd encodings and safe git calls."""
import contextlib
import importlib.util
import os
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
spec = importlib.util.spec_from_file_location("shared", ROOT / "tools" / "shared.py")
shared = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shared)

# Samples are put together at run time, so that no scanner mistakes this file for a leak.
MIX = "aB3dE5fG7hJ9"
SECRET = {
    "github": "token = '" + "gh" + "p_" + MIX * 3 + "'",
    "github new": "git" + "hub_pat_" + MIX * 5,
    "aws": "aws_access_key_id = " + "AK" + "IA" + "Q3EGR7SVTXWMZ5PL",
    "slack": "xo" + "xb-" + "1234567890-" + MIX,
    "stripe": "sk" + "_live_" + MIX * 2,
    "ai": "sk" + "-ant-" + MIX * 3,
    "azure storage": "DefaultEndpointsProtocol=https;Account" + "Key=" + "Ab1+" * 20 + "==;EndpointSuffix=x",
    "azure signature": "https://x.blob.core.windows.net/a?sv=2024&" + "sig=" + MIX * 4 + "%3D",
    "jwt": "ey" + "J" + MIX + ".ey" + "J" + MIX * 2 + "." + MIX * 2,
    "address": "postgres://app:" + "S3cur3Pw9" + "@db:5432/x",
    "sentence": "The staging password is " + MIX * 2 + ", do not tell anyone.",
    "json": '"clientSecret": "k8J2mQ9xLw4Zt7Rv"',
    "camel case": "dbPassword = 'Winter2026!x'",
    "environment file": "ORDERS_DB_PASSWORD=hunter2024x",
    "connection string": "Server=x;Password=Winter2026!;Database=y",
    "xml setting": '<add key="ApiKey" value="k8J2mQ9xLw4Zt7Rv" />',
    "bearer": "Authorization: Bearer " + MIX * 3,
    "short name": "DB_" + "PASS=Winter2026x",
    "short name in yaml": "smtp_" + "pass: Winter2026x",
    "short name in json": '"pa' + 'ss": "Winter2026x"',
    "redis": "redis-cli -h db -" + "a Winter2026x ping",
    "option": "az sql server create -n x --admin-" + "password Contoso#Shop2026 -g y",
    "short option": "az login --service-principal -u 1234 -" + "p Zx9kkQ2.abc --tenant t",
    "name and password": "curl -" + "u admin:Kaffee4Drei https://ci.example.org/x",
    "database option": "mysql -u root -" + "pTiger9Lilly shop",
    "function key": "https://shop.azurewebsites.net/api/orders?" + "code=" + MIX * 3 + "==",
    "vault": "az keyvault secret set --vault-name v -n k --" + "value " + MIX,
    "short in json": '{"pass' + 'word":"tiger72"}',
    "longer sentence": "the admin password for staging is " + "Winter-Garten",
    "of an account": "The password for the test account is " + "Tiger9Lilly",
    "header of an interface": 'curl -H "Ocp-Apim-Subscription-' + 'Key: ' + "9f8e7d6c" * 4 + '" https://x',
    "key in an address": "https://x/orders?subscription-" + "key=" + "9f8e7d6c" * 4,
    "aws option": "aws configure set aws_secret_" + "access_key " + "wJalrXUtnFEMI/K7MDENG",
    "java store": "keytool -list -store" + "pass Tiger9Lilly",
    "key block": "-----BEGIN RSA " + "PRIVATE KEY-----\nMIIabc\n-----END RSA " + "PRIVATE KEY-----",
}
HARMLESS = [
    "password: ${DB_PASS}", "password = os.environ['X']", "api_key=changeme123", "const token = getToken()", "def f(password: str)",
    "postgres://app:${PW}@db/x", "token: string", "tokenCount = 12345678", "max_tokens: 40960000", "the password is on the wiki",
    "export const apiKey = process.env.KEY", "passwordHash: bcrypt", "secret: orders-api-secret", "sk-learn-contrib-extension-pack-x1",
    "secretName: tls-orders-prod", "password: '********'", "password: \"<your password here>\"", "The secretary: 12345678",
    "postgres://user:" + "pass@host:5432/dbname", "mysql://username:" + "pwd@server/db",
    "ey" + "JhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.ey" + "JzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIiwiaWF0IjoxNTE2MjM5MDIyfQ.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c",  # The sample of jwt.io
    "pass: true", "first_pass = compute_totals(x)", "bypass: everything1", "PASS: 12345678 tests", '"pass": "required"', "passes=12345678", "redis-cli -a $PW ping",
    "inputs:\n  token:\n    description: Token of the registry\n  password:\n    required1: x", "ey" + "J" + MIX + ".ey" + "J" + MIX * 2 + ".signature", "Your basic responsibilities are the same", "basic telecommunications", "the bearer responsibilities", "Basic cost-effectiveness-analysis",
    "docker login --password-stdin -u ada", "gh auth login --with-token < t.txt", "az login -p $PW", "curl -u $U:$P https://x", "curl -u user:password https://x", "mysql -p shop", '"password":"abc"', '"password": "string"',
    "cmd --token <your-token>", "kubectl get secret orders-token -o yaml", "--token-file /run/t", "It stopped at the ${n}-token answer limit", "npx x init --token TOKEN", "secrets versions access 3 --secret db-pass", "az keyvault secret show --name x --query value", "The token for the build is missing", "https://x/api?code=abc", "pass --password PASSWORD",
    "tokens: 1234567890", "https://example.com/reset-password?step=2", "https://shop.example/products?key=summer-collection-2026-shoes", "https://x/callback?code=ERROR_USER_CANCELLED_LOGIN", "GET /orders?key=orderNumberDescendingWithDate", "Basic UserRegistrationForm and basic HumanResourceManagement", "client_secret = var.client_secret", "password: test1234",
]


class Secrets(unittest.TestCase):
    def test_finds_and_hides(self):
        for name, text in SECRET.items():
            with self.subTest(name):
                self.assertTrue(shared.secrets(text), text)
                self.assertIn("[hidden: ", shared.mask(text))

    def test_the_value_is_gone_and_the_rest_stays(self):
        text = f"before {SECRET['github']} middle {SECRET['address']} after"
        hidden = shared.mask(text)
        self.assertNotIn(MIX, hidden)
        self.assertNotIn("S3cur3Pw9", hidden)
        self.assertTrue(hidden.startswith("before ") and hidden.endswith("@db:5432/x after"), hidden)

    def test_leaves_ordinary_text_alone(self):
        for text in HARMLESS:
            with self.subTest(text):
                self.assertEqual(shared.mask(text), text)

    def test_stays_fast_on_hostile_text(self):
        for text in ("a-" * 200_000, "password" * 50_000, "x_" * 100_000 + "token", "sk-" * 100_000, "://" * 100_000, "eyJ" * 100_000,
                     "-----BEGIN PRIVATE KEY-----" * 2_000, " " * 500_000 + "=", "secret\"" * 50_000, "the password is" + " " * 100_000):
            start = time.time()
            shared.secrets(text)
            self.assertLess(time.time() - start, 8, text[:30])


class Text(unittest.TestCase):
    def test_encodings(self):
        text = "Größe: 5 €"
        for name in ("utf-8", "utf-8-sig", "utf-16", "cp1252"):
            self.assertEqual(shared.decode(text.encode(name))[0], text, name)
        self.assertEqual(shared.decode("plain text without a mark".encode("utf-16-le"))[0], "plain text without a mark")
        self.assertEqual(shared.decode(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x01"), (None, "binary"))
        self.assertEqual(shared.decode(b""), ("", "utf-8"))

    def test_hidden_characters_are_removed(self):
        self.assertEqual(shared.clean("a\x1b[31mred\x1b[0m\u202eb\u200bc\x07"), "aredbc")

    def test_a_private_key_without_its_last_line(self):
        head, body = "-----BEGIN RSA " + "PRIVATE KEY-----", (MIX * 6)[:64]
        for text in (f"{head}\n{body}\n{body}\n", f"{head}\n{body}\n{body[:20]}", '"' + f"{head}\\n{body}\\n{body}" + '"'):
            self.assertNotIn(MIX[:8], shared.mask(text), text)
        self.assertEqual(shared.mask(f"Look for {head} in the file, then stop."), "Look for [hidden: private key] in the file, then stop.")

    def test_the_end_of_a_key_whose_beginning_was_cut_off(self):
        body = "\n".join(MIX * 5 for _ in range(12))
        hidden = shared.mask("log line\n" + body + "\n-----END RSA " + "PRIVATE KEY-----\nnext line")
        self.assertEqual(hidden, "log line\n[hidden: private key]\nnext line")
        self.assertIn("next", shared.mask("a sentence\n-----END RSA " + "PRIVATE KEY-----\nnext"))

    def test_every_line_of_a_key_is_hidden_and_the_lines_still_count(self):
        body = "\n".join(MIX * 5 for _ in range(26))
        text = "first\n-----BEGIN " + "PRIVATE KEY-----\n" + body + "\n-----END " + "PRIVATE KEY-----\nlast\n"
        hidden = shared.mask(text, True)
        self.assertNotIn(MIX, hidden)
        self.assertEqual(len(hidden.split("\n")), len(text.split("\n")))
        self.assertEqual((hidden.split("\n")[0], hidden.split("\n")[-2]), ("first", "last"))
        self.assertNotIn("\n\n", shared.mask(text))

    def test_a_value_that_only_sounds_like_a_stand_in(self):
        for value in ("Sample-9xK2-Vault7", "fakeR7#mQ2vL9", "k8J2example9xLw4Z"):
            self.assertIn("[hidden", shared.mask(f'password = "{value}"'), value)
        for value in ("your-api-key-here", "example-token-123456", "fake-secret-value", "changeme123", "placeholder-1234567890", "dummy_password_test", "sample-key-abc123", "<your-token>"):
            self.assertNotIn("[hidden", shared.mask(f'password = "{value}"'), value)

    def test_half_a_secret_is_never_shown(self):
        for name, secret in SECRET.items():
            text = " ".join(("Seen in the log: " + secret + " and then it went on for a while with other words").split())
            values = [text[a:b] for a, b, _, _ in shared.secrets(text)]
            self.assertTrue(values, name)
            for size in range(12, len(text) + 2):
                shown = shared.mask(shared.clip(text, size))
                for value in values:
                    self.assertNotIn(value[:9], shown, (name, size, shown))

    def test_clip(self):
        self.assertEqual(shared.clip("one  two\nthree", 50), "one two three")
        self.assertEqual(len(shared.clip("x" * 100, 20)), 20)


class Names(unittest.TestCase):
    def test_what_a_line_defines(self):
        for path, line, want in (("a.js", "exports.loadOrder = function (id) {", "loadOrder"), ("a.cjs", "module.exports.total = total;", "total"), ("a.py", "    def refund(self):", "refund"), ("a.go", "func (s *S) Close() {", "Close"),
                                 ("a.ts", "export const rate = 20;", "rate"), ("a.tf", 'variable "region" {', "region")):
            self.assertEqual(list(shared.names_in(path, line))[:1], [want], line)
        self.assertEqual(list(shared.names_in("a.js", "if (exports.total === 1) {")), [])

    def test_everyday_names_only_if_asked_for(self):
        self.assertEqual(list(shared.names_in("a.py", "def export(orders):")), [])
        self.assertEqual(list(shared.names_in("a.py", "def export(orders):", True)), ["export"])
        for path, line in (("a.js", "  for (const a of b) {"), ("a.js", "  if (config) {"), ("a.ts", "  return (x) {"), ("a.yaml", "name: shop"), ("a.json", '"type": "module"')):
            self.assertEqual(list(shared.names_in(path, line, True)), [], line)


class Ending(unittest.TestCase):
    PROGRAM = "import sys\nsys.path.insert(0, sys.argv[1])\nfrom shared import start\ndef main():\n    for n in range(200000):\n        print(n)\n    return 1\nstart(main)\n"

    def run_it(self, program, first=False):
        run = subprocess.Popen([sys.executable, "-c", program, str(ROOT / "tools")], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        if first:
            run.stdout.readline()
            run.stdout.close()
            errors = run.stderr.read()
            run.stderr.close()
        else:
            errors = run.communicate()[1]
        return run.wait(), errors.decode()

    def test_a_reader_that_stops_early_gets_no_traceback(self):
        self.assertEqual(self.run_it(self.PROGRAM, first=True), (3, ""))

    def test_the_code_of_the_program_stays(self):
        self.assertEqual(self.run_it(self.PROGRAM), (1, ""))
        self.assertEqual(self.run_it(self.PROGRAM.replace("return 1", "sys.exit('no such file')"))[0], 1)
        self.assertIn("no such file", self.run_it(self.PROGRAM.replace("return 1", "sys.exit('no such file')"))[1])
        self.assertEqual(self.run_it(self.PROGRAM.replace("return 1", "return None")), (0, ""))
        self.assertIn("ValueError: x", self.run_it(self.PROGRAM.replace("return 1", "raise ValueError('x')"))[1])

    def test_windows_says_invalid_argument_for_a_closed_pipe_and_for_much_else(self):
        """If every such error counts as a closed pipe, a program that failed ends without a word."""
        fault, named = OSError(22, "Invalid argument"), OSError(22, "Invalid argument", "a?.md")
        for raised, broken, want in ((fault, False, OSError), (fault, True, SystemExit), (named, True, OSError), (BrokenPipeError(), False, SystemExit)):
            write = mock.Mock(side_effect=fault if broken else None)
            with self.subTest(str(raised), broken=broken), mock.patch.object(shared.os, "name", "nt"), mock.patch.object(shared.sys, "stdout", mock.Mock()), mock.patch.object(shared.os, "dup2"), \
                    mock.patch.object(shared.os, "open"), mock.patch.object(shared.os, "write", write), self.assertRaises(want):
                shared.start(mock.Mock(side_effect=raised))


class Turns(unittest.TestCase):
    """Programs that change the same file wait for each other, and nobody gives up because Windows refuses a file for a moment."""
    TAKEN, MOMENT = FileExistsError(17, "File exists"), PermissionError(13, "Permission denied")
    COUNT = ("import pathlib, sys\nsys.path.insert(0, sys.argv[1])\nfrom shared import patient, turn\nfile = pathlib.Path(sys.argv[2])\nfor _ in range(10):\n"
             "    with turn(file.with_name('lock')):\n        old = int(patient(file.read_text))\n        new = file.with_name('new')\n        new.write_text(str(old + 1))\n"
             "        patient(lambda: new.replace(file))\n")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.lock = Path(temp.name) / "lock"

    @contextlib.contextmanager
    def system(self, name, *answers):
        """A system on which making a file gives these answers first. Yields the list of all pauses."""
        touch, answers, pauses = Path.touch, list(answers), []

        def answer(path, *args, **named):
            if answers:
                raise answers.pop(0)
            return touch(path, *args, **named)
        with mock.patch.object(shared.os, "name", name), mock.patch.object(Path, "touch", answer), mock.patch.object(shared.time, "sleep", pauses.append):
            yield pauses

    def test_windows_refuses_a_lock_that_is_just_being_deleted(self):
        for answers in ([self.MOMENT] * 3, [self.TAKEN] * 60 + [self.MOMENT] * 3, [self.MOMENT, self.TAKEN] * 100):
            for needed in (True, False):
                with self.subTest(len(answers), needed=needed), self.system("nt", *answers) as pauses:
                    with shared.turn(self.lock, needed):
                        self.assertTrue(self.lock.exists(), "this went on without its lock")
                    self.assertFalse(self.lock.exists())
                    self.assertEqual(len(pauses), len(answers))

    def test_a_place_that_cannot_be_written_is_told_soon(self):
        for name, tries in (("posix", 1), ("nt", 50)):
            with self.subTest(name), self.system(name, *[self.MOMENT] * tries) as pauses, self.assertRaises(PermissionError):
                with shared.turn(self.lock):
                    self.fail("there is no lock")
            self.assertEqual(len(pauses), tries - 1)
            with self.system(name, *[self.MOMENT] * tries):
                with shared.turn(self.lock, needed=False):
                    self.assertFalse(self.lock.exists())
        with self.assertRaises(FileNotFoundError), shared.turn(self.lock / "nowhere"):
            self.fail("there is no lock")

    def test_a_lock_that_a_crash_has_left_behind_does_not_last(self):
        self.lock.touch()
        with mock.patch.object(shared.time, "sleep") as pause, shared.turn(self.lock):
            self.assertEqual(pause.call_count, 500)
        self.assertFalse(self.lock.exists())

    def test_what_is_refused_for_a_moment_is_done(self):
        for name, faults, done in (("nt", [self.MOMENT] * 49, True), ("nt", [self.MOMENT] * 50, False), ("posix", [self.MOMENT], False), ("nt", [self.TAKEN], False)):
            action = mock.Mock(side_effect=[*faults, "done"])
            with self.subTest(name, faults=len(faults)), mock.patch.object(shared.os, "name", name), mock.patch.object(shared.time, "sleep"):
                if done:
                    self.assertEqual(shared.patient(action), "done")
                else:
                    self.assertRaises(OSError, shared.patient, action)
            self.assertEqual(action.call_count, len(faults) + done)

    def test_six_programs_at_once_lose_nothing(self):
        file = self.lock.with_name("count")
        file.write_text("0")
        running = [subprocess.Popen([sys.executable, "-c", self.COUNT, str(ROOT / "tools"), str(file)], stderr=subprocess.PIPE, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}) for _ in range(6)]
        self.assertEqual([one.communicate()[1] for one in running], [b""] * 6)
        self.assertEqual((file.read_text(), [p.name for p in file.parent.iterdir()]), ("60", ["count"]))

    def test_every_program_uses_them(self):
        """Three programs had a lock of their own. Two of them knew that Windows refuses a file for a moment, and the third lost a result."""
        for path in sorted((ROOT / "skills").glob("beast-*/scripts/*.py")):
            if path.name != "shared.py":
                text = path.read_text(encoding="utf-8")
                self.assertNotRegex(text, r"exist_ok=False|O_EXCL", path.name)
                self.assertEqual([line for line in text.splitlines() if "os.replace(" in line and "patient(" not in line], [], path.name)


class Git(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name).resolve() / "my repo é"
        self.repo.mkdir()
        self.call("init", "-q")
        self.call("config", "user.name", "T")
        self.call("config", "user.email", "t@example.com")

    def call(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True)

    def test_root_and_names_with_accents(self):
        (self.repo / "größe.txt").write_text("a\n", encoding="utf-8")
        self.call("add", ".")
        self.assertIn("größe.txt", shared.git("diff", "--cached", "--name-only", cwd=self.repo))
        self.assertEqual(shared.root(self.repo).resolve(), self.repo.resolve())

    def test_outside_a_repository(self):
        with tempfile.TemporaryDirectory() as other:
            self.assertIsNone(shared.root(other))

    def commit(self, message, **files):
        for name, text in files.items():
            path = self.repo / name.replace("__", "/").replace("_dot_", ".")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.call("add", "-A")
        self.call("commit", "-qm", message)

    def test_every_kind_of_change_is_listed(self):
        body = "".join(f"line {n}\n" for n in range(30))
        self.commit("one", a_dot_py="x = 1\n", old_dot_py=body, gone_dot_py="g\n", kept_dot_py="k\n")
        (self.repo / "a.py").write_text("x = 2\ny = 3\n", encoding="utf-8")
        self.call("mv", "old.py", "new name é.py")
        (self.repo / "gone.py").unlink()
        (self.repo / "fresh.py").write_text("f\n\x0cf\n", encoding="utf-8")  # Two lines, also with a form feed
        (self.repo / "photo.bin").write_bytes(b"\x00\x01" * 50)
        (self.repo / ".gitignore").write_text("skip.log\n", encoding="utf-8")
        (self.repo / "skip.log").write_text("no\n", encoding="utf-8")
        got = {f["path"]: f for f in shared.changed_files(self.repo, "HEAD")}
        self.assertEqual(sorted(got), sorted(["a.py", "new name é.py", "gone.py", "fresh.py", "photo.bin", ".gitignore"]))
        self.assertEqual((got["a.py"]["status"], got["a.py"]["added"], got["a.py"]["removed"]), ("M", 2, 1))
        self.assertEqual((got["new name é.py"]["status"], got["new name é.py"]["old"]), ("R", "old.py"))
        self.assertEqual(got["gone.py"]["status"], "D")
        self.assertEqual((got["fresh.py"]["untracked"], got["fresh.py"]["added"]), (True, 2))
        self.assertTrue(got["photo.bin"]["binary"])

    def test_base_is_the_branch_the_work_was_cut_from(self):
        self.call("checkout", "-q", "-b", "main")
        self.commit("one", a="1\n")
        self.call("checkout", "-q", "-b", "develop")
        self.commit("two", b="2\n")
        self.commit("three", c="3\n")
        self.call("checkout", "-q", "-b", "feature")
        self.commit("four", d="4\n")
        self.assertEqual(shared.find_base(self.repo)[0], "develop")
        self.call("checkout", "-q", "main")
        self.call("checkout", "-q", "-b", "hotfix")
        self.commit("five", e="5\n")
        self.assertEqual(shared.find_base(self.repo)[0], "main")

    def test_base_on_the_main_branch_is_its_remote(self):
        self.call("checkout", "-q", "-b", "main")
        self.commit("one", a="1\n")
        with tempfile.TemporaryDirectory() as other:
            subprocess.run(["git", "clone", "-q", str(self.repo), other + "/copy"], check=True, capture_output=True)
            copy = Path(other) / "copy"
            for args in (["config", "user.name", "T"], ["config", "user.email", "t@example.com"], ["commit", "-q", "--allow-empty", "-m", "x"]):
                subprocess.run(["git", *args], cwd=copy, check=True, capture_output=True)
            self.assertEqual(shared.find_base(copy)[0], "origin/main")

    def test_a_branch_is_never_its_own_base(self):
        self.call("checkout", "-q", "-b", "main")
        self.commit("one", a="1\n")
        self.call("checkout", "-q", "-b", "feature")
        self.commit("two", b="2\n")
        self.call("update-ref", "refs/remotes/origin/feature", "HEAD")
        self.call("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/feature")
        self.assertEqual(shared.find_base(self.repo)[0], "main")

    def test_an_old_local_main_does_not_bring_in_the_work_of_others(self):
        self.call("checkout", "-q", "-b", "main")
        self.commit("one", a="1\n")
        self.call("checkout", "-q", "-b", "feature")
        self.commit("theirs", b="2\n")
        self.call("update-ref", "refs/remotes/origin/main", "HEAD")
        self.commit("mine", c="3\n")
        self.assertEqual(shared.find_base(self.repo)[0], "origin/main")

    def test_no_base_in_a_repository_without_a_main_branch(self):
        self.call("checkout", "-q", "-b", "odd")
        self.commit("one", a="1\n")
        self.assertIsNone(shared.find_base(self.repo)[0])

    def test_kinds(self):
        for path, kind in {"src/app.py": "code", "tests/test_app.py": "test", "src/Orders.Tests/OrderTests.cs": "test", "web/x.test.tsx": "test",
                           "package-lock.json": "generated", "src/Form.Designer.cs": "generated", "README.md": "docs", "src/latest.py": "code",
                           "src/contest.py": "code", "infra/main.bicep": "code", "pkg/a_test.go": "test", "docs/x.png": "docs"}.items():
            self.assertEqual(shared.kind_of(path), kind, path)

    def test_failure_is_none(self):
        self.assertIsNone(shared.git("no-such-command", cwd=self.repo))

    @unittest.skipIf(os.name == "nt", "uses a shell script")
    def test_settings_of_the_user_do_not_change_what_is_read(self):
        self.commit("one", a_dot_py="x = 1\n")
        (self.repo / "a.py").write_text("x = 2\n", encoding="utf-8")
        (self.repo / "sub").mkdir()
        plain = shared.git("diff", cwd=self.repo), shared.git("grep", "-n", "x", cwd=self.repo)
        for key, value in (("color.diff", "always"), ("color.grep", "always"), ("color.ui", "always"), ("diff.relative", "true"), ("diff.noprefix", "true"), ("diff.mnemonicPrefix", "true")):
            self.call("config", key, value)
        self.assertEqual((shared.git("diff", cwd=self.repo), shared.git("grep", "-n", "x", cwd=self.repo)), plain)
        self.assertIn("a.py", shared.git("diff", cwd=self.repo / "sub"))

    def test_does_not_start_programs_that_the_repository_names(self):
        trap = self.repo / "trap.sh"
        trap.write_text(f"#!/bin/sh\ntouch '{self.repo}/caught'\n", encoding="utf-8")
        trap.chmod(0o755)
        (self.repo / "a.txt").write_text("a\n", encoding="utf-8")
        self.call("add", "a.txt")
        self.call("commit", "-qm", "a")
        (self.repo / "a.txt").write_text("b\n", encoding="utf-8")
        self.call("config", "core.fsmonitor", str(trap))
        self.call("config", "diff.external", str(trap))
        shared.git("status", "--porcelain", cwd=self.repo)
        shared.git("diff", "--no-ext-diff", "--no-textconv", cwd=self.repo)
        self.assertFalse((self.repo / "caught").exists())


class PipedText(unittest.TestCase):
    def test_it_is_read_as_utf_8_whatever_the_system_uses(self):
        text = "Pr\u00fcfung \u201cx\u201d"
        for head in (b"", b"\xef\xbb\xbf"):  # PowerShell puts three bytes in front
            r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import shared; shared.setup(); print(ascii(sys.stdin.read()))", str(ROOT / "tools")],
                               input=head + text.encode("utf-8"), capture_output=True, env={**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0", "PYTHONDONTWRITEBYTECODE": "1"})
            self.assertEqual(r.stdout.decode().strip(), ascii(text), r.stderr)


class Copies(unittest.TestCase):
    def test_every_copy_is_the_same(self):
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "sync.py"), "--check"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)


if __name__ == "__main__":
    unittest.main()
