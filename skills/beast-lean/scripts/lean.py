#!/usr/bin/env python3
"""Shows what a change really added, and what it took away. Reads only. Standard library, no network.

find WORDS     is there already something here that does this? Searches names and packages of this project
measure        lines, files and packages that the change added, names used once or never, code that was already
               there, and checks or error handling that the change removed
later [FOLDER]   what was postponed: `shortcut: limit, when to come back`, TODO, FIXME and HACK in comments, with their age
copies [FOLDER]  equal passages that stand in several places of the project, the largest first
"""
import sys
sys.dont_write_bytecode = True
import argparse, array, bisect, collections, concurrent.futures, io, itertools, json, os, re, time, tokenize
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # With PYTHONSAFEPATH=1 Python does not look here by itself
from shared import DOCS, SKIP_DIRS, changed_files, clean, clip, find_base, git, kind_of, mask, names_in, read_text, root, setup, slash, start

EMPTY = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
COMMENT = re.compile(r"^\s*(?:#(?!!|include|define|if|endif|region|pragma)|//|/\*|\*(?:\s|/|$)|<!--|--\s|\"\"\"|''')")
SAFETY = [  # What a shorter version must not lose without saying so
    ("error handling", re.compile(r"\b(?:except|catch|finally|rescue|recover\(\)|raise|throw|throws|on ?error|\.catch\(|ErrorBoundary|if err != nil|unwrap_or|Result<)\b|\.catch\(")),
    ("input check", re.compile(r"\b(?:validat\w*|is_?valid|required|must be|assert|isinstance|typeof|instanceof|isNaN|is_?null_?or_?\w*|ArgumentNull\w*|ValueError|TypeError|schema|parse_?int|tryparse|zod|pydantic|joi|max_?length|min_?length|"
                               r"out of range|bounds)\b|\blen\([^()\n]{1,80}\)\s*[<>]|\.(?:length|count|size)(?:\(\))?\s*[<>]|\bif\s*\(?\s*(?:not\s+\w+|!\w+|\w+(?:\.\w+)*\s*(?:is None|==\s*(?:null|None|undefined|\"\"|'')|===\s*(?:null|undefined)|<=?\s*0))", re.I)),
    ("security check", re.compile(r"\b(?:auth\w*|permission\w*|is_?admin|role|csrf|sanitiz\w*|escape\w*|encod(?:e|er|ing)\w*(?!\s*[=:]|\(\s*(?:$|\)|[\"'](?:utf|ascii|latin)))|parameteri[sz]ed|hash\w*|verify_?signature|allow_?list|white_?list|rate_?limit\w*|encrypt\w*|decrypt\w*|secure|httponly|samesite)\b", re.I)),
    ("time limit, retry or clean-up", re.compile(r"\b(?:time_?out\w*|retr(?:y|ies)\w*|backoff|cancell?ation\w*|dispose\w*|using\s*\(|with\s+open|close\(\)|finally|rollback|transaction|lock\w*|mutex|semaphore)\b", re.I)),
    ("accessibility", re.compile(r"\baria-[a-z]+|\balt=|\brole=|<label|\btabindex|\blang=|prefers-reduced-motion", re.I)),
    ("log or alert", re.compile(r"\b(?:logger|logging|log)\s*\.\s*(?:error|warn\w*|exception|critical|log_?error|log_?warning)|\b(?:track_?exception|capture_?exception|LogError|LogWarning|LogCritical)\b", re.I)),
]
PACKAGES = [  # Files that name packages, and how a package looks in them
    (r"(^|/)requirements[\w.-]*\.(txt|in)$", re.compile(r"^\s*([A-Za-z0-9][\w.-]*)(?:\[[^\]]*\])?\s*(?:[<>=!~;@ ]|$)")),
    (r"\.(cs|fs|vb)proj$|(^|/)Directory\.Packages\.props$", re.compile(r"<Package(?:Reference|Version)\s+Include=\"([^\"]+)\"", re.I)),
    (r"(^|/)go\.mod$", re.compile(r"^\s*(?:require\s+)?([\w.-]+\.[a-z]+/[\w./-]+)\s+v\d(?!.*// indirect)")),
    (r"(^|/)pom\.xml$", re.compile(r"<artifactId>([^<]+)</artifactId>")),
    (r"(^|/)Gemfile$", re.compile(r"^\s*gem\s+[\"']([^\"']+)")),
    (r"\.gradle(\.kts)?$", re.compile(r"^\s*(?:implementation|api|compileOnly|runtimeOnly|testImplementation)[\s(]+[\"'][^:\"']+:([^:\"']+)")),
]
# Words that stand in any check, so they say nothing about which one it is
FRAME = set("if else elif not and or is in as try except catch finally raise throw throws new return exception error err ex null nil none undefined true false self this const let var await async".split())
TABLE = re.compile(r"\.(?:csv|tsv|jsonl|ndjson|po|srt)$", re.I)  # Data, in which a word such as "required" is no check
SPLIT = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")


def sources(top, repo=True):
    """Files that people wrote: all that git has, and new ones outside of the folders that tools fill."""
    filled = SKIP_DIRS - {"bin", "build"}  # In these two there are often scripts
    known, new = ((git("ls-files", "-z", *how, cwd=top) or "").split("\0") for how in (["--cached"], ["--others", "--exclude-standard"])) if repo else ([], [])
    for base, dirs, names in () if repo else os.walk(top):
        dirs[:] = sorted(d for d in dirs if d not in filled)
        new += [slash(os.path.relpath(os.path.join(base, n), top)) for n in names]
        if len(new) > 50_000:
            break
    return [p for p in dict.fromkeys(known + [n for n in new if not set(n.split("/")[:-1]) & filled]) if p and kind_of(p) != "generated"]


# ---------- find ----------

ALIKE = """read parse load get fetch open decode; write save store dump export serialize put persist; date day time timestamp calendar; convert format transform cast map; check validate verify ensure assert guard;
delete remove drop purge clear; create make build new add insert generate; send post publish notify mail emit; find search lookup query filter select match; count total sum tally aggregate; split chunk batch partition slice;
join merge combine concat; retry backoff repeat attempt; log trace record audit; mask hide redact sanitize escape; round truncate floor; sort order rank"""


