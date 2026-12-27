"""The kinds from office life: tasks on a calendar (gantt), things between two axes (quadrant), steps that get fewer (funnel, pyramid) and
circles that overlap (venn). Each is read, drawn, said in words, and compared with its text."""
import calendar
import datetime
import math
import re

import draw_check as check
from draw_paint import MARGIN, MORE, NAME, SMALL, WIDE, num, width, wrap
from draw_read import ARROW, COLON, Trouble, bare, plain, quotes_out

DAY = datetime.timedelta(days=1)
MONTHS = "January February March April May June July August September October November December".split()
DATE = r"(?:\d{4}-\d\d?(?:-\d\d?)?|\d\d?\.\d\d?\.\d{4}|(?:\d\d?\.?\s)?[A-Za-z]{3,9}\.?(?:\s\d\d?,?)?\s\d{4})"
LONG = r"(?P<count>\d{1,4})\s*(?P<unit>(?:(?:working|work|business)\s?)?days?|weeks?|months?)"
WHEN = re.compile(rf"(?:after\s+(?P<after>.+?)|(?:from\s+)?(?P<start>{DATE}))"
                  rf"(?:\s*(?:,|\+|\bfor\b)\s*{LONG}|\s*(?:\bto\b|\buntil\b|->|\u2192|\s[-\u2013]\s)\s*(?P<end>{DATE}))?", re.I)
MAIN = re.compile(r"\s*[\[{]\s*(?:main|focus|accent|highlight)\s*[\]}]", re.I)
FIELDS = ("top left", "top right", "bottom left", "bottom right")
AXES = {"x": "little work -> much work", "y": "small use -> great use"}


class Entry:
    """A task, a thing between the axes, a step, or a set or an overlap."""

    def __init__(self, name, more=(), main=False, line=0):
        self.name, self.more, self.main, self.line = name, list(more), main, line
        self.start = self.end = self.group = self.value = self.x = self.y = None
        self.unit, self.shown, self.key, self.of, self.unsure, self.comma = "", "", "", (), False, False


# ---------- reading ----------

def read_line(d, line, n):
    """One line of the text. What can only be understood with the others waits for `settle`."""
    hidden, back = quotes_out(re.sub(r"^(?:[-*]|\d+[.)])\s+", "", line))
    hidden, marks = MAIN.subn("", hidden)
    {"gantt": read_task, "quadrant": read_thing, "funnel": read_step, "venn": read_set}[d.kind](d, hidden, back, marks > 0, n)


def clear(text):
    return " ".join(plain(bare(text.strip())).split())


def add(d, hidden, back, main, n, more=()):
    """A new entry from `Name | details`, with the details that stood behind its value."""
    name, *rest = [clear(back(p)) for p in re.split(r"\s\|\s", f" {hidden} ")] + [clear(back(p)) for p in more]
    if not name:
        raise Trouble(f"line {n}: here stands no name")
    d.entries.append(Entry(name, filter(None, rest), main, n))
    return d.entries[-1]


def value_behind(hidden, back, reads, spots):
    """(what stands before a colon, what `reads` makes of the text behind it, the details behind that), or None."""
    for c in spots:
        value, *more = re.split(r"\s\|\s", hidden[c.end():])
        got = reads(back(value).strip())
        if got:
            return hidden[:c.start()], got, more
    return None


def read_task(d, hidden, back, main, n):
    m = re.match(r"months\s*:\s*(.+)$", hidden, re.I)
    if m:
        d.sides["months"] = re.split(r"[\s,]+", m[1].strip(" ,"))
        if len(d.sides["months"]) != 12:
            raise Trouble(f"line {n}: `months:` takes twelve words, from January to December")
        return
    found = value_behind(hidden, back, WHEN.fullmatch, COLON.finditer(hidden))
    if found:
        time = time_of(d, found[1], n)
        e = add(d, found[0], back, main, n, found[2])
        e.start, e.end, e.exact = time
        e.group = d.sides.get("group")
        return
    m = re.match(r"(?:group|section)\s+(.+?)\s*(?::\s+(.+)|:)?$", hidden, re.I)
    if m:
        name = clear(back(m[1]))
        d.groups += [[name, []]] if all(g[0] != name for g in d.groups) else []
        if m[2]:
            d.sides.setdefault("members", []).append((n, name, [clear(back(p)) for p in m[2].split(",")]))
        else:
            d.sides["group"] = name
        return
    if re.search(r"\b\d\d?/\d\d?/\d\d", hidden):
        raise Trouble(f"line {n}: a date with / can mean two days. Write it as 2026-03-04")
    raise Trouble(f"line {n}: a task is written as `Paint the hall: 2026-03-02 to 2026-03-06`, `Order chairs: 2026-03-04, 5 days` or `Opening: 2026-03-20`, "
                  "in whole days, and a group as a line of its own: `group Building`")


def day_in(text, last=False):
    """(the day that a text names, whether it named a day). A month alone counts from its first day, or up to its last one."""
    m = re.fullmatch(r"(?P<y>\d{4})-(?P<m>\d\d?)(?:-(?P<d>\d\d?))?", text) or re.fullmatch(r"(?P<d>\d\d?)\.(?P<m>\d\d?)\.(?P<y>\d{4})", text)
    if m:
        year, month, day = int(m["y"]), int(m["m"]), m["d"]
    else:
        m = re.fullmatch(r"(?:(\d\d?)\.?\s)?([A-Za-z]+)\.?(?:\s(\d\d?),?)?\s(\d{4})", text)
        year, month, day = int(m[4]), next((k for k, x in enumerate(MONTHS, 1) if x.lower().startswith(m[2].lower())), 0), m[1] or m[3]
    if not 1000 <= year <= 3000 or not 1 <= month <= 12:
        raise ValueError
    return datetime.date(year, month, int(day or (calendar.monthrange(year, month)[1] if last else 1))), bool(day)


