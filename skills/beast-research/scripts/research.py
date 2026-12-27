#!/usr/bin/env python3
"""Keeps the sources of a piece of research, and checks a draft against them. Standard library, no network.

add FILE      save the text of a source under the next number: S1, S2 ... FILE is a text, a saved web page, or - for standard input
list          the saved sources, and what is weak about them
check DRAFT   compare a Markdown draft with the saved texts. Its claims name their source as [S1] or [S2, S4], or link to a saved address
"""
import sys
sys.dont_write_bytecode = True
import argparse, bisect, datetime, difflib, functools, hashlib, html, itertools, os, re, time, unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace as Box
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # With PYTHONSAFEPATH=1 Python does not look here by itself
from shared import clean, clip, decode, mask, read_text, setup, slash, start

LIMIT = 2_000_000  # characters of one text
FIELDS = ("title", "publisher", "url", "date", "read", "how", "origin")
MARK = "\x01"  # Stands for each character of a mark or an address in a draft, so that every place in the text stays the same
SIGNS = {**dict.fromkeys(map(ord, "\u2122\u00b2\u00b3\u00b9\u2070\u2074\u2075\u2076\u2077\u2078\u2079"), " "), 0xbd: ".5", 0xbc: ".25", 0xbe: ".75"}


def say(text):
    print(mask(clean(text)))


def blank(m, sign=" "):
    return re.sub(r"[^\n]", sign, m[0])


def plain(text):
    """One form for signs that two honest copies may write in different ways."""
    return unicodedata.normalize("NFKC", html.unescape(clean(text)).translate(SIGNS))


# ---------- words ----------

DASH, KEPT = "\u2010-\u2015\u2212-", "%$<>\u00a2-\u00a5\u20a0-\u20cf"  # Of all signs, only percent, currencies and comparisons change what a quote says
ALONE = r"\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff"  # Scripts without spaces between words
MINUS = r"(?<![\w)\]%])[\u2010-\u2013\u2212-](?=(?:US)?[$\u00a2-\u00a5\u20a0-\u20cf]?\d)"  # A dash before a number, but not the one in 10-20
PIECE = re.compile(rf"\d+(?:[.,:/]\d+)+|[{ALONE}]|[{KEPT}]|(?<=\d)[{DASH}](?=\d)|{MINUS}|(?:[^\W_{ALONE}]|[\u0300-\u036f\u0900-\u0dff])+")
COMMON = set("""the and for with that this from are was were has have had not but its their they them which who will would can could than then when where what
into over under about also been being our your his her out all any more most some such only very per one two there these those said says did does may might must
should after before during while because both each other same new""".split())
END = re.compile(rf"[.!?]{{1,3}}[\"')\]]{{0,3}}(?=[\s{MARK}]|$)")
SHORT = re.compile(  # Words that end in a full stop without ending a sentence
    r"\b(?:e\.g|i\.e|vs|approx|ca|cf|al|nos?|figs?|dr|mrs?|ms|prof|st|inc|ltd|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec|vol|pp?|incl|excl|avg|est|nr|bzw|"
    r"[a-z])\.$", re.I)
LEFT_OUT = re.compile(r"\[[^\[\]]{0,200}\]|\(\s?\.\s?\.\s?\.\s?\)|\.\s?\.\s?\.(?:\s?\.)?")


def words(text):
    """The words, numbers and signs of a text that count in a comparison, and their places."""
    found = list(PIECE.finditer(text))
    return ["-" if re.match(rf"[{DASH}]", m[0]) else m[0].casefold() for m in found], [m.span() for m in found]


def search(quote):
    """A pattern that finds a quote whatever stands between its words: line breaks, quotation marks, dashes, commas, the hyphen of a divided word.
    Only a minus sign is never passed over."""
    found = words(quote)[0]
    inside = rf"(?:(?!{MINUS})[^\w{KEPT}]|_)*".join(rf"[{DASH}]" if w == "-" else re.escape(w) for w in found)
    first, last = (re.match(rf"[{ALONE}]", w) for w in (found[0], found[-1]))
    return re.compile(("" if first else rf"(?<!\w)(?<!\d[.,:/])(?<!{MINUS})") + inside + ("" if last else r"(?!\w|[.,:/]\d)"), re.I)


def parts(quote):
    """What stands around an ellipsis or a remark in brackets. [W]e is We."""
    return [x for x in LEFT_OUT.split(re.sub(r"\[(\w)\](?=\w)", r"\1", quote)) if words(x)[0]]


def stems(text):
    out = set()
    for w in words(text)[0]:
        if (len(w) > 2 or w.isdigit()) and w not in COMMON:
            end = next((e for e in ("ing", "ies", "ed", "es", "ly", "s") if w.endswith(e) and len(w) - len(e) > 3), "")
            out.add(w[:len(w) - len(end)].rstrip("e") if len(w) > 4 else w)
    return out


def sentences(text):
    """Start and end of each sentence. A mark after the full stop belongs to the sentence before it."""
    at = 0
    for m in END.finditer(text):
        rest = text[m.end():m.end() + 3000]
        then = m.end() + len(rest) - len(rest.lstrip(" \t\n" + MARK))
        marked, small = MARK in text[m.end():then], text[then:then + 1].islower()
        if m.end() <= at or not marked and (small or SHORT.search(text[max(0, m.start() - 8):m.start() + 1])):
            continue
        yield at, m.end() if small else then
        at = m.end() if small else then
    if text[at:].strip():
        yield at, len(text)


# ---------- numbers and dates ----------

SMALL = {w: n for n, w in enumerate("""zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen
seventeen eighteen nineteen""".split())}
SMALL.update({w: n * 10 for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}, dozen=12)
SCALE = {"hundred": 100, "thousand": 10**3, "k": 10**3, "lakh": 10**5, "million": 10**6, "mn": 10**6, "m": 10**6, "crore": 10**7,
         "billion": 10**9, "bn": 10**9, "b": 10**9, "trillion": 10**12}
MONEY = {"$": "us$ usd dollar", "\u20ac": "eur euro", "\u00a3": "gbp pound", "\u20b9": "inr rs rs. rupee", "\u00a5": "jpy yen", "RM": "myr ringgit", "CHF": ""}
UNITS = {name: unit for unit, names in {
    **MONEY, "percent": "% pct percentage prozent", "second": "sec", "minute": "min", "hour": "hr h", "day": "", "week": "", "month": "", "year": "yr", "decade": "",
    "times": "time x", "KB": "", "MB": "", "GB": "", "TB": "", "km": "", "miles": "mile", "kg": ""}.items() for name in [unit.lower(), *names.split()]}
# From 5 to 7 percent is 2 percentage points, and 40 percent
UNITS.update(dict.fromkeys(("percentage point", "percent point", "% point", "pp", "prozentpunkt", "prozentpunkte"), "percentage points"))
UNIT = "|".join(re.escape(u).replace(r"\ ", r"[\s-]{1,3}") for u in sorted(UNITS, key=len, reverse=True))
LONG = "hundred|thousand|million|billion|trillion|lakh|crore"
SPELLED = rf"(?:{'|'.join(sorted(SMALL, key=len, reverse=True))}|{LONG})"
NUMBER = re.compile(
    rf"(?P<minus>{MINUS}|\bminus\s)?(?P<money>(?:US)?\$|[\u20ac\u00a3\u20b9\u00a5]|\b(?:USD|EUR|GBP|INR|JPY|MYR|RM|CHF|Rs\.?))?(?P<less>\s?{MINUS})?\s?(?<!\d)"
    rf"(?P<run>\d{{1,3}}(?: \d{{3}}){{1,4}}(?![\d.,]?\d)|\d{{1,15}}(?:[.,'\u2019]\d{{1,15}}){{0,8}}(?!\d)|\b{SPELLED}(?:[\s-](?:and\s)?{SPELLED}\b){{0,6}}(?!\w))"
    rf"(?P<scale>\s?(?:{LONG})s?\b|(?:bn|mn|[kmb])\b)?(?:[\s-]{{0,3}}(?P<unit>{UNIT})s?(?!\w))?", re.I)
