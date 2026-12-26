#!/usr/bin/env python3
"""What a Claude Code setup costs, where it is broken and where it fights itself. Standard library, no network.
Reads files and session logs only. It starts no hook, server or plugin, and it changes nothing.

check               the whole report, in about 60 lines
check --part NAME   one part in full: cost, broken, clashes, slow, risks or use
"""
import sys
sys.dont_write_bytecode = True
import argparse, collections, datetime, json, os, re, shlex, shutil, time, warnings
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # With PYTHONSAFEPATH=1 Python does not look here by itself
from shared import clean, clip, mask, read_text, secrets, setup, slash, start

# ---------- how Claude Code behaves: from its documentation, and tried with the real program on the date below ----------

CHECKED, VERSION = "25 December 2026", "2.1.358"
ENTRY = 1536                      # characters of one skill that the model sees
CUT, PREVIEW = 10_000, 2_000      # longer output of a hook is replaced by its first characters
ROOM = "8,000 with 200,000 tokens, 30,000 with 1 million"      # characters for the list of skills
HOPS = 4                          # how far imports of imports are followed
TOOL_EVENTS = {"PreToolUse", "PostToolUse", "PostToolUseFailure", "PermissionRequest", "PermissionDenied"}
SPEAKS = {"SessionStart", "UserPromptSubmit", "UserPromptExpansion", "PostModelSwitch"}      # here plain output reaches the model
STARTS = {"startup", "resume", "clear", "compact", "fork"}
TOOLS = set("""Agent Artifact AskUserQuestion Bash BashOutput CodeHost CronCreate CronDelete CronList Edit EnterPlanMode EnterWorktree ExitPlanMode ExitWorktree Glob Grep
    KillShell LS LSP ListAgents ListMcpResourcesTool Monitor MultiEdit NotebookEdit NotebookRead PowerShell PushNotification REPL Read ReadMcpResourceTool RemoteTrigger
    ReportFindings ScheduleWakeup SendMessage SendUserFile Skill SlashCommand StructuredOutput SubagentHandback Task TaskCreate TaskGet TaskList TaskOutput TaskStop
    TaskUpdate TodoRead TodoWrite ToolSearch WebFetch WebSearch Workflow Write""".split())      # former names included
WAITS = {"SessionStart": "before the first answer", "UserPromptSubmit": "after every prompt", "PreToolUse": "before every matching tool call",
         "PostToolUse": "after every matching tool call", "Stop": "after every answer", "SessionEnd": "when the session ends"}
PARTS = {"cost": "COST: what every session starts with, largest first", "broken": "BROKEN", "clashes": "CLASHES", "slow": "SLOW HOOKS, times from the session logs",
         "risks": "RISKY SETTINGS (a value is never shown)", "use": "USE: real calls and typed commands. A mention does not count, a copied log counts once"}

WINDOWS = os.name == "nt"
full = lambda path: Path(os.path.abspath(os.path.expanduser(str(path))))
HOME = full("~")
MOVED = os.environ.get("CLAUDE_CONFIG_DIR")
CONFIG = full(MOVED) if MOVED else HOME / ".claude"
STATE = (CONFIG if MOVED else HOME) / ".claude.json"
PLUGINS = CONFIG / "plugins"
PROJECT = Path.cwd()
isfile, isdir = os.path.isfile, os.path.isdir


def tell(path):
    """A path as short as possible: from the project folder, or from ~."""
    text, here, home = slash(path), slash(PROJECT).rstrip("/") + "/", slash(HOME) + "/"
    if text.startswith(here) and not (text + "/").startswith(slash(CONFIG) + "/"):
        return text[len(here):]
    return "~/" + text[len(home):] if text.startswith(home) else text


