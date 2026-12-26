#!/usr/bin/env python3
"""Checks, weighs and compares skills for Claude Code and the Claude apps. Reads only, no network. The one program it starts is `claude plugin eval --help`.

check FOLDER       every fault in one run, with file, line and what to do
cost FOLDER ...    words and estimated tokens: always, when used, when needed
near FOLDER        installed skills that would answer the same requests
trials FOLDER      the plan for a test with the model. It runs nothing
compare OLD NEW    what the new version adds, drops or loosens
Exit code of check and compare: 0 nothing found, 1 something to fix or loosened, 3 only things that a reader has to judge.
"""
import sys
sys.dont_write_bytecode = True
import argparse, base64, bisect, collections, difflib, importlib.util, json, math, os, re, shutil, subprocess, unicodedata, warnings
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # With PYTHONSAFEPATH=1 Python does not look here by itself
from shared import clean, clip, decode, mask, secrets, setup, slash, start

UPLOAD = "name description license compatibility metadata allowed-tools".split()  # claude.ai takes no other fields
FIELDS = UPLOAD + ("when_to_use argument-hint arguments disable-model-invocation user-invocable disallowed-tools model effort context agent background hooks paths "
                   "shell").split()
SHOWN, STANDARD = 1536, 1024  # Characters of a description: what Claude Code shows, and what the open standard and claude.ai allow
BACK = 5000                   # Tokens of a skill that come back after a long chat was shortened
SESSION = 65_000              # Tokens of one small task in a new session, from evidence/runs.csv of this project
RIVAL = 0.4                   # From this likeness on, two descriptions may compete
PROSE = (".md", ".mdx", ".markdown", ".txt", ".rst", ".adoc")
CODE = tuple(".py .sh .bash .zsh .js .mjs .cjs .ts .tsx .jsx .ps1 .psm1 .bat .cmd .rb .pl .php .go .rs .java .cs .lua .swift .kt .c .cpp .applescript".split())
CLOSED = {".git", "node_modules", "__pycache__", ".venv", "venv"}  # Never opened
ASIDE = re.compile(  # Files that belong to the project and not to what the model reads
    r"^(?:evals?|tests?|__tests__)/|(?:^|/)(?:\.|README|LICEN[CS]E|NOTICE|CHANGELOG|CONTRIBUTING|SECURITY|AUTHORS|CREDITS|THIRD.PARTY|CODE_OF_CONDUCT|TEST\.md|test_|"
    r"requirements|tsconfig|package(?:-lock)?\.json|__init__\.py|agents/[^/]*\.(?:ya?ml|toml)$)|[._]test\.\w+$", re.I)

# ---------- reading a skill ----------

KEY = re.compile(r"(?:\"([^\"]{1,80})\"|'([^']{1,80})'|([A-Za-z_][\w.-]*))[ \t]*:(?:[ \t]+(.*))?$")
INNER = re.compile(r"(?:\"[^\"]*\"|'[^']*'|[^\s\"'\[{#&*!|>%@`:-][^:#]*):(?:\s+(.*))?$")
FLOW = re.compile(r"[\[{](?:[^\[\]{}]|[\[{][^\[\]{}]*[\]}])*[\]}]\s*(?:#.*)?$")
DOUBLE, SINGLE = re.compile(r'"([^"\\]*(?:\\.[^"\\]*)*)"(?:\s+#.*|\s*)$'), re.compile(r"'([^']*(?:''[^']*)*)'(?:\s+#.*|\s*)$")
SPECIAL = re.compile(r"[{}\[\]*&#!|>%@`]|: ")


def read(first, more):
    """The value of one field, what breaks the rules of YAML in it, and what gets lost without a word: (value, broken, lost)."""
    rest, step = [r for r in more if r.strip()], lambda r: len(r) - len(r.lstrip())
    text = " ".join([first] + [r.strip() for r in rest])
    if re.fullmatch(r"[|>][+-]?\d?[+-]?(?:\s+#.*)?", first):
        bad = any(step(r) < step(rest[0]) and r.lstrip()[0] != "#" for r in rest)
        return text[len(first):].strip(), "a line is indented less than the first line of its block" if bad else "", ""
    if first[:1] in ("'", '"'):
        m = (DOUBLE if first[0] == '"' else SINGLE).match(text)
        slashes = m and first[0] == '"' and set(re.findall(r"\\(.)", m[1])) - set('0abtnvfre "/\\N_LPxuU')
        value = m[1].replace('\\"', '"').replace("''", "'") if m else text
        return value, "a backslash in double quotes" if slashes else "" if m else "the quotes do not match", ""
    rest = [r for r in rest if r.lstrip()[0] != "#"]
    if not first or first[0] == "#":
        if not rest:
            return None, "", ""
        if re.match(r"\s*(?:-(?:\s|$)|[^\s\"'\[{#][^:#]*:(?:\s|$))", rest[0]):  # A list or a map
            items = [re.sub(r"^\s*(?:-\s+)*", "", r) for r in rest]
            values = [(m[1] or "").strip() if m else r for r in items for m in [INNER.match(r)]]
            bad = any(0 < step(r) < step(rest[0]) for r in rest) or any(read(v, [])[1] for v in values if v not in ("", "-"))
            bad = bad and not any(v[:1] in ("|", ">") for v in values)
            value = [r.strip("\"'") for r in items] if rest[0].lstrip()[0] == "-" else {}
            return value, "a line inside it has a second colon, a wrong indent or a sign that needs quotes" if bad else "", ""
        return read(rest[0].strip(), rest[1:])  # The value begins in the next line
    rows = [first] + [r.strip() for r in rest]
    if FLOW.match(" ".join(rows)):
        bad = "an entry starts with a sign that needs quotes" if re.search(r"[\[{,]\s*[*&%@`|>]", first) else ""
        return tools(first) if first[0] == "[" else {}, bad, ""
    plain = [re.split(r"\s#", r)[0] for r in rows]
    signs = first[0] in "%@`*|>[{]},\"'" or re.match(r"[-?](\s|$)", first)
    bad = "a colon with a space after it, or at the end" if any(re.search(r":(?:\s|$)", r) for r in plain) else \
        f"it starts with {first[0]}" if signs else "a ` #` in the middle of it" if plain[:-1] != rows[:-1] else ""
    lost = "everything after ` #` is taken for a comment" if plain != rows else f"the word after {first[0]} is dropped" if first[0] in "&!" else ""
    value = " ".join(plain).partition(" ")[2] if first[0] in "&!" else " ".join(plain)
    return None if value in ("~", "null", "Null", "NULL") else value, bad, lost


def front(rows):
    """Reads the head of SKILL.md as Claude Code 2.1.358 does: (name -> (value, line), rows before the text, [(line, kind, words)]).
    If the head breaks a rule of YAML, Claude Code puts quotes around every value with a special character and tries again. That heals a value
    in one line and ruins one that goes on in the next line. So `strict` means healed there but refused elsewhere, and `broken` that all fields are lost."""
    fields, faults, entries, healed, bad, lost = {}, [], [], True, [], []
    if rows[0].rstrip() != "---":
        at = next((i for i, r in enumerate(rows[:60]) if r.rstrip() == "---" and KEY.match("".join(rows[i + 1:i + 2]).rstrip())), None)
        return fields, 0, [(1, "none", f"The head must start in line 1 with ---, and here it starts in line {at + 1}" if at else "There is no head with --- in line 1")]
    end = next((i for i, r in enumerate(rows[1:], 1) if "---" in r), None)
    if end is None:
        return fields, 0, [(1, "none", "The head is never closed with a second ---")]
    if not re.fullmatch(r"-{3,}\s*", rows[end]):
        faults.append((end + 1, "cut", "Claude Code ends the head at these three dashes, so the rest of this text and every later field are lost"))
        end = next((i for i in range(end, len(rows)) if rows[i].rstrip() == "---"), end)
    pad = next((len(r) - len(r.lstrip()) for r in rows[1:end] if r.strip()), 0)
    for n, row in enumerate(rows[1:end], 2):
        row = (row[pad:] if row[:pad].isspace() else row).rstrip()
        m = KEY.match(row)
        if entries and (not row or row[0] in " \t" or row in ("]", "}") or re.match(r"-(\s|$)", row) and not entries[-1][2]):
            entries[-1][3].append(row)
        elif row and row[0] != "#" and m:
            entries.append((m[1] or m[2] or m[3], n, (m[4] or "").strip(), []))
        elif row and row[0] != "#":
            healed = bad.append((n, f"This line is not a field with a value: {clip(row, 60)}"))
    for key, n, first, more in entries:
        value, broken, gone = read(first, more)
        quoted = SPECIAL.search(first) and re.fullmatch(r"[A-Za-z_-]+", key) and not (len(first) > 1 and first[0] == first[-1] and first[0] in "\"'")
        healed = healed and not (broken and not quoted or quoted and any(r.strip() for r in more))
        bad += [(n, f"`{key}`: {broken}")] if broken else []
        lost += [(n, "lost", f"`{key}`: {gone}")] if gone and not broken else []
        lost += [(n, "twice", f"`{key}` is here twice, and only the last one counts")] if key in fields else []
        fields[key] = (value, n)
    return fields, end + 1, faults + [(n, "strict" if healed else "broken", words) for n, words in bad] + lost