def related(wanted):
    """Other words for the same thing, which count less than the word itself."""
    groups = [parts(line) for line in ALIKE.split(";")]
    return set().union(*(g for g in groups if g & wanted)) - wanted


def parts(name):
    out = set()
    for w in SPLIT.findall(name):
        w = w.lower()
        for end in ("ing", "ers", "er", "ies", "ed", "es", "s"):
            if w.endswith(end) and len(w) - len(end) > 2:
                w = w[:-len(end)] + ("y" if end == "ies" else "")
                break
        if len(w) > 1:
            out.add(w.rstrip("e") if len(w) > 4 else w)
    return out


def cmd_find(a):
    repo = root()
    top = repo or Path.cwd()
    files = sources(top, bool(repo))
    wanted, hits, read = parts(" ".join(a.words)), [], 0
    others = related(wanted)
    if not wanted:
        sys.exit("Name what you need in a few words, for example: find format date")
    for path in files[:20_000]:
        if kind_of(path) in ("docs", "generated"):
            continue
        text = read_text(Path(top) / path, 2_000_000)
        if text is None:
            continue
        read += 1
        lines = text.split("\n")
        for n, line in enumerate(lines, 1):
            if len(line) > 2_000:
                continue
            for name in names_in(path, line, True):
                near = parts(name)
                score = (len(near & wanted) * 3 + len(near & others) * 1.6) / (1 + 0.15 * len(near - wanted - others))
                if score:
                    about = " ".join(lines[max(n - 4, 0):n - 1] + lines[n:n + 3])
                    score += len(parts(about) & wanted) + (0 if kind_of(path) == "test" else 1)
                    hits.append((score, path, n, name, line.strip()))
    hits.sort(key=lambda h: (-h[0], h[1], h[2]))
    best = [h for h in hits if h[0] >= max(2.5, hits[0][0] * 0.45)][:a.top] if hits else []
    print(f"ALREADY HERE? ({read} files read{f', {len(files) - 20_000} more left out' if len(files) > 20_000 else ''})")
    for _, path, n, name, line in best:
        print(clean(mask(f"- {path}:{n}  {clip(line, 130)}")))
    if not best:
        print("- nothing with such a name")
    names = sorted({p for f in files for p in packages(f, read_text(Path(top) / f, 2_000_000) or "") if parts(p) & wanted})
    if names:
        print("PACKAGES this project already has that sound like it: " + ", ".join(names[:12]))
    print("Then look in the standard library and the platform before you write or install anything.")
    return 0 if best or names else 3


# ---------- the whole project ----------

# How comments look, by the ending of the file. The strings stand first, so that a mark inside one is no comment
_QUOTES = r"\"(?:\\[\s\S]|[^\"\\\n])*\"|'(?:\\[\s\S]|[^'\\\n])*'"
_SLASHES, _HASH = r"(?<!:)//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)", r"(?<!\S)#[^\n]*|<#[\s\S]*?(?:#>|\Z)"
_TRIPLE = "(?:" + "|".join(rf"{q * 3}[^{q}\\]*(?:(?:\\[\s\S]|{q}(?!{q * 2}))[^{q}\\]*)*(?:{q * 3}|\Z)" for q in "\"'") + ")"
_HERE = r"(?<!<)<<[-~]?[ \t]*(['\"]?)(?P<end>[A-Z_][A-Z0-9_]+)\1[^\n]*\n(?:[^\n]*\n){0,300}?[ \t]*(?P=end)\b"  # A text in a script, up to its end word
_PATTERN = r"(?:[=(,:!&|?\[{;>]|return)\s{0,99}/(?![*/\s])(?:\\.|\[(?:\\.|[^\]\\\n]){0,200}\]|[^/\\\n\[]){1,300}/"  # In JavaScript /['"`]/ begins no string
SYNTAX = [(re.compile(ending, re.I), re.compile("|".join(filter(None, [strings, f"(?P<note>{notes})"])))) for ending, strings, notes in (
    (r"\.pyw?i?$", rf"(?P<about>(?<![^\n])[ \t]*[rRuU]?{_TRIPLE})|{_TRIPLE}|{_QUOTES}", r"#[^\n]*"),
    (r"\.(?:[cm]?[jt]sx?|java|kts?|scala|groovy|gradle|[chm]|cc|hh|cxx|mm|[ch]pp|csx?|go|rs|swift|dart|css|s[ac]ss|less|proto|bicep|jsonc|json5|sol|zig|prisma)$", _QUOTES + r"|`(?:\\[\s\S]|[^`\\])*`|" + _PATTERN, _SLASHES),
    (r"\.(?:x?html?|xml|xaml|xslt?|vue|svelte|astro|cshtml|razor|jsp|erb|ejs|hbs|\w*proj|props|targets|config)$", "", r"<!--[\s\S]*?(?:-->|\Z)|(?<!\S)//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)"),
    (r"\.(?:sql|lua|hs|elm|ad[bs])$", _QUOTES, r"--[^\n]*|/\*[\s\S]*?(?:\*/|\Z)"),
    (r"\.(?:clj[cs]?|el|lisp|scm|asm|ini|ahk)$", r"\"(?:\\.|[^\"\\\n])*\"", r";[^\n]*|" + _HASH),
    (r"\.(?:erl|hrl|tex)$", "", r"%[^\n]*"),
    (r"\.(?:vbs?|bas|bat|cmd)$", r"\"[^\"\n]*\"", r"'[^\n]*|(?<!\S)(?:[Rr][Ee][Mm](?=\s)|::)[^\n]*"),
    (r"\.(?:php|tf|tfvars|hcl)$|(?:^|/)Jenkinsfile", _QUOTES, _SLASHES + "|" + _HASH),
    (r"", _HERE + "|" + _QUOTES, _HASH))]