MONTH = "(?P<m>Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
DATES = [re.compile(p) for p in (
    r"(?<![\d.])(?P<y>(?:1[5-9]|20)\d\d)[-/.](?P<m>\d{1,2})(?:[-/.](?P<d>\d{1,2}))?(?![\d-])", r"(?<![\d./])(?P<d>\d{1,2})[./](?P<m>\d{1,2})[./](?P<y>\d{4})(?![\d/])",
    rf"(?:(?<!\d)(?P<d>\d{{1,2}})(?:st|nd|rd|th|\.)?\s{{1,3}}(?:of\s)?)?\b{MONTH}\b\.?(?:\s{{1,3}}(?P<e>\d{{1,2}})(?:st|nd|rd|th)?(?![\d%]|[.,:]\d|\s?percent))?"
    r"(?:,?\s{1,3}(?P<y>\d{4})(?!\d))?")]
IN_TIME = re.compile(r"\b(?:in|since|until|by|from|to|of|during|before|after|early|late|mid|last|and|between)[ -]$", re.I)  # May and March are also verbs
IN_A_NAME = re.compile(
    r"\w$|[^\W\d_]-$|\b(?:step|section|fig(?:ure|\.)?|table|chapter|part|question|option|phase|pages?|pp?\.|lines?|item|point|note|appendix|version|level)\s$", re.I)
LESS = re.compile(  # A loss of 3.4 and -3.4 are the same
    r"\b(?:negative|minus|loss(?:es)?|lost|los(?:e[sd]?|ing)|deficit|f[ae]ll(?:s|en|ing)?|drop\w*|declin\w*|decreas\w*|reduc\w*|down|lower\w*|less|fewer|below|under|"
    r"shr[aiu]nk\w*|cut\w*|s[au]nk|sink\w*|slump\w*|contract(?:s|ed|ion)|sav(?:ed|es|ing)\w*|slid\w*|slip\w*|plung\w*|plummet\w*|tumbl\w*|eas(?:e[sd]?|ing)|weak\w*|wors\w*|"
    r"dip(?:s|ped)?|shed\w*|shav\w*|trim\w*|collaps\w*|crash\w*|retreat\w*|reced\w*|diminish\w*|shortfall|outflow\w*|behind|in the red|off(?= (?:by )?\W?\d))\b", re.I)
MAYBE = re.compile(r"[\u2010-\u2013\u2212-]\s(?:US)?[$\u00a2-\u00a5\u20a0-\u20cf]?$|\d\s[\u2010-\u2013-]$")  # A minus sign with a blank, or only a dash. 10 -20 is mostly a range
ROUGH = re.compile(
    r"(?:\b(?P<under>nearly|almost|just under|under|less than|fewer than|below|up to|at most)|\b(?P<over>over|more than|above|at least|upwards of)|"
    r"\babout|\baround|\broughly|\bapproximately|\bapprox\.?|\bsome|\bcirca|\bca\.|\bclose to|[~\u2248])\s{0,3}(?:an? |the )?$", re.I)


def readings(run):
    """The values that a written number can have, and the size of its last digit. 1,200 is 1200. 1.200 is 1200 or 1.2. Two hundred is 200. 2.1.196 is a name."""
    total = now = 0
    for w in re.findall(r"[a-z]+", run.lower()):
        if w == "hundred":
            now = max(now, 1) * 100
        elif w in SCALE:
            total, now = total + max(now, 1) * SCALE[w], 0
        now += SMALL.get(w, 0)
    if not run[0].isdigit():
        return {float(total + now)}, 1
    digits = re.sub(r"\D", "", run)
    if digits == run or re.fullmatch(r"[1-9]\d{0,2}(?:([,. '\u2019])\d{3})(?:\1\d{3})*|[1-9]\d?(?:,\d\d)+,\d{3}", run):
        return {float(digits)} | ({float(run)} if re.fullmatch(r"\d+\.\d+", run) else set()), 1
    m = re.fullmatch(r"(\d+|\d{1,3}(?:[,. '\u2019]\d{3})+)[.,](\d+)", run)
    return ({float(re.sub(r"\D", "", m[1]) + "." + m[2])}, 10.0 ** -len(m[2])) if m else ({run}, 0)


def facts(text, strict=True):
    """Every number and date of a text. `strict` leaves out digits that state nothing, such as those in names and in Figure 3."""
    out = []

    def keep(kind, values, m, **more):
        start = m.start() + len(m[0]) - len(m[0].lstrip())
        base = {"kind": kind, "values": values, "start": start, "end": m.end(), "text": text, "unit": None, "small": False, "year": False}
        out.append(Box(**{**base, "shown": " ".join(m[0].split()).rstrip("."), **more}))

    def date(m):
        got = m.groupdict()
        month = int(got["m"]) if got["m"].isdigit() else "janfebmaraprmayjunjulaugsepoctnovdec".index(got["m"][:3].lower()) // 3 + 1
        y, d = (int(v) if v else None for v in (got["y"], got["d"] or got.get("e")))
        ways = {(y, a, b) for a, b in ((month, d), (d, month) if re.match(r"\d{1,2}[./]\d", m[0]) else (month, d)) if a and 0 < a < 13 and (b is None or 0 < b < 32)}
        if not ways or strict and not y and not d and not IN_TIME.search(text[max(0, m.start() - 9):m.start()]):
            return m[0]
        keep("date", ways, m)
        return blank(m)

    text = re.sub(r"(?i)\bhalf an? (?=[mbt]rillion|[mb]illion)", lambda m: "0.5 ".rjust(len(m[0])), re.sub(r"(?i)\bper cent\b", "percent ", text))
    for pattern in DATES:
        text = pattern.sub(date, text)
    if strict:
        text = re.sub(r"(?<![\d/])\d{1,4}/\d{1,4}(?![\d/])", blank, text)
    for m in NUMBER.finditer(text):
        run, scale, before, after = m["run"], (m["scale"] or "").strip().lower(), text[max(0, m.start("run") - 12):m.start("run")], text[m.end("run"):m.end("run") + 3]
        (values, step), unit = readings(run), UNITS.get(re.sub(r"[\s-]+", " ", (m["money"] or m["unit"] or "").lower()))
        year, exact = bool(re.fullmatch(r"(?:1[5-9]|20)\d\d", run)) and not scale and not unit, values == {run}
        name = not m["money"] and not year and not exact and IN_A_NAME.search(before) or not scale and not unit and re.match(r"(?:st|nd|rd|th|[A-Z])\b", after)
        if strict and (name or run.lower() == "one"):
            continue
        if scale and not exact:
            values, step = {v * SCALE[scale.rstrip("s")] for v in values}, step * SCALE[scale.rstrip("s")]
        if not exact and not year and (m["minus"] or m["less"]) and not MAYBE.search(before):
            values = {-v for v in values}
        elif not exact and not year and (MAYBE.search(before) or LESS.search(text[max(0, m.start() - 80):m.end() + 40])):
            values = values | {-v for v in values}
        for part in [values] + ([{float(p)} for p in run.split()] if " " in run and run[0].isdigit() and not strict else []):
            keep("name" if exact else "number", part, m, step=step, unit=unit, small=run[0].isalpha() and not unit and max(map(abs, part)) < 13, year=year)
    return sorted(out, key=lambda f: f.start)


