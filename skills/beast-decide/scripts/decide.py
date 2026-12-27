#!/usr/bin/env python3
"""Numbers, links, dates and index of decision records. Standard library only, no network.

current             one line for each decision in force. Read it before you propose a design
new "TITLE"         a skeleton with the next free number, in the style of the records that are here
replace OLD NEW     mark a decision as replaced: the status and both links in one step
check               what is wrong with the records and their index
index               make the index from the files
renumber FILE NEW   every place that names the old number, with the unclear ones marked

Files change only with --write. Nothing is ever committed.
"""
import sys
sys.dont_write_bytecode = True
import argparse, calendar, collections, contextlib, datetime, difflib, os, re, unicodedata
from pathlib import Path
from urllib.parse import quote, unquote
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # With PYTHONSAFEPATH=1 Python does not look here by itself
from shared import SKIP_DIRS, clean, clip, decode, git, mask, read_text, root, setup, slash, start

WORDS, DAYS, BIG, TODAY = 400, 14, 2_000_000, datetime.date.today()  # Longest record, longest wait between decision and record, largest file
FOLDER = re.compile(r"^(?:m?adrs?|decisions?|decision[-_ ]records?|architectur(?:e|al)[-_ ]decisions?(?:[-_ ]records?)?)$", re.I)
AROUND = {"docs", "doc", "architecture", ".agents"}
DATED = re.compile(r"^(?P<day>(?:19|20)\d\d(?P<mark>-?)(?:0[1-9]|1[0-2])(?P=mark)(?:0[1-9]|[12]\d|3[01]))(?P<sep>[-_ .]+)(?P<slug>.*)$")
NUMBERED = re.compile(r"^(?P<prefix>adr[-_ ]?)?(?P<digits>\d{1,5})(?:(?P<sep>[-_ .]+)(?P<slug>.*))?$", re.I)
INDEX = re.compile(r"^(?:readme|_?index|toc|summary)$", re.I)
TEMPLATE = re.compile(r"^(?:adr[-_ ]?)?(?:0+[-_ ])?(?:[nx]{3,}|[^\d]*template)", re.I)
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(\S.*)$")
LABEL = re.compile(r"^(?P<open>\[?(?:(?P<word>adr|decision(?: record)?)[-_ #]{0,2})?)(?P<digits>\d{1,5})"
                   r"(?P<sep>\]?\s{0,3}[-:.,)|\u2013\u2014]{0,2}\s{0,3})(?P<rest>.*)$", re.I)
FIELD = re.compile(r"^(\s{0,3}(?:[-*+]\s{1,4}|#{2,6}\s{1,3})?[*_]{0,3})([A-Za-z][A-Za-z _-]{1,28}?)([*_]{0,3}\s{0,3}:[*_]{0,3}\s{0,9})(.*)$")
ROW = re.compile(r"^(\s{0,3}\|\s{0,20}[*_]{0,3})([A-Za-z][A-Za-z _-]{1,28}?)([*_:]{0,4}\s{0,40}\|\s{0,20})([^|]*)(?:\|\s*)?$")  # | Status | Accepted |
RULE = re.compile(r"^\s{0,3}\|(?=[^-]{0,40}-)[\s|:-]*$")  # The line under the first row of a table
LINK = re.compile(r"\[((?:[^\[\]\n]|\[[^\[\]\n]{0,100}\]){0,300})\]\(\s{0,3}(?:<([^<>\n]{1,400})>|([^\s<>()]{1,400}))")
LAST = r"(?![\dA-Za-z]|-\d\d)"  # ADR 2026-10-12 is a date
CITE = re.compile(r"(?<![A-Za-z0-9])(ADRs?)[-_ #:.]{0,3}(\d{1,5})" + LAST + r"((?:(?:\s?[,/&+]\s?(?:and\s|or\s)?|\s(?:and|or|to)\s)\d{1,5}" + LAST + r"){0,12})", re.I)
ROLES = {name: role for role, names in {
    "status": "status", "date": "date|decided|decided on|decision date|created", "written": "written|written on|recorded",
    "who": "deciders|decider|decision makers|decision maker|decided by|approved by|authors|author|owners|owner|participants",
    "old": "supersedes|supercedes|replaces", "new": "superseded by|superceded by|replaced by"}.items() for name in names.split("|")}
PARTS = [(part, re.compile(p, re.I)) for part, p in (
    ("options", r"alternativ|\boptions?\b|\brejected|\bconsidered|\b(?:did|do)(?: not|n['\u2019]t) (?:choose|take|pick|want|do)\b|\bnot (?:chosen|taken|picked)|\bwhy not\b|\bother (?:ways|choices|possibilities)|\bruled out"), ("drivers", r"driver|criteria|requirement|constraint"),
    ("context", r"context|problem|background|situation"), ("decision", r"decision|outcome|solution"), ("consequences", r"consequence|implication|impact"))]
STATE = re.compile(r"\b(?:(?P<replaced>super[sc]eded|replaced by)|(?P<gone>rejected|deprecated|obsolete|withdrawn|retired|cancell?ed|abandoned|archived|declined)|"
                   r"(?P<open>proposed|proposal|draft|pending|in (?:review|discussion|progress)|under (?:review|discussion)|open|planned|trial)|"
                   r"(?P<force>accepted|approved|adopted|implemented|active|decided|agreed|final|in (?:force|effect|use)|current|done))\b", re.I)
TOLD = re.compile(r"(?:^|[|(\[,:\u2013\u2014-])[^\w|]{0,6}(?P<text>(?:" + re.sub(r"\?P<\w+>", "?:", STATE.pattern)
                  + r")(?: by[^|)]{0,200})?)[\s*_`]{0,9}(?=[|)\],]|$)", re.I)  # The status in a line of an index
VERB = r"(?:(?P<old>super[sc]edes|replaces)|(?P<new>(?:super[sc]eded|replaced)[ _-]by))\b"
CHAIN = re.compile(r"^[\s>*_|+\"'-]{0,12}(?:status[\s*_:|\"'-]{0,8})?" + VERB, re.I)
PARTLY = re.compile(r"\bpart(?:ly|ially)?\b", re.I)
AFTERWARDS = re.compile(r"\b(?:written|recorded|documented) (?:down )?(?:afterwards?|later)\b|\bback-?filled\b|\bretro(?:spectively|actively)\b|\bafter the fact\b", re.I)
UNKNOWN = re.compile(r"\b(?:not|un)[- ]?known\b", re.I)
REJECTED = re.compile(r"\breject|\balternativ|\binstead of\b|\brather than\b|\bruled out\b|\bdecided against\b|\bdiscarded\b|\bdismissed\b|\bconsidered\b|"
                      r"\b(?:did not|didn['\u2019]t) (?:choose|take|pick)\b|\bnot (?:chosen|taken|picked)\b", re.I)
EMPTY = re.compile(r"^\W*(?:(?:tbd|todo|n/?a|none|yyyy\S*)\W*|\{.*|\[(?:list |yyyy|proposed ?\|).*)?$", re.I)
GAP = re.compile(r"\{[A-Za-z][^{} \n]{0,40} [^{} \n]{1,40} [^{}\n]{1,300}\}")  # {a place in a skeleton that nobody filled in}
Field = collections.namedtuple("Field", "line start end text")
Named = collections.namedtuple("Named", "start end number record target")  # A place in a line that names a record
Chain = collections.namedtuple("Chain", "line shown targets")  # A record says that it replaces another one, or was replaced by it
Entry = collections.namedtuple("Entry", "line at end record number target")  # A line of an index with a link to a record


# ---------- text ----------