size = lambda text: (len(text.split()), len(text))
plural = lambda n, word: f"{n:,} {word}" + ("" if n == 1 else "s")
some = lambda items, n: ", ".join(items[:n]) + (f" and {len(items) - n} more" if len(items) > n else "")
strings = lambda value: [x for x in ([value] if isinstance(value, str) else value if isinstance(value, list) else []) if isinstance(x, str)]
table = lambda value: value if isinstance(value, dict) else {}
yes = lambda value: str(value).strip().lower() in ("true", "yes", "on", "1")
squash = lambda name: re.sub(r"[^a-z0-9]", "", str(name).lower())
norm = lambda name: re.sub(r"[^A-Za-z0-9_-]", "_", str(name))      # how Claude Code writes a server's name into the names of its tools
last_part = lambda name: name.split(":")[-1]
middle = lambda values: sorted(values)[(len(values) - 1) // 2] if values else 0
tidy = lambda items: [text for _, text in sorted(set(items))]


def entries(folder):
    try:
        return sorted(Path(folder).iterdir())
    except OSError:
        return []


def md_files(folder):
    """Every .md file below a folder. Links are followed, circles are not."""
    seen, out = set(), []
    for base, dirs, names in os.walk(folder, followlinks=True):
        real = os.path.realpath(base)
        dirs[:] = [] if real in seen or len(out) > 5000 else sorted(dirs)
        if real not in seen:
            seen.add(real)
            out += [Path(base) / n for n in sorted(names) if n.endswith(".md")]
    return out


# ---------- files that begin with a head ----------

KEY = re.compile(r"[\"']?([A-Za-z_][\w .-]{0,80})[\"']?:(?:[ \t]+(.*)|[ \t]*)$")
QUOTED = {'"': re.compile(r"\"((?:[^\"\\]|\\[0abtnvfre \"/\\N_LPxuU])*)\"[ \t]*(?:#.*)?$"), "'": re.compile(r"'((?:[^']|'')*)'[ \t]*(?:#.*)?$")}


def head_of(text):
    """(fields, body, fault). Claude Code forgives odd values, but one line that cannot be read loses every field."""
    lines = text.replace("\r\n", "\n").split("\n")
    if lines[0].rstrip() != "---":
        late = next((n for n, line in enumerate(lines[:30], 1) if line.rstrip() == "---" and re.match(r"(name|description)\s*:", "".join(lines[n:n + 1]))), 0)
        return {}, text, f"its head starts in line {late} and not in line 1, so it is read as plain text" if late else ""
    end = next((i for i, line in enumerate(lines[1:], 1) if line.rstrip() == "---"), None)
    if end is None:
        return {}, text, "its head is never closed with ---, so it is read as plain text"
    body, found = "\n".join(lines[end + 1:]), []      # found: [line number, key, value, the lines below it]
    lost = lambda n: ({}, body, f"line {n} of its head cannot be read, so every field in it is lost")
    for n, line in enumerate(lines[1:end], 2):
        m = KEY.match(line)
        if m:
            found.append([n, m.group(1).strip().lower(), (m.group(2) or "").strip(), []])
        elif found and (line[:1] == " " or line.startswith("- ") and not found[-1][2] or line.strip() in ("]", "}")):
            found[-1][3].append((n, line.strip()))
        elif line.strip() and line[0] != "#":
            return lost(n)
    fields = {}
    for n, key, value, more in found:
        joined = " ".join(filter(None, [value] + [x for _, x in more]))
        if re.fullmatch(r"[>|][+-]?\d?", value):
            fields[key] = joined[len(value):].strip()
        elif joined[:1] in QUOTED:
            m = QUOTED[joined[0]].match(joined)
            if not m:
                return lost(n)
            fields[key] = m.group(1).replace("''", "'") if joined[0] == "'" else re.sub(r"\\(.)", lambda c: " " if c.group(1) in "ntr" else c.group(1), m.group(1))
        else:
            wrong = n if value[:2] in ("- ", "? ") else next((k for k, x in more if re.search(r":(\s|$)", x)), 0) if value and value[0] not in "[{" else 0
            if wrong:
                return lost(wrong)
            fields[key] = joined if key in ("description", "when_to_use") else re.split(r"(?:^|\s)#", joined)[0].strip()
    return fields, body, ""


def seen_lines(text):
    """The lines of an instruction file as the model gets them. None stands for a line in a comment of its own."""
    out, fence, hidden, at, last = [], False, False, 0, text.rfind("-->")
    for line in text.split("\n"):
        hidden = hidden or not fence and line.startswith("<!--") and at < last
        at += len(line) + 1
        out.append(None if hidden else line)
        if hidden:
            hidden = "-->" not in line
        elif re.match(r" {0,3}(```|~~~)", line):
            fence = not fence
    return out


# ---------- the setup ----------

class Setup:
    """The setup as its files describe it. Faults are kept as (weight, text), the worst with the smallest weight."""

    def __init__(self):
        self.broken, self.cache, self.plugins, self.off, self.scoped = [], {}, {}, [], 0
        self.mods = []      # programs of a plugin that run inside Claude Code, since 2.1.287
        self.rules, self.skills, self.hooks, self.servers, self.styles, self.blocks, self.shared = [], [], [], [], [], [], collections.defaultdict(list)
        self.chain = [PROJECT, *PROJECT.parents]
        self.top = next((f for f in self.chain if os.path.exists(f / ".git")), None)
        self.near = self.chain[:self.chain.index(self.top) + 1] if self.top else self.chain
        self.state = self.load(STATE)
        files = [CONFIG / "settings.json", PROJECT / ".claude/settings.json", (self.top or PROJECT) / ".claude/settings.local.json",
                 PROJECT / ".claude/settings.local.json"]
        self.settings = [(p, self.load(p)) for p in dict.fromkeys(files) if os.path.lexists(p)]
        self.shown = {k: v for k, (v, _) in self.merged("skillOverrides").items()}
        self.quiet = yes(self.value("disableAllHooks"))
        self.find_plugins()
        self.add_folder(CONFIG, "yours")
        for level, f in enumerate(self.near, 1):
            if f / ".claude" not in (CONFIG, HOME / ".claude"):
                self.add_folder(f / ".claude", "the project's", level=level)
        self.settle_names()
        self.find_rules()
        for path, data in self.settings:
            self.add_hooks(data.get("hooks"), "", path)
        self.find_servers()

    def fault(self, weight, text):
        self.broken.append((weight, text))

    def value(self, key):
        return next((data[key] for _, data in reversed(self.settings) if key in data), None)

    def merged(self, key):
        return {k: (v, path) for path, data in self.settings for k, v in table(data.get(key)).items()}

    def load(self, path):
        """The JSON object in a file. A missing file is no fault, an unreadable one is."""
        path = Path(os.path.normpath(path))
        if path not in self.cache:
            self.cache[path] = {}
            text = read_text(path, 100_000_000) if os.path.lexists(path) else ""
            try:
                self.cache[path] = table(json.loads(text)) if text and text.strip() else {}
            except (ValueError, RecursionError) as e:
                place = f" (line {e.lineno}, column {e.colno})" if hasattr(e, "lineno") else ""
                self.fault(0, f"{tell(path)} is not valid JSON{place}. Claude Code ignores all of it")
            if text is None:
                self.fault(1, f"{tell(path)} cannot be read")
        return self.cache[path]

    # ----- plugins

    def find_plugins(self):
        switches, here = self.merged("enabledPlugins"), {slash(f).casefold() for f in self.chain}
        record = table(self.load(PLUGINS / "installed_plugins.json").get("plugins"))
        for key, places in record.items():
            on = switches.get(key, (None,))[0]
            if on is False:
                self.off.append(key.split("@")[0])
                continue
            for p in map(table, places if isinstance(places, list) else [places]):
                mine = p.get("scope") not in ("project", "local") or on is True and slash(p.get("projectPath") or PROJECT).casefold() in here
                if mine and isinstance(p.get("installPath"), str):
                    folder = full(p["installPath"])
                    if not isdir(folder):
                        self.fault(3, f"plugin {key} is switched on, but its folder is not there: {tell(folder)}")
                    elif folder not in self.plugins.values():
                        self.add_plugin(key, folder)
        for d in (d for bucket in entries(PLUGINS / "synced") for d in entries(bucket)):
            if isdir(d / ".claude-plugin") and switches.get(d.name + "@synced", (True,))[0] is not False:
                self.add_plugin(d.name, d)
        for key, (on, path) in switches.items():
            if on is True and key not in record and not key.endswith(("@builtin", "@synced", "@skills-dir", "@inline")):
                self.fault(3, f"plugin {key} is switched on in {tell(path)}, but it is not installed. Nothing of it loads")

    def add_plugin(self, key, folder):
        manifest = self.load(folder / ".claude-plugin/plugin.json")
        name = manifest["name"] if isinstance(manifest.get("name"), str) else key.split("@")[0]
        self.plugins[name] = folder
        listed = self.add_folder(folder, name, name + ":", manifest)
        if not isdir(folder / "skills") and not listed("skills") and isfile(folder / "SKILL.md"):
            self.add_skill(folder / "SKILL.md", name, name + ":", folder.name)
        for path in dict.fromkeys([folder / "hooks/hooks.json"] + listed("hooks")):
            self.add_hooks(self.load(path).get("hooks"), name, path, folder)
            self.mods += [f"{os.path.basename(slash(m))} of {name}" for m in strings(self.load(path).get("modules"))]
        self.add_hooks(manifest.get("hooks"), name, folder / ".claude-plugin/plugin.json", folder)
        for path in dict.fromkeys([folder / ".mcp.json"] + listed("mcpServers")):
            self.add_servers(self.load(path).get("mcpServers", self.load(path)), "plugin " + name, path, folder)
        self.add_servers(manifest.get("mcpServers"), "plugin " + name, folder / ".claude-plugin/plugin.json", folder)

    # ----- skills, commands, agents and output styles: yours, the project's or a plugin's

    def add_folder(self, folder, owner, prefix="", given=None, level=0):
        listed = lambda field: [Path(os.path.normpath(folder / p)) for p in strings(table(given).get(field))]
        for place in dict.fromkeys([folder / "skills"] + listed("skills")):
            if isfile(place / "SKILL.md") and prefix:
                self.add_skill(place / "SKILL.md", owner, prefix, place.name)
            else:
                self.skill_folder(place, owner, prefix, level)
        for kind in ("command", "agent"):
            for place in listed(kind + "s") or [folder / (kind + "s")]:
                for path in [place] if isfile(place) else md_files(place):
                    name = ":".join([path.stem] if path == place else [*path.relative_to(place).parts[:-1], path.stem])
                    fields = head_of(read_text(path) or "")[0] if kind == "agent" and not prefix else {}
                    if kind == "command" or prefix or fields.get("name") and fields.get("description"):      # other files beside your agents are notes
                        self.add_skill(path, owner, prefix, fields.get("name") or name, kind, level)
        self.styles += [(p, owner if prefix else "") for p in md_files(folder / "output-styles")]
        return listed

    def skill_folder(self, folder, owner, prefix, level=0):
        for d in entries(folder):
            inside = entries(d) if isdir(d) and not prefix else []
            if d.name == "synced" and owner == "yours":
                for bucket in inside:
                    self.skill_folder(bucket, "claude.ai", "anthropic-skills:")
            elif isfile(d / "SKILL.md"):
                self.add_skill(d / "SKILL.md", owner, prefix, d.name, "skill", level)
            elif any(x.name.lower() == "skill.md" for x in inside):
                self.fault(5, f"{tell(d)}: the file has to be called SKILL.md in capitals. It never loads")
            elif any(isfile(x / "SKILL.md") for x in inside) and not isdir(d / ".claude-plugin"):
                self.fault(5, f"{tell(d)}: {some([x.name for x in inside if isfile(x / 'SKILL.md')], 3)} one folder too deep. Nothing in it loads")
            elif d.suffix.lower() == ".md" and d.stem.lower() != "readme" and isfile(d) and not prefix:
                self.fault(5, f"{tell(d)} is a loose file. A skill needs its own folder with a SKILL.md, so it never loads")

    def add_skill(self, path, owner, prefix, folder, kind="skill", level=0):
        text = read_text(path)
        if text is None:
            return self.fault(4, f"{tell(path)} cannot be read as text")
        fields, body, fault = head_of(text)
        if fault:
            self.fault(4, f"{tell(path)}: {fault}. The model gets " + ("nothing of it" if prefix else "its first line as description"))
        folder, called = prefix + folder, fields.get("name", "") if kind == "skill" else ""
        name, mode = prefix + last_part(called) if called else folder, "on" if prefix else self.shown.get(folder, self.shown.get(called, "on"))
        about = fields.get("description") or ("" if prefix else next((x.strip().lstrip("#").strip() for x in body.split("\n") if x.strip()), ""))
        about += " - " + fields["when_to_use"] if fields.get("when_to_use") else ""
        manual = yes(fields.get("disable-model-invocation")) or mode == "user-invocable-only"
        if kind == "agent":
            tools = ", ".join(filter(None, (x.strip(" '\"[]") for x in re.split(r",|(?:^|\s)- ", fields.get("tools", ""))))) or "All tools"
            line = f"{folder}: {about or 'Agent from ' + owner + ' plugin'} (Tools: {tools})"
        else:
            shown = about if len(about) <= ENTRY else about[:ENTRY - 1] + "…"
            line = folder + (f" ({name})" if name != folder else "") + (f": {shown}" if shown and mode != "name-only" else "")
            line = "" if manual or mode == "off" or "paths" in fields or prefix and not about else line
        # Which one wins if a name is there twice: a skill before a command, yours before the project's, but the project's agent before yours
        self.skills.append({"kind": kind, "name": name, "folder": folder, "owner": owner, "path": path, "about": about, "line": line, "body": body,
                            "plugin": bool(prefix), "rank": (kind == "command", 99 if kind == "agent" and not level else level)})

    def settle_names(self):
        self.skills.sort(key=lambda s: s["rank"])
        first, taken = {}, {s["folder"] for s in self.skills}
        for s in self.skills:
            if first.setdefault((s["kind"] == "agent", s["folder"]), s) is not s:
                s["line"] = ""
            if s["name"] != s["folder"] and s["name"] in taken:      # the name belongs to another one, so the folder counts
                s["line"], s["name"] = s["line"].replace(f"{s['folder']} ({s['name']})", s["folder"], 1), s["folder"]
            taken.add(s["name"])

    # ----- rule files

    def find_rules(self):
        self.seen, folders = set(), [f for f in reversed(self.chain) if not (MOVED and f == HOME)]
        for path in [CONFIG / "CLAUDE.md", *md_files(CONFIG / "rules")]:
            self.add_rule(path)
        before = len(self.rules)
        for f in folders:
            for path in [f / "CLAUDE.md", f / ".claude/CLAUDE.md", *md_files(f / ".claude/rules"), f / "CLAUDE.local.md"]:
                self.add_rule(path)
        if not any(r["path"].name in ("CLAUDE.md", "CLAUDE.local.md") for r in self.rules[before:]):
            for f in folders:
                self.add_rule(f / "AGENTS.md")      # read only where the project has no CLAUDE.md
        memory = CONFIG / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(self.top or PROJECT)) / "memory/MEMORY.md"
        off, where = self.merged("env").get("CLAUDE_CODE_DISABLE_AUTO_MEMORY") or (os.environ.get("CLAUDE_CODE_DISABLE_AUTO_MEMORY"), None)
        if str(off).lower() in ("1", "true"):
            if not any(on is True and name.startswith("claude-mem@") for name, (on, _) in self.merged("enabledPlugins").items()):
                self.fault(3, f"CLAUDE_CODE_DISABLE_AUTO_MEMORY in {tell(where) if where else 'the environment'} switches off the memory of Claude Code itself. claude-mem can "
                              "have set it at its installation, and it stays when that plugin is switched off. If that was not wanted, delete the entry")
        elif self.value("autoMemoryEnabled") is not False and isfile(memory):
            self.rules.append({"path": memory, "lines": (read_text(memory) or "")[:25_000].split("\n")[:200], "raw": [], "label": "memory index"})

    def add_rule(self, path, hop=0):
        real = os.path.realpath(path)
        if not isfile(path) or real in self.seen or hop > HOPS:
            return
        self.seen.add(real)
        text = read_text(path, 4_194_304)
        if text is None:
            return self.fault(4, f"{tell(path)} cannot be read as text, or is larger than 4 MB. Nothing of it loads")
        text = text.replace("\r\n", "\n")
        fields, body, _ = head_of(text)
        if "paths" in fields:
            self.scoped += 1
            return
        lines, fence = [None] * (text.count("\n") - body.count("\n")) + seen_lines(body), False
        self.rules.append({"path": Path(path), "lines": lines, "raw": text.split("\n"), "label": "import" if hop else "rules"})
        for n, line in enumerate(lines, 1):
            fence ^= bool(re.match(r"\s*(```|~~~)", line or ""))
            if fence or "@" not in (line or ""):
                continue
            for m in re.finditer(r"(?:^|\s)@((?:[^\s\\`]|\\ ){1,500})", re.sub(r"`[^`]*`", "", line[:20_000])):
                name = m.group(1).replace("\\ ", " ").rstrip(".,;:!?)")
                target = os.path.expanduser(name) if name.startswith("~") else os.path.join(os.path.dirname(path), name)
                if isfile(target):
                    self.add_rule(target, hop + 1)
                elif re.search(r"\.(md|txt|json|ya?ml|toml)$", name, re.I):
                    self.fault(4, f"{tell(path)}:{n} imports @{name}, which is not there. No session says so")

    # ----- hooks and servers

    def add_hooks(self, block, owner, path, root=None):
        for event, groups in table(block).items() if not self.quiet else []:
            for g in map(table, groups if isinstance(groups, list) else []):
                for h in filter(None, map(table, g["hooks"] if isinstance(g.get("hooks"), list) else [])):
                    command = str(h.get("command") or h.get("prompt") or h.get("url") or h.get("tool") or "")
                    args = [str(x) for x in h["args"]] if isinstance(h.get("args"), list) else None
                    hook = {"event": event, "matcher": str(g.get("matcher") or ""), "type": h.get("type", "command"), "command": command, "args": args,
                            "log": " ".join([command, *(args or [])]), "owner": owner, "path": path, "root": root, "tools": set(),
                            "async": yes(h.get("async")) or yes(h.get("asyncRewake"))}
                    same = lambda o: not o["owner"] and all(o[k] == hook[k] for k in ("event", "matcher", "log", "type"))
                    if owner or not any(map(same, self.hooks)):      # the same hook in two settings files runs once
                        self.hooks.append(hook)

    def find_servers(self):
        projects = table(self.state.get("projects"))
        mine = next((table(v) for k, v in projects.items() if slash(k).casefold() == slash(PROJECT).casefold()), {})
        self.add_servers(mine.get("mcpServers"), "this project, only for you", STATE)
        for f in self.chain:
            self.add_servers(self.load(f / ".mcp.json").get("mcpServers"), "the project", f / ".mcp.json")
        self.add_servers(self.state.get("mcpServers"), "yours", STATE)
        off = {*strings(mine.get("disabledMcpServers")), *strings(self.value("disabledMcpjsonServers"))}
        self.servers = [s for s in self.servers if s["name"] not in off]

    def add_servers(self, block, scope, path, root=None):
        for name, conf in table(block).items():
            conf = table(conf)
            address, args = conf.get("url") or conf.get("httpUrl"), conf.get("args")
            full = f"plugin:{scope[7:]}:{name}" if root else name
            if (isinstance(conf.get("command"), str) or isinstance(address, str)) and not (root and any(s["name"] == full for s in self.servers)):
                self.servers.append({"name": full, "scope": scope, "path": path, "root": root, "url": str(address or ""), "command": str(conf.get("command") or ""),
                                     "args": [str(a) for a in args] if isinstance(args, list) else [], "all": conf.get("alwaysLoad") is True})