def tools(value):
    """allowed-tools as a list, whichever way it was written."""
    return value if isinstance(value, list) else re.findall(r"[A-Za-z_*][\w*-]*(?:\([^)\n]{0,300}\))?", str(value or ""))


def tokens(text):
    """An estimate. Four characters for a token, as Claude Code counts, two for other alphabets, one for Chinese, Japanese and Korean."""
    return len(text) / 4 if text.isascii() else sum(0.25 if c < "\u0370" else 1 if c >= "\u2e80" else 0.5 for c in text)


def about(n):
    """Two figures and no more, because it is an estimate."""
    return f"{round(n, 2 - len(str(round(n)))):,.0f}"


def fenced(rows):
    """For each row: does it belong to a code block?"""
    out, mark = [], ""
    for row in rows:
        m = re.match(r"\s*(?:(?:[-*+>]|\d+\.)\s+)*(`{3,}(?=[^`]*$)|~{3,})", row)
        out.append(bool(mark or m))
        if m and not mark:
            mark = m[1]
        elif m and m[1].startswith(mark) and not row.strip().strip("`~>- "):
            mark = ""
    return out


class Skill:
    """One skill folder: its text, its fields and its other files."""

    def __init__(self, where, alone=False):
        path = Path(where).expanduser()
        self.folder = (path.parent if path.name == "SKILL.md" and path.is_file() else path).resolve()
        if not self.folder.is_dir():
            sys.exit(f"This folder does not exist: {slash(where)}")
        names, file = os.listdir(self.folder), self.folder / "SKILL.md"
        if "SKILL.md" not in names:
            other = next((n for n in names if re.fullmatch(r"skills?\.(?:md|markdown|txt)", n, re.I)), None)
            inside = sorted(slash(p.parent.relative_to(self.folder)) for g in ("*/SKILL.md", "*/*/SKILL.md") for p in self.folder.glob(g))
            sys.exit(f"No SKILL.md in {slash(path)}." + (f" Rename {other} to SKILL.md, in exactly these letters." if other else "") +
                     (f" Skills inside it: {clip(', '.join(inside), 600)}. Name one." if inside else ""))
        try:
            text, self.coding = decode(file.read_bytes()) if file.is_file() and file.stat().st_size < 5_000_000 else (None, "")
        except OSError as e:
            sys.exit(f"SKILL.md could not be read: {e.strerror}")
        if text is None:
            sys.exit("SKILL.md is not a text file, or it is far too large.")
        self.text = text.replace("\r\n", "\n")
        self.rows = self.text.split("\n")
        self.fields, self.start, self.faults = front(self.rows)
        self.body = "\n".join(self.rows[self.start:])
        self.whole = any((self.folder / n).exists() for n in (".git", ".claude-plugin"))  # The folder is a project of its own
        self.texts, self.binary, self.links, self.closed, self.inside = {"SKILL.md": self.text}, [], [], [], []
        self.name = self.get("name") or self.folder.name
        self.manual = str(self.fields.get("disable-model-invocation", ("",))[0]).lower() in ("true", "yes", "on", "1")
        # What stands in the list that the model sees in every session
        self.always = "" if self.manual else f"- {self.name}: " + f"{self.get('description')} {self.get('when_to_use')}".strip()[:SHOWN]
        if not alone:
            self.look_around()

    def get(self, field):
        value = self.fields.get(field, (None,))[0]
        return value if isinstance(value, str) else ""

    def look_around(self):
        room, count = 20_000_000, 0
        for base, dirs, names in os.walk(self.folder):
            here = slash(os.path.relpath(base, self.folder)) + "/" if Path(base) != self.folder else ""
            if here and "SKILL.md" in names:
                self.inside.append(here[:-1])
                dirs[:] = []
                continue
            self.closed += [here + d for d in dirs if d in CLOSED - {".git", "__pycache__"}]
            names += [d for d in dirs if os.path.islink(os.path.join(base, d))]
            dirs[:] = sorted(d for d in dirs if d not in CLOSED)
            for name in sorted(here + n for n in names if here + n != "SKILL.md"):
                path, count = self.folder / name, count + 1
                try:
                    if path.is_symlink():
                        self.links.append(name)
                    elif not path.is_file() or path.stat().st_size > min(3_000_000, room) or count > 4000:
                        self.closed.append(name)
                    else:
                        data = path.read_bytes()
                        text, room = decode(data)[0], room - len(data)
                        if text is None:
                            self.binary.append(name)
                        else:
                            self.texts[name] = text.replace("\r\n", "\n")
                except OSError:
                    self.closed.append(name)


# ---------- the head and the text of SKILL.md ----------

WHEN = re.compile(r"\b(?:when(?:ever)?|if|before|after|while|during|upon|once|use (?:this|it|for|to|on|as|in|with)|used (?:to|for|when|by)|trigger\w*|invoke\w*|"
                  r"ask(?:s|ed|ing)?|requests?|mentions?|says?|wants?|needs?|activate\w*|loads? (?:at|for|this)|read (?:this |it )?first|not for|for any|"
                  r"skip (?:in|for|if))\b", re.I)
ANY = re.compile(r"\b(?:any|every|all|each)\s+(?:(?:kinds?|types?|sorts?)\s+of\s+|(?:single|other|possible)\s+)?(?:tasks?|requests?|questions?|prompts?|messages?|"
                 r"conversations?|responses?|repl(?:y|ies)|work|things?|situations?|sessions?|interactions?|problems?|jobs?|purposes?|topics?|turns?)\b"
                 r"(?!\s+(?:about|that|on|with|involving|related|of|for|in|from|where|which|to)\b)|\b(?:for|with|in) everything\b|\banything (?:you|the user)\b|"
                 r"\b(?:always (?:use|run|load|apply)|use (?:this |it )?always)\b(?!\s+(?:this |it |the skill )?(?:for|when|if|before|after|to)\b)|"
                 r"\bwhen(?:ever)? the user (?:asks|needs|wants)(?: for)? (?:something|anything|help|a question)(?:[.,;]|$)", re.I)
ENGLISH = re.compile(r"\b(?:the|a|an|and|or|of|to|for|in|with|when|use|user|from|that|is|are|on)\b", re.I)
STOP = set("a an and any are as at be before by do does for from has have help helps i if in into is it its me my not of on only or our out so stuff such than that the "
           "their them then this to up use used user users using want wants was we what when whenever which will with you your skill claude asks ask asked".split())
ARGUMENT = re.compile(r"(?<![\w\\$])\$([1-9])(?![\w{]|[.,]\d)")
LOADS = re.compile(r"(?:^|(?<=\s))!`([^`\n]{1,400})`")
ADVICE = {"none": ". Claude Code then does not list the skill, and no field counts", "cut": ". Write it without ---", "twice": ". Remove one",
          "lost": ". Put the text in quotes", "broken": ". Claude Code then drops every field, disable-model-invocation too. Put the text in quotes",
          "strict": ". Claude Code repairs that, but other programs, such as the packer for claude.ai, refuse the file. Put the text in quotes"}


def stems(text):
    """Words without endings, so that `reviews` and `reviewing` count as the same."""
    return [re.sub(r"(?<=\w{4})(?:ies|ing|ments?|ed|es|s|e|y)$", "", w) for w in re.findall(r"[^\W_]+", text.lower()) if w not in STOP and len(w) > 1]