def close_to(f, want, have):
    """Whether a number of the source may be written like this: rounded to the digits shown, or after words such as about, over and nearly."""
    if want * have < 0:
        return False
    want, have = abs(want), abs(have)
    gap, rough = have - want, ROUGH.search(f.text[max(0, f.start - 22):f.start])
    if abs(gap) <= f.step * 0.50001 or not want:
        return abs(gap) <= f.step * 0.50001
    if not rough:
        return want >= 1000 and want % 100 == 0 and abs(gap) < have * 0.01
    digits = f"{want / f.step:.0f}"
    core = digits.rstrip("0")
    place = f.step * 10 ** (len(digits) - len(core)) * (5 if len(core) > 1 and core[-1] == "5" else 1)  # 40,000 is rounded to 10,000 and 45 to 5
    return 0 <= gap < place if rough["over"] else -place < gap <= 0 if rough["under"] else abs(gap) <= place / 2


def worked_out(f, others):
    """Whether a number follows from two others of its sentence: a sum, a difference, a share or a change in percent."""
    share = f.unit == "percent"
    return any(close_to(f, abs(w), abs(r)) for a, b in itertools.permutations(others[:5], 2) for w in f.values
               for r in (a + b, abs(a - b), a * b, *((abs(a - b) / b * 100, a / b * 100) if share and b else (a / b,) if b else ())))


# ---------- sources ----------

BLOCK = re.compile(r"</?(?:p|div|br|li|tr|h[1-6]|table|section|article|header|footer|aside|main|[uod]l|d[td]|blockquote|pre|figure|figcaption|title|"
                   r"option|form|hr|body)\b[^<>]{0,20000}>", re.I)
WEB = re.compile(r"\s*(?:<\?xml[^<>]{0,300}>\s*)?(?:<!--[^<>]{0,2000}-->\s*)?<(?:!doctype\s+html|html|head|body|div|article|main|section|p)\b", re.I)
NOISE = re.compile(  # What a person who copies a sentence from a saved page would not copy: link targets, tags, footnote signs, signs for bold text
    r"!\[[^\[\]\n]{0,500}\]\([^()\n]{0,2000}\)|(?<=\])\([^()\s]{0,2000}(?:\([^()\s]{0,300}\)[^()\s]{0,500})?(?:\s\"[^\"\n]{0,300}\")?\)|</?[A-Za-z][^<>\n]{0,1000}>|"
    r"\[\^?(?:\d{1,3}|[a-z]|citation needed)\]|\^\[?\d{1,3}\]?|^[ \t]{0,3}>[ \t>]{0,10}|\*{1,3}|(?<!\w)_{1,3}(?=\w)|(?<=[\w.!?])_{1,3}(?!\w)|`", re.M)
DENIES = re.compile(r"\b(?:no|not|none|never|without|however|but|fail\w*|unlikely)\b|n't\b", re.I)


def page_text(page):
    """The readable text of a web page: a line for each block, without scripts and menus."""
    for start, end in [("<!--", "-->")] + [(rf"<{x}\b", rf"</{x}\s*>") for x in ("script", "style", "svg", "template", "nav")]:
        kept, at = [], 0
        for m in re.finditer(start, page, re.I):
            if m.start() >= at:
                close = re.compile(end, re.I).search(page, m.end())
                if not close:
                    break
                kept.append(page[at:m.start()])
                at = close.end()
        page = "".join(kept) + page[at:]
    page = BLOCK.sub("\n", re.sub(r"\s+", " ", page))
    page = re.sub(r"(?i)<sup\b[^<>]{0,500}>", "^", re.sub(r"(?i)<t[dh]\b[^<>]{0,5000}>", " | ", page))
    lines = (" ".join(line.split()) for line in html.unescape(re.sub(r"</?[a-zA-Z!?][^<>]{0,20000}>", "", page)).split("\n"))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines))


def address(url):
    """What different ways of writing one address have in common."""
    url, _, place = re.sub(r"(?i)^<?(?:[a-z][a-z0-9+.-]{0,20}://)?(?:www\.)?", "", plain(url).strip()).rstrip(">").partition("#")
    base, _, query = (url + ("#" + place if place[:1] in ("/", "!") else "")).partition("?")
    host, _, path = base.partition("/")
    rest = "&".join(p for p in query.split("&") if p and not re.match(r"(?i)(?:utm_\w+|fbclid|gclid|ref|ref_src)=", p))
    path = re.sub(rb"%([0-9a-fA-F]{2})", lambda m: bytes([int(m[1], 16)]), path.encode("utf-8", "replace")).decode("utf-8", "replace")
    return host.lower() + "/" + path.rstrip("/") + ("?" + rest if rest else "")