# ---------- session logs ----------

NEEDLES = (b'"hook_', b"stop_hook_summary", b"async_hook", b'"Skill"', b"<command-name>", b"_listing", b"_delta", b'"mcp__', b'"Agent"', b'"Task"', b'"tools-used"')
NOISE = re.compile(rb'\{"type":\s?"(?:api-request|file-history|cost-state|queue-op|last-prompt)|.{0,400}?"type":\s?"prompt_snapshot"', re.S)
TYPED = re.compile(r"\s*(?:<command-message>[^<]{0,300}</command-message>\s*)?<command-name>/?([\w:.-]+)</command-name>")


class Logs:
    """Session logs, newest first. Their format is internal to Claude Code, so everything unknown is passed over."""

    def __init__(self, seconds):
        self.runs, self.loose = collections.defaultdict(list), collections.defaultdict(list)
        self.called, self.typed, self.last, self.tools = collections.Counter(), collections.Counter(), {}, set()
        self.servers, self.now, self.version, self.oldest, self.newest = {}, {}, "", "", ""
        self.seen, self.known, self.timed, self.bad, self.read = set(), set(), collections.Counter(), 0, 0
        files, self.until = [], time.monotonic() + seconds
        for base, _, names in os.walk(CONFIG / "projects"):
            for path in (os.path.join(base, n) for n in names if n.endswith(".jsonl")):
                try:
                    files.append((-os.stat(path).st_mtime, path))
                except OSError:
                    self.bad += 1
        self.count = len(files)
        for _, path in sorted(files):
            if not self.read_file(path):
                break
            self.read += 1

    def read_file(self, path):
        """False if the time ran out."""
        try:
            with open(path, "rb") as f:
                for n, line in enumerate(f):
                    if n % 200 == 0 and time.monotonic() > self.until:
                        return False
                    if not NOISE.match(line) and any(x in line for x in NEEDLES):
                        try:
                            self.row(json.loads(line), path)
                        except (ValueError, TypeError, AttributeError, KeyError, RecursionError):
                            self.bad += 1
        except OSError:
            self.bad += 1
        return True

    def row(self, row, path):
        when, a, message = str(row.get("timestamp") or ""), row.get("attachment"), row.get("message")
        self.tools.update(strings(row.get("tools")))
        mark = (row.get("uuid") or str(message or a or row.get("content"))[:300], when)      # a forked or resumed log repeats earlier rows with their id and time
        if mark in self.seen:
            return
        self.seen.add(mark)
        self.version = str(row.get("version") or self.version) if when >= self.newest else self.version
        self.newest, self.oldest = max(self.newest, when), min(self.oldest or when, when or self.oldest)
        if isinstance(a, dict):
            self.attachment(a, row, path, when)
        elif row.get("subtype") == "stop_hook_summary":
            for info in row.get("hookInfos") or []:
                key = (row.get("toolUseID"), info.get("command"))
                if self.timed[key]:      # a hook with output has an entry of its own
                    self.timed[key] -= 1
                elif info.get("durationMs") is not None:
                    self.run("SubagentStop" if row.get("isSidechain") else "Stop", info.get("command"), row, when, ms=info["durationMs"])
        else:
            content = message.get("content") if isinstance(message, dict) else row.get("content")
            for b in map(table, [{"type": "text", "text": content}] if isinstance(content, str) else content if isinstance(content, list) else []):
                if b.get("type") == "tool_use":
                    name, given = str(b.get("name")), table(b.get("input"))
                    self.tools.add(name)
                    if name.startswith("mcp__") or name in ("Skill", "Agent", "Task"):
                        self.use(self.called, name.split("__")[1] if name.startswith("mcp__") else given.get("skill") or given.get("subagent_type"), when)
                elif b.get("type") == "text" and row.get("type") in ("user", "system"):
                    m = TYPED.match(str(b.get("text"))[:2000])
                    self.use(self.typed, m.group(1) if m else "", when)

    def use(self, counter, name, when):
        name = str(name or "")[:120]
        if name:
            counter[name] += 1
            self.last[name] = max(self.last.get(name, ""), when)

    def run(self, event, command, row, when, text="", ms=None, tool="", error=""):
        entry = {"session": str(row.get("sessionId")), "cwd": slash(row.get("cwd") or ""), "time": when, "size": size(text[:PREVIEW] if len(text) > CUT else text),
                 "ms": ms if type(ms) in (int, float) else None, "printed": len(text), "error": error}
        (self.runs if command else self.loose)[(event, str(command or tool))].append(entry)

    def attachment(self, a, row, path, when):
        kind, (event, _, tool) = str(a.get("type")), str(a.get("hookName") or a.get("hookEvent") or "").partition(":")
        session = str(row.get("sessionId"))
        if kind in ("hook_success", "hook_non_blocking_error", "hook_error_during_execution", "hook_cancelled", "hook_blocking_error"):
            out, blocked = str(a.get("stdout") or a.get("content") or ""), table(a.get("blockingError"))
            text = str(blocked.get("blockingError") or "")
            if kind == "hook_success":
                try:
                    data = json.loads(out) if out.lstrip()[:1] == "{" else None
                except (ValueError, RecursionError):
                    data = None
                text = out if event in SPEAKS else ""
                if isinstance(data, dict):
                    text = str(table(data.get("hookSpecificOutput")).get("additionalContext") or "")
                    self.known.add((session, event, "<persisted" if len(text) > CUT else text.strip()))
            command, failed = a.get("command") or blocked.get("command"), kind in ("hook_non_blocking_error", "hook_error_during_execution")
            error = "stopped at its time limit" if a.get("timedOut") else f"exit code {a.get('exitCode')}" if failed else ""
            self.run(event, command, row, when, text, a.get("durationMs"), error=error)
            self.timed[(a.get("toolUseID"), command)] += event in ("Stop", "SubagentStop") and a.get("durationMs") is not None
        elif kind in ("hook_additional_context", "async_hook_response"):
            for text in strings(a.get("content")) or strings(table(table(a.get("response")).get("hookSpecificOutput")).get("additionalContext")):
                if (session, event, "<persisted" if text.startswith("<persisted") else text.strip()) not in self.known:
                    self.run(event, None, row, when, text, tool=tool)
        elif not row.get("isSidechain"):
            self.received(kind, a, row, path, when)

    def received(self, kind, a, row, path, when):
        """What the newest session with it really got: servers, and for this project the list of skills."""
        got = collections.defaultdict(lambda: {"fault": ""})
        if kind == "mcp_instructions_delta":
            for name, block in zip(a.get("addedNames") or [], a.get("addedBlocks") or []):
                got[norm(name)]["text"] = str(block)
        elif kind == "deferred_tools_delta":
            for name in strings(a.get("addedNames")):
                self.tools.add(name)
                if name.startswith("mcp__"):
                    got[name.split("__")[1]].setdefault("tools", []).append(name)
            for fault, field in (("did not start", "failedMcpServers"), ("needs a sign-in", "needsAuthMcpServers")):
                for s in a.get(field) or []:
                    code = table(s).get("errorCode")
                    got[norm(table(s).get("name") or s)]["fault"] = fault + (f" ({clip(code, 30)})" if code else "")
        elif kind == "skill_listing" and a.get("isInitial") is not False and slash(row.get("cwd") or "").casefold() == slash(PROJECT).casefold() \
                and self.now.get("path", path) == path:
            self.now = {"path": path, "lines": re.split(r"\n(?=- )", str(a.get("content")))}
        for name, news in got.items():
            if self.servers.setdefault(name, {"path": path})["path"] == path:
                self.servers[name].update(news)