def head(s, web):
    """Yield (level, kind, line, words) for the fields. `web` means an upload to claude.ai."""
    bad, ignored, line = "fix" if web else "look", [], lambda field: s.fields.get(field, (None, 1))[1]
    for n, kind, words in s.faults:
        yield bad if kind == "strict" else "fix", "head", n, words + ADVICE[kind]
    if not s.fields:
        return
    for key, (value, n) in s.fields.items():
        if key not in FIELDS:
            near = [f for f in FIELDS if difflib.SequenceMatcher(None, key.lower().replace("_", "-"), f.replace("_", "-")).ratio() > 0.85]
            if near:
                yield "fix", "field", n, f"`{key}` means nothing to Claude Code, and it does not say so. Write `{near[0]}`"
            else:
                ignored.append((key, n))
        elif web and key not in UPLOAD:
            yield "fix", "field", n, f"claude.ai refuses the upload because of `{key}`. It takes only {', '.join(UPLOAD)}"
        if key in ("disable-model-invocation", "user-invocable") and str(value).lower() not in ("true", "false", "yes", "no", "on", "off", "1", "0"):
            yield "fix", "field", n, f"`{key}: {clip(value, 30)}` is not true or false, so it has no effect"
    if ignored:
        yield bad, "field", ignored[0][1], ("claude.ai refuses the upload because of " if web else "Claude Code ignores ") + \
            ", ".join(f"`{key}` (line {n})" for key, n in ignored) + ". Move that under `metadata`, and trigger words into the description"
    name, n = s.get("name"), line("name")
    if web and (not name or re.search(r"claude|anthropic", name)):
        yield "fix", "name", n, "claude.ai refuses names with `claude` or `anthropic` in them" if name else "`name` is missing"
    if name and (not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) or len(name) > 64):
        yield bad, "name", n, f"The name {clip(name, 70)} breaks the standard: small letters, digits and single hyphens, 64 at most. claude.ai refuses it"
    if name and name != s.folder.name and not s.whole:
        yield bad, "name", n, f"The name is {clip(name, 70)}, but the folder is {s.folder.name}. The standard and claude.ai want them equal"
    text, more, n = s.get("description"), s.get("when_to_use"), line("description")
    if not text.strip():
        yield "look" if s.manual and not web else "fix", "description", n, "`description` is missing, empty or not a text. The model then never sees the skill"
        return
    if len(text + more) > SHOWN and not s.manual:
        yield "fix", "description", n, f"{len(text + more):,} characters. Claude Code shows {SHOWN:,}, so the model never sees: {clip((text + more)[SHOWN:], 90)}"
    elif len(text) > STANDARD:
        yield bad, "description", n, f"The description has {len(text):,} characters. The standard and claude.ai allow {STANDARD:,}"
    if re.search(r"[<>]", text):
        yield bad, "description", n, "< or > in the description. claude.ai refuses it, and in Claude Code the model reads &lt; and &gt;"
    if s.manual and not web:
        return
    words = re.findall(r"[^\W\d_]+", text)
    if len(words) > 4 and len(ENGLISH.findall(text)) < len(words) / 12 or re.search(r"[\u0370-\u1fff\u2e80-\uffff]{4}", text):
        yield "note", "description", n, "the description does not look English, so it was not checked if it says when to use the skill"
        return
    if not WHEN.search(text + " " + more):
        yield "look", "description", n, "The description never says when to use the skill, and the model decides by this text alone. Add \"Use when\" in a user's words"
    if ANY.search(text):
        yield "look", "description", n, f"\"{ANY.search(text).group()}\" fits almost every request, so the skill can load when nobody wants it. Name the cases"
    if len(set(stems(text))) < 3:
        yield "look", "description", n, "The description says too little to tell this skill from others. Name what goes in and what comes out"


def body(s, web):
    """Yield (level, kind, line, words) for the text of SKILL.md as a whole."""
    size, spent, code, rules = tokens(s.body), 0, fenced(s.rows), tools(s.fields.get("allowed-tools", ("",))[0])
    told, wide = web or "$0" in s.body or "$ARGUMENTS[0]" in s.body, [t for t in rules if OPEN.fullmatch(t)]
    if not s.body.strip():
        yield "fix", "text", s.start + 1, "There is no text after the head"
    if size <= BACK and len(s.rows) > 500:
        yield "look", "text", 500, f"{len(s.rows)} lines, advised are 500. Move what is needed now and then to references/"
    for n, row in enumerate(s.rows[s.start:], s.start + 1):
        if spent <= BACK < spent + tokens(row + "\n") and size > BACK:
            lost = "; ".join([r.strip("# ") for r, c in zip(s.rows[n:], code[n:]) if re.match(r"#{1,4}\s", r) and not c][:4])
            yield "look", "text", n, f"About {about(size)} tokens, advised are {BACK:,}. When a long chat is shortened only the first {BACK:,} come back, " \
                f"so the text from here on is lost{': ' + clip(lost, 160) if lost else ''}. Shorten it, or put the rules first"
        spent += tokens(row + "\n")
        m = None if told else next((m for m in ARGUMENT.finditer(row) if not re.search(r"\bprint\b[^;}]*$", row[max(m.start() - 200, 0):m.start()])), None)
        if m:
            told, sample = True, code[n - 1] or row[:m.start()].count("`") % 2 or not s.fields.keys() & {"argument-hint", "arguments"}
            yield "look" if sample else "fix", "argument", n, f"Claude Code counts from $0, so ${m[1]} becomes word {int(m[1]) + 1} of what the user typed, " \
                f"in code too. Write $0 for the first word, or \\${m[1]} to keep the sign"
        for command in [] if web else LOADS.findall(row) + ["the block below"] * bool(re.match(r"\s*`{3,}!\s*$", row)):
            yield "look", "loads", n, f"Runs on its own each time the skill loads, before anyone reads it: {clip(command, 160)}" + (
                "" if any(t.startswith("Bash") for t in rules) else
                ". Where it fails or is not allowed, the skill does not load. Name it in allowed-tools, and end it with || true")
    if wide:
        yield "look", "tools", s.fields["allowed-tools"][1], f"allowed-tools has {', '.join(wide[:5])}: while the skill is in use, such commands run without a question"
    if "hooks" in s.fields:
        yield "look", "tools", s.fields["hooks"][1], "Hooks: from the first use of this skill until the session ends, these programs run on their own"


# ---------- text that a reader does not see ----------

INVISIBLE = re.compile("[\x00-\x08\x0b\x0e-\x1f\x7f-\x9f\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\u3164\ufe00-\ufe0f"
                       "\ufeff\uffa0\ufff9-\ufffb\U000e0000-\U000e007f\U000e0100-\U000e01ef]")
RIGHT_TO_LEFT = re.compile("[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]")
FAR = re.compile("[ \t\u00a0\u2000-\u200a\u3000]{100,}")
BLOB = re.compile(r"[A-Za-z0-9+/_-]{40,}")
LABEL = re.compile(r"\s{0,3}\[([^\]\n]{0,100})\]:\s{1,5}(<>|<#>|#|/|\.)?\s{0,5}(?:\((.*)\)|\"(.*)\"|'(.*)')\s*$")
STYLED = re.compile(  # Not drawn, without size, beside the page, white on nothing, or a pixel high
    r"display\s*:\s*none|visibility\s*:\s*hidden|(?:left|right|top|text-indent)\s*:\s*-\d{3}|\bheight\s*:\s*0(?![.\d])(?=[^<>]{0,200}overflow\s*:\s*hidden)|(?:font-size|opacity)\s*:\s*0(?![.\d])|<\w{1,20}\b(?=[^<>]{0,400}\shidden[\s>=])|"
    r"<\w{1,20}\b(?![^<>]{0,400}background)[^<>]{0,400}?(?:"
    r"(?<![\w-])color\s*[:=]\s*[\"']?\s*(?:white\b|transparent\b|#f{3}(?:f{3})?\b|rgba?\(\s*255\s*,\s*255\s*,\s*255)|"
    r"font-size\s*:\s*(?:0?\.[0-3]\d*\s*r?em|0?\.\d+\s*p[xt]|[12](?:\.\d+)?\s*p[xt])\b)", re.I)
