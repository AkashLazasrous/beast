#!/usr/bin/env python3
"""Helper for code review. Reads only. Standard library, no network.

scope          what is under review: every changed file, also untracked ones, with true line numbers,
               and the unchanged code that uses what changed
check FILE     check a list of findings (JSON) against the code and print the report
"""
import sys
sys.dont_write_bytecode = True
import argparse, json, os, re
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # With PYTHONSAFEPATH=1 Python does not look here by itself
from shared import (EMPTY_TREE, WORDS_NOT_NAMES, changed_files, clean, clip, decode, find_base, git, kind_of, mask, names_in, piped, read_text, root, secrets, setup, slash,
                    start)

ORDER = ("critical", "high", "medium", "low")
KEYWORDS = set("for while switch catch return function constructor using lock foreach when else try new await typeof sizeof elif except with print main".split())
PAST = re.compile(r"(?:^|/)(?:change(?:s|log)|history|news|releases?)\b|(?:^|/)(?:adr|decisions)/", re.I)  # Texts that rightly name what is gone
SETTINGS = re.compile(r"\.(?:json|ya?ml|env|ini|toml|properties|config)$", re.I)


# ---------- scope ----------

def version(top, path, how):
    """The text of a file as it is under review: staged, in a commit, or in the working tree."""
    if how.get("cached") or how.get("end"):
        data = git("show", f"{how.get('end', '')}:{path}", cwd=top, raw=True)
        return decode(data)[0] if data is not None else None
    return read_text(Path(top) / path)


def rows_of(text):
    """Lines as git counts them. splitlines() would also cut at a form feed."""
    rows = [row.rstrip("\r") for row in text.split("\n")]
    return rows[:-1] if rows[-1] == "" else rows


def start_of(a, top):
    """Returns (start commit, arguments for changed_files, the words that describe it)."""
    head = (git("rev-parse", "--verify", "--quiet", "HEAD", cwd=top) or "").strip()
    commit_of = lambda ref: (git("rev-parse", "--verify", "--quiet", ref + "^{commit}", cwd=top) or "").strip()
    if not head:
        return EMPTY_TREE, {"cached": True} if a.staged else {}, "everything" + " that is staged" * a.staged + ", because the repository has no commit yet"
    if a.commit:
        end = commit_of(a.commit)
        if not end:
            sys.exit(f"This commit was not found: {a.commit}")
        parent = commit_of(end + "~1") or EMPTY_TREE
        return parent, {"end": end}, f"commit {end[:8]} alone"
    if a.staged:
        return head, {"cached": True}, "staged changes alone"
    if a.working:
        return head, {}, "uncommitted work alone: staged, unstaged and untracked"
    if a.base:
        ref, why = a.base, "as you asked"
        if not commit_of(ref):
            sys.exit(f"This base was not found: {ref}. Fetch it first, or name another.")
    else:
        ref, why = find_base(top)
    if not ref and git("status", "--porcelain", cwd=top):
        return head, {}, f"uncommitted work alone: staged, unstaged and untracked ({why})"
    if not ref:
        return (commit_of("HEAD~1") or EMPTY_TREE), {}, f"the last commit ({why})"
    start = (git("merge-base", ref, "HEAD", cwd=top) or "").strip()
    if not start:
        sys.exit(f"{ref} and this work have no common commit.")
    return start, {}, f"everything that {ref} does not have, uncommitted and untracked files included ({ref}: {why})"


def pieces(top, start, how, file):
    """(sign, line number, text) for every line of one file, the unchanged ones too. A line that was taken away has the number of the one that stands there now.
    Nothing comes back for a file over 20 MB."""
    here = top / file["path"]
    if not how and here.is_file() and here.stat().st_size > 20_000_000:
        return []
    if file["untracked"]:
        return [("+", n, row) for n, row in enumerate(rows_of(read_text(here) or ""), 1)]
    where = ["--cached", start] if how.get("cached") else [start] + ([how["end"]] if how.get("end") else [])
    text = git("--literal-pathspecs", "-c", "core.bigFileThreshold=20m", "diff", "--no-color", "--no-ext-diff", "--no-textconv", "-M", "-U1000000", *where, "--",
               *filter(None, (file["old"], file["path"])), cwd=top) or ""
    out, n, inside = [], 0, False
    for row in text.split("\n")[:-1]:
        sign, hunk = row[:1] or " ", re.match(r"@@ -\S+ \+(\d+)", row)
        if hunk:
            n, inside = int(hunk[1]), True
        elif sign == "d":  # diff --git
            inside = False
        elif inside and sign != "\\":
            out.append((sign, n, row[1:].rstrip("\r")))
            n += sign != "-"
    return out