# ---------- hooks: what they run and which runs belong to them ----------

BUILTINS = set("[ [[ { ( ! : . test echo cd if for while until case exit true false printf set export read trap eval source unset command function type wait".split())
GIT_BASH = set("awk basename bash cat chmod cp cut date diff dirname env find grep head ls mkdir mktemp mv readlink rm sed sh sleep sort tail tee touch tr uname uniq wc which xargs".split())  # Windows gets these with Git, whose shell runs the hooks
SCRIPT = r"\.(?:sh|py|[cm]?js|ts|cmd|bat|ps1|rb|pl|exe)\b"
HOLDER = re.compile(r"\$(?:\{(X)(?::-[^}]*)?\}|(X)\b)".replace("X", "CLAUDE_PLUGIN_ROOT|CLAUDE_PROJECT_DIR|CLAUDE_CONFIG_DIR|HOME"))


def fill(word, root):
    """The word with the folders that Claude Code or the shell puts in."""
    folders = {"CLAUDE_PLUGIN_ROOT": root, "CLAUDE_PROJECT_DIR": PROJECT, "CLAUDE_CONFIG_DIR": CONFIG, "HOME": HOME}
    return HOLDER.sub(lambda m: str(folders.get(m.group(1) or m.group(2)) or m.group(0)), str(HOME) + word[1:] if re.match(r"~[/\\]", word) else word)


def missing(command, args, root):
    """What a command needs and is not there, in words. Empty if all is there, or if it cannot be told without running it."""
    try:
        words = [command, *args] if args is not None else shlex.split((command.replace("\\", "/") if WINDOWS else command)[:20_000])
    except ValueError:
        return ""
    while args is None and words and re.match(r"\w+=", words[0]):
        words = words[1:]
    words, unknown = [fill(w, root) for w in words], lambda w: re.search(r"[$`*?(]|%\w+%", w)
    if not words or words[0] in BUILTINS or unknown(words[0]) or args is None and "||" in words:      # with || its author expects that it can fail
        return ""
    program, path, there = words[0], "/" in words[0] or WINDOWS and "\\" in words[0], shutil.which(words[0])
    if not path and not there:
        return "" if WINDOWS and program in GIT_BASH and shutil.which("git") else f"the program {clip(program, 60)} is not on this PATH"
    if WINDOWS and there and "windowsapps" in there.lower() and not os.path.getsize(there):
        return f"{program} is only the placeholder of the Microsoft Store here"
    script = next((w for w in words[1:] if os.path.isabs(w) and re.search(SCRIPT + "$", w) and not unknown(w)), "")
    gone = next((w for w in (path and program, script) if w and not isfile(os.path.join(PROJECT, w))), "")
    return f"{tell(gone)} is not there" if gone else ""


def hook_name(h):
    file = re.search(r"([\w.-]{1,80}" + SCRIPT + ")", h["log"][:5000])
    return clip(mask(file.group(1) if file else h["log"]), 40)


def what(h):
    return f"hook {h['event']} " + (f"of {h['owner']}" if h["owner"] else f"in {tell(h['path'])}") + f" ({hook_name(h)})"


def fits(matcher, value):
    """Does a matcher take this value? None if that cannot be told safely."""
    if matcher in ("", "*"):
        return True
    if re.fullmatch(r"[\w\- ,|]*", matcher):
        return value in re.split(r"\s*[|,]\s*", matcher.strip())
    if len(matcher) > 500 or re.search(r"\([^)]*[+*|{][^)]*\)\??[+*{]", matcher):
        return None
    try:
        return re.search(matcher, value) is not None
    except (re.error, RecursionError):
        return None