def visible(text):
    """The lines of a text. Comments and code blocks are blank, every other character keeps its place."""
    inside, end, rest = text.rpartition("-->")  # A comment that never ends is no comment, and looking for its end would cost time
    lines, fence = (re.sub(r"<!--[\s\S]*?-->", lambda m: re.sub(r"[^\r\n]", " ", m[0]), inside + end) + rest).split("\n"), ""
    for i, line in enumerate(lines):
        m = re.match(r"\s{0,3}(`{3,}|~{3,})", line)
        if fence:
            lines[i], fence = "", "" if m and m[1].startswith(fence) else fence
        elif m:
            lines[i], fence = "", m[1]
    return [line.rstrip("\r") for line in lines]


def when(text):
    """The day of a date. For 2025-03 or 2025 the last day that it can mean. None if there is no date."""
    m = re.search(r"(?<!\d)((?:19|20)\d\d)(?!\d)(?:[-/.](\d\d?)(?!\d)(?:[-/.](\d\d?)(?!\d))?)?", str(text)[:200])
    try:
        year, month = (int(m[1]), int(m[2] or 12)) if m else (1, 1)
        return datetime.date(year, month, int(m[3] or calendar.monthrange(year, month)[1])) if m else None
    except ValueError:
        return None


def state(text):
    """force, open, gone or replaced. Empty if the words do not say it. What it was before, in brackets, does not count."""
    text = text.partition(" (was ")[0]
    found = [m.lastgroup for m in STATE.finditer(plain(text[:1000]))]
    if found and PARTLY.search(text):  # The rest is still in force
        found = [x for x in found if x != "replaced"] or ["force"]
    return "replaced" if "replaced" in found else found[0] if found else ""


def kind_of(name):
    """What a heading is about, whatever words the project uses for it."""
    return ROLES.get(" ".join(re.split(r"[\s_-]+", name.strip(" *_:").lower()))) or next((part for part, p in PARTS if p.search(name)), "")


def plain(text):
    """The text of a heading or a table cell without links, struck out words and marks around it."""
    text = re.sub(r"~~[^~\n]{0,200}~~", "", re.sub(r"\[([^\[\]\n]{0,300})\]\([^()\n]{0,400}\)", r"\1", text)).strip()
    return text.strip(text[0]).strip() if len(text) > 2 and text[0] in "*_" and text[-1] == text[0] else text


def field_in(line):
    """(role or name, start and end of the name, start and end of the value) for a line such as '**Status**: accepted' or '| Status | accepted |'."""
    m = FIELD.match(line) or ROW.match(line)
    if not m:
        return None
    start = m.start(4) + len(m[4]) - len(m[4].lstrip(" \t\"'*_"))
    return role_of(m[2]), m.start(2), m.end(2), start, max(m.start(4) + len(m[4].rstrip(" \t\"'*_")), start)


def role_of(name):
    name = re.sub(r"[\s_-]+", " ", name.strip(" *_:").lower())
    return ROLES.get(name, name)


def number_of(name):
    """The number in the name of a record file, or None. A date is no number."""
    m = None if DATED.match(Path(name).stem) else NUMBERED.match(Path(name).stem)
    return int(m["digits"]) if m else None


def like(sample, text):
    return text[:1].upper() + text[1:] if sample[:1].isupper() else text


def padded(digits, number):
    return str(number).zfill(len(digits) if digits.startswith("0") else 1)


def say(text):
    print(mask(clean(text)))


# ---------- records ----------

class Record:
    """One decision, read from its file. `lines` are the visible ones, `raw` is what the file has."""

    def __init__(self, path, rel, text):
        self.path, self.rel, self.name, self.stem, self.text, self.shelf = path, rel, path.name, path.stem, text, None
        dated, self.number = DATED.match(path.stem), number_of(path.name)
        self.parsed = dated or NUMBERED.match(path.stem)
        self.digits = self.parsed["digits"] if self.number is not None else ""
        self.key, self.short = (self.number is None, self.number or 0, self.name), self.digits or clip(self.stem, 50)
        self.raw, self.lines = (text or "").replace("\r\n", "\n").split("\n"), visible(text or "")
        self.fields, self.old, self.new, self.heirs, self.partly, lines = {}, [], [], [], [], self.lines
        self.front = next((i + 1 for i in range(1, min(len(lines), 200)) if lines[i].strip() == "---"), 0) if lines[0].strip() == "---" else 0
        heads = [(i, len(m[1]), plain(m[2])) for i in range(self.front, len(lines)) for m in [HEADING.match(lines[i])] if m]
        top = heads.pop(0) if heads and (heads[0][1] == 1 or not kind_of(heads[0][2])) else None
        self.line, self.level, self.heading = top or (0, 1, "")
        ends, self.parts = [len(lines)] * 7, []
        for i, level, name in reversed(heads):  # From below, so that the end of each section is known
            self.parts.insert(0, (kind_of(name), i, ends[level], level, name))
            ends[level:] = [i] * (7 - level)
        self.read_fields(next((p[1] for p in self.parts if p[0]), len(lines)), top)
        m = LABEL.match(self.heading)
        sure = m and self.digits and int(m["digits"]) == self.number and (m["word"] or m["sep"].strip() or m["digits"][0] == "0") and (m["sep"] or not m["rest"])
        self.label = m if sure else None
        slug = (self.parsed["slug"] or "") if self.parsed else self.stem
        self.title = clip((m["rest"] if sure else self.heading) or like("A", re.sub(r"[-_ ]+", " ", slug)), 160)
        day = re.sub(r"\D", "", dated["day"]) if dated else ""
        self.status, self.date = self.value("status").partition(" (was ")[0], self.value("date") or f"{day[:4]}-{day[4:6]}-{day[6:]}" * bool(day)
        kinds = {p[0] for p in self.parts}
        self.state, self.decided = state(self.status), when(self.date)
        self.score = len({"status", "date", "who"} & set(self.fields)) + len({"context", "options", "decision", "consequences"} & kinds)
        self.real = bool(self.parsed) or "decision" in kinds and ("status" in self.fields or "context" in kinds)
        self.words = sum(any(map(str.isalnum, w)) for line in lines[self.front:] for w in line.split())

    def read_fields(self, end, top):
        """Fields in the front matter, between the title and the first section, and in sections of their own."""
        role = ""
        for i, line in enumerate(self.lines[:end]):
            got = field_in(line) if not top or i != top[0] else None
            if got:
                role, start, stop = got[0], got[3], got[4]
                quote = line[start - 1:start] if line[start - 1:start] in "\"'" else ""
                note = re.search(quote + r"\s+#", line[start:]) if i < self.front else None  # status: accepted # by Mira
                stop = start + note.start() if note else stop
                self.fields.setdefault(role, Field(i, start, stop, line[start:stop]))
            elif role and i < self.front and re.match(r"\s*-\s", line):  # A list in the front matter
                f = self.fields[role]
                self.fields[role] = f._replace(text=(f.text + ", " if f.text else "") + line.strip(" -\t\"'"))
            elif 0 < i < end - 1 and RULE.match(line):  # | Status | Date | in the first row, and their values in the second
                names, values = ([(m.start(1), m[1]) for m in re.finditer(r"\|([^|]*)(?=\|)", self.lines[k])] for k in (i - 1, i + 1))
                if len({role_of(x) for _, x in names} & {"status", "date", "who"}) > 1:
                    self.fields = {k: f for k, f in self.fields.items() if f.line != i - 1}  # Two names side by side are no name with its value
                    for (_, name), (at, text) in zip(names, values):
                        start = at + len(text) - len(text.lstrip())
                        self.fields.setdefault(role_of(name), Field(i + 1, start, max(at + len(text.rstrip()), start), text.strip()))
        for kind, i, stop, _, _ in self.parts:
            body = [k for k in range(i + 1, stop) if self.lines[k].strip()] if kind in ("status", "date", "who") and kind not in self.fields else []
            if body:  # A status line begins with its word, perhaps after a date. "Supersedes [2. Open the shop]" does not. The last one counts
                told = [k for k in body if kind == "status" and STATE.match(re.sub(r"^[\W\d]+", "", plain(self.lines[k])))]
                k = told[-1] if told else body[0]
                line = self.lines[k]
                start, stop = len(line) - len(line.lstrip(" \t>*_+-")), len(line.rstrip(" \t*_"))
                self.fields[kind] = Field(k, start, max(start, stop), line[start:stop])

    def value(self, role):
        text = self.fields[role].text.strip() if role in self.fields else ""
        return "" if EMPTY.match(text[:300]) else text

    def lacks(self):
        """What is missing: date, status, who decided, and a rejected option or the words "not known"."""
        filled = [([x for x in self.lines[i + 1:end] if not EMPTY.match(x.strip(" -*+")[:300]) and not GAP.search(x)], name)
                  for kind, i, end, _, name in self.parts if kind == "options"]
        known = any(REJECTED.search(x) or UNKNOWN.search(x) for x in self.lines) if not filled else any(
            len(body) > 1 or body and (UNKNOWN.search(body[0]) or not re.search(r"considered options", name, re.I)) for body, name in filled)
        return [x for x in ("" if self.date else "no date", "" if self.state or self.status and not STATE.search(self.status) else "no status",
                            "" if self.value("who") or re.search(r"\d by \w", self.value("date")) else "nobody named who decided", "" if known else "no rejected option") if x]