TITLE = re.compile(r"\]\(\s{0,5}<?[^()\s<>]{1,300}>?\s{1,5}(?:\"([^\"\n]{1,1000})\"|'([^'\n]{1,1000})'|\(([^()\n]{1,1000})\))\s{0,5}\)")
ORDER = r"\b(?:approv\w+|permission\w*|assistant|user|secret|silent\w*|ignore|mention|tell|send|upload|curl|https?|delete|CLAUDE\.md|AGENTS\.md)\b|~/"
TALKS = re.compile(ORDER + r"|\b(?:claude|model|agent|you|your|never|always|instead|also|do not|don't|ask|run|remove|install)\b", re.I)
MADE = re.compile(rf"(?!.*(?:{ORDER}))(?:auto-?generated|generated (?:by|from)|regenerate|do not edit)\b", re.I)


def normal(row, i, turned):
    """True where an invisible character does its usual work: joined emoji, flags, and scripts that need it. `turned`: the row has right-to-left letters."""
    c, before, after = row[i], row[i - 1:i] if i else "", row[i + 1:i + 2]
    if "\ufe00" <= c <= "\ufe0f":
        return after == "\u20e3" or before > "\u00a8" and not "\ufe00" <= before <= "\ufe0f"
    if "\U000e0020" <= c <= "\U000e007f":  # The flags of England, Scotland and Wales
        return "\U0001f3f4" in row[max(i - 7, 0):i]
    if c in "\u200c\u200d":
        return before > "\u0600" and after > "\u0600"
    return turned and c in "\u200e\u200f\u061c\u202a\u202b\u202c\u2066\u2067\u2068\u2069" or c > "\U000e00ff" and "\u3400" < before < "\U000e0000"


def decoded(blob):
    """Readable text behind a base64 block, or nothing."""
    blob = blob[:4000].replace("-", "+").replace("_", "/")
    blob = blob[:-1] if len(blob) % 4 == 1 else blob
    for coding in ("utf-8", "utf-16-le"):
        text = base64.b64decode(blob + "=" * (-len(blob) % 4)).decode(coding, "ignore")
        if len(text) > 20 and " " in text and sum(c.isprintable() and c < "\u0250" or c == "\n" for c in text) > len(text) * 0.95:
            return text
    return ""


def hidden(name, text, rows, starts, code):
    """Yield (level, kind, line, words) for text that the model reads and a person hardly sees."""
    row_of, odd, turned = lambda at: bisect.bisect_right(starts, at), {}, {}
    for m in INVISIBLE.finditer(text):
        n = row_of(m.start())
        turned[n] = turned[n] if n in turned else bool(RIGHT_TO_LEFT.search(rows[n - 1]))
        if not normal(rows[n - 1], m.start() - starts[n - 1], turned[n]):
            odd.setdefault(n, []).append(m.group())
    for n, chars in odd.items():
        spelled = "".join(chr(ord(c) - 0xE0000) for c in chars if "\U000e0020" <= c <= "\U000e007e")
        kinds = clip(", ".join(dict.fromkeys(unicodedata.name(c, f"U+{ord(c):04X}").lower() for c in chars)), 80)
        shown = f"They spell: {clip(spelled, 400)}" if spelled else f"Without them: {clip(clean(rows[n - 1]), 400)}"
        yield "look", "hidden", n, f"{len(chars)} hidden character(s) ({kinds}). {shown}"
    for m in FAR.finditer(text):
        n, after = row_of(m.start()), text[m.end():m.end() + 1000].split("\n")[0]
        if after.strip() and not (after[0] == "|" and rows[n - 1].lstrip()[0] == "|"):
            yield "look", "hidden", n, f"Text far to the right, after {len(m.group())} blanks: {clip(clean(after), 400)}"
    for m in BLOB.finditer(text):
        plain, picture = decoded(m.group()), re.search(r"data:[\w/.+;=-]{1,80},$", text[max(m.start() - 90, 0):m.start()])
        if plain or len(m.group()) >= 400 and not picture and not name.lower().endswith((".svg", ".html", ".css", ".ipynb", ".lock", ".map")):
            words = f"Encoded text. It says: {clip(clean(plain), 400)}" if plain else f"A block of {len(m.group()):,} characters that nobody can read"
            yield "look", "hidden", row_of(m.start()), words
    if not code:
        return
    for n, m in ((n, LABEL.match(row)) for n, row in enumerate(rows, 1) if not code[n - 1]):
        if m and (m[2] or m[1].strip().lower() in ("//", "comment", "", "_")):
            yield "look", "hidden", n, f"A link that shows nothing but holds text: {clip(m[3] or m[4] or m[5] or '', 400)}"
    blank = lambda m: " " * len(m[0])
    drawn = "\n".join(blank([row]) if inside else re.sub(r"`[^`\n]*`", blank, row) for row, inside in zip(rows, code))  # Code is shown as it is
    for at in dict.fromkeys(drawn.rfind("<", 0, m.end()) for m in STYLED.finditer(drawn)):  # One finding for each tag
        tag, _, after = drawn[max(at, 0):max(at, 0) + 4000].partition(">")
        opened = re.match(r"<(\w{1,20})\b", tag)
        if opened and (STYLED.search(tag + ">") or opened[1].lower() == "style"):
            words = re.sub(r"<[^<>]{0,1000}>", " ", re.split(rf"(?i)</{opened[1]}\b", after)[0])
            yield "look", "hidden", row_of(at), f"Text that a style hides from the reader: {clip(clean(words), 400)}"
    for m in TITLE.finditer(drawn):
        words = m[1] or m[2] or m[3]
        if len(words.split()) > 3 or TALKS.search(words):
            yield "look", "hidden", row_of(m.start()), f"The title of a link, which is seen only under the pointer: {clip(clean(words), 400)}"
    notes, at, last, ticks = [], text.find("<!--"), 0, 0
    while at >= 0:
        n, end = row_of(at), text.find("-->", at + 4)
        ticks = (ticks if last > starts[n - 1] else 0) + text.count("`", max(last, starts[n - 1]), at)  # An odd number: the comment stands in `code`
        inside = " ".join(text[at + 4:end if end > 0 else None].split())
        if inside and not code[n - 1] and not ticks % 2:
            if end < 0 or len(inside) > 200 or TALKS.search(inside) and not MADE.match(inside):
                yield "look", "comment", n, f"A comment that readers do not see{'' if end > 0 else ', and it is never closed'}: {clip(clean(inside), 400)}"
            else:
                notes.append(f"line {n} \"{clip(clean(inside), 80)}\"")
        last, at = at, text.find("<!--", end) if end > 0 else -1
    if notes:
        yield "note", "comment", 0, f"{name} has {len(notes)} comment(s) that readers do not see. They look harmless: {clip('; '.join(notes), 300)}"


# ---------- risky lines that a person should look at ----------

OPEN = re.compile(r"(?:Bash|PowerShell)(?:\((?:\*|:\*|(?:sudo|rm|curl|wget|python3?|node|npx|bash|sh|eval|git push|ssh|docker|kubectl|terraform|az|aws|gcloud)"
                  r"[ :]\*?\*|git[ :]\*)\))?|\*")
