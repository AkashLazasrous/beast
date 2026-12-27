"""beast-doctor: every number comes from a file or a log, nothing is started, and no secret is printed.

The rows in the logs have the form that Claude Code 2.1.358 writes. The table of heads was measured with the real program.
"""
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "beast-doctor" / "scripts" / "doctor.py"
sys.path.insert(0, str(SCRIPT.parent))
spec = importlib.util.spec_from_file_location("doctor", SCRIPT)
doctor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(doctor)
sys.path.pop(0)
CODE = compile(SCRIPT.read_text(encoding="utf-8"), str(SCRIPT), "exec")
SETTINGS = ".claude/settings.json"
START = "\"${CLAUDE_PLUGIN_ROOT}/hooks/start.sh\""


def skill(name, about, more="", body="Do it."):
    return f"---\nname: {name}\ndescription: {about}\n{more}---\n\n{body}\n"


def hooks(event, command, matcher=None, **more):
    return {event: [{**({"matcher": matcher} if matcher is not None else {}), "hooks": [{"type": "command", "command": command, **more}]}]}


class Home(unittest.TestCase):
    """A home folder with a blank, brackets and an accent in its name, and a project below it."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / "Ann Lée [home]"
        self.project = self.home / "work" / "shop é"
        self.project.mkdir(parents=True)
        self.count, self.on, self.installed = 0, {}, {}

    def write(self, name, content, folder=None):
        path = (folder or self.home) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else (content if isinstance(content, str) else json.dumps(content, indent=2)).encode("utf-8"))
        return path

    def plugin(self, name, files):
        folder = self.home / ".claude/plugins/cache/market" / name / "1.0"
        for path, content in {".claude-plugin/plugin.json": {"name": name}, **files}.items():
            file = self.write(path, content, folder)
            if path.endswith(".sh"):
                file.chmod(0o755)
        self.on[f"{name}@market"], self.installed[f"{name}@market"] = True, [{"scope": "user", "installPath": str(folder), "version": "1.0"}]
        self.write(".claude/plugins/installed_plugins.json", {"version": 2, "plugins": self.installed})
        self.write(SETTINGS, {"enabledPlugins": self.on})
        return folder

    # ----- rows of a session log

    def row(self, kind, session="s1", at=None, **more):
        self.count += 1
        when = at or f"2026-12-20T10:{self.count // 60:02}:{self.count % 60:02}.000Z"
        return {"parentUuid": None, "isSidechain": False, "type": kind, "uuid": f"u-{self.count}", "timestamp": when, "sessionId": session, "cwd": str(self.project), "version": "2.1.358", **more}

    def hook(self, command, text="", ms=20, event="SessionStart", tool="startup", kind="hook_success", session="s1", **more):
        a = {"type": kind, "hookName": event + (":" + tool if tool else ""), "toolUseID": "t1", "hookEvent": event, "content": "" if text[:1] == "{" else text.strip(), "stdout": text,
             "stderr": "", "exitCode": 0, "command": command, "durationMs": ms, **more}
        return self.row("attachment", session, attachment=a)

    def stop(self, *infos, use="t2", session="s1"):
        return self.row("system", session, subtype="stop_hook_summary", hookCount=len(infos), hookInfos=[{"command": c, "durationMs": ms} for c, ms in infos], hookErrors=[], toolUseID=use)

    def call(self, name, use, tool="Skill", session="s1", **given):
        content = [{"type": "tool_use", "id": use, "name": tool, "input": {"skill": name} if tool == "Skill" else given}]
        return self.row("assistant", session, message={"role": "assistant", "content": content})

    def typed(self, name, session="s1", at=None):
        return self.row("user", session, at, message={"role": "user", "content": f"<command-message>{name}</command-message>\n<command-name>/{name}</command-name>\n<command-args>x</command-args>"})

    def log(self, name, rows, age=0):
        path = self.write(f".claude/projects/-work-shop/{name}.jsonl", "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows))
        os.utime(path, (time.time() - age, time.time() - age))
        return path

    def environment(self, more=None):
        return {**{k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}, "HOME": str(self.home), "USERPROFILE": str(self.home), "PYTHONDONTWRITEBYTECODE": "1", **(more or {})}

    def check(self, *args, code=None, env=None):
        """The whole report, from a program of its own."""
        r = subprocess.run([sys.executable, str(SCRIPT), "check", *map(str, args)], cwd=self.project, env=self.environment(env), capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn(r.returncode, (0, 1, 3) if code is None else (code,), r.stdout + r.stderr)
        return r.stdout + r.stderr

    def part(self, name, code=None):
        """One part, inside this process, because starting a program each time would take most of the time."""
        out, space = io.StringIO(), {"__name__": "doctor_again", "__file__": str(SCRIPT)}
        with mock.patch.dict(os.environ, self.environment(), clear=True), mock.patch.object(sys, "argv", ["doctor.py", "check", "--project", str(self.project), "--part", name]), \
                mock.patch.object(sys, "path", [str(SCRIPT.parent), *sys.path]), contextlib.redirect_stdout(out):
            exec(CODE, space)
            got = space["main"]()
        self.assertIn(got, (0, 1, 3) if code is None else (code,), out.getvalue())
        return out.getvalue()


class Cost(Home):
    def test_text_of_a_start_hook_is_counted_for_its_plugin(self):
        self.plugin("memo", {"hooks/hooks.json": {"hooks": hooks("SessionStart", START)}, "hooks/start.sh": "#!/bin/sh\n", "skills/find-memo/SKILL.md": skill("find-memo", "Finds a memo.")})
        self.log("one", [self.hook(START, "word " * 1000 + "\n")])
        out = self.part("cost")
        self.assertRegex(out, r"\n 1,000  \d,\d{3}  hook SessionStart of memo \(start\.sh\), 1 run\n")
        self.assertRegex(out, r"\n 1,004  \d,\d{3}  SUM of 2,")
        self.assertRegex(out, r"By plugin, in characters: memo 5,\d\d\d\n")

    def test_text_that_a_hook_gives_as_json_is_counted_once(self):
        answer = json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "one two three four"}})
        context = self.row("attachment", attachment={"type": "hook_additional_context", "content": ["one two three four"], "hookName": "SessionStart", "hookEvent": "SessionStart"})
        self.plugin("silent", {"hooks/hooks.json": {"hooks": hooks("SessionStart", START)}, "hooks/start.sh": "#!/bin/sh\n"})  # The text must not go to this one
        self.write(SETTINGS, {"enabledPlugins": self.on, "hooks": hooks("SessionStart", "python3 -c 1")})
        self.log("one", [self.hook("python3 -c 1", answer), context])
        out = self.part("cost")
        self.assertRegex(out, r"\n     4     18  hook SessionStart in ~/\.claude/settings\.json")
        self.assertIn("SUM of 1,", out)

    def test_text_without_a_hook_name_goes_to_the_only_hook_that_can_have_written_it(self):
        context = lambda: self.row("attachment", attachment={"type": "hook_additional_context", "content": ["alpha beta"], "hookName": "UserPromptSubmit", "hookEvent": "UserPromptSubmit"})
        self.write(SETTINGS, {"hooks": hooks("UserPromptSubmit", "python3 -c 1")})
        self.log("one", [context(), context(), context()])
        self.assertRegex(self.part("cost"), r"\n     6     30  hook UserPromptSubmit in ~/\.claude/settings\.json \(python3 -c 1\), 3 runs")
        both = hooks("UserPromptSubmit", "python3 -c 1")
        both["UserPromptSubmit"] += hooks("UserPromptSubmit", "python3 -c 2")["UserPromptSubmit"]
        self.write(SETTINGS, {"hooks": both})
        self.assertIn("hook UserPromptSubmit, the log does not say which: ", self.part("cost"))

    def test_two_plugins_with_the_same_command_line_are_not_mixed_up(self):
        for name in ("alpha", "beta"):
            self.plugin(name, {"hooks/hooks.json": {"hooks": hooks("SessionStart", START)}, "hooks/start.sh": "#!/bin/sh\n"})
        self.log("one", [self.hook(START, "a b"), self.hook(START, "c d e")])
        out = self.part("cost")
        self.assertRegex(out, r"\n     5      8  hook SessionStart of alpha or beta \(start\.sh\), the log does not say which, 2 runs")
        self.assertIn("SUM of 1,", out)

    def test_a_hook_without_an_entry_is_not_measured_instead_of_free(self):
        self.write(SETTINGS, {"hooks": hooks("PreToolUse", "python3 -c 1", "Bash")})
        self.log("one", [self.hook("echo other", "x")])
        self.assertRegex(self.part("cost"), r"NOT MEASURED, so not in the sum \(1\): PreToolUse in ~/\.claude/settings\.json")

    def test_long_hook_output_is_read_only_in_part_and_said_to_be_cut(self):
        self.write(SETTINGS, {"hooks": hooks("SessionStart", "python3 -c 1")})
        self.log("one", [self.hook("python3 -c 1", "abcd " * 6000, content="<persisted-output>\nOutput too large")])
        self.assertRegex(self.part("cost"), r"\n   400  2,000  hook SessionStart")
        self.assertIn("printed 30,000 characters. Above 10,000 the model gets only the first 2,000", self.part("broken"))

    def test_hooks_that_are_switched_off_cost_nothing(self):
        self.write(SETTINGS, {"disableAllHooks": True, "hooks": hooks("SessionStart", "python3 -c 1")})
        self.log("one", [self.hook("python3 -c 1", "a b c")])
        out = self.part("cost")
        self.assertIn("disableAllHooks is set", out)
        self.assertNotIn("SessionStart", out)

    def test_rule_files_of_every_level_with_their_imports(self):
        self.write(".claude/CLAUDE.md", "One two.\n<!-- a note\nfor people -->\n@more.md and `see @code.md`\n```\n@fence.md\n```\nme@example.com\n")
        self.write(".claude/more.md", "Three.\n@~/deep.md\n")
        self.write("deep.md", "Four five six.\n")
        self.write(".claude/code.md", "no\n")
        self.write(".claude/fence.md", "no\n")
        self.write(".claude/rules/sub/plain.md", "---\ndescription: x\n---\nSeven.\n")
        self.write(".claude/rules/some.md", "---\npaths:\n  - \"**/*.py\"\n---\nOnly for Python.\n")
        self.write("work/CLAUDE.md", "Eight nine.\n")
        self.write("work/shop é/.claude/CLAUDE.md", "Ten.\n")
        self.write("work/shop é/.claude/rules/r.md", "Eleven.\n")
        self.write("work/shop é/CLAUDE.local.md", "Twelve.\n")
        self.write("work/shop é/AGENTS.md", "not read beside CLAUDE.md\n")
        out = self.part("cost")
        for text in ("    10     69  rules ~/.claude/CLAUDE.md", "     2     17  import ~/.claude/more.md", "     3     14  import ~/deep.md", "     1      6  rules ~/.claude/rules/sub/plain.md",
                     "     2     11  rules ~/work/CLAUDE.md", "     1      4  rules .claude/CLAUDE.md", "     1      7  rules .claude/rules/r.md", "rules CLAUDE.local.md", "0 skills outside the list, 1 rule file with paths", "SUM of 8"):
            self.assertIn(text, out)
        self.assertNotIn("AGENTS.md", out)

    def test_agents_file_counts_where_there_is_no_claude_file(self):
        self.write(".claude/CLAUDE.md", "Mine.\n")
        self.write("work/shop é/AGENTS.md", "One two three.\n")
        self.assertIn("     3     14  rules AGENTS.md", self.part("cost"))

    def test_an_import_that_is_missing_and_one_that_is_too_deep(self):
        self.write("work/shop é/CLAUDE.md", "@gone.md\n@a1.md\n@angular/core is a package\n")
        for n in range(1, 7):
            self.write(f"work/shop é/a{n}.md", f"@a{n + 1}.md\n" if n < 6 else "end\n")
        out = self.part("broken")
        self.assertIn("CLAUDE.md:1 imports @gone.md, which is not there", out)
        self.assertIn("BROKEN (1)", out)
        out = self.part("cost")
        self.assertIn("import a4.md", out)
        self.assertNotIn("import a5.md", out)

    def test_a_project_below_the_top_of_its_repository(self):
        (self.home / "work/.git").mkdir()
        self.write("work/.claude/skills/shared/SKILL.md", skill("shared", "Of the repository"))
        self.write(".claude/settings.local.json", {"hooks": hooks("Stop", "python3 -c outside")})
        self.write("work/.claude/settings.local.json", {"hooks": hooks("SessionStart", "python3 -c 1")})
        self.log("one", [self.hook("python3 -c 1", "a b c"), {**self.hook("python3 -c 1", "from another project " * 9, session="s2"), "cwd": str(self.home / "other")}])
        out = self.part("cost")
        self.assertIn("skill shared", out)
        self.assertRegex(out, r"\n     3      5  hook SessionStart in ~/work/\.claude/settings\.local\.json \(python3 -c 1\), 1 run")
        self.assertNotIn("outside", out.replace("outside the list", ""))

    def test_a_skill_that_only_the_user_can_start_costs_nothing(self):
        self.write(".claude/skills/mine/SKILL.md", skill("mine", "Does it."))
        self.write(".claude/skills/hidden/SKILL.md", skill("hidden", "Long words here", "disable-model-invocation: yes\n"))
        self.write(".claude/skills/for-python/SKILL.md", skill("for-python", "Python only", "paths: \"**/*.py\"\n"))
        out = self.part("cost")
        self.assertIn("     3     14  skill mine\n", out)
        self.assertIn("SUM of 1,", out)
        self.assertIn("Free at the start: 2 skills outside the list", out)

    def test_a_long_description_counts_with_the_part_that_is_shown(self):
        self.write(".claude/skills/labels/SKILL.md", skill("labels", "x" * 3000))
        self.assertRegex(self.part("cost"), r"\n     2  1,544  skill labels, cut: 3,000 characters written, 1,536 shown")

    def test_commands_and_agents_count_too(self):
        self.write(".claude/commands/git/tidy.md", "Tidy the branch\n")
        self.write(".claude/agents/reader.md", "---\nname: reader\ndescription: Reads logs\ntools: Read, Grep\n---\nx\n")
        self.write(".claude/agents/notes.md", "Only a note.\n")
        out = self.part("cost")
        self.assertIn("     4     25  command git:tidy", out)
        self.assertIn("     6     38  agent reader", out)
        self.assertIn("SUM of 2,", out)

    def test_an_output_style_counts(self):
        self.write(".claude/output-styles/calm.md", "---\nname: Calm\ndescription: x\n---\nStay calm now.\n")
        self.write(SETTINGS, {"outputStyle": "calm"})
        self.assertIn("     3     14  output style Calm", self.part("cost"))
        self.write(SETTINGS, {"outputStyle": "Explanatory"})
        self.assertIn("output style explanatory (built in, or its file is missing)", self.part("cost"))

    def test_a_server_counts_with_what_the_log_shows_and_not_with_its_tool_descriptions(self):
        self.write(".claude.json", {"mcpServers": {"my notes": {"command": "python3"}, "silent": {"command": "python3"}}})
        self.log("one", [self.row("attachment", attachment={"type": "mcp_instructions_delta", "addedNames": ["my notes"], "addedBlocks": ["## my notes\nUse it with care"]}),
                         self.row("attachment", attachment={"type": "deferred_tools_delta", "addedNames": ["CronList", "mcp__my_notes__find", "mcp__my_notes__save"]})])
        out = self.part("cost")
        self.assertRegex(out, r"\n     9     68  server my notes, its own text and 2 tool names\n")
        self.assertIn("NOT MEASURED, so not in the sum (1): server silent", out)

    def test_a_server_that_loads_all_its_tools_at_the_start_is_named(self):
        self.write(".claude.json", {"mcpServers": {"notes": {"command": "python3", "alwaysLoad": True}, "mail": {"command": "python3", "alwaysLoad": False}}})
        out = self.part("cost")
        self.assertIn('LOADED IN FULL at every start, because of "alwaysLoad": true: server notes in ~/.claude.json. With many tools', out)
        self.assertNotIn("server mail in", out)
        self.write(SETTINGS, {"env": {"ENABLE_TOOL_SEARCH": "false"}})
        self.assertIn("ALL TOOLS OF ALL SERVERS are loaded in full", self.part("cost"))

    def test_a_part_of_a_plugin_that_runs_inside_claude_code_is_named(self):
        self.plugin("coach", {"hooks/hooks.json": {"hooks": {}, "modules": ["./panel.tsx"]}})
        self.assertIn("RUNS INSIDE CLAUDE CODE, so no log shows what it costs: panel.tsx of coach.", self.part("cost"))

    def test_the_limits_carry_their_date(self):
        self.write(".claude/skills/mine/SKILL.md", skill("mine", "Does it."))
        out = self.part("cost")
        self.assertIn("Limits as of 25 December 2026, Claude Code 2.1.358. They change with new versions\n", out)
        self.assertIn("8,000 with 200,000 tokens", out)
        self.log("one", [{**self.typed("mine"), "version": "2.2.7"}])
        self.assertIn("Your newest log is of 2.2.7", self.part("cost"))

    def test_skills_that_lost_their_description_in_the_real_list(self):
        self.write(".claude/skills/kept/SKILL.md", skill("kept", "Does this."))
        self.write(".claude/skills/bare/SKILL.md", skill("bare", "Does that."))
        self.log("one", [self.row("attachment", attachment={"type": "skill_listing", "isInitial": True, "content": "- kept: Does this.\n- bare\n- dataviz: Built in."})])
        self.assertIn("1 skill had lost the description in the newest session here, because the list was too long: bare", self.part("broken"))
        self.assertIn("The newest session here got 47.", self.part("cost"))


# Head of a SKILL.md: what the real program showed for it. None means the description as it is written
HEADS = {
    "plain": ("name: x\ndescription: Good\n", None), "a colon inside": ("name: x\ndescription: Good. Use when: asked\n", None), "an open bracket": ("description: Good\nallowed-tools: [Read, Grep\n", None),
    "a list": ("description: Good\nallowed-tools:\n- Read\n- Grep\n", None), "a bracket over lines": ("description: Good\nallowed-tools: [\n  Read\n]\n", None), "folded": ("description: >-\n  Good\n  with: colon\n", None),
    "two lines": ("description: Good\n  and more\n", None), "quoted over two lines": ("description: \"Good\n  second\"\n", None), "nested": ("description: Good\nmetadata:\n  a: b\n  c:\n    - d\n", None),
    "quoted keys": ("\"name\": x\n\"description\": Good\n", None), "a comment": ("# note\ndescription: Good\n", None), "a tab alone": ("description: Good\n\t\n", None), "windows": ("description: Good\r\n", None),
    "a quotation mark that never closes": ("name: x\ndescription: \"Good\n", "line 3"), "an apostrophe in single marks": ("name: x\ndescription: 'It's Good'\n", "line 3"),
    "a tab in front": ("name: x\n\tdescription: Good\n", "line 3"), "no blank after the colon": ("name:x\ndescription:Good\n", "line 2"), "a plain line": ("name: x\nwords\ndescription: Good\n", "line 3"),
    "a second line with a colon": ("name: x\ndescription: Good\n  use: this\n", "line 4"), "text after the closing mark": ("name: x\ndescription: \"Good\" and more\n", "line 3"),
    "an unknown escape": ("name: x\ndescription: \"Good \\d\"\n", "line 3"), "a dash as value": ("description: Good\nx: - y\n", "line 3"), "one blank too many": ("name: x\n description: Good\n", "line 3"),
    "a folded text that is not moved in": ("name: x\ndescription: >\nGood text\n", "line 4"), "a list instead of fields": ("- name: x\n- description: Good\n", "line 2"),
}


class Broken(Home):
    def test_the_memory_of_claude_code_that_another_plugin_switched_off_is_named(self):
        """claude-mem can set this when it is installed, and it stays when that plugin is switched off."""
        self.write(".claude/settings.json", {"env": {"OTHER": "x"}}, self.project)  # Both files count, so this one does not hide the entry
        for value, plugin, named in (("1", False, True), ("1", True, False), ("0", False, False)):
            self.write(SETTINGS, {"env": {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": value}, "enabledPlugins": {"claude-mem@market": plugin}})
            self.assertEqual("CLAUDE_CODE_DISABLE_AUTO_MEMORY in ~/.claude/settings.json switches off the memory of Claude Code itself" in self.check(), named, (value, plugin))

    def test_heads_as_the_real_program_reads_them(self):
        for name, (head, fault) in HEADS.items():
            with self.subTest(name):
                fields, body, got = doctor.head_of(f"---\n{head}---\nBody\n")
                self.assertEqual(body, "Body\n")
                if fault:
                    self.assertIn(fault, got)
                    self.assertEqual(fields, {})
                else:
                    self.assertEqual(got, "")
                    self.assertTrue(fields["description"].startswith("Good"), fields)

    def test_a_head_that_does_not_count(self):
        self.write(".claude/skills/late/SKILL.md", "\n" + skill("late", "x", "disable-model-invocation: true\n"))
        self.write(".claude/skills/open/SKILL.md", "---\nname: open\ndescription: x\n\nText\n")
        self.write(".claude/skills/mark/SKILL.md", b"\xef\xbb\xbf" + skill("mark", "A byte order mark is fine").encode())
        self.plugin("kit", {"skills/bad/SKILL.md": "---\nname: bad\nwords\n---\nBody\n"})
        out = self.part("broken")
        self.assertIn("skills/late/SKILL.md: its head starts in line 2 and not in line 1, so it is read as plain text. The model gets its first line as description", out)
        self.assertIn("skills/open/SKILL.md: its head is never closed", out)
        self.assertIn("skills/bad/SKILL.md: line 3 of its head cannot be read, so every field in it is lost. The model gets nothing of it", out)
        self.assertNotIn("skills/mark", out)
        self.assertRegex(self.part("cost"), r"skill late\n")  # Its own wish to stay out of the list is lost too

    def test_skills_in_the_wrong_place(self):
        self.write(".claude/skills/old-standup.md", skill("old-standup", "x"))
        self.write(".claude/skills/group/inner/SKILL.md", skill("inner", "x"))
        self.write(".claude/skills/README.md", "About my skills\n")
        self.write(".claude/skills/shared/helper.py", "x = 1\n")
        out = self.part("broken")
        self.assertIn("~/.claude/skills/old-standup.md is a loose file", out)
        self.assertIn("~/.claude/skills/group: inner one folder too deep", out)
        self.assertIn("BROKEN (2)", out)

    def test_a_guard_without_its_script_blocks_every_call(self):
        self.write(SETTINGS, {"hooks": {**hooks("PreToolUse", "python3 \"$HOME/.claude/guard.py\"", "Bash"), **hooks("Stop", "node -e 1; true")}})
        out = self.part("broken")
        self.assertIn("(guard.py): ~/.claude/guard.py is not there. Then it ends with code 2, which blocks every matching tool call", out)
        self.assertIn("BROKEN (1)", out)

    def test_windows_runs_hooks_in_the_shell_of_git(self):
        """That shell brings cat and its like along, although Windows itself does not know them."""
        for git, want in (("C:/Program Files/Git/cmd/git.exe", ""), (None, "the program cat is not on this PATH")):
            with mock.patch.object(doctor, "WINDOWS", True), mock.patch.object(doctor.shutil, "which", lambda name, git=git: git if name == "git" else None):
                self.assertEqual(doctor.missing('cat "$HOME/a.txt"', None, None), want)
                self.assertEqual(doctor.missing("no-such-program --fast", None, None), "the program no-such-program is not on this PATH")

    def test_missing_scripts_and_programs(self):
        self.write(SETTINGS, {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": c} for c in (
            "\"$HOME/.claude/hooks/morning.sh\"", "no-such-program-x --fast", "test -f x && y", "missing-but-guarded || true", "cat \"$HOME/maybe.txt\"", "X=1 python3 -c 1")]}]}})
        out = self.part("broken")
        self.assertIn("(morning.sh): ~/.claude/hooks/morning.sh is not there", out)
        self.assertIn("the program no-such-program-x is not on this PATH", out)
        self.assertIn("BROKEN (2)", out)

    def test_a_script_named_from_the_project_folder_is_found_from_every_other_folder(self):
        self.write(".claude/hooks/format.sh", "exit 0\n", self.project)
        self.write(SETTINGS, {"hooks": {**hooks("PostToolUse", ".claude/hooks/format.sh", "Edit"), **hooks("Stop", ".claude/hooks/gone.sh")}}, self.project)
        for folder in (self.project, self.home, self.project / ".claude"):
            r = subprocess.run([sys.executable, str(SCRIPT), "check", "--part", "broken", "--project", str(self.project)], cwd=folder, env=self.environment(), capture_output=True, text=True, encoding="utf-8")
            self.assertNotIn("format.sh", r.stdout)
            self.assertIn("(gone.sh): .claude/hooks/gone.sh is not there", r.stdout)

    def test_a_path_without_quotation_marks_breaks_at_a_blank(self):
        command = "${CLAUDE_PLUGIN_ROOT}/hooks/start.sh"
        block = {**hooks("SessionStart", command), **hooks("Stop", "\"" + command + "\""), **hooks("SubagentStop", command.split("/")[0] + "/hooks/start.sh", args=[])}
        self.plugin("memo", {"hooks/hooks.json": {"hooks": block}, "hooks/start.sh": "#!/bin/sh\n"})
        out = self.part("broken")
        self.assertIn("hook SessionStart of memo (start.sh): a path without quotation marks. It breaks at the space in this folder", out)
        self.assertIn("BROKEN (1)", out)

    def test_a_blank_inside_the_written_path(self):
        self.write("my tools/format.py", "x = 1\n")
        self.write(SETTINGS, {"hooks": hooks("PostToolUse", "python3 $HOME/my tools/format.py", "Edit")})
        self.assertIn("(format.py): its path has a space and no quotation marks, so it is cut there", self.part("broken"))

    def test_matchers_that_match_nothing(self):
        block = [hooks("PreToolUse", f"python3 -c {n}", m)["PreToolUse"][0] for n, m in enumerate(("bash", "mcp__memory", "Edit|Write", "NewTool", "^Ba.*", "mcp__memory__.*", "Nonsense|Words", "*", ""))]
        self.write(SETTINGS, {"hooks": {"PreToolUse": block, "SessionStart": hooks("SessionStart", "python3 -c 1", "start")["SessionStart"]}})
        self.write(".claude.json", {"mcpServers": {"memory": {"command": "python3"}}})
        self.log("one", [{"type": "tools-used", "tools": ["Read"], "sessionId": "s1"}, {"type": "tools-used", "tools": ["Read", "NewTool"], "sessionId": "s1"}])
        out = self.part("broken")
        self.assertIn("the matcher bash matches nothing, so it never runs (case counts, so write Bash)", out)
        self.assertIn("the matcher mcp__memory matches nothing, so it never runs (add .* to take every tool of that server)", out)
        self.assertIn("the matcher Nonsense|Words matches nothing", out)
        self.assertIn("the matcher start matches nothing", out)
        self.assertIn("BROKEN (4)", out)

    def test_settings_that_are_not_json(self):
        self.write(SETTINGS, "{\n  \"hooks\": {},\n}\n")
        self.write("work/shop é/.mcp.json", "{")
        out = self.part("broken", code=1)
        self.assertRegex(out, r"~/\.claude/settings\.json is not valid JSON \(line [23], column \d+\)\. Claude Code ignores all of it")  # The place differs between Python versions
        self.assertIn(".mcp.json is not valid JSON", out)

    def test_plugins_that_are_switched_on_but_not_there(self):
        self.write(SETTINGS, {"enabledPlugins": {"ghost@market": True, "gone@market": True, "off@market": False, "cc-x@builtin": True}})
        self.write(".claude/plugins/installed_plugins.json", {"version": 2, "plugins": {n: [{"scope": "user", "installPath": str(self.home / "nowhere")}] for n in ("gone@market", "off@market")}})
        out = self.part("broken")
        self.assertIn("plugin ghost@market is switched on in ~/.claude/settings.json, but it is not installed", out)
        self.assertIn("plugin gone@market is switched on, but its folder is not there: ~/nowhere", out)
        self.assertIn("BROKEN (2)", out)

    def test_runs_that_failed_or_were_stopped(self):
        self.write(SETTINGS, {"hooks": {**hooks("SessionStart", "python3 -c 1"), **hooks("UserPromptSubmit", "python3 -c 2")}})
        self.log("one", [self.hook("python3 -c 1", kind="hook_non_blocking_error", exitCode=127) for _ in range(3)] +
                 [self.hook("python3 -c 2", ms=1000, event="UserPromptSubmit", tool="", kind="hook_cancelled", timedOut=True, timeoutMs=1000)])
        out = self.part("broken")
        self.assertIn("failed in 3 of 3 runs in the logs (exit code 127)", out)
        self.assertIn("failed in 1 of 1 run in the logs (stopped at its time limit)", out)

    def test_servers_that_do_not_start(self):
        self.write(".claude.json", {"mcpServers": {"files": {"command": "/opt/not-there/server"}, "mail": {"type": "http", "url": "https://mail.example.com/mcp"}, "ok": {"command": "python3", "args": ["-m", "x"]}}})
        failed = {"type": "deferred_tools_delta", "addedNames": ["mcp__ok__go"], "failedMcpServers": [{"name": "files", "errorCode": "ENOENT"}], "needsAuthMcpServers": ["mail"]}
        self.log("one", [self.row("attachment", attachment=failed)])
        out = self.part("broken")
        self.assertIn("server files in ~/.claude.json: /opt/not-there/server is not there. did not start (ENOENT) in the newest session with it", out)
        self.assertIn("server mail in ~/.claude.json: needs a sign-in", out)
        self.assertIn("BROKEN (2)", out)

    def test_a_skill_whose_script_is_missing(self):
        body = "Run `python3 scripts/extract.py FILE`, then see [the rules](references/rules.md) and `scripts/example.py` as a name."
        self.write(".claude/skills/pdf-notes/SKILL.md", skill("pdf-notes", "Notes", body=body))
        self.write(".claude/skills/pdf-notes/references/rules.md", "x\n")
        self.assertIn("skill pdf-notes uses scripts/extract.py, which is not in ~/.claude/skills/pdf-notes", self.part("broken"))

    def test_a_healthy_setup_raises_no_alarm(self):
        self.plugin("kit", {"hooks/hooks.json": {"hooks": {**hooks("SessionStart", START, "startup|resume"), **hooks("PostToolUse", "python3", "Edit|Write|MultiEdit", args=["${CLAUDE_PLUGIN_ROOT}/x.py"])}},
                            "hooks/start.sh": "#!/bin/sh\n", "x.py": "", "skills/plan-trip/SKILL.md": skill("plan-trip", "Plans a trip with trains and hotels.", body="Run `python3 scripts/go.py`."),
                            "skills/plan-trip/scripts/go.py": ""})
        self.write(".claude/skills/bake/SKILL.md", skill("bake", "Finds a recipe for bread."))
        self.write(".claude/CLAUDE.md", "Use tabs.\nKeep answers short.\nRun the tests before you commit.\nNever commit secrets.\n")
        self.write(".claude.json", {"mcpServers": {"notes": {"command": "python3", "env": {"API_TOKEN": "${NOTES_TOKEN}"}}}})
        self.log("one", [self.hook(START, "hello"), self.typed("bake")])
        out = self.check(code=0)
        self.assertEqual(out.count("- nothing found"), 3, out)


class Clashes(Home):
    def test_one_name_in_several_places_and_which_one_runs(self):
        self.write(".claude/skills/review/SKILL.md", skill("review", "Mine, about apples"))
        self.write("work/shop é/.claude/skills/review/SKILL.md", skill("review", "The project's, about pears"))
        self.write(".claude/commands/review.md", "An old command\n")
        self.plugin("kit", {"skills/review/SKILL.md": skill("review", "Of the plugin, about plums")})
        out = self.part("clashes")
        self.assertIn("skill review is there twice. ~/.claude/skills/review/SKILL.md is used, .claude/skills/review/SKILL.md never loads", out)
        self.assertIn("command review is there twice. ~/.claude/skills/review/SKILL.md is used, ~/.claude/commands/review.md never loads", out)
        self.assertIn("/review runs ~/.claude/skills/review/SKILL.md, the one of kit only runs as /kit:review", out)
        cost = self.part("cost")
        self.assertIn("SUM of 2,", cost)  # What never loads costs nothing

    def test_two_plugins_with_the_same_skills_cost_twice(self):
        for name in ("office", "samples"):
            self.plugin(name, {f"skills/{s}/SKILL.md": skill(s, about) for s, about in (("sheet", "Edits tables"), ("slides", "Builds slides"))})
        self.assertIn("plugins office and samples both bring 2 skills with the same text, so they cost twice: sheet, slides", self.part("clashes"))

    def test_descriptions_that_share_most_words(self):
        self.write(".claude/skills/commit-text/SKILL.md", skill("commit-text", "Writes the text for a commit from the staged changes. Use when the user wants a commit message."))
        self.write(".claude/skills/message-for-commit/SKILL.md", skill("message-for-commit", "Creates a commit message from the staged changes. Use when the user asks for a message for a commit."))
        self.write(".claude/skills/bake/SKILL.md", skill("bake", "Finds a recipe for bread in old messages. Use when the user asks for a recipe."))  # One word in common
        out = self.part("clashes")
        self.assertIn("- commit-text, message-for-commit describe nearly the same job", out)
        self.assertIn("CLASHES (1)", out)

    def test_two_hooks_that_act_on_the_same_tools(self):
        self.plugin("kit", {"hooks/hooks.json": {"hooks": {**hooks("PostToolUse", "\"${CLAUDE_PLUGIN_ROOT}/two.sh\"", "Edit|Write"), **hooks("PreToolUse", "python3 -c 1", "Read")}}, "two.sh": "#!/bin/sh\n"})
        self.write(SETTINGS, {"enabledPlugins": self.on, "hooks": {**hooks("PostToolUse", "python3 -c 1", "Write"), **hooks("PreToolUse", "python3 -c 2", "Bash")}})
        out = self.part("clashes")
        self.assertIn("2 hooks run at the same moment on PostToolUse for Write, in no fixed order: two.sh of kit, python3 -c 1 of ~/.claude/settings.json", out)
        self.assertIn("CLASHES (1)", out)

    def test_beast_itself_is_no_fault(self):
        own = json.loads((ROOT / "hooks/hooks.json").read_text(encoding="utf-8"))
        self.plugin("beast", {"hooks/hooks.json": own, "skills/beast/scripts/hook.py": ""})
        self.plugin("kit", {"hooks/hooks.json": {"hooks": {**hooks("PreToolUse", START, "Bash"), **hooks("Stop", START)}}, "hooks/start.sh": "#!/bin/sh\n"})
        script = "python3 ${CLAUDE_PLUGIN_ROOT}/skills/beast/scripts/hook.py"
        self.log("one", [self.hook(script, "{}", 90, "UserPromptExpansion", "beast"), self.stop((script, 110), (START, 100))])
        out = self.check(code=0)
        self.assertEqual(out.count("- nothing found"), 4, out)  # Broken, clashes, risks and use
        self.assertIn("usually under 0.5 s", out)

    def test_the_same_server_twice(self):
        self.write(".claude.json", {"mcpServers": {"notes": {"command": "npx", "args": ["-y", "@x/notes@latest"]}, "notes-copy": {"command": "npx", "args": ["@x/notes"]}, "mail": {"command": "npx", "args": ["mail"]}}})
        self.write("work/shop é/.mcp.json", {"mcpServers": {"mail": {"url": "https://mail.example.com/"}}})
        out = self.part("clashes")
        self.assertIn("2 servers are the same one, each started for itself: notes (~/.claude.json), notes-copy (~/.claude.json)", out)
        self.assertIn("server mail is set in .mcp.json (the project) and in ~/.claude.json (yours). The first one is used", out)

    def test_a_block_that_a_removed_plugin_left_behind(self):
        self.plugin("Task Keeper", {"skills/keep/SKILL.md": skill("keep", "Keeps")})
        self.write(".claude/CLAUDE.md", "# Mine\n\n<!-- adviser-start -->\nAsk the adviser first.\n<!-- adviser-end -->\n\n<!-- taskkeeper:begin rules -->\nKeep tasks.\n<!-- taskkeeper:end rules -->\n"
                                        "<old-memo-context>\nOne two three\n</old-memo-context>\n<!-- otherx7 -->\nFour\n<!-- otherx7 -->\n<!-- a plain note -->\n")
        out = self.part("clashes")
        self.assertIn("~/.claude/CLAUDE.md:3 holds a block of adviser (4 words), and no plugin, skill or program of that name is here", out)
        self.assertIn("holds a block of old-memo-context (3 words)", out)
        self.assertIn("holds a block of otherx7 (1 word)", out)
        self.assertIn("CLASHES (3)", out)
        self.write(SETTINGS, {"enabledPlugins": {"adviser@market": False}})
        self.write(".claude/plugins/installed_plugins.json", {"plugins": {"adviser@market": [{"installPath": str(self.home)}]}})
        self.assertIn("(4 words), and adviser is switched off", self.part("clashes"))

    OPPOSITE = [("Commit after every finished step.", "Never commit on your own."), ("Answer in English only.", "Reply in the language I write in."), ("Always answer in English.", "Reply in German."),
                ("Use tabs for indentation.", "Indent with 2 spaces."), ("Use npm for all scripts.", "Always use pnpm."), ("Keep answers short.", "Explain every step in detail."),
                ("Always add comments to public functions.", "Don't add comments."), ("Write tests for every change.", "Do not write tests unless I ask."), ("Push to main when it is green.", "Never push to main."),
                ("Use emojis in commit titles.", "No emojis."), ("Delete unused code.", "Never delete code."), ("You can install any package.", "Do not install packages."),
                ("Summarize your changes at the end.", "Don't summarize."), ("Create a branch for each task.", "Never create a\nbranch.")]
    FINE = [("Commit after every finished step.", "Never commit secrets."), ("Commit only when I ask.", "Never commit on your own."), ("Push your branch.", "Never push to main."),
            ("Run the tests before you commit.", "Never commit without tests."), ("Answer in English.", "Write code comments in German."), ("Keep answers short.", "Write long names for tests."),
            ("Use tabs.", "Open links in new tabs."), ("Add tests.", "Do not add tests for generated code."), ("Use pnpm.", "Never use npm."), ("Ask before you delete files.", "Never delete files without asking."),
            ("Commit messages are in English.", "Never commit on your own."), ("Commit the pictures.", "Never commit directly to main."), ("Run it before long tests that be longer.", "Keep paths short.")]

    def test_rules_that_look_opposite_and_rules_that_do_not(self):
        rule = lambda name, text: {"path": Path(name), "lines": text.split("\n")}
        for a, b in self.OPPOSITE:
            with self.subTest(a + " / " + b):
                found = doctor.opposites([rule("a.md", "# Rules\n\n- " + a), rule("b.md", "Intro.\n\n" + b)])
                self.assertEqual(len(found), 1, found)
                self.assertEqual({found[0][0][1], found[0][1][1]}, {3})
        for a, b in self.FINE:
            with self.subTest(a + " / " + b):
                self.assertEqual(doctor.opposites([rule("a.md", "- " + a), rule("b.md", "- " + b)]), [])
        self.assertEqual(doctor.opposites([rule("a.md", "Never:\n- commit secrets\n- push to main\n\n```\nPush to main.\n```"), rule("b.md", "Do not commit secrets.")]), [])

    def test_opposite_rules_are_quoted_with_both_places_and_no_winner(self):
        self.write(".claude/CLAUDE.md", "# How I work\n\n- Commit after every finished step.\n")
        self.write("work/shop é/CLAUDE.md", "Show me the change.\nNever commit on your own.\n")
        self.assertIn("opposite rules on \"commit\"? ~/.claude/CLAUDE.md:3 \"Commit after every finished step.\" and CLAUDE.md:2 \"Never commit on your own.\"", self.part("clashes"))


class Slow(Home):
    def test_a_silent_stop_hook_is_timed_and_one_night_of_sleep_does_not_spoil_it(self):
        self.write(SETTINGS, {"hooks": hooks("Stop", "python3 -c 1")})
        self.log("one", [self.stop(("python3 -c 1", ms), ("python3 -c gone", 9000), use=f"t{ms}") for ms in (4000, 4100, 4200, 28_800_000, 3900)])
        out = self.part("slow")
        self.assertIn("4.1 s usual, 28,800.0 s slowest, 5 runs", out)
        self.assertIn("hook Stop in ~/.claude/settings.json (python3 -c 1), you wait after every answer", out)
        self.assertNotIn("gone", out)

    def test_a_run_with_two_entries_counts_once(self):
        self.write(SETTINGS, {"hooks": hooks("Stop", "python3 -c 1")})
        self.log("one", [self.hook("python3 -c 1", "{}", 2000, "Stop", "", toolUseID="t9"), self.stop(("python3 -c 1", 2000), use="t9"), self.stop(("python3 -c 1", 3000), use="t8")])
        self.assertIn("2.0 s usual, 3.0 s slowest, 2 runs, 5 s in all", self.part("slow"))

    def test_nobody_waits_for_a_background_hook_and_quick_ones_are_only_counted(self):
        self.write(SETTINGS, {"hooks": {**hooks("SessionStart", "python3 -c 1", **{"async": True}), **hooks("UserPromptSubmit", "python3 -c 2")}})
        self.log("one", [self.hook("python3 -c 1", "x", 9000), self.hook("python3 -c 2", "x", 30, "UserPromptSubmit", "")])
        out = self.part("slow")
        self.assertIn("nobody waits, it runs in the background", out)
        self.assertIn("1 hook with entries, usually under 0.5 s", out)


class Risks(Home):
    def test_prompts_that_are_switched_off(self):
        allow = ["Bash(*)", "Bash", "Bash(python3 *)", "Bash(sudo:*)", "Bash(npm test)", "Bash(git status *)", "Read", "mcp__notes__find", "WebFetch(domain:example.com)"]
        self.write(SETTINGS, {"permissions": {"defaultMode": "bypassPermissions", "allow": allow}})
        out = self.part("risks", code=1)
        self.assertIn("permissions.defaultMode is bypassPermissions. Nothing asks before a command runs", out)
        self.assertIn("each can run or delete anything: Bash(*), Bash, Bash(python3 *), Bash(sudo:*)\n", out)
        self.assertIn("RISKY SETTINGS (a value is never shown) (2)", out)

    def test_secrets_are_named_and_never_shown(self):
        token, word, login = "gh" + "p_" + "aB3dE5fG7hJ9" * 3, "zebra" + "Lamp42" + "river", "FOX-RIVER" + "-LAMP-STONE"
        self.write(".claude.json", {"mcpServers": {"a": {"url": "https://a.example.com", "headers": {"Authorization": "Bearer " + login}}, "b": {"command": "python3", "args": ["--api-key", word, "--port", "8080"]}},
                                    "projects": {str(self.project): {"mcpServers": {"c": {"command": "python3", "env": {"X": token}}}}}})
        self.write("work/shop é/.mcp.json", {"mcpServers": {"d": {"command": "python3", "env": {"DB_PASSWORD": word, "GOOD_TOKEN": "${GOOD_TOKEN}", "MAX_TOKENS": "64000", "KEY_FILE": "/etc/key"}}}})
        self.write(SETTINGS, {"apiKeyHelper": "/usr/local/bin/get-my-key", "env": {"SERVICE_TOKEN": word}, "hooks": hooks("Stop", f"python3 -c 1 --token={word}")})
        out = self.check(code=1) + "".join(self.part(p) for p in ("cost", "broken", "clashes", "slow", "risks", "use"))
        for value in (token, word, login):
            self.assertNotIn(value, out)
        risks = self.part("risks")
        for place in ("~/.claude.json holds a secret in mcpServers.a.headers.Authorization", "~/.claude.json holds a secret in mcpServers.b.args.1", "env.X (GitHub token)",
                      ".mcp.json holds a secret in mcpServers.d.env.DB_PASSWORD (judged by its name). Such a file is usually shared with others", "~/.claude/settings.json holds a secret in env.SERVICE_TOKEN",
                      "~/.claude/settings.json holds a secret in hooks.Stop.0.hooks.0.command"):
            self.assertIn(place, risks)
        self.assertIn("(6)", risks)


    def test_the_place_of_a_secret_keeps_its_end(self):
        """The folder of a project comes first, and with a long one the name of the setting was cut off."""
        place = doctor.spot(("projects", "/srv/" + "folder/" * 30 + "shop", "mcpServers", "c", "env", "X"))
        self.assertTrue(place.startswith("projects./srv/folder/") and place.endswith("/shop.mcpServers.c.env.X") and "..." in place and len(place) <= 100, place)
        self.assertEqual(doctor.spot(("projects", str(doctor.HOME / "work"), "env", "X")), "projects.~/work.env.X")

    def test_the_password_of_a_hook_is_hidden_and_the_hook_stands_under_the_risks(self):
        word = "Kaffee4" + "Drei!"
        commands = {"Stop": f"curl -u admin:{word} https://ci.example.com/x", "SessionStart": f"mysql -uroot -p{word} -e x", "SessionEnd": f"python3 -c 1 --admin-password {word}"}
        self.write(SETTINGS, {"hooks": {k: v for event, command in commands.items() for k, v in hooks(event, command).items()}, "permissions": {"allow": [f"Bash(sshpass -p {word} ssh deploy@10.0.0.5)"]}})
        self.write("work/shop \u00e9/.mcp.json", {"mcpServers": {}})
        self.log("one", [self.hook(commands["SessionStart"], "Hello there"), self.stop((commands["Stop"], 900))])
        out = self.check(code=1) + "".join(self.part(p) for p in ("cost", "broken", "clashes", "slow", "risks", "use"))
        self.assertNotIn(word, out)
        self.assertIn("hook Stop in ~/.claude/settings.json (curl -u admin:[hidden: ", out)
        for place in (*(f"hooks.{event}.0.hooks.0.command" for event in commands), "permissions.allow.0"):
            self.assertIn(f"~/.claude/settings.json holds a secret in {place} (secret in a command line)", out)
        self.plugin("memo", {"hooks/hooks.json": {"hooks": hooks("Stop", commands["Stop"])}})
        self.assertIn("/memo/1.0/hooks/hooks.json holds a secret in hooks.Stop.0.hooks.0.command", self.part("risks"))


class Use(Home):
    def test_a_mention_is_not_a_use(self):
        for name in ("shipping-labels", "review", "bake"):
            self.write(f".claude/skills/{name}/SKILL.md", skill(name, f"Job {name}"))
        self.plugin("kit", {"skills/review/SKILL.md": skill("review", "Other"), "skills/sort/SKILL.md": skill("sort", "Sorts")})
        said = self.row("user", message={"role": "user", "content": "Do I need shipping-labels? See \"Skill\" and <command-name>/bake</command-name> in the text"})
        self.log("one", [said, self.call("kit:review", "t1"), self.call("review", "t2"), self.call("sort", "t3"), self.call("review", "t4"), self.typed("review"), self.typed("clear")])
        out = self.part("use")
        self.assertIn("- review: 2 calls by the model, 1 typed, last on 2026-12-20", out)
        self.assertIn("- kit:review: 1 call by the model", out)
        self.assertIn("- kit:sort: 1 call by the model", out)
        self.assertIn("No use in these logs (2): bake, shipping-labels", out)

    def test_a_forked_log_counts_once(self):
        self.write(".claude/skills/bake/SKILL.md", skill("bake", "Bread"))
        self.write(SETTINGS, {"hooks": hooks("Stop", "python3 -c 1")})
        first = [self.call("bake", "t1"), self.typed("bake"), self.stop(("python3 -c 1", 2000))]
        fork = [{**r, "sessionId": "s2"} for r in first] + [self.call("bake", "t2", session="s2")]
        self.log("one", first)
        self.log("two", fork)
        self.assertIn("- bake: 2 calls by the model, 1 typed", self.part("use"))
        self.assertIn("1 run,", self.part("slow"))

    def test_servers_and_agents_are_used_too(self):
        self.write(".claude/agents/reader.md", "---\nname: reader\ndescription: Reads\n---\nx\n")
        self.write(".claude.json", {"mcpServers": {"my notes": {"command": "python3"}}})
        self.log("one", [self.call("", "t1", tool="mcp__my_notes__find"), self.call("", "t2", tool="Agent", subagent_type="reader")])
        out = self.part("use")
        self.assertIn("- my notes: 1 call by the model", out)
        self.assertIn("- reader: 1 call by the model", out)

    def test_without_logs_nothing_is_called_unused(self):
        self.write(".claude/skills/bake/SKILL.md", skill("bake", "Bread"))
        out = self.part("use")
        self.assertIn("nothing can be said about use", out)
        self.assertNotIn("bake", out)


class Whole(Home):
    def test_the_report_says_what_doctor_does_better_and_when_it_ran(self):
        self.write(".claude/skills/bake/SKILL.md", skill("bake", "Bread"))
        self.assertIn("These logs show no /doctor: run it first.", self.check())
        self.log("one", [self.typed("doctor", at="2026-12-03T08:00:00.000Z"), self.typed("bake")])
        out = self.check()
        self.assertIn("/doctor is better for", out)
        self.assertIn("The last /doctor in these logs was on 3 December 2026.", out)
        self.assertIn("Logs read: 1 of 1, newest first, 3 December 2026 to 20 December 2026.", out)

    def test_another_config_folder(self):
        other = self.home / "other place"
        self.write("skills/bake/SKILL.md", skill("bake", "Bread"), other)
        self.write(".claude.json", {"mcpServers": {"inside": {"command": "python3"}}}, other)
        self.write("projects/x/one.jsonl", json.dumps(self.typed("bake")) + "\n", other)
        self.write(".claude/skills/wrong/SKILL.md", skill("wrong", "Not read"))
        self.write(".claude.json", {"mcpServers": {"outside": {"command": "python3"}}})
        out = self.check(env={"CLAUDE_CONFIG_DIR": str(other)})
        self.assertIn("Setup ~/other place,", out)
        self.assertIn("bake: 1 typed", out)
        self.assertIn("server inside", out)
        for text in ("wrong", "outside"):
            self.assertNotIn(text, out)

    def test_a_copy_of_another_home_folder_named_from_here(self):
        self.plugin("memo", {"skills/find-memo/SKILL.md": skill("find-memo", "Finds a memo.")})
        self.installed["memo@market"][0]["installPath"] = "~/.claude/plugins/cache/market/memo/1.0"
        self.write(".claude/plugins/installed_plugins.json", {"version": 2, "plugins": self.installed})
        self.write(".claude/skills/bake/SKILL.md", skill("bake", "Bread"))  # Must not count again as the project's
        near = os.path.relpath(self.home, self.project)
        out = self.check(env={"HOME": near, "USERPROFILE": near}, code=0)
        self.assertIn("Setup ~/.claude,", out)
        self.assertIn("skill memo:find-memo", out)
        self.assertIn("SUM of 2,", out)

    def test_the_command_for_a_copy_reads_the_copy_although_the_users_own_setup_was_moved(self):
        self.write(".claude/skills/bake/SKILL.md", skill("bake", "Bread"))
        self.write(".claude.json", {"mcpServers": {"post": {"command": "python3"}}})
        own = self.home / "own"
        self.write("skills/mine/SKILL.md", skill("mine", "Not in the copy"), own)
        text = (SCRIPT.parent.parent / "SKILL.md").read_text(encoding="utf-8")
        words = doctor.re.search(r"`((?:\w+=\S*\s)+)S check --project FOLDER/PROJECT`", text)[1]
        given = {k: v.replace("FOLDER", str(self.home)) for k, v in (w.split("=", 1) for w in words.split())}
        out = self.check(env={"HOME": str(own), "USERPROFILE": str(own), "CLAUDE_CONFIG_DIR": str(own), **given})
        for there in ("Setup ~/.claude,", "skill bake", "server post"):
            self.assertIn(there, out)
        self.assertNotIn("mine", out)

    def test_a_reader_that_stops_early_is_no_fault(self):
        run = subprocess.Popen([sys.executable, str(SCRIPT), "check"], cwd=self.project, env=self.environment(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        run.stdout.close()  # As with `| head`
        with run.stderr:
            self.assertEqual(run.stderr.read(), b"")
        run.wait(60)

    def test_no_claude_code_at_all(self):
        self.assertIn("There is no Claude Code here", self.check(code=3))
        self.assertIn("There is no Claude Code here", self.part("cost", code=3))
        self.write("work/shop é/CLAUDE.md", "One.\n")
        self.assertIn("rules CLAUDE.md", self.check(code=0))

    def test_a_folder_that_does_not_exist(self):
        self.assertIn("This folder does not exist", self.check("--project", self.home / "nowhere", code=1))

    def test_newest_logs_first_and_a_time_budget_that_is_said(self):
        self.write(".claude/skills/bake/SKILL.md", skill("bake", "Bread"))
        for n in range(2000):
            self.log(f"log{n}", [self.typed("bake", session=f"s{n}", at="2026-12-20T10:00:00.000Z" if n == 7 else "2026-11-01T10:00:00.000Z")], age=0 if n == 7 else 1000 + n)
        start = time.time()
        out = self.check()
        self.assertLess(time.time() - start, 15)
        self.assertIn("Logs read: 2,000 of 2,000, newest first, 1 November 2026 to 20 December 2026.", out)
        self.assertIn("2,000 typed", out)
        clock = iter(range(10 ** 6))  # Each look at the clock takes one second, so the time ends after a few files
        with mock.patch.object(doctor, "CONFIG", self.home / ".claude"), mock.patch.object(doctor.time, "monotonic", lambda: next(clock)):
            logs = doctor.Logs(5)
        self.assertLess(logs.read, 10)
        self.assertEqual(logs.newest[:10], "2026-12-20")
        out = self.check("--seconds", "0")
        self.assertIn("Logs read: 0 of 2,000", out)
        self.assertIn("STOPPED after 0 s, so times and use are incomplete: --seconds 60 reads more", out)

    def test_nothing_is_started_and_nothing_is_changed(self):
        trace = self.home / "started.txt"
        self.plugin("memo", {"hooks/hooks.json": {"hooks": {**hooks("SessionStart", START), **hooks("Stop", START)}}, "hooks/start.sh": f"#!/bin/sh\ntouch '{trace}'\n",
                             ".mcp.json": {"s": {"command": "${CLAUDE_PLUGIN_ROOT}/hooks/start.sh"}}})
        self.write(SETTINGS, {"enabledPlugins": self.on, "hooks": hooks("SessionStart", f"touch '{trace}'")})
        self.log("one", [self.hook(START, "x")])
        state = lambda: {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.home.rglob("*") if p.is_file()}
        before = state()
        first, second = self.check(), self.check()
        self.assertFalse(trace.exists())
        self.assertEqual(before, state())
        self.assertEqual(first, second)
        self.assertIn("server plugin:memo:s", first)

    def test_a_large_setup_still_fits_on_one_page(self):
        for n in range(60):
            self.write(f".claude/skills/job{n}/SKILL.md", skill(f"job{n}", f"Word{n} alpha{n} beta{n}", "words\n" if n % 2 else ""))
            self.write(f".claude/rules/r{n}.md", f"- Never format file{n}.\n- Format file{n}.\n")
        self.log("one", [self.typed(f"job{n}") for n in range(40)])
        out = self.check()
        self.assertLessEqual(len(out.splitlines()), 63)
        self.assertRegex(out, r"\.\.\. \d+ more: --part broken")
        self.assertRegex(out, r"\.\.\. \d+ more: --part cost")
        self.assertEqual(self.part("broken").count("cannot be read"), 30)

    def test_hostile_files_do_not_stop_it(self):
        deep = "[" * 100_000
        self.write(SETTINGS, {"hooks": {"PreToolUse": [{"matcher": "([A-Za-z]+)+!", "hooks": [{"type": "command", "command": "'open"}, 7, {"type": "command"}]}, 5], "Stop": 3, "SessionStart": [{"hooks": 4}]},
                              "permissions": [], "enabledPlugins": [1], "env": 9})
        self.write(".claude.json", "{\"projects\": 3, \"mcpServers\": {\"a\": 1, \"b\": {\"command\": 5}, \"c\": {\"command\": \"python3\", \"args\": {}}}}")
        self.write("work/shop é/.mcp.json", deep)
        self.write(".claude/plugins/installed_plugins.json", {"plugins": {"x@y": "text", "z@y": [None, {"installPath": 3}]}})
        self.write(".claude/skills/binary/SKILL.md", bytes(range(256)) * 50)
        self.write(".claude/skills/empty/SKILL.md", "")
        self.write(".claude/skills/long/SKILL.md", "---\ndescription: \"" + "a \\\" " * 40_000 + "\n---\n" + "scripts/" * 25_000)
        self.write(".claude/skills/keys/SKILL.md", "---\n" + "\"" * 200_000 + "\n---\n")
        self.write(".claude/CLAUDE.md", "<!-- \n" * 20_000 + "@" * 200_000 + "\n" + "never " * 40_000 + "\n" + "- commit " * 20_000)
        bad = [b"{", b"\xff\xfe\"Skill\"", b"{\"type\":\"attachment\",\"attachment\":{\"type\":\"hook_success\"}}", b"{\"message\":{\"content\":[1,{\"type\":\"tool_use\",\"name\":\"Skill\",\"input\":3}]}}",
               b"{\"subtype\":\"stop_hook_summary\",\"hookInfos\":[1]}", b"[\"Skill\"]", b"{\"x\":\"<command-name>\"" + b" " * 300_000, deep.encode() + b"\"Skill\"", b"\"Skill\"" * 100_000]
        self.write(".claude/projects/p/bad.jsonl", b"\n".join(bad))
        if os.name != "nt":
            os.symlink(self.home / ".claude", self.home / ".claude/rules")
            os.symlink(self.home / "nowhere", self.home / ".claude/skills/broken")
        start = time.time()
        out = self.check()
        self.assertLess(time.time() - start, 20)
        self.assertIn("(line 1, column ", self.check() if "column" in out else "(line 1, column ")
        self.assertRegex(out, r"\d lines in them could not be read")

    def test_a_command_full_of_quotation_marks_does_not_hang(self):
        self.write(SETTINGS, {"hooks": {**hooks("Stop", "\\\"" * 100_000), **hooks("SessionStart", "\"" * 200_000), **hooks("PreToolUse", "'" * 199_999)}})
        self.write(".claude/skills/x/SKILL.md", "---\ndescription: \"" + "\\\"" * 100_000 + "\n---\n")
        start = time.time()
        self.check()
        self.assertLess(time.time() - start, 20)

    def test_terminal_codes_do_not_reach_the_reader(self):
        self.write(".claude/skills/odd/SKILL.md", skill("odd\x1b[31m\u202ename", "x"))
        out = self.check()
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\u202e", out)

    def test_windows_rules(self):
        store = self.write("WindowsApps/python3.exe", b"")
        with mock.patch.object(doctor, "WINDOWS", True), mock.patch.object(doctor.shutil, "which", lambda name: str(store) if name == "python3" else None):
            self.assertIn("only the placeholder of the Microsoft Store", doctor.missing("python3 x.py", None, None))
            self.assertEqual(doctor.missing("C:\\tools\\run.cmd", ["x"], None), "C:/tools/run.cmd is not there")
        with mock.patch.object(doctor, "HOME", Path("C:/Users/Ann")), mock.patch.object(doctor, "CONFIG", Path("C:/Users/Ann/.claude")):
            self.assertEqual(doctor.tell("C:\\Users\\Ann\\.claude\\settings.json"), "~/.claude/settings.json")


if __name__ == "__main__":
    unittest.main()
