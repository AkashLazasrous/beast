"""The approval guard: options that only look like a rehearsal, and its own temporary folders."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUARD = ROOT / "skills" / "beast" / "scripts" / "guard.py"
spec = importlib.util.spec_from_file_location("guard_more", GUARD)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


def judge(command, tool="Bash"):
    guard.PLACES[:] = [tempfile.gettempdir()]
    return guard.effects(tool, {"command": command})


class Push(unittest.TestCase):
    def test_real_pushes(self):
        for c in ("git push -f -o -n origin main", "git push -o x -o -n origin main", "git push -fo -n origin main", "git push -on origin main", "git push -fn --no-dry-run origin main",
                  "git push --dry-run --no-dry-run", "git push --push-option --dry-run origin main", "git push --repo -n main", "git push origin +main", "git push --repo=origin +main",
                  "git push -- -n", "git -C ../x push -f -o -n origin main"):
            self.assertIn(guard.PUSH, judge(c), c)

    def test_rehearsals(self):
        for c in ("git push -n origin main", "git push -f -n origin main", "git push -fn origin main", "git push --dry-run -f origin main", "git push -f --dry-run origin main", "git push --help",
                  "git push -o x -n origin main", "git push --no-dry-run -n", "git clean -fdn", "git clean -f -n", "git clean -n -e '*.log'"):
            self.assertEqual(judge(c), [], c)

    def test_clean(self):
        for c in ("git clean -fd", "git clean -f -e -n", "git clean -fdx --exclude -n"):
            self.assertIn(guard.GIT, judge(c), c)


class Runners(unittest.TestCase):
    """beast's own scripts can start a command, so the guard has to look at that command."""

    def test_the_command_behind_the_script(self):
        own = str(ROOT / "skills").replace("\\", "/")
        for script in (own + "/beast-prove/scripts/prove.py", "skills/beast-prove/scripts/prove.py", "~/.claude/plugins/cache/beast/beast/4.0.0/skills/beast-prove/scripts/prove.py"):
            for c, want in (("git push origin main", guard.PUSH), ('"npm test && git push"', guard.PUSH), ("npm publish", guard.PUBLISH), ("terraform apply -auto-approve", guard.CLOUD)):
                self.assertIn(want, judge(f'python3 "{script}" run --claim "it works" -- {c}' if "~" not in script else f"python3 {script} run -- {c}"), (script, c))
            self.assertEqual(judge(f'python3 "{script}" run --claim "git push works" -- npm test'), [], script)
        self.assertIn(guard.PUSH, judge(f'S="{own}/beast-prove/scripts/prove.py"; python3 "$S" run -- git push'))

    def test_the_family_is_not_judged_by_its_names(self):
        for name, args in (("ship", "check"), ("ship", "message note.txt --pr"), ("prove", "status"), ("review", "scope --base main"), ("humanize", "check a.txt b.txt")):
            script = str(ROOT / "skills" / f"beast-{name}" / "scripts" / f"{name}.py").replace("\\", "/")
            self.assertEqual(judge(f'python3 "{script}" {args}'), [], name)
        self.assertIn(guard.RELEASE, judge("python3 tools/beast-ship/scripts/ship.py check"))  # Someone else's file with the same name


class Bypass(unittest.TestCase):
    """Since 2.1.358 a question is shown in every mode. Before that it was passed over, so the guard has to refuse."""

    def answer(self, version):
        with tempfile.TemporaryDirectory(prefix="beast é ") as home:
            log = Path(home) / "log.jsonl"
            log.write_text(json.dumps({"type": "user", "version": version, "message": {"role": "user", "content": "<command-name>/beast:beast</command-name>"}}) + "\n", encoding="utf-8")
            call = {"hook_event_name": "PreToolUse", "session_id": "abc", "transcript_path": str(log), "cwd": home, "permission_mode": "bypassPermissions", "tool_name": "Bash",
                    "tool_input": {"command": "git push"}}
            r = subprocess.run([sys.executable, str(GUARD)], input=json.dumps(call), capture_output=True, text=True, encoding="utf-8", env={**os.environ, "HOME": home, "USERPROFILE": home})
            return json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"]

    def test_by_version(self):
        self.assertEqual([self.answer(v) for v in ("2.1.200", "2.1.357", "2.1.358", "2.2.0", "3.0.0", "unknown")], ["deny", "deny", "ask", "ask", "ask", "deny"])