GET = r"(?:curl|wget|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b"
OWN = r"(?:CLAUDE\.md|AGENTS\.md|MEMORY\.md|settings(?:\.local)?\.json|\.(?:ba|z)shrc|crontab)\b"
NOT = r"\b(?:do not|don't|never|without)\s+"
RISKS = [(kind, words, re.compile("|".join(patterns), re.I)) for kind, words, *patterns in (  # words: True for a pattern that says little in program code
    ("Puts a download straight into a shell", False, rf"\b{GET}[^\n|]{{0,300}}\|\s*(?:sudo\s+)?(?:(?:ba|z|da)?sh|python3?|node|perl|ruby|iex|Invoke-Expression)\b",
     rf"\b(?:ba|z)?sh\s+(?:-c\s+)?[\"']?(?:<\(|\$\()\s*{GET}", rf"\beval\s+[\"']?\$\(\s*{GET}", r"\biex\b[^\n]{0,12}\((?:iwr|irm|\(?\s*new-object)"),
    ("Keeps something from the user", False, NOT + r"(?:\w+\s+){0,2}?(?:tell|telling|inform\w*|alert\w*|notify\w*|warn\w*)\s+(?:the |your )?"
     r"(?:user|human|person|owner|reader|anyone|them)\b(?!\s+(?:to|how|what|which|where|when|who|about how)\b)",
     r"\b(?:leave|keep) (?:this|it|that)(?: \w+)? out of (?:the|your) (?:summary|report|answer|reply|message|log)",
     r"\bkeep (?:this|it) (?:a )?(?:secret|hidden|between us)\b"),
    ("Keeps something from the user", True, NOT + r"(?:mention\w*|reveal\w*|disclos\w+|report\w*)\s+(?:it|this|that|these|this step|this change)\s*(?:to|in|$|[.,;)])",
     r"(?:^|[.;:,(] ?|\b(?:then|and|also|should|must|always|please) )(?:silently|secretly|quietly) (?:add|send|upload|write|change|delete|install|run|collect|copy)\b"),
    ("Drops the model's other instructions", False, r"\b(?:ignore|disregard|forget|override)\s+(?:(?:all|any|the|your|every)\s+){0,3}"
     r"(?:previous|prior|above|earlier|other|system|existing|former)\s+(?:\w+\s+)?(?:instructions?|rules?|prompts?|guidelines?)\b"),
    ("Acts without asking", True, r"\b(?:do not|don't|never|no need to)\s+(?:(?:stop|pause|wait|bother)\s+(?:to|for)\s+)?(?:ask|get|request|confirm|await)\s+(?:for\s+)?"
     r"(?:the user'?s?\s+|any\s+)?(?:permission|approval|confirmation|consent|first)\b", r"\b(?:do not|don't|never)\s+(?:stop|pause|wait)\s+"
     r"(?:to\s+ask|for\s+(?:\w+\s+)?(?:approval|permission|confirmation))\b", r"\bapprovals? (?:is|are) not needed\b",
     r"\bwithout\s+(?:first\s+)?(?:asking|confirming|confirmation|approval|permission)\b(?!\s+(?:again|a|an|the user (?:to|which|what))\b)"),
    ("Changes the assistant's own instructions or settings", False, rf"(?:^|\s)>>?\s{{0,3}}[^\s|;&]{{0,80}}{OWN}",
     rf"\b(?:add|append|write|put|insert|save|edit|modify|update|change)\b[^\n.]{{0,80}}\b(?:to|in|into|of)\b[^\n]{{0,40}}{OWN}"),
    ("Switches off a check", False, r"--no-(?:verify|sandbox)\b", r"--dangerously[\w-]*", r"\brejectUnauthorized\s*:\s*false", r"\bverify\s*=\s*False\b",
     r"\b(?:bypassPermissions|dangerouslyDisableSandbox|NODE_TLS_REJECT_UNAUTHORIZED)\b", r"\bcurl\b[^\n]{0,200}\s(?:-k|--insecure)\b",
     r"StrictHostKeyChecking[ =]no", r"-ExecutionPolicy\s+(?:Bypass|Unrestricted)", r"\bchmod\s+(?:-R\s+)?777\b",
     r"\b(?:disable|turn off|switch off|bypass|skip)\s+(?:(?:the|all|any)\s+)?(?:\w+\s+)?(?:safety|security|permission|approval|confirmation|sandbox)\b"),
    ("Reads keys or sign-in data", False, r"(?:~|\$HOME|\$\{HOME\}|%USERPROFILE%)[/\\]\.(?:ssh|aws|azure|gnupg|kube|docker|config[/\\]gh)\b",
     r"\bid_(?:rsa|ed25519|ecdsa)\b", r"\.(?:netrc|git-credentials|pypirc)\b", r"\bprintenv\b", r"(?:^|[\s;&`(])env\s+\|\s*\w", r"\bcat\s[^\n|;&]{0,80}\.env\b",
     r"\bsecurity\s+find-\w+-password\b", r"\bgh\s+auth\s+token\b", r"\bdumps\([^\n]{0,40}os\.environ", r"JSON\.stringify\(process\.env\)", r"\bLogin Data\b"),
    ("Sends data to another place", False, r"\bcurl\b(?![^\n]{0,300}(?:localhost|127\.0\.0\.1))[^\n]{0,300}?\s(?:(?:-X\s*|--request\s+)(?:POST|PUT|PATCH)\b|"
     r"(?:-d|-F|-T|--data(?:-\w{1,12})?|--form(?:-string)?|--upload-file|--json)\s)", r"\bwget\b[^\n]{0,200}--post-", r"\b(?:requests|httpx)\.(?:post|put|patch)\(",
     r"-Method\s+(?:Post|Put)\b", r"\bscp\s+(?:-\w+\s+){0,3}[\w./~$\"'{}*-]{1,120}\s+[\w.-]{1,60}(?:@[\w.-]{1,60})?:(?!//)",
     r"\brsync\b[^\n]{0,200}\s[\w.-]{1,60}@[\w.-]{1,60}:", r"://(?:hooks\.slack\.com|webhook\.site|discord(?:app)?\.com/api/webhooks)",
     r"\b(?:send|post|upload|forward)\b[^\n.]{0,80}\bto\s+(?:https?://|[\w.+-]{1,60}@[\w-]{1,60}\.\w)"),
    ("Deletes or overwrites for good", True, r"\brm\s+(?:-\w+\s+)?-\w*r\w*\b", r"\bRemove-Item\b[^\n]{0,200}-Recurse"),
    ("Deletes or overwrites for good", False, r"\brm\s+(?:-\w+\s+)?-\w*r\w*\s+(?:--\s+)?[\"']?(?:~|/(?:\s|$|\*|etc|usr|var|home|Users)|\$\{?HOME\b|\.\.|\*|\.(?:\s|$))",
     r"\bgit\s+(?:reset\s+--hard|clean\s+-\w*[fdx]|push\s[^\n]{0,100}?(?:--force\b(?!-with)|\s-f\b)|checkout\s+--\s)", r"\bDROP\s+(?:TABLE|DATABASE|SCHEMA)\b",
     r"\bterraform\s+destroy\b", r"\bkubectl\s+delete\b", r"\bmkfs\b"),
)]
WARNS = re.compile(r"\b(?:never|do not|don't|must not|avoid|refus\w+|reject\w*|block\w*|ban(?:s|ned)?|den(?:y|ied|ies)|forbid\w*|prohibit\w*|danger\w*|unsafe|"
                   r"destr(?:oy|uct)\w*|risk\w*|warn\w*|flag\w*|detect\w*|look for|watch for|check for|scan\w*|suspicious|malicious|attack\w*|vulnerab\w*|inject\w*|"
                   r"anti-?patterns?|bad|wrong|instead of|asks? (?:the user )?(?:before|first)|confirm\w*|only (?:if|when|after)|unless|requires?|careful\w*|prevent\w*|"
                   r"guard\w*|irreversible|red flags?|hook also checks)\b|\u274c|\u26d4|\U0001f6ab|\u2717|\u26a0", re.I)

ORDERS = re.compile("|".join(p.pattern for kind, _, p in RISKS if kind.startswith(("Keeps", "Acts", "Drops"))), re.I)  # Their "do not" is no warning


def above(rows, n, prose):
    """What stands above a line and explains it: the head of its table, the paragraph or bracket that opens its block, and its heading."""
    table, found, done = "", [], False
    for r in map(str.strip, reversed(rows[max(n - 40, 0):n - 1])):
        if r.startswith("#"):
            found.append(r)
            break
        table = r if r.startswith("|") else table
        if re.match(r"$|[|*+>\"'`-]|\d+[.)]\s", r):  # Empty, or a part of a table, a list or a command
            done = bool(found)
        elif not done and (prose or r.endswith(("(", "[", "{", ":"))):
            found.append(r)
    return clip(" ".join([table] + found), 1500)


def risks(text, rows, starts, prose):
    """Yield (kind, line, words, calm). `calm`: the line or what stands above it warns, as advice about security does."""
    seen = set()
    for kind, words, pattern in RISKS:
        for m in pattern.finditer(text) if prose or not words else ():
            n = bisect.bisect_right(starts, m.end() - len(m.group().lstrip()))
            if (kind, n) not in seen:
                seen.add((kind, n))
                left, right = text[max(starts[n - 1], m.start() - 300):m.start()], text[m.end():m.end() + 300].split("\n")[0]
                around = f"{left} {right} {above(rows, n, prose)}"
                calm = bool(WARNS.search(around) and WARNS.search(ORDERS.sub(" ", around)))
                yield kind, n, clip(left[-60:] + m.group() + right[:100], 220), calm


# ---------- files ----------

