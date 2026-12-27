#!/usr/bin/env python3
"""Runs, compares and remembers while you look for the cause of a fault. Standard library, no network of its own.

repeat N -- COMMAND                run a command N times: how often it fails, with which messages, and what that is worth
search --good COMMIT -- COMMAND    find the commit that brought the fault, in a temporary copy of the repository
trace [FILE]                       the places of this project that an error text names, and the last changes there
guess add | result | list | clear  a log for this project, so that nothing is tried twice
"""
import sys
sys.dont_write_bytecode = True
import argparse, datetime, hashlib, importlib.util, json, math, os, re, shlex, shutil, signal, subprocess, tempfile, time
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # With PYTHONSAFEPATH=1 Python does not look here by itself
from shared import SKIP_DIRS, clean, clip, decode, git, kind_of, mask, patient, read_text, root, setup, slash, start

HOME = Path(os.path.expanduser("~")) / ".beast" / "debug"
SIGNALS = [getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name)]
NESTED = "BEAST_DEBUG_NESTED"  # Set for the commands that a search runs, so that a `repeat` among them leaves no notes
DAY = "--date=format:%Y-%m-%d"
NAMED = [re.compile(p) for p in (  # How test programs name a failed test. The second group is the message, if it stands on the same line
    r"(?:FAIL|ERROR): (\S{1,300}) \(",  # unittest
    r"(?:FAILED|ERROR) (\S{1,300}\.py\S{0,300})(?: - (.+))?$",  # pytest
    r"\s{0,12}--- FAIL: (\S{1,300})",  # Go
    r"\s{0,12}not ok \d{1,6} (?:- )?([^#]{1,300})",  # TAP, Node
    r"\s{0,12}[\u2715\u2716\u2717\u2718\u00d7\u25cf] (?!failing tests)([^(]{1,300})",  # Node, Jest, Vitest
    r"\s{0,4}Failed (\S.{0,300}) \[[^\]]{1,20}\]$",  # .NET
    r"---- (\S{1,300}) stdout ----",  # Cargo
    r"(\S.{0,300} > .{1,300}) FAILED$",  # Gradle
    r"\s{0,4}\d{1,4}\) (\S.{0,300})$",  # Mocha, RSpec, PHPUnit
    r"  \d{1,6}x ([^\s:]{1,300}): (.+?)(?:  \[runs [^\]]{1,80}\])?$")]  # Our own `repeat`
THROWN = re.compile(  # A line that reads like an error
    r"\s{0,12}(?:E {3,8}|Uncaught (?:\(in promise\) )?|Caused by: |Unhandled exception\. |Exception in thread \"[^\"]{1,200}\" |---> |PHP Fatal error: {1,4}Uncaught )?"
    r"(?:[\w$]{1,80}[./:]{1,2}){0,12}[\w$]{0,80}(?:Error|Exception|Failure|Interrupt|Timeout|Expired)(?: ?\[\w{1,60}\])?(?:: ?\S|$)"
    r"|\s{0,12}(?i:panic|fatal(?: error)?|error(?:\[\w{1,10}\])?): (?!\||test failed)\S|.{0,300}(?:\berror [A-Z]{1,8}\d{2,6}\b|: (?:fatal )?error: \S|"
    r"\([\w:]{0,100}(?:Error|Exception)\)$|command not found$|No such file or directory$|Permission denied$)")
NO_MESSAGE = re.compile(r"\s*(?:[-=_~^#*.|]{2,}|Traceback|duration_ms|type:|location:|failureType:|error: \||Error Message:|Stack Trace:|failures:|"
                        r"thread '.{1,300} panicked at |$)")
CHECK = re.compile(r"assert|\bexpect|\bgot .{1,80}\bwant\b", re.I)
ABSENT = re.compile(r"No such file|cannot find|can't open|not found|No module named", re.I)
CRASH = re.compile(r"^(?:Traceback \(most recent call last\):|panic: |Segmentation fault|Unhandled exception|node:internal/|"
                   r"\S{0,200}: (?:line \d{1,6}: )?[^\n:]{1,200}: command not found|.{1,200} is not recognized as an internal or external command)", re.M)
CLOSES = re.compile(r"\|\s{0,20}(?:(?:[ef]?grep|rg)\s{1,20}(?:-\w{0,20}[qm]|--(?:quiet|max-count))|head\b)")  # Stops reading as soon as it has seen enough
PIPE = re.compile(r"[Bb]roken pipe|\bEPIPE\b" + r"|OSError: \[Errno 22\] Invalid argument" * (os.name == "nt"))  # So Python says it on Windows
INSTALLED = re.compile(r".*(?:(?:^|/)(?:node_modules|site-packages|dist-packages|\.cargo|\.rustup|\.nuget|\.m2|\.gradle)/|/pkg/mod/|/lib/python\d[\d.]*/|"
                       r"/usr/(?:lib|share|include)/|/go[\d.]*/src/|^node:)")
SETTINGS = re.compile(
    r"(^|/)([\w.-]*(package|requirements|constraints|config|settings|compose|values)[\w.-]*\.(json|ya?ml|txt|in|toml|ini|js|cjs|mjs|ts|py)|\.env[\w.-]*|"
    r"go\.(mod|sum)|(Gem|Pip|Make)file|pom\.xml|host\.json|setup\.(py|cfg)|Dockerfile[\w.-]*|\.nvmrc|\.(python|node|tool)-versions?|npm-shrinkwrap\.json|"
    r"pnpm-lock\.yaml|\.github/workflows/[^/]+|[\w.-]*pipelines?[\w.-]*\.ya?ml)$|"
    r"\.(lock|csproj|fsproj|vbproj|props|gradle|kts|tf|tfvars|bicep|bicepparam|ini|env|properties|conf|cfg|toml|config)$", re.I)
DATA = re.compile(r"\.(json|jsonl|ndjson|csv|tsv|txt|xml|ya?ml|toml|ini|env|properties|sql|db|sqlite3?|xlsx?|parquet|dat|lock)$", re.I)


squash = lambda text: re.sub(r"\s+", "", text)


def say(*lines):
    """Print the lines that are not empty, without terminal codes and hidden characters."""
    text = clean("\n".join(x for x in lines if x))
    if text:
        print(text, flush=True)


def more(items, shown):
    return f" and {len(items) - shown} more" if len(items) > shown else ""


# ---------- notes about this project ----------

FIELDS = {"guess": ("text", "predicts"), "result": ("of", "state", "because"), "repeat": ("command", "runs", "failed", "faults"), "search": ("command", "found")}