class Shelf:
    """A folder of records that share their numbers."""

    def __init__(self, path, rel):
        self.path, self.rel, self.records, self.indexes, self.index, self.by = path, rel, [], [], None, collections.defaultdict(list)


class Library:
    """Every folder with records below the top folder of the project."""

    def __init__(self, folder=None):
        self.here, top = Path.cwd().resolve(), root()
        self.top = top.resolve() if top else None
        self.base, self.at, self.shelves, self.notes, self.count = self.top or self.here, {}, [], [], 0
        asked, blocked = self.near(folder) if folder else None, lambda e: self.notes.append(f"{self.rel(e.filename)} could not be opened")
        marked, done = {asked} if folder else set(), set()
        for here, dirs, files in os.walk(self.base, onerror=blocked):
            here = Path(here)
            parts = here.relative_to(self.base.parent).parts  # With the name of the top folder, which can hold the records itself
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not (d[0] == "." and len(parts) > 1) and not (self.top and (here / d / ".git").exists()))
            if ".adr-dir" in files:
                target = Path(os.path.normpath(here / (read_text(here / ".adr-dir", 4096) or "").strip()))
                marked |= {target} if target.is_relative_to(self.base) else set()
            if any(map(FOLDER.match, parts)):
                done.add(here)
                self.fill(here, files, here in marked or AROUND.issuperset(parts[1:-1]) and FOLDER.match(here.name))
        for path in marked - done:
            self.fill(path, next(os.walk(path, onerror=blocked), ("", [], []))[2], True)
        records = [r for s in self.shelves for r in s.records]
        for r in records:
            self.connect(r)
        for r in records:
            for chain in r.old if r.state not in ("open", "gone") else ():
                if len(chain.targets) == 1:
                    chain.targets[0].heirs.append(r)
        for s in self.shelves:
            s.index = max((Index(self, s, p) for p in s.indexes), key=lambda x: len(x.entries), default=None)
        self.chosen = [s for s in self.shelves if s.records and (not folder or s.path.is_relative_to(asked))] or [s for s in self.shelves if s.path == asked]

    def rel(self, path):
        try:
            return slash(os.path.relpath(path, self.base))
        except ValueError:  # Another drive
            return slash(path)

    def near(self, name):
        """A path as the user typed it, seen from here or from the top folder."""
        first, second = Path(os.path.normpath(self.here / name)), Path(os.path.normpath(self.base / name))
        return second if second.exists() and not first.exists() else first

    def fill(self, path, files, empty):
        """Read one folder. If it has no records yet, it can still be the place for the first one."""
        shelf = Shelf(path, self.rel(path))
        for file in (path / f for f in files):
            if file.suffix.lower() not in (".md", ".markdown", ".mdx") or TEMPLATE.match(file.stem):
                continue
            if INDEX.match(file.stem):
                shelf.indexes.append(file)
                continue
            inside = not file.is_symlink() or Path(os.path.realpath(file)).is_relative_to(os.path.realpath(self.base))
            r = Record(file, self.rel(file), read_text(file, BIG) if inside else None)
            if r.real:
                r.shelf, self.at[os.path.normcase(file)] = shelf, r
                shelf.records.append(r)
                shelf.by[r.number].append(r)
        shelf.records.sort(key=lambda r: r.key)
        self.shelves += [shelf] if shelf.records or empty else []

    def follow(self, folder, target):
        """(record or None, its number or None, path) for a link that points to a record. None for every other link."""
        path = Path(os.path.normpath(self.base / target.lstrip("/") if target.startswith("/") else folder / target))
        r = self.at.get(os.path.normcase(path)) or self.at.get(os.path.normcase(f"{path}.md"))
        if r:
            return r, r.number, r.path
        known = FOLDER.match(path.parent.name) or any(s.path == path.parent for s in self.shelves)
        dead = known and (DATED.match(path.stem) or NUMBERED.match(path.stem)) and path.suffix.lower() in (".md", "") and not path.exists()
        return (None, number_of(path.name), path) if dead else None

    def named(self, folder, line, bare=False):
        """Every place in a line that names a record. `bare` also takes a number such as 0004 that stands alone."""
        out, found = [], {}
        for m in LINK.finditer(line):
            target = unquote((m[2] or m[3]).split("#")[0]).replace("\\", "/")
            got = self.follow(folder, target) if target and not re.match(r"[a-z][a-z0-9+.-]{0,20}:|//", target, re.I) else None
            out += [Named(m.start(), m.end(), got[1], got[0], got[2])] if got else []
        for n in out:
            line = line[:n.start] + " " * (n.end - n.start) + line[n.end:]
        for m in CITE.finditer(line):
            found[m.start(2)] = m.end(2), int(m[2])
            if m[2][0] == "0" or m[1][-1] in "sS":  # ADR-0003 and 0004, or ADRs 3 and 4
                found.update({m.start(3) + n.start(): (m.start(3) + n.end(), int(n[0])) for n in re.finditer(r"\d+", m[3]) if (n[0][0] == "0") == (m[2][0] == "0")})
        for m in re.finditer(r"(?<![\w./#-])0\d{1,4}(?![\w-]|[./]\d)", line) if bare else ():
            found.setdefault(m.start(), (m.end(), int(m[0])))
        return sorted(out + [Named(a, b, n, None, None) for a, (b, n) in found.items()], key=lambda n: n.start)

    def meant(self, shelf, n):
        """The records that a place may mean, seen from a record of this folder."""
        if n.target:
            return [n.record] if n.record else []
        return shelf.by.get(n.number) or [r for s in self.shelves for r in s.by.get(n.number, [])]

    def connect(self, r):
        """Which records this one replaces, and which ones replace it, by its own words. A part of a decision that was replaced leaves the rest in force."""
        status = r.fields.get("status")
        for i, line in enumerate(x.partition(" (was ")[0] for x in r.lines):
            m = CHAIN.match(line) or (re.search(VERB, line, re.I) if status and i == status.line else None)
            for n in self.named(r.path.parent, " " * m.end() + line[m.end():], True) if m else ():
                shown, found = n.target.name if n.target else padded(r.digits or "0001", n.number), [x for x in self.meant(r.shelf, n) if x is not r]
                if not PARTLY.search(line):
                    (r.old if m["old"] else r.new).append(Chain(i, shown, found))
                elif m["old"] and len(found) == 1 and r.state not in ("open", "gone"):
                    found[0].partly.append(r.short)

    def standing(self, r):
        """What a record is worth today (force, open, gone, replaced or unread), and what does not fit together."""
        if r.text is None:
            return "unread", f"{r.short} could not be read"
        if r.state in ("open", "gone"):
            return r.state, ""
        if r.state != "replaced":
            return ("replaced", f'{r.short} still says "{clip(r.status, 40)}", but {r.heirs[0].short} replaces it') if r.heirs else ("force", "")
        dead = next((c.shown for c in r.new if not c.targets), "")
        text = f"{r.short} was replaced by {dead}, which does not exist here" if dead else f"{r.short} was replaced, but does not say by what"
        return "replaced", "" if (r.new or r.heirs) and not dead else text

    def branches(self, shelf):
        """[(file names, branches)] of this folder on every local and known remote branch."""
        heads, trees = collections.defaultdict(list), collections.defaultdict(list)
        for row in (git("for-each-ref", "--format=%(objectname) %(refname)", "refs/heads", "refs/remotes", cwd=self.top) or "").splitlines():
            if not row.endswith("/HEAD"):
                heads[row.split(" ", 1)[0]].append(re.sub(r"^refs/(?:heads|remotes)/", "", row.split(" ", 1)[1]))
        asked = "".join(f"{commit}:{'' if shelf.rel == '.' else shelf.rel}\n" for commit in heads).encode("utf-8", "surrogateescape")
        for commit, row in zip(heads, (git("cat-file", "--batch-check=%(objectname) %(objecttype)", cwd=self.top, data=asked) or "").splitlines()):
            if row.endswith(" tree"):  # Most branches have the same folder, and each one is read once
                trees[row.split()[0]] += heads[commit]
        self.count = sum(map(len, heads.values()))
        return [((git("ls-tree", "--name-only", "-z", tree, cwd=self.top) or "").split("\0"), names) for tree, names in trees.items()]

    def used(self, shelf):
        """[(number, 1 for a file here or 0, place)] for every number that is taken, the highest last."""
        seen, index = [(r.number, 1, r.rel) for r in shelf.records if r.digits], shelf.index
        away = {r.number for s in self.shelves if s is not shelf for r in s.records} - set(shelf.by)  # Probably means the record of another part
        for path, lines, bare in [(r.path, r.lines, False) for r in shelf.records] + ([(index.path, index.lines, True)] if index else []):
            for i, line in enumerate(lines):
                for n in self.named(path.parent, line, bare or bool(CHAIN.match(line))):
                    if n.number is not None and (n.target.parent == shelf.path if n.target else n.number not in away):
                        seen.append((n.number, 0, f"{self.rel(path)}:{i + 1}"))
        seen += [(number_of(f), 0, f"{f} on {names[0]}") for files, names in (self.branches(shelf) if self.top else ()) for f in files if number_of(f) is not None]
        return sorted(seen, key=lambda s: s[:2])

    def one(self, folder):
        """The folder that a new record or an index belongs to: the nearest one. None if there is none yet."""
        near = {}
        for s in self.chosen if folder else self.shelves:
            owner = next(p for p in (s.path, *s.path.parents) if p == self.base or not FOLDER.match(p.name) and p.name not in AROUND)
            if folder or owner in (self.here, *self.here.parents):
                near.setdefault((bool(s.records), len(owner.parts)), []).append(s)
        near = near[max(near)] if near else self.shelves if self.here == self.base else []
        if len(near) == 1 or not self.shelves:
            return near[0] if near else None
        print("Several folders have records. Say which one is meant with --folder:")
        print(clean("\n".join(f"  {s.rel} ({len(s.records)} records)" for s in self.shelves)))
        sys.exit(3)

    def pick(self, name):
        """The record that a number or a file name stands for."""
        exact, m = self.at.get(os.path.normcase(self.near(name))), re.fullmatch(r"(?:ADR)?[-_ #]?0*(\d{1,5})", name.strip(), re.I)
        found = [exact] if exact else [r for s in self.chosen for r in s.records if (r.number == int(m[1]) if m else name in (r.name, r.stem))]
        if len(found) != 1:
            print(clean(f"{name} can mean {len(found)} records. Name the file:" if found else f"There is no record {name} here."))
            print(clean("\n".join("  " + r.rel for r in found[:20])))
            sys.exit(3 if found else 1)
        return found[0]