def last_day(start, count, unit):
    """The last day of a task that begins on `start` and takes so long."""
    if unit.startswith("month"):
        k = start.year * 12 + start.month - 1 + count
        return datetime.date(k // 12, k % 12 + 1, min(start.day, calendar.monthrange(k // 12, k % 12 + 1)[1])) - DAY
    if unit.startswith(("day", "week")):
        return start + (count * (7 if unit[0] == "w" else 1) - 1) * DAY
    while True:
        count -= start.weekday() < 5
        if not count:
            return start
        start += DAY


def time_of(d, m, n):
    """(first day, last day or None for a single day that is a milestone, whether both were named as days and not as months)"""
    try:
        if m["after"]:
            before = next((e for e in reversed(d.entries) if check.bare(e.name) == check.bare(bare(m["after"]))), None)
            if not before:
                raise Trouble(f"line {n}: no task called {check.short(m['after'])} stands above this line")
            start, exact = (before.end or before.start) + DAY, True
        else:
            start, exact = day_in(m["start"])
        end, sharp = None, True
        if m["end"]:
            end, sharp = day_in(m["end"], True)
        elif m["count"] and int(m["count"]):
            unit = m["unit"].lower()
            while m["after"] and unit[0] in "wb" and "week" not in unit and start.weekday() > 4:
                start += DAY
            end, exact = last_day(start, int(m["count"]), unit), True
            if unit.startswith("day") and any((start + k * DAY).weekday() > 4 for k in range(min((end - start).days, 6) + 1)):
                d.sides.setdefault("weekends", []).append(n)
        elif not exact:
            end, sharp = day_in(m["start"], True)
    except (ValueError, OverflowError):
        raise Trouble(f"line {n}: a day of this line is not in the calendar: {m[0]!r}")
    if end and end < start:
        raise Trouble(f"line {n}: this task ends before it begins")
    return start, end, (exact, sharp)


def read_thing(d, hidden, back, main, n):
    m = re.match(r"([xy])(?:[ -]axis)?\s*:\s*(.+)$", hidden, re.I)
    if m:
        parts = ARROW.split(m[2])
        ends = [clear(back(p)) for p in parts[0::3]]
        if len(ends) != 2 or not all(ends) or check.bare(ends[0]) == check.bare(ends[1]) or (parts[1] or parts[2])[-1] not in ">\u2192\u21d2\u27f6":
            raise Trouble(f"line {n}: an axis is written as `{m[1].lower()}: {AXES[m[1].lower()]}`, from its low end to its high end")
        name, value = m[1].lower(), ends
    else:
        m = re.match(r"(top|bottom)\s+(left|right)\s*:\s+(.+)$", hidden, re.I)
        if not m:
            return d.sides.setdefault("waiting", []).append((hidden, back, main, n))
        name, value = f"{m[1]} {m[2]}".lower(), (clear(back(m[3])), main)
    if name in d.sides:
        raise Trouble(f"line {n}: `{name}:` stands here for the second time")
    d.sides[name] = value


def place_of(d, text):
    """((from 0 to 100, whether a word says it) for both axes) of `much work, great use` or `80, 20`, or None. A word finds its own axis."""
    def on(axis, word):
        m = re.fullmatch(r"(\d{1,3}(?:\.\d+)?)\s?%?", word)
        if m:
            return (float(m[1]), False) if float(m[1]) <= 100 else None
        return next(((spot, True) for end, spot in zip(d.sides[axis], (25, 75)) if check.bare(end) == check.bare(word)), None)
    for c in re.finditer(",", text):
        pair = clear(text[:c.start()]), clear(text[c.end():])
        for one, two in (pair, pair[::-1]):
            if on("x", one) and on("y", two):
                return on("x", one), on("y", two)
    return None


def amount(text, point=""):
    """(value, unit, whether it can be read in two ways, whether it is written with a decimal comma, the decimal sign that it shows) of a text such as `12,000`, `45 %` or
    `1.2 million`, or None. `point` is the decimal sign that another number of the same list shows."""
    m = re.fullmatch(r"([^\d\s]{0,4})\s?(\d[\d.,'\u2019\s]{0,30}?)\s?([^\d\s.,][^\d]{0,14})?", text)
    if not m:
        return None
    digits = re.sub(r"[\s'\u2019]", "", m[2]).strip(".,")
    signs = re.findall(r"[.,]", digits)
    cut = digits.rfind(signs[-1]) if signs else -1
    loose = len(signs) == 1 and len(digits) - cut == 4 and cut < 4 and digits[0] != "0" and not (signs == ["."] and re.fullmatch("thousand|million|billion|trillion", m[3] or ""))      # an English word, so the dot is the decimal sign
    if len(signs) > 1 and len(set(signs)) == 1 or loose and signs[0] != point:
        cut = -1                                 # 12,000 and 1.200.000: these signs only make the number easier to read
    whole, part = (digits[:cut], digits[cut + 1:]) if cut >= 0 else (digits, "")
    comma = cut >= 0 and digits[cut] == "," or cut < 0 and "." in signs
    return float(re.sub(r"[.,]", "", whole) + "." + (part or "0")), check.bare(m[1] + (m[3] or "")), loose and signs == ["."], comma, digits[cut] if cut >= 0 else ".,"[signs[0] == "."] if len(signs) > 1 else ""


def read_step(d, hidden, back, main, n):
    spots = list(COLON.finditer(hidden))
    found = value_behind(hidden, back, amount, spots[::-1])
    if found:
        e = add(d, found[0], back, main, n, found[2])
        e.value, e.unit, e.unsure, e.comma, e.point = found[1]
        e.shown = " ".join(back(re.split(r"\s\|\s", hidden[len(found[0]) + 1:])[0]).split())
    elif spots:
        add(d, hidden[:spots[0].start()], back, main, n, re.split(r"\s\|\s", hidden[spots[0].end():]))
    else:
        add(d, hidden, back, main, n)


def read_set(d, hidden, back, main, n):
    m = re.match(r"([\w.-]{1,40})\s+=\s+(\S.*)$", hidden)
    c = COLON.search(hidden)
    names = re.split(r"\s\+\s", hidden[:c.start()] if c else hidden)
    if m:
        add(d, m[2], back, main, n).key = m[1]
    elif len(names) > 1:
        words = re.split(r"\s\|\s", hidden[c.end():]) if c else [""]
        e = Entry("", [], main, n)
        e.of = [clear(back(x)) for x in names]
        if words[0].strip():
            e = add(d, words[0], back, main, n, words[1:])
            e.of = [clear(back(x)) for x in names]
        d.sides.setdefault("overlaps", []).append(e)
    else:
        add(d, names[0], back, main, n, re.split(r"\s\|\s", hidden[c.end():]) if c else ())


def settle(d):
    """What needs all lines: groups, axes, units and the sets of an overlap."""
    if d.skipped:
        return
    {"gantt": settle_tasks, "quadrant": settle_things, "funnel": settle_steps, "venn": settle_sets}[d.kind](d)
    if not d.entries:
        raise Trouble("nothing to draw was found in this text")


def settle_tasks(d):
    for n, group, names in d.sides.get("members", []):
        for name in names:
            mine = [e for e in d.entries if check.bare(e.name) == check.bare(name)]
            if not mine:
                raise Trouble(f"line {n}: the group {check.short(group)} names {check.short(name)}, and no task is called so")
            for e in mine:
                e.group = group
    order = {None: -1, **{g[0]: k for k, g in enumerate(d.groups)}}
    d.entries.sort(key=lambda e: order[e.group])
    d.groups = [g for g in d.groups if any(e.group == g[0] for e in d.entries)]
    if "weekends" in d.sides:
        d.notes.append(f"line {', '.join(map(str, d.sides['weekends']))}: the days were counted with Saturdays and Sundays. To leave them out, write `5 working days`")
    if "months" not in d.sides and re.search(r"[^\W\d_a-zA-Z]", " ".join([d.title] + [e.name for e in d.entries])):
        d.notes.append("the months stand in English. For another language add a line with twelve words: `months: Jan Feb Mar ...`")


def settle_things(d):
    for axis in "xy":
        if axis not in d.sides:
            raise Trouble(f"this quadrant has no {axis} axis. It is written as `{axis}: {AXES[axis]}`, from its low end to its high end")
    for hidden, back, main, n in d.sides.get("waiting", []):
        found = value_behind(hidden, back, lambda text: place_of(d, text), COLON.finditer(hidden))
        if not found:
            raise Trouble(f"line {n}: the place is written as `Name: {d.sides['x'][1]}, {d.sides['y'][1]}`, with the words at the ends of the axes "
                          "or with numbers from 0 to 100")
        e = add(d, found[0], back, main, n, found[2])
        e.x, e.y = found[1]


SCALE = re.compile(r"(?i)\b(?:thousand|k|tsd|[mb]illions?|trillions?|mi?o|mrd|bn|mn|m|millionen|milliarden|millones|milliards?|milh\u00f5es|milioni|miliardi|lakh|crore)\b")      # Words that make decimal places likely


def settle_steps(d):
    said = [e for e in d.entries if e.value is not None]
    if said and (d.sides.get("pyramid") or len(said) < len(d.entries)):
        why = ", because some steps have none" if len(said) < len(d.entries) else ". For true widths and the part that is left use `type: funnel`"
        d.notes.append("the widths are even and say nothing about the numbers" + why)
        return
    point = next((e.point for e in said if e.point), "")      # 0.5 shows that 1.125 is a little more than one
    for e in said:
        e.value, _, e.unsure, e.comma, _ = amount(e.shown, point)
        if e.unit != said[0].unit:
            raise Trouble(f"line {e.line}: {e.shown!r} and {said[0].shown!r} have different units, so no part can be calculated. Write all numbers in the same one")
    if said and not said[0].value:
        raise Trouble(f"line {said[0].line}: the first number is 0, so no part of it can be calculated")
    grows = lambda values: next((k for k, (a, b) in enumerate(zip(values, values[1:]), 1) if b > a), 0)
    comma = lambda e: re.search(r"(?<![\d.,])\d{1,3},\d{3}(?![\d.,])", e.shown) and e.value >= 1000
    if grows([e.value for e in said]) and not point:
        decimal = [e for e in said if e.unsure or comma(e) and SCALE.search(e.shown)]
        if decimal and not grows([e.value / 1000 if e in decimal else e.value for e in said]):      # 2 Mio. and then 1.125 Mio.: only as a decimal number does no step grow
            for e in decimal:
                e.value, e.comma = e.value / 1000, "," in e.shown
                d.doubt(e.line, f"{e.shown} is {e.value:g}")
            return
    other = [e.value / 1000 if e.unsure else e.value for e in said]
    up = said[grows([e.value for e in said])] if grows([e.value for e in said]) else None
    if up:
        d.notes.append(f"{up.name!r} has more than the step before it")
    both = other == sorted(other, reverse=True) and any(e.unsure and e.value % 1000 for e in said) and any(e.value and not e.unsure for e in said)
    if up or both and not point:                 # 1.125 before 1 gets fewer in both ways of reading, but 12.000 is hardly ever twelve
        for e in said:
            if e.unsure or up and comma(e):
                d.doubt(e.line, f"{e.shown} is {e.value:g}")


def settle_sets(d):
    sets, overlaps = [e for e in d.entries if not e.of], d.sides.get("overlaps", [])
    find = lambda name: next((e for e in sets if check.bare(name) in (check.bare(e.key), check.bare(e.name))), None)
    for o in overlaps:
        for name in o.of:
            if not find(name):
                sets.append(Entry(name, line=o.line))
    if not 2 <= len(sets) <= 3:
        raise Trouble(f"a Venn diagram has two or three sets, and this text has {len(sets)}: " + ", ".join(check.short(e.name) for e in sets[:6]))
    seen = {}
    for o in overlaps:
        o.of = tuple(sorted({sets.index(find(name)) for name in o.of}))
        if len(o.of) < 2 or o.name and o.of in seen:
            raise Trouble(f"line {o.line}: " + ("this overlap has words already, in line " + str(seen[o.of]) if o.of in seen else "an overlap needs two different sets"))
        seen[o.of] = o.line
    for k, e in enumerate(sets):
        e.of = (k,)
    d.entries = sets + [o for o in overlaps if o.name]


# ---------- Mermaid ----------

def mermaid(d, rows):
    """The `gantt` and `quadrantChart` of Mermaid."""
    d.kind, left = "gantt" if rows[0][1].split()[0] == "gantt" else "quadrant", []
    for n, line in ((n, x.strip()) for n, x in rows[1:]):
        axis, field = re.match(r"([xy])-axis\s+(.+?)\s*-->\s*(.+)$", line), re.match(r"quadrant-([1-4])\s+(.+)$", line)
        point = re.match(r"(.+?)(?::::\w+)?\s*:\s*\[\s*([01]?\.?\d*)\s*,\s*([01]?\.?\d*)\s*\]", line)
        task = re.match(r"([^:]+?)\s*:\s*(.+)$", line)
        if line.startswith("title "):
            d.title = line[6:].strip()
        elif d.kind == "quadrant" and (axis or field or point):
            where = field and ("top right", "top left", "bottom left", "bottom right")[int(field[1]) - 1]
            read_line(d, f"{axis[1]}: {axis[2]} -> {axis[3]}" if axis else f"{where}: {field[2]}" if field else
                      f"{point[1]}: {100 * float(point[2]):g}, {100 * float(point[3]):g}", n)
        elif d.kind == "gantt" and line.startswith("section "):
            read_line(d, 'group "' + line[8:].replace('"', "'") + '"', n)      # in quotes, because it may hold a colon
        elif re.match(r"(axisFormat|todayMarker|classDef)\s|click\s+\S+\s+(href|call|\")", line):      # before the tasks, because these may hold one too
            left.append(line.split()[0])
        elif d.kind == "gantt" and task:
            mermaid_task(d, task[1], [x.strip() for x in task[2].split(",")], n, left)
        elif re.match(r"dateFormat\s+YYYY-MM-DD$|inclusiveEndDates$|excludes\s+weekends$", line):
            d.sides[line.split()[0]] = True
        elif re.match(r"(axisFormat|tickInterval|todayMarker|topAxis|weekday|classDef|click|accTitle|accDescr)\b", line):
            left.append(line.split()[0])
        else:
            d.skipped.append((n, line))
    if left:
        d.notes.append("not drawn: " + ", ".join(dict.fromkeys(left)))


def mermaid_task(d, name, parts, n, left):
    """`Name :crit, id, 2026-03-02, 5d`. An end is the first day after the task, and without a start it follows the one before."""
    tags = [parts.pop(0) for _ in list(parts) if parts and parts[0] in ("done", "active", "crit", "milestone")]
    left += [x for x in tags if x in ("done", "active")]
    key, ids = parts.pop(0) if len(parts) > 2 else "", d.sides.setdefault("ids", {})
    after = [ids[k] for k in parts[0].split()[1:] if k in ids] if len(parts) > 1 and parts[0].startswith("after ") else d.entries[-1:] if len(parts) == 1 else []
    long = re.fullmatch(r"(\d+)([dwM])", parts[-1]) if parts else None
    try:
        start = max((e.end or e.start - DAY) + DAY for e in after) if after else day_in(parts[0])[0]
        unit = long and {"d": "working days" if d.sides.get("excludes") else "days", "w": "weeks", "M": "months"}[long[2]]
        end = (last_day(start, int(long[1]), unit) if int(long[1]) else None) if long else day_in(parts[-1])[0] - DAY * (not d.sides.get("inclusiveEndDates"))
    except (ValueError, IndexError, TypeError):
        return d.skipped.append((n, f"{name}: {', '.join(tags + [key] * bool(key) + parts)}"))
    e = ids[key] = add(d, name, str, "crit" in tags, n)
    e.start, e.end, e.exact, e.group = start, None if "milestone" in tags else end, (True, True), d.sides.get("group")


# ---------- drawing ----------

def block(e, limit, bold=False, most=0):
    """The lines of a name, the smaller lines of its details, and the width and height that they take."""
    first, more = wrap(e.name, limit, NAME, bold, most), [t for m in e.more for t in wrap(m, limit, MORE, False, most)]
    return first, more, max([width(t, NAME, bold) for t in first] + [width(t, MORE) for t in more]), 18 * len(first) + (16 * len(more) + 2 if more else 0)


def write(s, lines, x, top, anchor="start", bold=False, roles=("ink", "soft")):
    first, more, _, _ = lines
    s.text(first, x, top + 13.8, roles[0], NAME, bold, anchor, 18)
    if more:
        s.text(more, x, top + 18 * len(first) + 14, roles[1], MORE, False, anchor, 16)


def when(e, names, years):
    """The time of a task, as short as it can be said: 2-6 Mar, 28 Feb - 6 Mar, Mar - May."""
    def say(t, exact, month=True, year=years):
        return " ".join([str(t.day)] * exact + [names[t.month - 1]] * month + [str(t.year)] * year)
    (a, b), (exact, sharp) = (e.start, e.end), e.exact
    if not b or a == b:
        return say(a, True)
    same = (a.year, a.month) == (b.year, b.month)
    if same and not (exact or sharp):
        return say(b, False)
    if same and exact and sharp:
        return f"{a.day}\u2013{say(b, True)}"
    return f"{say(a, exact, True, years and a.year != b.year)} \u2013 {say(b, sharp)}"


def times(d):
    """The time of every task in words. The year is told if they reach over about a year."""
    names, first, last = d.sides.get("months") or [m[:3] for m in MONTHS], min(e.start for e in d.entries), max(e.end or e.start for e in d.entries)
    return names, first, last, {id(e): when(e, names, (last - first).days > 330) for e in d.entries}


def scale(first, last, wide, names):
    """The calendar in the finest steps that have room: [(day, its word)], of which the last is the end, [(day, the month or year that
    begins)], and the days at which a line runs through all rows."""
    later = lambda day, months: datetime.date(day.year + (day.month - 1 + months) // 12, (day.month - 1 + months) % 12 + 1, 1)
    for unit, size in (("d", 1), ("d", 7), *(("m", k) for k in (1, 3, 12, 60, 120, 300, 600, 1200, 6000))):
        below = lambda t: str(t.day) if unit == "d" else names[t.month - 1] if size == 1 else f"Q{t.month // 3 + 1}" if size == 3 else str(t.year)
        start = first - (first.weekday() if size == 7 else 0) * DAY if unit == "d" else later(first.replace(day=1), -((first.year * 12 + first.month - 1) % size))
        step = (lambda t: t + size * DAY) if unit == "d" else (lambda t: later(t, size))
        days = [start]
        while days[-1] <= last and len(days) < 99:
            days.append(step(days[-1]))
        while size == 1 and unit == "d" and len(days) < 6:      # a day alone gets some days around it
            days = [days[0] - DAY] * (len(days) % 2) + days + [step(days[-1])] * (1 - len(days) % 2)
        if days[-1] > last and max(width(below(t), SMALL) for t in days) + 10 <= wide / (len(days) - 1):
            break
    else:
        raise ValueError("the first and the last day lie too far apart for one calendar")
    over, day = [], days[0]
    while size < 12 and day < days[-1]:          # above the days stand the months, above the months the years
        over.append((day, f"{names[day.month - 1]} {day.year}" if unit == "d" else str(day.year)))
        day = later(day, 1 if unit == "d" else 13 - day.month)
    lines = [t for t in days if not t.weekday()] if unit == "d" and size == 1 else [t for t, _ in over] or days
    return [(t, below(t)) for t in days], over, [t for t in lines if days[0] < t < days[-1]]


def paint(d, s, room):
    return {"gantt": paint_gantt, "quadrant": paint_quadrant, "funnel": paint_funnel, "venn": paint_venn}[d.kind](d, s, room)


def paint_gantt(d, s, room):
    (names, first, last, words), rows = times(d), []
    for e in d.entries:
        if e.group and (not rows or e.group != rows[-1].group):
            head = Entry(e.group)
            head.group = e.group
            rows.append(head)
        rows.append(e)
    marks, over, lines = scale(first, last, 620 * room, names)
    begin, days = marks[0][0], (marks[-1][0] - marks[0][0]).days
    wide = min(620 * room, 64 * days)
    at = lambda day, more=0.0: left + ((day - begin).days + more) * wide / days
    inset = 14 if d.groups else 0
    blocks = [block(e, 230, not e.start, 300) for e in rows]
    column = max(b[2] + (inset if e.start else 0) for b, e in zip(blocks, rows)) + 22
    left = column + max(width(t, SMALL) for t in words.values()) + 24
    tops, y = [], 46 if over else 28
    s.add(f'<g transform="translate({MARGIN} 0)">')
    for b, e in zip(blocks, rows):
        tops.append(y)
        y += b[3] + 16
    for k, (t, low) in enumerate(marks):
        s.path(f"M{num(at(t))} {num(tops[0] - 26)}V{num(tops[0] - 4)}", "rule", ' stroke-width="1"')
        if k < len(marks) - 1:
            s.text([low], at(t) + 6, tops[0] - 12, "soft", SMALL, anchor="start")
    ends, year = [at(t) for t, _ in over[1:]] + [left + wide], ""
    for (t, word), until in zip(over, ends):
        fits = [w for w in (word, word.split()[0]) if width(w, SMALL, True) + 12 <= until - at(t)]
        if word[-4:] == year:                    # the year stands once
            fits = fits[-1:]
        if fits:
            s.text(fits[:1], at(t) + 6, 12, "ink", SMALL, True, "start")
            year = word[-4:] if fits[0] == word else year
    s.path(f"M0 {num(tops[0] - 4)}H{num(left + wide)}", "lid", ' stroke-width="1.5"')
    for t in lines:
        s.path(f"M{num(at(t))} {num(tops[0] - 4)}V{num(y)}", "rule", ' stroke-width="1"')
    for b, e, top in zip(blocks, rows, tops):
        if top > tops[0]:
            s.path(f"M0 {num(top)}H{num(left + wide)}", "rule", ' stroke-width="1"')
        write(s, b, inset if e.start else 0, top + 8, bold=not e.start)
        if not e.start:
            continue
        middle = top + 8 + b[3] / 2
        s.text([words[id(e)]], column, top + 21.8, "soft", SMALL, anchor="start")
        if e.end:
            x = at(e.start)
            s.rect(x, middle - 8, max(at(e.end, 1) - x, 4), 16, "main" if e.main else "choice", 4, ' stroke-width="1.25"')
        else:
            x = at(e.start, .5)
            s.add(f'<polygon points="{num(x)},{num(middle - 8)} {num(x + 8)},{num(middle)} {num(x)},{num(middle + 8)} {num(x - 8)},{num(middle)}" {s.look("accent")}/>')
    s.add("</g>")
    s.right = left + wide + 2 * MARGIN
    return s.right, y + MARGIN - 8, None


def hits(a, b, gap):
    return a[0] < b[2] + gap and b[0] < a[2] + gap and a[1] < b[3] + gap and b[1] < a[3] + gap


def away(area, p):
    """How far a point lies from an area."""
    return math.hypot(max(area[0] - p[0], p[0] - area[2], 0), max(area[1] - p[1], p[1] - area[3], 0))


def round_about(near, w, h):
    """The places for a label of this size around some points, the usual ones first: (left end, top, where it is anchored)."""
    (x0, x1), (y0, y1) = [(min(p[k] for p in near), max(p[k] for p in near)) for k in (0, 1)]
    tops = (y0 + y1 - h) / 2, y1 + 5 - h, y0 - 5, y0 + 5, y1 - 5 - h, y1 + 11, y0 - 11 - h
    lefts = ((x0 + x1 - w) / 2, "middle"), (x0 - 5, "start"), (x1 + 5 - w, "end"), (x0 + 5, "start"), (x1 - 5 - w, "end")
    beside = [(x, y, anchor) for y in tops for x, anchor in ((x1 + 11, "start"), (x0 - 11 - w, "end"))]
    above = [(x, y, anchor) for x, anchor in lefts for y in (y0 - 11 - h, y1 + 11)]
    return beside[:2] + above[:2] + beside[2:] + above[2:]


def arrange(d, wide, high, key=None):
    """Places for the names of the fields, the dots and their labels in a field of this size, or None if they do not have room. With a `key` the dots
    have only numbers, and the names stand beside the field."""
    cross = [(wide / 2, 0, wide / 2, high), (0, high / 2, wide, high / 2)]
    free = lambda r, taken, gap=5: r[0] >= gap and r[1] >= gap and r[2] <= wide - gap and r[3] <= high - gap and not any(hits(r, b, gap) for b in taken + cross)
    places, lists, fields, below = {}, {name: [] for name in FIELDS}, [], {}
    for e in d.entries:
        if e.x[1] and e.y[1]:                    # words name only the field
            lists[("top " if e.y[0] > 50 else "bottom ") + ("right" if e.x[0] > 50 else "left")].append(e)
        else:                                    # things at the same place share a dot
            places.setdefault((e.x[0] * wide / 100, high - e.y[0] * high / 100), []).append(e)
    dots = [(x - 5, y - 5, x + 5, y + 5) for x, y in places]
    for name in FIELDS:
        text, main = d.sides.get(name, ("", False))
        x, y = wide / 2 * ("right" in name), high / 2 * ("bottom" in name)
        below[name] = y + 11
        if not text:
            continue
        rows = wrap(text, wide / 2 - 28, SMALL, True)
        w, h = max(width(t, SMALL, True) for t in rows), 15 * len(rows)
        spots = [(a, b, anchor) for b in (y + 11, y + high / 2 - 11 - h) for a, anchor in ((x + 14, "start"), (x + wide / 2 - 14 - w, "end"))]
        spot = next((s for s in spots if free((s[0], s[1], s[0] + w, s[1] + h), dots, 6)), None)
        if not spot:
            return None
        below[name] = spot[1] + h + 10 if spot[1] < y + high / 4 else y + 11
        fields.append((name, rows, *spot, w, h, main))
    taken = dots + [(a, b, a + w, b + h) for _, _, a, b, _, w, h, _ in fields]

    def label(near, taken):
        """A free place for the names beside a dot or some that touch, each closer to them than to any other: [(the name, its lines, its anchor, its area)]"""
        others, own = [o for o in places if o not in near], lambda r: min(away(r, o) for o in near)
        mine = [e for o in sorted(near) for e in places[o]]
        mine = [Entry(", ".join(str(key[id(e)]) for e in mine))] if key else mine
        for limit in (170, 110, 240):
            blocks = [block(e, limit, e.main, 300) for e in mine]
            w, h = max(b[2] for b in blocks), sum(b[3] + 7 for b in blocks) - 7
            for a, b, anchor in round_about(near, w, h):
                if not free((a, b, a + w, b + h), taken):
                    continue
                out = []
                for e, lines in zip(mine, blocks):
                    left = a + (w - lines[2]) * {"start": 0, "middle": .5, "end": 1}[anchor]
                    out.append((e, lines, anchor, (left, b, left + lines[2], b + lines[3])))
                    b += lines[3] + 7
                if all(away(r, o) > own(r) + 4 for *_, r in out for o in others):
                    return out
        return None
    order = []
    for place in places:                         # numbers of dots that touch stand together, in the order of the dots from left to right
        near = [g for g in order if key and any(math.dist(place, o) < 18 for o in g)]
        order = [g for g in order if g not in near] + [[place] + [o for g in near for o in g]]
    for _ in range(3 * len(order) + 1):          # who finds no place goes first the next time
        labels, full, homes = [], list(taken), []
        for place in order:
            got = label(place, full)
            if not got:
                order.remove(place)
                order.insert(0, place)
                break
            for e, lines, anchor, r in got:
                full.append(r)
                homes.append((r, min(away(r, o) for o in place)))
                labels.append((e.main, lines, r[0] + lines[2] * {"start": 0, "middle": .5, "end": 1}[anchor], r[1], anchor))
        else:
            break
    else:
        return None
    full, spots = dots + full[len(taken):], list(places)
    for name in FIELDS:                          # where only words say the place, the things stand in lists
        x, y, far = wide / 2 * ("right" in name) + 14, below[name], 0
        for e in lists[name]:
            b = block(Entry(str(key[id(e)])) if key else e, min(wide / 2 - 50, 220), e.main, wide / 2 - 40)
            while (not free((x, y, x + 20 + b[2], y + b[3]), []) or any(hits((x, y, x + 20 + b[2], y + b[3]), o, 16) for o in full)
                   or any(away(r, (x + 5, y + 9)) < own + 4 for r, own in homes)):
                y += 4
                if y + b[3] > high / 2 * (1 + ("bottom" in name)) - 5:
                    x, y, far = x + far + 34, below[name], 0
                    if x > wide / 2 * (1 + ("right" in name)) - 40:
                        return None
            spots.append((x + 5, y + 9))
            labels.append((e.main, b, x + 20, y, "start"))
            y, far = y + b[3] + 11, max(far, 20 + b[2])
    return fields, spots, labels


def paint_quadrant(d, s, room):
    exact = [e for e in d.entries if not (e.x[1] and e.y[1])]      # numbers need more room than a list in each field
    sizes = ((600, 400),) * bool(exact) + ((600, 220), (600, 270), (600, 330)) * (not exact) + ((690, 460), (790, 530), (910, 610), (1040, 700))
    numbers, tall = {id(e): k for k, e in enumerate(d.entries, 1)}, sum(block(e, 230, e.main, 300)[3] + 9 for e in d.entries)
    for key, (wide, high) in [(None, size) for size in sizes] + [(numbers, size) for size in sizes if size[1] >= min(.7 * tall, 600)]:
        wide, high = round(wide * room), round(high * room)
        plan = arrange(d, wide, high, key)
        if plan:
            break
    else:
        raise ValueError("the labels of these things do not have room beside each other. Shorten the names, or split them into two pictures")
    fields, dots, labels = plan
    (little, much), (small, great) = d.sides["x"], d.sides["y"]
    up, down = wrap(great, 120, SMALL, True, 240), wrap(small, 120, SMALL, True, 240)
    left = max(width(t, SMALL, True) for t in up + down) + 14
    s.add(f'<g transform="translate({num(MARGIN + left)} 0)">')
    s.rect(0, 0, wide, high, "frame", 12)
    for name, *_, main in fields:
        if main:
            s.rect(wide / 2 * ("right" in name) + 5, high / 2 * ("bottom" in name) + 5, wide / 2 - 10, high / 2 - 10, "tint", 8)
    s.path(f"M{num(wide / 2)} 0V{num(high)}", "lid", ' stroke-width="1.25"')
    s.path(f"M0 {num(high / 2)}H{num(wide)}", "lid", ' stroke-width="1.25"')
    for _, rows, x, y, anchor, w, _, main in fields:
        s.text(rows, x + w * (anchor == "end"), y + 11.5, "accent" if main else "soft", SMALL, True, anchor, 15)
    for x, y in dots:
        s.add(f'<circle cx="{num(x)}" cy="{num(y)}" r="5" {s.look("accent")}/>')
    for main, lines, x, top, anchor in labels:
        write(s, lines, x, top, anchor, main)
    for rows, y in ((up, 11.5), (down, high - 15 * len(down) + 11.5)):
        s.text(rows, -14, y, "soft", SMALL, True, "end", 15)
    low, far = wrap(little, wide * .46, SMALL, True), wrap(much, wide * .46, SMALL, True)
    s.text(low, 0, high + 22, "soft", SMALL, True, "start", 15)
    s.text(far, wide, high + 22, "soft", SMALL, True, "end", 15)
    y, most = 0, 0
    for e in d.entries if key else ():
        b = block(e, 230, e.main, 300)
        s.text([str(key[id(e)])], wide + 46, y + 13.8, "accent", NAME, True, "end")
        write(s, b, wide + 56, y, "start", e.main)
        y, most = y + b[3] + 9, max(most, 56 + b[2])
    s.add("</g>")
    s.right = left + wide + most + 2 * MARGIN
    return s.right, max(high + 12 + 15 * max(len(low), len(far)), y) + MARGIN - 4, None


def parts_left(d):
    """[(part of the first step, part of the step before)] as they are written beside each step, or None where the widths say nothing."""
    numbers = [e.value for e in d.entries]
    if d.sides.get("pyramid") or None in numbers:
        return None
    first, steps = [100 * n / numbers[0] for n in numbers], [100 * b / a if a else None for a, b in zip(numbers, numbers[1:])]
    comma = any(e.comma for e in d.entries)

    def say(p, column):
        plain = p in (0, 100) or all(x is None or x == round(x) for x in column)
        text = "" if p is None else "<0.1" if 0 < p < .05 else ">99.9" if 99.95 <= p < 100 else f"{p:.{0 if plain else 1}f}"
        return text and text.replace(".", "," if comma else ".") + "%"
    parts = d.entries[0].unit == "%" and numbers[0] == 100      # then the numbers say it themselves
    return [("" if parts else say(a, first), say(b, steps)) for a, b in zip(first, [None] + steps)]


def band(s, x, top, a, low, b, role, more=""):
    """A shape with even top and bottom around the height line x, so and so wide to each side at the top and at the bottom."""
    spots = (x - a, top), (x + a, top), (x + b, low), (x - b, low)
    s.add(f'<polygon points="{" ".join(num(u) + "," + num(v) for u, v in spots)}" {s.look(role)}{more}/>')


def paint_funnel(d, s, room):
    parts = parts_left(d)
    if not parts:
        return paint_bands(d, s, room)
    blocks, most = [block(e, 220, False, 300) for e in d.entries], max(e.value for e in d.entries)
    shape, left = round(340 * room), max(b[2] for b in blocks) + 28
    step, tall, middle = max([58] + [b[3] + 18 for b in blocks]), 34, left + shape / 2
    half = [max(shape * e.value / most, 3) / 2 for e in d.entries]
    first = left + shape + 24 + max(width(e.shown, NAME, True) for e in d.entries)
    second = first + max(width(a, NAME, True) + 24 if a else 0 for a, _ in parts)
    s.add(f'<g transform="translate({MARGIN} 0)">')
    for k, (a, b) in enumerate(zip(half, half[1:])):
        y = (k + .5) * step + tall / 2
        band(s, middle, y, a, y + step - tall, b, "tint")
    for k, (e, b, (part, on)) in enumerate(zip(d.entries, blocks, parts)):
        y = (k + .5) * step
        for x0, x1 in ((b[2] + 12, middle - half[k] - 8), (middle + half[k] + 8, first - width(e.shown, NAME, True) - 12)):
            if x1 - x0 > 8:
                s.path(f"M{num(x0)} {num(y)}H{num(x1)}", "rule", ' stroke-width="1"')
        write(s, b, 0, y - b[3] / 2)
        s.rect(middle - half[k], y - tall / 2, 2 * half[k], tall, "main" if e.main else "choice", min(4, half[k]), ' stroke-width="1.25"')
        s.text([e.shown], first, y + 4.8, "ink", NAME, True, "end")
        if part:
            s.text([part], second, y + 4.8, "accent", NAME, True, "end")
        if on:
            s.text(["\u2193 " + on], second + 16, y - step / 2 + 4.4, "soft", SMALL, anchor="start")
    s.add("</g>")
    s.right = second + max([0] + [16 + width("\u2193 " + on, SMALL) for _, on in parts if on]) + 2 * MARGIN
    return s.right, len(parts) * step + MARGIN - 8, None


def banded(d):
    """The steps of even bands, where a number is only the first of the smaller lines."""
    return [Entry(e.name, ([e.shown] if e.shown else []) + e.more, e.main, e.line) for e in d.entries]


def paint_bands(d, s, room):
    """Steps without numbers: even bands with the names in them."""
    n, turned, entries = len(d.entries), d.sides.get("pyramid"), banded(d)
    for narrow in (150, 180, 215, 255, 300, 360):
        slope = min(64, (900 - narrow) / n)
        widths = [narrow + slope * k for k in range(n + 1)]
        widths = widths if turned else widths[::-1]
        limits = [min(widths[k], widths[k + 1]) - 34 for k in range(n)]
        blocks = [block(e, limit, True) for e, limit in zip(entries, limits)]
        if all(len(b[0]) <= 2 and len(b[1]) <= 2 and (" ".join(b[0]) == e.name or WIDE.search(e.name)) for e, b in zip(entries, blocks)):      # no word was cut
            break
    tall, wide = max(46, max(b[3] for b in blocks) + 24), max(widths)
    s.add(f'<g transform="translate({num(MARGIN + wide / 2)} 0)">')
    for k, (e, b) in enumerate(zip(entries, blocks)):
        y, (a, c) = k * (tall + 5), (widths[k] / 2, widths[k + 1] / 2)
        c = a + (c - a) * tall / (tall + 5)      # one straight edge runs through all bands
        band(s, 0, y, a, y + tall, c, "main" if e.main else "choice", ' stroke-width="1.25" stroke-linejoin="round"')
        write(s, b, 0, y + tall / 2 - b[3] / 2, "middle", True, ("on", "on") if e.main else ("ink", "soft"))
    s.add("</g>")
    s.right = wide + 2 * MARGIN
    return s.right, n * (tall + 5) - 5 + MARGIN, None


def region(circles, inside):
    """The outline of what lies in the circles `inside` and in no other, as a path."""
    arcs = []
    for k, (x, y, r) in enumerate(circles):
        cuts = []
        for u, v, _ in circles[:k] + circles[k + 1:]:
            far, turn = math.dist((x, y), (u, v)), math.atan2(v - y, u - x)
            cuts += [turn + math.acos(far / 2 / r), turn - math.acos(far / 2 / r)]      # all circles have the same size
        cuts = sorted(c % math.tau for c in cuts)
        spot = lambda t: (x + r * math.cos(t), y + r * math.sin(t))
        for a, b in zip(cuts, cuts[1:] + [cuts[0] + math.tau]):
            m = spot((a + b) / 2)
            if all((math.dist(m, c[:2]) < c[2]) == (j in inside) for j, c in enumerate(circles) if j != k):
                ends = (spot(a), spot(b)) if k in inside else (spot(b), spot(a))
                arcs.append((*ends, f"A{num(r)} {num(r)} 0 {int(b - a > math.pi)} {int(k in inside)} {num(ends[1][0])} {num(ends[1][1])}"))
    path, at = f"M{num(arcs[0][0][0])} {num(arcs[0][0][1])}", arcs[0][0]
    while arcs:
        arc = min(arcs, key=lambda arc: math.dist(arc[0], at))
        arcs.remove(arc)
        path, at = path + arc[2], arc[1]
    return path + "z"


def paint_venn(d, s, room):
    sets = [e for e in d.entries if len(e.of) == 1]
    ways = [(-1, 0), (1, 0)] if len(sets) == 2 else [(-math.sqrt(3) / 2, -.5), (math.sqrt(3) / 2, -.5), (0, 1)]
    for r, near, most in [(r, near, most) for most in (400, 0) for r in range(round(110 * room), 341, 10) for near in (1.1, 1.2, 1.0)]:
        reach = r * near / (2 if len(sets) == 2 else math.sqrt(3))      # the middles lie so many radii apart
        circles = [(x * reach, y * reach, r) for x, y in ways]
        spots = []
        for e in d.entries:
            spots.append(spot_in(circles, e, reach, most))
            if not spots[-1]:
                break
        if spots[-1]:
            break
    else:
        raise ValueError(f"line {e.line}: the words {check.short(e.name)} are too long for their place in the picture. Shorten them")
    x0, y0, x1, y1 = [side(v + way * r for *c, r in circles for v in [c[k]]) for side, way, k in ((min, -1, 0), (min, -1, 1), (max, 1, 0), (max, 1, 1))]
    s.add(f'<g transform="translate({num(MARGIN - x0)} {num(1 - y0)})">')
    for x, y, r in circles:
        s.add(f'<circle cx="{num(x)}" cy="{num(y)}" r="{num(r)}" {s.look("zone")} fill-opacity=".14" stroke-width="1.5"/>')
    for e in d.entries:
        if e.main:
            s.path(region(circles, e.of), "accent", "")
    for e, (x, y, b) in zip(d.entries, spots):
        write(s, b, x, y - b[3] / 2, "middle", len(e.of) == 1 or e.main, ("on", "on") if e.main else ("ink", "ink"))
    s.add("</g>")
    s.right = x1 - x0 + 2 * MARGIN
    return s.right, y1 - y0 + 2 + MARGIN, None


def spot_in(circles, e, reach, most):
    """(middle of the words, their lines) where they lie in the circles of an entry and in no other, or None."""
    others = [c for k, c in enumerate(circles) if k not in e.of]
    mine = [circles[k] for k in e.of]
    if len(others) in (0, len(circles)):
        ways = [(0, 0)]
    else:                                        # away from the circles that they do not belong to
        x, y = (sum(c[k] for c in mine) / len(mine) - sum(c[k] for c in others) / len(others) for k in (0, 1))
        ways = [(x / math.hypot(x, y) * t, y / math.hypot(x, y) * t) for t in range(0, round(reach + circles[0][2]), 6)]
    best = None
    for limit in (200, 160, 130, 105, 85, 65):
        b = block(e, limit, len(e.of) == 1 or e.main, most)
        for x, y in ways:
            far = lambda c: math.hypot(abs(x - c[0]) + b[2] / 2, abs(y - c[1]) + b[3] / 2)      # from the middle of a circle to the furthest corner
            close = lambda c: math.hypot(max(abs(x - c[0]) - b[2] / 2, 0), max(abs(y - c[1]) - b[3] / 2, 0))
            slack = min([c[2] - far(c) for c in mine] + [close(c) - c[2] for c in others])
            if slack >= 9 and (not best or slack > best[0]):
                best = slack, (x, y, b)
        if best and best[0] >= 16:               # wide lines first, narrow ones only for room
            break
    return best and best[1]


# ---------- in words, and against the text ----------

def told(d):
    """The drawing in sentences, for people who cannot see it."""
    say = lambda e: " ".join([e.name, *e.more])
    if d.kind == "gantt":
        time = lambda e: f"{e.start}" + (f" to {e.end}" if e.end and e.end != e.start else "")
        return [f"Calendar with {size(d)}"] + [(f"{e.group}, " if e.group else "") + f"{say(e)}: {time(e)}" for e in d.entries]
    if d.kind == "quadrant":
        (little, much), (small, great) = d.sides["x"], d.sides["y"]
        spot = lambda v, low, high: (low if v[0] < 50 else high) if v[1] else f"{v[0]:g} of 100"
        return [f"Two axes with {size(d)}. From left to right: {little} to {much}. From bottom to top: {small} to {great}"] + [
            f"{name}: {d.sides[name][0]}" for name in FIELDS if name in d.sides] + [f"{say(e)}: {spot(e.x, little, much)}, {spot(e.y, small, great)}" for e in d.entries]
    if d.kind == "funnel":
        parts = parts_left(d) or [("", "")] * len(d.entries)
        return [f"{'Pyramid' if d.sides.get('pyramid') else 'Funnel'} with {size(d)}, from the top"] + [
            say(e) + (f": {e.shown}" if e.shown else "") + (f", {part}" if part else "") for e, (part, _) in zip(d.entries, parts)]
    names = [e.name for e in d.entries if len(e.of) == 1]
    return [f"Venn diagram with {size(d)}"] + [say(e) if len(e.of) == 1 else " and ".join(names[k] for k in e.of) + ": " + say(e) for e in d.entries]


def size(d):
    many = lambda n, word: f"{n} {word}{'' if n == 1 else 's'}"
    if d.kind == "gantt":
        single = sum(not e.end for e in d.entries)
        return ", ".join([many(len(d.entries) - single, "task")] + [many(single, "milestone")] * (single > 0) + [many(len(d.groups), "group")] * bool(d.groups))
    if d.kind == "venn":
        sets = sum(len(e.of) == 1 for e in d.entries)
        return f"{many(sets, 'set')}, {many(len(d.entries) - sets, 'overlap')} with words"
    return many(len(d.entries), "point" if d.kind == "quadrant" else "step")


def compare(d, p):
    """What the text says and the picture lacks or shows in another way."""
    out, left = [], sorted(p.texts, key=lambda t: (t.area[1], t.area[0]))
    whole = check.bare(" ".join(t.text for t in left))
    left = [t for t in left if t.size < 18 and check.bare(t.text) != check.bare(d.about)]

    def find(word, far):
        """The text with these words that stands best, every text only once."""
        same = [t for t in left if check.bare(t.text) == check.bare(word)]
        if same:
            left.remove(min(same, key=far))
            return min(same, key=far)
        if check.bare(word) not in whole:
            out.append(f"not in the picture: {check.short(word)}")

    def named(e, far):
        """(the text with the name of an entry, the height of the middle of name and details)"""
        t = find(e.name, far)
        more = find(" ".join(e.more), lambda u: abs(u.area[1] - t.area[3]) if t else 0) if e.more else None
        return t, t and (t.area[1] + (more or t).area[3]) / 2
    {"gantt": compare_tasks, "quadrant": compare_things, "funnel": compare_steps, "venn": compare_sets}[d.kind](d, p, find, named, out)
    calendar_words = "|".join(map(re.escape, MONTHS + times(d)[0] + ["Q"])) if d.kind == "gantt" else "$^"
    out += [f"in the picture, but not in the text: {check.short(t.text)}" for t in left if re.search(r"[^\W\d_]", re.sub(calendar_words, "", t.text))]
    return list(dict.fromkeys(out))


def middle(t):
    a = t.area
    return (a[0] + a[2]) / 2, (a[1] + a[3]) / 2


def first_column(t):
    return round(t.area[0] / 40), t.area[1]


def beside(y, shapes):
    """The shape whose middle stands closest to a height."""
    return min(shapes, key=lambda s: abs(middle(s)[1] - y), default=None)


def compare_tasks(d, p, find, named, out):
    spots, seen, group = [], [], None
    for e in d.entries:
        if e.group != group and e.group:
            find(e.group, first_column)
        group, (t, y) = e.group, named(e, first_column)
        seen += [(e, t, y)] if t else []
    right = max((t.area[2] for _, t, _ in seen), default=0)
    bars = [s for s in p.shapes if s.role != "paper" and s.area[0] >= right - 1 and s.size[1] < 40]
    for e, t, y in seen:
        bar = t.home if t.home and t.home.size[1] < 60 else beside(y, bars)      # somebody else may write the name into the bar
        if not bar or abs(middle(bar)[1] - y) > 16:
            out.append(f"a bar is missing in the picture: {check.short(e.name)}")
            continue
        a, day = bar.area, e.start.toordinal()
        spots += [(e, day, a[0], 1), (e, e.end.toordinal() + 1, a[2], 1 if a[2] - a[0] > 6 else 5)] if e.end else [(e, day + .5, middle(bar)[0], 1)]
    sure = sorted((s for s in spots if s[3] == 1), key=lambda s: s[1])      # a very short time gets a bar that can be seen, so its end is not exact
    scales = [([e for e, day, x, room in spots if abs(a[2] + (day - a[1]) * (b[2] - a[2]) / (b[1] - a[1]) - x) > room + 1], a[1] - b[1], a, b)      # against the scale that two of them give
              for a in sure[:4] for b in sure[-4:] if a[1] < b[1]]
    for wrong, _, a, b in sorted(scales, key=lambda s: (len(s[0]), s[1]))[:1]:
        out += [f"the bar of {check.short(e.name)} does not stand where its dates are" for e in wrong]
        if not wrong and a[2] < b[2]:
            top, low = min(u.area[1] for _, u, _ in seen), max(u.area[3] for _, u, _ in seen)
            out += wrong_months(d, [t for t in p.texts if t.area[0] >= right - 1 and (t.area[3] < top or t.area[1] > low)], a, b)      # some pictures have the calendar below
    there, said = {check.bare(t.text) for t in p.texts}, times(d)[3]
    if any(check.bare(w) in there for w in said.values()):      # somebody else's calendar may show no dates beside the bars
        out += [f"the time {said[id(e)]!r} is missing in the picture: {check.short(e.name)}" for e in d.entries if check.bare(said[id(e)]) not in there]


def wrong_months(d, heads, a, b):
    """The days, months, quarters and years over or under the bars that do not stand where they belong. The ends a and b of two bars give the scale."""
    names, day, out = times(d)[0], (b[1] - a[1]) / (b[2] - a[2]), []      # days for a pixel
    for t in heads:
        word, year = re.fullmatch(r"(.*?)\.?([12]\d{3})?", check.bare(t.text)).groups()
        spans = [(k % 12, 1) for k, x in enumerate(names + MONTHS) if check.bare(x).rstrip(".") == word and not word.isdigit()] or [(3 * int(q) - 3, 3) for q in re.findall("^q([1-4])$", word)] or [(0, 12)] * (not word and bool(year))
        left = t.area[0] - (10 if not word and (t.area[2] - t.area[0] + 10) * day > 365 else 4)      # the label of a short year begins behind it
        low, here, high = (datetime.date.fromordinal(int(max(1, min(a[1] + (x - a[2]) * day, 3e6)))) for x in (left, middle(t)[0], t.area[2] + 4))
        if re.fullmatch(r"[1-9]|[12]\d|3[01]", word) and not year and b[1] - a[1] > 3:      # a day, or the number of a week
            near = [low + datetime.timedelta(k) for k in range(min((high - low).days, 60) + 1)]
            if not any(int(word) in (x.day, x.isocalendar()[1]) for x in near):
                out.append(f"the calendar says {check.short(t.text)} where the {here.day} of {names[here.month - 1]} {here.year} should stand")
            continue
        first, last = low.year * 12 + low.month - 1, high.year * 12 + high.month - 1
        starts = [(int(year) * 12 + k if year else last - (last - k) % 12, many) for k, many in spans]
        if spans and not any(start <= last and start + many > first for start, many in starts):
            out.append(f"the calendar says {check.short(t.text)} where '{names[here.month - 1]} {here.year}' should stand")
    return out


def compare_things(d, p, find, named, out):
    area = max((s for s in p.shapes if s.role != "paper"), key=lambda s: s.size[0] * s.size[1], default=None)
    dots = [s for s in p.shapes if s.role != "paper" and max(s.size) < 24]
    if not area or not dots:
        return out.append("the field with its points is missing in the picture")
    (x0, y0, x1, y1), (mx, my) = area.area, middle(area)
    near, keyed = lambda x, y: lambda t: math.dist(middle(t), (x, y)), any(t.area[0] > x1 + 50 for t in p.texts)
    ends = [(d.sides["x"], near(x0 + 40, y1 + 16), near(x1 - 40, y1 + 16), 0), (d.sides["y"], near(x0 - 40, y1 - 9), near(x0 - 40, y0 + 9), 1)]
    for (low, high), here, there, k in ends:
        a, b = find(low, here), find(high, there)
        if a and b and (middle(a)[k] >= middle(b)[k]) != bool(k):
            out.append(f"the ends of an axis are turned round: {check.short(low)} and {check.short(high)}")
    for name in FIELDS:
        if name in d.sides:
            x, y = mx + (x1 - x0) / 4 * (1 if "right" in name else -1), my + (y1 - y0) / 4 * (1 if "bottom" in name else -1)
            t = find(d.sides[name][0], near(x, y))
            if t and ((middle(t)[0] > mx) != ("right" in name) or (middle(t)[1] > my) != ("bottom" in name)):
                out.append(f"the name of a field stands in the wrong one: {check.short(t.text)}")
    for e in d.entries:
        spot = near(x0 + (x1 - x0) * e.x[0] / 100, y1 - (y1 - y0) * e.y[0] / 100)
        t, _ = named(e, lambda t: (keyed and t.area[0] < x1 + 50, spot(t)))
        if not t:
            continue
        numbers = [u for u in p.texts if u.text.isdigit() and abs(u.area[1] - t.area[1]) < 6 and 0 < t.area[0] - u.area[2] < 30]
        if numbers and t.area[0] > x1:           # a key: the number before the name stands at the dot too
            t = min([u for u in p.texts if numbers[0].text in u.text.split(", ") and u.area[2] < x1] or [t], key=spot)
        a = t.area
        dot = min(dots, key=lambda s: away(a, middle(s)))
        mates = [s for s in dots if s is dot or "," in t.text and keyed and math.dist(middle(s), middle(dot)) < 40]
        right = lambda s: all((v > 50) == (want[0] > 50) if want[1] else abs(v - want[0]) <= 1.5
                              for v, want in ((100 * (middle(s)[0] - x0) / (x1 - x0), e.x), (100 * (y1 - middle(s)[1]) / (y1 - y0), e.y)))
        if not any(map(right, mates)):
            out.append(f"{check.short(e.name)} does not stand where the text puts it")
        if any(hits(a, s.area, -1) for s in dots):
            out.append(f"a label lies on a point: {check.short(e.name)}")
        if a[0] < mx < a[2] or a[1] < my < a[3]:
            out.append(f"a line runs through a label: {check.short(e.name)}")


def compare_steps(d, p, find, named, out):
    seen, low, parts = [], 0, parts_left(d)
    for e in d.entries if parts else banded(d):
        t, y = named(e, lambda t: (t.area[1] <= low, first_column(t)))
        seen, low = seen + [(e, t, y)], t.area[1] if t else low
    out += [f"{check.short(b.name)} should stand below {check.short(a.name)}" for (a, t, y), (b, u, z) in zip(seen, seen[1:]) if t and u and y >= z]
    bars = [s for s in p.shapes if s.role != "paper" and not s.text]
    widest, most = max((s.size[0] for s in bars), default=0), max([e.value for e in d.entries if e.value] or [1])
    rates, above = [u for u in p.texts if u.text.startswith("\u2193")], 0
    for (e, t, y), (part, on) in zip(seen, parts or []):
        shown = find(e.shown, lambda u: abs(middle(u)[1] - (y or 0)))
        if not (t and shown):
            continue
        row = "".join(check.bare(u.text) for u in p.texts if abs(middle(u)[1] - middle(shown)[1]) < 12)
        if part not in row or on and rates and not any(u.text[2:] == on and above < middle(u)[1] < middle(shown)[1] for u in rates):
            out.append(f"the part that is left is not {part or on} in the picture: {check.short(e.name)}")
        above = middle(shown)[1]
        bar = beside(middle(shown)[1], bars)
        if bar and abs(bar.size[0] - max(e.value / most * widest, 3)) > 3:
            out.append(f"the width of the step {check.short(e.name)} does not fit its number")


def compare_sets(d, p, find, named, out):
    rings = sorted((s for s in p.shapes if len(s.points) > 24 and s.role != "paper" and abs(s.size[0] - s.size[1]) < 2), key=lambda s: -s.size[0])
    circles = rings[:sum(len(e.of) == 1 for e in d.entries)]
    closest = lambda t: min(range(len(circles)), key=lambda k: check.rim(circles[k], middle(t)), default=0)
    where = lambda t: {k for k, c in enumerate(circles) if check.within(c.points, middle(t))} or {closest(t)}      # a name may stand outside, at its circle
    own = {}
    for e in d.entries:
        if len(e.of) == 1:
            t, _ = named(e, lambda t: len(where(t)) != 1 or where(t) <= set(own.values()))
            if t and (len(where(t)) != 1 or where(t) <= set(own.values())):
                out.append(f"the words of a set do not stand in a circle of their own: {check.short(e.name)}")
            elif t:
                own[e.of[0]] = where(t).pop()
        else:
            wanted = {own.get(k) for k in e.of}
            t, _ = named(e, lambda t: where(t) != wanted)
            if t and None not in wanted and where(t) != wanted:
                out.append(f"these words stand in the wrong overlap: {check.short(e.name)}")
    p.notes.discard("shapes that shine through each other, as in a Venn diagram")      # that was judged here