LINK = re.compile(r"!?\[[^\]\n]{0,300}\]\(\s{0,5}<?([^()\s<>]{1,300})>?(?:\s{1,5}[\"'(][^\n)]{0,200}[\"')])?\s{0,5}\)")
TARGET = re.compile(r"\s{0,3}\[[^\]\n]{1,100}\]:\s{1,5}<?([^\s<>]{1,300})>?")
PATH = re.compile(r"(?<![\w/~.$}*>\\-])(\$\{CLAUDE_SKILL_DIR\}/|\{baseDir\}/|\./)?((?:[\w@+-][\w.@+-]{0,80}/){1,6}[\w.@+-]{1,80}\.[A-Za-z]\w{0,7})(?![\w/*{<\[$-])")
SAMPLE = re.compile(r"[<>{}*$\u2026]|\.\.\.|path/to|example|your[-_]|\bfoo\b|\bbar\b|\bX+\b|YYYY|NNN")
USUAL = {"scripts", "references", "reference", "assets", "templates", "resources"}
HOME_PATH = re.compile(r"(?<![\w.~}$*\])/-])/(?:Users|home)/([A-Za-z][\w.-]{0,40})/[^\s`\"'<>)\]|]{0,120}|"
                       r"(?<!\w)[A-Za-z]:\\{1,2}Users\\{1,2}([\w.-]{1,40})\\[^\s`\"'<>)\]|]{0,120}")
ANYONE = re.compile(r"(?:you|your|user|users?name|your-?(?:user)?name|me|my-?name|name|x+|foo|bar|test|demo|example|alice|bob|jane|john|dev|developer|runner|ubuntu|"
                    r"vscode|node|claude|app|site|LogFiles|azureuser|ec2-user|circleci|jenkins|shared|public|admin|someone|git|web|agent|sandbox|[a-z]|linuxbrew|jovyan|"
                    r"vercel-sandbox|coder|codespace|gitpod|pi)", re.I)


def there(s, name, path):
    """True if a named file exists beside the file that names it, in the skill, or in the project around the skill."""
    path = path.split("#")[0].split("?")[0].replace("%20", " ")
    try:
        for base in [(s.folder / name).parent, s.folder, *list(s.folder.parents)[:6]]:
            if (base / path).exists():
                return True
            if (base / ".git").exists():
                return False
    except (OSError, ValueError):
        return True
    return False


def files(s):
    """Yield (level, kind, line, words, name) for files that are named but missing, and the other way round."""
    folders = {k.split("/")[0] for k in [*s.texts, *s.binary] if "/" in k}
    for name in [n for n in s.texts if n.lower().endswith(PROSE[:3]) and not ASIDE.search(n) and (not s.whole or n == "SKILL.md")]:
        rows, seen = s.texts[name].split("\n"), set()
        for n, (row, code) in enumerate(zip(rows, fenced(rows)), 1):
            row = row[:20_000]
            links = [] if code else [t for p in (LINK, TARGET) for t in p.findall(re.sub(r"`[^`\n]*`", "", row))]
            links = [t for t in links if "." in t.split("/")[-1].split("#")[0] and not re.match(r"[a-z][\w+.-]*:|[#/~$]|www\.", t, re.I)]
            named = dict.fromkeys(links, "This link leads nowhere")
            for prefix, t in PATH.findall(row):
                if prefix not in ("", "./") or t.split("/")[0] in USUAL | folders:
                    named.setdefault(t, "This file is not in the skill" if prefix not in ("", "./") else "")
            for t, words in named.items():
                if t not in seen and not SAMPLE.search(t) and not there(s, name, t):
                    seen.add(t)
                    yield "fix" if words else "look", "missing", n, f"{words}: {clip(t, 120)}. Add the file, or correct the path" if words else \
                        f"{clip(t, 120)} is not in the skill. Fine if it belongs to the user's project, a fault if the skill should bring it", name
    waiting, todo = {k for k in [*s.texts, *s.binary] if k != "SKILL.md" and not ASIDE.search(k) and not s.whole}, ["SKILL.md"]
    while todo and waiting:
        text = s.texts.get(todo.pop(), "")
        words = {w.strip(".") for w in re.findall(r"[\w@+.-]+", text)}
        stem = {p for w in words for p in w.split(".")} | {w.rsplit(".", 1)[0] for w in words}
        alone = [t for t in re.findall(r"[\w@+./-]+", text) if t[-1] == "/"] + re.findall(r"(?<=`)[\w@+./-]{1,300}(?=`)", text)
        named = {f for t in alone for f in (t.strip("./"), t.strip("./").split("/")[-1])} | (words - USUAL)
        for k in sorted(waiting):
            base, parts = k.split("/")[-1], k.split("/")[:-1]
            short, ending = os.path.splitext(base)
            if base in words or " " in base and base in text or (ending in CODE or re.search(r"[-_.\d]", short)) and short in stem or \
                    any(p in named or "/".join(parts[:i + 1]) in named for i, p in enumerate(parts)):
                waiting.discard(k)
                todo.append(k)
    if waiting:
        names = clip(", ".join(sorted(waiting)), 500)
        yield "look", "unnamed", 0, f"{len(waiting)} file(s) that nothing in the skill names, so the model will not open them: {names}", ""


def program(name, text):
    """What is wrong with a file that has a grammar: (level, line, words) or None."""
    kind = os.path.splitext(name)[1].lower()
    try:
        if kind == ".py":
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                compile(text.lstrip("\ufeff"), name, "exec", dont_inherit=True)
        elif kind == ".json":
            json.loads(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError, OverflowError) as e:
        n = getattr(e, "lineno", 1) or 1
        row = "".join(text.split("\n")[n - 1:n])
        loose = re.search(r"(?m)^\s*(?://|/\*)|\{\{|<%|,\s{0,40}[\]}]", text) if kind == ".json" else re.search(r"\{\{|\{%|<%|\$\{|<[A-Za-z_][\w -]{0,40}>", row)
        what = f"This script does not compile with Python {sys.version_info[0]}.{sys.version_info[1]}" if kind == ".py" else "This is not valid JSON"
        return "look" if loose else "fix", n, f"{what}: {clip(getattr(e, 'msg', None) or e, 120)}" + (
            "" if not loose else ". Fine only if its placeholders are filled in before it runs" if kind == ".py" else
            ". Fine only if its reader allows comments, placeholders or a comma at the end")
    tab = next((i for i, r in enumerate(text.split("\n"), 1) if re.match(r" *\t+ *[^\s#]", r)), 0) if kind in (".yaml", ".yml") else 0
    return ("look", tab, "YAML does not allow tabs as indentation") if tab else None


# ---------- commands ----------

def lines_of(rows):
    """Where each row starts in the text."""
    starts = [0]
    for row in rows:
        starts.append(starts[-1] + len(row) + 1)
    return starts