def hidden(rows):
    """The same lines without what lies inside a private key. Only its first line shows what it is, so it is looked for in the whole file."""
    whole = "\n".join(clean(text) for _, _, text in rows)
    if "PRIVATE KEY-----" not in whole:
        return rows
    return [(sign, n, text if "[hidden: " in line else line) for (sign, n, text), line in zip(rows, mask(whole, True).split("\n"))]


def nearby(rows, context):
    """The changed lines and some around them, with None where others are left out."""
    out, after = [], 0
    for i, (sign, _, _) in enumerate(rows):
        if sign != " ":
            first = max(i - context, after)
            out += [None] * bool(out and first > after) + rows[first:i + context + 1]
            after = i + context + 1
    return out


def defines(path, line):
    """Names that a line gives to the rest of the project, so no local variable and nothing in a lock file. Everyday ones such as config or export count in code alone."""
    settings = SETTINGS.search(path)
    if re.match(r"\s+(?:const|let|var)\b", line) or settings and kind_of(path) == "generated":
        return []
    return [n for n in names_in(path, line, not settings) if n not in KEYWORDS]


def used(name, line):
    """True if a line with this name uses it. An everyday word counts only where it is called, imported or read from something."""
    return name.lower() not in WORDS_NOT_NAMES or bool(re.search(
        rf"(?:\.|->|::)\s{{0,3}}{name}\b|\b{name}\s{{0,3}}\(|^\s*(?:import|from|export|using|use|include)\b.{{0,300}}\b{name}\b|\brequire\(", line))


def around(path, lines, numbers):
    """Names of the functions or classes in which these lines lie: the nearest definition above with less indentation."""
    indent = lambda text: len(text.expandtabs(4)) - len(text.expandtabs(4).lstrip())
    found, done = {}, set()
    for n in numbers:
        row = next((i for i in range(min(n, len(lines)) - 1, -1, -1) if lines[i].strip()), None)
        if row is None:
            continue
        depth = indent(lines[row])
        for i in range(row - 1, max(row - 1500, -1), -1):
            if i in done and depth > indent(lines[i]):
                break
            if lines[i].strip() and indent(lines[i]) < depth:
                names = list(names_in(path, lines[i])) or ([] if lines[i][:1].isspace() else defines(path, lines[i]))
                if names:
                    found.setdefault(names[0], i + 1)
                    done.add(i)
                    break
                depth = indent(lines[i])
    return found


def uses(top, how, name, papers=None):
    """(path, line number, text) for every place where a name stands in the version under review. Places in documents go into the list papers."""
    end, found = how.get("end"), []
    place = ["--cached"] if how.get("cached") else [] if end else ["--untracked"]
    out = git("grep", "--no-color", "-n", "-I", "-w", "-F", *place, "-e", name, *([end] if end else []), cwd=top, timeout=20) or ""
    for row in out.split("\n"):
        m = re.match(r"(.+?):(\d+):(.*)", row[len(end) + 1:] if end else row)
        if m and papers is not None and kind_of(m[1]) == "docs" and name.lower() not in WORDS_NOT_NAMES and not PAST.search(m[1]):
            papers.append((m[1], int(m[2]), m[3]))
        if m and kind_of(m[1]) not in ("generated", "docs") and used(name, m[3]):
            found.append((m[1], int(m[2]), m[3]))
    return found