class Source:
    """A saved text. Its file starts with lines such as "title: ...", which a person can read and correct."""

    def __init__(self, path):
        raw = (read_text(path, 5 * LIMIT) or "").replace("\r\n", "\n")
        top, _, rest = raw.partition("\n\n")
        head = dict(line.split(": ", 1) for line in top.split("\n") if line.split(": ")[0] in FIELDS and ": " in line)
        for name in FIELDS:
            setattr(self, name, head.get(name, "").strip() or "unknown")
        self.id, self.path, self.first = path.stem, path, top.count("\n") + 3 if head else 1
        self.address = address(self.url) if self.url != "unknown" else self.id
        text = NOISE.sub(blank, re.sub(r"([^\W\d_])-[ \t]*\n[ \t]*([^\W\d_]{1,40})", r"\1\2\n", plain(rest if head else raw)))  # Joins divided words
        self.size, self.whole = len(text), self.how not in ("summary", "snippet") and bool(text.strip())
        self.text = text + "\n\n" + plain(f"{self.title}. {self.publisher}. {self.date}. {self.read}.")  # So that a claim may also use these
        found = words(text)[0]
        self.runs = set(zip(*(found[i:] for i in range(5))))

    @functools.cached_property
    def index(self):
        """Every number of this source with the units it has, and its dates."""
        got = Box(number=defaultdict(set), dates=set())
        for f in facts(self.text, False):
            for v in f.values:
                got.dates.add(v) if f.kind == "date" else got.number[v].add(f.unit)
        if re.search(r"\bhal(?:f|ved)\b", self.text):
            got.number[50.0].add("percent")
        got.units = set().union(*got.number.values())
        got.years = {y for y, _, _ in got.dates} | {v for v in got.number if isinstance(v, float) and 1000 <= v < 3000}
        return got

    @functools.cached_property
    def passages(self):
        """(start, end, stems) of each sentence. `spread` counts in how many of them a stem stands."""
        blocks = re.finditer(r"(?:[^\n]|\n(?![ \t]*\n)){1,20000}", self.text[:self.size])
        out = [(m.start() + s, m.start() + e, stems(m[0][s:e])) for m in blocks for s, e in sentences(m[0])]
        self.spread = Counter(w for _, _, found in out for w in found)
        return out

    def place(self, at):
        return f"{self.id}:{self.first + self.text.count(chr(10), 0, at)}" if at < self.size else f"{self.id}, title"

    def quote(self, quote):
        """Where a quote stands: (start, end, what its ellipsis leaves out), or None. The parts around an ellipsis must follow each other."""
        whole = search(quote).search(self.text)
        spans, at = [whole.span()] if whole else [], 0
        for part in [] if whole else parts(quote):
            m = search(part).search(self.text, at)
            if not m:
                return None
            spans.append(m.span())
            at = m.end()
        gaps = [clip(self.text[a:b], 160) for (_, a), (b, _) in zip(spans, spans[1:]) if words(self.text[a:b])[0]]
        return (spans[0][0], spans[-1][1], " / ".join(gaps)) if spans else None

    def closest(self, quote):
        """The passage that is most like a quote and what differs, as lines for the report. None if nothing is similar."""
        (mine, my_places), (yours, places) = words(quote), words(self.text)
        size, near = len(mine), difflib.SequenceMatcher(None, mine, yours, autojunk=False).find_longest_match(0, len(mine), 0, len(yours))
        low, high = max(near.b - near.a - 5, 0), near.b - near.a + size + 5
        blocks = [b for b in difflib.SequenceMatcher(None, mine, yours[low:high], autojunk=False).get_matching_blocks() if b.size]
        if sum(b.size for b in blocks) * 2 < size or not any(len(w) > 3 for b in blocks for w in mine[b.a:b.a + b.size]):
            return None
        first, last = max(low + blocks[0].b - blocks[0].a, 0), min(low + blocks[-1].b + size - blocks[-1].a, len(yours))
        cut = lambda text, spans: clip(text[spans[0][0]:spans[-1][1]], 220) if spans else ""
        out = [f'{self.place(places[first][0])} has "{cut(self.text, places[first:last])}"']
        for tag, i, j, k, m in difflib.SequenceMatcher(None, mine, yours[first:last], autojunk=False).get_opcodes():
            a, b = cut(quote, my_places[i:j]), cut(self.text, places[first + k:first + m])
            if tag != "equal":
                out.append(f'the draft says "{a}", the source "{b}"' if a and b else f'"{a}" is not in the source' if a else f'the draft leaves out "{b}" without a sign')
        return out[:6]

    def lacks(self, f):
        """An empty text if the number or date stands in this source, in any way of writing it. Otherwise what is wrong."""
        i = self.index
        if f.kind == "date":
            same = lambda want, have: want is None or have is None or want == have
            fits = any(same(y, a) and m == b and d in (None, c) and (a or y is None or y in i.years) for y, m, d in f.values for a, b, c in i.dates)
            return "" if fits else "missing"
        units = {u for v in f.values for u in i.number.get(v, ())}
        if not units and f.kind == "number":
            units = {u for v in i.number if isinstance(v, float) for w in f.values if close_to(f, w, v) for u in i.number[v]}
        if f.year and f.values & i.years or units and (not f.unit or f.unit in units):
            return ""
        if None in units:
            return f"there without a currency, and the draft says {f.unit}" if f.unit in MONEY and f.unit not in i.units else ""
        return f"there with {' and '.join(sorted(units))}, not with {f.unit}" if units else "missing"

    def around(self, start, end, size=330):
        """The sentence at this place and what follows it in its paragraph, because limits usually come after a claim."""
        first = max((s for s, _, _ in self.passages if s <= start), default=0)
        stop = self.text.find("\n\n", end)
        return clip(self.text[max(first, start - size // 2):stop if stop >= 0 else len(self.text)], size)

    def best(self, claim, against=False):
        """(start, end) of the sentence that has most in common with a claim, or None. `against` prefers sentences that deny something."""
        score = lambda p: sum(1 / self.spread[w] for w in claim & p[2]) * (2 if against and DENIES.search(self.text[p[0]:p[1]]) else 1)
        top = max(self.passages, key=score, default=None)
        return top[:2] if top and len(claim & top[2]) > 1 else None


@functools.lru_cache(maxsize=None)
def copied(a, b):
    """The share of equal five-word runs, if it is high enough to call one a copy of the other. Pages of one site repeat their menus, so they need more."""
    part = len(a.runs & b.runs) / max(min(len(a.runs), len(b.runs)), 1)
    return part if part >= (0.6 if a.address.split("/")[0] == b.address.split("/")[0] else 0.3) else 0


def one_origin(a, b):
    """Why two sources count as one, or an empty text. A source without a stated origin counts as its publisher."""
    x, y = ("".join(words(s.origin if s.origin != "unknown" else s.publisher)[0]) for s in (a, b))
    stated = a.origin != "unknown" or b.origin != "unknown"
    same = stated and (x == y or x == b.id.lower() or y == a.id.lower() or a.origin == "unknown" and y in x or b.origin == "unknown" and x in y)
    return " and ".join([f"{copied(a, b):.0%} of the text is the same"] * bool(copied(a, b)) + ["they go back to the same origin"] * bool(same))


def place(named, new=False):
    """The folder with the sources: the one that was named, `research` here if it holds some, else one outside the project. After a day without a new source `add` starts the next one."""
    if named:
        return Path(named)
    if any(Path("research").glob("S[0-9]*.txt")):
        return Path("research")
    here = os.path.realpath(os.getcwd())
    name = re.sub(r"[^\w.-]+", "-", Path(here).name).strip(".-")[:40] or "folder"
    base = Path.home() / ".beast" / "research" / f"{name}-{hashlib.sha256(here.encode('utf-8', 'replace')).hexdigest()[:6]}"
    try:
        last = max((d for d in base.iterdir() if d.is_dir()), key=lambda d: d.stat().st_mtime, default=None)
    except OSError:
        last = None
    if last and (not new or time.time() - last.stat().st_mtime < 86_400):
        return last
    today = datetime.date.today().isoformat()
    return next(d for n in itertools.count(1) for d in [base / (today + (f"-{n}" if n > 1 else ""))] if not d.exists())


def load(folder):
    try:
        found = [(int(m[1]), p) for p in Path(folder).iterdir() for m in [re.fullmatch(r"S(\d{1,6})\.txt", p.name)] if m]
    except FileNotFoundError:
        return []
    except OSError as e:
        sys.exit(f"The folder {slash(folder)} could not be read: {e.strerror or e}")
    return [Source(p) for _, p in sorted(found)]


# ---------- the draft ----------

LIST_HEAD = re.compile(
    r"(?:#{1,6}\s*|\*\*|__)?\s*(?:\d{1,2}\.?\s)?\s*(?:sources?|references?|bibliography|works cited|citations?|footnotes?|endnotes?|further reading|quellen|literatur)"
    r"(?:\s+(?:and|used|consulted|cited|checked|read|list)\b[^\n]{0,60})?\s*:?\s*(?:\*\*|__)?\s*:?\s*#{0,6}\s*", re.I)
ENTRY = re.compile(r"\s{0,12}(?:[-*+]\s{1,4})?(?:\*\*)?(?:\\?\[\^?([\w.-]{1,20})\\?\]|(S?\d{1,3})(?=[.):]))(?:\*\*)?[.):]?\s")
URL = r"https?://(?:[^\s<>\"'`()\[\]{}|]|\([^\s()]{0,200}\)){3,2000}(?<![.,;:!?*_])"
ONE = r"S\d{1,4}(?:,?\s{0,2}(?:pp?|pages?|para|sec(?:tion)?|lines?|ch(?:apter)?|table|fig(?:ure)?|\u00a7)\.?\s{0,2}[\w.:\u2013-]{1,15})?"
REFERENCE = re.compile("|".join((
    r"(?P<image>!\[[^\[\]\n]{0,500}\]\([^()\n]{0,2000}\)|<!--(?:(?!<!--)[^\n]){0,5000}?-->)",
    r"\[(?P<label>(?:[^\[\]\n]|\[[^\[\]\n]{0,100}\]){0,500})\]\(\s{0,3}<?(?P<to>https?://(?:[^\s<>()]|\([^\s<>()]{0,200}\)){1,2000})>?"
    r"(?:\s{1,3}[\"'(][^\n\"]{0,300}[\"')])?\s{0,3}\)",
    rf"(?P<url>{URL})", rf"(?P<saved>\\?\[\s{{0,2}}{ONE}(?:\s{{0,2}}(?:,|;|&|/|\+|and|to|[{DASH}])\s{{0,2}}{ONE}){{0,20}}\s{{0,2}}\\?\])",
    rf"\[\^?(?P<name>[\w.-]{{1,20}}(?:\s{{0,2}}[,;{DASH}]\s{{0,2}}\^?\d{{1,3}}){{0,10}})\]")), re.I)
QUOTED = re.compile(r"(?<![^\W_])\"(?=\S)([^\"]{0,3000}[^\s\"])\"|(?<![\w'])'(?=\w)((?:[^'\"]|(?<=\w)'(?=\w)){8,600})'(?!\w)")
SOURCE_LINE = re.compile(r"\W*(?:sources?|quellen?|references?)\s*:|"
                         r"\W*(?:(?:sources?|references?|see|from|based|on|data|all|figures?|numbers?|and|also)\b\W*){0,6}\Z", re.I)
CURLY = {**dict.fromkeys(map(ord, "\u201c\u201d\u201e\u201f\u00bb"), '"'), **dict.fromkeys(map(ord, "\u2018\u2019\u201a\u201b"), "'")}


class Draft:
    """A Markdown text as units: sentences, list items and table rows. Each has its line, its quotes, its numbers and the marks that name its sources."""

    def __init__(self, text):
        self.marks, self.labels, self.units, self.odd, self.skipped = [], {}, [], [], Counter()
        breaks = [m.start() for m in re.finditer("\n", text)]
        self.line = lambda at: bisect.bisect_left(breaks, at) + 1
        blocks = self.blocks(text)
        text = self.hide(text)
        firsts = [m.start for m in self.marks]
        for block in blocks:
            self.split(text, block, self.marks[bisect.bisect_left(firsts, block.start):bisect.bisect_left(firsts, block.end)])

    def blocks(self, text):
        """The parts that make statements. Code, comments and the list of sources make none, but the list gives the addresses behind marks such as [1].
        A paragraph and the list or table below it form one group."""
        out, last, group, at, until, listing, empty = [], None, 0, 0, None, "", True
        for n, row in enumerate(text.split("\n"), 1):
            s, start, at, before, empty = row.strip(), at, at + len(row) + 1, empty, not row.strip()
            if until:
                until = None if re.match(until[0], row) else until
                continue
            fence, entry = re.match(r"[\s>]{0,12}(`{3,}(?=[^`]*$)|~{3,})", row), ENTRY.match(row)
            heading = re.match(r"\s{0,3}(?:#{1,6}\s|\*\*[^*]{1,100}\*\*:?\s*$)", row)
            if fence or "<!--" in row and "-->" not in row[row.rfind("<!--"):]:
                until, last = (rf"[\s>]*{fence[1]}[`~]*\s*$" if fence else r".*?-->", n), None
                self.skipped["code block" if fence else "comment"] += 1
                continue
            if s and LIST_HEAD.fullmatch(s):
                listing = "all" if heading else "entries"
                self.skipped["list of sources"] += 1
            elif listing and (heading or listing == "entries" and s and before and not entry and s[0] not in "-*+" and "://" not in s):
                listing = ""
            if listing or entry and re.match(r"\s{0,3}\[[^\]]+\]:", row):
                if entry:
                    link = re.search(URL, row)
                    self.labels[(entry[1] or entry[2]).lower()] = address(link[0]) if link else ""
                last = None
                continue
            if not s or re.fullmatch(r"[=*_ -]+", s) or "|" in s and set(s) <= set("|-: "):  # A line under a paragraph or a row makes that a heading
                if s and last and (s[0] in "=-" and last.kind == "text" or "|" in s):
                    last.kind = "header" if "|" in s else "head"
                last = last if "|" in s else None
                continue
            item, table = re.match(r"\s{0,20}(?:[-*+]|\d{1,3}[.)])\s{1,4}(?=\S)", row), "|" in s and (s[0] == "|" or last and last.kind in ("row", "header"))
            kind = "head" if heading and s[0] == "#" else "row" if table else "item" if item else "quote" if s[0] == ">" else "text"
            if last and (kind == "text" and last.kind in ("text", "item", "quote") or kind == last.kind == "quote"):
                last.end = start + len(row)
                continue
            if kind == "head" or kind == "text" and not SOURCE_LINE.match(re.sub(r"\[[^\]]{0,300}\]|\(https?:[^)]{0,2000}\)", "", s)):
                group += 1
            last = Box(kind=kind, start=start + (item.end() if kind == "item" else 0), end=start + len(row), group=group)
            out.append(last)
        if until:
            self.odd.append(f"everything after line {until[1]}, because the code block or comment that starts there never ends")
        return out

    def hide(self, text):
        """Notes every mark, link and address, and hides it, so that its digits are not taken for a number."""
        def note(m):
            start, keys = m.start(), []
            if m["image"]:
                return blank(m)
            if m["to"]:
                before, after = m.string[max(0, start - 3):start].rstrip()[-1:], m.string[m.end():m.end() + 3].lstrip()[:1]
                alone = re.fullmatch(r"[\[\]^\dS\s]*", m["label"]) or before and after and before in "([,;|" and after in ")],;|"
                start, keys = start if alone else m.end("label"), [address(m["to"])]  # Without its text, if that only names the source
            elif m["url"]:
                keys = [address(m[0])]
            elif m["name"] and m["name"].lower() in self.labels:
                keys = [self.labels[m["name"].lower()] or f"[{m['name']}]"]
            elif m["saved"] or re.fullmatch(rf"[\d\s,;^{DASH}]+", m["name"]) and any(x.isdigit() for x in self.labels):
                letter = "S" if m["saved"] else ""
                pairs = re.findall(rf"{letter}0{{0,3}}(\d{{1,4}})(?:\s{{0,2}}(?:[{DASH}]|to)\s{{0,2}}\^?{letter}?0{{0,3}}(\d{{1,4}}))?", m[0], re.I)
                numbers = [letter + str(n) for a, b in pairs for n in range(int(a), min(int(b or a), int(a) + 50) + 1)]  # S1-S3 is three sources
                keys = [self.labels.get(n.lower()) or (n if letter else f"[{n}]") for n in numbers]
            if keys:
                self.marks.append(Box(start=start, end=m.end(), keys=keys))
            return m.string[m.start():start].replace("[", " ", 1) + re.sub(r"[^\n]", MARK, m.string[start:m.end()]) if keys else m[0]

        text = re.sub(rf"\(\s{{0,3}}{MARK}[{MARK}\s,;&]{{0,3000}}\)", lambda m: blank(m, MARK), REFERENCE.sub(note, text))
        text = re.sub(r"(?<=\])\([^()\s]{0,500}(?:\s\"[^\"\n]{0,200}\")?\)|</?[A-Za-z][^<>\n]{0,1000}>", blank, text)
        self.code = [m.span() for m in re.finditer(r"(`{1,2})[^`\n]{1,300}\1", text)]
        text = re.sub(r"\u00ab(\s?)", r'\1"', re.sub(r"(\s?)\u00bb(?!\w)", r'"\1', text)).translate(CURLY)
        return re.sub(r"\*{1,3}(?=\S)|(?<=\S)\*{1,3}|(?<!\w)_{1,3}(?=\w)|(?<=[\w.!?,)\"'])_{1,3}(?!\w)|~~|`", blank, text)

    def split(self, text, block, marks):
        """Adds the sentences of a block to the units, each with its marks, quotes and numbers."""
        part = re.sub(r"(?m)^[ \t]{0,3}>[ \t>]{0,10}" if block.kind == "quote" else r"\A\s{0,3}#{1,6}\s", blank, text[block.start:block.end])
        quoted = [Box(start=m.start(), end=m.end(), inner=(m[1] or m[2]).replace(MARK, " ")) for m in QUOTED.finditer(part)]
        self.odd += [f"a quotation mark without a partner in line {self.line(block.start + m.start())}" for m in re.finditer(r"(?<!\w)\"(?=\w)", QUOTED.sub(blank, part))]
        if block.kind == "quote" and not any(len(q.inner.split()) > 2 for q in quoted) and not re.match(r"\s*(?:\[!\w+\]|\w+:)", part):
            body = re.sub(rf"\n\s*[~{DASH}]{{1,2}}\s?[^\n]*\s*\Z", "", part)  # Without the line that says who said it
            quoted = [Box(start=0, end=len(body), inner=body.replace(MARK, " "))]
        own, shield, units, starts = list(part.replace(MARK, " ")), list(part), [], []
        for q in quoted:
            q.size = len(words(q.inner)[0])
            shield[q.start + 1:q.end - 3] = "x" * max(q.end - q.start - 4, 0)  # A quote is never cut
            if q.size > 2:
                own[q.start:q.end] = " " * (q.end - q.start)
        own = "".join(own)
        for s, e in sentences("".join(shield)) if block.kind in ("text", "item") else [(0, len(part))]:
            said = re.sub(r" (?=[.,;:!?)])|\( ?\)", "", " ".join(part[s:e].replace(MARK, " ").split()))
            line = self.line(block.start + s + len(part[s:e]) - len(part[s:e].lstrip()))
            units.append(Box(kind=block.kind, group=block.group, at=block.start, start=s, end=e, line=line, said=clip(said, 230), own=own[s:e], text=part,
                             marks=[], quotes=[], terms=[], facts=[], found={}, hints=[], good=[], left=[]))
            starts.append(s)
        unit_at = lambda place: units[bisect.bisect_right(starts, place) - 1]
        for m in marks:
            unit_at(m.start - block.start).marks.append(m)
        for q in quoted:
            (unit_at(q.start).quotes if q.size > 2 else unit_at(q.start).terms).append(q)
        for f in facts(own):
            unit_at(f.start).facts.append(f)
        self.units += [u for u in units if u.marks or re.search(r"\w", u.said)]


# ---------- commands ----------

COMPARES = re.compile(
    r"\b(?:(?!rather|other|whether|later|sooner|earlier|further|ever|never|over|under|another)[a-z]{2,12}er|more|less|fewer|worse)\s(?:[\w-]{1,20}\s){0,3}?than\b|"
    r"\b(?:twice|half|\w{3,6} times) as\b|\bas (?:many|much|fast|good|cheap|large|high|often) as\b|"
    r"\b(?:doubled|tripled|halved|outperform\w*|exceed(?:s|ed)|surpass\w*|compared (?:with|to))\b|"
    r"\b(?:the|its|their|one of the)\s(?:[\w-]{1,20}\s)?(?:(?:larg|bigg|small|high|low|fast|slow|cheap|old|new|long|short|saf|strong|weak)est|best|worst|"
    r"most (?!important|likely|useful|relevant|recent|of)\w+|least \w+)\b"
    r"(?!\s(?:way|guess|evidence|source|argument|answer|approach|next|case|reason|estimate|test|proof|question|to)\b)", re.I)
NO_CLAIM = re.compile(  # Questions, advice, and words about the research itself
    r"\?\W*$|\b(?:I|we)\s(?:(?:have|had|could|did|do|not|didn't|cannot|can't|would|also|only)\s){0,3}(?:read|opened|checked|searched|looked|"
    r"compared|saved|found no|find|recommend|suggest|advise|ask|test|verify|confirm|decide|buy|choose)\b|\byou (?:should|could|can)\b|"
    r"\b(?:is|are|remains?) (?:unknown|not known|unclear|open)\b|"
    r"\b(?:no|none of the|not one|neither)\s(?:\w{1,20}\s){0,3}(?:sources?|figures?|data|stud(?:y|ies)|evidence|information|prices?|proof|numbers?|answers?)\b|"
    r"^\W*(?:unknown\b|not known\b|whether\b|(?:ask|don't|consider|avoid|decide|wait|before you|if you)\b|"
    r"(?:check|try|use|run|do|buy|take|get|make|compare|keep|start|plan|measure|test|note|see|read|choose|pick)\s"
    r"(?:the|an?|your|it|for|at|first|whether|with|in|on|no|them|this|that|how|what)\b)", re.I)
OWN_DATE = re.compile(r"\b(?:as of|updated|checked|read|accessed|retrieved|written|prepared|saved|status|dated?|stand)\W{0,6}(?:on |from |at )?$", re.I)
OWN_COUNT = re.compile(r"\s{0,2}(?:source|page|word|claim|question|document|link|item|section|line|point|step|reason|quote|draft|report|part)s?\b", re.I)
SAID_SO = re.compile(r"\b(?:snippet|summary|summari[sz]ed|excerpt|abstract|not (?:been )?(?:opened|read|confirmed|verified)|unconfirmed|unverified|search result|"
                     r"second[ -]hand)\b", re.I)
ONE_VOICE = re.compile(r"\b(?:(?:one|same|single|common) (?:origin|source|voice)|not (?:two|three|independent|a second|separate)|"
                       r"(?:repeat|cop(?:y|ie)|echo|reprint)(?:s|ed|es)?|taken from|goes? back to|re(?:ly|lies|sts?) on)\b", re.I)
QUOTES, NUMBERS = "QUOTES THAT ARE NOT IN THEIR SOURCE", "NUMBERS AND DATES THAT ARE NOT IN THEIR SOURCE"
OPEN, NOWHERE, WEAK = "NO SOURCE NAMED", "MARKS THAT POINT TO NOTHING", "WEAK SUPPORT"


def incoming(name, limit):
    """The text of a file or of standard input. If there is none, the program ends."""
    data = sys.stdin.buffer.read(limit + 1) if name == "-" else b""
    text = read_text(name, limit) if name != "-" else decode(data)[0] if len(data) <= limit else None
    if text is None or text[:5] in ("%PDF-", "{\\rtf"):
        sys.exit(f"{name} could not be read as text. It is missing, larger than {limit // 10**6} MB, or another kind of file. "
                 "Turn a PDF into text first, for example with pdftotext.")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def day(text):
    if not re.fullmatch(r"\d{4}(?:-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12]\d|3[01]))?)?|unknown", text):
        raise argparse.ArgumentTypeError("use YYYY-MM-DD, or YYYY-MM or YYYY if no more is known, or unknown")
    return text


def cmd_add(a):
    text = incoming(a.file, 10 * LIMIT)
    page = bool(WEB.match(text))
    text = clean(page_text(text) if page else text).strip()
    if len(text) > LIMIT or not re.search(r"\w", text):
        sys.exit("Nothing was saved. " + ("There is no text in it." if not text or len(text) <= LIMIT else
                                          f"The text has more than {LIMIT:,} characters. Save the part that you use, and say so in the title."))
    folder = place(a.folder, new=True)
    store = load(folder)
    values = (a.title, a.publisher, a.url, a.date, datetime.date.today().isoformat(), a.how, a.origin)
    body = "".join(f"{name}: {' '.join(clean(value).split())}\n" for name, value in zip(FIELDS, values)) + "\n" + text + "\n"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for number in itertools.count(max((int(s.id[1:]) for s in store), default=0) + 1):
            try:  # Several helpers may save at the same time, so a number that is taken by now is skipped
                with open(folder / f"S{number}.txt", "x", encoding="utf-8", errors="replace", newline="\n") as f:
                    f.write(body)
                break
            except FileExistsError:
                continue
    except OSError as e:
        sys.exit(f"Nothing was saved. {slash(folder)} cannot be written: {e.strerror or e}")
    new, size = Source(folder / f"S{number}.txt"), len(text.split())
    say(f"Saved as {new.id}: {slash(new.path)} ({size:,} words, {a.how}{', the text of the web page' if page else ''})")
    for s in store:
        if s.address == new.address:
            say(f"- {s.id} has the same address ({s.how}). The two count as one page.")
        elif copied(new, s):
            say(f"- NEARLY THE SAME TEXT as {s.id}: {copied(new, s):.0%} of the shorter one. They count as one source. "
                "Find out who said it first, and name them as the origin.")
    if a.how == "full" and size < 60:
        say("- That is short for a full text. Is it the page itself, or an error, a sign-in or a cookie notice?")
    return 0


def cmd_list(a):
    a.folder = place(a.folder)
    store, today, notes = load(a.folder), datetime.date.today(), defaultdict(list)
    if not store:
        say(f"Nothing is saved in {slash(a.folder)} yet.")
        return 3
    y, m = divmod(max(today.year * 12 + today.month - 1 - (a.older_than or 0), 0), 12)
    limit = f"{y:04}-{m + 1:02}-{today.day:02}" if a.older_than is not None else ""
    say(f"{len(store)} source(s) in {slash(a.folder)}. To correct an entry, edit the first lines of its file.")
    for s in store:
        dated = s.date[:4].isdigit()
        old = dated and (s.date + "-12-31")[:10] < limit
        say(f"{s.id}  {s.date if dated else 'NO DATE'}{' (OLD)' * old}  {s.how if s.how == 'full' else s.how.upper()}  {clip(s.publisher, 60)}: {clip(s.title, 90)}")
        say(f"    origin: {clip(s.origin, 80)}  {s.url}")
        for name, true in (("no date", not dated), (f"older than {a.older_than} months", old), ("not the full text", s.how != "full"),
                           ("origin unknown", s.origin == "unknown"), ("no text could be read", not s.size)):
            notes[name] += [s.id] * true
    for p, q in itertools.combinations(store, 2):
        why = "they have the same address" if p.address == q.address else one_origin(p, q)
        notes["count as one"] += [f"{p.id} and {q.id} ({why})"] * bool(why)
    for name, found in notes.items():
        if found:
            say(f"- {name}: {', '.join(found)}")
    return 0


def resolve(draft, store):
    """Joins every mark of a draft with the saved sources behind it. Returns the names that no source stands behind: {name: lines}."""
    pages, unsaved, near = defaultdict(list), defaultdict(set), defaultdict(list)
    for s in store:
        pages[s.address].append(s)
    ids = {s.id: pages[s.address] for s in store}
    for u in draft.units:
        for mark in u.marks:
            found = [ids.get(key) or pages.get(key, []) for key in mark.keys]
            mark.sources, mark.whole = [s for some in found for s in some], all(any(s.whole for s in some) for some in found)
            for key, some in zip(mark.keys, found):
                if not some:
                    unsaved[key].add(u.line)
        near[u.group] += u.marks
    for u in draft.units:
        u.near = u.marks or near[u.group] or (near.get(u.group + 1, []) if u.kind in ("item", "row", "quote") else [])
        u.whole, u.sources = all(m.whole for m in u.near), list(dict.fromkeys(s for m in u.near for s in m.sources))
    return unsaved


def beside(u, place):
    """The sources whose marks stand next to a place in a sentence, after it and before it. Marks without words between them belong together."""
    if u.kind == "row" or not u.marks:
        return u.sources
    runs = [m.span() for m in re.compile(rf"{MARK}(?:[{MARK}\s,;&]|and\b|or\b)*").finditer(u.text, u.start, u.end)]
    next_to = [r for r in runs if r[0] >= place][:1] + [r for r in runs if r[1] <= place][-1:]
    return list(dict.fromkeys(s for a, b in next_to for m in u.marks if a <= m.start - u.at < b for s in m.sources))


def compare(u, store, fault, later, n):
    """Looks for every quote, number and date of a sentence in the sources that it names."""
    here, names = [s for s in u.sources if s.how != "summary"], " or ".join(s.id for s in u.sources)  # A summary is not in the words of the source
    for q in u.quotes:
        text, hit = f'"{clip(q.inner, 160)}"', next(((s.id, w) for s in here for w in [s.quote(q.inner)] if w), None)
        other = None if hit else next((s for s in store if s not in here and s.how != "summary" and s.quote(q.inner)), None)
        n["quote", "found" if hit else "not checked" if not other and not u.whole else "not found"] += 1
        if hit:
            u.found[hit[0]] = hit[1]
        elif other:
            fault(QUOTES if here else OPEN, u.line, f"{text} is in {other.id}, {f'not in {names}' if here else 'which is not named'}")
        elif not u.whole:
            later["a quote is not in the part that is saved, or nothing is saved"].add(u.line)
        elif here:
            part = next((p for p in parts(q.inner) if not any(s.quote(p) for s in here)), "")
            near = next(filter(None, (s.closest(part) for s in here)), ["nothing there is similar"]) if part else ["each of its parts is there, but not in this order"]
            fault(QUOTES, u.line, f"{text} is not in {names}", *near)
        elif q.size > 3 and not q.inner.rstrip().endswith("?"):
            fault(OPEN, u.line, f"{text} names no source, and no saved text has it")
    for f in u.facts:
        f.beside = beside(u, f.start)
        f.why = [s.lacks(f) for s in f.beside]
        (u.good if f.beside and not all(f.why) else u.left).append(f)
    n["number", "found"] += len(u.good) if u.marks else 0
    for f in u.left if u.marks else []:
        if f.kind == "number" and not f.small and set(f.why) <= {"missing"} and worked_out(f, [max(g.values) for g in u.good if g.kind == "number"]):
            u.hints.append(f"{f.shown} is not in the source, but it follows from the other numbers")
        elif not f.small:  # Small numbers in words, as in two reasons, state nothing about the source
            n["number", "not found" if u.whole else "not checked"] += 1
            if not u.whole:
                later["a number or date is not in the part that is saved, or nothing is saved"].add(u.line)
                continue
            other = next((f", but it is in {s.id}" for s in store if s not in f.beside and not s.lacks(f)), "")
            near = [f'{s.place(top[0])} has "{s.around(*top, 200)}"' for s in f.beside for top in [s.best(stems(u.own))] if top]
            why = next((w for w in f.why if w != "missing"), "not")
            fault(NUMBERS, u.line, f"{f.shown} is {why} in {' or '.join(s.id for s in f.beside)}{other}", *near[:1])


def unsupported(u, proven, code):
    """What in a sentence without a mark needs a source: numbers, dates, comparisons, superlatives. A sentence that repeats a claim with a source needs none."""
    claim, found = stems(u.own), []
    for f in u.left:
        before, value = f.text[max(0, f.start - 40):f.start], max(map(abs, f.values)) if f.kind == "number" else 0
        name = re.search(r"\w\W+[A-Z]\w*\s+$", before) and not f.unit and "," not in f.shown  # Windows 11, ISO 27001
        few = name or not f.year and not f.unit and value < 10 and f.kind == "number"
        own = OWN_DATE.search(before) if f.kind == "date" else few or f.small or before[-1:] == "#" or OWN_COUNT.match(f.text, f.end)
        rest, need = claim - stems(f.shown), 2 if f.kind == "number" and value < 10 else 1
        backed = any(len(rest & words_there) >= need and any(g.kind == f.kind and g.values & f.values for g in good) for words_there, good in proven)
        if not own and not backed and not any(s <= u.at + f.start < e for s, e in code):
            found.append(f.shown)
    compares = COMPARES.search(u.own)
    if compares and not u.near and not any(len(claim & words_there) > 2 for words_there, _ in proven):
        found.append(compares[0])
    return found


def weak(units, fault):
    """Claims of one paragraph that rest on less than they seem to: on a part of a text, or on several sources that repeat one voice."""
    text, claims = " ".join(u.own for u in units), [u for u in units if u.marks]
    here, named = list(dict.fromkeys(s for u in claims for s in u.sources)), [{s.address for s in u.sources} for u in claims]
    for u in claims:
        if u.sources and all(s.how in ("summary", "snippet") for s in u.sources) and not SAID_SO.search(text):
            fault(WEAK, u.line, f"rests only on a {u.sources[0].how} ({', '.join(s.id for s in u.sources)}), and the text does not say so")
    for i, s in enumerate(here if not ONE_VOICE.search(text) else []):
        kin = [t for t in here if t.address != s.address and one_origin(s, t)]
        family = {t.address for t in [s, *kin]}
        if kin and not any(t in here[:i] for t in kin) and (any(len(x) > 1 and x <= family for x in named) or set().union(*named) <= family):
            fault(WEAK, claims[0].line, f"{' and '.join(t.id for t in [s, *kin])} count as one source, because {one_origin(s, kin[0])}")


def reading(u):
    """A claim beside the passages that it rests on. The script finds the words, a reader has to judge the meaning."""
    out = [f"line {u.line}: {u.said}"]
    for s in u.sources[:3]:
        hit, top = u.found.get(s.id), s.best(stems(u.said))
        if hit:
            out.append(f'{s.place(hit[0])}, quote found: "{s.around(*hit[:2])}"' + (f' The quote leaves out: "{hit[2]}"' if hit[2] else ""))
        else:
            out.append(f'{s.place(top[0])}{"" if s.whole else ", " + s.how}: "{s.around(*top)}"' if top else
                       f"{s.id}: no sentence with the same words. Read it for this claim")
    u.hints += [f'in quotation marks, but not in the source: "{q.inner}"' for q in u.terms if not any(s.quote(q.inner) for s in u.sources)]
    return out + u.hints


def show(title, rows, everything, limit=20):
    """One part of the report. A long one is cut and says so."""
    if rows:
        say(title.format(len(rows)))
    for row in rows if everything else rows[:limit]:
        say("  " + "\n      ".join(row))
    if len(rows) > limit and not everything:
        say(f"  and {len(rows) - limit} more, shown with --all")


def lines(found):
    return "line " + ", ".join(map(str, sorted(found)[:25])) + (f" and {len(found) - 25} more" if len(found) > 25 else "")


def cmd_check(a):
    a.folder = place(a.folder)
    store, draft = load(a.folder), Draft(plain(incoming(a.draft, LIMIT)))
    bad, later, tables = {k: [] for k in (QUOTES, NUMBERS, OPEN, NOWHERE, WEAK)}, defaultdict(set), defaultdict(list)
    n, unsaved = Counter(), resolve(draft, store)
    fault = lambda title, line, *rows: bad[title].append((line, *rows))
    for u in draft.units:
        if u.marks or u.kind not in ("head", "header"):
            compare(u, store, fault, later, n)
    claims = [u for u in draft.units if u.marks]
    proven = [(stems(u.own), u.good) for u in claims]
    for u in draft.units:
        found = [] if u.marks or u.kind in ("head", "header") or not u.whole or NO_CLAIM.search(u.own) else unsupported(u, proven, draft.code)
        if found and u.kind == "row":
            tables[u.group].append(u.line)
        elif found:
            near = f": not in {' or '.join(s.id for s in u.sources)} either, which is named next to it" if u.sources else ""
            fault(OPEN, u.line, f"{clip(u.said, 170)}  ({', '.join(found[:8])}{near})")
    for rows in tables.values():
        fault(OPEN, rows[0], f"the table has {len(rows)} row(s) with numbers and no source, up to line {rows[-1]}")
    for _, units in itertools.groupby(draft.units, key=lambda u: u.group):
        weak(list(units), fault)
    for name in [x for x in unsaved if store and (x[0] == "[" or re.fullmatch(r"S\d+", x))]:
        for line in unsaved.pop(name):
            fault(NOWHERE, line, f"{name} {'has no address in the list of sources' if name[0] == '[' else 'is not a saved source'}")

    count = lambda kind: ", ".join(f"{n[kind, x]} {x}" for x in ("found", "not found", "not checked"))
    say(f"{'The draft' if a.draft == '-' else slash(a.draft)} against {len(store)} source(s) in {slash(a.folder)}")
    say(f"CHECKED: {len(claims)} claim(s) with a source. Quotes: {count('quote')}. Numbers and dates outside quotes: {count('number')}")
    show("NOT CHECKED, because these are not saved. Save them with add and check again",
         [[f"{x}  ({lines(found)})"] for x, found in sorted(unsaved.items(), key=lambda x: -len(x[1]))], a.all)
    silent = {u.line for u in claims if u.sources and not u.quotes and not u.facts}
    left = ", ".join(f"{k} ({v})" for k, v in draft.skipped.items())
    rows = [f"{x}: {lines(found)}" for x, found in later.items()] + draft.odd
    rows += [f"{len(silent)} line(s) with a claim that has neither a quote nor a number. Only reading helps there: {lines(silent)}"] if silent else []
    show("NOT CHECKED", [[x] for x in rows + ["whether the addresses answer, because this script never goes online" + (f". Left out: {left}" if left else "")]], a.all)
    for title, rows in bad.items():
        show(title + " ({})", [[f"line {row[0]}: {row[1]}", *row[2:]] for row in sorted(rows)], a.all)
    used, said = {s.address for u in claims for s in u.sources}, set().union(*(stems(u.own) for u in draft.units))
    spare = [s for s in store if s.address not in used and not any(copied(s, t) for t in store if t.address in used)]
    show("SAVED, BUT NOT USED ({}). If one of them says something else, the answer has to say so", [
        [f"{s.id} {s.date} {clip(s.publisher, 50)}: {clip(s.title, 80)}",
         *(f'{s.place(top[0])} "{s.around(*top, 200)}"' for top in [s.best(said, against=True)] if top)] for s in spare], a.all)
    show("READ THESE ({}). The words were compared. Whether a passage carries its claim is yours to judge: the same scope, certainty and time?",
         [row for _, row in sorted(((not u.hints, i), row) for i, u in enumerate(claims) if u.sources for row in [reading(u)])], a.all, 12)
    if not any(bad.values()):
        say("The script found no fault." if store and claims else "Nothing could be compared.")
    return 1 if any(bad.values()) else 3 if later or unsaved or draft.odd or not store or not claims else 0


def main():
    setup()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="what", required=True)
    s, t, c = (sub.add_parser(name) for name in ("add", "list", "check"))
    s.add_argument("file", help="the text of the source, or - for standard input")
    s.add_argument("--url", required=True, help="where it is, or how it was obtained")
    s.add_argument("--title", required=True)
    s.add_argument("--publisher", required=True)
    s.add_argument("--date", required=True, type=day, help="when it was published: YYYY-MM-DD, YYYY-MM, YYYY or unknown")
    s.add_argument("--how", required=True, choices=("full", "summary", "snippet"), help="what the file holds")
    s.add_argument("--origin", default="unknown", help="who said it first: a name, or a source such as S1")
    t.add_argument("--older-than", type=int, metavar="MONTHS", help="mark sources that are older")
    c.add_argument("draft", help="the Markdown draft, or - for standard input")
    c.add_argument("--all", action="store_true", help="show the long lists in full")
    for x in (s, t, c):
        x.add_argument("--folder", help="where the sources are kept. Without it: research in this folder if it holds some, else a folder in ~/.beast/research")
    a = p.parse_args()
    return {"add": cmd_add, "list": cmd_list, "check": cmd_check}[a.what](a)


if __name__ == "__main__":
    start(main)