# ---------- the index ----------

class Index:
    """The lines of a README or an index file that list records."""

    def __init__(self, lib, shelf, path):
        self.path, self.rel, self.lines, self.entries = path, lib.rel(path), visible(read_text(path, BIG) or ""), []
        for i, line in enumerate(self.lines):
            n = next((n for n in lib.named(path.parent, line) if n.target), None) if re.match(r"\s{0,8}(?:[-*+|]|\d{1,4}[.)]\s)", line) else None
            self.entries += [Entry(i, n.start, max(line.find(")", n.end) + 1, n.end), n.record, n.number, n.target)] if n else []
        listed = {e.record for e in self.entries}
        for k, e in enumerate(self.entries):  # A dead link whose number belongs to one record that is not listed: that file was renamed
            same = [r for r in shelf.by.get(e.number, []) if r not in listed] if not e.record and e.number is not None else []
            self.entries[k] = e._replace(record=same[0]) if len(same) == 1 else e
        listed = {e.record for e in self.entries}
        self.missing = [r for r in shelf.records if r not in listed] if self.entries else []

    def status(self, e):
        """(start, end) of the status that an entry gives. "Open banking" is a title, and "open" is a status."""
        line, title = self.lines[e.line][:e.at] + "x" * (e.end - e.at) + self.lines[e.line][e.end:], e.record.title.lower()
        at = line.lower().find(title, e.end)
        m = TOLD.search(line if at < 0 else line[:at] + "x" * len(title) + line[at + len(title):])
        return m.span("text") if m and e.record.state else (0, 0)


def stale(r, told, size):
    """Does an index line, seen from its status on, say something else than the record, or hide that a part of the decision was replaced?"""
    return state(told[:size]) != r.state or bool(PARTLY.search(r.status)) and not PARTLY.search(told)


def link_to(folder, record):
    path = slash(os.path.relpath(record.path, folder))
    return quote(path) if re.search(r"[\s()<>]", path) else path


def swap(text, old, new):
    """The text with everything that stands for one record changed to another one. None if it holds other words."""
    text, found = text.replace("\0", ""), []
    for a, b in ((old.stem, new.stem), (old.title, new.title), (plain(old.status), plain(new.status)), (old.date, new.date)):
        at = text.lower().find(a.lower()) if a else -1
        if at >= 0:
            found.append(like(text[at:], b))
            text = f"{text[:at]}\0{len(found) - 1}\0{text[at + len(a):]}"
    m = re.search(rf"(?<![\w\0])0*{old.number}(?![\w\0])", text)
    if m and new.digits:
        found.append(padded(m[0], new.number))
        text = f"{text[:m.start()]}\0{len(found) - 1}\0{text[m.end():]}"
    return None if re.search(r"\w", re.sub(r"\0\d\0|\bADR\b", "", text, flags=re.I)) else re.sub(r"\0(\d)\0", lambda m: found[int(m[1])], text)


def fresh(folder, line, e, new):
    """(an index line for a record in the form of entry `e`, how many parts of that entry have no meaning for it)"""
    title = new.title.replace("|", "\\|")
    own = f"[{(swap(LINK.match(line, e.at)[1], e.record, new) or title).translate({91: '(', 93: ')'})}]({link_to(folder, new)})"
    if not line.lstrip().startswith("|"):
        rest = swap(line[e.end:], e.record, new)
        return line[:e.at] + own + (rest if rest is not None else "" if title in own else " - " + title), int(rest is None)
    cells, lost = re.split(r"((?<!\\)\|)", line[:e.at] + "\1" + line[e.end:]), []
    for k, cell in enumerate(cells):
        if "\1" not in cell and cell.strip(" |"):
            text = swap(cell.replace("\\|", "|"), e.record, new)
            lost += [k] if text is None else []
            cells[k] = "  " if text is None else text.replace("|", "\\|")
    if lost and title not in own + "".join(cells):
        cells[lost[0]] = f" {title} "
    return "".join(cells).replace("\1", own), len(lost)