class Wipes(unittest.TestCase):
    """Nothing brings these back, so no mode lets them through without a question."""

    def test_a_disk_a_home_folder_or_a_system_folder(self):
        for c in ("rm -rf /", "rm -rf ~", "rm -rf $HOME/", "rm -rf ~/Documents", "sudo rm -rf /etc", "bash -c 'rm -rf ~'", "dd if=/dev/zero of=/dev/sda", "mkfs.ext4 /dev/sdb1", "wipefs -a /dev/sdb",
                  "cat image > /dev/sda", "cat image >/dev/sda", "shred /dev/nvme0n1", "find ~ -delete"):
            self.assertIn(guard.WIPE, judge(c), c)
        for c in ("Remove-Item -Recurse -Force C:\\", "Remove-Item $env:USERPROFILE -Recurse", "ri -r -fo ~", "rd /s /q C:\\Users\\mira", "Format-Volume -DriveLetter D"):
            self.assertIn(guard.WIPE, judge(c, "PowerShell"), c)
        self.assertIn(guard.HIDDEN, judge("rm${IFS}-rf${IFS}/"))
        self.assertFalse({guard.WIPE, guard.HIDDEN} & guard.LOCAL)

    def test_ordinary_work_is_no_wipe(self):
        for c in ("rm -rf build", "rm -rf ~/work/shop/dist", "rm -rf /home/mira/old", "find ~ -name '*.tmp' -delete", "dd if=/dev/sda of=backup.img", "OLD=$IFS; IFS=,; read a b < f; IFS=$OLD"):
            self.assertFalse({guard.WIPE, guard.HIDDEN} & set(judge(c)), c)
        for c in ("Remove-Item -Recurse C:\\work\\shop\\bin", "Remove-Item C:\\Users\\mira\\work\\dist -Recurse", "Clear-Content C:\\"):
            self.assertEqual(judge(c, "PowerShell"), [guard.DELETE], c)


class Temporary(unittest.TestCase):
    def test_a_folder_that_the_command_made_itself(self):
        for c in ('S=$(mktemp -d); touch "$S/a"; rm -rf "$S"', 'W=$(mktemp -d) && cd "$W" && ls && rm -rf "$W"', 'T="$(mktemp -d)"; rm -rf "${T}/x" "$T"', "T=`mktemp`; rm -f $T",
                  "rm -rf /tmp/tmp.Ab3dE5fG7h", "rm -rf -- /tmp/tmp.Ab3dE5fG7h/out"):
            self.assertEqual(judge(c), [], c)

    def test_anything_else_is_still_asked_about(self):
        for c in ("rm -rf /tmp/abc", "rm -rf /tmp/*", 'S=$(mktemp -d); rm -rf "$S" ~/x', 'S=$(mktemp -d); S=~/x; rm -rf "$S"', 'S=~/x; S=$(mktemp -d); rm -rf "$S"', 'S=$(mktemp -d); rm -rf "$S/../.."',
                  'S=$(mktemp -d); rm -rf "$S"$HOME', 'S=$(mktemp -d); for S in a b; do rm -rf "$S"; done', 'S=$(mktemp -d); read S < f; rm -rf "$S"', 'S=$(mktemp -d); rm -rf "$SRC"',
                  "rm -rf /tmp/tmp.Ab3dE5fG7h/../../home", 'S=$(mktemp -d; echo /home); rm -rf "$S"', "S=$(echo mktemp); rm -rf $S", "rm -rf", 'S=$(mktemp -d); unlink "$S/$X"', 'shred "$(mktemp)"'):
            self.assertIn(guard.DELETE, judge(c), c)

    @unittest.skipIf(os.name == "nt", "links need rights on Windows")
    def test_a_link_out_of_the_temporary_folder(self):
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="tmp.") as real, tempfile.TemporaryDirectory(dir="/tmp", prefix="keep") as keep:
            name = "/tmp/tmp.Zz9Yy8Xx7W"
            os.symlink(keep, name)
            try:
                self.assertIn(guard.DELETE, judge(f"rm -rf {name}/"))
            finally:
                os.unlink(name)
            self.assertTrue(real)


class Reported(unittest.TestCase):
    """Commands that made other guards stop for nothing, or let real damage through."""

    def test_text_about_a_command_is_no_command(self):
        for c in ("grep 'rm -rf ~' notes.md", 'rg "rm -rf /" src', "git grep 'git push --force'", 'echo "Never run git push --force on main" >> docs/rules.md', "gh pr checks 41", "az repos pr list --status active"):
            self.assertEqual(judge(c), [], c)

    def test_real_changes(self):
        for c in ('git commit -m "fix: prevent drop table in migration"', "psql -c \"DELETE FROM customers WHERE status = 'suspended'\"", "psql -f cleanup.sql", "gh pr merge 41 --auto --squash",
                  "az repos pr create --source-branch feature/x --target-branch main"):
            self.assertTrue(judge(c), c)
        self.assertEqual(judge('git commit -m "fix: prevent drop table in migration"'), [guard.GIT])
        for c in ("Remove-Item -Recurse -Force C:\\proj", "gci | ri -r -fo", "git push --force origin main"):
            self.assertTrue(judge(c, "PowerShell"), c)

    def test_it_reads_its_input_and_answers_in_the_form_that_claude_code_accepts(self):
        with tempfile.TemporaryDirectory() as home:
            env = {**os.environ, "HOME": home, "USERPROFILE": home, "PYTHONDONTWRITEBYTECODE": "1"}
            send = lambda call: subprocess.run([sys.executable, str(GUARD)], input=json.dumps(call), env=env, capture_output=True, text=True, encoding="utf-8").stdout
            send({"hook_event_name": "UserPromptExpansion", "command_name": "beast", "session_id": "s1", "cwd": home})
            out = json.loads(send({"hook_event_name": "PreToolUse", "tool_name": "PowerShell", "tool_input": {"command": "git push --force origin main"}, "session_id": "s1", "cwd": home,
                                   "transcript_path": home + "/none.jsonl"}))
            self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "PreToolUse")
            self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "ask")


if __name__ == "__main__":
    unittest.main()