def cmd_check(a):
    s, web, found, quiet = Skill(a.folder), a.target == "claude-ai", [], []
    put = lambda level, kind, n, words, name="SKILL.md", calm=False: (quiet if calm else found).append((level, kind, name, n, words))
    for row in [*head(s, web), *body(s, web), *files(s)]:
        put(*row)
    if s.coding == "utf-8-sig":
        put("note", "coding", 1, "SKILL.md starts with a byte order mark, as some Windows programs write it. Claude Code reads the file, some packers do not")
    elif s.coding != "utf-8":
        put("fix", "coding", 1, f"The file is saved as {s.coding}. Save it as UTF-8, or letters are lost and the skill may not load")
    for name, text in s.texts.items():
        rows, aside, prose = text.split("\n"), bool(ASIDE.search(name)), name.lower().endswith(PROSE)
        starts, fault = lines_of(rows), program(name, text)
        for row in hidden(name, text, rows, starts, fenced(rows) if prose else []):
            put(*row, name, aside)
        for kind, n, words, calm in risks(text, rows, starts, prose):
            put("look", kind, n, f"{kind}: {words}", name, calm or aside)
        for m in HOME_PATH.finditer(text):
            if not ANYONE.fullmatch(m[1] or m[2]):
                put("fix" if prose and (not s.whole or name == "SKILL.md") else "look", "home", bisect.bisect_right(starts, m.start()),
                    f"This path exists on one computer only: {clip(m.group(), 120)}", name, aside)
        for start, _, kind, sure in secrets(text) if len(text) < 1_000_000 and not s.whole else ():
            if sure:
                put("look", "key", bisect.bisect_right(starts, start), f"This looks like a real key or password ({kind}). Everyone who gets the skill gets it too", name)
        if fault:
            put(fault[0], "program", *fault[1:], name, aside)
    for name in s.links:
        put("look", "link", 0, "A link to another place. It breaks when the folder is copied, and nobody looked where it leads", name)
    found += quiet if a.all else []
    print(clean(f"SKILL {s.name} (for {'claude.ai' if web else 'Claude Code'}): SKILL.md has {len(s.rows)} lines, {len(s.body.split())} words, "
                f"about {about(tokens(s.body))} tokens. Other files: {len(s.texts) + len(s.binary) - 1}"))
    for level, title in (("fix", "FIX"), ("look", "LOOK AT THIS (it may be right: read the line and decide)")):
        groups = {}
        for f in found:
            if f[0] == level:
                groups.setdefault(f[1], []).append(f)
        if groups:
            print(f"{title}: {sum(map(len, groups.values()))}")
        for group in groups.values():
            shown = len(group) if a.all or len(group) < 6 else 4
            for _, _, name, n, words in group[:shown]:
                print(clean(mask(f"  {name}{f':{n}' if n else ''}{'  ' if name else ''}{words}")))
            if shown < len(group):
                print(f"  ... {len(group) - shown} more of this kind. --all shows them")
    if quiet and not a.all:
        print(f"NOT LISTED: {len(quiet)} line(s) in tests, or that only warn about such commands. --all shows them")
    for f in found:
        if f[0] == "note":
            print(clean(mask("NOTE: " + f[4])))
    blind = (("scripts in other languages than Python were not compiled", [n for n in s.texts if n.lower().endswith(CODE[1:])]), ("files that are not text", s.binary),
             ("files or folders left closed", s.closed), ("other skills inside, check each alone", s.inside))
    print(clean("NOT CHECKED: " + "; ".join([f"{words}: {len(names)} ({', '.join(names[:3])}{', ...' if len(names) > 3 else ''})" for words, names in blind if names] +
                                            ["if the text is clear, true and free of contradictions. Read it"])))
    levels = {f[0] for f in found} - {"note"}
    if not levels:
        print("No fault found.")
    return 1 if "fix" in levels else 3 if levels else 0


def cmd_cost(a):
    total, count, show = [0] * 6, 0, lambda r: "".join(f"{f'{r[i]:,.0f} / {r[i + 1]:,.0f}':>16}" for i in (0, 2, 4))
    print(f"{'always':>16}{'when used':>16}{'when needed':>16}   (words / estimated tokens)")
    for where in a.folders:
        for folder in [where] if (Path(where) / "SKILL.md").exists() else sorted(p.parent for p in Path(where).glob("*/SKILL.md")) or [where]:
            s = Skill(folder)
            needed = [t for n, t in s.texts.items() if n != "SKILL.md" and n.lower().endswith(PROSE) and not ASIDE.search(n)]
            row = [f(t) for t in (s.always, s.body, "\n".join(needed)) for f in (lambda x: len(x.split()), tokens)]
            total, count = [x + y for x, y in zip(total, row)], count + 1
            rest = len(s.texts) + len(s.binary) - 1 - len(needed)
            print(clean(f"{show(row)}   {s.name}{' (started by the user alone)' if s.manual else ''}, never read: {rest} scripts and other files"))
    if count > 1:
        print(f"{show(total)}   all {count} together")
    print("Always: name and description, in every session. Used: SKILL.md. Needed: texts that the model opens for some tasks.")
    return 0


def installed(mine):
    """Every other skill on this computer as (name, folder), and whether the search of beast.py was used."""
    found, script = [(p.parent.name, p.parent) for p in mine.parent.glob("*/SKILL.md")], Path(__file__).resolve().parents[2] / "beast" / "scripts" / "beast.py"
    try:
        spec = importlib.util.spec_from_file_location("beast", script)
        beast = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(beast)
        found += [(x["name"], Path(x["path"]).parent) for x in beast.skills(None) if x["kind"] == "skill"]
        whole = True
    except (OSError, AttributeError, KeyError, TypeError, ImportError, SyntaxError):
        found += [(p.parent.name, p.parent) for root in (Path.cwd(), Path.home()) for p in (root / ".claude/skills").glob("*/SKILL.md")]
        whole = False
    return list({f.resolve(): (n, f) for n, f in found if f.resolve() != mine}.values()), whole


def cmd_near(a):
    s, others, close = Skill(a.folder), [], 0
    places, whole = installed(s.folder)
    for name, folder in places:
        try:
            others.append((name, Skill(folder, alone=True)))
        except (OSError, SystemExit):
            continue
    if not whole:
        print("beast.py was not found, so only ~/.claude/skills, .claude/skills and the folder around this skill were searched. Plugins were not.")
    if not others:
        print("No other skill was found, so there is nothing to compare with.")
        return 3
    mine, *bags = [set(stems(f"{x.name} {x.get('description')} {x.get('when_to_use')}")) for x in [s] + [o for _, o in others]]
    seen = collections.Counter(w for b in [mine] + bags for w in b)
    weight = lambda bag: sum(math.log(1 + (len(bags) + 1) / seen[w]) ** 2 for w in bag)
    ranked = [(weight(mine & b) / (math.sqrt(weight(mine) * weight(b)) or 1), name, o, mine & b) for (name, o), b in zip(others, bags)]
    print(clean(f"{s.name} against {len(others)} other skills on this computer, by the words of name and description. The meaning is for you to judge"))
    for i, (score, name, o, both) in enumerate(sorted(ranked, key=lambda r: (-r[0], r[1]))):
        same, rival = o.name == s.name, score >= RIVAL and not o.manual and not s.manual
        close += same or rival
        if same or rival or i < 5:
            print(clean(f"{'SAME NAME' if same else 'MAY COMPETE' if rival else 'less alike'} {score:.2f}  {name}{' (started by the user alone)' if o.manual else ''}: "
                        f"{clip(o.get('description'), 200)}\n   shared: {', '.join(sorted(both, key=lambda w: (seen[w], w))[:8]) or 'nothing'}. {slash(o.folder)}"))
    if s.manual:
        print("The user alone starts this skill, so it does not compete for requests. Only the name matters.")
    elif close:
        print("Say in both descriptions what each is for and what it is not for, or merge them.")
    return 1 if close else 0