def join_runs(found, logs):
    """Give each hook its runs. Hooks that write the same command into the log cannot be told apart."""
    inside = lambda cwd: (cwd + "/").casefold().startswith(slash(found.top or PROJECT).casefold() + "/")
    groups = collections.defaultdict(list)
    for h in found.hooks:
        groups[(h["event"], h["log"])].append(h)
    for key, hooks in groups.items():
        everywhere = any(h["owner"] or h["path"] == CONFIG / "settings.json" for h in hooks)
        for h in hooks:
            h["runs"], h["twins"] = [r for r in logs.runs.get(key, []) if everywhere or inside(r["cwd"])], sorted({x["owner"] or tell(x["path"]) for x in hooks})
    for (event, tool), runs in logs.loose.items():      # text that came without the name of its hook
        able = [h for h in found.hooks if h["event"] == event and (event not in TOOL_EVENTS or fits(h["matcher"], tool)) and not any(r["size"][0] for r in h["runs"])]
        if len(able) == 1:
            able[0]["runs"] = able[0]["runs"] + runs
        elif able:
            found.shared[(event, ", ".join(sorted({what(h).partition(" ")[2] for h in able})))] += runs


def check_hooks(found, logs):
    faults = collections.defaultdict(list)
    tools = TOOLS | {t for t in logs.tools if len(t) < 200} | {f"mcp__{s}__x" for s in {norm(s["name"]) for s in found.servers} | set(logs.servers)}
    for h in found.hooks:
        note = lambda weight, text: faults[(weight, h["owner"], text)].append(h)
        pool = tools if h["event"] in TOOL_EVENTS else STARTS if h["event"] == "SessionStart" else set()
        h["tools"] = {t for t in pool if fits(h["matcher"], t)}
        if pool and all(fits(h["matcher"], t) is False for t in pool) and not re.search(r"mcp__.*[^\w|, -]", h["matcher"]):
            near = sorted({t for t in pool for part in re.split(r"[|, ]+", h["matcher"]) if t.lower() == part.lower()})
            server = re.fullmatch(r"mcp__[\w-]+", h["matcher"])
            why = f"case counts, so write {', '.join(near)}" if near else "add .* to take every tool of that server" if server else "no such name is known"
            note(3, f"the matcher {clip(h['matcher'], 60)} matches nothing, so it never runs ({why})")
        if h["type"] == "command" and h["command"]:
            fault, shell = missing(h["command"], h["args"], h["root"]), h["args"] is None
            bare = re.sub(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"", '""', h["command"][:5000]) if shell else ""
            broken = re.search("(" + HOLDER.pattern + r"[\w/-]*)[ \t]+[\w.-]+/[\w./-]*" + SCRIPT, bare)
            if broken and not os.path.exists(fill(broken.group(1), h["root"])):
                note(2, "its path has a space and no quotation marks, so it is cut there")
            elif fault:
                blocks = h["event"] == "PreToolUse" and fault.endswith("not there") and re.match(r"py(?:thon)?[\d.]*\s", h["command"] + " ")
                note(1 if blocks else 2, fault + (". Then it ends with code 2, which blocks every matching tool call" if blocks else ""))
            elif re.search(r"(?<![=\w])" + HOLDER.pattern, bare):
                now = " " in f"{h['root'] or ''}{HOME}"
                note(2 if now else 8, "a path without quotation marks. It breaks at the space in this folder" if now else
                     "a path without quotation marks. It works here and breaks where the folder has a space")
        bad, long = [r["error"] for r in h["runs"] if r["error"]], max((r["printed"] for r in h["runs"]), default=0)
        if bad and len(bad) * 2 >= len(h["runs"]):
            note(2, f"failed in {len(bad)} of {plural(len(h['runs']), 'run')} in the logs ({clip(bad[0], 30)})")
        if long > CUT:
            note(3, f"printed {long:,} characters. Above {CUT:,} the model gets only the first {PREVIEW:,}")
    for (weight, owner, fault), hooks in faults.items():
        names = some(sorted({f"{h['event']} {hook_name(h)}" for h in hooks}), 3)
        found.fault(weight, (what(hooks[0]) if len(hooks) == 1 else f"{len(hooks)} hooks of {owner or 'your settings'} ({names})") + ": " + fault)


def per_session(runs):
    """Words and characters in a usual session, from the 20 newest sessions with an entry of this hook."""
    sums = {}
    for r in sorted(runs, key=lambda r: r["time"], reverse=True):
        if r["session"] in sums or len(sums) < 20:
            sums[r["session"]] = [a + b for a, b in zip(sums.get(r["session"], (0, 0)), r["size"])]
    return middle([w for w, _ in sums.values()]), middle([c for _, c in sums.values()])


# ---------- cost and faults ----------

def part_cost(found, logs):
    rows, by, unknown, free = [], collections.Counter(), [], 0

    def add(sizes, label, owner=""):
        rows.append((*sizes, label))
        by[owner] += sizes[1]
    marks = {id(b["rule"]): b for b in found.blocks}
    for r in found.rules:
        b = marks.get(id(r))
        block = f", {b['words']} of these words in the block of {b['name']}" if b else ""
        add(size("\n".join(x for x in r["lines"] if x is not None).strip()), f"{r['label']} {tell(r['path'])}{block}")
    for s in found.skills:
        if s["line"]:
            long = f", cut: {len(s['about']):,} characters written, {ENTRY:,} shown" if len(s["about"]) > ENTRY and s["kind"] != "agent" else ""
            add(size(s["line"]), f"{s['kind']} {s['name']}{long}", s["owner"])
        else:
            free += 1
    for h in {(h["event"], h["log"]): h for h in reversed(found.hooks)}.values():
        label = what(h) if len(h["twins"]) == 1 else f"hook {h['event']} of {' or '.join(h['twins'])} ({hook_name(h)}), the log does not say which"
        sizes = per_session(h["runs"])
        if sizes[1]:
            add(sizes, f"{label}, {plural(len(h['runs']), 'run')}", h["owner"])
        elif not h["runs"]:
            unknown.append(label.partition(" ")[2])
    for (event, names), runs in found.shared.items():
        add(per_session(runs), f"hook {event}, the log does not say which: {names}")
    style = str(found.value("outputStyle") or "").lower()
    for path, owner in found.styles:
        fields, body, _ = head_of(read_text(path) or "")
        name = (owner + ":" if owner else "") + (fields.get("name") or path.stem)
        if style and style in (name.lower(), path.stem.lower()) or owner and yes(fields.get("force-for-plugin")):
            add(size(body.strip()), f"output style {name}", owner)
            style = ""
    if style not in ("", "default"):
        unknown.append(f"output style {clip(style, 40)} (built in, or its file is missing)")
    for s in found.servers:
        got = logs.servers.get(norm(s["name"]), {})
        text, names = got.get("text", ""), got.get("tools", [])
        if text or names:
            add(size(text + " " + " ".join(names)), f"server {s['name']}, its own text and {plural(len(names), 'tool name')}", s["scope"][7:] if s["root"] else "")
        else:
            unknown.append("server " + s["name"])
    rows.sort(key=lambda r: (-r[1], r[2]))
    total, plugins = sum(r[1] for r in rows), sorted((-by[n], n) for n in found.plugins if by[n])
    after = [] if not rows else [f"{sum(r[0] for r in rows):6,} {total:6,}  SUM of {len(rows)}, about {total // 4:,} tokens (a guess of 4 characters each, "
                                 "too low for tables and for Japanese or Chinese)"]
    if plugins:
        after.append("By plugin, in characters: " + some([f"{n} {-c:,}" for c, n in plugins], 12))
    if unknown:
        after.append(f"NOT MEASURED, so not in the sum ({len(unknown)}): {some(sorted(unknown), 8)}. The logs have no entry of them. "
                     "A hook that prints nothing leaves none, except at Stop")
    if found.mods:
        after.append(f"RUNS INSIDE CLAUDE CODE, so no log shows what it costs: {some(found.mods, 5)}. Such a part can read the chat and use a model on your account. Look into it")
    whole = ["server " + s["name"] + " in " + tell(s["path"]) for s in found.servers if s["all"]]
    if str(table(found.value("env")).get("ENABLE_TOOL_SEARCH", "")).lower() in ("false", "0"):
        after.append("ALL TOOLS OF ALL SERVERS are loaded in full at every start, because ENABLE_TOOL_SEARCH is off in the settings. Without it Claude looks a tool up when it needs one")
    elif whole:
        after.append(f'LOADED IN FULL at every start, because of "alwaysLoad": true: {some(whole, 5)}. '
                     "With many tools that is a large cost. Without the entry Claude looks a tool up when it needs one")
    if found.quiet:
        after.append("Hooks cost nothing now: disableAllHooks is set. That also switches off hooks that protect you")
    if free or found.scoped:
        after.append(f"Free at the start: {plural(free, 'skill')} outside the list, {plural(found.scoped, 'rule file')} with paths")
    mine = [s["line"] for s in found.skills if s["line"] and s["kind"] != "agent"]
    if mine:
        real = logs.now.get("lines")
        text = f". The newest session here got {sum(len(x) + 1 for x in real):,}" if real else ""
        after.append(f"List of skills: {sum(len(x) + 3 for x in mine):,} characters. Room for it: 1% of the window, {ROOM}, built-in skills included{text}. "
                     "Above it the least used lose their description")
    newest = f". Your newest log is of {clip(logs.version, 20)}" if logs.version else ""
    after.append(f"Limits as of {CHECKED}, Claude Code {VERSION}. They change with new versions{newest}")
    return [f"{w:6,} {c:6,}  {label}" for w, c, label in rows], after


