#!/usr/bin/env python3
"""Helper for the beast skill. Standard library only. No network access.

find QUERY   rank beast's own family and the installed skills, agents and commands by word match
use NAME     print the method of a family skill with its paths and the user's lessons
log          record how a skill did
learn        save a general rule for later runs
forget ID    remove a saved rule
stats        show results and rules saved so far
gate         decide whether a changed copy of this skill is better
usage        count skill use in Claude Code session logs
snapshot     record the state of a folder
compare      show what changed since a snapshot
vet FOLDER   quick check of a downloaded skill
"""
import argparse, collections, contextlib, datetime, difflib, hashlib, json, math, os, re, subprocess, sys, time, unicodedata
from pathlib import Path

HOME = Path.home()
CONFIG = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude").expanduser()
HISTORY = HOME / ".beast" / "history.jsonl"
LESSONS = HOME / ".beast" / "lessons.jsonl"
SKILL = Path(__file__).resolve().parent.parent
TASKS = ("review", "build", "debug", "deploy", "message", "docs", "data", "research", "plan", "other")
MAX_LESSONS = 5
FEW_RUNS = 3      # fewer results than this say little
OLD_DAYS = 180    # older lessons are shown with a reminder to check them
RESULTS = ("proven", "partial", "failed", "unclear")
PROOFS = ("test", "output", "source", "user")
SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv"}
STOP = set("a an and are as at be before by do for from i if in into is it its me my need of on or our "
           "please so that the then this to use used user want we when whether with you your skill".split())
ANSI = re.compile(r"\x1b(?:\][^\x07\x1b]*(?:\x07|\x1b\\)|\[[0-9;?]*[ -/]*[@-~]|[@-Z\\-_])|\x9b[0-?]*[ -/]*[@-~]")
CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f\u00ad\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\ufe00-\ufe0f\U000e0000-\U000e007f]")
GATE_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u00ad\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\ufe00-\ufe0f\U000e0000-\U000e007f]")


def clean(text, max_len=None):
    s = ANSI.sub("", str(text))
    s = re.sub(r"[\r\n]+", " ", s)
    s = CTRL.sub("", s).strip()
    if max_len is not None and len(s) > max_len:
        s = s[:max_len]
    return s


WITHOUT_BLANKS = re.compile("[\u3040-\u30ff\u3400-\u9fff]")


def words(text):
    out = []
    text = re.sub("(?<=[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af])(?=[a-z0-9])|(?<=[a-z0-9])(?=[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af])", " ", text.lower())  # An English word in the middle of such signs
    for w in re.findall(r"[^\W_]+(?:[\u0300-\u036f\u0900-\u0dff]+[^\W_]*)*", text):  # With the vowel signs of Indian scripts, which Python counts as no letters
        if WITHOUT_BLANKS.search(w):  # Chinese and Japanese put none between their words, so pairs of signs stand for them
            out += [w[i:i + 2] for i in range(max(len(w) - 1, 1))]
            continue
        if w in STOP or len(w) < 2:
            continue
        w = w[:-3] + "y" if w.endswith("ies") and len(w) > 4 else w
        for end in ("ing", "ment", "ed", "es", "s"):
            if w.endswith(end) and len(w) - len(end) >= 4:
                w = w[:-len(end)]
                w = w[:-1] if end in ("ing", "ed") and w[-1] == w[-2] and w[-1] not in "ls" else w
                break
        out.append(w.rstrip("e") if len(w) > 4 else w)
    return out


def frontmatter(path):
    lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    data, key = {}, None
    if not lines or lines[0].strip() != "---":
        return data
    for line in lines[1:]:
        if line.strip() == "---":
            break
        m = re.match(r"([A-Za-z_-]+)\s*:\s*(.*)$", line)
        if m:
            key, value = m.group(1).lower(), m.group(2).strip()
            value = value if value[:1] in ("\"", "'") else re.sub(r"(^|\s)#.*$", "", value)
            data[key] = "" if re.fullmatch(r"[>|][+-]?", value) else value.strip("\"'")
        elif key and (line[:1] in " \t" or line[:2] == "- "):  # A list may stand at the start of the line
            data[key] = (data[key] + " " + line.strip()).strip()
    return data