OTHERS = re.compile(r"(?:^|/)(?:third[-_]?party|3rd[-_]?party|vendors|vendored|bower_components|site-packages|Pods|\.yarn)/", re.I)  # `vendor` and the like are known already
MATERIAL = re.compile(r"(?:^|/)(?:__)?(?:fixtures?|test[-_]?data|goldens?|cassettes|snapshots?)(?:__)?/|\.(?:json|ndjson|ipynb|lock|resx|xlf|xliff|strings|plist|pbxproj|xcscheme|storyboard|xib|sln|unity|prefab|asset|meta|drawio)$", re.I)  # Data for tests and for programs
MADE = re.compile(  # What a tool writes at the head of its files. An assistant says so too, but people go on with those
    r"@generated\b|<auto-generated|\bgenerated\b[^\n]{0,80}\b(?:do not|don't) (?:edit|modify|change)|\b(?:do not|don't) (?:edit|modify|change)\b[^\n]{0,80}\bgenerated\b|\bauto-?generated (?:file|code)\b|"
    r"^[\s*#/!;%<>-]*(?:this (?:file|code|module) (?:was|is|has been) )?(?:auto-?|automatically )?generated (?:by|from|with|using) (?!/|\W*(?:claude|chatgpt|gpt|copilot|codex|cursor|gemini|an? (?:ai|llm))\b)|(?-i:\bGENERATED (?:from|by|FROM|BY)\b)", re.I | re.M)
BUNDLE = re.compile(r"^(?:var __defProp = Object\.defineProperty|[ \t]*// (?:\S*/)?node_modules/\S+$)|\b__webpack_require__\b", re.M)


def project(folder):
    """(top folder, True in a git repository, number of files left out, [(path, text), ...]) for all code below a folder that people of this project wrote."""
    here = Path(folder or ".").resolve()
    if not here.exists():
        sys.exit(f"This folder was not found: {folder}")
    near = here if here.is_dir() else here.parent
    repo = root(near)
    top = repo or near
    wanted = slash(os.path.relpath(here, top)) if folder else "."
    paths = [p for p in sorted(sources(top, bool(repo))) if (wanted == "." or p == wanted or p.startswith(wanted + "/")) and
             not any(kind.search(p) for kind in (TABLE, OTHERS, MATERIAL)) and (not DOCS.search(p) or p.endswith("CMakeLists.txt"))]

    def texts():
        for path in paths[:20_000]:
            file = Path(top) / path
            text = None if file.is_symlink() else read_text(file, 2_000_000)  # A link would show one file twice
            if not text or MADE.search(text[:1500]) or any(word in text for word in ("node_modules/", "__defProp", "__webpack_require__")) and BUNDLE.search(text):
                continue
            if sum(len(line) for line in text.split("\n") if len(line) > 1000) * 2 < len(text):  # Otherwise a tool has packed it
                yield path, text
    return top, bool(repo), max(len(paths) - 20_000, 0), texts()


def syntax(path):
    return next(pattern for ending, pattern in SYNTAX if ending.search(path))


def show(title, rows, top, tell, more="--top {} shows them all"):
    """A list under its title, honest about what it leaves out."""
    if rows:
        print(f"{title} ({len(rows)})")
        most = len(rows) if len(rows) <= top + 3 else top
        for row in rows[:most]:
            print(clean("- " + mask(tell(row))))
        if len(rows) > most:
            print(f"  and {len(rows) - most} more: " + more.format(len(rows)))


# ---------- later ----------

SIGNS = r"[\s*#/!;%<>-]*"
LIMIT = re.compile(SIGNS + r"(?:shortcut|ponytail)\s?:(?!\s*(?:(?:ctrl|cmd|alt|shift|meta|option|control|command)\s?\+|(?:ctrl|cmd|alt)-|[\u2318\u2325\u21e7]|f\d+\b))\s*(.*)", re.I)  # Not a key to press
TASK = re.compile(rf"(?:^{SIGNS}(?:(?:TODO|FIXME|HACK)(?!\.\w|[/|])|(?:[Tt]odo|[Ff]ixme|[Hh]ack)(?=\s?:|\()|@todo)|(?<![\w\"'`])(?:TODO|FIXME|HACK)(?=(?:\([^)\n]{{1,60}}\))?\s?:))\b[\s:.-]*(.*)")
WHEN = re.compile(r"(?<!\beven )(?<!\bso )\b(?:when|if)\b|\bonce\b(?! (?:per|an?|at|for|in|more|again|every)\b)|\b(?:until|till|after|before|as soon as|while|unless|next)\b|\b(?:in|from|with|by|since) v?\d|\d{4}-\d\d|\bQ[1-4]\b|"
                  r"#\d+|\b(?-i:[A-Z]{2,10}-\d+)\b|https?://", re.I)
OVER = re.compile(r"\b(?:by|until|till|before|after|(?:back|again|due|remove|expires?)(?:\W{1,3}(?:in|on))?)\W{1,3}(\d{4}-(?:0[1-9]|1[0-2])(?:-[0-3]\d)?)\b", re.I)


def remarks(path, text):
    """[(line number, words, True if the line holds nothing else)] for every line of every comment."""
    out, at, n = [], 0, 1
    for m in syntax(path).finditer(text):
        if m["note"]:
            n, at = n + text.count("\n", at, m.start()), m.start()
            alone = not text[text.rfind("\n", 0, at) + 1:at].strip()
            for i, line in enumerate(m["note"].split("\n")):
                line = line.strip()
                line = line[:-2].rstrip("* ") if line.endswith("*/") else line.removesuffix("-->").removesuffix("#>").rstrip()
                out.append((n + i, line, alone or i > 0))
    return out


def marks(path, text):
    """(line number, word, what it says) for every shortcut and task that a comment names. The words can go on in the next lines."""
    rows = remarks(path, text)
    for i, (n, words, alone) in enumerate(rows):
        m = LIMIT.match(words) or TASK.search(words)
        if not m:
            continue
        said = [m[1]]
        for k, (line, more, only) in enumerate(rows[i + 1:i + 5], 1):
            if not (alone and only and line == n + k) or not re.search(r"\w", more) or re.match(SIGNS + "@", more) or LIMIT.match(more) or TASK.search(more):
                break
            said.append(re.sub("^" + SIGNS, "", more))
        yield n, "" if m.re is LIMIT else re.search(r"todo|fixme|hack", m[0], re.I)[0].upper(), " ".join(said).strip()