USES = re.compile(r"\$\{CLAUDE_(SKILL|PLUGIN)_(?:DIR|ROOT)\}/([\w./-]{3,150}\.[A-Za-z]\w{0,4})\b|(?:\]\(|\b(?:python3?|py|node|bash|sh|ruby|perl)\s+[\"']?)(?:\./)?"
                  r"((?:scripts|references|assets|templates)/[\w./-]{1,150}\.[A-Za-z]\w{0,4})\b")


def part_broken(found, logs):
    for s in found.servers:
        fault, got = missing(s["command"], s["args"], s["root"]) if s["command"] else "", logs.servers.get(norm(s["name"]), {}).get("fault")
        if fault or got:
            found.fault(3, f"server {s['name']} in {tell(s['path'])}: " + ". ".join(filter(None, (fault, got and got + " in the newest session with it"))))
    real = set(logs.now.get("lines", []))
    bare = [s["name"] for s in found.skills if ": " in s["line"] and real & {"- " + s["folder"], f"- {s['folder']} ({s['name']})"}]
    if bare:
        found.fault(2, f"{plural(len(bare), 'skill')} had lost the description in the newest session here, because the list was too long: {some(bare, 8)}")
    for s in found.skills:
        base, plugin, lost = s["path"].parent, found.plugins.get(s["owner"]), []
        for m in USES.finditer(s["body"][:400_000]):
            name, places = m.group(2) or m.group(3), [plugin] if m.group(1) == "PLUGIN" else [base] if m.group(1) else [base, plugin, PROJECT]
            if name not in lost and any(places) and not any(p and os.path.exists(p / name) for p in places) and (m.group(1) or s["kind"] == "skill"):
                lost.append(name)
        if lost:
            found.fault(6, f"{s['kind']} {s['name']} uses {some(lost, 3)}, which is not in {tell(base)}. Read whether that is only an example")
    return tidy(found.broken)


# ---------- clashes ----------

COMMON = set("""the and for with from this that when user users asks ask wants want need needs use used using uses skill skills into your you are not any all one also
    only new etc like such than then them they its has have can will may about after before does work works working task tasks help helps make makes made
    create creates claude code file files other more most each every""".split())


def stems(text, skip=COMMON):
    return {re.sub(r"(?:ing|ed|es|s|e)$", "", w)[:7] for w in re.findall(r"[^\W\d_]{3,}", text.lower()) if w not in skip}


def clusters(items, alike):
    """Groups of items that are linked by the test `alike`."""
    groups = []
    for x in items:
        near = [g for g in groups if any(alike(x, y) for y in g)]
        groups = [g for g in groups if g not in near] + [[y for g in near for y in g] + [x]]
    return [g for g in groups if len(g) > 1]


def part_clashes(found, logs):
    out, groups, copies = [], collections.defaultdict(list), collections.defaultdict(list)
    for s in found.skills:
        groups[(s["kind"] == "agent", last_part(s["name"]))].append(s)
    for (agent, name), same in sorted(groups.items()):
        own, others = [s for s in same if not s["plugin"]], [s for s in same if s["plugin"]]
        for s in own[1:]:
            out.append((1, f"{s['kind']} {name} is there twice. " + (f"Only one of {tell(own[0]['path'])} and {tell(s['path'])} loads" if agent else
                                                                      f"{tell(own[0]['path'])} is used, {tell(s['path'])} never loads")))
        for s in others if own and not agent else []:
            out.append((1, f"{s['kind']} {name} is there twice, and both are in the list. /{name} runs {tell(own[0]['path'])}, "
                           f"the one of {s['owner']} only runs as /{s['name']}"))
        for i, s in enumerate(others):
            for twin in others[i + 1:]:
                if s["about"] == twin["about"] and s["owner"] != twin["owner"]:
                    copies[(s["owner"], twin["owner"])].append(name)
    for (a, b), names in copies.items():
        out.append((1, f"plugins {a} and {b} both bring {plural(len(names), 'skill')} with the same text, so they cost twice: {some(names, 6)}"))
    listed = [(s, stems(last_part(s["name"]) + " " + s["about"])) for s in found.skills if s["line"] and s["about"] and s["kind"] != "agent"]
    often = collections.Counter(w for _, words in listed for w in words)
    listed = [(s, {w for w in words if often[w] <= max(4, len(listed) * 0.08)}) for s, words in listed]

    def alike(a, b):
        both, sizes = len(a[1] & b[1]), sorted((len(a[1]), len(b[1])))
        return both >= 4 and both >= 0.6 * sizes[0] and both >= 0.4 * sizes[1] and last_part(a[0]["name"]) != last_part(b[0]["name"])
    for group in clusters(listed, alike):
        texts = " / ".join(f'"{clip(s["about"], 70)}"' for s, _ in group[:2])
        out.append((3, f"{some(sorted(s['name'] for s, _ in group), 6)} describe nearly the same job: {texts}"))
    # beast's own hooks ask or send back and change no file, so they undo nothing
    active = [h for h in found.hooks if not h["async"] and h["owner"] != "beast" and (h["event"] == "Stop" or h["tools"] and h["event"] in TOOL_EVENTS)]
    for event, every in sorted({(h["event"], h["matcher"] in ("", "*")) for h in active}):      # hooks for every tool are mostly watchers, so they are kept apart
        for group in clusters([h for h in active if (h["event"], h["matcher"] in ("", "*")) == (event, every)], lambda a, b: event == "Stop" or a["tools"] & b["tools"]):
            if len({(h["owner"], h["path"]) for h in group}) > 1:
                shared = sorted({t for i, a in enumerate(group) for b in group[i + 1:] for t in a["tools"] & b["tools"]})
                tools = "" if event == "Stop" else " for every tool" if every else " for " + some(shared, 3)
                names = [f"{hook_name(h)} of {h['owner'] or tell(h['path'])}" for h in group]
                out.append((2, f"{len(group)} hooks run at the same moment on {event}{tools}, in no fixed order: {some(names, 6)}. Read whether one undoes the other"))
    first = {}
    for s in found.servers:
        one = first.setdefault(s["name"], s)
        if one is not s:
            out.append((2, f"server {s['name']} is set in {tell(one['path'])} ({one['scope']}) and in {tell(s['path'])} ({s['scope']}). The first one is used"))
    plain = lambda s: [x.replace("${CLAUDE_PLUGIN_ROOT}", str(s["root"])).replace("@latest", "") for x in s["args"] if x not in ("-y", "--yes")]
    job = lambda s: (os.path.basename(slash(s["command"])), plain(s), s["url"].rstrip("/"))
    for group in clusters(list(first.values()), lambda a, b: job(a) == job(b)):
        out.append((2, f"{len(group)} servers are the same one, each started for itself: " + some([f"{s['name']} ({tell(s['path'])})" for s in group], 5)))
    out += [(2, f"{tell(b['rule']['path'])}:{b['line']} holds a block of {b['name']} ({plural(b['words'], 'word')}), and {b['gone']}") for b in found.blocks if b["gone"]]
    out += [(1, f"opposite rules on {topic}? {a[0]}:{a[1]} \"{clip(a[2], 90)}\" and {b[0]}:{b[1]} \"{clip(b[2], 90)}\"") for a, b, topic in opposites(found.rules)]
    return tidy(out)


def find_blocks(found):
    """Blocks between two marks in a rule file, and whether the program that wrote them is still here."""
    here = {squash(n) for n in [*found.plugins, *(last_part(s["name"]) for s in found.skills + found.servers)]}
    off, out = {squash(n) for n in found.off}, []
    for r in found.rules:
        opened, often = {}, collections.Counter(x.strip() for x in r["raw"])
        for n, line in enumerate(r["raw"], 1):
            m = re.match(r"\s*(?:<!--\s*([^<>]{3,100}?)\s*-->|<(/?[a-z][a-z0-9]{1,30}(?:-[a-z0-9]{1,30}){1,6})>)\s*$", line[:300])
            words = re.findall(r"[A-Za-z0-9]+", m.group(1) or m.group(2)) if m else []
            name = [w for w in words if w.lower() not in ("start", "begin", "end", "stop")]
            if not name:
                continue
            opens, key = {"start", "begin"} & {w.lower() for w in words}, squash("".join(name))
            closing = len(words) > len(name) and not opens or (m.group(1) or m.group(2)).startswith("/")
            if key in opened and (closing or len(words) == len(name)):
                at, title = opened.pop(key)
                known = lambda names: any(len(k) > 3 and k in key for k in names)
                gone = "" if known(here) else f"{title} is switched off" if known(off) else "" if shutil.which("-".join(name)) or shutil.which(name[0]) else \
                    "no plugin, skill or program of that name is here"
                out.append({"rule": r, "line": at, "name": title, "gone": gone, "words": len(" ".join(r["raw"][at:n - 1]).split())})
            elif not closing and (m.group(2) or len(words) > len(name) or often[line.strip()] == 2):
                opened[key] = (n, "-".join(name))
    return out