def cmd_scope(a):
    top = root()
    if not top:
        sys.exit("This is not a git repository. Read the files directly, and say that there was no earlier version to compare with.")
    start, how, words = start_of(a, top)
    files = changed_files(top, start, **how)
    if files is None:
        sys.exit("git could not compare the versions.")
    wanted = [slash(os.path.relpath(Path(p).resolve(), Path(top).resolve())) for p in a.paths]
    picked = [f for f in files if not wanted or any(f["path"] == w or f["path"].startswith(w.rstrip("/") + "/") or w == "." for w in wanted)]
    print(f"UNDER REVIEW: {words}")
    if not picked:
        print("No change found" + (" in the files you named." if files else ".") + " Other choices: --base BRANCH, --commit ID, --working, --staged")
        return 3
    size = {k: [f for f in picked if kind_of(f["path"]) == k] for k in ("code", "test", "docs", "generated")}
    print(f"FILES ({len(picked)}, +{sum(f['added'] for f in picked)} -{sum(f['removed'] for f in picked)})")
    for f in picked:
        notes = [n for n, yes in (("untracked", f["untracked"]), ("binary", f["binary"]), ("generated", kind_of(f["path"]) == "generated"), ("test", kind_of(f["path"]) == "test")) if yes]
        old = f"{f['old']} -> " if f["old"] else ""
        print(clean(f"  {f['status']} {old}{f['path']}  +{f['added']} -{f['removed']}" + (f"  ({', '.join(notes)})" if notes else "")))
    if size["code"] and not size["test"]:
        print("  No test changed with this code.")
    altered = [f for f in size["test"] if f["removed"] and f["status"] in ("M", "R", "D")] if size["code"] else []
    if altered:
        print("OLD TESTS THAT WERE CHANGED OR REMOVED. What did the old version promise, and does the new code still keep it?")
        for f in altered[:8]:
            print(clean(f"  git show {start[:12]}:{f['old'] or f['path']}"))
    shown, long, made, deleted, budget = [], [], [], [], a.max_lines
    gone, new, inside, leaks = {}, {}, {}, []
    for f in size["code"] + size["test"] + size["docs"] + size["generated"]:
        if f["binary"]:
            continue
        rows, places = pieces(top, start, how, f), set()
        for sign, n, text in rows:
            if sign == " " or not text.strip():
                continue
            places.add(n)
            if sign == "-":
                for name in defines(f["old"] or f["path"], text):
                    gone.setdefault(name, (f["path"], text.strip()))
            else:
                for name in defines(f["path"], text):
                    new.setdefault(name, []).append(text.strip())
                leaks += [f"{f['path']}:{n}  {kind}{'' if sure else ', judged by the name beside it'}" for _, _, kind, sure in secrets(text)]
        if f["status"] in ("M", "R") and kind_of(f["path"]) == "code":
            for name, line in around(f["path"], [text for sign, _, text in rows if sign != "-"], sorted(places)[:400]).items():
                inside.setdefault(name, (f["path"], line))
        rows = nearby(hidden(rows), a.context)
        cost = len(rows) + 2
        if f["status"] == "D":
            deleted.append(f)
        elif kind_of(f["path"]) == "generated" and not wanted:
            made.append(f)
        elif shown and cost > budget or not rows and f["added"] + f["removed"]:
            long.append(f)
        else:
            budget -= cost
            shown.append((f, rows))
    if leaks:
        print("POSSIBLE SECRETS IN ADDED LINES (the values are hidden)")
        for row in leaks[:20] + [f"and {len(leaks) - 20} more"] * (len(leaks) > 20):
            print(clean("  " + row))
    if not wanted:
        linked(top, how, gone, new, inside, {f["path"] for f in files} | {f["old"] for f in files if f["old"]})
    print("CHANGES (the numbers are lines of the new file, + is added, - is removed)")
    for f, rows in shown:
        print(clean(f"== {f['path']}"))
        for row in rows:
            print("     ..." if row is None else f"{'' if row[0] == '-' else row[1]:>5} {row[0]} {mask(clean(row[2]))[:500]}".rstrip())
    again = "scope " + "".join(f"--{k} {'' if v is True else v + ' '}" for k, v in vars(a).items() if v and k in ("base", "commit", "staged", "working"))
    if long:
        print(f"NOT SHOWN, because the change is long. Read these with: {again}PATH")
        for f in long:
            print(clean(f"  {f['path']}  +{f['added']} -{f['removed']}"))
    for group, why, how_to in ((made, "it looks generated or supplied", f"Read what somebody may have changed by hand with: {again}PATH"),
                               (deleted, "it is gone", f"Read the old version with: git show {start[:12]}:PATH")):
        if group:
            names = ", ".join(f["path"] for f in group[:12]) + f" and {len(group) - 12} more" * (len(group) > 12)
            print(clean(f"NOT SHOWN, because {why}: {names}. {how_to}"))
    return 0