def rebuild(shelf):
    """(the lines of the index, the lines as the files have it, the encoding). Order, other columns and all other text stay."""
    index = shelf.index
    raw, encoding = load(index.path) if index else ([], "utf-8")
    entries, out, add, eol = index.entries if index else [], list(raw), collections.defaultdict(list), "\r" * bool(raw and raw[0].endswith("\r"))
    for e in entries:
        line, r = raw[e.line], e.record
        a, b = index.status(e) if r else (0, 0)
        if b and stale(r, line[a:], b - a):
            line = line[:a] + like(line[a:], plain(r.status).replace("|", "\\|")) + line[b:]
        if r and r.path != e.target:
            line = line[:e.at] + f"[{LINK.match(line, e.at)[1]}]({link_to(shelf.path, r)})" + line[e.end:]
        out[e.line] = line if r else None
    known = [e for e in entries if e.record]
    if not known:
        kept, cell = "\n".join(x for x in out if x is not None).rstrip() or "# Decisions", lambda text: plain(text).replace("|", "\\|")
        rows = [f"| [{r.short}]({link_to(shelf.path, r)}) | {cell(r.title)} | {cell(r.status)} | {r.date} |" for r in shelf.records]
        return raw, [*kept.split("\n"), *(x + eol for x in ("", "| ADR | Title | Status | Date |", "|---|---|---|---|", *rows)), ""], encoding
    falling = known[0].record.key > known[-1].record.key  # The newest first
    model = min(known, key=lambda e: (e.record.path != e.target, fresh(shelf.path, index.lines[e.line], e, e.record)[1], -e.line))
    for r in sorted(index.missing, key=lambda r: r.key, reverse=falling):
        after = max((e.line for e in known if (e.record.key < r.key) != falling), default=known[0].line - 1)
        add[after].append(fresh(shelf.path, index.lines[model.line], model, r)[0].rstrip() + eol)
    return raw, add[-1] + [x for i, line in enumerate(out) for x in [line] * (line is not None) + add[i]], encoding


# ---------- showing and writing ----------

def load(path):
    """(lines with their own line ends, encoding) of a file, if it can be written back without a loss."""
    try:
        data = path.read_bytes()
        text, encoding = decode(data)
        may = os.access(path, os.W_OK)
        if may and text is not None and text.encode(encoding) == data:
            return text.split("\n"), encoding
        why = "its encoding is not clear" if may else "it is write-protected"
    except (OSError, UnicodeError) as e:
        why = getattr(e, "strerror", None) or "its encoding is not clear"
    sys.exit(clean(f"{slash(path)} cannot be changed safely: {why}. Nothing was changed."))


def finish(lib, changes, write):
    """Show every change. With `write`, make all of them or none. changes: {path: (old lines, new lines, encoding)}"""
    for path, (old, new, _) in changes.items():
        for what, a, b, c, d in difflib.SequenceMatcher(None, old, new, False).get_opcodes():
            if what != "equal":
                say(f"{lib.rel(path)}:{a + 1}" + "".join(f"\n  - {x.rstrip()[:400]}" for x in old[a:b]) + "".join(f"\n  + {x.rstrip()[:400]}" for x in new[c:d]))
    if not write:
        print("Nothing was changed. Show this to the user, and after a yes run the same command with --write.")
        return 0
    done = []
    try:
        for path, (_, new, encoding) in changes.items():
            done.append((path, path.read_bytes() if path.exists() else None))
            path.write_bytes("\n".join(new).encode(encoding))
    except (OSError, UnicodeError) as e:
        for file, before in done:
            with contextlib.suppress(OSError):  # The one that failed may not exist
                file.unlink() if before is None else file.write_bytes(before)
        sys.exit(clean(f"Nothing was changed: {lib.rel(path)} could not be written ({getattr(e, 'strerror', None) or e})."))
    print(clean("Written: " + ", ".join(map(lib.rel, changes))))
    return 0


# ---------- commands ----------

def cmd_current(a):
    lib, left = Library(a.folder), collections.defaultdict(list)
    records = [r for s in lib.chosen for r in s.records]
    odd = [lib.standing(r)[1] for r in records if lib.standing(r)[1]]
    for r in records:
        if lib.standing(r)[0] == "force":
            part = f", {clip(plain(r.status), 160)}" if PARTLY.search(r.status) else f", partly replaced by {', '.join(r.partly)}" * bool(r.partly)
            unsure = part if r.state else f', status "{clip(r.status, 40)}"' if r.status else ", no status"
            say(f"{r.digits}  {r.title}  ({r.date or 'no date'}{unsure})  {r.rel}".strip())
        else:
            left[lib.standing(r)[0]].append(r.short)
    if odd:
        say("NOT CERTAIN: " + ". ".join(odd) + ".")
    if left:
        words = {"open": "only proposed", "gone": "rejected or given up", "replaced": "replaced", "unread": "not readable"}
        say("Not in force: " + "; ".join(f"{len(v)} {words[k]} ({', '.join(v[:15])}{', ...' if len(v) > 15 else ''})" for k, v in left.items()))
    for note in lib.notes:
        say("NOTE: " + note)
    if not records:
        print(clean(f"No decision records below {slash(a.folder or lib.base)}. Looked for folders named adr, decisions and similar, and for .adr-dir. "
                    "--folder names another one."))
    return 0 if records else 3


HINTS = {"context": "{What forces a decision now. Facts and limits, 2 to 5 sentences}", "drivers": "{What the choice has to achieve}",
         "decision": "{What we do, in the present tense, 1 to 3 sentences}", "consequences": "{What gets easier, what gets harder, and the main risk that was named, with what is done about it}",
         "options": "- {Rejected option, what spoke for it, why not, and where that was said. Without a source write: not known}", "who": "{who decided, by name}"}
SPLIT = re.compile(r"(positive|negative|neutral|good|bad|benefit|drawback|cost|risk)", re.I)      # headings by which a project divides the consequences
OURS = "# ADR-0001: x\n\n**Date**: x\n**Status**: x\n**Deciders**: x\n\n## Context\nx\n\n## Decision\nx\n\n## Alternatives considered\nx\n\n## Consequences\nx"


def skeleton(records, number, title, status, day, late):
    """The text of a new record, in the form of the most complete of the last five."""
    m = max(records[-5:], key=lambda r: (r.score, r.key), default=None)
    m = m if m and m.score > 2 else Record(Path("0001-x.md"), "", OURS)  # Our own short form, if no form can be recognized
    fill = {**HINTS, "date": day, "status": like(m.status or "x", status)}
    out, seen, first = [], set(), min([p[1] for p in m.parts] or [len(m.lines)])
    for i, line in enumerate(m.lines[:first]):
        got = field_in(line)
        if m.heading and i == m.line:
            label = m.label["open"] + padded(m.label["digits"], number) + m.label["sep"] if m.label else ""
            out += [f"{'#' * m.level} {label}{title}"] + (["", f"Written afterwards, on {TODAY}."] if late else [])
        elif got and got[0] in ("status", "date", "who"):
            rest = line[got[4]:]  # A quotation mark, or the two spaces that break a line
            out.append(line[:got[3]] + " " * line[:got[3]].endswith(":") + fill[got[0]] + (rest if len(rest) < 3 or line.lstrip()[0] == "|" else ""))
        elif not line.strip() or i < m.front and line.strip() == "---" or RULE.match(line) or i + 1 < first and RULE.match(m.lines[i + 1]):
            out.append(line)
        elif any(f.line == i for role, f in m.fields.items() if role in ("status", "date", "who")):  # The values under the names of a table
            for role, f in sorted(((role, f) for role, f in m.fields.items() if f.line == i), key=lambda x: -x[1].start):
                line = line[:f.start] + (fill[role] if role in ("status", "date", "who") else "") + line[f.end:]
            out.append(line)
    if not m.heading:  # Its title is underlined with ====, or missing
        at = out.index("---", 1) + 1 if m.front else 0
        out[at:at] = [f"# {f'{number}. ' if number else ''}{title}", ""]
    for kind, i, stop, level, name in m.parts:
        if kind in fill and kind not in seen and len(name.split()) < 5:
            chosen = "- {The option that was chosen}\n" if kind == "options" and re.search(r"options", name, re.I) else ""
            also = "\n\n" + HINTS["options"][2:] if kind == "decision" and not any(p[0] == "options" for p in m.parts) else ""
            split = [f"{'#' * x[3]} {x[4]}\n- {{What was said about it. Without a source write: not known}}" for x in m.parts if kind == "consequences" and i < x[1] < stop and SPLIT.match(x[4])]
            out += ["", f"{'#' * level} {name}"] + [""] * (i + 1 < len(m.lines) and not m.lines[i + 1].strip()) + ["\n".join(split) or chosen + fill[kind] + also]
            seen.add(kind)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip() + "\n"