def ages(top, places, limit=4):
    """({(path, line): days since that line was written}, why some have none). A long history makes git slow, so it stops after some seconds."""
    lines, days, why, stop = collections.defaultdict(list), {}, set(), time.monotonic() + limit
    for path, n in places:
        lines[path].append(n)
    facts = (git("rev-parse", "--is-shallow-repository", "--show-object-format", cwd=top) or "").split()
    cut = "true" in facts  # Then the oldest commit there is not the one that wrote the line
    extra = {"GIT_ATTR_SOURCE": EMPTY} if "sha1" in facts else {}  # With no attributes git starts no filter that the project names

    def ask(path):
        left = stop - time.monotonic()
        return left > 0 and git("-c", "blame.ignoreRevsFile=", "blame", "--no-textconv", "-w", "--line-porcelain", *(f"-L{n},{n}" for n in lines[path][:200]), "--", path, cwd=top, timeout=left, extra=extra)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for path, text in zip(lines, pool.map(ask, lines)):
            if not text:
                why.add("git needed too long" if time.monotonic() > stop else "not committed yet")
            for commit, n, head in re.findall(r"(?m)^([0-9a-f]{40,64}) \d+ (\d+).*\n((?:[^\t\n].*\n)*)", text or ""):
                if not commit.strip("0"):
                    why.add("not committed yet")
                elif cut and re.search(r"(?m)^boundary$", head):
                    why.add("this copy has only the newest part of the history")
                    days[path, int(n)] = float("inf")
                else:
                    days[path, int(n)] = max(int((time.time() - int(re.search(r"(?m)^author-time (-?\d+)", head)[1])) // 86400), 0)
    return days, why


def told_age(days):
    n, word = next(((days // size, word) for size, word in ((365, "year"), (30, "month"), (7, "week"), (1, "day")) if days >= size * 2), (days, "day"))
    return f"{n} {word}{'s' * (n != 1)}" if n else "today"


def cmd_later(a):
    top, repo, left, files = project(a.folder)
    found, read = [], 0
    for read, (path, text) in enumerate(files, 1):
        low = text.lower()
        if any(word in low for word in ("shortcut", "ponytail", "todo", "fixme", "hack")):
            found += [(path, *mark) for mark in marks(path, text)]
    if not found:
        print(f"Nothing is marked as postponed ({read} files read{f', {left} more left out' if left else ''}).")
        return 3
    days, why = ages(top, [f[:2] for f in found]) if repo else ({}, set())
    found.sort(key=lambda f: (-days.get(f[:2], -1), f[:2]))
    today, groups = time.strftime("%Y-%m-%d"), collections.defaultdict(list)
    for f in found:
        date = OVER.search(f[3])
        groups["over" if date and date[1] < today[:len(date[1])] else "task" if f[2] else "when" if WHEN.search(f[3]) else "never"].append(f)

    def tell(f):
        path, n, word, said = f
        age, said = days.get((path, n), float("inf")), mask(said[:5000])
        m = WHEN.search(said, 120) if len(said) > 170 and not word else None
        if m:  # The condition often comes last, so the middle goes
            clause = max(said.rfind(end, max(m.start() - 60, 77), m.start()) for end in (". ", "; ", ", ", ": "))
            said = clip(said, 80) + " " + said[clause if clause > 0 else m.start():].lstrip(" .;,:")
        said = clip(said, 170)
        return f"{path}:{n}{f' ({told_age(age)})' if age < float('inf') else ''}  {word + ' ' if word else ''}{said or 'says nothing'}"
    for kind, title in (("over", "THE DATE TO COME BACK HAS PASSED"), ("never", "SHORTCUTS THAT DO NOT SAY WHEN TO COME BACK"), ("when", "SHORTCUTS WITH A DATE, A CONDITION OR A TICKET"), ("task", "TODO, FIXME AND HACK")):
        show(title, groups[kind], a.top, tell)
    lost = sum(days.get(f[:2], float("inf")) == float("inf") for f in found) if repo else 0
    notes = ["The oldest first in each list."] * (lost < len(found) and repo) + [f"No age for {lost}: {', or '.join(sorted(why)) or 'git needed too long'}."] * bool(lost)
    if notes:
        print(" ".join(notes))
    print(f"Not looked at: documents, data, generated files, code of others{f' and {left} files after the first 20,000' if left else ''}.")
    return 0


# ---------- copies ----------

IMPORT = re.compile(  # Over several lines, then on one
    r"(?m)^[ \t]*(?:import\b[^\n({'\"]*[({][^)}]{0,4000}[)}][^\n]*|from[ \t]+\S+[ \t]+import[ \t]*\([^)]{0,4000}\)[^\n]*|(?:pub[ \t]+)?use[ \t][^\n;{]*\{[^;]{0,4000};|export[ \t]*(?:type[ \t]*)?\{[^}]{0,4000}\}[ \t]*from\b[^\n]*|"
    r"(?:const|let|var)[ \t]*\{[^}]{0,4000}\}[ \t]*=[ \t]*(?:await[ \t]+)?(?:require|import)\b[^\n]*|"
    r"(?:import|using|package|from[ \t]+\S+[ \t]+import|(?:pub[ \t]+)?use[ \t]+[\w\\:]|#[ \t]*include|@(?:import|use)|require(?:_once|_relative)?|include(?:_once)?|export[ \t]+\*)\b[^\n]*|"
    r"(?:const|let|var)[ \t]+\w+[ \t]*=[ \t]*(?:await[ \t]+)?(?:require|import)\([^\n]*)")


DATA = re.compile(r"(?=.*\d)(?=.*[A-Z])(?=.*[a-z])[\w+/=-]{16,}")
TELLING = re.compile(r"\b(?:def|function|class|func|fn|fun|interface|struct|enum|trait|sub|procedure)\s+[\w$]+|^\s*[\w-]+\s*\(\)\s*\{", re.I)


def rows_of(path, text):
    """(line number, words) for the lines that count when code is compared: no comment, no import, no lone bracket, no picture or key written as letters."""
    blank = lambda m: "\n" * m[0].count("\n") if m.re is IMPORT or m.lastgroup in ("note", "about") else m[0]
    for n, line in enumerate(IMPORT.sub(blank, syntax(path).sub(blank, text)).split("\n"), 1):
        words = line.split()
        line = " ".join(words)
        if len(line) > 3 and max(map(len, words)) < 200 and not (len(words) == 1 and DATA.fullmatch(line)):
            yield n, line


def equal_runs(rows, size):
    """([(length, [index, ...])] for each run of rows that stands in several places, as long as all of its places go on alike, True if it had to stop early)."""
    often, at, run = collections.Counter(rows), {}, 0
    for i, row in enumerate(rows):
        run = run + 1 if often[row] > 1 else 0
        if run >= size:
            at.setdefault(hash(tuple(rows[i - size + 1:i + 1])), []).append(i - size + 1)
    groups = [None, *(starts for starts in at.values() if len(starts) > 1)]
    group = array.array("l", bytes(array.array("l").itemsize * len(rows)))  # For each row the number of the group that begins there
    for number, starts in enumerate(groups[1:], 1):
        for i in starts:
            group[i] = number
    out, done, steps = [], set(), 40_000_000
    for number, starts in enumerate(groups[1:], 1):
        if number in done or steps < 0:
            continue
        first, left, right = starts[0], 0, 0
        while group[first - left - 1] and all(group[i - left - 1] == group[first - left - 1] for i in starts):
            left += 1
        while group[first + right + 1] and all(group[i + right + 1] == group[first + right + 1] for i in starts):
            right += 1
        steps -= len(starts) * (left + right + 2)
        done.update(n for n in group[first - left:first + right + 1] if len(groups[n]) == len(starts))
        length, places = left + right + size, []
        for i in starts:
            if not places or i - left >= places[-1] + length:  # A pattern that repeats itself is one place
                places.append(i - left)
        if len(places) > 1 and len(set(rows[places[0]:places[0] + length])) >= size - 1:
            out.append((length, places))
    return out, steps < 0


def told_places(where, most=6):
    """src/{a.py:3,90, b.py:12} and 4 more"""
    most, folders = len(where) if len(where) <= most + 2 else most, {}
    for path, n, *_ in where[:most]:
        folder, _, name = path.rpartition("/")
        folders.setdefault(folder + "/" * bool(folder), {}).setdefault(name, []).append(str(n))
    out = []
    for folder, files in folders.items():
        names = ", ".join(name + ":" * bool(lines[0]) + ",".join(lines) for name, lines in files.items())
        out.append(f"{folder}{{{names}}}" if folder and len(files) > 1 else folder + names)
    return ", ".join(out) + f" and {len(where) - most} more" * (len(where) > most)


def cmd_copies(a, size=6):
    top, _, left, files = project(a.folder)
    rows, lines, begins, paths = array.array("q"), array.array("l"), [], []
    for path, text in files:
        begins.append(len(rows))
        paths.append(path)
        for n, line in rows_of(path, text):
            rows.append(hash(line))
            lines.append(n)
        rows.append(hash((path, "end")))  # Stands nowhere else, so no passage goes over it
        lines.append(0)
    runs, cut = equal_runs(rows, size)
    found = []
    for length, places in runs:
        where = [(paths[k], lines[i], lines[i + length - 1], i == begins[k] and not lines[i + length]) for i in places for k in [bisect.bisect_right(begins, i) - 1]]
        found.append(((where[0][2] - where[0][1] + 1) * (len(where) - 1), where, length, places))
    listed, holder = [], array.array("l", bytes(lines.itemsize * len(lines)))  # For each row the number of the listed passage that holds it
    for saved, where, length, places in sorted(found, key=lambda f: (-f[0], f[1])):
        new = [holder[i:i + length].count(0) * 2 > length for i in places]
        if all(new):
            listed.append((saved, where, []))
            number = len(listed)
        elif any(new):  # Mostly a part of one that is listed, but it stands in more places
            i = places[new.index(False)]
            number = collections.Counter(filter(None, holder[i:i + length])).most_common(1)[0][0]
            listed[number - 1][2].extend(itertools.compress(where, new))
        for i in itertools.compress(places, new):
            holder[i:i + length] = array.array("l", [number]) * length
    if not listed:
        print(f"No passage of {size} lines or more stands in two places ({len(paths)} files read{f', {left} more left out' if left else ''}).")
        return 3
    folders = collections.defaultdict(list)  # One row for all whole files that stand in the same folders
    for number, (saved, where, also) in enumerate(listed):
        names = [w[0].split("/")[::-1] for w in where]
        same = len(os.path.commonprefix(names)) if all(w[3] for w in where) else 0
        folders[tuple("/".join(name[:same - 1:-1]) for name in names) if same else number].append((saved, where, also, "/".join(names[0][:same][::-1])))
    listed = sorted(((sum(f[0] for f in group), group[0][1], sum((f[2] for f in group), []), [f[3] for f in group]) for group in folders.values()), key=lambda f: (-f[0], f[1]))

    def tell(f):
        saved, where, also, names = f
        path, first, last, _ = where[0]
        whole = all(w[3] for w in where)
        if len(names) > 1:
            places = [(w[0][:-len(names[0])] or "./", "") for w in where]
            also = [w for w in also if not w[0].startswith(tuple(place for place, _ in places))]
            what, about = f"{len(names)} whole files, {saved // (len(where) - 1)}", told_places([(name, "") for name in names])
        else:
            places = [(w[0], "" if whole else w[1]) for w in where]
            part = (read_text(Path(top) / path) or "").split("\n")[first - 1:last]
            telling = [line for line in part if TELLING.search(line)] + [line for line in part if len(re.findall(r"[^\W\d_]{3,}", line)) > 2] + part[:1]
            what, about = "the whole file, " * whole + str(last - first + 1), clip("".join(telling[:1]), 140)
        return f"{what} lines, {len(where)} times: {told_places(places)}\n    {about}" + f"\n    parts of it also in {told_places(sorted(also), 3)}" * bool(also)
    tests = [f for f in listed if all(kind_of(w[0]) == "test" for w in f[1])]
    rest = [f for f in listed if f not in tests]
    show(f"EQUAL PASSAGES in {len(paths)} files, the most repeated lines first", rest, a.top, tell)
    show("ONLY IN TESTS, where a copy often does no harm", tests, 5 if rest else a.top, tell, "name a folder of tests to see them" if rest else "--top {} shows them all")
    print("Too much is alike here to compare it all. Name one folder.\n" * cut + "Only equal lines count. Left out: comments, imports, documents, data, generated files, code of others" + f" and {left} files after the first 20,000" * bool(left) + ".")
    return 0


# ---------- measure ----------

def packages(path, text):
    if path.endswith("package.json"):
        try:
            data = json.loads(text)
        except ValueError:
            return set()
        return {k for part in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies") if isinstance(data, dict) and isinstance(data.get(part), dict) for k in data[part]}
    if re.search(r"(^|/)(pyproject\.toml|Cargo\.toml)$", path):
        found, part = set(), ""
        for line in text.splitlines():
            m = re.match(r"\s*\[([^\]]+)\]", line)
            part = m.group(1) if m else "project-list" if re.match(r"\s*(?:dependencies|requires)\s*=\s*\[", line) else part
            if part == "project-list" or "optional-dependencies" in part or "dependency-groups" in part:
                found |= {re.split(r"[\[<>=!~; ]", x)[0] for x in re.findall(r"[\"']([A-Za-z0-9][^\"']*)[\"']", line)}
                part = "" if part == "project-list" and re.search(r"\]\s*$", line) else part
            elif part.endswith("dependencies"):
                m = re.match(r"\s*([\w.-]+)\s*[=.]", line)
                found |= {m.group(1)} if m else set()
        return found - {"python"}
    for ending, pattern in PACKAGES:
        if re.search(ending, path):
            return {m.group(1) for line in text.splitlines() for m in pattern.finditer(line)}
    return set()


def comments(path, lines):
    """Numbers of the lines that are a comment, or stand inside a longer one."""
    out, end, fresh = set(), "", True
    if path.endswith((".py", ".pyi")):
        try:
            for t in tokenize.generate_tokens(io.StringIO("\n".join(lines) + "\n").readline):
                if t.type == tokenize.STRING and fresh or t.type == tokenize.COMMENT and t.line.lstrip().startswith("#"):
                    out |= {n for n in range(t.start[0], t.end[0] + 1) if lines[n - 1].strip()}
                # A text at the start of a line of code stands alone, as a docstring does
                fresh = t.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT) or fresh and t.type in (tokenize.NL, tokenize.COMMENT)
            return out
        except (tokenize.TokenError, SyntaxError, ValueError):
            pass  # Half finished, or of another version of Python
    for n, line in enumerate(lines, 1):
        text = line.strip()
        if text and (end or COMMENT.match(line)):
            out.add(n)
        end = end or next((stop for first, stop in (("/*", "*/"), ("<!--", "-->")) if text.startswith(first)), "")
        end = "" if end in text else end
    return out


Side = collections.namedtuple("Side", "lines changed notes")


def changes(top, start, files):
    """{path: (new version, old version, the numbers of each line that stayed)}. A version has all lines, the numbers of those that changed, and of comments."""
    out, how = {}, ["diff", "--no-ext-diff", "--no-textconv", "-M", "-U100000000", start, "--"]
    known = [f["path"] for f in files if not f["untracked"]]
    whole = re.split(r"(?m)^(?=diff --git )", git(*how, cwd=top, timeout=600) or "")[1:]  # All at once, because with a thousand files one call for each takes minutes
    whole = dict(zip(known, whole)) if len(whole) == len(known) else {}
    for f in files:
        if f["binary"]:
            continue
        if f["untracked"]:
            rows = ["+" + t for t in (read_text(Path(top) / f["path"]) or "").removesuffix("\n").split("\n")]
        else:
            text = whole.get(f["path"], "")
            if f["path"] not in text.partition("\n")[0]:  # A name with quotes, or a file that became a link and so stands there twice
                text = git(*how, *filter(None, (f["old"], f["path"])), cwd=top) or ""
            rows = list(itertools.takewhile(lambda r: not r.startswith("diff --git "), text.partition("\n@@ ")[2].split("\n")[1:]))
        sides, stayed = [], []
        for sign in "+-":
            here = [r for r in rows if r[:1] in (" ", sign)]
            lines = [r[1:].rstrip("\r") for r in here]
            sides.append(Side(lines, [n for n, r in enumerate(here, 1) if r[0] == sign], comments(f["path"], lines) if kind_of(f["path"]) in ("code", "test") else set()))
            stayed.append([n for n, r in enumerate(here, 1) if r[0] == " "])
        out[f["path"]] = (*sides, list(zip(*stayed)))
    return out


squash = lambda line: re.sub(r"\s+", " ", line).strip()


def copies(top, diff, files, size=5):
    """Runs of added lines that already exist somewhere else in the project."""
    wanted = {}
    for path, (side, *_) in diff.items():
        if kind_of(path) != "code":
            continue
        code = [(n, squash(side.lines[n - 1])) for n in side.changed if n not in side.notes]
        rows = [(n, t) for n, t in code if len(t) > 3 and not re.match(r"\s*(?:import|from|using|#include|package|require)\b", t)]
        for i in range(len(rows) - size + 1):
            part = rows[i:i + size]
            if part[-1][0] - part[0][0] < size * 3 and sum(len(t) for _, t in part) > 90:
                wanted.setdefault(tuple(t for _, t in part), (path, part[0][0]))
    found, first = {}, collections.defaultdict(list)
    for key in wanted:
        first[key[0]].append(key)
    budget = 40_000_000
    for path in files:
        if not wanted or budget < 0:
            break
        if kind_of(path) != "code":
            continue
        text = read_text(Path(top) / path, 2_000_000)
        if text is None:
            continue
        budget -= len(text)
        own = set(diff[path][0].changed) if path in diff else set()
        rows = [(n, squash(t)) for n, t in enumerate(text.split("\n"), 1) if len(squash(t)) > 3]
        for i, (n, t) in enumerate(rows):
            if n in own:
                continue
            for key in first.get(t, ()):
                if key not in found and tuple(x for _, x in rows[i:i + size]) == key:
                    found[key] = (path, n)
    out, seen = [], set()
    for key, (path, n) in found.items():
        here = wanted[key]
        if not any((here[0], here[1] - d, path) in seen for d in range(1, size + 1)):
            out.append((here, (path, n)))
        seen.add((here[0], here[1], path))
    return out


def count_uses(top, name):
    rows = (git("grep", "-n", "-I", "-w", "-F", "--untracked", "-e", name, "--", ".", cwd=top, timeout=20) or "").split("\n")
    code = test = 0
    where = ""
    for row in rows:
        m = re.match(r"(.+?):(\d+):(.*)$", row)
        if not m or kind_of(m.group(1)) in ("docs", "generated") or COMMENT.match(m.group(3)) or name in set(names_in(m.group(1), m.group(3))):
            continue
        # Naming it in an import or an export is not a use
        if re.match(r"\s*(?:from\s+\S+\s+)?import\b|\s*export\s*\{|\s*(?:const|var|let)\s*\{[^}]*\}\s*=\s*require|\s*module\.exports\s*=\s*\{|\s*using\s|\s*__all__", m.group(3)):
            continue
        times = len(re.findall(rf"(?<!\w){re.escape(name)}(?!\w)", m.group(3)))
        if kind_of(m.group(1)) == "test":
            test += times
        else:
            code += times
            where = where or f"{m.group(1)}:{m.group(2)}"
    return code, test, where


def cmd_measure(a):
    top = root()
    if not top:
        sys.exit("This is not a git repository, so there is nothing to compare with.")
    head = (git("rev-parse", "--verify", "--quiet", "HEAD", cwd=top) or "").strip()
    ref = a.base or (find_base(top)[0] if head and not a.working else None)
    if a.base and git("rev-parse", "--verify", "--quiet", a.base + "^{commit}", cwd=top) is None:
        sys.exit(f"This base was not found: {a.base}")
    start = (git("merge-base", ref, "HEAD", cwd=top) or "").strip() if ref else head or EMPTY
    files = changed_files(top, start) or []
    if not files:
        print("Nothing has changed since " + (ref or "the last commit") + ".")
        return 3
    diff = changes(top, start, files)
    print(f"SINCE {ref or 'the last commit'}, uncommitted work included")
    for kind in ("code", "test", "docs", "generated"):
        group = [f for f in files if kind_of(f["path"]) == kind]
        if group:
            notes = sum(n in side.notes for f in group for side in diff.get(f["path"], ())[:1] for n in side.changed)
            print(f"  {kind}: +{sum(f['added'] for f in group)} -{sum(f['removed'] for f in group)} in {len(group)} file(s)" + (f", {notes} of the new lines are comments" if kind == "code" and notes else ""))
    new = [f for f in files if f["status"] == "A" and kind_of(f["path"]) == "code"]
    if new:
        print(clean("NEW CODE FILES: " + ", ".join(f"{f['path']} ({f['added']})" for f in new[:15]) + (f" and {len(new) - 15} more" if len(new) > 15 else "")))
    everything, fresh = sources(top), []
    for f in files:
        now = packages(f["path"], read_text(Path(top) / f["path"]) or "") if f["status"] != "D" else set()
        if now:
            before = packages(f["path"], git("show", f"{start}:{f['old'] or f['path']}", cwd=top) or "")
            fresh += [(p, f["path"]) for p in sorted(now - before)]
    if fresh:
        print("NEW PACKAGES (each one is code that somebody has to keep up to date)")
        for p, path in fresh[:20]:
            print(clean(f"  {p} in {path}"))
    unused, once, tests = [], [], []
    names = collections.OrderedDict()
    old = {name for path, (_, side, _) in diff.items() for n in side.changed for name in names_in(path, side.lines[n - 1])}
    for path, (side, *_) in diff.items():
        if kind_of(path) == "code" and not re.search(r"\.(json|ya?ml|env|ini|toml|properties|config|md)$", path):
            for n in side.changed:
                for name in names_in(path, side.lines[n - 1]):
                    if name not in old and not name.startswith("__"):
                        names.setdefault(name, f"{path}:{n}")
    for name, place in list(names.items())[:120]:
        code, test, where = count_uses(top, name)
        if not code and not test:
            unused.append(f"{name} ({place})")
        elif not code:
            tests.append(f"{name} ({place})")
        elif code == 1:
            once.append(f"{name} ({place}, used at {where})")
    for title, rows in (("NOT USED ANYWHERE by name (an entry point may be fine)", unused), ("USED ONLY BY TESTS", tests), ("USED ONCE, so it may not need a name of its own", once)):
        if rows:
            print(title)
            for r in rows[:15]:
                print(clean("  " + r))
            if len(rows) > 15:
                print(f"  and {len(rows) - 15} more")
    same = copies(top, diff, everything)
    if same:
        print("ALREADY IN THE PROJECT (the same lines)")
        for (path, n), (other, m) in same[:10]:
            print(clean(f"  {path}:{n} is like {other}:{m}"))
    gone = safety(diff, top)
    if gone:
        print("REMOVED CHECKS. Each needs a reason, or it comes back")
        for c in gone[:25]:
            print(clean(mask(f"  {c.kinds[0]}: {c.path}{', in ' + c.place if c.place else ''}: {clip(c.text, 120)}")))
        if len(gone) > 25:
            print(f"  and {len(gone) - 25} more")
    return 1 if gone else 0


def places(path, lines):
    """For each line the names of the class and the function around it. The indentation tells what belongs together."""
    out, around, last = [], [(-1, "")], (0, "")
    for line in lines:
        text, depth = line.strip(), len(line) - len(line.lstrip())
        if text and text[0] not in ")}]":
            if depth > last[0]:
                around.append((last[0], ".".join(filter(None, [around[-1][1], *list(names_in(path, last[1]))[:1]]))))
            while around[-1][0] >= depth:
                around.pop()
            last = depth, line
        out.append(around[-1][1])
    return out


def words(*texts):
    return {w for w in re.findall(r"[a-z_]\w*|\d[\w.]*", " ".join(texts).lower()) if w not in FRAME}


Check = collections.namedtuple("Check", "kinds path place text own context")


def checks(path, side, around, numbers):
    """Those of the given lines that hold a check."""
    for n in numbers:
        text = side.lines[n - 1].strip()
        code = whole = re.sub(r"\s+(?:#|//)\s.*", "", text[:2000])
        kinds = [kind for kind, pattern in SAFETY if n not in side.notes and pattern.search(code)]
        if kinds:
            for line in side.lines[n:n + 12]:  # A call that goes over several lines is one check
                if whole.count("(") <= whole.count(")"):
                    break
                whole += " " + line.strip()
            # A condition belongs to the line below it, and what is done then to the line above
            beside = [t for t in side.lines[n:n + 5] if t.strip()][:1] if code[-1] in ":{" else [t for t in side.lines[max(n - 6, 0):n - 1] if t.strip()][-1:]
            yield Check(kinds, path, around[n - 1], text, words(whole), words(whole, *beside))


def alike(old, new):
    """How well a new check replaces an old one, best first when sorted, or None. Elsewhere than in the same function it has to say nearly the same."""
    share, outside = lambda a, b: len(a & b) / max(len(a | b), 1), lambda place: place.rpartition(".")[0]
    near = old.place == new.place != "" or old.path == new.path and (old.place == new.place or outside(old.place) == new.place or old.place == outside(new.place))
    if near:
        score = max(len(old.own & new.own) / max(min(len(old.own), len(new.own)), 1), share(old.context, new.context), old.text == new.text)
    elif old.own and new.own:
        score = max(share(old.own, new.own) if min(len(old.own), len(new.own)) > 1 else 0, share(old.context, new.context))
    else:  # `finally:` alone says nothing
        score = bool(old.text == new.text and old.context and old.context == new.context)
    return (old.text == new.text, near, score) if score >= 0.5 and set(old.kinds) & set(new.kinds) else None


def twins(top, lost):
    """Those of the lost checks that a function of the same name elsewhere still makes, in the same words. Then only the second copy of it has gone."""
    found = set()
    for name in list(dict.fromkeys(c.place.rpartition(".")[2] for c in lost))[:40]:
        for path in (git("grep", "-l", "-w", "-I", "-F", "--untracked", "-e", name, cwd=top, timeout=20) or "").split("\n")[:20]:
            lines = (read_text(Path(top) / path, 2_000_000) or "").split("\n") if kind_of(path) in ("code", "test") else []
            found |= {(name, line.strip()) for line, place in zip(lines, places(path, lines)) if place.rpartition(".")[2] == name}
    return [c for c in lost if (c.place.rpartition(".")[2], c.text) in found]


def safety(diff, top):
    """The checks that a change took away. One that moved, or that got other words, is still there."""
    new, gone, before_all, now_all = [], [], set(), set()
    for path, (now, before, stayed) in diff.items():
        if kind_of(path) in ("code", "test") and not TABLE.search(path):
            here, there = places(path, now.lines), places(path, before.lines)
            # git also calls a line the same if only its twin in another function is left. That another name was given to the function is no such case
            known = {place.rpartition(".")[2] for place in here}
            mixed = [(b, a) for b, a in stayed if here[b - 1] != there[a - 1] and there[a - 1].rpartition(".")[2] in known]
            new += checks(path, now, here, now.changed + [b for b, _ in mixed])
            gone += checks(path, before, there, before.changed + [a for _, a in mixed])
            before_all |= {(path, place) for place in there}
            now_all |= {(path, place) for place in here}
    index, pairs, kept, used = collections.defaultdict(list), [], set(), collections.defaultdict(set)
    for j, check in enumerate(new):
        for key in (*check.context, (check.path, check.place)):
            index[key].append(j)
    for i, check in enumerate(gone):
        for j in {j for key in (*check.context, (check.path, check.place)) for j in index[key][:100]}:  # A word that stands everywhere is no reason to compare
            found = alike(check, new[j])
            pairs += [(*found, -i, -j)] if found else []
    for *_, i, j in sorted(pairs, reverse=True):  # The most alike first. Each new check replaces only one, but in a new function it can stand for one of each function that had it
        old, place = (gone[-i].path, gone[-i].place), (new[-j].path, new[-j].place)
        if i not in kept and (not used[j] or old not in used[j] and place[1] and place not in before_all):
            kept.add(i)
            used[j].add(old)
    lost = list({(c.path, c.place, c.text): c for i, c in enumerate(gone) if -i not in kept}.values())
    still = twins(top, [c for c in lost if c.place and (c.path, c.place) not in now_all])
    return [c for c in lost if c not in still]


def main():
    setup()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="what", required=True)
    s = sub.add_parser("find")
    s.add_argument("words", nargs="+")
    s.add_argument("--top", type=int, default=8)
    s = sub.add_parser("measure")
    one = s.add_mutually_exclusive_group()
    one.add_argument("--base", help="the branch or commit to compare with")
    one.add_argument("--working", action="store_true", help="uncommitted work alone")
    for name, most in (("later", 30), ("copies", 20)):
        s = sub.add_parser(name)
        s.add_argument("folder", nargs="?", help="only this folder or file")
        s.add_argument("--top", type=int, default=most, help=f"how many rows to show ({most})")
    a = p.parse_args()
    return {"find": cmd_find, "measure": cmd_measure, "later": cmd_later, "copies": cmd_copies}[a.what](a)


if __name__ == "__main__":
    start(main)