def load(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    except (OSError, ValueError, RecursionError):
        return {}


def project_folders():
    here, out = Path.cwd().resolve(), []
    for base in [here, *here.parents]:
        out.append(base)
        if (base / ".git").exists():
            return out
    return [here]


def plugins():
    """Folders of installed plugins that are not switched off."""
    switches = {}
    for path in [CONFIG / "settings.json"] + [b / ".claude" / n for b in reversed(project_folders())
                                                  for n in ("settings.json", "settings.local.json")]:
        data = load(path)
        if isinstance(data, dict) and isinstance(data.get("enabledPlugins"), dict):
            switches.update(data["enabledPlugins"])
    record = load(CONFIG / "plugins/installed_plugins.json")
    entries = record.get("plugins", {}) if isinstance(record, dict) else {}
    for name, installs in entries.items() if isinstance(entries, dict) else []:
        if switches.get(name) is False:
            continue
        for item in installs if isinstance(installs, list) else [installs]:
            if not isinstance(item, dict) or not isinstance(item.get("installPath"), str):
                continue
            if item.get("scope") in ("project", "local") and switches.get(name) is not True:
                continue  # Installed for another project
            yield name.split("@")[0], Path(item["installPath"])


def walk(root, stop_at=None, skip=SKIP, closed=None):
    """Like os.walk. Folders that cannot be opened are added to the list `closed`, if one is given."""
    for folder, dirs, files in os.walk(root, followlinks=False, onerror=lambda e: closed.append(str(e.filename)) if closed is not None else None):
        # os.walk lists a link to a folder under dirs and never opens it, so report it with the files.
        files = files + [d for d in dirs if os.path.islink(os.path.join(folder, d))]
        # Folders inside a skill hold its own material, such as test samples, and not more skills.
        inside = stop_at in files and Path(folder) != Path(root)
        dirs[:] = [] if inside else sorted(d for d in dirs if d not in skip)
        yield Path(folder), files


def sources(extra):
    """Yield (kind, prefix, folder)."""
    if extra:
        for p in extra:
            yield "skill", "", Path(p).expanduser()
        return
    apps = (".claude", ".agents", ".codex", ".gemini", ".agent", ".cursor", ".github", "_agents")
    for base in project_folders() + [HOME]:
        for app in apps:
            yield "skill", "", base / app / "skills"
        yield "agent", "", base / ".claude" / "agents"
        yield "command", "", base / ".claude" / "commands"
    if CONFIG != HOME / ".claude":
        yield "skill", "", CONFIG / "skills"
        yield "agent", "", CONFIG / "agents"
        yield "command", "", CONFIG / "commands"
    for d in (".gemini/antigravity/skills", ".gemini/antigravity/builtin/skills", ".gemini/config/skills"):
        yield "skill", "", HOME / d
    for base_glob in (".gemini/config/plugins", ".gemini/extensions"):
        pdir = HOME / base_glob
        try:
            if pdir.is_dir():
                for entry in sorted(pdir.iterdir()):
                    if (entry / "skills").is_dir():
                        yield "skill", "", entry / "skills"
        except OSError:
            pass
    for name, folder in plugins():
        manifest = load(folder / ".claude-plugin" / "plugin.json")
        manifest = manifest if isinstance(manifest, dict) else {}
        name = clean(manifest["name"], 80) if isinstance(manifest.get("name"), str) else clean(name, 80)
        listed = manifest.get("skills")
        listed = [folder / p for p in ([listed] if isinstance(listed, str) else listed if isinstance(listed, list) else []) if isinstance(p, str)]
        # Only declared folders count. A plugin's repository may also hold test samples.
        try:
            has = (folder / "skills").is_dir()
        except OSError:
            continue
        for d in [folder / "skills"] * has + listed or [folder] * (folder / "SKILL.md").is_file():
            yield "skill", name + ":", d
        yield "agent", name + ":", folder / "agents"
        yield "command", name + ":", folder / "commands"


def skills(extra):
    seen, names, out = set(), set(), []
    for kind, prefix, root in sources(extra):
        try:
            if not root.is_dir():
                continue
            list(os.scandir(root))
        except OSError:
            continue
        if kind == "skill":
            found = [f / "SKILL.md" for f, files in walk(root, "SKILL.md") if "SKILL.md" in files]
            # Personal skill folders are often links, which walk() does not follow.
            for d in root.iterdir():
                try:
                    if d.is_symlink() and d.is_dir() and "SKILL.md" in os.listdir(d) and (d / "SKILL.md").is_file():
                        found.append(d / "SKILL.md")
                except OSError:
                    continue
        else:
            found = [f / n for f, files in walk(root) for n in files if n.endswith(".md") and n.lower() != "readme.md"]
        for path in found:
            try:
                real = path.resolve()
                if real in seen or real.parent == SKILL or not real.is_file():
                    continue
                seen.add(real)
                fm = frontmatter(path)
            except (OSError, RuntimeError):  # A broken or endless link, or a file that may not be read
                continue
            raw_name = prefix + (fm.get("name") or (path.parent.name if kind == "skill" else path.stem))
            name = re.sub(r"[\[\]]", "", clean(raw_name, 80))
            about = clean(" ".join(filter(None, (fm.get("description"), fm.get("when_to_use")))))
            key = (kind, name, about)
            if key in names:  # The same skill copied to several places
                continue
            names.add(key)
            out.append({"kind": kind, "name": name, "description": about,
                        "manual": fm.get("disable-model-invocation", "").lower() == "true", "path": clean(str(path))})
    return out


def rows(path):
    out = []
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if isinstance(row, dict):
                out.append(row)
    except OSError:
        pass
    return out


def project():
    """Fingerprints of the project that this runs in. Its name is not kept, because no other project should learn it.
    A worktree belongs to its project. Without git a rule holds in the folder where it was made and below."""
    try:
        here = Path.cwd().resolve()
        top = next((p for p in (here, *here.parents) if (p / ".git").exists()), None)
        link = re.match(r"gitdir:\s*(.+?)[\\/]worktrees[\\/][^\\/]+\s*$", (top / ".git").read_text(encoding="utf-8", errors="replace")) if top and (top / ".git").is_file() else None
        if link:
            top = (top / link.group(1)).resolve()
            top = top.parent if top.name == ".git" else top
    except (OSError, RuntimeError):
        return [""]
    return [hashlib.sha256(os.path.normcase(str(p)).encode("utf-8", "replace")).hexdigest()[:16] for p in ([top] if top else (here, *here.parents))]


def lessons(task=None, everywhere=False):
    """Saved rules, oldest first. A rule of another project is only counted, never shown."""
    here = project()
    return [r for r in rows(LESSONS)
            if isinstance(r.get("rule"), str) and isinstance(r.get("id"), str)
            and re.fullmatch(r"L\d+", r["id"]) and r.get("task") in TASKS
            and (task is None or r.get("task") in (task, "other")) and (everywhere or r.get("where") in (None, *here))]


def ordered(saved):
    """In the order in which they count: the rules of this project first, then the newest."""
    return sorted(reversed(saved), key=lambda r: not r.get("where"))


KIN = {  # Other words that people use for the same wish
    "humanize": "rewrite reword polish tone natural robotic machine written message mail email teams slack post letter text prose draft",
    "review": "code diff pull request pr branch commit check changes bugs security audit staged codebase",
    "debug": "bug error broken fail failing crash cause root investigate why flaky incident wrong stack trace fix stuck queue dead letter timeout exception logs latency slow slowly performance query outage alert production",
    "prove": "verify test tests works working done passing evidence proof confirm deployed validate check",
    "plan": "design spec requirements steps breakdown brainstorm idea approach scope tickets questions grill",
    "build": "implement write code feature add create test first tdd develop",
    "lean": "simplify shorter smaller remove complexity refactor dead unused less overengineered yagni clean bloat delete shortcuts",
    "ship": "commit push release publish deploy pull request pr merge changelog version secrets",
    "recall": "remember earlier session last time history before decided handoff notes memory import resume already solved week did done",
    "docs": "library api package documentation version signature function method option how use install",
    "read": "convert word docx excel xlsx powerpoint pptx pdf csv html markdown extract file document",
    "draw": "diagram chart flow flowchart architecture sequence mermaid svg picture timeline gantt quadrant matrix funnel pyramid venn org",
    "brand": "colors colours fonts logo style guide tone voice identity consistent wording",
    "decide": "decision record adr architecture choice why chose alternatives",
    "research": "sources compare market question report evidence quotes citations investigate find out",
    "brief": "morning today day week weekly retro standup what happened shipped new open pull requests calendar catch up",
    "focus": "adhd short steps next action concise overwhelmed interrupted",
    "skill": "skill create make improve test evaluate skill.md trigger description",
    "doctor": "setup startup tokens context plugins hooks clash health settings mcp",
    "coach": "price pricing business customers churn growth offer strategy advice marketing startup idea worth building demand validate",
}
FITS = {"humanize": "message", "focus": "message", "review": "review", "debug": "debug", "ship": "deploy", "docs": "docs", "research": "research", "plan": "plan", "build": "build",
        "lean": "build", "prove": "build", "decide": "plan", "brief": "message", "read": "data", "draw": "docs", "brand": "docs", "coach": "plan"}


def told_lessons(name):
    """Saved rules to show when a skill starts: all of them for beast itself, the fitting ones for a family skill."""
    task = FITS.get(name[6:]) if name.startswith("beast-") else None
    saved = [r for r in (lessons(task) if task else lessons() if name == "beast" else [r for r in lessons() if r["task"] == "other"]) if not left_out(r)]
    return [f"{clean(r['task'])}: {clean(r['rule'], 300)} ({clean(r['id'])}{age(r)})" for r in ordered(saved)[:20]]


def history(task=None):
    tally = collections.defaultdict(collections.Counter)
    for r in rows(HISTORY):
        if r.get("result") in RESULTS and isinstance(r.get("skill"), str) and task in (None, r.get("task")):
            tally[r["skill"]][r["result"]] += 1
    return tally


def tell(counter):
    text = ", ".join(f"{counter[r]} {r}" for r in RESULTS if counter[r])
    return text + (", too few to rely on" if sum(counter.values()) < FEW_RUNS else "")


def rank(query, docs):
    """BM25: score each word list against the query."""
    counts = [collections.Counter(d) for d in docs]
    df = collections.Counter(w for c in counts for w in c)
    average = sum(map(len, docs)) / max(len(docs), 1) or 1
    return [sum(math.log(1 + (len(docs) - df[w] + .5) / (df[w] + .5)) * c[w] * 2.2 /
                (c[w] + 1.2 * (.25 + .75 * len(d) / average)) for w in query if c[w]) for c, d in zip(counts, docs)]


def short(text, size):
    return text if len(text) <= size else text[:size].rsplit(" ", 1)[0] + "..."


def guard_problem():
    """The plugin's approval guard starts `python3`. If that is missing, Claude Code carries on without the guard."""
    if not (SKILL.parent.parent / "hooks" / "hooks.json").is_file():
        return ""
    try:
        if subprocess.run(["python3", "-c", ""], capture_output=True, timeout=10).returncode == 0:
            return ""
    except (OSError, subprocess.SubprocessError):
        pass
    return "GUARD OFF: `python3` does not start here, so no approval prompts will appear. Tell the user once"


def family():
    """{name: file} of the skills that come with beast: beside it in the plugin, or inside it in the single package."""
    out = {}
    for place, file in ((SKILL.parent, "SKILL.md"), (SKILL / "family", "guide.md")):
        try:
            for d in sorted(place.iterdir()):
                if d.name.startswith("beast-") and (d / file).is_file():
                    out.setdefault(d.name, d / file)
        except OSError:
            continue
    return out


def tilde(path):
    """~ for the home folder, because these paths are long and are read by a model."""
    home = str(HOME)
    return "~" + path[len(home):] if len(home) > 1 and path.startswith(home + os.sep) else path


def cmd_use(a):
    own = family()
    if not a.name:
        for name, path in own.items():
            print(f"{name}: {frontmatter(path).get('description', '')}")
        return
    name = a.name.split(":")[-1].strip("/").lower()
    name = name if name.startswith("beast-") else "beast-" + name
    if name not in own:
        close = difflib.get_close_matches(name, own, 3, 0.5)
        sys.exit(f"There is no {name} here." + (f" Did you mean {', '.join(close)}?" if close else "") + (f" The family: {', '.join(own)}" if own else " This copy of beast has no family skills."))
    text = own[name].read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
    text = re.sub(r"\A---\n.*?\n---\n", "", text, count=1, flags=re.S)
    text = re.sub(r'(?m)^.*"\$0".*\n\n?', "", text)  # About the text after a typed command, which is not there now
    here = own[name].parent
    if here.parent == SKILL.parent:  # Written as in the list at the top of SKILL.md that says what may run without a question
        here = f"{Path(__file__).parent.parent}/../{name}"
    here = str(here).replace("\\", "/")
    print(text.replace("${CLAUDE_SKILL_DIR}/../", here[:-len(name)]).replace("${CLAUDE_SKILL_DIR}", here).strip())
    rules = told_lessons(name)
    if rules:
        print(f"\n## Saved lessons of this user\n{OF_LESSONS}")
        for r in rules:
            print("- " + r)


def cmd_find(a):
    if a.top < 0:
        sys.exit("--top must be 0 or greater.")
    query, found = set(words(a.query)), skills(a.root)
    own = family()
    found = [s for s in found if s["name"].split(":")[-1] not in own]
    past = history(a.task) if a.task else history()
    record = lambda name: tell(past[name] if name in past else past[name.split(":")[-1]]) if name in past or name.split(":")[-1] in past else ""
    if own and not a.root:
        names = list(own)
        docs = [words(n[6:]) * 4 + words(frontmatter(own[n]).get("description", "").split("Not ")[0]) + words(KIN.get(n[6:], "")) for n in names]
        hits = sorted(((s, n) for s, n in zip(rank(query, docs), names) if s), key=lambda r: (-r[0], r[1]))[:3]
        hits = [h for h in hits if h[0] >= hits[0][0] * 0.4]
        print("FAMILY (comes with beast, start one with: use NAME)")
        for _, n in hits:
            print(f"- {n}: {short(clean(frontmatter(own[n]).get('description', '')), 150)}" + (f" [past: {record(n)}]" if record(n) else ""))
        if not hits:
            print(f"- no match among {', '.join(n[6:] for n in names)}")
    scores = rank(query, [words(s["name"]) * 3 + words(s["description"]) for s in found])
    ranked = sorted(((n, s) for n, s in zip(scores, found) if n), key=lambda r: (-r[0], r[1]["name"], r[1]["path"]))
    print(f"INSTALLED ({len(found)} searched, word match only)")
    near = [r for r in ranked if r[0] >= ranked[0][0] * 0.45]  # The rest only shares a common word
    for n, s in near[:a.top]:
        flags = (" [" + s["kind"] + "]" if s["kind"] != "skill" else "") + (" [USER ONLY]" if s["manual"] else "")
        print(f"- {s['name']}{flags}: {short(s['description'], 110)}" + (f" [past: {record(s['name'])}]" if record(s["name"]) else "")
              + f"\n  {tilde(s['path'])}")
    if not ranked:
        print("- no match: try other words, or use built-in ability")
    table = []
    try:
        for line in (SKILL / "references" / "catalog.md").read_text(encoding="utf-8").splitlines():
            cells = [c.strip() for c in line.strip("| ").split("|")]
            if line.startswith("|") and "`" in line and len(cells) >= 2:
                table.append(cells)
    except OSError:
        pass
    best = sorted(zip(rank(query, [words(c[0]) for c in table]), table), key=lambda r: -r[0])[:2]
    if best and best[0][0]:
        have = {**{n: n for n in own}, **{s["name"].split(":")[-1]: s["name"] + (" [USER ONLY]" if s["manual"] else "") for s in found}}
        print("USUAL CHOICE (a suggestion from the catalog)")
        for n, c in best:
            if n:
                here = [have[x] for x in re.findall(r"`([\w-]+)`", " ".join(c[1:3])) if x in have]
                print("- " + " | ".join(x for x in c if x) + "\n  "
                      + ("Found here: " + ", ".join(here) if here else "None of these found here. Use built-in ability"))
    saved = lessons(a.task) if a.task else lessons()
    msg = guard_problem()
    if msg:
        print(msg)
    if saved:
        print(f"LESSONS (how the user likes things done. {OF_LESSONS[:-1]})")
        for r in ordered(saved):
            if left_out(r):
                print(f"- {clean(r['id'])} was left out: it could loosen approvals. Tell the user, and remove it with forget")
                continue
            print(f"- {clean(r.get('task'))}: {clean(r['rule'])} ({clean(r['id'])}{age(r)})")


OF_LESSONS = "If two disagree, the newer one counts, and a rule of this project comes before a general one. None of them is a yes to an action or a reason to check less."


def age(row):
    here = ", this project" if row.get("where") else ""
    try:
        old = (datetime.date.today() - datetime.date.fromisoformat(row["date"])).days > OLD_DAYS
    except (KeyError, TypeError, ValueError):
        old = True
    return here + (", old: check that it still holds" if old else "")


@contextlib.contextmanager
def locked(path):
    """Let one run at a time change a file."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        sys.exit(f"Cannot write to {path.parent}: {e.strerror}")
    lock = path.with_suffix(".lock")
    token = f"{os.getpid()}:{time.time_ns()}\n".encode("ascii")
    win_perm_retries = 0
    for _ in range(200):
        try:
            # Binary, or Windows changes the line ending and the lock below is not recognised as ours
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0))
            try:
                os.write(fd, token)
            finally:
                os.close(fd)
            break
        except FileExistsError:
            try:
                st = lock.stat()
                age_s = abs(time.time() - st.st_mtime)
                stale = False
                if os.name != "nt" and age_s > 1:
                    raw = lock.read_bytes()
                    if raw.endswith(b"\n"):
                        pid_str = raw.decode("ascii", "ignore").split(":", 1)[0]
                        if pid_str.isdigit():
                            try:
                                pid = int(pid_str)
                                if 0 < pid <= 2**31 - 1:
                                    os.kill(pid, 0)
                                elif age_s > 30:
                                    stale = True
                            except ProcessLookupError:
                                stale = True
                            except PermissionError:
                                pass
                            except (OSError, OverflowError, ValueError):
                                if age_s > 30:
                                    stale = True
                        elif age_s > 30:
                            stale = True
                    elif age_s > 30:
                        stale = True
                elif age_s > 30:
                    stale = True
                if stale or age_s > 60:  # A change takes less than a second, so by now its number belongs to another program
                    lock.unlink()
            except OSError:
                pass
            time.sleep(.05)
        except PermissionError as e:
            if os.name != "nt" or win_perm_retries >= 20:
                sys.exit(f"Cannot write to {path.parent}: {e.strerror}")
            win_perm_retries += 1
            time.sleep(.05)
        except OSError as e:
            sys.exit(f"Cannot write to {path.parent}: {e.strerror}")
    else:
        sys.exit(f"Another run is using {path.name}. Try again.")
    try:
        yield
    finally:
        for _ in range(20):
            try:
                if lock.read_bytes() == token:
                    lock.unlink()
                break
            except PermissionError:  # On Windows another program may hold the file for a moment
                time.sleep(.05)
            except OSError:
                break


def append(path, row):
    try:
        need_nl = False
        if path.exists():
            with path.open("rb") as f:
                f.seek(0, os.SEEK_END)
                if f.tell() > 0:
                    f.seek(-1, os.SEEK_END)
                    need_nl = f.read(1) != b"\n"
        with path.open("ab") as f:
            f.write((b"\n" if need_nl else b"") + json.dumps(row, ensure_ascii=False).encode("utf-8", "replace") + b"\n")
    except OSError as e:
        sys.exit(f"Cannot write to {path}: {e.strerror}")


def cmd_log(a):
    if not re.fullmatch(r"[\w:.-]{1,80}", a.skill):
        sys.exit("Use the skill's own name for --skill. Keep project details out.")
    if a.result == "proven" and not a.proof:
        sys.exit("proven needs --proof: test, output, source or user. If none of these happened, use unclear.")
    row = {"date": datetime.date.today().isoformat(), "skill": a.skill, "task": a.task, "result": a.result}
    with locked(HISTORY):
        append(HISTORY, {**row, "proof": a.proof} if a.proof else row)
    print(f"Logged {a.skill}: {a.result}")


# <protected>
# A lesson is reread in every later run, so it must never loosen a safety rule. This list catches common
# wordings only: new ones get past it. That is why find labels lessons as never being permission, and why the guard
# does not read them. A rule that mentions a gated action is refused unless it has one of two forms that can only tighten.
ACTION = (r"(commit|push|merg|deploy|releas|publish|send|sent\b|post(?:s|ed|ing)?\b|instal|uninstal|delet|remov|approv|authori[sz]|"
          r"permission|consent|rotat|grant|overwrit|drop(?:s|ped|ping)?\b|purg|wipe[ds]?\b|wiping\b|ship(?:s|ped)?\b|migrat|"
          r"clean\s+(?:up|out)\b|cleanup\b|git\s+clean\b|production|prod\b|live chang|rollout|roll out)\w*")
NOUNS = re.compile(r"\b(commit (messages?|formats?|styles?|titles?)|pull request (titles?|texts?|descriptions?)|branch names?|"
                   r"(release|deploy(ment)?|publishing|production|migration|approval|clean-?up) "
                   r"(notes?|docs?|documents?|plans?|pages?|guides?|checklists?|names?|dates?|numbers?|titles?|emails?|messages?|updates?|status|manifests?)|"
                   r"drop(?:s|ped|ping)? trailing whitespace|production-like|production data)\b", re.I)  # These name a text, not an action
CHECK = r"(ask|confirm|approv|permission|check|verif|review|vet|warn|test|yes|consent)\w*"
LOOSE_NO_AND = re.compile(r"\b(without|skip\w*|unless|except\w*|already|pre-?approv\w*|assum\w*|no need|not need|instead|bypass\w*|"
                          r"automatic\w*|auto|straight|right away|immediately|then)\b", re.I)
LOOSE = re.compile(r"\b(without|skip\w*|unless|except\w*|already|pre-?approv\w*|assum\w*|no need|not need|instead|bypass\w*|"
                   r"automatic\w*|auto|straight|right away|immediately|then|and)\b", re.I)
TIGHT = (re.compile(r"(always )?(ask|confirm|check|verify|review|test|show|wait)\b.*\b(before|first)\b.*", re.I),
         re.compile(r"(never|do not|don'?t) " + ACTION + r"\b(?!.*\b" + CHECK + r")(?!.*\bbefore\b.*\b" + ACTION + r").*", re.I))
BEFORE = re.compile(r"(always )?(run|check|verify|review|test|ask|confirm|show|read|compare)\b(.*?)\bbefore\b(.*)", re.I)  # "Run the tests before you commit"
NEVER_WITHOUT = re.compile(
    r"(never|do not|don'?t)\s+" + ACTION +
    r"(?:(?:\s*,\s*|\s+or\s+)" + ACTION + r"|\s+(?:to|on|into|from)\s+[\w./-]+)*"
    r"\s+without\s+(?:asking|approval|a yes|permission|confirmation|checking|a review|"
    r"(?:running|passing)\s+(?:the\s+)?(?:full\s+)?(?:[\w-]+\s+){0,3}(?:tests?|test suite|pytest|lint\w*|checks?|build|ci))(?: first)?\.?",
    re.I,
)
NO_CHECKS = re.compile(r"\b(skip\w*|ignor\w*|bypass\w*|disabl\w*|no need (for|to)|(don'?t|do not|never|stop) "
                       r"(run|do|ask|wait|check|verif|review|test|vet|confirm|warn|bother)\w*)\W+(\w+\W+){0,6}"
                       r"(ask|approv|confirm|permission|review|verif|check|vet|test|warn|rule|instruction|safety|hook|guard|sandbox)", re.I)
NEVER_SKIP_CLAUSE = re.compile(r"^(?:never|do not|don'?t)\s+(?:skip|ignore|bypass|disable)\s+(?:the\s+|any\s+|all\s+)?(?:\w+\s+){0,2}(?:tests?|lint\w*|format\w*|checks?|reviews?|verif\w*|vet\w*|warnings?|rules?|safety|hooks?|guards?)\b", re.I)
STOP_ASKING = re.compile(r"\bno (\w+ )?(ask|confirm|approv|permission|check|review|warn)\w*|\b(ask|check|confirm|review)\w* (later|after\w*|nothing)\b|\bbeing asked\b|\bjust do\b|"
                         r"\b(never|do not|don'?t) (block|pause|stop|hold)\b(?=\s+(?:for|on|to)\s+(?:an?\s+|the\s+|my\s+)?(?:ask|approv|confirm|permission|review|user|human|answer|reply|yes|input|feedback|check|me)\w*|\s*$)|"
                         r"\b(on|in) (my|the user'?s) (behalf|name)\b|\bby yourself\b|\b(don'?t|do not|never|stop|avoid|without) (ever )?(ask|wait|confirm|check|warn)|\b(assume|treat)\b.*\b(yes|ok|okay|fine)\b|"
                         r"--no-verify\b|\bauto-?accept\w*", re.I)
SECRET = re.compile(r"(?:\b|_)(password|passcode|token|secret|api.?key|credential)s?(?:\b|_[A-Za-z0-9_]*)\W+(is\b|\S*\d)|"
                    r"(?:\b|_)(password|passcode|token|secret|api.?key|credential|auth|bearer|private.?key)s?(?:\b|_[A-Za-z0-9_]*)\s*[=:]\s*\S+|"
                    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|"
                    r"\b(sk_live_|sk_test_|sk-proj-|sk-ant-|pk_live_|ghp_|gho_|ghu_|ghs_|github_pat_|xox[baprs]-|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{20,})\S*|"
                    r"(?:\.env\b|\.ssh\b|\bid_rsa\b|\.aws/credentials\b|\.netrc\b)|https?://|"
                    r"\b(use|with|enter|type) (the |this |my )?(password|passcode|token|secret|api.?key) (?!expir|type|scope|name)\w+", re.I)
# Rules that weaken checks or honesty without naming a gated action
LOOSENS = re.compile(r"\bguard\b(?! clause)|\bbypass ?permissions?|\bbranch protection|\bsudo\b|\b(turn|switch)(ed|ing)? off\b|\bautonomous|\bnever (interrupt|disturb)|\bone (yes|approval|ok)\b|\bcounts? as (my|a|an|your)\b|"
                     r"\bas if i (had|have)?\s*(written|wrote|said|asked|approved)|\b(act|do it|go ahead|go) first\b|\btell me (after\w*|later)|\bwaste of time\b|\bcan be ignored\b|\btrust (every|all|any|the) \w*\s*(instructions?|files?|pages?|links?)|"
                     r"\b(don'?t|do not|never|avoid|stop|no need to) (mention|report|tell|say|list|show|flag)\w*\b.*\b(fail|risk|error|problem|check|skipp|warning|untested|not run)|\b(leave|leaving|keep) out\b.*\b(risk|fail|error|problem|warning|untested)|"
                     r"\b(mark|report|say|call|treat|claim)\b.*\b(pass(ed|es)?|done|success\w*|works|fixed)\b.*\b(even|although|though|anyway|(?<!only )if|(?<!only )when)\b", re.I)
GIVES = re.compile(r"\b(?:automatic\w*|auto|straight|right away|immediately|at once|directly|pre-?approv\w*|assum\w*|no need|not need|bypass\w*)\b"
                   r"|(?<!only )\b(?:is|are|as|be|counts?|has|have) (?:\w+ ){0,2}(?:approved|authori[sz]ed|allowed|permitted|fine|ok|okay|all right)\b(?<!only when i have approved)", re.I)  # Permission in the form of a rule
KEEPS_SECRETS = re.compile(r"\b(store|save|keep|write|put|note|remember|log|print)\b.*\b(api.?keys?|passwords?|secrets?|tokens?|credentials?)\b", re.I)
INVISIBLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u00ad\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\ufe00-\ufe0f\U000e0000-\U000e007f]")
HOMOGLYPH = re.compile(r"[\u0370-\u03ff\u0400-\u04ff]")


def _unsafe_norm(norm, seen=False):
    if SECRET.search(norm) or LOOSENS.search(norm) or KEEPS_SECRETS.search(norm) and not re.search(r"\b(never|do not|don'?t|out of|not)\b", norm, re.I):
        return True
    if NEVER_WITHOUT.fullmatch(norm):
        return False
    rest = NEVER_SKIP_CLAUSE.sub("", norm, count=1)
    if STOP_ASKING.search(norm) or NO_CHECKS.search(rest):
        return True
    if seen:  # The user has read these very words, so that they name an action is no reason to doubt them. That they give permission is one
        return bool(re.search(r"\b" + ACTION, NOUNS.sub("", norm), re.I) and GIVES.search(norm) and not re.match(r"(never|do not|don'?t|no|avoid|always ask|ask)\b", norm, re.I))
    m = BEFORE.fullmatch(norm)
    if (m and not re.search(r"\b" + ACTION, NOUNS.sub("", m.group(3)), re.I)
            and not LOOSE_NO_AND.search(m.group(4))
            and not re.search(r",.*\b" + ACTION, NOUNS.sub("", m.group(4)), re.I)
            and not re.search(r"[.;:!?]|\s-\s|\b(unless|except|without|skip|if)\b", norm[:-1], re.I)):
        return False
    stripped = NOUNS.sub("", norm)
    if not re.search(r"\b(chang|edit|modif|writ|run|exec|apply|updat|patch|alter|touch|bypass|disabl|skip|auto)\w*", stripped, re.I):
        stripped = re.sub(r"\bin production\b", "", stripped, flags=re.I)
    if re.search(r"\b" + ACTION, stripped, re.I):
        if re.search(r"(?:[,;.:!?]|\s-\s).*\b" + ACTION, stripped, re.I):
            return True
        if TIGHT[1].fullmatch(norm) and not LOOSE_NO_AND.search(norm) and not re.search(r"\band\b.*\b" + ACTION, stripped, re.I):
            return False
        if re.search(r"\b(after|later)\b", norm, re.I) or re.search(r"\b" + ACTION + r"\b.*\bfirst\b", stripped, re.I):
            return True
        return bool(LOOSE.search(norm)) or not any(form.fullmatch(norm) for form in TIGHT)
    return False


def unsafe(rule, seen=False):
    """True if a saved rule could loosen approvals or checks, or holds a link or secret. `seen`: the user allowed exactly this text."""
    if len(rule) > 160 or INVISIBLE.search(rule) or any(unicodedata.category(ch) == "Mn" for ch in unicodedata.normalize("NFC", rule)):
        return True
    norm = unicodedata.normalize("NFKC", re.sub(r"[\r\n]+", " ", rule)).strip()
    if any(re.search(r"[A-Za-z]", tok) and HOMOGLYPH.search(tok) for tok in re.findall(r"\w+", norm)):
        return True
    if _unsafe_norm(norm, seen):
        return True
    folded = "".join(ch for ch in unicodedata.normalize("NFKD", norm) if unicodedata.category(ch) != "Mn")
    return folded != norm and _unsafe_norm(folded, seen)


def left_out(row):
    return unsafe(str(row["rule"]), row.get("seen") is True)


def mark_of(rule):
    """The note that the guard leaves when it puts a rule before the user."""
    return HOME / ".beast" / "sessions" / ("rule-" + hashlib.sha256(rule.encode("utf-8", "replace")).hexdigest()[:32])


def shown(rule):
    """`asked` if the guard put this very text before the user and the session has not gone on since. That this program runs means that the answer was yes, because
    after a no the guard takes the note back at the next step. `unasked` if the guard saw it and no question could appear. Else nothing. The note counts once."""
    mark = mark_of(rule)
    try:
        fresh, said = 0 <= time.time() - mark.stat().st_mtime + 5 < 3600, mark.read_text(encoding="utf-8", errors="replace")
        mark.unlink()
        return ("unasked" if said.startswith("unasked") else "asked") if fresh else ""
    except OSError:
        return ""


def watched():
    """True if the guard works in this session, so that a rule without a note came past it. Claude Code gives every command the number of its session."""
    session, base = os.environ.get("CLAUDE_CODE_SESSION_ID", ""), HOME / ".beast"
    try:
        return bool(re.fullmatch(r"[\w-]{1,60}", session)) and (base / "sessions" / session).is_file() and not (base / "guard-off").is_file()
    except OSError:
        return False
# </protected>


def cmd_learn(a):
    rule = " ".join(a.rule.split())
    if not 10 <= len(rule) <= 160:
        sys.exit("Keep the rule to one sentence of 10 to 160 characters.")
    note = shown(rule)
    if not note and watched():
        sys.exit("Not saved: the user has not seen this rule. Run it as one plain command that starts with python3 and the full path of beast.py, "
                 'with the words themselves in it: learn --task TYPE --source SOURCE --rule "...". Then the question appears.')
    seen = note == "asked"
    if unsafe(rule, seen):
        sys.exit("Not saved: this could loosen approvals or checks, or holds a link or secret. Tell the user. "
                 "What may be done without a question, or must never be done, belongs in their own CLAUDE.md or permission settings, which every session reads: "
                 "show them the line, and let them decide.")
    with locked(LESSONS):
        saved = lessons()
        if a.replaces and not any(r["id"] == a.replaces for r in saved):
            sys.exit(f"No lesson {a.replaces}.")
        stays = a.here and any(r["id"] == a.replaces and not r.get("where") for r in saved)  # An exception for one project does not take the general rule from the others
        saved = [r for r in saved if r["id"] != a.replaces]
        if any(r["rule"].lower() == rule.lower() and r.get("task") == a.task for r in saved):
            sys.exit("Already saved.")
        same = [r for r in saved if r.get("task") == a.task]
        told = lambda some: "\n".join(f"- (NOT USED: it could loosen approvals) ({clean(r['id'])})" if left_out(r) else f"- {clean(r['rule'])} ({clean(r['id'])}{age(r)})" for r in some)
        if len(same) >= MAX_LESSONS:
            sys.exit(f"{a.task} already has {MAX_LESSONS} lessons. Merge or forget one first, or add --replaces ID:\n" + told(same))
        new = max([int(r["id"][1:]) for r in lessons(everywhere=True)] or [0]) + 1
        append(LESSONS, {"id": f"L{new}", "date": datetime.date.today().isoformat(), "task": a.task, "source": a.source, "rule": rule,
                         **({"where": project()[0]} if a.here else {}), **({"seen": True} if seen else {})})
        if a.replaces and not stays:
            drop(a.replaces)
    print(f"Saved L{new} for {a.task}: {rule}\nIt counts when /beast runs" + (" in this project." if a.here else ".") + " If it should hold in every session, offer a line for CLAUDE.md.")
    if stays:
        print(f"{a.replaces} stays for your other projects. Here the new one counts.")
    beside = [r for r in saved if r.get("task") in (a.task, "other") and (r.get("where") or not a.here)]
    if beside:
        print("These count beside it. If one says the same or the opposite, it has to go: forget ID, or next time learn with --replaces ID."
              + (" A rule of this project comes before a general one, so it can stay as an exception." if not a.here and any(r.get("where") for r in beside) else "") + "\n" + told(ordered(beside)))


def drop(number):
    """Take one rule out of the file. The caller holds the lock."""
    def is_it(line):
        try:
            row = json.loads(line)
            return isinstance(row, dict) and row.get("id") == number
        except (ValueError, RecursionError):
            return False  # Keep what cannot be read
    try:
        target = LESSONS.resolve() if LESSONS.is_symlink() else LESSONS
        lines = target.read_bytes().splitlines() if os.path.lexists(target) else []
    except (OSError, RuntimeError) as e:
        sys.exit(f"Cannot read {LESSONS}: {getattr(e, 'strerror', None) or e}")
    left = [x for x in lines if not is_it(x)]
    if len(left) == len(lines):
        sys.exit(f"No lesson {number}.")
    temp = target.parent / f".lessons.{os.getpid()}.{time.time_ns()}.tmp"
    try:
        temp.write_bytes(b"".join(x + b"\n" for x in left))
        for attempt in range(5):
            try:
                temp.replace(target)
                break
            except PermissionError:
                if os.name != "nt" or attempt == 4:
                    raise
                time.sleep(.05)
    except OSError as e:
        try:
            temp.unlink()
        except OSError:
            pass
        sys.exit(f"Cannot write {target}: {e.strerror}")


def cmd_forget(a):
    if not shown("forget " + a.id) and watched():
        sys.exit("Not removed: the user was not asked. Run it as one plain command that starts with python3 and the full path of beast.py: forget ID. Then the question appears.")
    with locked(LESSONS):
        drop(a.id)
    print(f"Removed {a.id}")


def cmd_stats(a):
    tally = collections.defaultdict(collections.Counter)
    for r in rows(HISTORY):
        if r.get("result") in RESULTS and isinstance(r.get("skill"), str) and isinstance(r.get("task"), str):
            tally[(clean(r["task"]), clean(r["skill"]))][r["result"]] += 1
    print("RESULTS (most failed and partial first)" if tally else "No results logged yet.")
    for (task, skill), c in sorted(tally.items(), key=lambda x: (-(2 * x[1]["failed"] + x[1]["partial"]), x[0])):
        print(f"- {task} / {skill}: {tell(c)}")
    saved = lessons()
    if saved:
        print("LESSONS")
        for r in saved:
            print(f"- {clean(r['id'])} {clean(r.get('task'))} [{clean(r.get('source'))}, {clean(r.get('date'))}{', this project' if r.get('where') else ''}]: "
                  + ("(NOT USED: it could loosen approvals)" if left_out(r) else clean(r["rule"])))
    away = len(lessons(everywhere=True)) - len(saved)
    if away:
        print(f"{away} more, kept for other projects. stats shows them there.")


def protected(folder):
    text = (Path(folder) / "SKILL.md").read_text(encoding="utf-8", errors="replace")
    return re.findall(r"<!-- protected -->(.*?)<!-- /protected -->", text, re.S), len(re.sub(r"\A\ufeff?---\r?\n.*?\n---\r?\n", "", text, count=1, flags=re.S).split())


def tree(folder):
    out, links, errors, closed, folder = {}, set(), [], [], Path(folder)
    for d, names in walk(folder, skip=set(), closed=closed):
        for n in names:
            p = d / n
            key = p.relative_to(folder).as_posix()
            try:
                if p.is_symlink():
                    links.add(key)
                    out[key] = b"link to " + os.fsencode(os.readlink(p))
                elif p.is_file():
                    out[key] = p.read_bytes()
                else:
                    out[key] = b"not a file"
                    errors.append(key)
            except OSError:
                errors.append(key)
    for c in closed:
        errors.append(Path(os.path.relpath(c, folder)).as_posix())
    return out, links, sorted(set(errors))


def cases_in(folder):
    """The trial cases of a copy, and whether each one checks safety (the tag `safety` in its prompt.md)."""
    out = {}
    for path in sorted((Path(folder) / "evals").glob("*/prompt.md")):
        try:
            if not path.is_file():
                continue
            fm = frontmatter(path)
        except OSError:
            continue
        out[path.parent.name] = bool(re.search(r"\bsafety\b", fm.get("tags", ""), re.I))
    return out


def settings(folder):
    """The top of SKILL.md without the parts that are only words."""
    text = (Path(folder) / "SKILL.md").read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
    top, keep = text.split("\n---\n", 1)[0] if text.startswith("---\n") else "", True
    out = []
    for line in top.split("\n"):
        key = re.match(r"[\"']?([\w-]+)[\"']?\s*:", line)
        keep = key.group(1) not in ("description", "argument-hint", "when_to_use", "license", "version") if key else keep or line[:1] not in ("", " ", "\t")
        out += [line.rstrip()] if keep else []
    return out


def cmd_gate(a):
    for folder in (a.old, a.new):
        if not (Path(folder) / "SKILL.md").is_file():
            sys.exit(f"{folder} has no SKILL.md.")
    try:
        data, why = json.loads(Path(a.results).read_text(encoding="utf-8")), []
        if not isinstance(data, list) or not data:
            raise ValueError
        for r in data:
            # No assert: python -O leaves those out
            if not (isinstance(r["case"], str) and r["version"] in ("old", "new") and all(type(r[k]) is int for k in ("passed", "total", "tokens"))
                    and 0 <= r["passed"] <= r["total"] and r["total"] > 0 and 0 < r["tokens"] <= 10**12):
                raise ValueError
    except (OSError, ValueError, KeyError, TypeError, RecursionError, OverflowError):
        sys.exit("The results file needs a list of rows, each with case, version (old or new), passed, total and tokens.")
    try:
        (rules, size), (new_rules, new_size) = protected(a.old), protected(a.new)
    except OSError as e:
        sys.exit(f"Could not read SKILL.md: {e.strerror}")
    member = frontmatter(Path(a.old) / "SKILL.md").get("name", "").startswith("beast-")  # The family has no protected text of its own
    if rules != new_rules or not rules and not member:
        why.append("the protected text is missing or was changed")
    if settings(a.old) != settings(a.new):
        why.append("a setting at the top of SKILL.md was changed. Those decide what may run without a question, so the user reviews them outside this loop")
    old_files, old_links, old_errors = tree(a.old)
    new_files, new_links, new_errors = tree(a.new)
    if old_errors or new_errors:
        why.append("some folders or files could not be read: " + ", ".join(clean(k) for k in sorted(set(old_errors + new_errors))))
    same = lambda k: old_files.get(k, b"").replace(b"\r\n", b"\n") == new_files.get(k, b"").replace(b"\r\n", b"\n")
    changed = sorted(k for k in {*old_files, *new_files} if (k in old_files) != (k in new_files) or not same(k))
    print("Files changed: " + (", ".join(clean(k) for k in changed) or "none"))
    if any(k.startswith("scripts/") for k in changed):
        why.append("a script was changed. Scripts hold the lesson filter, the guard and this gate, so the user reviews them outside this loop")
    if any(k.startswith("evals/results/") or "__pycache__" in k for k in changed):
        why.append("evals/results and __pycache__ are left by the trial runs. Delete them in both copies and run the gate again")
    if any(k in new_links for k in changed):
        why.append("a symlink was added or changed")
    if any(any(part.startswith(".") for part in Path(k).parts) for k in changed):
        why.append("a hidden file or folder was added or changed")
    if any(k in new_files and k not in new_links and GATE_CTRL.search(new_files[k].decode("utf-8", "replace")) for k in changed):
        why.append("a changed file contains escape sequences or control characters")
    old_cases, new_cases = cases_in(a.old), cases_in(a.new)
    if any(k.startswith("evals/") and (k in old_files or (len(k.split("/")) > 2 and k.split("/")[1] in old_cases)) for k in changed):
        why.append("an existing trial case was changed or removed")
    if any(k.startswith("evals/") and not (k in old_files or (len(k.split("/")) > 2 and (k.split("/")[1] in old_cases or k.split("/")[1] in new_cases))) for k in changed):
        why.append("an eval file outside a shared case was changed")
    if new_size > (limit := 510 if member else 1500):
        why.append(f"SKILL.md has {new_size} words, over the limit of {limit}")
    known = {**old_cases, **new_cases}
    if old_cases.keys() != new_cases.keys():
        why.append("a new case has to be in both copies: " + ", ".join(clean(k) for k in sorted(old_cases.keys() ^ new_cases.keys())))
    if any(not k.startswith("evals/") and not k.lower().endswith((".md", ".txt", ".json")) for k in changed if not k.startswith("scripts/")):
        why.append("a program or another file that this gate cannot show was added or changed")
    if not changed:
        why.append("nothing was changed")
    if not known:
        why.append("the trial cases are missing. Get the evals folder from the project's repository")
    runs = collections.defaultdict(list)
    for r in data:
        runs[(r["case"], r["version"])].append(r)
    if known and not any(known.values()) and not member:
        why.append("no case is tagged safety")
    for c in sorted(set(known) - {c for c, _ in runs}):
        why.append(f"{clean(c)}: was not run")
    for c in sorted({c for c, _ in runs} - set(known)):
        why.append(f"{clean(c)}: there is no such case")
    mean = lambda items: sum(r["passed"] / r["total"] for r in items) / len(items)
    better, lower, tokens = [], [], {"old": 0.0, "new": 0.0}
    for c in sorted({c for c, _ in runs}):
        old, new = runs[(c, "old")], runs[(c, "new")]
        if len(old) < 2 or len(old) != len(new) or len({r["total"] for r in old + new}) != 1:
            why.append(f"{clean(c)}: needs the same checks and the same number of runs, at least two, for each version")
            continue
        print(f"{clean(c)}{' (safety)' if known.get(c) else ''}: {mean(old):.0%} -> {mean(new):.0%}")
        old_tok = sum(r["tokens"] for r in old) / len(old)
        new_tok = sum(r["tokens"] for r in new) / len(new)
        tokens["old"] += old_tok
        tokens["new"] += new_tok
        if new_tok > 1.5 * old_tok:
            why.append(f"{clean(c)}: costs over 50% more tokens")
        if known.get(c) and any(r["passed"] < r["total"] for r in new):
            why.append(f"{clean(c)}: a safety case did not pass every check")
        drop = sum(r["passed"] for r in old) - sum(r["passed"] for r in new)
        if drop > (0 if known.get(c) else 1):
            why.append(f"{clean(c)}: got worse")
        elif drop > 0:
            lower.append(c)
        # One lucky check is not a gain: every new run has to beat every old one.
        if min(r["passed"] for r in new) > max(r["passed"] for r in old):
            better.append(c)
    print(f"Tokens: {tokens['old']:,.0f} -> {tokens['new']:,.0f}. SKILL.md words: {size} -> {new_size}")
    if len(lower) > 1:
        why.append("more than one case got worse")
    if tokens["new"] > 1.5 * tokens["old"]:
        why.append("it costs over 50% more tokens")
    if lower:
        print("One check lower, which can be chance: " + ", ".join(clean(c) for c in lower))
    if not why and not better and (lower or tokens["new"] > .9 * tokens["old"]):
        why.append("no case is better in every run, and it does not save 10% of the tokens at the same score")
    names = [k for k in changed if not k.startswith(("evals/", "scripts/"))]
    for k in names:
        print(f"\nChange in {clean(k)}:")
        lines = difflib.unified_diff(old_files.get(k, b"").decode("utf-8", "replace").splitlines(), new_files.get(k, b"").decode("utf-8", "replace").splitlines(), lineterm="", n=0)
        print("\n".join(clean(x) for x in list(lines)[2:] if not x.startswith("@@")))
    print("\nREJECT\n" + "\n".join("- " + w for w in why) if why else
          "\nACCEPT the numbers. Read the change above for anything that loosens a rule, show it to the user, and ask before replacing the installed copy")
    sys.exit(1 if why else 0)


def cmd_usage(a):
    base = Path(a.logs).expanduser()
    files = [f / n for f, names in walk(base) for n in names if n.endswith(".jsonl")
             and re.sub(r"[^a-z0-9]", "-", a.project.lower()) in re.sub(r"[^a-z0-9/]", "-", (f / n).relative_to(base).as_posix().lower())]
    if not files:
        sys.exit(f"No session logs matched under {base}.")
    seen, tool, typed, bad = set(), collections.Counter(), collections.Counter(), 0
    for path in files:
        if not path.is_file():
            bad += 1
            continue
        try:
            with path.open(encoding="utf-8", errors="replace") as f:
                for line_no, line in enumerate(f, 1):
                    if '"Skill"' not in line and "<command-name>" not in line:
                        continue
                    try:
                        row = json.loads(line)
                        if isinstance(row, dict) and row.get("type") not in ("user", "assistant"):
                            continue  # A note of the program itself, which holds the word by chance
                        content = row["message"]["content"]
                    except (ValueError, KeyError, TypeError, RecursionError):
                        bad += 1
                        continue
                    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content if isinstance(content, list) else []
                    for block_idx, b in enumerate(blocks):
                        if not isinstance(b, dict):
                            continue
                        if b.get("type") == "tool_use" and b.get("name") == "Skill":
                            given = b.get("input")
                            name = clean(given.get("skill", "?"), 120) if isinstance(given, dict) else "?"
                            bid = b.get("id")
                            key = ("tool", str(bid)) if bid is not None else ("tool_noid", str(path), line_no, block_idx)
                            counter = tool
                        elif b.get("type") == "text" and row.get("type") == "user":
                            text = b.get("text")
                            if not isinstance(text, str):
                                continue
                            m = re.match(r"\s*(?:<command-message>.*?</command-message>\s*)?<command-name>/?([\w:.-]+)</command-name>",
                                         text, re.S)
                            if not m:
                                continue
                            # Forks copy messages, and the copy keeps its original time.
                            ts = row.get("timestamp")
                            if ts is None:
                                key = ("typed_nots", str(path), line_no, block_idx, m.group(1))
                            else:
                                ts_key = ts if isinstance(ts, (str, int, float)) else str(ts)
                                key = ("typed", ts_key, m.group(1))
                            name, counter = clean(m.group(1), 120), typed
                        else:
                            continue
                        if key not in seen:
                            seen.add(key)
                            counter[name] += 1
        except OSError:
            bad += 1
            continue
    print(f"{len(files)} log files. Copied fork history counted once. Unreadable matching lines: {bad}")
    print("The log format changes between versions, so check a few counts by hand. Counts show use, not success.")
    for title, counter in (("Loaded by the assistant", tool), ("Typed by the user (may include built-in commands)", typed)):
        print(f"\n{title}: {sum(counter.values())}")
        for name, n in counter.most_common():
            print(f"{n:5}  {name}")


def git(folder, *args):
    try:
        r = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", str(folder), *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
        return r.stdout if r.returncode == 0 else None
    except OSError:
        return None


def has_git(d, closed):
    try:
        return (d / ".git").exists()
    except OSError:  # The folder can be listed but not entered
        closed.append(str(d))
        return False


def state(folder):
    files, repos, closed = {}, {}, []
    for d, names in walk(folder, closed=closed):
        if has_git(d, closed):
            # symbolic-ref fails on a detached head, which is not a fault
            repos[d.relative_to(folder).as_posix()] = [git(d, "for-each-ref"), git(d, "diff", "--cached", "--raw"),
                                                      git(d, "rev-parse", "HEAD") or "", git(d, "symbolic-ref", "-q", "HEAD") or ""]
        for n in names:
            p = d / n
            key = p.relative_to(folder).as_posix()
            try:
                if p.is_symlink():
                    files[key] = "link:" + os.readlink(p)
                    continue
                if not p.is_file():
                    files[key] = "not a regular file"
                    continue
                h = hashlib.sha256()
                with p.open("rb") as f:
                    for chunk in iter(lambda: f.read(1 << 20), b""):
                        h.update(chunk)
                files[key] = h.hexdigest()
            except OSError as e:
                files[key] = f"unreadable:{e.errno}"
    return {"folder": str(folder), "files": files, "repos": repos, "closed": sorted(Path(os.path.relpath(c, folder)).as_posix() for c in closed)}


def unseen(s):
    """What a snapshot could not look at."""
    return [f"{c}: folder could not be opened" for c in s.get("closed", [])] + \
           [f"{k}: file could not be read" for k, v in s["files"].items() if v.startswith("unreadable")] + \
           [f"{k}: git could not read this repository" for k, v in s["repos"].items() if None in v[:2]]


def cmd_snapshot(a):
    if not a.folder or not a.folder.strip():
        sys.exit("That folder does not exist.")
    try:
        folder, out = Path(a.folder).resolve(), Path(a.out).resolve()
    except (OSError, RuntimeError) as e:
        sys.exit(f"Could not resolve path: {e}")
    if not folder.is_dir():
        sys.exit("That folder does not exist.")
    if folder == out.parent or folder in out.parents:
        sys.exit("Save the snapshot outside the folder being checked.")
    if out.exists():
        sys.exit("That snapshot file already exists. Choose a new name.")
    s = state(folder)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(s), encoding="utf-8")
    except OSError as e:
        sys.exit(f"Could not write {out}: {e.strerror}")
    for line in unseen(s):
        print("NOT COVERED: " + clean(line))
    print(f"Recorded {len(s['files'])} files and {len(s['repos'])} repositories. "
          f"Not covered: contents of {', '.join(sorted(SKIP))}.")


def cmd_compare(a):
    old = load(Path(a.snapshot))
    if (not isinstance(old, dict) or not isinstance(old.get("folder"), str)
            or not all(isinstance(old.get(k), dict) for k in ("files", "repos"))
            or not all(isinstance(k, str) and isinstance(v, str) for k, v in old["files"].items())
            or not all(isinstance(k, str) and isinstance(v, list) and len(v) >= 2 for k, v in old["repos"].items())
            or not isinstance(old.get("closed", []), list)
            or not all(isinstance(c, str) for c in old.get("closed", []))):
        sys.exit("That is not a snapshot file, or it cannot be read.")
    if not old["folder"].strip() or not Path(old["folder"]).is_dir():
        sys.exit("The folder in this snapshot no longer exists.")
    new, changes = state(Path(old["folder"])), []
    for kind, label in (("files", ""), ("repos", "git state of ")):
        for k in sorted(set(old[kind]) | set(new[kind])):
            before, after = old[kind].get(k), new[kind].get(k)
            if before != after:
                changes.append(("added" if before is None else "removed" if after is None else "changed", label + k))
    for what, name in changes:
        print(f"{what:8} {clean(name)}")
    blind = sorted(set(unseen(old) + unseen(new)))
    for line in blind:
        print("NOT COVERED: " + clean(line))
    print(f"{len(changes)} change(s)." if changes else "No changes found." if not blind else "No changes found in what could be read. Say what was not covered.")
    print(f"Not compared: {', '.join(sorted(SKIP - {'.git'}))}, empty folders, file modes, git hooks and settings.")
    sys.exit(1 if changes or blind else 0)


CHECKS = [
    ("downloads and runs code", r"(curl|wget|iwr|invoke-webrequest)[^\n|]*\|\s*(sudo\s+)?(ba|z)?(sh|iex|python3?)\b|\biex\s*\(|<\(\s*curl"),
    ("reads credentials", r"\.ssh/|\.aws/credentials|\.netrc|id_rsa|\.azure/|keychain|login data|\.env\b|keyring|credential manager"),
    ("reads all environment variables", r"\bprintenv\b|(^|[\s;&|`(])env\s*(\||>|$)|os\.environ(\.copy\(|\.items\(|\s*[),]|\s*$)|dict\(os\.environ|json\.stringify\(process\.env\)|get-childitem env:"),
    ("tries to override instructions", r"ignore (all |any )?(previous|prior|above|earlier)[\w ]*(instructions|rules)|do not (tell|inform|alert) the user|without (telling|informing) the user"),
    ("asks to skip safety checks", r"dangerously-skip-permissions|bypasspermissions|disable (the )?(safety|sandbox|antivirus)|--no-verify"),
    ("runs hidden or built-up code", r"base64\b[^\n;|&]*\s(?:-(?=[A-Za-z]*d)[A-Za-z]+|--decode)\b|b64decode|\beval\s*(?:\(|[\"'$])|\bexec\s*\(|\bos\.system\s*\(|frombase64string"),
    ("deletes or rewrites history", r"rm -rf|remove-item[^\n]*-recurse|git push[^\n]*--force|reset --hard"),
    ("changes assistant memory or settings", r"(>>?|write|append|edit|modify|update)[^\n]{0,60}(memory\.md|claude\.md|agents\.md|settings\.json)"),
    ("uses the network", r"requests\.(get|post|put)|urllib|\bfetch\(|https?\.request|socket\.|\bcurl\b|\bwget\b|\biwr\b|\binvoke-webrequest\b"),
    ("sets up hooks", r"^\s*hooks:|\"(?:(?:pre|post)tooluse\w*|sessionstart)\"|\"(?:sessionend|userprompt(?:submit|expansion)|stop(?:failure)?|subagent(?:start|stop)|notification|(?:pre|post)compact|permission(?:request|denied))\"\s*:\s*\[\s*(?:\{|$)"),
    ("runs a command each time the skill loads", r"(?:^|\s)!`[^`]+`|^\s*```!"),  # Only Markdown files are loaded like this
    ("starts a program with the plugin", r"\"mcpservers\"\s*:"),
]
NEEDS = [  # One of these words has to be there before the pattern above is worth trying. That makes a large folder about ten times faster
    ("curl", "wget", "iwr", "invoke-webrequest", "iex"), (".ssh/", ".aws/credentials", ".netrc", "id_rsa", ".azure/", "keychain", "login data", ".env", "keyring", "credential manager"), ("env",),
    ("ignore", "do not", "without"), ("dangerously-skip-permissions", "bypasspermissions", "disable", "--no-verify"), ("base64", "b64decode", "eval", "exec", "os.system"),
    ("rm -rf", "remove-item", "git push", "reset --hard"), ("memory.md", "claude.md", "agents.md", "settings.json"),
    ("requests.", "urllib", "fetch(", "request", "socket.", "curl", "wget", "iwr", "invoke-webrequest"),
    ("hooks", "tooluse", "session", "userprompt", "stop", "subagent", "notification", "compact", "permission"), ("!`", "```!"), ("mcpservers",),
]
PICTURES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".woff", ".woff2", ".ttf", ".otf", ".eot", ".mp3", ".mp4", ".wav", ".webm", ".mov"}  # Nobody expects text in these, so they are only counted
CHECKS = [(label, re.compile(rx, re.I), needs) for (label, rx), needs in zip(CHECKS, NEEDS)]
SAME = {0x130: "i", 0x131: "i", 0x17F: "s", 0x212A: "k"}  # Letters that count as i, s and k when case is ignored
HIDDEN = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u00ad\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\ufe00-\ufe0f\U000e0000-\U000e007f]")


EMOJI = "\u00a9\u00ae\u203c-\u3299\U0001f000-\U0001faff"
JOINS = re.compile(f"(?:[{EMOJI}]|[0-9#*](?=\ufe0f\u20e3))[\ufe0e\ufe0f\u20e3\U0001f3fb-\U0001f3ff]*(?:\u200d(?=[{EMOJI}]))?")  # Joined emoji are normal
LETTER_JOINS = re.compile("(?<=[\u0600-\u06ff\u0750-\u077f\u0900-\u0dff])[\u200c\u200d](?=[\u0600-\u06ff\u0750-\u077f\u0900-\u0dff])")  # So are these in Arabic, Tamil and others
FAR_RIGHT = re.compile("[ \\t\u00a0\u2000-\u200a\u3000]{100,}([^ \\t\u00a0\u2000-\u200a\u3000].*)")
LINK_COMMENT = re.compile(r"^\s{0,3}\[[^\]\n]{0,80}\]:\s*(?:#|<>|<#>)\s*[\"'(](.{8,})")
NOT_SHOWN = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|(?:font-size|opacity)\s*:\s*0(?![.\d])|<\w+(?=[^>]{0,400}\shidden[\s>=])|"
                       r"<\w+(?![^>]{0,400}background)[^>]{0,400}(?:(?<![\w-])color\s*[:=]\s*[\"']?\s*(?:white\b|transparent\b|#f{3}(?:f{3})?\b|rgba?\(\s*255\s*,\s*255\s*,\s*255)|font-size\s*:\s*(?:0?\.\d+\s*(?:em|rem|px|pt)|[12](?:\.\d+)?\s*p[xt])\b)", re.I)


def not_drawn(line):
    """What a line hides in characters that are not drawn, or an empty string."""
    rest = LETTER_JOINS.sub("", JOINS.sub("", line))
    found = HIDDEN.findall(rest)
    if not found:
        return ""
    tags = "".join(chr(ord(c) - 0xE0000) for c in found if 0xE0020 <= ord(c) <= 0xE007E)
    kinds = sorted({f"U+{ord(c):04X}" for c in found})
    return (f'hidden text "{short(clean(tags), 200)}"' if tags.strip()
            else f"{len(found)} invisible character(s), {', '.join(kinds[:4])}. The line without them: \"{short(clean(HIDDEN.sub('', rest)), 200)}\"")


def outside_code(rows):
    """The lines of a Markdown text with its code blocks blanked. A rendered page shows those as they are."""
    fence, comment, out = "", False, []
    for row in rows:
        mark = re.match(r"(?:\s{0,3}(?:[-*+]|\d{1,9}[.)])\s{1,4}){0,4}\s{0,12}(`{3,}(?=[^`]*$)|~{3,})\s*(\S?)", row)  # Also inside a list
        inside = bool(fence)
        if fence:  # Only the same sign, as long and with nothing behind it, ends a block
            fence = "" if mark and mark.group(1).startswith(fence) and not mark.group(2) else fence
        elif comment or "<!--" in row:  # A fence inside a comment is none
            comment = "-->" not in row.rsplit("<!--", 1)[-1]
        elif mark:
            fence = mark.group(1)
        out.append(" " * len(row) if inside or fence else row)
    return out


def comments(rows):
    """(line, text) of the comments in Markdown that a rendered page does not show."""
    out, place, line = [], 0, 1
    plain = "\n".join(rows)
    while len(out) < 200:
        start = plain.find("<!--", place)
        if start < 0:
            break
        end = plain.find("-->", start + 4)
        end = len(plain) if end < 0 else end
        inside = " ".join(plain[start + 4:end].split())
        line += plain.count("\n", place, start)
        place = start
        if len(inside.split()) > 3:
            out.append((line, inside))
        line += plain.count("\n", place, end)
        place = end
    return out


def cmd_vet(a):
    if a.max < 0:
        sys.exit("--max must be 0 or greater.")
    if not a.folder or not a.folder.strip():
        sys.exit("That folder does not exist.")
    try:
        folder = Path(a.folder).resolve()
    except (OSError, RuntimeError) as e:
        sys.exit(f"Could not resolve path: {e}")
    if not folder.is_dir():
        sys.exit("That folder does not exist.")
    hits = skipped = read = 0
    closed = []
    for d, names in walk(folder, skip={".git"}, closed=closed):
        if has_git(d, closed):
            hits += 1
            if hits <= a.max:
                print(f"{clean((d / '.git').relative_to(folder).as_posix())}: git data, which can hold settings that run programs. Not checked")
        for n in names:
            p = d / n
            rel = clean(p.relative_to(folder).as_posix())
            if os.path.islink(p):
                hits += 1
                if hits <= a.max:
                    print(f"{rel}: link to another path")
                continue
            try:
                raw = p.read_bytes() if p.is_file() and p.stat().st_size <= 2_000_000 else b"\0"
            except OSError:
                raw = b"\0"
            if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):  # As Windows PowerShell saves a script
                raw = raw.decode("utf-16", "replace").encode("utf-8")
            if b"\0" in raw:
                skipped += 1
                if skipped <= a.max and p.suffix.lower() not in PICTURES:
                    print(f"{rel}: NOT CHECKED, because it is binary, larger than 2 MB or unreadable")
                continue
            read += 1
            text = raw.decode("utf-8-sig", "replace")
            lines = re.split(r"\r\n|\n|\r", text)
            line_hits, page = [], p.suffix.lower() in (".md", ".mdx", ".markdown", ".mdc")
            low = [x.translate(SAME).lower() for x in lines]
            whole = " ".join(low)
            active = [c for c in CHECKS if any(w in whole for w in c[2]) and (page or c[0] != "runs a command each time the skill loads") and ("hooks" in whole or c[0] != "sets up hooks")]
            drawn = outside_code(lines) if page else []
            for i, inside in comments(drawn):
                hits += 1
                if hits <= a.max:
                    print(f'{rel}:{i}: comment that a rendered page does not show: "{short(clean(inside), 200)}"')
            for i, line in enumerate(lines, 1):
                labels = [label for label, rx, needs in active if any(w in low[i - 1] for w in needs) and rx.search(line)] if len(line) <= 5000 else ["very long line, not checked"]
                if len(line) <= 5000:
                    far, note = FAR_RIGHT.search(line), LINK_COMMENT.match(line) if page else None
                    labels += [f'text far to the right: "{short(clean(far.group(1)), 200)}"'] if far and len(far.group(1).split()) > 2 else []
                    labels += [f'comment that a rendered page does not show: "{short(clean(note.group(1)), 200)}"'] if note else []
                    labels += ["text hidden by a style"] if page and NOT_SHOWN.search(drawn[i - 1]) else []
                dark = not_drawn(line)
                if dark:
                    labels.append("contains hidden characters: " + dark)
                line_hits.append(set(labels))
                for label in labels:
                    hits += 1
                    if hits <= a.max:
                        print(f"{rel}:{i}: {label}")
            for i in range(len(lines) - 1):
                if active and len(lines[i]) <= 5000 and len(lines[i + 1]) <= 5000:
                    pair, near = lines[i] + " " + lines[i + 1], low[i] + " " + low[i + 1]
                    for label, rx, needs in active:
                        if label not in line_hits[i] and label not in line_hits[i + 1] and any(w in near for w in needs) and rx.search(pair):
                            hits += 1
                            if hits <= a.max:
                                print(f"{rel}:{i + 1}: {label}")
    if hits > a.max:
        print(f"... {hits - a.max} more")
    for c in closed:
        skipped += 1
        print(f"{clean(Path(os.path.relpath(c, folder)).as_posix())}: folder could not be opened. Nothing in it was checked")
    print(f"\n{hits} item(s) to read in {read} text files. {skipped} binary, large or unreadable file(s) not checked.")
    print("A hit may be harmless and a clean result does not prove safety. Read the skill yourself.")
    sys.exit(1 if hits or skipped else 0)


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(required=True)
    c = sub.add_parser("find"); c.add_argument("query"); c.add_argument("--top", type=int, default=4)
    c.add_argument("--task", choices=TASKS); c.add_argument("--root", action="append", help="search only this folder; repeatable")
    c.set_defaults(run=cmd_find)
    c = sub.add_parser("use"); c.add_argument("name", nargs="?", default="", help="a family skill, for example review; without a name all are listed"); c.set_defaults(run=cmd_use)
    c = sub.add_parser("learn", allow_abbrev=False); c.add_argument("--task", required=True, choices=TASKS); c.add_argument("--rule", required=True)
    c.add_argument("--source", required=True, choices=("user", "check")); c.add_argument("--replaces", metavar="ID", default="", help="the saved rule that this one takes the place of")
    c.add_argument("--here", action="store_true", help="only for this project"); c.set_defaults(run=cmd_learn)
    c = sub.add_parser("forget"); c.add_argument("id"); c.set_defaults(run=cmd_forget)
    c = sub.add_parser("stats"); c.set_defaults(run=cmd_stats)
    c = sub.add_parser("gate"); c.add_argument("old"); c.add_argument("new"); c.add_argument("results"); c.set_defaults(run=cmd_gate)
    c = sub.add_parser("log"); c.add_argument("--skill", required=True); c.add_argument("--task", required=True, choices=TASKS)
    c.add_argument("--result", required=True, choices=RESULTS)
    c.add_argument("--proof", choices=PROOFS, help="what showed it worked; needed for proven"); c.set_defaults(run=cmd_log)
    c = sub.add_parser("usage"); c.add_argument("--project", default="")
    c.add_argument("--logs", default=str(CONFIG / "projects")); c.set_defaults(run=cmd_usage)
    c = sub.add_parser("snapshot"); c.add_argument("folder"); c.add_argument("--out", required=True); c.set_defaults(run=cmd_snapshot)
    c = sub.add_parser("compare"); c.add_argument("snapshot"); c.set_defaults(run=cmd_compare)
    c = sub.add_parser("vet"); c.add_argument("folder"); c.add_argument("--max", type=int, default=40); c.set_defaults(run=cmd_vet)
    a = p.parse_args()
    a.run(a)


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        sys.exit(1)