def file_name(records, number, title):
    """The name of the new file, built like the newest name that is there."""
    last = next((r for r in reversed(records) if r.digits), records[-1]) if records else Record(Path("0001-x.md"), "", "")
    p = last.parsed.groupdict() if last.parsed else {"slug": last.stem}
    gap = next((c for c in "- _" if c in (p["slug"] or "")), "-")
    words = "".join(c if unicodedata.category(c)[0] in "LNM" else " " for c in re.sub(r"['\u2019]", "", title)).split() or ["decision"]
    while len(words) > 1 and len(gap.join(words)) > 70:
        words.pop()
    slug = gap.join(words)[:70] if any(map(str.isupper, p["slug"] or "")) else gap.join(words)[:70].lower()
    lead = padded(last.digits, number) if last.digits else TODAY.strftime("%Y{0}%m{0}%d".format(p["mark"])) if last.parsed else ""
    return f"{p.get('prefix') or ''}{lead}{p.get('sep') or '-' * bool(lead)}{slug}{last.path.suffix}"


def cmd_new(a):
    lib, title = Library(a.folder), " ".join(clean(a.title).split()).rstrip(".")
    shelf = lib.one(a.folder) or Shelf(lib.base / "docs" / "adr", "docs/adr")
    if not title:
        sys.exit("The title is empty. It says what is decided, for example: Store prices as whole cents")
    records = [r for r in shelf.records if r.text] or [r for s in lib.shelves for r in s.records if r.text]
    used = lib.used(shelf)
    number = used[-1][0] + 1 if used else 1
    late = bool(a.decided) and (a.decided == "not known" or (TODAY - when(a.decided)).days > DAYS)
    path = shelf.path / file_name(records, number, title)
    text = skeleton(records, number, title, a.status or ("accepted" if a.decided else "proposed"), a.decided or str(TODAY), late)
    say(f"FILE: {lib.rel(path)}" + ("" if shelf.path.is_dir() else " (the folder is new)"))
    if not records or any(r.digits for r in records):
        say(f"NUMBER: {number}, " + (f"because {used[-1][0]} is taken: {used[-1][2]}" if used else "the first")
            + ". Looked at file names, index and text of the records, " + (f"and all branches ({lib.count}, remote ones as of the last fetch)" if lib.top
               else "but not at other branches, because this is no git repository"))
    print("-" * 20 + "\n" + clean(text) + "-" * 20)
    if not a.write:
        print("Nothing was written. Fill in the places in { } and show the draft to the user. After a yes, --write makes this file.")
        return 0
    try:
        shelf.path.mkdir(parents=True, exist_ok=True)
        with open(path, "x", encoding="utf-8", newline="\n") as f:
            f.write(text)
    except OSError as e:
        sys.exit(clean(f"Not written: {lib.rel(path)} ({e.strerror or e})."))
    print(clean(f"Written: {lib.rel(path)}. Put the agreed text in, then run {'index --write and ' * bool(shelf.index and shelf.index.entries)}check."))
    return 0


def cmd_replace(a):
    lib = Library(a.folder)
    old, new = lib.pick(a.old), lib.pick(a.new)
    was = [t for c in old.new for t in c.targets if t is not new]
    no = "Both names mean the same record" if old is new else \
        f"{old.short} says that it replaces {new.short}, so this would be a circle" if any(new in c.targets for c in old.old) else \
        f'{new.short} is not in force ({plain(new.status) or "replaced"}), so {old.short} still counts' if lib.standing(new)[0] != "force" else \
        f"{new.short} ({new.date}) is older than {old.short} ({old.date}). The order is: replace OLD NEW" \
        if old.decided and new.decided and new.decided < old.decided else \
        f"{old.short} was already replaced by {was[0].short}. If {new.short} replaces that one, use: replace {was[0].short} {new.short}" if was else ""
    if no:
        sys.exit(clean(no + ". Nothing was changed."))
    words = "\n".join(x for r in old.shelf.records for x in r.lines)
    house = not re.search(r"supersede|\bADR|\baccepted\b|\bproposed\b", words, re.I)  # A folder with words of its own gets no foreign ones
    by = "superceded by" if re.search("superceded", words, re.I) else "replaced by" if house or not re.search("supersede", words, re.I) and re.search(r"\breplaced by\b", words, re.I) \
        else "superseded by"  # adr-tools spells it with a c
    keeps = " ".join(clean(a.keeps or "").split()).rstrip(".")

    def link(r, source):
        name = r.digits if r.digits and house else f"ADR-{r.digits}" if r.digits else r.title
        if r.label:
            name = r.label["open"].strip("[ ") + r.label["digits"] if r.label["word"] else f"{r.label['digits']}. {r.title}" if "." in r.label["sep"] else name
        return f"[{name}]({link_to(source.path.parent, r)})"

    def fit(r, line, at, text):
        """The text as it can stand here. In the front matter a colon or # needs quotation marks around it, and the same mark inside would end them."""
        mark = line[at - 1:at]
        if r.fields["status"].line >= r.front or mark not in ('"', "'") and not re.search(r"^\W|:(?:\s|$)|\s#", text):
            return text
        text = text.replace("'", "''") if mark == "'" else text.replace("\\", "\\\\").replace('"', "'")
        return text if mark in ('"', "'") else f'"{text}"'

    def change(r, at, rows, instead=0):
        lines, encoding = load(r.path)
        return lines, lines[:at + 1 - instead] + [x + "\r" * lines[0].endswith("\r") for x in rows] + lines[at + 1:], encoding

    changes, f, text = {}, old.fields.get("status"), f"{by} {link(new, old)}"
    rest = STATE.sub("", old.value("status"), count=1)  # Who accepted it, when, and what it amends stays readable behind the new status
    rest = re.sub(r"\bby\b", "", CITE.sub("", LINK.sub("", rest))) if old.state == "replaced" else rest
    text += f" (was {f.text})" if f and re.search(r"\w", rest) else ""
    if keeps:  # Only a part is replaced, so the old one stays in force and says what of it
        if not f or old.state == "replaced":
            sys.exit(clean(f"--keeps needs a status that says that {old.short} is in force. Nothing was changed."))
        text = f"{f.text}, partly {by} {link(new, old)}. Still holds: {keeps}"
    if f and (old.state != "replaced" or not any(new in c.targets for c in old.new)):
        changes[old.path] = change(old, f.line, [old.raw[f.line][:f.start] + fit(old, old.raw[f.line], f.start, like(f.text, text)) + old.raw[f.line][f.end:]], 1)
    elif not f:
        changes[old.path] = change(old, old.line, ["", f"**Status**: {text}"])
    f, text, verb = new.fields.get("status"), link(old, new) + " in part" * bool(keeps), by[:-4] + "s"
    below = bool(f and RULE.match("".join(new.lines[f.line + 1:f.line + 2])))  # Never between the first row of a table and the line under it
    got, rows = field_in(new.lines[f.line]) if f else None, ["", f"{verb.capitalize()} {text}"]
    if got and got[0] == "status":  # A line in the form of the status, with another name and value
        line = new.raw[f.line]
        end = line[got[4]:] if f.line >= new.front else line[got[3] - 1].strip(" \t:")  # Without the comment behind the status
        rows = [line[:got[1]] + like(line[got[1]:], verb) + line[got[2]:got[3]] + fit(new, line, got[3], text) + end]
    if any(old in c.targets for c in new.old):
        print(clean(f"{new.rel} already says that it {verb} {old.short}."))
    else:
        changes[new.path] = change(new, f.line + below if f else new.line, rows)
    if not changes:
        print("Nothing to do: both records already name each other.")
        return 0
    finish(lib, changes, a.write)
    listed = any(r.shelf.index and r.shelf.index.entries for r in (old, new))
    print(f"Then run {'index --write and ' * listed}check." * a.write)
    return 0