# ---------- rules that look opposite ----------

SAME = {"remove": "delete", "rewrite": "refactor", "confirm": "ask", "summarise": "summarize", **dict.fromkeys(("use", "write", "include", "create", "open"), "add")}
VERBS = """commit push merge deploy publish release install delete remove refactor rewrite rename format test mock comment document ask confirm summarize
    summarise explain add use write create open run include""".split()
ANY = "(?:" + "|".join(f"{v.rstrip('e')}(?:e|es|s|ed|ing|{v[-1]}ing)?" for v in VERBS) + ")"
NOT = r"(?:never|do not|don['’]?t|must not|mustn['’]t|should not|shouldn['’]t|avoid|stop)"
BAN = re.compile(r"\b" + NOT + r"\s+(?:\w{1,20}ly\s+|ever\s+|just\s+)?(" + ANY + r")\b(.*)", re.I)
# "Commit messages are in English" is about a thing and gives no order to commit
WANT = re.compile(r"(?:always |please |you (?:must|should|can|may) |make sure to |be sure to |automatically |immediately )*(" + "|".join(VERBS) + r")\b"
                  r"(?!\s+(?:messages?|titles?|texts?|names?|history|hash|notes?|styles?|files?|cases?|suites?|results?|data|branch(?:es)?)\b)(.*)", re.I)
ALONE = re.compile(r"\b(?:on your own|by yourself|yourself|automatically|at all|ever|anything|without (?:asking|permission|approval|being asked|my \w+)|"
                   r"unless (?:i|the user|asked|told))\b.*", re.I)
LIMIT = re.compile(r"\b(?:without|before|until|unless|if|when|while|except|only|not|than)\b|^\s*(?:it|them|this|that|these|those)\b", re.I)
ASKED = re.compile(r"\b(?:if|when|once|unless|after|until) (?:i|the user|asked|told|approved|you are asked)\b|\bapprov\w*|\bpermission\b|\bmy (?:yes|ok|okay)\b|"
                   r"\bask (?:me|first|before)\b", re.I)
LITTLE = set("the and for with from this that your you are its all any every each".split())
TONGUES = "English|German|French|Spanish|Italian|Portuguese|Dutch|Polish|Japanese|Chinese|Korean|Hindi|Tamil|Arabic|Turkish|Russian|Swedish|Danish|Czech|Greek"
CHOICES = [      # topic, what the sentence has to be about, and values that exclude each other
    ("the language of answers", r"\b(?:answer|repl|respon|talk|speak|chat)", [r"\b(?:in|use|speak) (?:only )?(" + TONGUES + r")\b",
                                                                                 r"\blanguage (?:that )?(?:i|the user) |\b(?:my|same|user['’]?s) language\b"]),
    ("the length of answers", r"\b(?:answer|repl|respon|explain|explanation|be\b)", [r"\b(?:short|brief|concise|terse)\b",
                                                                                      r"\b(?:detailed|thorough|verbose|in depth|in detail|step by step|long)\b"]),
    ("indentation", r"\b(?:indent|use|prefer)", [r"\btabs\b", r"\b(?:\d|two|four|with|use|prefer) spaces\b"]),
    ("the package manager", r"\b(?:use|run|prefer|manager|install)", [r"\bnpm\b", r"\byarn\b", r"\bpnpm\b", r"\bbun\b"]),
]


def sentences(rules):
    """Yield (file, line, sentence, forbidden) for the loaded rule files. Code is left out, wrapped lines are joined."""
    for r in rules:
        fence, mood, items = False, False, [None]      # an item is [line number, text, forbidden]
        for n, line in enumerate(r["lines"], 1):
            text = re.sub(r"\*{1,3}|__|`", "", (line or "")[:2000]).strip()
            item = re.match(r"\s*(?:[-+•*]|\d+[.)])\s+(?:\[.\]\s+)?", (line or "")[:2000])
            mark, head = re.match(r"\s*(```|~~~)", line or ""), text.startswith("#") or not item and text.endswith(":")
            fence ^= bool(mark)
            if fence or mark or head or not text:
                if head and not fence:
                    mood = bool(re.search(r"\b(?:never|do not|don['’]?t|avoid|not|bad|wrong)\b", text, re.I))      # a list of things not to do follows
                items.append(None)
            elif item or not items[-1]:
                mood = mood and bool(item)
                items.append([n, re.sub(r"^(?:[-+•]|\d+[.)])?\s*(?:\[.\]\s+)?", "", text), mood])
            else:
                items[-1][1] += "\n" + text
        for n, text, forbidden in filter(None, items):
            at = 0
            for sentence in re.split(r"(?<=[.!?;])\s+", text):
                at = max(text.find(sentence, at), 0)
                yield tell(r["path"]), n + text.count("\n", 0, at), " ".join(sentence.split()), forbidden


def opposites(rules):
    """Pairs of sentences that ask for two different things. A word test: it finds plain cases, and a reader has to judge them."""
    said, picked, out = collections.defaultdict(lambda: ([], [])), collections.defaultdict(list), []
    for file, n, sentence, forbidden in sentences(rules):
        place = (file, n, sentence)
        for topic, about, values in CHOICES if not forbidden and not re.search(r"\b(?:no|when|if|unless|except)\b|" + NOT, sentence, re.I) else []:
            hits = [(i, "".join(filter(None, m.groups())).lower()) for i, m in enumerate(re.search(v, sentence, re.I) for v in values) if m]
            if len(hits) == 1 and re.search(about, sentence, re.I):
                picked[topic].append((hits[0], place))
        for part in re.split(r",\s+(?:and |then |but |so )?|\s+(?:and|then|but)\s+(?=" + NOT + "|" + ANY + r"\b)", sentence, flags=re.I)[:8]:
            ban, want, none = BAN.search(part), WANT.match(part), re.match(r"no (\w{4,})\W*$", part, re.I)
            if none:
                said["add"][1].append((stems(none.group(1), LITTLE), place))
            elif ban or want:
                verb = max((v for v in VERBS if (ban or want).group(1).lower().startswith(v.rstrip("e"))), key=len)
                rest, verb = ALONE.sub("", (ban or want).group(2)), SAME.get(verb, verb)
                bound = LIMIT.search(rest) or forbidden if ban else re.search(r"\b(?:only|not|unless)\b", rest, re.I) or verb != "ask" and ASKED.search(sentence)
                things = stems(rest, LITTLE)
                if not bound and (things or not re.search(r"\w", rest)):
                    said[verb][bool(ban or forbidden)].append((things, place))
    for verb, (wanted, banned) in said.items():
        for things, place in banned:
            for others, other in wanted:
                if things <= others and place != other:
                    out.append((other, place, ", ".join(sorted(things)) if things else f'"{verb}"'))
    out += [(a, b, topic) for topic, group in picked.items() for i, (x, a) in enumerate(group) for y, b in group[i + 1:] if x != y]
    return list({frozenset((a[:2], b[:2])): (a, b, topic) for a, b, topic in out}.values())


# ---------- time, risk, use ----------

def part_slow(found, logs):
    rows, quick = [], 0
    for h in {(h["event"], h["log"]): h for h in reversed(found.hooks)}.values():
        times = [r["ms"] for r in h["runs"] if r["ms"] is not None]
        if times and (middle(times) >= 500 or max(times) >= 5000):
            wait = "nobody waits, it runs in the background" if h["async"] else "you wait " + WAITS.get(h["event"], "each time")
            rows.append((-sum(times), f"{middle(times) / 1000:.1f} s usual, {max(times) / 1000:,.1f} s slowest, {plural(len(times), 'run')}, "
                                      f"{sum(times) / 1000:,.0f} s in all: {what(h)}, {wait}"))
        elif times:
            quick += 1
    return [text for _, text in sorted(rows)] + ([f"{plural(quick, 'hook')} with entries, usually under 0.5 s"] if quick else [])


ANY_CODE = set("bash sh zsh fish python python3 py node bun deno perl ruby php npx bunx uvx eval env xargs sudo su ssh docker powershell pwsh cmd rm dd".split())
SECRET_KEY = re.compile(r"(?i)token(?!s|iz)|secret|passw|pwd|api[_-]?key(?!helper)|authorization|credential|private[_-]?key|access[_-]?key|cookie")
EMPTY = re.compile(r"(?i)^<.*>$|your|change.?me|replace|^[x*.]+$|^(?:true|false|none|null|required|optional)$")