def linked(top, how, gone, new, inside, changed):
    """Code outside the change that uses names which the change removed or altered."""
    missing, altered, common, told = [], [], [], []
    lost = sorted(((name, path) for name, (path, line) in gone.items() if line not in new.get(name, ())), key=lambda item: item[0].lower() in WORDS_NOT_NAMES)
    parts = [(name, path) for name, (path, _) in inside.items() if name not in new and name not in gone]
    for name, path, removed in [(name, path, name not in new) for name, path in lost[:60]] + [(name, path, False) for name, path in parts[:60]]:
        papers = []
        found = uses(top, how, name, papers if removed else None)
        told.append((name, papers, ""))
        if not removed:
            altered.append((f"{name} (in {path})", [u for u in found if u[0] not in changed], ""))
            continue
        homes = sorted({p for p, _, line in found if name in defines(p, line)})  # A file with a definition of its own does not need the one that is gone
        found = [u for u in found if u[0] not in homes]
        if len(homes) > 3 and found:
            common.append(name)
        elif not (homes and SETTINGS.search(path)):
            missing.append((f"{name} (was in {path})", found, f". Also defined in {', '.join(homes)}, so look which one is meant" * bool(homes)))
    for title, most, rows in (("REMOVED OR RENAMED, BUT STILL USED", 15, sorted(missing, key=lambda row: len(row[2]))),
                              ("REMOVED OR RENAMED, BUT A DOCUMENT STILL NAMES IT", 10, told),
                              ("CHANGED, AND USED BY CODE OUTSIDE THIS CHANGE (read these places too)", 20, altered)):
        rows = [row for row in rows if row[1]]
        if rows:
            print(title)
        for name, found, note in rows[:most]:
            print(clean(mask(f"  {name}: {', '.join(f'{p}:{n}' for p, n, _ in found[:4])}" + f" and {len(found) - 4} more" * (len(found) > 4) + note)))
        if len(rows) > most:
            print(f"  and {len(rows) - most} more names")
    if common:
        print(clean(f"REMOVED HERE, BUT MANY FILES DEFINE SUCH A NAME, so its uses are not listed: {', '.join(common[:20])}"))
    if len(lost) > 60 or len(parts) > 60:
        print("  (more names changed than were looked up)")


# ---------- check ----------

squash = lambda text: re.sub(r"\s+", "", str(text))
RUN = re.compile(r"\b(?:ran|run|reproduced|executed|test|output)\b|`[^`]{3,}`", re.I)
NOT_RUN = re.compile(
    r"(?:`[^`]{0,300}`\s(?:(?:was|were|is|are|has|have|had|could|can|would|will|did)\s){0,3}|(?:\b(?!(?:ran|reproduced|executed)\b)\w{1,30}\s){0,3}?)"
    r"(?:(?<!\bdoes )(?<!\bdo )\bnot|\b(?!do(?:es)?n)\w{1,9}n['’]t|\b(?:never|no|nobody|cannot|without|unable|failed(?=\sto\b)|nothing))\s"
    r"(?:(?:be|been|have|has|was|were|yet|to|it|this|that|any|a|the|able|possible|way|actually|really|even|get(?:\s`[^`]{0,300}`)?)\s){0,5}"
    r"(?:ran|run|running|reproduced?|executed?|tests?|tested)\b(?:`[^`]{0,300}`|[^.,;:`]){0,300}", re.I)


def was_run(text):
    """True if a text says that something was run. 'I could not run `pytest` here' says the opposite, '`node a.js` prints 3 and no test covers it' does not."""
    return bool(RUN.search(NOT_RUN.sub(" ", text)))


