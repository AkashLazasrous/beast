"""beast-ship: what should stop a commit or push is found before it happens, and nothing is changed while looking."""
import contextlib
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.update(GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="maintenance.auto", GIT_CONFIG_VALUE_0="false",  # Or a new Git still tidies up while a test deletes its folder
                  GIT_CONFIG_KEY_1="commit.gpgsign", GIT_CONFIG_VALUE_1="false")  # Or every commit asks a user who signs for a password
ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "beast-ship" / "scripts" / "ship.py"
sys.path.insert(0, str(SCRIPT.parent))
spec = importlib.util.spec_from_file_location("ship", SCRIPT)
ship = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ship)
sys.path.pop(0)
TOKEN = "gh" + "p_" + "aB3dE5fG7hJ9" * 3


class Repo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.start = cls.repo = Path(temp.name) / "start"
        cls.start.mkdir()
        (cls.start / "app.py").write_bytes(b"x = 1\n")
        for args in (("init", "-q", "-b", "main"), ("config", "core.autocrlf", "false"), ("config", "user.name", "Asha"), ("config", "user.email", "asha@example.com"), ("add", "-A"), ("commit", "-qm", "Start")):
            subprocess.run(["git", *args], cwd=cls.start, check=True, capture_output=True)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        self.repo = Path(temp.name).resolve() / "my repo é"
        shutil.copytree(self.start, self.repo)

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *map(str, args)], cwd=cwd or self.repo, check=True, capture_output=True, text=True, encoding="utf-8").stdout

    def write(self, name, text, encoding="utf-8"):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode(encoding))

    def commit(self, message="work"):
        self.git("add", "-A")
        self.git("commit", "-qm", message)

    def server(self, name="origin", push=True):
        """An empty server beside the repository, which gets everything if `push` is set."""
        hub = self.repo.parent / f"{name}.git"
        self.git("init", "-q", "--bare", hub)
        self.git("remote", "add", name, hub)
        if push:
            self.git("push", "-q", name, "main")
            self.git("fetch", "-q", name)

    def ship(self, *args, code=0, data=None):
        """Runs the script inside this process, which is faster than a new one."""
        out, env = io.StringIO(), {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        os.chdir(self.repo)
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "argv", ["ship.py", *args]), mock.patch.object(sys, "stdin", io.StringIO(data)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                got = ship.main()
            except SystemExit as e:
                got = e.code if isinstance(e.code, int) else 1
                out.write(e.code if isinstance(e.code, str) else "")
        self.assertEqual(got, code, out.getvalue())
        return out.getvalue()

    def real(self, stdout):
        """Runs the script as Claude Code does. Returns the exit code and what it wrote about faults."""
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        r = subprocess.run([sys.executable, str(SCRIPT), "check"], cwd=self.repo, env=env, stdout=stdout, stderr=subprocess.PIPE)
        return r.returncode, r.stderr


class Check(Repo):
    def test_a_clean_change(self):
        self.write("app.py", "x = 2\n")
        self.write("tests/test_app.py", "assert True\n")
        self.assertEqual(self.real(subprocess.DEVNULL), (0, b""))
        out = self.ship("check")
        self.assertIn("Nothing stands in the way in the files. Tests were not run by this check.", out)
        self.assertIn("python -m unittest discover -s tests", out)

    def test_nothing_to_do(self):
        self.assertIn("Nothing to commit and nothing to push", self.ship("check", code=3))

    def test_secrets_stop_it_and_are_never_printed(self):
        self.write("deploy.py", f"a = 1\nTOKEN = '{TOKEN}'\n")
        out = self.ship("check", code=1)
        self.assertIn("- secret: GitHub token: deploy.py:2", out)
        self.assertNotIn(TOKEN, out)

    def test_a_secret_in_an_earlier_commit_of_the_branch_is_still_found(self):
        self.git("checkout", "-q", "-b", "feature")
        self.write("deploy.py", f"TOKEN = '{TOKEN}'\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "Add deployment")
        self.assertIn("secret: GitHub token: deploy.py:1", self.ship("check", code=1))

    def test_a_secret_that_was_committed_and_deleted_again_is_still_found(self):
        self.git("checkout", "-q", "-b", "feature")
        self.write("deploy.py", f"TOKEN = '{TOKEN}'\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "Add deployment")
        self.write("deploy.py", "TOKEN = read_token()\n")
        self.git("commit", "-qam", "Read the token from the store")
        out = self.ship("check", code=1)
        self.assertIn("secret in the history: GitHub token in deploy.py", out)
        self.assertNotIn(TOKEN, out)

    def test_a_secret_that_is_already_on_the_server_is_not_blamed_on_this_push(self):
        self.write("deploy.py", f"TOKEN = '{TOKEN}'\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "Old mistake")
        self.write("deploy.py", "TOKEN = read_token()\n")
        self.git("commit", "-qam", "Repair")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.write("app.py", "x = 2\n")
        self.assertNotIn("in the history", self.ship("check"))

    def test_before_the_first_push_every_commit_and_file_counts(self):
        self.server(push=False)
        out = self.ship("check")
        self.assertIn("TO PUSH: 1 commit that origin does not have (nothing was fetched from it yet: git fetch origin)\n", out)
        self.assertNotIn("Nothing to commit and nothing to push", out)
        self.write("deploy.py", f"TOKEN = '{TOKEN}'\n")
        self.commit("Shop")
        self.assertIn("STOP, solve these first (1)\n- secret: GitHub token: deploy.py:1\n", self.ship("check", code=1))
        self.write("deploy.py", "TOKEN = read()\n")
        self.commit("Clean")
        out = self.ship("check", code=1)
        self.assertRegex(out, r"- secret in the history: GitHub token in deploy\.py \(commit [0-9a-f]{8}\)\. It is gone from the file, but a push would still publish it\n")
        self.assertRegex(out, r"COMMITS that origin does not have \(3\): \w+ Clean; \w+ Shop; \w+ Start\n")

    def test_a_second_server_that_has_nothing_yet_gets_everything_too(self):
        self.write("deploy.py", f"TOKEN = '{TOKEN}'\n")
        self.commit("Shop")
        self.server()
        self.assertIn("Nothing to commit and nothing to push", self.ship("check", code=3))
        self.server("public", push=False)
        self.git("config", "remote.pushDefault", "public")
        out = self.ship("check", code=1)
        self.assertIn("REMOTE: public ", out)
        self.assertIn("TO PUSH: 2 commits that public does not have", out)
        self.assertRegex(out, r"- secret in the history: GitHub token in deploy\.py \(commit [0-9a-f]{8}\)\n")

    def test_waiting_commits_are_seen_although_another_main_branch_has_them_too(self):
        self.server()
        self.git("checkout", "-q", "-b", "develop")
        self.write("app.py", "x = 2\n")
        self.commit("Two")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "develop")
        self.assertRegex(self.ship("check"), r"COMMITS that origin does not have \(1\): \w+ Two\n")

    def test_a_key_is_found_in_built_files_lock_files_and_long_lines(self):
        self.server()
        names = ["dist/index.js", "vendor/acme/x.php", "web/app.min.js", "src/__snapshots__/a.snap", "src/api.generated.ts", "composer.lock"]
        for name in names:
            self.write(name, f"const k = '{TOKEN}'  # TODO\n")
        self.write("data.json", "x" * 21_000 + f' k = "{TOKEN}"\n')
        out = self.ship("check", code=1)
        self.assertEqual(sorted(out.split("- secret: GitHub token: ")[1].split("\n")[0].replace(" and 1 more", "").split(", ")), sorted(f"{name}:1" for name in ["data.json", *names])[:6])
        self.assertNotIn("open task", out)
        self.commit("Build")
        for name in [*names, "data.json"]:
            self.write(name, "clean\n")
        self.commit("Clean")
        out = self.ship("check", code=1)
        self.assertRegex(out, r"STOP, solve these first \(1\)\n- secret in the history: GitHub token in (?:\S+ \(commit [0-9a-f]{8}\),? ){6}and 1 more\. It is gone from the file")

    def test_what_is_staged_counts_although_the_file_is_clean_or_gone(self):
        self.write("a.js", f"k = '{TOKEN}'\n")
        self.write(".env", "PORT=1\n")
        self.git("add", "-A")
        self.write("a.js", "k = env\n")
        (self.repo / ".env").unlink()
        out = self.ship("check", code=1)
        self.assertIn("- secret: GitHub token: a.js:1 (staged)\n", out)
        self.assertIn("- .env is a kind of file that does not belong in a repository\n", out)

    def test_a_password_and_a_private_file_that_were_taken_out_later_are_named(self):
        self.server()
        self.write("db.py", 'password = "Tr0mbone-' + '9xK2-vault"\n')
        self.write(".env", "PORT=1\n")
        self.write("templates/secret.yaml", "password: {{ .Values.password }}\n")
        self.commit("Start the database")
        self.write("db.py", "password = env\n")
        (self.repo / ".env").unlink()
        self.commit("Clean")
        out = self.ship("check", code=1)
        self.assertRegex(out, r"LOOK, and decide[\s\S]*- perhaps a secret in the history: value of a secret setting in db\.py \(commit [0-9a-f]{8}\)\n")
        self.assertRegex(out, r"STOP, solve these first \(1\)\n- a kind of file that does not belong in a repository is in the history: \.env \(commit [0-9a-f]{8}\)\n")

    def test_a_key_behind_many_commits_and_one_in_a_message_are_found(self):
        self.server()
        self.write("b.py", f"k = '{TOKEN}'\n")
        self.commit("Add b")
        self.write("b.py", "k = 1\n")
        self.commit(f"Clean b, the key was {TOKEN}")
        tree, last = self.git("rev-parse", "HEAD^{tree}").strip(), self.git("rev-parse", "HEAD").strip()
        many = "".join(f"commit refs/heads/main\nmark :{n}\ncommitter A <a@example.com> {1_800_000_000 + n} +0000\ndata 2\nc\nfrom {f':{n - 1}' if n > 1 else last}\nM 040000 {tree} \n\n" for n in range(1, 311))
        subprocess.run(["git", "fast-import", "--quiet"], cwd=self.repo, input=many.encode(), check=True, capture_output=True)
        out = self.ship("check", code=1)
        self.assertIn("COMMITS that origin/main does not have (312)", out)
        self.assertIn("- secret in the history: GitHub token in b.py (commit ", out)
        self.assertRegex(out, r"- a secret in the text of commit \w+: GitHub token\n")
        self.assertNotIn(TOKEN, out)

    def test_a_key_in_a_merge_and_in_files_that_git_does_not_compare(self):
        self.server()
        self.write(".gitattributes", "dist/** -diff\n")
        self.git("checkout", "-q", "-b", "other")
        self.write("app.py", "x = 2\n")
        self.write("my notes.ps1", f"$t = '{TOKEN}'\r\n", "utf-16")
        self.write("dist/index.js", f"const k = '{TOKEN}'\n")
        out = self.ship("check", code=1)
        self.assertIn("- secret: GitHub token: dist/index.js:1, my notes.ps1:1\n", out)
        self.commit("Other")
        self.write("my notes.ps1", "$t = 1\r\n", "utf-16")
        self.write("dist/index.js", "const k = 1\n")
        self.commit("Clean")
        self.git("checkout", "-q", "main")
        self.write("app.py", "x = 3\n")
        self.git("commit", "-qam", "Three")
        subprocess.run(["git", "merge", "other"], cwd=self.repo, capture_output=True)
        self.write("app.py", f"x = '{TOKEN}'\n")
        self.commit("Merge")
        self.write("app.py", "x = 4\n")
        out = self.ship("check", code=1)
        row = next(x for x in out.split("\n") if x.startswith("- secret in the history: GitHub token in "))
        for name in ("app.py", "my notes.ps1", "dist/index.js"):
            self.assertIn(f" {name} (commit ", row)

    def test_a_key_in_a_file_that_git_does_not_show_is_found_although_the_file_is_gone(self):
        self.server()
        self.write(".gitattributes", "*.json -diff\n")
        self.write("env.ps1", f"$t = '{TOKEN}'\r\n", "utf-16")
        self.write("keys.json", f'{{"token": "{TOKEN}"}}\n')
        self.write("dump.txt", f"{TOKEN}\n" + "x" * 5000 + "\0\n")
        self.write("data.db", "\0" * 5000)
        self.commit("Add them")
        for name in ("env.ps1", "keys.json", "dump.txt", "data.db"):
            (self.repo / name).unlink()
        self.commit("Take them out")
        out = self.ship("check", code=1)
        self.assertRegex(out, r"- secret in the history: GitHub token in dump\.txt \(commit \w{8}\), env\.ps1 \(commit \w{8}\), keys\.json \(commit \w{8}\)\. It is gone")
        self.assertRegex(out, r"- not searched for secrets, because git has no text of it or it is too large: data\.db \(commit \w{8}\)\n")

    def test_a_harmless_key_hides_no_real_one_of_the_same_kind(self):
        self.server()
        live, test = ("sk" + f"_{kind}_51HqT8bKx9ZpQw3Er7Ty" for kind in ("live", "test"))
        for key, password in ((live, "Tr0mbone-9xK2-vault"), (test, "local-dev-pw-1")):
            self.write("pay.py", f"KEY = '{key}'\n")
            self.write("db.py", f"PASSWORD = '{password}'\n")
            self.commit()
        out = self.ship("check", code=1)
        self.assertIn("- secret: Stripe key: pay.py:1\n", out)
        self.assertRegex(out, r"- secret in the history: Stripe key in pay\.py \(commit \w{8}\)\. It is gone from the file")
        self.assertRegex(out, r"- perhaps a secret in the history: value of a secret setting in db\.py \(commit \w{8}\)\n")
        self.git("push", "-q", "origin", "main")
        self.git("fetch", "-q")
        self.write("db.py", "PASSWORD = 'Tr0mbone-9xK3-vault'\n")
        self.git("add", "-A")
        self.write("db.py", "PASSWORD = 'local-dev-pw-2'\n")
        self.assertIn("- perhaps a secret: value of a secret setting: db.py:1, db.py:1 (staged)\n", self.ship("check"))

    @mock.patch.dict(os.environ, {"GIT_CONFIG_NOSYSTEM": "1"})  # Where the real git-lfs is set up for every user, it would come before the stand-in
    def test_what_a_filter_encrypts_does_not_stop_and_what_lfs_uploads_is_searched(self):
        for name, start in (("crypt", "'\\0CRYPT\\0'"), ("lfs", "'version https://git-lfs.github.com/spec/v1\\noid sha256:'")):
            self.write(f"../{name}.py", f"import hashlib, sys\ntext = sys.stdin.buffer.read()\nsys.stdout.write({start} + hashlib.sha256(text).hexdigest() + '\\n')\n")
            self.git("config", f"filter.{name}.clean", f'"{Path(sys.executable).as_posix()}" "{(self.repo.parent / name).as_posix()}.py"')
        self.write(".gitattributes", "conf/* filter=crypt\n*.csv filter=lfs\n")
        self.write("conf/app.ini", f"token={TOKEN}\n")
        self.write("users.csv", f"1,{TOKEN}\n")
        for name in ("conf/app.ini", "users.csv"):
            os.utime(self.repo / name, (1_700_000_000, 1_700_000_000))  # So git knows that it has not changed since, and compares what it keeps
        self.git("add", ".gitattributes", "conf/app.ini")
        self.write(".git/info/exclude", "users.csv\n")
        out = self.ship("check")
        self.assertIn("- not searched for secrets, because git has no text of it or it is too large: conf/app.ini\n", out)
        self.git("add", "-f", "users.csv")
        self.git("commit", "-qm", "Data")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD~1")
        self.assertIn("- secret: GitHub token: users.csv:1\n", self.ship("check", code=1))

    def test_empty_files_cost_no_time(self):
        for number in range(120):
            self.write(f"part{number}/__init__.py", "")
        self.commit("Parts")
        self.server(push=False)
        with mock.patch.object(ship, "git", wraps=ship.git) as calls:
            self.ship("check")
        self.assertLess(calls.call_count, 60)

    def test_a_forgotten_folder_takes_no_room_from_the_files_of_the_project(self):
        self.write("node_modules/a/index.js", "module.exports = 'a library'\n" * 20)
        self.write("src/pay.js", f"const k = '{TOKEN}'\n")
        with mock.patch.object(ship, "MOST", 200):
            out = self.ship("check", code=1)
        self.assertIn("- secret: GitHub token: src/pay.js:1\n", out)
        self.assertIn("- node_modules/ does not belong in a repository: node_modules/a/index.js\n", out)
        self.assertNotIn("not searched", out)

    def test_a_link_is_not_followed(self):
        self.write("../outside.txt", f"{TOKEN}\n")
        try:
            os.symlink(self.repo.parent / "outside.txt", self.repo / "notes")
            os.symlink(self.repo.parent, self.repo / "folder", target_is_directory=True)
        except OSError:
            self.skipTest("no links here")
        self.assertNotIn("secret", self.ship("check"))

    def test_another_server_than_the_usual_one_can_be_named(self):
        self.write("deploy.py", f"TOKEN = '{TOKEN}'\n")
        self.commit("Shop")
        self.write("deploy.py", "TOKEN = read()\n")
        self.commit("Clean")
        self.server()
        self.server("public", push=False)
        self.assertRegex(self.ship("check", code=3), r"REMOTE: origin \S.* \(for a push to public: check --remote NAME\)\n")
        out = self.ship("check", "--remote", "public", code=1)
        self.assertIn("TO PUSH: 3 commits that public does not have", out)
        self.assertRegex(out, r"- secret in the history: GitHub token in deploy\.py \(commit \w{8}\)\. It is gone")
        self.assertIn("This remote was not found: publik. There is: origin, public", self.ship("check", "--remote", "publik", code=1))

    def test_a_new_private_key_between_the_old_marks_is_found(self):
        key = lambda sign: "tls:\n  key: |\n    -----BEGIN PRIV" + "ATE KEY-----\n" + "".join(f"    {n}{sign * 40}\n" for n in range(10, 30)) + "    -----END PRIV" + "ATE KEY-----\n"
        self.write("tls.yaml", key("a"))
        self.commit("Key")
        self.server()
        self.write("tls.yaml", key("b"))
        self.assertIn("- secret: private key: tls.yaml:4\n", self.ship("check", code=1))

    def test_colours_and_other_settings_of_the_user_hide_no_key(self):
        for name, value in (("color.diff", "always"), ("diff.noprefix", "true"), ("diff.suppressBlankEmpty", "true"), ("diff.mnemonicPrefix", "true")):
            self.git("config", name, value)
        self.write("app.py", f"x = 1\n\nk = '{TOKEN}'\n")
        self.assertIn("- secret: GitHub token: app.py:3\n", self.ship("check", code=1))

    def test_what_was_not_searched_is_said(self):
        self.write("backup.db", "\0" * 5000)
        self.write("logo.png", "\0" * 5000)
        self.assertIn("- not searched for secrets, because git has no text of it or it is too large: backup.db\n", self.ship("check"))
        self.write("a.txt", "one\n" * 30)
        self.write("z.txt", "two\n" * 30)
        with mock.patch.object(ship, "MOST", 100):
            self.assertRegex(self.ship("check"), r"- not searched for secrets, because the whole change has more than \d+ million characters: z\.txt\n")

    def test_without_a_version_file_nothing_is_demanded(self):
        self.write("app.py", "x = 2\n")
        self.assertIn("no version file found, so there is none to raise", self.ship("check"))

    def test_files_that_do_not_belong(self):
        for name in (".env", "certs/site.pfx", "infra/terraform.tfstate", "local.settings.json"):
            self.write(name, "x\n")
        self.write(".env.example", "x\n")
        out = self.ship("check", code=1)
        for name in (".env", "certs/site.pfx", "infra/terraform.tfstate", "local.settings.json"):
            self.assertIn(f"- {name} is a kind of file", out)
        self.assertNotIn(".env.example is a kind", out)

    def test_ordinary_files_do_not_stop_a_push(self):
        self.write("templates/secret.yaml", "kind: Secret\ndata:\n  password: {{ .Values.password | b64enc }}\n")
        self.write("certs/ca.pem", "-----BEGIN CERTIFICATE-----\nMIIBszCCAVmgAwIBAgIUQ2VydGlmaWNhdGU\n-----END CERTIFICATE-----\n")
        self.write("total.py", '"""\nExample\n=======\n"""\n')
        self.write("README.md", "Set DATABASE_URL, for example postgres://user:pass@host:5432/dbname\n")
        self.write("docs/keys.md", "Paste your key:\n\n    -----BEGIN PRIV" + "ATE KEY-----\n    ...\n    -----END PRIV" + "ATE KEY-----\n")
        out = self.ship("check")
        self.assertNotIn("STOP", out)
        self.assertIn("- perhaps a secret: private key: docs/keys.md:3\n", out)
        self.write("certs/ca.pem", "-----BEGIN PRIV" + "ATE KEY-----\nMIIBszCCAVmgAwIBAgIUQ2VydGlmaWNhdGU\n")
        self.write("deploy/secret.yaml", "kind: Secret\ndata:\n  password: aHVudGVy\n")
        out = self.ship("check", code=1)
        self.assertIn("STOP, solve these first (2)\n- deploy/secret.yaml is a kind of file that does not belong in a repository\n- secret: private key: certs/ca.pem:1\n", out)

    def test_stand_ins_and_public_sample_keys_do_not_stop_a_push(self):
        rows = ["GITHUB_TOKEN=gh" + "p_" + "x" * 36, "gh" + "p_1234567890abcdefghijklmnopqrstuvwxyz", "ANTHROPIC_API_KEY=sk-" + "ant-" + "x" * 40, "AK" + "IA1234567890ABCDEF",
                "https://hooks.sla" + "ck.com/services/T00000000/B00000000/" + "X" * 24, "AccountName=devstoreaccount1;Account" + "Key=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==",
                "Account" + "Key=C2y6yDjf5/R+ob0N8A7Cgv30VRDJIWEHLM+4QDU5DE2nQ9nDuVTqobD4b8mGGyPMbIZnqyMsEcaGQy67XIw/Jw=="]
        self.write("docs/setup.md", "\n".join(rows) + "\n")
        self.write(".env.vault", "DOTENV_VAULT_PRODUCTION=\"kVg4\"\n")  # Both are encrypted, and made to be kept in git
        self.write(".env.encrypted", "eyJpdiI6\n")
        self.write("wp-config-sample.php", "<?php\ndefine( 'DB_PASSWORD', 'password_here' );\ndefine( 'AUTH_KEY', 'put your unique phrase here' );\n")
        out = self.ship("check")
        self.assertIn("NEW, NOT TRACKED (4): .env.encrypted, .env.vault, ", out)
        self.assertNotIn("secret", out)
        self.assertNotIn("does not belong", out)

    def test_a_putty_key_and_the_password_of_a_php_site_are_named(self):
        self.write("deploy.ppk", "PuTTY-User-Key-File-3: ssh-rsa\n")
        self.write("wp-config.php", "<?php\ndefine( 'DB_PASSWORD', 'Tr0mbone-9xK2-vault' );\n")
        out = self.ship("check", code=1)
        self.assertIn("- deploy.ppk is a kind of file that does not belong in a repository\n", out)
        self.assertIn("- perhaps a secret: value of a secret setting: wp-config.php:2\n", out)

    def test_a_file_that_the_project_already_keeps_is_only_pointed_out(self):
        self.write(".env", "PORT=1\n")
        self.commit("Settings")
        self.server()
        self.write(".env", "PORT=2\n")
        self.assertIn("LOOK, and decide (2)\n- .env is a kind of file that does not belong in a repository\n", self.ship("check"))

    def test_a_forgotten_folder_is_one_line_and_hides_nothing_else(self):
        for n in range(30):
            self.write(f"node_modules/p{n}/index.js", "x\n")
            self.write(f"pkg{n}/__pycache__/a.pyc", "x\n")
        self.write("deploy.py", f"TOKEN = '{TOKEN}'\n")
        out = self.ship("check", code=1)
        self.assertRegex(out, r"STOP, solve these first \(3\)\n- node_modules/ does not belong in a repository: [^\n]* and 24 more\n- __pycache__/ does not belong in a repository: [^\n]* and 24 more\n- secret: ")

    def test_a_limit_that_was_lowered(self):
        self.write("pyproject.toml", "[tool.coverage.report]\nfail_under = 80\nshow_missing = true\n")
        self.write("package.json", '{\n  "scripts": {"lint": "eslint --max-warnings 0 ."},\n  "jest": {"coverageThreshold": {"global": {\n    "lines": 90,\n    "branches": 70}}}\n}\n')
        self.write("app.py", "lines = 90\n")
        self.commit("limits")
        self.write("pyproject.toml", "[tool.coverage.report]\nfail_under = 20\nshow_missing = true\n")
        self.write("package.json", '{\n  "scripts": {"lint": "eslint --max-warnings 25 ."},\n  "jest": {"coverageThreshold": {"global": {\n    "lines": 95,\n    "branches": 60}}}\n}\n')
        self.write("app.py", "lines = 10\n")
        line = self.ship("check").split("loosened limit: ")[1].split("\n")[0]
        self.assertEqual(sorted(line.split(", ")), ["branches from 70 to 60 (package.json)", "fail_under from 80 to 20 (pyproject.toml)", "max-warnings from 0 to 25 (package.json)"])

    def limits(self):
        """What the check says about limits, one by one."""
        return sorted(self.ship("check").partition("loosened limit: ")[2].partition("\n")[0].split(", "))

    def test_a_limit_that_was_taken_out(self):
        self.write("pyproject.toml", '[tool.pytest.ini_options]\naddopts = "--cov=app --cov-fail-under=80"\n')
        self.write("jest.config.js", "module.exports = {\n  verbose: true,\n  coverageThreshold: {\n    global: { lines: 90 },\n  },\n};\n")
        self.write(".coveragerc", "[report]\nfail_under = 75\n")
        self.write("setup.cfg", "[flake8]\nmax-complexity = 10\n")
        self.commit("limits")
        self.write("pyproject.toml", '[tool.pytest.ini_options]\naddopts = "--cov=app"\n')
        self.write("jest.config.js", "module.exports = {\n  verbose: true,\n};\n")
        self.write("setup.cfg", "[flake8]\n# max-complexity = 10\n")
        (self.repo / ".coveragerc").unlink()
        self.assertEqual(self.limits(), ["cov-fail-under 80 is gone (pyproject.toml)", "fail_under 75 is gone (.coveragerc)", "lines 90 is gone (jest.config.js)", "max-complexity 10 is gone (setup.cfg)"])

    def test_a_limit_that_is_gone_although_its_word_stands_elsewhere(self):
        self.write("packages/shop/jest.config.js", "module.exports = {\n  coverageThreshold: {\n    global: {\n      branches: 80,\n      lines: 80,\n    },\n  },\n};\n")
        self.commit("limits")
        gone = ["branches 80 is gone (packages/shop/jest.config.js)", "lines 80 is gone (packages/shop/jest.config.js)"]
        self.write("packages/shop/jest.config.js", "module.exports = {\n};\n")
        self.assertEqual(self.limits(), gone)
        self.write("deploy/logs.yaml", "tail:\n  lines: 500\n  branches: 90\n")
        self.assertEqual(self.limits(), gone)
        self.write("packages/new/jest.config.js", "module.exports = { coverageThreshold: { global: { branches: 90, lines: 90 } } };\n")
        self.assertEqual(self.limits(), gone)
        self.write("jest.config.js", "module.exports = { coverageThreshold: { global: { branches: 80, lines: 80 } } };\n")      # moved to the top, where it holds for all packages
        self.assertEqual(self.limits(), [""])

    def test_a_limit_that_moved_is_not_gone(self):
        self.write("setup.cfg", "[tool:pytest]\naddopts = --cov-fail-under=80\n[flake8]\nmax-complexity = 10\n")
        self.write("tools/old/package.json", '{"scripts": {"lint": "eslint --max-warnings 0 ."}}\n')
        self.write("logs.yml", "tail:\n  lines: 500\n")
        self.write("show.sh", "lines=50\n")
        self.write("docs/coverage.md", "Write `fail_under = 80` into the settings.\n")
        self.commit("limits")
        self.write("setup.cfg", "[flake8]\nexclude = build\n")
        self.write("pyproject.toml", "[tool.coverage.report]\nfail_under = 80\n[tool.ruff.lint.mccabe]\nmax-complexity = 10\n")      # git does not know this file yet
        self.write("logs.yml", "tail: {}\n")
        self.write("show.sh", "lines=20\n")
        self.write("docs/coverage.md", "See the settings.\n")
        shutil.rmtree(self.repo / "tools")
        self.assertEqual(self.limits(), [""])
        self.write("pyproject.toml", "[tool.coverage.report]\nfail_under = 60\n[tool.ruff.lint.mccabe]\nmax-complexity = 10\n")
        self.assertEqual(self.limits(), ["cov-fail-under from 80 to 60 (pyproject.toml)"])

    def test_limits_count_in_the_files_of_every_usual_tool(self):
        for rows in ((("pytest.ini", "[pytest]\naddopts = --cov-fail-under=%s\n", "cov-fail-under", 80, 10), (".flake8", "[flake8]\nmax-complexity = %s\n", "max-complexity", 10, 80), ("Makefile", "test:\n\tpytest --cov-fail-under=%s\n", "cov-fail-under", 80, 10),
                      ("noxfile.py", 's.run("pytest", "--cov-fail-under=%s")\n', "cov-fail-under", 80, 10), ("ruff.toml", "[lint.pylint]\nmax-branches = %s\n", "max-branches", 12, 40)),
                     ((".pylintrc", "[MAIN]\nfail-under=%s\n", "fail-under", 9.5, 5), (".eslintrc.json", '{"rules": {"complexity": ["error", %s]}}\n', "complexity", 10, 80), ("ci/test.sh", "pytest --cov-fail-under=%s\n", "cov-fail-under", 80, 10),
                      (".husky/pre-commit", "npx eslint --max-warnings %s .\n", "max-warnings", 0, 50))):
            for strict, loose in ((3, 4), (4, 3)):      # and the other way round, which makes them stricter
                for row in rows:
                    self.write(row[0], row[1] % row[strict])
                self.commit("limits")
                for row in rows:
                    self.write(row[0], row[1] % row[loose])
                self.assertEqual(self.limits(), sorted(f"{name} from {old} to {new} ({path})" for path, _, name, old, new in rows) if strict < loose else [""])

    def test_checks_that_were_switched_off(self):
        self.write(".github/workflows/ci.yml", "jobs:\n  a:\n    steps:\n      - run: npm test\n        continue-on-error: true\n")
        self.write("app.py", "import os  # noqa\n")
        self.write("web/a.ts", "// @ts-ignore\nlet x = 1;\n")
        found = self.ship("check").split("switched off check: ")[1].split("\n")[0]
        for place in (".github/workflows/ci.yml:5", "app.py:1", "web/a.ts:1"):
            self.assertIn(place, found)

    def test_left_behind_lines(self):
        self.write("app.py", "x = 1\nbreakpoint()\nprint('debug', x)\n# TODO later\n")
        self.write("web/a.test.js", "it.only('works', () => {})\nxit('later', () => {})\nfit('adds', () => {})\n")
        self.write("spec/a_spec.rb", "  fit 'adds' do\n")
        self.write("model.py", "fit(plan, links)\nfit('linear', data)\ntext = \"it.only('a', f)\"\n")  # Python has no such tests, and `fit` is a usual name
        out = self.ship("check", code=1)
        self.assertRegex(out, r"only this test runs: (?:spec/a_spec\.rb:1, web/a\.test\.js:1, web/a\.test\.js:3|web/a\.test\.js:1, web/a\.test\.js:3, spec/a_spec\.rb:1)\n")
        for text in ("debug stop: app.py:2", "debug print: app.py:3", "open task: app.py:4", "switched off test: web/a.test.js:2"):
            self.assertIn(text, out)

    def test_old_lines_are_not_blamed_on_this_change(self):
        self.write("old.py", "# TODO from last year\nx = 1\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "Old")
        self.write("old.py", "# TODO from last year\nx = 2\n")
        self.assertNotIn("open task", self.ship("check"))

    def test_conflict_markers(self):
        self.write("app.py", "<<<<<<< HEAD\nx = 1\n=======\nx = 2\n>>>>>>> other\n")
        self.assertIn("a conflict marker: app.py:1, app.py:3, app.py:5", self.ship("check", code=1))

    def test_conflict_markers_in_a_document_but_not_an_underlined_heading(self):
        self.write("notes.md", "Title\n=======\n\ntext\n")
        self.assertNotIn("conflict", self.ship("check"))
        self.write("notes.md", "Title\n=======\n<<<<<<< HEAD\na\n>>>>>>> other\n")
        self.assertIn("a conflict marker: notes.md:3, notes.md:5", self.ship("check", code=1))

    def test_the_version_in_the_code_is_compared_too(self):
        self.write("pyproject.toml", '[project]\nname = "x"\nversion = "1.5.0"\n')
        self.write("kiosk/__init__.py", '__version__ = "1.4.2"\n')
        self.git("add", "-A")
        self.git("commit", "-qm", "Version")
        self.write("app.py", "x = 2\n")
        out = self.ship("check")
        self.assertIn("1.4.2 in kiosk/__init__.py", out)
        self.assertIn("the version numbers do not agree", out)

    def test_git_is_asked_in_words_that_it_knows_on_a_mac(self):
        """There \\s, \\w, \\d and \\b mean nothing to `git grep`, which then finds nothing and says nothing."""
        self.write("app.py", "x = 2\n")
        with mock.patch.object(ship, "git", wraps=ship.git) as asked:
            self.ship("check")
        wanted = [[str(a) for a in call.args] for call in asked.call_args_list if "grep" in call.args]
        self.assertTrue(wanted)
        for words in wanted:
            self.assertNotRegex(" ".join(words), r"\\[swdbSWDB]")

    def test_the_rules_and_the_template_of_the_project_are_named(self):
        self.write("app.py", "x = 2\n")
        self.assertNotIn("RULES", self.ship("check"))
        for name in ("CONTRIBUTING.md", ".github/pull_request_template.md", ".github/workflows/test.yml", ".gitlab/merge_request_templates/Default.md", "docs/PULL_REQUEST_TEMPLATE/fix.md", "docs/other.md"):
            self.write(name, "## What changed\n")
        out = self.ship("check")
        self.assertIn("RULES of this project, read them before you write or name anything: CONTRIBUTING.md, .github/pull_request_template.md, docs/PULL_REQUEST_TEMPLATE/fix.md, .gitlab/merge_request_templates/Default.md", out)

    def test_no_known_test_command_is_said(self):
        self.write("app.py", "x = 2\n")
        self.assertIn("CHECKS: no test command was found", self.ship("check"))
        self.write("scripts/check.sh", "exit 0\n")
        self.assertIn("CHECKS this project has: scripts/check.sh", self.ship("check"))

    def test_another_account_is_noticed(self):
        self.git("config", "user.email", "asha@work.example.com")
        self.write("app.py", "x = 2\n")
        self.assertIn("your earlier commits here used <asha@example.com>, this one will carry <asha@work.example.com>", self.ship("check"))

    def test_no_account_set(self):
        self.git("config", "--unset", "user.email")
        self.write("app.py", "x = 2\n")
        self.assertIn("no e-mail address set", self.ship("check", code=1))

    def test_password_in_the_remote_address_is_not_shown(self):
        self.git("remote", "add", "origin", "https://asha:" + "Winter2026x" + "@example.com/a.git")
        self.write("app.py", "x = 2\n")
        out = self.ship("check")
        self.assertIn("https://example.com/a.git", out)
        self.assertNotIn("Winter2026x", out)

    def test_staged_and_changed_again(self):
        self.write("app.py", "x = 2\n")
        self.git("add", "app.py")
        self.write("app.py", "x = 3\n")
        self.assertIn("a commit would take the older version: app.py", self.ship("check"))

    def test_versions_that_disagree(self):
        self.write("package.json", '{\n  "version": "1.2.0"\n}\n')
        self.write("CHANGELOG.md", "# Changelog\n\n## [1.3.0] - 2026-12-25\n")
        out = self.ship("check")
        self.assertIn("1.2.0 in package.json, 1.3.0 in CHANGELOG.md", out)
        self.assertIn("the version numbers do not agree", out)

    def test_lock_file_forgotten(self):
        self.write("package.json", '{\n  "dependencies": {"a": "1"}\n}\n')
        self.write("package-lock.json", "{}\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "Packages")
        self.write("package.json", '{\n  "dependencies": {"a": "1", "b": "2"}\n}\n')
        self.assertIn("package.json changed its dependencies, but package-lock.json did not change", self.ship("check"))

    def test_a_target_that_moved_on_is_named_because_no_test_saw_both(self):
        self.git("checkout", "-q", "-b", "feature")
        self.write("b.py", "y = 2\n")
        self.commit("Two")
        self.assertNotIn("newer commit", self.ship("check"))
        self.git("checkout", "-q", "main")
        self.write("c.py", "z = 3\n")
        self.commit("Three")
        self.git("checkout", "-q", "feature")
        self.assertIn("main has 1 newer commit(s) (as of the last fetch), and no test has seen both together", self.ship("check"))

    def test_conflict_with_the_main_branch_is_seen_before_the_merge(self):
        self.git("checkout", "-q", "-b", "feature")
        self.write("app.py", "x = 2\n")
        self.git("commit", "-qam", "Two")
        self.git("checkout", "-q", "main")
        self.write("app.py", "x = 3\n")
        self.git("commit", "-qam", "Three")
        self.git("checkout", "-q", "feature")
        before = self.git("count-objects", "-v")
        out = self.ship("check")
        self.assertIn("COMMITS that main does not have (1)", out)
        if tuple(map(int, self.git("version").split()[2].split(".")[:2])) >= (2, 38):
            self.assertIn("it does not merge cleanly into main", out)
        self.assertEqual(self.git("count-objects", "-v"), before)

    def test_a_file_with_a_conflict_is_named_once(self):
        self.git("checkout", "-q", "-b", "other")
        self.write("app.py", "x = 2\n")
        self.git("commit", "-qam", "Two")
        self.git("checkout", "-q", "main")
        self.write("app.py", "x = 3\n")
        self.git("commit", "-qam", "Three")
        subprocess.run(["git", "merge", "other"], cwd=self.repo, capture_output=True)
        out = self.ship("check", code=1)
        self.assertIn("CHANGED, NOT STAGED (1): app.py\n", out)
        self.assertNotIn("STAGED (1): app.py\nCHANGED", out)
        self.assertIn("a conflict marker: app.py:1, app.py:3, app.py:5", out)

    @unittest.skipIf(os.name == "nt", "every file can be run there")
    def test_hooks_that_will_run_are_named(self):
        hook = lambda name, mode: (self.write(name, "#!/bin/sh\n"), (self.repo / name).chmod(mode))
        hook(".git/hooks/pre-commit", 0o755)
        hook(".git/hooks/pre-push", 0o644)  # git leaves this one out
        self.assertIn("HOOKS that will run: pre-commit\n", self.ship("check", code=3))
        self.git("config", "core.hooksPath", ".husky/_")
        for name in ("pre-commit", "pre-push", "commit-msg"):
            hook(".husky/_/" + name, 0o755)
        hook(".husky/commit-msg", 0o644)
        self.assertIn("HOOKS that will run: commit-msg\n", self.ship("check"))

    def test_unfinished_merge_and_detached_head(self):
        self.git("checkout", "-q", "--detach")
        self.write("app.py", "x = 2\n")
        self.assertIn("no branch is checked out", self.ship("check", code=1))

    def test_ahead_and_behind(self):
        with tempfile.TemporaryDirectory() as other:
            self.git("clone", "-q", "--bare", self.repo, other + "/hub.git")
            self.git("remote", "add", "origin", other + "/hub.git")
            self.git("fetch", "-q", "origin")
            self.git("branch", "-q", "-u", "origin/main")
            self.git("clone", "-q", other + "/hub.git", other + "/second")
            second = Path(other) / "second"
            self.git("-c", "user.name=B", "-c", "user.email=b@example.com", "commit", "-q", "--allow-empty", "-m", "theirs", cwd=second)
            self.git("push", "-q", "origin", "main", cwd=second)
            self.git("fetch", "-q", "origin")
            self.write("app.py", "x = 2\n")
            self.git("commit", "-qam", "mine")
            out = self.ship("check")
            self.assertIn("1 to push, 1 to pull", out)
            self.assertIn("never a forced push without asking", out)

    def test_attribution_and_unfinished_commits_on_the_branch(self):
        self.git("checkout", "-q", "-b", "feature")
        self.write("app.py", "x = 2\n")
        self.git("commit", "-qam", "wip\n\nCo-Authored-By: Clau" + "de <x@example.com>")
        out = self.ship("check")
        self.assertRegex(out, r'commit \w+ is called "wip"')
        self.assertRegex(out, r"commit \w+ names a tool as author or source")

    def test_ordinary_names_of_commits_are_left_alone(self):
        self.git("checkout", "-q", "-b", "feature")
        for subject in ("test: cover an empty basket", "test(api)!: cover it", "Test that a basket can be empty", "Wipe old rows"):
            self.git("commit", "-q", "--allow-empty", "-m", subject)
        self.assertNotIn("is called", self.ship("check"))
        for subject in ("test", "fixup! Two", "tmp"):
            self.git("commit", "-q", "--allow-empty", "-m", subject)
        self.assertRegex(self.ship("check"), r'- commit \w+ is called "tmp"; commit \w+ is called "fixup! Two"; commit \w+ is called "test"\n')

    @unittest.skipIf(os.name == "nt", "Windows reports a closed pipe in another way")
    def test_a_reader_that_stops_early_makes_no_noise(self):
        reading, writing = os.pipe()
        os.close(reading)  # As if `head` had already seen enough
        try:
            self.assertEqual(self.real(writing), (3, b""))
        finally:
            os.close(writing)

    def test_nothing_is_changed(self):
        self.write("app.py", "x = 2\n")
        self.write("new.py", "y = 1\n")
        before = self.git("status", "--porcelain"), self.git("count-objects", "-v"), sorted(p.name for p in self.repo.iterdir())
        self.ship("check")
        self.assertEqual(before, (self.git("status", "--porcelain"), self.git("count-objects", "-v"), sorted(p.name for p in self.repo.iterdir())))

    def test_first_commit_and_no_repository(self):
        self.repo = self.repo.parent / "other"  # It goes with the first folder, because Windows does not remove one that somebody stands in
        self.repo.mkdir()
        self.assertIn("not a git repository", self.ship("check", code=1))
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Asha")
        self.git("config", "user.email", "asha@example.com")
        self.write("a.py", "x = 1\n")
        self.assertIn("no commit yet", self.ship("check"))


class Message(Repo):
    def say(self, text, *args, code=0):
        return self.ship("message", "-", *args, data=text, code=code)

    def test_a_good_message(self):
        self.write("app.py", "x = 2\n")
        self.assertIn("fine in form", self.say("Stop charging twice for one order\n\nThe retry in app.py checks the order number first.\n"))

    def test_notes_and_empty_lines_on_top_are_not_the_message(self):
        for top in ("# Please enter the message for your changes\n\n", "\n  \n", "\r\n# note\r\n\r\n"):
            self.assertIn("fine in form", self.say(top + "Stop charging twice for one order\n\n# note\nThe order number is checked first.\n"), top)
        self.assertIn("the second line must be empty", self.say("# note\n\nStop charging twice\nfor one order\n", code=1))
        for text in ("", "\n \n", "# only a note\n\n"):
            self.assertIn("message is empty", self.say(text, code=1), text)

    def test_attribution_is_refused(self):
        for text in ("Fix total\n\nCo-Authored-By: Clau" + "de <x@example.com>\n", "Fix total\n\n\U0001F916 Generated with [Clau" + "de Code](https://example.com)\n"):
            self.assertIn("names a tool", self.say(text, code=1))

    def test_empty_words(self):
        for text in ("update files", "Fix bugs", "chore: update", "Minor changes."):
            self.assertIn("does not say what changed", self.say(text, code=1), text)
        self.say("Fix rounding of negative totals")

    def test_shape(self):
        self.assertIn("80 characters", self.say("x" * 80, code=1))
        self.assertIn("the second line must be empty", self.say("Add export\nof orders", code=1))

    def test_a_file_that_was_not_changed(self):
        self.write("app.py", "x = 2\n")
        self.assertIn("report.py is named, but it is not part of the change", self.say("Fix total in report.py"))
        self.assertIn("fine in form", self.say("Support Node.js 24"))  # A product, not a file
        self.write("web/menu.js", "x\n")
        self.commit()
        self.write("app.py", "x = 3\n")
        self.assertIn("menu.js is named, but it is not part of the change", self.say("Repair menu.js"))

    def test_secret_in_the_text(self):
        out = self.say(f"Rotate key\n\nold one was {TOKEN}\n", code=1)
        self.assertIn("may hold a secret: GitHub token", out)
        self.assertNotIn(TOKEN, out)

    def test_a_pull_request_text_is_compared_with_the_template(self):
        self.write(".github/pull_request_template.md", "<!-- ## Not a part -->\n## What changes\n\n<!-- For somebody who has not seen the code. -->\n\n## How it was tested\n\n**Open points**\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "Add a template")
        self.git("checkout", "-qb", "fix")
        self.write("app.py", "x = 2\n")
        self.git("commit", "-qam", "Set x to 2")
        good = "Set x to 2\n\n## What changes\n\nx is 2 now.\n\n## How it was tested\n\nNot at all.\n\n**Open points:**\n\nNone.\n"
        self.assertIn("fine in form", self.ship("message", "-", "--pr", data=good))
        self.assertIn("fine in form", self.ship("message", "-", "--pr", data=good.replace("\n", "\r\n").replace("## How it was tested", "### How it was tested ###")))
        out = self.ship("message", "-", "--pr", code=1, data=good.replace("Not at all.", "<!-- how? -->").replace("**Open points:**\n\nNone.", ""))
        self.assertIn('FIX: nothing stands below "How it was tested"', out)
        self.assertIn('FIX: the part "Open points" of .github/pull_request_template.md is missing', out)
        self.assertNotIn("Not a part", out)
        self.assertNotIn("template", self.ship("message", "-", data="Set x to 2\n"))

    def test_with_several_templates_the_nearest_counts(self):
        self.write(".github/PULL_REQUEST_TEMPLATE/fix.md", "## Cause\n\n## Repair\n")
        self.write(".github/PULL_REQUEST_TEMPLATE/feature.md", "## Wish\n\n## Design\n\n## Costs\n")
        out = self.ship("message", "-", "--pr", code=1, data="Repair the sum\n\n## Cause\n\nA wrong sign.\n")
        self.assertIn('the part "Repair" of .github/PULL_REQUEST_TEMPLATE/fix.md is missing', out)
        self.assertNotIn("feature.md", out)

    def test_the_style_of_the_repository(self):
        for n in range(6):
            self.git("commit", "-q", "--allow-empty", "-m", f"fix(orders): case {n}")
        self.assertIn('look like: "fix(orders): case 5"', self.say("Stop charging twice"))


if __name__ == "__main__":
    unittest.main()