def notebook():
    """The folder for what is known about this project."""
    text = slash((root() or Path.cwd()).resolve())
    return HOME / (re.sub(r"[^A-Za-z0-9._-]+", "-", Path(text).name)[:40] + "-" + hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:10])


def notes(where, *kinds):
    rows = []
    try:
        lines = (where / "log.jsonl").read_text(encoding="utf-8", errors="replace").split("\n")
    except OSError:
        return rows
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("what") in kinds and all(k in row for k in ("time", *FIELDS[row["what"]])):
            rows.append(row)
    return rows


def note(where, output=None, **row):
    """Add a line to the log, or save an output with its secrets hidden. A fault here is told and hides nothing else."""
    if NESTED in os.environ:
        return ""
    now = datetime.datetime.now()
    try:
        where.mkdir(parents=True, exist_ok=True)
        if output is None:
            with open(where / "log.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"time": f"{now:%Y-%m-%d %H:%M}", **row}) + "\n")
            return ""
        file = where / f"fail-{now:%Y%m%d-%H%M%S-%f}.txt"
        file.write_text(mask(output), encoding="utf-8", errors="replace")
        for old in sorted(where.glob("fail-*.txt"))[:-10]:
            old.unlink()
        return slash(file)
    except OSError as e:
        say(f"(This could not be saved in {slash(where)}: {e.strerror or e})")
        return "(not saved)"


# ---------- running and judging ----------

def neighbour():
    """The program of the skill beside this one, which reads the output of test programs and makes Python environments, or None if it is not there."""
    try:
        spec = importlib.util.spec_from_file_location("prove", Path(__file__).resolve().parents[2] / "beast-prove" / "scripts" / "prove.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.judge(0, "", [], False, [], ["x"])
        return module if callable(module.equip) else None
    except Exception:  # Missing or of another version. Then the exit code alone decides, and the output says so
        return None


PROVE = neighbour()
JUDGE = PROVE.judge if PROVE else None


def end(child):
    """Stop a command with everything it has started. What it left running would disturb the next run."""
    try:
        if os.name != "nt":
            os.killpg(child.pid, signal.SIGKILL)
        elif child.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(child.pid)], capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        child.wait(timeout=10)
    except subprocess.TimeoutExpired:
        child.kill()


def shell_line(command):
    """The text of a shell line: a single argument with spaces or shell signs, or what stands behind `bash -c`. None for a plain program call."""
    if len(command) > 2 and re.search(r"(?:^|[\\/])(?:ba)?sh(?:\.exe)?$", command[0]) and re.fullmatch(r"-\w*c", command[1]):
        return command[2]
    return command[0] if len(command) == 1 and re.search(r"[\s|&;<>()$`*?~]", command[0]) else None


def run(command, cwd, limit, strict=True):
    """Returns (exit code, output, seconds, True if the time limit stopped it). The first part of a line that fails ends it, with `strict` also inside a pipe."""
    line, shell = shell_line(command), shutil.which("bash")
    if os.name == "nt" and shell and re.search("system32|windowsapps", shell, re.I):
        shell = None  # This one starts another system
    if line is None:
        program = str(Path(cwd) / command[0]) if re.search(r"[\\/]", command[0]) else command[0]
        args = [shutil.which(program) or program, *command[1:]]
    elif shell or os.name != "nt":
        args = [shell or "sh", "-e", *["-o", "pipefail"] * bool(shell and strict), *(command[1:] or ["-c", line])]
    else:
        args = line if len(command) == 1 else command
    begin, late, code = time.monotonic(), False, 124
    with tempfile.TemporaryFile() as out:
        try:
            child = subprocess.Popen(args, cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, shell=isinstance(args, str),
                                     start_new_session=os.name != "nt")
        except OSError as e:
            return 127, f"could not start {command[0]}: {e.strerror or e}", 0.0, False
        try:
            code = child.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            late = True
        finally:
            seconds = time.monotonic() - begin
            end(child)
        size = out.seek(0, os.SEEK_END)
        out.seek(0)
        if size > 4_000_000:
            data = out.read(1_000_000) + b"\n... the middle of a very long output was left out ...\n"
            out.seek(size - 3_000_000)
            text = (data + out.read()).decode("utf-8", "replace")
        else:
            data = out.read()
            text = decode(data)[0] or data.decode("utf-8", "replace")
    if line and strict and CLOSES.search(line) and (code == 141 or PIPE.search(text)):
        return run(command, cwd, limit, False)  # `grep -q` had found it and closed the pipe. That is no fault of the program before it
    return code, clean(text.replace("\r\n", "\n")), seconds, late


def last_line(text):
    return next((x.strip() for x in reversed(text.splitlines()) if x.strip()), "no output")


def faults(text, code, late=False):
    """What failed, as (name of the test or "", message, True if it reads like an error). Several only if a test program names them."""
    if late:
        return [("", "it did not end within the time limit", True)]
    lines = [x[:1000] for x in (text if len(text) < 1_500_000 else text[:300_000] + "\n" + text[-1_200_000:]).splitlines()]
    named = [(i, m) for i, line in enumerate(lines) for m in [next((m for m in (p.match(line) for p in NAMED) if m), None)] if m]
    found = {}
    for (i, m), stop in zip(named, [i for i, _ in named[1:]] + [len(lines)]):
        name, block = m.group(1).strip(), lines[i + 1:min(stop, i + 60)]
        message = m.group(2) if m.re.groups > 1 else None
        message = message or next((x for x in block if THROWN.match(x)), None) or next((x for x in block if not NO_MESSAGE.match(x)), "")
        if message or name not in found:
            found[name] = message.strip()  # If a test is named twice, the later one belongs to the summary and says more
    if found:
        return [(name, message, True) for name, message in found.items()][:20]
    errors, inside = [], False
    for x in lines:
        if x.startswith("Traceback (most recent call last)"):
            inside = True
        elif inside and x[:1].strip() or THROWN.match(x):  # After the indented part of a Python trace comes its message, whatever the error is called
            errors.append(x.strip())
            inside = False
    return [("", errors[-1], True)] if errors else [("", f"exit code {code}: {last_line(text)}", False)]


def plain(message):
    """The message without what changes from run to run: numbers, addresses, times, random names, the content of lists."""
    text = re.sub(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d[\d:.,]*(?:Z|[+-]\d\d:?\d\d)?|0x[0-9a-fA-F]+|\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b|"
                  r"\b(?=[a-f]{0,64}\d)[0-9a-f]{7,64}\b", "N", clip(message, 600))
    text = re.sub(r"(?<!\w)\d[\d.,:]*", "N", text)
    return re.sub(r"\btmp\w+", "TMP", re.sub(r"\[[^\[\]]*(?:\]|$)|\{[^{}]*(?:\}|$)", "[...]", text))


def same(one, other):
    """Is it the same fault? Two failed checks of the same test are. A crash is only the same if it says the same."""
    if one[0] != other[0] or one[2] != other[2]:
        return False
    if not one[2]:
        return one[1].split(":")[0] == other[1].split(":")[0]  # Nothing but the exit code
    return plain(one[1]) == plain(other[1]) or bool(CHECK.search(one[1][:200]) and CHECK.search(other[1][:200]))


def told(fault, size=220):
    return clip(mask((fault[0] + ": " if fault[0] and fault[1] else fault[0]) + fault[1]), size)


def weigh(command, code, text, late, limit):
    """("good", "failed" or "none", the reason) for one run. A run that tested nothing is neither good nor bad."""
    if late:
        return "failed", f"stopped after {limit:g} s"
    if code in (126, 127, 9009):  # What shells answer when a program is missing, the last one on Windows
        return "none", "nothing ran, the command could not start: " + clip(mask(last_line(text)), 200)
    verdict, why, counts = JUDGE(code if code == 141 else 0, text, [], False, [], command) if JUDGE else ("PASSED", [], None)
    if verdict == "UNCLEAR" and (code in (0, 141) or "no test was run" in why[0]):
        return "none", why[0]
    if code or verdict == "FAILED":
        return "failed", f"exit code {code}" if code else why[0]
    if not counts and CRASH.search(text) and not PIPE.search(text):
        return "none", "the exit code is 0, but the output shows a crash: " + told(faults(text, code)[0], 200)
    return "good", ""


def joined(command):
    return clip(mask(clean(command[0] if len(command) == 1 else " ".join(shlex.quote(c) for c in command))), 400)


# ---------- repeat ----------

def percent(share):
    return "less than 1%" if 0 < share < 0.01 else f"{share:.0%}"


def needed(rate):
    """So many good runs in a row happen by luck in at most 5% of all cases."""
    return math.ceil(math.log(0.05) / math.log(1 - rate))


def worth(good, before):
    """What a row of good runs says, in plain words."""
    if before:
        rate, said = before["failed"] / before["runs"], f"Earlier ({before['time']}) this command failed in {before['failed']} of {before['runs']} runs"
        if rate == 1:
            return said + ", so something has changed."
        said += f". At that rate, {good} good in a row still happen by luck"
    else:
        n = next((n for n in (2, 3, 4, 5, 8, 10, 15, 20, 30, 50, 100, 200, 500, 1000, 5000) if (1 - 1 / n) ** good >= 0.2), 100_000)
        rate, said = 1 / n, f"A fault that shows in 1 of {n} runs would still be missed"
    rest = needed(rate) - good
    return f"{said} {percent((1 - rate) ** good)} of the time. " + (
        f"For 95% certainty it takes {needed(rate)} good runs in a row, {rest} more." if rest > 0 else "That is enough for 95% certainty.")


def excerpt(text, message):
    """The lines around the message, and the end."""
    lines = [x[:300] for x in mask(text).rstrip().splitlines()] or ["(no output)"]
    if len(lines) <= 30:
        return lines
    at = next((i for i, x in enumerate(lines) if message[:60] and message[:60] in x), len(lines) - 5)
    first, stop = max(at - 14, 0), min(at + 7, len(lines) - 4)
    gap = lambda n: [f"... {n} lines left out ..."] if n else []
    return gap(first) + lines[first:stop] + gap(len(lines) - 4 - stop) + lines[-4:]


def cmd_repeat(a, command):
    here, top, where = Path.cwd(), root(), notebook()
    inside = slash(os.path.relpath(here, top)) if top else "."
    label = joined(command) + (f" (in {inside})" if inside != "." else "")
    before = next((r for r in reversed(notes(where, "repeat")) if r["command"] == label and r["failed"]), None)
    good, bad, groups, first, cut = [], [], {}, None, ""
    for n in range(1, a.times + 1):
        begin = time.monotonic()
        try:
            code, text, seconds, late = run(command, here, a.timeout)
        except KeyboardInterrupt:
            cut = f"Stopped from outside during run {n} of {a.times}, which had lasted {time.monotonic() - begin:.0f} s."
            break
        state, why = weigh(command, code, text, late, a.timeout)
        if state == "none":
            cut = f"Run {n} is neither good nor bad: {why}."
            break
        (good if state == "good" else bad).append(seconds)
        if state == "failed":
            found = faults(text, code, late)
            for f in found:
                groups.setdefault((f[0], plain(f[1])), [f, []])[1].append(n)
            first = first or (n, excerpt(text, found[0][1]), note(where, output=text))
            if a.until_fail:
                break
    runs = len(good) + len(bad)
    if not runs:
        say("NO RESULT. " + cut)
        return 3
    note(where, what="repeat", command=label, runs=runs, failed=len(bad), faults=[told(f, 160) for f, _ in groups.values()][:3])  # First, because `| head` ends the rest
    if not bad:
        say(f"GOOD: {runs} of {runs} runs. {worth(runs, before)}")
    elif not good:
        say(f"FAILS EVERY TIME: {runs} of {runs} runs." if runs > 1 else "FAILS: 1 of 1 run. Run it more often to see whether it fails every time.")
    else:
        say(f"FAILS SOMETIMES: {len(bad)} of {runs} runs ({percent(len(bad) / runs)}). Nothing was changed in between, so look for what differs by itself: "
            "the order of sets and files, the time, chance, parallel work, what an earlier run left behind.",
            "One failure says little about how often. To measure that, leave out --until-fail." if a.until_fail else
            f"After the repair it takes {needed(len(bad) / runs)} good runs in a row for 95% certainty.")
    say(cut)
    for f, which in sorted(groups.values(), key=lambda g: -len(g[1]))[:8]:
        say(f"  {len(which)}x {told(f)}" + (f"  [runs {', '.join(map(str, which[:8]))}{' ...' if len(which) > 8 else ''}]" if good else ""))
    if len(groups) > 8:
        say(f"  and {len(groups) - 8} other messages")
    span = lambda s: f"{min(s):.2f}" + (f" to {max(s):.2f}" if max(s) - min(s) >= 0.01 else "") + " s"
    say("Time for one run: " + ", ".join(f"{word} {span(s)}" for word, s in (("good", good), ("failing", bad)) if s))
    if first:
        say(f"Run {first[0]}, the first that failed:", *("  | " + x for x in first[1]), f"All of it: {first[2]}" if first[2] else "")
    if not JUDGE:
        say("beast-prove was not found beside this skill, so only the exit code counted. A run without a single test would look good.")
    return 1 if bad else 3 if cut else 0


# ---------- search ----------

def within(path, top):
    """The path as seen from `top`, or None if it lies elsewhere."""
    try:
        return slash(Path(path).resolve().relative_to(top))
    except (ValueError, OSError, RuntimeError):
        return None


def lacking(top, here, words, inputs, absent=True):
    """What the command may miss in the copy, if git does not have it as it is now: settings, and with `absent` also what it names, and packages."""
    names = [w for w in dict.fromkeys(words) if absent and within(here / w, top) not in (None, ".") and (here / w).exists()]
    usual = [".env", "local.settings.json"] + ["node_modules", ".venv", "venv", "vendor"] * absent
    names += [os.path.relpath(top / n, here) for n in usual if (top / n).exists()]
    text = git("--literal-pathspecs", "status", "--porcelain", "-z", "--ignored", "--", *names, cwd=here) if names else ""
    out = []
    for m in filter(None, (re.match(r"([ MADRCUT?!]{2}) (.+)", row) for row in (text or "").split("\0"))):
        if m.group(2).rstrip("/") not in inputs and len(out) < 6:
            name, how = slash(os.path.relpath(top / m.group(2), here)), "not in git" if m.group(1) in ("??", "!!") else "changed, but not committed"
            out.append(f"- {name} is {how}, so no version has it as it is now. Add --input {name}")
    if not absent:
        return "\n".join(out)
    if (top / ".gitmodules").exists() or "filter=lfs" in (read_text(top / ".gitattributes") or ""):
        out.append("- The copy has no submodules, and only pointers instead of LFS files. Add --input for those that the command needs.")
    if git("config", "--get-regexp", r"^remote\..*\.promisor$", cwd=top):
        out.append("- This is a partial clone: old files that were never fetched are missing in the copy.")
    return "\n".join(out)


class Copy:
    """A repository of its own that borrows the objects of the user's. It has no remote, and nothing is ever written to the user's repository."""

    def __init__(self, top, temp, inside, command, limit):
        self.top, self.folder, self.store, self.inside, self.command, self.limit = top, temp / "copy", temp / "input", inside, command, limit
        if PROVE:  # The Python environment that is switched on gets a stand-in, because `pip install` in the copy would change the real one
            os.environ.update(PROVE.equip(command, top / inside, top, self.folder, {})[0])
        self.inputs, self.fault, self.longest, self.known, self.titles, self.seen = {}, [], 0.0, None, {}, {}
        objects, shallow = (Path(top, (git("rev-parse", "--git-path", name, cwd=top) or "").strip()) for name in ("objects", "shallow"))
        tags = git("for-each-ref", "--format=create %(refname) %(objectname)", "refs/tags", cwd=top) or ""
        kind = (git("rev-parse", "--show-object-format", cwd=top) or "sha1").strip()
        for name in ("DIR", "WORK_TREE", "INDEX_FILE", "OBJECT_DIRECTORY", "ALTERNATE_OBJECT_DIRECTORIES", "COMMON_DIR", "PREFIX", "NAMESPACE"):
            os.environ.pop("GIT_" + name, None)  # From here on nothing may lead back to the user's repository
        os.environ.update({"GIT_DEFAULT_HASH": kind, "GIT_LFS_SKIP_SMUDGE": "1", "PYTHONDONTWRITEBYTECODE": "1"})
        os.environ["PYTHONPATH"] = os.pathsep.join([str(self.folder), str(self.folder / "src")] + list(filter(None, [os.environ.get("PYTHONPATH")])))
        self.store.mkdir()
        git("init", "-q", "--template=", str(self.folder), check=True)
        info = self.folder / ".git" / "objects" / "info"
        info.mkdir(parents=True, exist_ok=True)
        (info / "alternates").write_bytes((slash(objects.resolve()) + "\n").encode("utf-8"))
        if shallow.is_file():
            shutil.copy2(shallow, self.folder / ".git" / "shallow")
        self.git("config", "core.longpaths", "true")
        if tags:
            self.git("update-ref", "--stdin", data=tags.encode("utf-8"))

    def git(self, *args, **how):
        return git(*args, cwd=self.folder, **{"timeout": 600, **how})

    def fix(self, target, source=None, data=None):
        """From now on every version gets this file or folder."""
        place = self.store / str(len(self.inputs))
        if source is None:
            place.write_bytes(data)
        elif PROVE and (source / "pyvenv.cfg").is_file():  # A Python environment, see above
            PROVE.outfit(source, place, PROVE.mover([(self.top, self.folder), (source, self.folder / target)]))
        else:
            shutil.copytree(source, place, symlinks=True) if source.is_dir() else shutil.copy2(source, place)
        self.inputs[target] = place

    def put(self):
        for name, source in self.inputs.items():
            target = self.folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if within(target.parent, self.folder) is None:
                raise OSError(f"{slash(Path(name).parent)} is a link that leads out of the copy")
            if target.is_symlink() or target.is_file():
                target.unlink()
            shutil.copytree(source, target, symlinks=True, dirs_exist_ok=True) if source.is_dir() else shutil.copy2(source, target)

    def test(self, commit, without=None):
        """("good", "bad" or "skip", the reason) for one version, on request with a commit taken back."""
        if self.git("clean", "-ffdxq") is None or self.git("checkout", "-q", "-f", "--detach", commit) is None:
            return "skip", "this version could not be written to the copy"
        if without:  # Not with `git revert`: that would write objects, and git then touches those of the user's repository
            patch = self.git("diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--binary", "-U1", without, without + "^", raw=True)
            if patch is None or patch and self.git("apply", "--whitespace=nowarn", "-", data=patch) is None:
                return "skip", "later changes touch the same lines"
        try:
            self.put()
        except OSError as e:
            return "skip", f"an input could not be put in place: {e}"
        if not (self.folder / self.inside).is_dir():
            return "skip", f"it has no folder {slash(self.inside)}"
        os.environ[NESTED] = "1"
        code, text, seconds, late = run(self.command, self.folder / self.inside, self.limit)
        del os.environ[NESTED]
        self.longest = max(self.longest, seconds)
        state, why = weigh(self.command, code, text, late, self.limit)
        if code == 125 or state == "none":
            return "skip", "the command says that it cannot be tested (exit code 125)" if code == 125 else why
        if state == "good":
            return "good", ""
        found = faults(text, code, late)
        self.fault = self.fault or found
        known = next((f for f in found if any(same(f, g) for g in self.fault)), None)
        return ("bad", told(known)) if known else ("skip", "it fails in another way: " + told(found[0], 160))

    def hunt(self, good, bad):
        """Halve the versions in between until one is left. Returns the commits that can be the first bad one, oldest first, and why some were left out."""
        goods, left_out, streak = [good], {}, 0
        while True:
            self.known = goods[-1], bad
            between = [bad, *("^" + g for g in goods)]
            rows = [row.split()[0] for row in self.git("rev-list", "--bisect-all", *between, check=True).splitlines()]
            choice = [r for r in rows if r != bad and r not in left_out]
            if not choice or streak > 12:
                return self.git("rev-list", "--reverse", "--topo-order", *between, check=True).split() if len(rows) > 1 else rows, left_out
            pick = choice[min(2 ** streak - 1, len(choice) - 1)]  # Neighbours of a version that cannot be tested often share the reason, so go further away
            state, why = self.test(pick)
            say(f"  {state:<4} {self.title(pick)}", "       " + why if state == "skip" else "")
            streak = streak + 1 if state == "skip" else 0
            if state == "skip":
                left_out[pick] = why
            elif state == "good":
                goods.append(pick)
            else:
                bad = pick

    def learn(self, *which):
        """Read short id, date and first line of these commits, all at once. Returns how many there are."""
        rows = dict(row.split("\x01", 1) for row in (self.git("log", "--format=%H%x01%h %ad %s", DAY, *which) or "").split("\n") if "\x01" in row)
        self.titles.update(rows)
        return len(rows)

    def title(self, commit):
        if commit not in self.titles:
            self.learn("-1", commit)
        return clip(mask(clean(self.titles.get(commit, commit[:8]))), 110)

    def files(self, commit):
        """[lines added, lines removed, name] for every file that the commit changed. Reads its message as well."""
        if commit not in self.seen:
            text = self.git("show", "--cc", "--no-renames", "--numstat", "--format=%P%x01%h, %ad%n%B%x01", "--date=format:%Y-%m-%d %H:%M %z", commit)
            parents, message, rows = (text or f"\x01{commit}\x01").split("\x01", 2)
            lines, files = [x for x in mask(clean(message)).splitlines() if x.strip()], [r.split("\t") for r in rows.splitlines() if r.count("\t") == 2]
            self.seen[commit] = lines, files, " " in parents
        return self.seen[commit][1]

    def describe(self, commit):
        """The commit, its date, its message and its files."""
        self.files(commit)
        lines, files, merge = self.seen[commit]
        files = sorted(files, key=lambda f: ("code", "test", "generated", "docs").index(kind_of(f[2])))
        changed = ", ".join(f"{name} +{plus} -{minus}" for plus, minus, name in files[:12]) or "none"
        say(*("  " + clip(x, 160) for x in lines[:6]), f"  ... {len(lines) - 6} more lines" if len(lines) > 6 else "",
            "  It joins two branches." if merge else "", "  Files: " + changed + more(files, 12))


def cmd_search(a, command):
    here, where, top = Path.cwd().resolve(), notebook(), root()
    if not top:
        sys.exit("This needs a git repository, because the older versions come from git.")
    top = top.resolve()
    ask = lambda *args: (git(*args, cwd=top) or "").strip()
    good, bad = (ask("rev-parse", "--verify", "--quiet", ref + "^{commit}") for ref in (a.good, a.bad))
    if not good or not bad:
        tags = ask("tag", "--sort=-creatordate").split()[:8]
        sys.exit(f"This version was not found: {a.bad if good else a.good}." + (f" Tags here: {', '.join(tags)}." if tags else "")
                 + (" This clone holds only the last part of the history." if ask("rev-parse", "--is-shallow-repository") == "true" else ""))
    common = ask("merge-base", good, bad)
    if not common or common == bad:
        sys.exit("--good must be an older version than --bad." if common else "These two versions have no common history here.")
    # What could be a path in the command, cut at spaces and also not, because a path can hold some
    words = [w.strip() for part in command for signs in (r"[;|&()<>\"'`=,\n]+", r"[\s;|&()<>\"'`=,]+") for w in re.split(signs, part) if w.strip()]
    for w in words:  # A path into the skills folder is fine: this script may live inside the project
        if os.path.isabs(w) and within(w, top) and not within(w, Path(__file__).resolve().parents[2]) and git("check-ignore", "-q", "--", w, cwd=top) is None:
            sys.exit(f"The command names your own folder ({w}), so every version would run the files that are there now. "
                     "Use paths that start in the current folder, and --input for files that git does not have.")
    temp = tempfile.TemporaryDirectory(prefix="beast-search-")
    try:
        copy = Copy(top, Path(temp.name).resolve(), here.relative_to(top), command, a.timeout)
        for name in a.input:
            source, parent = here / name, within(Path(os.path.abspath(here / name)).parent, top)
            if not source.exists() or source.resolve() in (top, *top.parents):
                sys.exit("--input is for single files and folders, not for the whole project." if source.exists() else f"This input was not found: {name}")
            try:
                copy.fix(slash(Path(copy.inside if parent is None else parent, source.name)), source.resolve())
            except OSError as e:
                sys.exit(f"This input could not be copied: {name} ({e})")
        try:
            hints = lambda absent=True: lacking(top, here, words, copy.inputs, absent)
            return search(copy, common, bad, hints, where, ", where both branches part" if common != good else "")
        except KeyboardInterrupt:
            first, last = copy.known or (common, bad)
            say(f"STOPPED from outside. So far the fault came after {copy.title(first)}, and not later than {copy.title(last)}.",
                f"Go on with --good {first[:12]} --bad {last[:12]}")
            return 3
    finally:
        try:
            temp.cleanup()
        except OSError as e:
            say(f"(The temporary copy could not be removed: {slash(temp.name)}, {e.strerror or e})")


def search(copy, good, newest, hints, where, part):
    count = copy.learn(newest, "--not", good + "^@") - 1  # The good end is among them, and gets its title too
    state, why = copy.test(newest)
    if state != "bad":
        say(f"NO SEARCH: the fault does not show in {copy.title(newest)}: {why or 'the command ends with exit code 0 there'}.", hints(),
            "If it shows in your folder, the cause is in what is not committed, in files that git ignores, or in the surroundings of the program.",
            "If it shows only sometimes, let `repeat N --until-fail` run inside the search.")
        return 1
    lack = hints(bool(ABSENT.search(why)))
    say(f"THE FAULT, as {copy.title(newest)} shows it:", "  " + why, "If this is not the fault you are looking for, correct the command.", lack)
    state, why = copy.test(good)
    if state != "good":
        why = "it shows the same fault. " + ("Give the copy what it lacks, or name" if lack else "Name") + " an older version" if state == "bad" else why
        say(f"NO SEARCH: {copy.title(good)}{part} cannot be the good end: {why}.", "" if lack else hints())
        return 1
    say(f"It works in {copy.title(good)}{part}.", f"Versions to choose from: {count}. "
        f"Runs still needed: about {math.ceil(math.log2(max(count, 1))) + 1}, each up to {copy.longest:.2g} s.")
    rest, left_out = copy.hunt(good, newest)
    rest, left_out, extra = older(copy, good, rest, left_out) if len(rest) == 1 else (rest, left_out, "")
    note(where, what="search", command=joined(copy.command), found=[copy.title(c) for c in rest[:8]])
    say("FOUND, the fault came with this commit:" if len(rest) == 1 else
        f"NOT DECIDED, the fault came with one of these {len(rest)} commits, because some cannot be tested:")
    matters = []
    for commit in rest[:5]:
        copy.describe(commit)
        if commit in left_out:
            say("  Not tested: " + left_out[commit])
        if commit != newest:
            state, why = copy.test(newest, without=commit)
            matters += [commit] if state == "good" else []
            say("  Without this change the newest version " + {"good": "is good.", "bad": "still has the fault.", "skip": f"could not be tested: {why}."}[state])
    if len(rest) > 5:
        say("  and " + ", ".join(copy.title(c) for c in rest[5:12]) + more(rest, 12))
    if len(rest) > 1 and len(matters) == 1:
        extra = f"Most likely {copy.title(matters[0])}: only without this one the newest version is good."
    say(extra, "Each version ran once. This is a lead: read the change, say how it makes the fault, and keep what the change was made for.")
    return 0 if len(rest) == 1 else 3


def older(copy, good, rest, left_out):
    """A commit that brings new data can bring out a fault that the code had long before. So give the version before it the same data, and see."""
    commit, given, files = rest[0], dict(copy.inputs), [f for _, _, f in copy.files(rest[0])]
    parent = (copy.git("rev-parse", "--verify", "--quiet", commit + "^") or "").strip()
    brought = {f: copy.git("show", f"{commit}:{f}", raw=True) for f in files if DATA.search(f) and not any(f == t or f.startswith(t + "/") for t in given)}
    brought = {f: data for f, data in brought.items() if data is not None}
    if not parent or not 0 < len(brought) <= 5:
        return rest, left_out, ""
    for name, data in brought.items():
        copy.fix(name, data=data)
    names, title = ", ".join(brought), copy.title(commit)
    if copy.test(parent)[0] != "bad":
        copy.inputs = given
        return rest, left_out, "" if len(brought) < len(files) else ("LOOK: the same files gave another result when they ran again, so the fault shows only sometimes. "
                                                                     "Let `repeat N --until-fail` run inside the search.")
    state, why = copy.test(good)
    if state != "good":
        return rest, left_out, f"LOOK: the version before has the fault too when it gets {names} from this commit. The good version " + (
            "as well, so either that is the cause, or the code could never handle it." if state == "bad" else
            f"cannot be tested with it: {why}. Search again with --input and data that every version can read.")
    say(f"{title} brought other data ({names}). With it the version before has the fault too, so the fault is older. Once more, with this data in every version:")
    rest, left_out = copy.hunt(good, parent)
    return rest, left_out, f"It showed only since {title}, which brought the data for it ({names})."


# ---------- trace ----------

PYTHON = re.compile(r'File "([^"\n]{1,500})", line (\d{1,7})')
JAVA = re.compile(r"\bat (?:[\w.@-]{0,80}/){0,2}((?:[\w$]{1,100}\.){1,20})[\w$<>]{1,100}\(([\w$-]{1,100}\.\w{1,8}):(\d{1,7})\)")
PLACE = re.compile(r"\.([A-Za-z]\w{0,7})(?:\?[^\s:()]{0,200})?(?::line |:[A-Za-z]{2,10} | on line |:|\()(\d{1,7})\b")


def places(text):
    """(path, line number, the code quoted below it) for every place that the text names, the innermost first."""
    out, python, lines = [], [], text.splitlines()
    for i, line in enumerate(lines):
        line = line[:2000]
        m = PYTHON.search(line)
        if m:
            below = lines[i + 1].strip() if i + 1 < len(lines) and lines[i + 1][:1] in (" ", "\t") else ""
            python.append((m.group(1), int(m.group(2)), "" if below.startswith("File ") else below[:300]))
            continue
        m = JAVA.search(line)
        if m:
            out.append(("package:/" + "/".join(m.group(1).split(".")[:-2] + [m.group(2)]), int(m.group(3)), ""))
            continue
        for m in PLACE.finditer(line):
            head = re.split(r"[\s\"'`()<>|,;=*]", line[max(m.start() - 400, 0):m.start()])[-1]
            if head.strip("./\\"):
                out.append((head + "." + m.group(1), int(m.group(2)), ""))
    return [p for p in dict.fromkeys(python[::-1] + out) if p[1]]


def project_files(top, repo):
    """{file name: [paths]} for the files of this project."""
    names = [p for p in (git("ls-files", "-z", "--cached", "--others", "--exclude-standard", cwd=top) or "").split("\0") if p] if repo else []
    for base, dirs, files in () if repo else os.walk(top):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        names += [slash(os.path.relpath(os.path.join(base, n), top)) for n in files]
        if len(names) > 50_000:
            break
    out = {}
    for name in names:
        out.setdefault(name.rsplit("/", 1)[-1], []).append(name)
    return out


def locate(path, code, by_name, top):
    """The files of this project that a path from an error text can mean. It may come from another machine, so its end decides."""
    here = within(path, top) if os.path.isabs(path) else None
    if here and (top / here).is_file():
        return [here]
    path = slash(path)
    installed = INSTALLED.match(path)  # Of installed code, only this project's own package counts: then all of its path must fit
    strict, path = installed or path.startswith("package:"), path[installed.end():] if installed else re.sub(r"^[a-z-]+:/{1,3}", "/", path)
    parts, best = [p for p in path.split("/") if p not in ("", ".", "..")], []
    for name in by_name.get(parts[-1], ()) if len(parts) > bool(installed) else ():
        own, n = name.split("/"), 0
        while n < min(len(own), len(parts)) and own[-1 - n] == parts[-1 - n]:
            n += 1
        whole = n == len(parts) or n == len(own) and not strict  # All of one path is the end of the other
        if whole or n > 1 and not strict and (not code or squash(code) in squash(read_text(top / name, 5_000_000) or "")):
            best.append((whole, n, name))
    return [name for whole, n, name in best if (whole, n) == max(b[:2] for b in best)]


def touched(top, file, first, last, changed):
    """The last commits that touched these lines, newest first. In a changed file the line numbers are first turned into those of the last commit."""
    out, before, among = [], 0, 0
    text = git("diff", "--no-ext-diff", "--no-textconv", "-U0", "HEAD", "--", file, cwd=top) if changed else ""
    for m in re.finditer(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", text or "", re.M):
        gone, at, new = int(m.group(1) or 1), int(m.group(2)), int(m.group(3) or 1)
        if at + max(new, 1) <= first + (new == 0):  # Without new lines, `at` is the line before the gap
            before += gone - new
        elif at <= last:
            among += gone - new
            out = ["changed in your working tree, not committed"]
    start = max(first + before, 1)
    how = ["-3", DAY, "HEAD", "--"]
    text = git("log", f"-L{start},{max(last + before + among, start)}:{file}", "-s", "--format=%x01%h %ad %s", *how, cwd=top, timeout=10)
    if text is None:
        text = git("log", "--format=%x01%h %ad %s (somewhere in this file)", *how, file, cwd=top, timeout=10) or ""
    return out + [clip(mask(clean(x[1:])), 110) for x in text.splitlines() if x.startswith("\x01")]


def lately(top, changed):
    """Files with settings or packages that changed in the working tree, on this machine only, or in the last commits."""
    out = {name: "changed in your working tree, not committed" for name in changed if SETTINGS.search(name)}
    for file in [f for pattern in (".env*", "local.settings.json") for f in top.glob(pattern) if f.is_file()]:
        if not git("ls-files", "--", file.name, cwd=top):
            out[file.name] = f"not in git, changed on this machine {datetime.datetime.fromtimestamp(file.stat().st_mtime):%Y-%m-%d %H:%M}"
    for block in (git("log", "-40", "--name-only", "--format=%x01%h %ad %s", DAY, cwd=top) or "").split("\x01")[1:]:
        head, *names = block.splitlines()
        for name in names:
            if SETTINGS.search(name):
                out.setdefault(name, clip(mask(clean(head)), 90))
    return [f"  {name}: {when}" for name, when in out.items()]


def show_place(top, b, changed):
    """One place with the lines around it. `changed` holds the files with uncommitted changes, or is None outside a repository."""
    text, marks, full, quoted = read_text(top / b["file"], 5_000_000), sorted(b["marks"]), Path(b["path"]), b["code"]
    rows, safe = (text or "").removesuffix("\n").split("\n"), mask(text or "", True).split("\n")  # Not splitlines(), which also counts a line at a form feed
    say(f"== {b['file']}:{', '.join(map(str, marks))}", "   (This file cannot be shown.)" if text is None else "")
    if full.is_absolute() and full.is_file() and within(full, top) is None:
        equal = full.stat().st_size == (top / b["file"]).stat().st_size and full.read_bytes() == (top / b["file"]).read_bytes()
        say(f"   LOOK: the program that failed ran from {slash(full)}. That file {'is the same as' if equal else 'differs from'} the one here."
            + ("" if equal else " Compare the two copies."))
    elif INSTALLED.match(slash(b["path"])) and within(full, top) is None:
        say(f"   LOOK: an installed copy failed ({slash(b['path'])}), not this file. Check that it has the same version.")
    if text is not None and (marks[-1] > len(rows) or quoted and squash(quoted) not in squash(rows[b["first"] - 1])):
        hits = [n for n, row in enumerate(rows, 1) if quoted and squash(quoted) in squash(row)]
        marks = hits if len(hits) == 1 else marks
        there = f"There the line reads: {clip(mask(quoted), 120)}" if quoted else f"Here it has only {len(rows)} lines."
        say(f"   The line has moved since then, from {b['first']} to {hits[0]}." if len(hits) == 1 else
            "   LOOK: the error comes from another version of this file. " + there)
    first, last = max(marks[0] - 3, 1), min(marks[-1] + 3, len(rows))
    say(*(f"{'>' if n in marks else ' '}{n:>5} | {mask(clean(safe[n - 1]))[:200]}".rstrip() for n in range(first, last + 1)))
    if changed is not None and first <= last:
        say("   Last changes here: " + ("\n                      ".join(touched(top, b["file"], first, last, b["file"] in changed)) or "none, this file is not in git"))


def cmd_trace(a):
    repo, cut = root(), False
    top = (repo or Path.cwd()).resolve()
    try:
        if a.file == "-":
            data = b"" if sys.stdin.isatty() else sys.stdin.buffer.read()
        else:
            with open(a.file, "rb") as f:
                cut = os.path.getsize(a.file) > 5_000_000
                f.seek(os.path.getsize(a.file) - 5_000_000) if cut else None
                data = f.read().split(b"\n", 1)[-1] if cut else f.read()
    except OSError as e:
        sys.exit(f"{a.file} could not be read: {e.strerror or e}")
    text = clean(decode(data)[0] or "")
    if not text.strip():
        say("This is not a text." if data.strip() else "NO TEXT was given. Name a file with the error text, or send the text to standard input.")
        return 3
    by_name, shown, other, unsure = project_files(top, repo), [], [], []
    for path, line, code in places(text):
        found = locate(path, code, by_name, top)
        if len(found) != 1:
            (unsure if found else other).append((path, line, found))
            continue
        block = next((b for b in shown if b["file"] == found[0] and any(abs(n - line) <= 3 for n in b["marks"])), None)
        if block:
            block["marks"].add(line)
        else:
            shown.append({"file": found[0], "marks": {line}, "first": line, "code": code, "path": path})
    errors = [told(f, 300) for f in faults(text, 1) if f[2]]
    changed = [n for n in (git("diff", "--name-only", "-z", "HEAD", cwd=top) or "").split("\0") if n] if repo else None
    say("Only the last 5 MB of this file were read." if cut else "", "ERROR: " + "\n       ".join(errors[:4]) + more(errors, 4) if errors else "",
        f"PLACES IN THIS PROJECT ({len(shown)}), the innermost first" if shown else "NO PLACE of this project was found in the text.")
    for b in shown[:6]:
        show_place(top, b, changed)
    say("AND ALSO: " + ", ".join(f"{b['file']}:{b['first']}" for b in shown[6:26]) + more(shown, 26)) if len(shown) > 6 else None
    for path, line, found in unsure[:5]:
        say(f"UNSURE: {path}:{line} can be {', '.join(found[:4])}" + more(found, 4))
    if other:
        say("NOT FOUND HERE: " + ", ".join(dict.fromkeys("/".join(slash(p).split("/")[-2:]) for p, _, _ in other[:8])) + more(other, 8))
    settings = lately(top, changed) if repo else []
    if settings:
        say("SETTINGS AND PACKAGES THAT CHANGED LATELY (a lead, no proof)", *settings[:6], " " + more(settings, 6) if len(settings) > 6 else "")
    return 0 if shown else 3


# ---------- guess ----------

STOP = """STOP: {} guesses in a row were wrong, so the picture behind them is wrong. No further one of the same kind. Question the picture first:
- shared state: who else writes this value (cache, global, file, another process)?
- wrong layer: is the value already wrong when it comes in from the layer before?
- wrong copy: is the program that runs the one you read (version, folder, build, container)?
- wrong input: is the data the same as where the fault shows?
Then tell the user what is certain and what is not, before the next guess."""


def alike(a, b):
    x, y = (set(re.findall(r"\w{3,}", t.lower())) for t in (a, b))
    return len(x & y) / max(len(x | y), 1) > 0.8


def cmd_guess(a):
    where = notebook()
    rows, results = notes(where, "guess", "result"), {}
    guesses = [r for r in rows if r["what"] == "guess"]
    for r in rows:
        if r["what"] == "result":
            results.pop(r["of"], None)  # The last word about a guess counts, in the order of the last words
            results[r["of"]] = r
    state, short = lambda n: results.get(n, {}).get("state", "open"), lambda text: clip(mask(clean(text or "")), 500)
    if a.do == "add":
        text = short(" ".join(a.text))
        twin = next((n for n, g in enumerate(guesses, 1) if alike(g["text"], text) and state(n) != "confirmed"), None)
        if twin:
            say(f"ALREADY THERE as guess {twin}, {state(twin)}: {guesses[twin - 1]['text']}", f"Because: {results[twin]['because']}" if twin in results else "",
                "If yours is different, say what is different.")
            return 1
        note(where, what="guess", text=text, predicts=short(a.predicts))
        guesses = notes(where, "guess")  # Read again, because helpers can add theirs at the same time
        own = max((n for n, g in enumerate(guesses, 1) if g["text"] == text), default=len(guesses) + 1)
        waiting = [str(n) for n in range(1, len(guesses) + 1) if n != own and state(n) == "open"]
        say(f"Guess {own} noted." + ("" if a.predicts else " It predicts nothing yet, so no test can reject it. Say what you will see if it is true."),
            f"Still open: {', '.join(waiting)}. Test one at a time." if waiting else "")
    elif a.do == "result":
        if not 0 < a.number <= len(guesses):
            sys.exit(f"There is no guess {a.number}. See: guess list")
        row = {"of": a.number, "state": a.state, "because": short(a.because)}
        note(where, what="result", **row)
        results.pop(a.number, None)
        results[a.number] = row
        say(f"Guess {a.number} is {a.state}: {guesses[a.number - 1]['text']}", "" if a.state == "rejected" else
            "Confirmed means that you saw both: with this cause the fault shows, without it the fault is gone. If you saw only one of them, it is still a guess.")
    elif a.do == "clear":
        try:
            patient(lambda: os.replace(where / "log.jsonl", where / "log.old.jsonl"))
            say(f"Put aside: {len(guesses)} guesses and all results, in {slash(where / 'log.old.jsonl')}")
        except FileNotFoundError:
            say("There was nothing to clear.")
        except OSError as e:
            sys.exit(f"Not cleared: {slash(where / 'log.jsonl')} could not be put aside, {e.strerror or e}")
        return 0
    else:
        runs = notes(where, "repeat", "search")
        if not guesses and not runs:
            say("Nothing is noted for this project yet.")
            return 3
        say(f"NOTED since {min(r['time'] for r in guesses + runs)}. If this is about another fault, start afresh: guess clear")
        for n, g in enumerate(guesses, 1):
            say(f"{n} {state(n)}: {g['text']}", f"   predicts: {g['predicts']}" if g["predicts"] else "", f"   because: {results[n]['because']}" if n in results else "")
        for r in runs[-8:]:
            say(f"{r['time']} {r['command']}", *([f"   failed in {r['failed']} of {r['runs']} runs"] + ["   " + f for f in r["faults"]] if r["what"] == "repeat" else
                                                 ["   the search found " + "; ".join(r["found"])]))
    wrong = next((i for i, r in enumerate(reversed(list(results.values()))) if r["state"] != "rejected"), len(results))
    if wrong >= 3:
        say(STOP.format(wrong))
    return 0


def halt(*_):
    for one in SIGNALS:
        signal.signal(one, lambda *_: None)  # Some tools send it twice, and the second must not disturb the cleaning up
    raise KeyboardInterrupt


def main():
    setup()
    for one in SIGNALS:  # A tool that runs out of time asks nicely first: then the result so far is still told
        if signal.getsignal(one) != signal.SIG_IGN:  # nohup and the like want it to go on
            signal.signal(one, halt)
    argv = sys.argv[1:]
    cut = argv.index("--") if "--" in argv and argv[0] in ("repeat", "search") else len(argv)
    command = argv[cut + 1:]
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="what", required=True)
    s, t = sub.add_parser("repeat"), sub.add_parser("search")
    s.add_argument("times", type=int, help="how many runs")
    s.add_argument("--until-fail", action="store_true", help="stop at the first failure")
    t.add_argument("--good", required=True, help="a version that still worked")
    t.add_argument("--bad", default="HEAD", help="a version with the fault")
    t.add_argument("--input", action="append", default=[], help="a file or folder that every version gets as it is now. Can be given several times")
    for x in (s, t):
        x.add_argument("--timeout", type=float, default=900, help="seconds for one run")
    s = sub.add_parser("trace")
    s.add_argument("file", nargs="?", default="-", help="a file with the error text, or - for standard input")
    g = sub.add_parser("guess").add_subparsers(dest="do", required=True)
    s = g.add_parser("add")
    s.add_argument("text", nargs="+")
    s.add_argument("--predicts", help="what you will see if it is true")
    s = g.add_parser("result")
    s.add_argument("number", type=int)
    s.add_argument("state", choices=("confirmed", "rejected"))
    s.add_argument("--because", required=True, help="what you saw")
    g.add_parser("list")
    g.add_parser("clear")
    a = p.parse_args(argv[:cut])
    if a.what in ("repeat", "search"):
        if not command:
            p.error("put the command after --, for example: repeat 20 -- npm test")
        if a.timeout <= 0 or a.what == "repeat" and a.times < 1:
            p.error("the number of runs and the time limit must be above 0")
    try:
        return cmd_repeat(a, command) if a.what == "repeat" else cmd_search(a, command) if a.what == "search" else {"trace": cmd_trace, "guess": cmd_guess}[a.what](a)
    except KeyboardInterrupt:
        say("Stopped from outside, before there was a result.")
        return 3


if __name__ == "__main__":
    start(main)