def finder(top, how, renamed, gone=frozenset(), read=None):
    """A function that takes a text and gives every FILE:LINE in it that is there, as (path, line), and every one that is not. `gone` are files that the change
    took away, and `read` knows their old text."""
    listed = git("ls-tree", "-r", "-z", "--name-only", how["end"], cwd=top) if how.get("end") else \
        git("ls-files", "-z", "--cached", *([] if how.get("cached") else ["--others", "--exclude-standard"]), cwd=top)
    known, last = set((listed or "").split("\0")) - {""} | gone, lambda name: name.rsplit("/", 1)[-1]
    read = read or (lambda path: version(top, path, how))
    short, endings = {last(name) for name in known}, {os.path.splitext(name)[1].lower() for name in known}

    def meant(name):
        """The files that a name can mean: a path, a name without its folders, or the same file in a copy of the project."""
        name = renamed.get(name, name)
        if name in known or name and os.path.isfile(os.path.join(top, name)):
            return [name]
        return [p for p in known if p.endswith("/" + name) or name.startswith("/") and name.endswith("/" + p)] if last(name) in short else []

    def look(text):
        there, missing, text = [], [], re.sub(r"\w+://\S+", " ", str(text)[:3000])
        for m in re.finditer(r"([^\n:]{1,300}?)(:\s?(?:L|lines?\s)?|#L|,?\s\(?lines?\s)(\d{1,7})", text):
            # 'read src/my file.py' is tried as a whole, then without its first word, and so on
            names = [re.sub(r"^\./", "", slash(m[1][begin.start():]).strip(" \t`\"'")) for begin in re.finditer(r"^|(?<=[\s(\[<\"'`,;=])", m[1])]
            fits = next(filter(None, map(meant, names)), [])
            path = next((p for p in fits if 0 < int(m[3]) <= len(rows_of((read(p) if p in known else read_text(Path(top) / p)) or ""))), None)
            loose = m[2] == ": "  # 'ran try.py: 95 instead of 90' and 'bill.py: 3 callers' name no line
            if path and not (loose and re.match(r"[.,]?\d|\s+\w", text[m.end():])):
                there.append((path, int(m[3])))
            elif loose or path:
                continue
            elif fits or re.search(r"[\w)\]]\.[A-Za-z]\w{0,9}$", names[-1]) and ("/" in names[-1] or not known or os.path.splitext(names[-1])[1].lower() in endings):
                missing.append(f"{names[-1]}:{m[3]}")
        return there, missing
    return look


def locate(rows, line, quote):
    """The first and the last line of the quoted code, or None and the reason. Rows are (number, text).
    A wrong number is corrected if the code stands in one place or close by."""
    wanted, rows = [q for q in quote.split("\n") if squash(q)], [(n, text) for n, text in rows if squash(text)]
    if not wanted or not re.search(r"\w{3}", quote):
        return None, "it needs the exact code it is about, with words in it"
    for strip in (False, True):  # Second try without the number and the sign that the scope or a diff puts before each line
        want = [squash(re.sub(r"^\s*\d{1,7} [ +-] |^\s?[+-]", "", q) if strip else q) for q in wanted]
        for have in ([squash(x) for _, x in rows], [squash(mask(clean(x))) for _, x in rows]):  # A quote may carry a hidden secret, as the scope printed it
            hits = [i for i in range(len(have) - len(want) + 1) if all(w in have[i + j] for j, w in enumerate(want))]
            if hits:
                near = min(hits, key=lambda i: abs(rows[i][0] - line))
                if len(hits) > 1 and abs(rows[near][0] - line) > 3:
                    return None, f"the quoted code stands in {len(hits)} places, and the line number fits none of them"
                return (rows[near][0], rows[near + len(want) - 1][0]), ""
    return None, "the quoted code is not in the file"


def alike(a, b):
    words = lambda t: set(re.findall(r"[a-z]{4,}", str(t).lower()))
    x, y = words(a), words(b)
    return len(x & y) / max(min(len(x), len(y)), 1) > 0.6