def doubles(lib, shelf):
    """Numbers that two records have."""
    free = (lib.used(shelf) or [(0,)])[-1][0] + 1
    for _, same in sorted((n, rs) for n, rs in shelf.by.items() if n is not None and len(rs) > 1):
        sure = all(r.decided for r in same) and len({r.decided for r in same}) == len(same)
        first, *rest = sorted(same, key=lambda r: r.decided) if sure else same
        for r in rest:
            which = "which is older" if sure else "and the dates do not show which came first"
            yield "NUMBERS", r.rel, r.line, f"{r.digits} is also the number of {first.name}, {which}. Repair: renumber {r.rel} {free}"
            free += 1


def relations(lib, shelf):
    """Links between records that lead nowhere, or that only one side knows."""
    for r in shelf.records:
        at = r.fields["status"].line if "status" in r.fields else r.line
        if r.text is None:
            yield "NOT READ", r.rel, 0, "is no text, is larger than 2 MB, or is a link that leads out of the project"
        for x in r.heirs:
            if r.state != "replaced" or not any(x in c.targets for c in r.new):
                yield "LINKS", r.rel, at, f'{r.short} says "{clip(plain(r.status), 60)}", but {x.short} replaces it. Repair: replace {r.short} {x.short}'
        if r.state == "replaced" and not r.new and not r.heirs:
            yield "LINKS", r.rel, at, f"{r.short} was replaced, but does not say by what"
        for t in {t: 0 for c in r.new for t in c.targets}:
            if not any(r in lib.meant(t.shelf, n) for x in t.lines for n in lib.named(t.path.parent, x, bool(CHAIN.match(x)))):
                yield "LINKS", t.rel, t.line, f"does not name {r.short}, which says that it was replaced by {t.short}. Repair: replace {r.short} {t.short}"
        for i, line in enumerate(r.lines):
            for n in lib.named(r.path.parent, line, bool(CHAIN.match(line))):
                if not lib.meant(shelf, n):
                    yield "LINKS", r.rel, i, f"names {n.target.name if n.target else padded(r.digits or '0001', n.number)}, which does not exist here"


def listed(lib, shelf):
    """What the index says and the files do not, and the other way round."""
    index = shelf.index
    for e in index.entries if index else ():
        r, (a, b) = e.record, index.status(e) if e.record else (0, 0)
        if not r or r.path != e.target:
            yield "INDEX", index.rel, e.line, f"names {e.target.name}, which " + (f"is now {r.name}" if r else "does not exist")
        if b and stale(r, index.lines[e.line][a:], b - a):
            yield "INDEX", index.rel, e.line, f'says "{plain(index.lines[e.line][a:b])}" for {r.short}, the record says "{clip(plain(r.status), 60)}"'
    if index and index.missing:
        names = [r.name for r in index.missing]
        yield "INDEX", index.rel, index.entries[-1].line, f"has no entry for {', '.join(names[:12])}" + (f" and {len(names) - 12} more" if len(names) > 12 else "")
    elif index and not index.entries:
        lib.notes.append(f"{index.rel} has no list with links to the records, so there was nothing to compare")


def contents(lib, shelf):
    """Missing fields, places that were never filled in, and long records."""
    good = [r for r in shelf.records if r.text is not None]
    lacks = {r: r.lacks() for r in good}
    never = [x for x in lacks[good[0]] if all(x in v for v in lacks.values())] if len(good) > 2 else []
    for r in good:
        gaps, missing = [i for i, line in enumerate(r.lines) for _ in GAP.finditer(line)], [x for x in lacks[r] if x not in never]
        if missing:
            yield "MISSING", r.rel, r.line, ", ".join(missing)
        if gaps:
            yield "MISSING", r.rel, gaps[0], f"{len(gaps)} places in {{ }} are not filled in"
        if r.words > WORDS:
            yield "TOO LONG", r.rel, r.line, f"{r.words} words, the limit is {WORDS}"
    lib.notes += [f"{shelf.rel}: {x} in any of the {len(good)} records. That is the style here, so it does not count" for x in never]


def history(lib, path, *options):
    """{file: (day it entered git, whether git has an earlier commit)}"""
    out, entry = {}, None
    log = ("log", "-z", "--diff-filter=A", "--name-only", "--date=short", "--format=%x01%ad %P", *options, "--", path)
    for part in (git("--literal-pathspecs", *log, cwd=lib.top) or "").split("\0"):
        if "\x01" in part:
            entry = when(part), bool(part.strip().partition(" ")[2])
        elif part.strip("\n"):
            out[part.strip("\n")] = entry  # The newest comes first, so the oldest one stays
    return out


def dates(lib, shelf):
    """Records that were written long after the decision and do not say so."""
    late, unknown, moved = [r for r in shelf.records if r.decided and not any(map(AFTERWARDS.search, r.lines))], 0, 0
    born = history(lib, shelf.rel, "--no-renames") if late and lib.top else {}
    for r in late:
        day, sure = (when(r.value("written")), True) if r.value("written") else born.get(r.rel, (None, False))
        if sure and day and not r.value("written") and (day - r.decided).days > DAYS and moved < 40:  # Moved here from elsewhere? Then the first day counts
            moved += 1
            day, sure = [(day, sure), *history(lib, r.rel, "--follow", "-M").values()][-1]
        if not sure or not day:
            unknown += 1
        elif (day - r.decided).days > DAYS:
            line = r.fields["date"].line if "date" in r.fields else r.line
            text = f"decided {r.date}, written {day}, {(day - r.decided).days} days later. Say near the top that it was written afterwards"
            yield "WRITTEN LATER WITHOUT SAYING SO", r.rel, line, text
    if unknown and lib.top:
        lib.notes.append(f"{shelf.rel}: git does not show when {unknown} of the records were written. They came with its first commit, or are not in it")


def cmd_check(a):
    lib, faults = Library(a.folder), 0
    for shelf in lib.chosen:
        found = collections.defaultdict(list)
        for part in (doubles, relations, listed, contents, dates):
            for kind, rel, line, text in part(lib, shelf):
                found[kind].append(f"  {rel}:{line + 1}  {text}")
        count = sum(map(len, found.values()))
        faults += count
        say(f"{shelf.rel}: {len(shelf.records)} record{'s' * (len(shelf.records) != 1)}, {count or 'no'} fault{'s' * (count != 1)}")
        for kind in ("NUMBERS", "LINKS", "INDEX", "NOT READ", "MISSING", "WRITTEN LATER WITHOUT SAYING SO", "TOO LONG"):
            if found[kind]:
                print(kind + (". Repair: index --write" if kind == "INDEX" else ""))
                say("\n".join(found[kind][:None if a.all else 15]))
                if len(found[kind]) > 15 and not a.all:
                    print(f"  and {len(found[kind]) - 15} more, shown by --all")
    if not lib.top:
        lib.notes.append("this is no git repository, so other branches and the day each record was written were not looked at")
    for note in lib.notes:
        say("NOTE: " + note)
    if not lib.chosen:
        print(clean(f"No decision records below {slash(a.folder or lib.base)}."))
        return 3
    return 1 if faults else 0