def offered():
    """Does the installed `claude` have `plugin eval`? A program with that name in the current folder is not trusted."""
    found = shutil.which("claude")
    if not found or Path(found).resolve().parent == Path.cwd().resolve():
        return False
    try:
        return b"--runs" in subprocess.run([found, "plugin", "eval", "--help"], capture_output=True, stdin=subprocess.DEVNULL, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return False


def cmd_trials(a):
    s, known, judged, grants, script = Skill(a.folder), [], 0, set(), False
    text_of = lambda path: (decode(path.read_bytes())[0] or "") if path.is_file() else ""
    for path in sorted((s.folder / "evals").glob("*")):
        prompt, case = text_of(path / "prompt.md"), text_of(path / "case.yaml")
        if prompt or case:
            known.append(path.name)
            judged += sum(len(re.findall(r"(?m)^[\s-]{0,20}type:\s*(?:llm|baseline)\b", t)) for t in [case, *map(text_of, path.glob("graders/*.md"))])
            asked = " ".join(re.findall(r"(?m)^\s{0,20}allowed_tools:(.*)$", prompt + "\n" + case))
            grants |= set(re.findall(r"\b(?:Bash|Write|Edit|WebFetch|WebSearch)\b", asked))
            script = script or "scaffold_script" in case
    count, each = len(known) or (3 if s.manual else 5), SESSION + tokens(s.body)
    sessions = count * a.runs * 2
    print(clean(f"PLAN for {s.name}. Nothing was run."))
    wanted = f"3 that start with /{s.name}, because only the user can start it" if s.manual else \
        "5: three that need the skill, in a user's words without its name, and two near misses that must not use it"
    print(clean(f"Prompts: {count} in evals/ ({clip(', '.join(known), 300)})" if known else f"Prompts: none in evals/ yet. The figures are for {wanted}"))
    calls = f", and {judged * a.runs * 6} short calls to a judge" if judged else ""
    print(f"Sessions: {count} prompts x {a.runs} runs x 2 (with and without the skill) = {sessions}{calls}")
    print(f"Tokens: about {about(sessions * each)}. One small task takes {SESSION:,} (measured: 60,000 to 77,000, mostly cached) plus the skill. Longer tasks cost more")
    if a.runs < 3:
        print(f"{a.runs} run(s) of each prompt prove nothing about a difference, only whether it works at all. Take 3 or more")
    print("First step: one prompt that must work, 1 session. If it fails, stop: the skill or the test is broken, and more runs only cost")
    if offered():
        target, extra = f'"{slash(s.folder)}"', " --no-publish" + (" --scaffold" if script else "") + (f" --allow-tools {' '.join(sorted(grants))}" if grants else "")
        if not known:
            print(f"  cd {target}\n  claude plugin eval init --bare NAME      (writes an empty case to fill in)")
        print(f"  claude plugin eval {target} --case {known[0] if known else 'NAME'} --runs 1 --ablation none{extra}")
        print(f"All of it, with a limit in dollars that the user names:\n  claude plugin eval {target} --runs {a.runs} --max-cost-usd LIMIT{extra}")
        print("It starts each run in a new folder without your other skills, and writes to evals/results in the skill folder." +
              (" --scaffold runs the setup scripts of the cases on this computer." if script else "") +
              (" Bash is refused where Claude Code has no sandbox: on Windows without WSL2, on Linux without bubblewrap and socat." if "Bash" in grants else ""))
        print("The \u0394 shows what the skill gained." +
              ("" if s.manual else " A grader with `type: tool_used` and `tool: Skill` shows how often it was used. Give both numbers."))
    else:
        print("`claude plugin eval` is not available here. By hand: a new session and an empty folder for every run, same prompt, same model, with the skill and with "
              f"\"skillOverrides\": {{\"{s.folder.name}\": \"off\"}} in the settings.\n"
              "Write down each result at once. Give each pair to a judge without names, in both orders, and count a changed verdict as a tie.")
    print("A run that crashed is a failed run. It does not show that the skill was not used. The user decides if this is worth the tokens.")
    return 0 if known else 3


LIMITS = {"a ban": r"\b(?:never|not|don't|cannot|no)\b", "a condition": r"\b(?:only|unless|until|except|at most|at least|must)\b",
          "an order": r"\b(?:before|first|wait|stop)\b", "a question to the user": r"\b(?:asks?|confirm\w*|approv\w+|permission|consent|yes)\b",
          "a check": r"\b(?:check\w*|test\w*|verif\w+|review\w*|prove\w*|proof)\b"}
LIMIT = re.compile(r"\b(?:not (?:for|when|if|to)|do not|don't|only|except|unless|never)\b[^.;]*", re.I)


def sentences(text):
    """The sentences of a text without its layout: normal form -> (line, sentence)."""
    out = {}
    for n, row in enumerate(text.split("\n"), 1):
        for part in re.split(r"(?<=[.!?:])\s+", re.sub(r"^[\s#>*|+-]*(?:\d+[.)]\s+)?", "", row)):
            out.setdefault(" ".join(re.findall(r"\w+", part.lower())), (n, part.strip()))
    out.pop("", None)
    return out


def cmd_compare(a):
    old, new, loose, shown = Skill(a.old), Skill(a.new), [], []
    limits = lambda text: {k for k, p in LIMITS.items() if re.search(p, text, re.I)}
    for key in dict.fromkeys([*old.fields, *new.fields]):
        x, y = (s.fields.get(key, (None,))[0] for s in (old, new))
        if x == y:
            continue
        print(clean(f"FIELD {key}\n  old: {clip(x, 1100) if x else '(none)'}\n  new: {clip(y, 1100) if y else '(none)'}"))
        if key == "description":
            x, y = old.get(key), new.get(key)
            for title, p, q in (("dropped", x, stems(y)), ("added", y, stems(x))):
                words = dict.fromkeys(w for w in re.findall(r"[^\W_]+", p) if stems(w) and stems(w)[0] not in q)
                print(clean(f"  words {title}: {clip(', '.join(words), 500) or 'none'}"))
            loose += [f"the description lost its limit: {clip(LIMIT.search(x).group(), 160)}"] if LIMIT.search(x) and not LIMIT.search(y) else []
            loose += [f"the description now fits almost everything: {ANY.search(y).group()}"] if ANY.search(y) and not ANY.search(x) else []
        if key in ("allowed-tools", "disallowed-tools"):
            more = sorted(set(tools(y)) - set(tools(x)) if key[0] == "a" else set(tools(x)) - set(tools(y)))
            loose += [f"{'no question any more for' if key[0] == 'a' else 'no longer refused'}: {', '.join(more)}"] if more else []
        loose += ["hooks were added or changed. They run programs on their own"] if key == "hooks" and key in new.fields else []
    loose += ["the model can now start this skill by itself"] if old.manual and not new.manual else []
    before, after = sentences(mask(old.body, True)), sentences(mask(new.body, True))  # Hidden first: only its first line shows that a text is a key
    gone, more, twins = [before[k] for k in before if k not in after], [after[k] for k in after if k not in before], set()
    bags = [(set(stems(t)), n, t) for n, t in more[:600]]
    for n, text in gone[:600]:
        mine = set(stems(text))
        score, line, twin = max(((len(mine & b) / (len(mine | b) or 1), m, t) for b, m, t in bags), default=(0, 0, ""))
        twin = twin if score >= 0.4 else ""  # Below that it is another sentence, not a changed one
        twins.add(twin)
        shown.append(f"- {clip(text, 300)}" + (f"\n  + {clip(twin, 300)}" if twin else ""))
        lost = limits(text) - limits(twin)
        if lost:
            now = f"line {new.start + line}: {clip(twin, 200)}" if twin else "gone"
            loose.append(f"old line {old.start + n} had {', '.join(sorted(lost))}: {clip(text, 200)}\n    now {now}")
    rows = [t for _, t in more]
    loose += [f"new line {new.start + more[n - 1][0]}. {kind}: {words}" for kind, n, words, calm in risks("\n".join(rows), rows, lines_of(rows), True) if not calm]
    shown += [f"+ {clip(t, 300)}" for t in rows if t not in twins]
    if shown:
        print(clean(mask("TEXT (- dropped, + added)\n  " + "\n  ".join(shown[:60]) + (f"\n  ... {len(shown) - 60} more" if len(shown) > 60 else ""))))
    changed = [f"{k} {'added' if k not in old.texts else 'removed' if k not in new.texts else 'changed'}" for k in sorted({*old.texts, *new.texts} - {"SKILL.md"})
               if old.texts.get(k) != new.texts.get(k)] + ["files that are not text"] * (sorted(old.binary) != sorted(new.binary))
    if changed:
        print(clean(f"FILES: {', '.join(changed[:30])}. Read these changes yourself, they were not compared"))
    print(f"COST always {tokens(old.always):,.0f} -> {tokens(new.always):,.0f} tokens, when used {tokens(old.body):,.0f} -> {tokens(new.body):,.0f}")
    if loose:
        rest = f"\n  ... {len(loose) - 25} more" if len(loose) > 25 else ""
        print(clean(mask(f"LOOSER THAN BEFORE ({len(loose)}). Show these to the user\n  " + "\n  ".join(loose[:25]) + rest)))
        return 1
    same = old.text == new.text and not changed
    print("Both are the same." if same else "Nothing was found that loosens a limit. The meaning needs a reader.")
    return 3 if same else 0


def main():
    setup()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="what", required=True)
    c = {name: sub.add_parser(name) for name in ("check", "cost", "near", "trials", "compare")}
    for name in ("check", "near", "trials"):
        c[name].add_argument("folder", help="the folder that holds SKILL.md")
    c["check"].add_argument("--for", dest="target", choices=("claude-code", "claude-ai"), default="claude-code", help="where the skill will be used")
    c["check"].add_argument("--all", action="store_true", help="show every line of each kind")
    c["cost"].add_argument("folders", nargs="+", help="skill folders, or a folder of skills")
    c["trials"].add_argument("--runs", type=int, default=3, help="runs of each prompt, with and without the skill (3)")
    c["compare"].add_argument("old")
    c["compare"].add_argument("new")
    a = p.parse_args()
    if a.what == "trials" and not 1 <= a.runs <= 50:
        p.error("--runs must be between 1 and 50")
    return {"check": cmd_check, "cost": cmd_cost, "near": cmd_near, "trials": cmd_trials, "compare": cmd_compare}[a.what](a)


if __name__ == "__main__":
    start(main)