def cmd_check(a):
    top = root() or Path.cwd()
    text = piped() if a.file == "-" else read_text(a.file)
    if text is None:
        sys.exit(f"The file could not be read: {a.file}")
    try:
        data = json.loads(text.lstrip("\ufeff"))
    except ValueError as e:
        sys.exit(f"The findings are not valid JSON: {e}")
    data = data.get("findings") if isinstance(data, dict) else data
    if not isinstance(data, list):
        sys.exit("Expected a list of findings.")
    files, changed, touched, how, words, renamed, start = {}, {}, set(), {}, "", {}, ""  # Lines that changed, and names that the change removed or altered
    if not a.no_scope and root():
        start, how, words = start_of(a, top)
        files = changed_files(top, start, **how)
        if files is None:
            sys.exit("git could not compare the versions.")
        files = {f["path"]: f for f in files}
        for path, f in files.items():
            rows = [] if f["binary"] else pieces(top, start, how, f)
            touched |= {name for sign, _, text in rows if sign == "-" for name in defines(f["old"] or path, text)}
            # What was taken away stood between two lines, and both show the place
            changed[path] = None if f["binary"] or f["status"] == "D" else {k for sign, n, _ in rows if sign != " " for k in range(n - (sign == "-"), n + 1)}
            if f["old"]:
                renamed[f["old"]] = path
    gone = {path for path, f in files.items() if f["status"] == "D"}
    read = lambda path: decode(git("show", f"{start}:{path}", cwd=top, raw=True) or b"")[0] if path in gone else version(top, path, how)
    look = finder(top, how, renamed, gone, read)
    good, refused, unproven = [], [], []
    for number, f in enumerate(data, 1):
        label = f"#{number}"
        if not isinstance(f, dict):
            refused.append((label, "not a finding"))
            continue
        path = slash(str(f.get("file") or "")).strip()
        path = path[2:] if path.startswith("./") else path
        path = renamed.get(path, path)
        problem, when, checked = (clip(f.get(k) or "", 700) for k in ("problem", "when", "checked"))
        label += f" {path}: {clip(problem, 70)}"
        severity = str(f.get("severity") or "").lower().strip()
        if severity not in ORDER:
            refused.append((label, "severity must be one of " + ", ".join(ORDER)))
            continue
        if not problem or not when:
            refused.append((label, "it needs a problem, and when it goes wrong"))
            continue
        full = Path(top) / path
        try:
            inside = bool(path) and Path(os.path.realpath(full)).is_relative_to(os.path.realpath(top))
        except (OSError, ValueError):
            inside = False
        source = read(path) if inside else None
        if source is None:
            there = inside and os.path.exists(full)
            refused.append((label, "this file cannot be read as text, or is not in the version under review" if there else "this file does not exist"))
            continue
        if path not in changed and git("check-ignore", "-q", "--", path, cwd=top) is not None:
            refused.append((label, "git ignores this file, so it is not part of the project"))
            continue
        try:
            line = int(f.get("line") or 0)
        except (TypeError, ValueError):
            line = 0
        rows, quote = rows_of(source), str(f.get("code") or "")
        span, why = locate(enumerate(rows, 1), line, quote)
        if not span and changed.get(path):  # The code of a finding can be what the change took away
            span = locate([(n, text) for _, n, text in pieces(top, start, how, files[path])], line, quote)[0]
        if not span:
            refused.append((label, why))
            continue
        at, end = span
        there, missing = look(checked)
        proven = bool(there or was_run(checked))
        entry = {"severity": severity, "path": path, "line": at, "end": end, "moved": at != line and line > 0, "problem": problem, "when": when, "gone": path in gone,
                 "checked": checked, "fix": clip(f.get("fix") or "", 700)}
        # A fault in a line that did not change belongs to the change if it uses a name that changed, or if the finding names the changed line behind it
        touches = lambda name, first, last: name in changed and (changed[name] is None or any(n in changed[name] for n in range(first, last + 1)))
        text = "\n".join(rows[at - 1:end])
        entry["old"] = bool(changed) and not (touches(path, at - 3, end + 3) or any(touches(name, n, n) for name, n in look(f.get("cause") or "")[0])
                                              or any(used(name, text) for name in touched & set(re.findall(r"[\w-]+", text))))
        same = [g for g in (good if proven else good + unproven) if g["path"] == path and g["line"] <= end and at <= g["end"]]
        twin = next((g for g in same if g["line"] == at and alike(g["problem"], problem)), None)
        if missing:
            refused.append((label, "its proof points to a place that does not exist: " + ", ".join(missing)))
        elif twin:
            twin["severity"] = min(twin["severity"], severity, key=ORDER.index)
            refused.append((label, f"the same as the finding at {path}:{at}"))
        elif same and proven:  # Two remarks on the same lines become one finding, and nothing is lost
            same[0]["severity"] = min(same[0]["severity"], severity, key=ORDER.index)
            same[0]["problem"] += f" Also: {problem} (when: {when})" + (f" Its fix: {entry['fix']}" if entry["fix"] else "")
            refused.append((label, f"joined with the finding at {path}:{same[0]['line']}, which stands on the same lines"))
        else:
            if proven:  # The same remark without a proof is settled now
                unproven = [g for g in unproven if g["path"] != path or g["line"] != at or not alike(g["problem"], problem)]
            (good if proven else unproven).append(entry)
    good.sort(key=lambda g: (g["old"], ORDER.index(g["severity"]), g["path"], g["line"]))
    now, older = [g for g in good if not g["old"]], [g for g in good if g["old"]]
    tally = ", ".join(f"{sum(g['severity'] == s for g in now)} {s}" for s in ORDER if any(g["severity"] == s for g in now))
    print(clean(f"## Review: {len(now)} finding(s){' (' + tally + ')' if tally else ''}\n"))
    if words:
        print(clean(f"Under review: {words}, {len(changed)} file(s).\n"))
    if not now:
        print("No proven fault in this change.\n" if files or not words else "There is no change here, so nothing was reviewed. "
              "Other choices: --base BRANCH, --commit ID, --working, --staged. What is not checked out needs a worktree.\n")
    for title, group in (("", now), ("### Already there before this change\n", older)):
        if group and title:
            print(title)
        for n, g in enumerate(group, 1):
            print(clean(f"{n}. **{g['severity']}** `{g['path']}:{g['line']}` {'(deleted) ' * g['gone']}{mask(g['problem'])}\n   - When: {mask(g['when'])}\n   - Checked: {mask(g['checked'])}" + (f"\n   - Fix: {mask(g['fix'])}" if g["fix"] else "")))
        if group:
            print()
    if unproven:
        print("### Not proven: check these before you act on them\n")
        for g in unproven:
            print(clean(f"- `{g['path']}:{g['line']}` {mask(g['problem'])} ({mask(g['when'])})"))
        print()
    if older:
        print("FOR YOU, not for the report: " + ", ".join(clean(f"{g['path']}:{g['line']}") for g in older) + " stands in code that this change did not touch, so it counts as older. "
              'If the change is what breaks it, add "cause": "FILE:LINE" with the changed line behind it and check again.')
    if refused:
        print(f"LEFT OUT ({len(refused)}; for you, not for the report)")
        for label, why in refused:
            print(clean(mask(f"- {label}: {why}")))
    moved = [g for g in good if g["moved"]]
    if moved:
        print("Line numbers corrected: " + ", ".join(f"{g['path']}:{g['line']}" for g in moved))
    return 1 if refused else 3 if words and not files else 0


def main():
    setup()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="what", required=True)
    for name in ("scope", "check"):
        s = sub.add_parser(name)
        one = s.add_mutually_exclusive_group()
        one.add_argument("--base", help="the branch or commit to compare with")
        one.add_argument("--staged", action="store_true")
        one.add_argument("--working", action="store_true", help="uncommitted work alone")
        one.add_argument("--commit", help="one commit alone")
        if name == "scope":
            s.add_argument("paths", nargs="*", help="only these files or folders")
            s.add_argument("--max-lines", type=int, default=1500)
            s.add_argument("--context", type=int, default=6)
        else:
            s.add_argument("file", help="JSON file with the findings, or - for standard input")
            s.add_argument("--no-scope", action="store_true", help="the review is not about a change")
    a = p.parse_args()
    return {"scope": cmd_scope, "check": cmd_check}[a.what](a)


if __name__ == "__main__":
    start(main)