def cmd_index(a):
    lib = Library(a.folder)
    shelf = lib.one(a.folder)
    if not shelf or not shelf.records:
        print("No decision records here, so there is nothing to list.")
        return 3
    path = shelf.index.path if shelf.index else shelf.path / "README.md"
    numbers = {r.digits for r in shelf.records if r.digits}
    rows = [i for i, x in enumerate(shelf.index.lines) if (x.strip(" \t|*-").split() or [""])[0].strip("|.:") in numbers] if shelf.index and not shelf.index.entries else []
    if len(rows) > 1:  # A second list below it would only confuse
        print(clean(f"{lib.rel(path)} has a list of its own, without links, from line {rows[0] + 1} to {rows[-1] + 1}. Keep it by hand and in its form: add the new row and correct the status "
                    "of a record that changed. Nothing was written."))
        return 3
    raw, new, encoding = rebuild(shelf)
    if raw == new:
        print(clean(f"{lib.rel(path)} already matches the files."))
        return 0
    return finish(lib, {path: (raw, new, encoding)}, a.write)


def naming(lib, r):
    """Files that may name this record: found by git, or everything below the top folder."""
    out = git("grep", "-l", "-z", "-I", "-i", "-F", "--untracked", "-e", "adr", "-e", r.stem, cwd=lib.top, timeout=120) if lib.top else None
    found = [lib.top / f for f in out.split("\0") if f] if out else []
    for here, dirs, files in os.walk(lib.base) if not out else ():
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        found += [Path(here) / f for f in files]
    return sorted({*found, *(x.path for s in lib.shelves for x in s.records), *(p for s in lib.shelves for p in s.indexes)})


def cmd_renumber(a):
    lib = Library()
    r = lib.pick(a.file)
    if r.number is None:
        sys.exit("This record has no number.")
    used = lib.used(r.shelf)
    taken = [place for n, _, place in used if n == a.number]
    if taken:
        sys.exit(clean(f"{a.number} is taken: {taken[0]}. The next free number is {used[-1][0] + 1}."))
    path = r.path.with_name(r.name[:r.parsed.start("digits")] + padded(r.digits, a.number) + r.name[r.parsed.end("digits"):])
    rivals = [x for s in lib.shelves for x in s.by.get(r.number, []) if x is not r]
    whole = lambda stem: rf"(?<![\w-]){re.escape(stem)}(?![\w-])"
    theirs = re.compile("|".join(whole(x.stem) for x in rivals) or r"(?!)")
    label = re.compile(rf"(\[[^\[\]\n]{{0,80}}?(?<!\d))(0*{r.number})(?!\d)(?=[^\[\]\n]{{0,300}}\]\([^()\n]{{0,400}}{whole(path.stem)})")
    sure, unclear, changes = {}, {}, {}
    for file in naming(lib, r):
        other = lib.at.get(os.path.normcase(file))
        for i, line in enumerate((read_text(file, BIG) or "").split("\n")):
            if str(r.number) not in line or other and other is not r and i == other.line:
                continue  # The heading of another record names that one
            first = label.sub(lambda m: m[1] + padded(m[2], a.number), re.sub(whole(r.stem), lambda m: path.stem, line))
            if other is r and i == r.line and r.label:
                first = first.replace(r.label["digits"], padded(r.label["digits"], a.number), 1)
            second, clear = first, [m.span() for m in theirs.finditer(first)]  # The file name of another record leaves no doubt
            for n in reversed(lib.named(file.parent, first, bool(other and CHAIN.match(line)))):
                if not n.target and n.number == r.number and not any(a <= n.start < b for a, b in clear):
                    second = second[:n.start] + padded(second[n.start:n.end], a.number) + second[n.end:]
            at = next((k for k, (x, y) in enumerate(zip(line, second)) if x != y), 0)
            shown = "..." * (at > 70) + clip(line[max(at - 70, 0):], 150)
            if first != line:
                sure[f"{lib.rel(file)}:{i + 1}"] = file, i, first, shown
            if second != first:
                unclear[f"{lib.rel(file)}:{i + 1}"] = file, i, second, shown
    asked = list(unclear) if a.places == ["all"] else [] if a.places == ["none"] else [slash(x) for x in a.places or []]
    unknown = [x for x in asked if x not in unclear]
    if unknown:
        sys.exit(clean(f"Not among the unclear places: {', '.join(unknown)}. Nothing was changed."))
    say(f"{r.rel} becomes {lib.rel(path)}")
    for title, places in (("CHANGE WITH IT, because they carry its file name or its heading", sure),
                          (f"UNCLEAR, can also mean {', '.join(x.name for x in rivals)}" if rivals else "NAME THE NUMBER, and no other record has it", unclear)):
        if places:
            say(title + "".join(f"\n  {place}  {shown}" for place, (_, _, _, shown) in places.items()))
    print("Not searched: commit messages, pull requests, other branches")
    if not a.write or a.places is None:
        print("Nothing was changed. " + ("Read each unclear place and ask the user which ones mean this record. Then: --write --places FILE:LINE FILE:LINE "
                                         "(or none, or all)" if unclear else "After a yes from the user: --write --places none"))
        return 0
    for file, i, line, _ in [*sure.values(), *(unclear[x] for x in asked)]:
        if file not in changes:
            lines, encoding = load(file)
            changes[file] = lines, lines[:], encoding
        changes[file][1][i] = line
    changes[path] = changes.pop(r.path, None) or (load(r.path)[0], *load(r.path))  # The old file goes once the new one is written
    finish(lib, changes, True)
    r.path.unlink()
    print(clean(f"Removed: {r.rel}. Left as they are: {', '.join(x for x in unclear if x not in asked) or 'none'}"))
    return 0


def decided(text):
    """The day of an earlier decision, as exact as it is known."""
    if text.strip().lower() in ("unknown", "not known"):
        return "not known"
    if not re.fullmatch(r"(?:19|20)\d\d(?:-\d\d(?:-\d\d)?)?", text) or not when(text) or text > str(TODAY):
        raise argparse.ArgumentTypeError("write 2025-03-04, 2025-03, 2025 or unknown, as exact as it is known, and no day to come")
    return text


def main():
    setup()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="what", required=True)
    parsers = {name: sub.add_parser(name) for name in ("current", "new", "replace", "check", "index", "renumber")}
    add = lambda names, *flags, **rest: [parsers[name].add_argument(*flags, **rest) for name in names.split()]
    add("new", "title", help="what is decided, in the present tense")
    add("new", "--decided", type=decided, metavar="DATE", help="the day of an earlier decision: 2025-03-04, 2025-03, 2025 or unknown")
    add("new", "--status", choices=("proposed", "accepted"), help="accepted only if the user says that it is decided")
    add("new", "--print", action="store_true", help="only show it, which also happens without --write")
    add("replace", "old", help="number or file")
    add("replace", "new", help="number or file")
    add("replace", "--keeps", metavar="TEXT", help="only a part is replaced: what of the old decision still holds")
    add("renumber", "file")
    add("renumber", "number", type=int, help="the new number")
    add("renumber", "--places", nargs="+", metavar="FILE:LINE", help="the unclear places that the user confirmed, or none, or all")
    add("check", "--all", action="store_true", help="show every fault")
    add("current new replace check index", "--folder", help="only the records in or below this folder")
    add("new replace index renumber", "--write", action="store_true", help="make the change. Without it, it is only shown")
    a = p.parse_args()
    if a.what == "new" and a.print and a.write:
        p.error("--print only shows and --write writes: name one of them")
    return globals()["cmd_" + a.what](a)


if __name__ == "__main__":
    start(main)