def leaves(data, path=(), depth=0):
    """Yield (path of keys, name of the value, text) for every text in a JSON value. In a list of arguments an option names the next one."""
    before = ""
    for k, v in (data.items() if isinstance(data, dict) else enumerate(data) if isinstance(data, list) else []) if depth < 40 else []:
        if isinstance(v, str):
            yield path + (str(k),), before if isinstance(k, int) else str(k), v
            before = v if v[:1] == "-" else ""
        else:
            yield from leaves(v, path + (str(k),), depth + 1)


def spot(keys):
    """Where a value stands in a settings file. The end says the most, so a long one loses its middle."""
    text = " ".join(mask(".".join(tell(k) if re.match(r"/|\w:[\\/]", k) else k for k in keys)).split())
    return text if len(text) <= 100 else text[:44].rstrip() + "..." + text[-53:].lstrip()


def part_risks(found, logs):
    out = []
    for path, data in found.settings:
        rights, name = table(data.get("permissions")), tell(path)
        if rights.get("defaultMode") == "bypassPermissions":
            out.append((0, f"{name}: permissions.defaultMode is bypassPermissions. Nothing asks before a command runs, a file is deleted or data is sent"))
        wide = []
        for rule in (x[:300] for x in strings(rights.get("allow"))):
            m = re.fullmatch(r"(?:Bash|PowerShell)\((?:[\w./~-]*/)?([\w.-]{1,40})[: ]?\*\)", rule)
            if re.fullmatch(r"\*|(?:Bash|PowerShell)(?:\((?:\*|:\*)?\))?", rule) or m and m.group(1).lower() in ANY_CODE:
                wide.append(clip(rule, 40))
        if wide:
            out.append((1, f"{name}: allowed without a question, and each can run or delete anything: {some(wide, 8)}"))
    projects = {k: {"mcpServers": table(v).get("mcpServers")} for k, v in table(found.state.get("projects")).items()}
    files = found.settings + [(p, d) for p, d in found.cache.items() if p.name in (".mcp.json", "plugin.json", "hooks.json")]
    for path, data in files + [(STATE, {"mcpServers": found.state.get("mcpServers"), "env": found.state.get("env"), "projects": projects})]:
        for keys, name, value in leaves(data):
            hits = secrets(value[:100_000])
            literal = re.sub(r"\$\{?\w+(?::-)?\}?|^(?:Bearer|Basic|Token)\b", "", value).strip()      # a reference to a variable is the right way
            named = SECRET_KEY.search(name) and len(literal) >= 8 and re.search(r"[A-Za-z]", literal)
            if hits or named and not re.match(r"[~/]|\w:\\", literal) and not EMPTY.search(literal):
                shared = path.name == ".mcp.json" or path.name == "settings.json" and path.parent != CONFIG
                out.append((1, f"{tell(path)} holds a secret in {spot(keys)} ({hits[0][2] if hits else 'judged by its name'})"
                            + (". Such a file is usually shared with others" if shared else "")))
    return tidy(out)


def part_use(found, logs):
    if not logs.read:
        return ["No session log was read, so nothing can be said about use"]
    items = [(s["name"], s["kind"], {s["name"], s["folder"]}) for s in found.skills] + [(s["name"], "server", {norm(s["name"])}) for s in found.servers]
    names = {n for _, _, own in items for n in own}
    full = {n: name for name, _, own in reversed(items) for n in [*{last_part(x) for x in own if last_part(x) not in names}, *own]}
    called, typed, last = collections.Counter(), collections.Counter(), {}
    for source, target in ((logs.called, called), (logs.typed, typed)):
        for name in filter(full.get, source):
            target[full[name]] += source[name]
            last[full[name]] = max(last.get(full[name], ""), logs.last[name])
    out, never = [], []
    for name in sorted({n for n, _, _ in items if called[n] or typed[n]}, key=lambda n: (-called[n] - typed[n], n)):
        counts = [f"{plural(called[name], 'call')} by the model"] * bool(called[name]) + [f"{typed[name]:,} typed"] * bool(typed[name])
        out.append(f"{clip(name, 60)}: {', '.join(counts)}, last on {last[name][:10] or '?'}")
    for name, kind in sorted({(n, k) for n, k, _ in items if n not in last}):
        never.append(("" if kind == "skill" else kind + " ") + clip(name, 60))
    if never:
        out.append(f"No use in these logs ({len(never)}): {some(never, 14 if found.brief else 400)}. Rarely used is not useless: ask before calling it waste")
    return out


# ---------- the report ----------

def day(stamp):
    try:
        d = datetime.date.fromisoformat(stamp[:10])
        return f"{d.day} {d:%B %Y}"
    except ValueError:
        return "an unknown day"


def cmd_check(a):
    global PROJECT
    PROJECT = full(a.project or os.getcwd())
    if not isdir(PROJECT):
        sys.exit(f"This folder does not exist: {slash(PROJECT)}")
    say = lambda text: print(clean(mask(" ".join(str(text).split("\n")))))
    found = Setup()
    if not (isdir(CONFIG) or isfile(STATE) or found.skills or found.rules or found.hooks or found.servers):
        say(f"There is no Claude Code here: {tell(CONFIG)} does not exist, and {slash(PROJECT)} has no settings, rules or skills for it.")
        return 3
    logs = Logs(a.seconds)
    found.brief, found.blocks = not a.part, find_blocks(found)
    join_runs(found, logs)
    check_hooks(found, logs)
    if not a.part:
        doctor = f"The last /doctor in these logs was on {day(logs.last['doctor'])}." if "doctor" in logs.last else "These logs show no /doctor: run it first."
        period = "" if not logs.newest else f", {day(logs.oldest)} to {day(logs.newest)}" if logs.oldest[:10] != logs.newest[:10] else f", all of {day(logs.newest)}"
        say(f"SETUP CHECK of {day(str(datetime.date.today()))}. Only files and session logs were read. No hook, server or plugin was started, nothing was changed.")
        say("/doctor is better for the installation, its version, unused skills and repairs, /context for the real window, "
            f"/skill-doctor for the use of each skill. {doctor}")
        say("This report adds what they leave out: text from hooks, waiting time at Stop, leftovers of plugins, clashes, broken hooks, risky settings.")
        say(f"Setup {tell(CONFIG)}, project {slash(PROJECT)}. Logs read: {logs.read:,} of {logs.count:,}, newest first{period}."
            + (f" STOPPED after {a.seconds:g} s, so times and use are incomplete: --seconds {max(60, int(a.seconds * 4))} reads more." if logs.read < logs.count else "")
            + (f" {plural(logs.bad, 'line')} in them could not be read." if logs.bad else ""))
    rows, after = part_cost(found, logs)
    parts = {"cost": rows, "broken": part_broken(found, logs), "clashes": part_clashes(found, logs), "slow": part_slow(found, logs),
             "risks": part_risks(found, logs), "use": part_use(found, logs)}
    room = {"cost": 11, "broken": 8, "clashes": 7, "slow": 3, "risks": 3, "use": 4}
    spare = sum(max(room[k] - max(len(v), 1), 0) for k, v in parts.items())
    for k in ("broken", "clashes", "cost", "risks", "slow", "use"):      # room that one part does not need goes to the next
        more = min(spare, max(len(parts[k]) - room[k], 0))
        room[k], spare = room[k] + more, spare - more
    for k in [a.part] if a.part else PARTS:
        lines, limit = parts[k], 400 if a.part else room[k]
        count = f" ({len(lines)})" if lines and k in ("broken", "clashes", "risks") else "\n words  chars" if k == "cost" else ""
        print(("" if a.part else "\n") + PARTS[k] + count)
        shown = lines if len(lines) <= limit else lines[:limit - 1]
        for line in shown or ["nothing found"]:
            say(line if k == "cost" else "- " + line)
        if len(lines) > len(shown):
            print(f"... {len(lines) - len(shown)} more" + ("" if a.part else f": --part {k}"))
        for line in after if k == "cost" else []:
            say(line)
    if not a.part:
        print("\nNOT CHECKED: hooks in the heads of skills and agents, what a hook or a server does inside, settings of a company, other projects.")
    return 1 if any(parts[k] for k in ("broken", "clashes", "risks")) else 0


def main():
    setup()
    warnings.simplefilter("ignore")      # odd patterns in the user's matchers
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="what", required=True).add_parser("check")
    s.add_argument("--project", metavar="FOLDER", help="the project to look at, by default this folder")
    s.add_argument("--part", choices=list(PARTS), help="show one part in full")
    s.add_argument("--seconds", type=float, default=20, help="time for reading session logs, by default 20")
    return cmd_check(p.parse_args())


if __name__ == "__main__":
    start(main)
