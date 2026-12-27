"""Reads the short text form, and the common part of Mermaid, into one description of a drawing."""
import html
import re

KIND_WORDS = {"flow": "flow flowchart process architecture system components overview", "sequence": "sequence messages", "timeline": "timeline dates history",
              "table": "table comparison compare matrix", "data": "data er erd entities schema tables", "state": "state states statemachine lifecycle",
              "tree": "tree hierarchy org orgchart", "gantt": "gantt schedule", "quadrant": "quadrant quadrants", "funnel": "funnel pyramid", "venn": "venn"}
OFFICE = ("gantt", "quadrant", "funnel", "venn")          # these four are read, drawn and compared in draw_office
KINDS = {word: kind for kind, words in KIND_WORDS.items() for word in words.split()}
MARK_WORDS = {"box": "box rect square", "round": "round rounded pill", "decision": "decision diamond question choice", "database": "database db store cylinder",
              "queue": "queue topic bus", "external": "external outside", "main": "main focus accent highlight"}
MARKS = {word: mark for mark, words in MARK_WORDS.items() for word in words.split()}
ENDS = {"one": "1", "exactly one": "1", "zero or one": "01", "many": "n", "zero or more": "0n", "one or more": "1n", "at least one": "1n", "zero or many": "0n",
        "one or many": "1n"}
ARROW = re.compile(r"\s*(<-{1,3}>|<={1,3}>|<-\.+->|-\.+->|={1,3}>|-{1,3}>|<-{1,3}(?![->])|[\u2192\u21d2\u27f6\u2190\u2194])\s*|\s+(--|==)\s+")
COLON = re.compile(r":(?=\s|$)")                          # the words at an arrow begin here
CLOSE = re.compile(r"(?<=[^\s:/]):(?=[^\W\d_])")          # and perhaps in `B:yes`, but not in 17:00, https:// or host:8080
QUOTED = re.compile("\\s*\x01\\d+\x01\\s*")               # the sign for something in quotes, see quotes_out
DATE_WORDS = set("""january february march april may june july august september october november december jan feb mar apr jun jul aug sep sept oct nov dec
monday tuesday wednesday thursday friday saturday sunday mon tue wed thu fri sat sun q1 q2 q3 q4 h1 h2 spring summer autumn fall winter early mid late end start
beginning of the today now noon midnight morning evening night am pm""".split())
OTHER = ("classDiagram pie mindmap timeline gitGraph journey sankey-beta xychart-beta block-beta requirementDiagram kanban "
         "architecture-beta packet-beta C4Context").split()


FOREIGN = {"PlantUML": r"\s*@start\w+", "draw.io": r"\s*(?:<\?xml[^>]*>\s*)?<mx(?:file|GraphModel)\b", "Excalidraw": r"\s*\{[^{}\[]{0,300}\"excalidraw"}      # files that hold drawings of other programs


class Trouble(Exception):
    """Something in the text cannot be drawn. The message says what and where."""


class Box:
    def __init__(self, name, line=0):
        self.name, self.more, self.shape, self.main, self.fields, self.line = name, [], "", False, [], line


class Link:
    def __init__(self, a, b, text="", dash=False, heads=(False, True), line=0):
        self.a, self.b, self.text, self.dash, self.heads, self.line = a, b, text, dash, heads, line
        self.ends, self.fields = None, (None, None)


class Drawing:
    def __init__(self):
        self.kind, self.title, self.about, self.right, self.numbers = "", "", "", None, False
        self.boxes, self.links, self.groups = {}, [], []      # groups: [name, members]
        self.steps, self.rows, self.events = [], [], []       # of a sequence, a table and a timeline
        self.notes, self.skipped, self.known = [], [], {}
        self.entries, self.sides = [], {}                     # of the kinds in draw_office
        self.unsure, self.sure, self.titled, self.counted = {}, set(), set(), False      # lines that can be read in two ways, and what sure_names finds

    def box(self, name, line=0, fresh=False):
        """The key of a box, made on first mention. Capital letters and spaces do not matter. `fresh`: a new box even if the name is known."""
        name = " ".join(str(name).split())
        key = name.casefold()
        if self.known.get(key) and not fresh:
            return self.known[key]
        if not name:
            raise Trouble(f"line {line}: a connection has no box on one side")
        mine = name if name not in self.boxes else f"{name}\n{line}"
        self.known[key] = mine
        self.boxes[mine] = Box(name, line)
        return mine

    def doubt(self, line, taken):
        """A line can be read in two ways. `taken` says how it was read."""
        self.unsure.setdefault(line, taken)


def plain(text):
    """Text of a label without the signs that Mermaid and HTML use for looks."""
    path = re.search(r"(?:^|\s)(?:[A-Za-z]:\\|\\\\)", text)      # C:\new holds no line break
    text = re.sub(r"<br\s{0,3}/?>" + ("" if path else r"|\\n"), "\n", text, flags=re.I)
    text = re.sub(r"</?(?:b|i|u|em|strong|small|span|sub|sup|code)\b[^<>]{0,100}>", "", text, flags=re.I)
    text = re.sub("&(#?\\w{2,31});|\x02(#?\\w{1,10})\x02", lambda m: html.unescape(f"&{m.group(1) or m.group(2)};"), text)      # not the &region of an address
    if text[:1] == text[-1:] == "`" and len(text) > 1:
        text = re.sub(r"\*\*([^*]{1,200})\*\*|__([^_]{1,200})__", lambda m: m.group(1) or m.group(2), text[1:-1])
    return text


def name_and_more(text):
    parts = [" ".join(p.split()) for p in re.split(r"\n|\s\|\s", plain(text))]
    parts = [p for p in parts if p]
    return (parts[0] if parts else ""), [bare(p) for p in parts[1:]]


def bare(text):
    return text[1:-1] if len(text) > 1 and text[0] == text[-1] == '"' else text


def pieces(text, sign=","):
    """Split a list of names. Commas inside quotes and brackets do not count."""
    out, depth, quoted, start = [], 0, False, 0
    for i, c in enumerate(text):
        if c == '"':
            quoted = not quoted
        elif not quoted:
            depth += (c in "([{") - (c in ")]}" and depth > 0)
            if c == sign and not depth:
                out.append(text[start:i])
                start = i + 1
    return [p.strip() for p in out + [text[start:]] if p.strip()]


def read(text):
    """The drawing that a text describes. Raises Trouble."""
    if len(text) > 200_000:
        raise Trouble("this text is too long for a drawing")
    foreign = next((name for name, sign in FOREIGN.items() if re.match(sign, text)), "")
    if foreign:
        raise Trouble(f"this is a file of {foreign}, which is not read here. Read it yourself, write what it shows in the text form, and tell the user what you left out")
    lines = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ").split("\n")
    fences = [i for i, x in enumerate(lines) if re.match(r"\s*(```|~~~)\s*mermaid\b", x)]
    d, first = Drawing(), 0
    if fences:
        end = next((i for i in range(fences[0] + 1, len(lines)) if re.match(r"\s*(```|~~~)\s*$", lines[i])), len(lines))
        if len(fences) > 1:
            d.notes.append(f"this file holds {len(fences)} Mermaid drawings. Only the first was read, from line {fences[0] + 1}. Copy the others into files of their own")
        lines, first = lines[fences[0] + 1:end], fences[0] + 1
    rows = [(first + n, x.rstrip()) for n, x in enumerate(lines, 1)]
    if rows and rows[0][1].strip() == "---":
        close = next((i for i, (_, x) in enumerate(rows[1:], 1) if x.strip() == "---"), None)
        if close:
            d.title = next((x.split(":", 1)[1].strip().strip("\"'") for _, x in rows[1:close] if x.strip().startswith("title:")), "")
            rows = rows[close + 1:]
    rows = [(n, x) for n, x in rows if x.strip() and not x.strip().startswith("%%")]
    long = next((n for n, x in rows if len(x) > 2000), None)
    if long:
        raise Trouble(f"line {long} is longer than 2,000 characters")
    word = rows[0][1].split()[0].rstrip(":;") if rows else ""
    readers = {"flowchart": mermaid_flow, "graph": mermaid_flow, "sequenceDiagram": mermaid_sequence, "erDiagram": mermaid_data, "stateDiagram": mermaid_state,
               "stateDiagram-v2": mermaid_state, "gantt": mermaid_office, "quadrantChart": mermaid_office}
    if word in readers and not re.match(r"\s*\w+\s*:", rows[0][1]):
        code = re.compile(r"&(#?\w{2,10});|(?<![:,])#(\w{1,10});")      # &lt; or #35; whose semicolon ends no line
        rows = [(n, code.sub(lambda m: f"\x02{m.group(1) or '#' * m.group(2).isdigit() + m.group(2)}\x02", x)) for n, x in rows]
        icon = re.compile(r"\bfa[a-z]{0,8}:fa-[\w-]+ ?")
        if any(icon.search(x) for _, x in rows):
            d.notes.append("icons are not drawn, only the words beside them")
        body = "\n".join(x for _, x in rows)
        spoken = re.compile(r"^\s*(acc(?:Title|Descr))\s*(?::.*|\{[^}]{0,3000}\})", re.M)      # words for screen readers, which every kind of drawing may hold
        if spoken.search(body):
            d.notes.append("not drawn: " + ", ".join(dict.fromkeys(spoken.findall(body))))
            rows = [(n, x) for (n, _), x in zip(rows, spoken.sub(lambda m: "\n" * m[0].count("\n"), body).split("\n")) if x.strip()]
        readers[word](d, [(n, icon.sub("", x)) for n, x in rows])
    elif re.match(r"\s*(pie\s+(showData|title)\b|gitGraph\s+\w\w\s*:\s*$)", rows[0][1]) or word in OTHER and len(rows[0][1].split()) < 3 and ":" not in rows[0][1]:
        raise Trouble(f"this is a Mermaid drawing of the kind {word}. Read are flowchart, sequenceDiagram, erDiagram, stateDiagram, gantt and quadrantChart. Write this one in the text form")
    else:
        own(d, rows)
    finish(d)
    return d


# ---------- the text form ----------

def marked(text):
    """(the text, the mark behind it, what the mark says) for `Orders [database]`. What it says is None if the mark is not known."""
    m = re.search(r"\s*[\[{]\s*([A-Za-z][A-Za-z ,]{0,60})\s*[\]}](?=$|\s\|\s)", text)      # at the end, or before the small line
    words = re.split(r"[ ,]+", m.group(1).strip().lower()) if m else []
    known = all(w in MARKS for w in words)
    return (text[:m.start()] + text[m.end():]).strip() if m and known else text, m.group(0).strip() if m else "", [MARKS[w] for w in words] if known else None


def called(text):
    """The name in a text such as `"Orders" [database]` or `Orders | since 2019`, as it is looked up."""
    return " ".join(name_and_more(bare(marked(text.strip())[0]))[0].split()).casefold()


def reference(d, text, line, fresh=False):
    """One box as it is named in a line: `Name`, `alias`, `"Name"`, with a mark such as [database] behind it."""
    text, mark, marks = marked(text.strip())
    if marks is None:
        d.notes.append(f"line {line}: {mark} is not a known mark, so it was kept as text. Known are " + ", ".join(sorted(set(MARKS.values()))))
    name, more = name_and_more(bare(text))
    key = d.box(name, line, fresh)
    box = d.boxes[key]
    if more:
        box.more = more
    for mark in marks or ():
        if mark == "main":
            box.main = True
        else:
            box.shape = mark
    return key


def own(d, rows):
    kind, level = "", []
    for n, raw in rows:
        m = re.match(r"\s*(?:type|kind|diagram)\s*:\s*([A-Za-z ]{1,40})$", raw, re.I)
        if m:
            words = m.group(1).lower().split()
            kind = next((KINDS[w] for w in words if w in KINDS), "")
            if not kind:
                raise Trouble(f"line {n}: the type {m.group(1)!r} is not known. Known are flow, architecture, sequence, timeline, table, data, state, tree, gantt, quadrant, "
                              "funnel, pyramid and venn")
            d.sides["pyramid"] = "pyramid" in words
    if not kind:
        body = [x.strip() for _, x in rows if not re.match(r"\s*(title|about)\s*:", x, re.I)]
        kind = "table" if body and all(x.startswith("|") for x in body) else "flow"
        if rows:
            d.notes.append(f"no type was given, so this is drawn as a {kind}")
    d.kind = kind
    heads = r"(type|kind|diagram|title|about|description|direction|numbers)\s*:\s*(.*)$"
    rows = [(n, x) for n, x in rows if not re.match(r"\s*(?:#|//)\s", x)]
    if kind not in ("data", "table", "timeline", *OFFICE):
        sure_names(d, [x.strip() for _, x in rows if not re.match(heads, x.strip(), re.I)])
    for n, raw in rows:
        line = raw.strip()
        m = re.match(heads, line, re.I)
        if m:
            word, value = m.group(1).lower(), m.group(2).strip()
            if word == "title":
                d.title = value.strip('"')
            elif word in ("about", "description"):
                d.about = value.strip('"')
            elif word == "direction":
                d.right = way(value, n)
            elif word == "numbers":
                d.numbers = value.lower() in ("yes", "on", "true", "1")
            continue
        if kind in OFFICE:
            import draw_office
            draw_office.read_line(d, line, n)
            continue
        if kind == "table":
            if not re.fullmatch(r"[\s|:-]+", line):
                cells = re.sub(r"^\||\|$", "", line.replace("\\|", "\0")).split("|")      # one | on each side, so that an empty corner stays a cell
                d.rows.append([" ".join(plain(c.replace("\0", "|")).split()) for c in cells])
                if len(cells) != len(d.rows[0]):
                    d.doubt(n, f"it has {len(cells)} cells and the first row has {len(d.rows[0])}. The gap was left at the end")
            continue
        if kind == "timeline":
            event(d, re.sub(r"^[-*]\s+", "", line), n)
            continue
        if kind == "tree" and not ARROW.search(line):
            depth = len(raw) - len(raw.lstrip())
            name = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", line)
            while level and level[-1][0] >= depth:
                level.pop()
            key = reference(d, name, n, fresh=True)      # the same word may stand under two parents
            if level:
                d.links.append(Link(level[-1][1], key, line=n, heads=(False, False)))
            level.append((depth, key))
            continue
        if kind == "sequence" and sequence_line(d, line, n):
            continue
        m = re.match(r"group\s+(.{1,120}?)\s*:\s*(.+)$", line, re.I)
        if m:
            cuts = [(line[5:c.start()].strip(), line[c.end():]) for c in COLON.finditer(line) if line[5:c.start()].strip()][:9] or [m.groups()]
            fit = [x for x in cuts if all(called(p) in d.sure for p in pieces(x[1]))]
            title, members = (fit or cuts)[0]
            if len(cuts) > 1 and not fit:
                d.doubt(n, f"the group is called {title!r}")
            d.groups.append([bare(title), [(p, n) for p in listed(d, members, n)]])
            continue
        if re.match(r"group\s", line) and not ARROW.search(line):
            raise Trouble(f"line {n}: a group is written as `group Name: first box, second box`")
        if kind == "data":
            m = re.match(r"\"?([^()\":>]{1,80}?)\"?\s*(?:\((.*)\)|:\s*(.+))$", line)
            if m and not ARROW.search(m.group(1)) and not (m.group(3) and ARROW.search(line) and not re.search(r"\b[PF]K\b", m.group(3))):
                entity(d, m.group(1), m.group(2) if m.group(2) is not None else m.group(3), n)
                continue
        if ARROW.search(re.sub(r'"[^"]*"', '""', line)):
            connection(d, line, n)
            continue
        m = re.match(r"([\w.-]{1,40})\s+=\s+(\S.*)$", line)
        if m:
            alias(d, m.group(1), m.group(2), n)
        else:
            reference(d, re.sub(r"^[-*]\s+", "", line), n)


def way(value, line):
    word = value.lower().strip()
    if word in ("right", "lr", "horizontal", "left to right", "across"):
        return True
    if word in ("down", "tb", "td", "vertical", "top to bottom"):
        return False
    raise Trouble(f"line {line}: the direction {value!r} is not known. It is right or down")


def alias(d, short, text, n):
    """`gw = API gateway | second line [mark]`: gives a long label a short name."""
    key = d.box(short, n)
    if d.boxes[key].name != short:
        raise Trouble(f"line {n}: the short name {short!r} is given twice")
    text, mark, marks = marked(text.strip())
    if marks:
        reference(d, short + " " + mark, n)
    d.boxes[key].name, d.boxes[key].more = name_and_more(bare(text))
    d.known.setdefault(d.boxes[key].name.casefold(), key)


def event(d, line, n):
    """`March 2026: Contract signed | details`. The date ends at the first colon, | or dash, but `March - May 2026: Works` is a time from one date to another."""
    hidden, back = quotes_out(line)
    m = re.match(r"(.{1,60}?)\s*(:\s+|\s\|\s|\s[-\u2013]\s)(.+)$", hidden)
    if not m:
        raise Trouble(f"line {n}: a timeline needs a date, a colon and what happened, such as `March 2026: new carrier`")
    date, text, dated = m.group(1), m.group(3), lambda t: all(w in DATE_WORDS or w[0].isdigit() for w in re.findall(r"[\w:/.'-]*\w", t.lower()))
    until = re.match(r"(.{1,40}?)\s*:\s+(.+)$", text) if m.group(2).strip() in "-\u2013" else None
    month = until and re.fullmatch(r"[^\W\d_]+\.?", date) and re.fullmatch(r"[^\W\d_]+\.? (?:19|20)\d\d", until.group(1))      # Mai - Juni 2026, in any language
    if until and (month or dated(until.group(1))):
        date, text = date + m.group(2) + until.group(1), until.group(2)
    elif m.group(2).strip() in "-\u2013" and (until and re.search(r"\d", until.group(1)) and len(until.group(1).split()) < 3
                                              or dated(text.split()[0]) and not re.match(r"\d{1,3}\s", text)):
        d.doubt(n, f"the date is {date.strip()!r}, and what happened is {text!r}")
    name, more = name_and_more(back(text))
    d.events.append((bare(back(date).strip()), name, more))


def quotes_out(line):
    """The line with a sign for everything in quotes, which belongs together, and the way back."""
    kept = []
    hidden = re.sub(r'"[^"]*"', lambda m: kept.append(m.group(0)) or f"\x01{len(kept) - 1}\x01", line)
    return hidden, lambda t: re.sub("\x01(\\d+)\x01", lambda m: kept[int(m.group(1))], t)


def sure_names(d, lines):
    """Fill `d.sure` with the names that stand where only a name can stand: at the start of a connection, behind an arrow and before any colon, or alone in a line."""
    rows = [(line, *quotes_out(line)) for line in lines]
    rows = [(line, ARROW.split(hidden)[0::3], back) for line, hidden, back in rows]
    d.counted = any(re.match(r"\d+[.)]\s", part) for _, parts, _ in rows for part in parts[1:])      # 2. Reminder is a name, so a line that begins with it is no list
    for line, parts, back in rows:
        m = re.match(r"([\w.-]{1,40})\s+=\s+(\S.*)$", line)
        if len(parts) > 1:
            end = next((k for k, part in enumerate(parts[1:], 1) if COLON.search(part) or CLOSE.search(part)), len(parts))
            d.sure |= {called(back(p)) for part in [unnumbered(d, parts[0]), *parts[1:end]] for p in pieces(part)[:1 if " | " in part else None]}
        elif m and d.kind != "tree":
            d.known[m.group(1).casefold()] = ""      # a short name, which may be used before the line that explains it
            d.sure |= {m.group(1).casefold(), called(m.group(2))}
        elif d.kind != "sequence" and not re.match(r"group\s", line, re.I):
            d.sure.add(called(re.sub(r"^[-*]\s+", "", line)))
    d.sure.discard("")
    d.titled = {like(name) for name in d.sure if ": " in name}      # what stands before the colon in names such as `Step 3: pack`


def like(name):
    """The beginning of a name up to a colon, with one sign for every number."""
    return re.sub(r"\d+", "0", name.split(": ")[0])


def unnumbered(d, line):
    """A line without the sign or number of a list."""
    return re.sub(r"^[-*]\s+" if d.counted else r"^(?:[-*]|\d+[.)])\s+", "", line)


def listed(d, text, n, back=str):
    """The names in a list with commas. A comma behind ` | ` belongs to the small line, unless what follows is surely a box."""
    if " | " not in text:
        return [back(text)] if called(back(text)) in d.sure or called(back(text)) in d.known else [back(p) for p in pieces(text)]
    parts, out, loose = pieces(text), [], lambda p: p[0] not in '"\x01'      # what is not in quotes
    for p in parts:
        if out and " | " in out[-1] and " | " not in p and loose(p) and called(back(p)) not in d.sure:
            out[-1] += ", " + p
        else:
            out.append(p)
    if any(" | " in a and loose(b) for a, b in zip(parts, parts[1:])):
        d.doubt(n, " and ".join(repr(back(p)) for p in out) + (" are boxes of their own" if len(out) > 1 else " is one box"))
    return [back(p) for p in out]


def words_at(d, part, back, left, follows):
    """(where the words at an arrow begin in the part behind it: the place of a colon, or None if the part is only a name, whether that is a guess).
    `left` is what the line begins with, `follows` says that another arrow comes behind this part."""
    clear, sequence = bool(COLON.search(part)), d.kind == "sequence"      # in a sequence the colon always comes before the message
    spots = [m.start() for m in (COLON if clear or follows else CLOSE).finditer(part)][:9]
    if not spots or called(back(part)) in d.sure and not re.search(r"\s\|\s", part[:spots[0]]):      # behind a small line the colon belongs to the arrow, not to the name
        return None, False
    named = [c for c in spots if QUOTED.fullmatch(part[:c]) or called(back(part[:c])) in d.sure or called(back(part[:c])) in d.known]
    at = named[-1] if named else spots[0]        # the longest name that is known wins
    if clear and not named and not sequence and (follows or like(called(back(part[:at]))) in d.titled):      # Step 4: send, beside Step 3: pack
        return None, True
    answer = re.fullmatch(r"\s*(?:yes|no|ok|true|false|else|ja|nein|oui|non|s[i\u00ed])\s*", part[at + 1:], re.I)      # `Paid? -> Ship:yes`
    return at, (follows or not named and (not clear and not answer or bool(COLON.search(left)) and not sequence)) and not QUOTED.fullmatch(part[at + 1:])


def connection(d, line, n):
    """`A, B -> C -> D: text`"""
    hidden, back = quotes_out(unnumbered(d, line))
    arrows = list(ARROW.finditer(hidden))
    ends = [m.start() for m in arrows] + [len(hidden)]
    names, words = [hidden[:ends[0]]], []
    for k, m in enumerate(arrows, 1):
        part, text = hidden[m.end():ends[k]], ""
        after = hidden[arrows[k].end():ends[k + 1]] if k < len(arrows) else ""
        cut, guess = words_at(d, part, back, names[0], bool(after))
        # Does the arrow behind a colon lead to a box, or does it belong to the words?
        goes_on = not after or cut is None or QUOTED.fullmatch(part[cut + 1:]) or called(back(COLON.split(after)[0])) in d.sure
        if cut is not None:
            part, text = part[:cut], back(hidden[m.end() + cut + 1:ends[k] if goes_on else None]).strip()
        if guess:
            d.doubt(n, f"{back(part).strip()!r} is one name" if cut is None else f"the arrow to {back(part).strip()!r} has the words {text!r}")
        names.append(part)
        words.append(bare(text) if text.count('"') == 2 and (d.kind != "sequence" or ARROW.search(text)) else text)
        if not goes_on:
            break
    signs = [m.group(1) or m.group(2) for m in arrows]
    if any(called(back(names[0][:c.start()])) in d.sure for c in list(COLON.finditer(names[0]))[:9]):
        d.doubt(n, f"{back(names[0]).strip()!r} is one name")
    sides = []
    for part in names:
        found = listed(d, part, n, back)
        sides.append([field_or_box(d, p, n) if d.kind == "data" else (reference(d, p, n), None) for p in found])
        if not found:
            raise Trouble(f"line {n}: a connection has no box on one side")
    for k, sign in enumerate(signs[:len(words)]):
        for a, fa in sides[k]:
            for b, fb in sides[k + 1]:
                turned = sign[0] in "<\u2190" and sign[-1] not in ">"
                heads = (False, False) if sign in ("--", "==") and a != b else (True, True) if sign[0] in "<\u2194" and not turned else (False, True)
                link = Link(b if turned else a, a if turned else b, " ".join(plain(words[k]).split()), "--" in sign and sign != "--" or "." in sign, heads, n)
                link.fields = (fb, fa) if turned else (fa, fb)
                d.links.append(link)
                if d.kind == "sequence":
                    d.steps.append(("message", link))
                elif d.kind == "data":
                    cardinality(link)


def field_or_box(d, text, n):
    text = text.strip().strip('"')
    if "." in text and text.casefold() not in d.known:
        table, field = text.rsplit(".", 1)
        return d.box(table, n), field.strip()
    return reference(d, text, n), None


def entity(d, name, inside, n):
    box = d.boxes[d.box(name, n)]
    for part in pieces(inside):
        m = re.match(r"(.+?)\s*(?:->|\u2192|references)\s*([\w ]+?)\.([\w ]+)$", part, re.I)
        text = m.group(1) if m else part
        words = text.split()
        field = [words[0], [w.upper() for w in words[1:] if w.upper() in ("PK", "FK", "UK")], " ".join(w for w in words[1:] if w.upper() not in ("PK", "FK", "UK"))]
        box.fields.append(field)
        if m:
            link = Link(box.name, d.box(m.group(2), n), line=n, heads=(False, False))
            link.fields, link.ends = (field[0], m.group(3).strip()), ("n", "1")
            d.links.append(link)


def cardinality(link):
    """`many to one, places`: words for the two ends, then the label."""
    m = re.match(r"([a-z ]{3,14}?)\s+to\s+([a-z ]{3,14}?)(?:\s*[,:]\s*(.*))?$", link.text, re.I)
    if m and m.group(1).lower() in ENDS and m.group(2).lower() in ENDS:
        link.ends, link.text = (ENDS[m.group(1).lower()], ENDS[m.group(2).lower()]), m.group(3) or ""
    elif None not in link.fields:
        link.ends = ("n", "1")
    if link.ends:                                # without a word about how many, the arrow stays an arrow
        link.heads = (False, False)


def sequence_line(d, line, n):
    m = re.match(r"(?:\.{3,}|\u2026)\s*(.*)$", line)
    if m:
        d.steps.append(("gap", m.group(1).strip()))
        return True
    m = re.match(r"note\s+(?:over|at|for|(?:left|right) of)?\s*([^:]{1,200}?)\s*:\s*(.+)$", line, re.I)
    if m and not ARROW.search(m.group(1)):       # `Note service -> Shop: saved` is a message
        d.steps.append(("note", [reference(d, p, n) for p in pieces(m.group(1))], " ".join(plain(m.group(2)).split())))
        return True
    m = re.match(r"(loop|alt|opt|par|critical|break|if)\b\s*:?\s*(.*)$", line, re.I)
    if m and not ARROW.search(line):
        d.steps.append(("open", m.group(1).lower(), m.group(2).strip()))
        return True
    m = re.match(r"(else|and|option)\b\s*:?\s*(.*)$", line, re.I)
    if m and not ARROW.search(line):
        d.steps.append(("else", m.group(1).lower(), m.group(2).strip()))
        return True
    if line.lower() == "end":
        d.steps.append(("close",))
        return True
    return False


# ---------- Mermaid ----------

IDENT = r"[^\W_]\w*(?:[-.](?=[^\W_])\w+)*|_\w+"
OPENERS = [("([", "])", "round"), ("[[", "]]", "box"), ("[(", ")]", "database"), ("(((", ")))", "round"), ("((", "))", "round"), ("{{", "}}", "decision"),
           ("[/", None, "box"),
           ("[\\", None, "box"), ("[", "]", "box"), ("(", ")", "box"), ("{", "}", "decision"), (">", "]", "box")]
LINK = re.compile(r"\s*(<|o(?=[-=])|x(?=[-=]))?(-{2,}|={2,}|-\.+-?|~{3,})([>ox](?![\w])|>)?")
STYLE = re.compile(r"(?:style|classDef|class|cssClass|click|callback|links?|linkStyle|accTitle|accDescr|direction|autonumber|properties|create|destroy|"
                   r"activate|deactivate)\b", re.I)


def statements(rows):
    """Lines cut at semicolons outside quotes and brackets."""
    for n, raw in rows:
        for part in pieces(raw, ";"):
            yield n, part


def mermaid_node(d, text, at, n):
    """One node at position `at`. Returns (key, position behind it), or (None, at)."""
    m = re.compile(IDENT).match(text, at)
    if not m:
        return None, at
    name, at = m.group(0), m.end()
    known = name.casefold() in d.known
    key = d.box(name, n)
    m = re.compile(r"@\{([^{}]{0,400})\}").match(text, at)
    if m:
        shape, label = re.search(r"shape\s*:\s*\"?([\w-]+)", m.group(1)), re.search(r"label\s*:\s*\"([^\"]*)\"", m.group(1))
        if shape:
            d.boxes[key].shape = {"diam": "decision", "diamond": "decision", "decision": "decision", "hex": "decision", "cyl": "database", "db": "database",
                                  "das": "queue", "rounded": "box", "stadium": "round"}.get(shape.group(1), "box")
        if label:
            d.boxes[key].name, d.boxes[key].more = name_and_more(label.group(1))
        at = m.end()
    for start, end, shape in OPENERS:
        if text.startswith(start, at):
            inside, close = at + len(start), None
            if text.startswith('"', inside):
                quote = text.find('"', inside + 1)
                ends = [end] if end else ["/]", "\\]"]
                close = next((quote + 1 for e in ends if quote > 0 and text.startswith(e, quote + 1)), None)
                label, size = text[inside + 1:quote], 2 if not end else len(end)
            else:
                spots = [(text.find(e, inside), e) for e in ([end] if end else ["/]", "\\]"])]
                spots = [s for s in spots if s[0] >= 0]
                close, size = (min(spots)[0], len(min(spots)[1])) if spots else (None, 0)
                label = text[inside:close] if close is not None else ""
            if close is None:
                continue
            d.boxes[key].name, d.boxes[key].more = name_and_more(label)
            d.boxes[key].name = d.boxes[key].name or name
            d.boxes[key].shape = shape
            at = close + size
            break
    m = re.compile(r":::[\w-]+").match(text, at)
    return key, m.end() if m else at


def mermaid_flow(d, rows):
    d.kind, stack, styles, taken, ends = "flow", [], 0, set(), []
    m = re.match(r"\s*(?:flowchart|graph)\s*([A-Za-z]{2})?", rows[0][1])
    if m.group(1):
        d.right = m.group(1).upper() in ("LR", "RL")
    head = rows[0][1][m.end():]
    for n, line in statements([(rows[0][0], head)] + rows[1:]):
        if not line.strip(" ;"):
            continue
        m = re.match(r"subgraph\b\s*(.*)$", line)
        if m:
            title = m.group(1).strip()
            named = re.match(r"([\w.-]+)\s*\[(.*)\]$", title)
            label = (named.group(2) if named else title).strip().strip('"') or f"group {len(d.groups) + 1}"
            d.groups.append([name_and_more(label)[0], [], (named.group(1) if named else title.strip('"')).casefold()])
            if stack:
                stack[-1][0][1].append((d.groups[-1][2], n))
            stack.append((d.groups[-1], []))
            continue
        if line == "end" and stack:              # what is named inside belongs to the group, unless an inner group has it already
            group, named = stack.pop()
            group[1] += [(k, n) for k in dict.fromkeys(named) if k not in taken]
            taken.update(named)
            continue
        if STYLE.match(line) and not re.match(r"\w+\s*[-=.\[({]", line):
            styles += 1
            continue
        at, left, before, named = 0, [], set(d.boxes), []
        broken, pending = False, None
        while at < len(line):
            group = []
            while True:
                at += len(line[at:]) - len(line[at:].lstrip())
                key, at = mermaid_node(d, line, at, n)
                if key is None:
                    broken = True
                    break
                group.append(key)
                named.append(key)
                m = re.compile(r"\s*&\s*").match(line, at)
                if not m:
                    break
                at = m.end()
            if broken:
                break
            if pending:
                sign, text, start, stop = pending
                ends += [n] * (start in ("x", "o") or stop in ("x", "o"))
                if sign[0] != "~":
                    for a in left:
                        for b in group:
                            d.links.append(Link(a, b, " ".join(plain(text).split()), "." in sign, (bool(start), bool(stop)), n))
            left, pending = group, None
            if not line[at:].strip():
                break
            m = LINK.match(line, at)
            if not m:
                broken = True
                break
            sign, start, stop, at, text = m.group(2), m.group(1), m.group(3), m.end(), ""
            if not stop and sign in ("--", "==", "-."):      # -- text -->
                close = re.compile(r"([^|]*?)(-{2,}|={2,}|\.+-)([>ox](?!\w)|>)?").match(line, at)
                if not close or not close.group(1).strip():
                    broken = True
                    break
                text, stop, at, sign = close.group(1).strip().strip('"'), close.group(3), close.end(), sign + close.group(2)
            m = re.compile(r"\s*\|\s*(?:\"([^\"]*)\"|([^|]*))\s*\|").match(line, at)
            if m:
                text, at = (m.group(1) or m.group(2) or "").strip(), m.end()
            pending = (sign, text, start, stop)
        if broken or pending:
            for key in set(d.boxes) - before:
                del d.known[next(k for k, v in d.known.items() if v == key)], d.boxes[key]
            d.links = [x for x in d.links if x.line != n]
            d.skipped.append((n, line))
            continue
        if stack:
            stack[-1][1].extend(named)
    looks(d, styles, ends)


def looks(d, count, ends=()):
    if count:
        d.notes.append(f"{count} line{'s' if count > 1 else ''} about colours, links, activation or layout {'were' if count > 1 else 'was'} not used")
    if ends:
        lines = ", ".join(map(str, dict.fromkeys(ends)))
        d.notes.append(f"line {lines}: a cross or circle at the end of a line is drawn as an ordinary arrow head"
                       + ". The cross means a lost message" * (d.kind == "sequence"))


def mermaid_sequence(d, rows):
    d.kind, styles, ends = "sequence", 0, []
    for n, line in statements(rows[1:]):
        m = re.match(r"(?:create\s+)?(?:participant|actor)\s+(.+?)(?:\s+as\s+(.+))?$", line)
        if m:
            key = d.box(re.sub(r"@\{.*\}$", "", m.group(1)), n)
            if m.group(2):
                d.boxes[key].name, d.boxes[key].more = name_and_more(m.group(2))
            continue
        m = re.match(r"title\s*:?\s*(.+)$", line)
        if m:
            d.title = m.group(1)
            continue
        if line == "autonumber" or line.startswith("autonumber "):
            d.numbers = True
            continue
        m = re.match(r"(.+?)\s*(<<-?->>|--?(?:>>|>|x|\)))\s*([+-]?)\s*([^:]+?)\s*(?::\s*(.*))?$", line)
        if m and not re.match(r"note\s+(?:over|(?:left|right)\s+of)\s[^:]*:", line, re.I):      # A note may have an arrow in its words
            sign = m.group(2)
            ends += [n] * (sign[-1] == "x")
            link = Link(d.box(m.group(1), n), d.box(m.group(4), n), " ".join(plain(m.group(5) or "").split()), "--" in sign, (sign[0] == "<", True), n)
            d.links.append(link)
            d.steps.append(("message", link))
            continue
        if re.match(r"rect\b", line):
            d.steps.append(("open", "", ""))
        elif re.match(r"box\b", line):
            d.steps.append(("open", None, ""))
            styles += 1
        elif not sequence_line(d, line, n):
            if STYLE.match(line):
                styles += 1
            else:
                d.skipped.append((n, line))
    looks(d, styles, ends)


def mermaid_data(d, rows):
    d.kind, current, styles = "data", None, 0
    ends = {"|o": "01", "o|": "01", "||": "1", "}o": "0n", "o{": "0n", "}|": "1n", "|{": "1n"}
    name = r"(\"[^\"]+\"|[\w.-]+)(?:\s*\[\s*\"?([^\]\"]+)\"?\s*\])?"
    for n, raw in rows[1:]:
        line = raw.strip()
        if current:
            if line == "}":
                current = None
                continue
            m = re.match(r"([\w()\[\],.-]+)\s+([\w.-]+)\s*((?:PK|FK|UK)(?:\s*,\s*(?:PK|FK|UK))*)?\s*(?:\"([^\"]*)\")?$", line)
            if m:
                current.fields.append([m.group(2), re.findall(r"\w+", m.group(3) or ""), m.group(1)])
            else:
                d.skipped.append((n, line))
            continue
        m = re.match(name + r"\s*(\|o|\|\||\}o|\}\|)(--|\.\.)(o\||\|\||o\{|\|\{)\s*" + name + r"\s*(?::\s*(.*))?$", line)
        if m:
            pair = []
            for key, label in ((m.group(1), m.group(2)), (m.group(6), m.group(7))):
                pair.append(d.box(key.strip('"'), n))
                if label:
                    d.boxes[pair[-1]].name = label.strip()
            link = Link(*pair, " ".join(plain((m.group(8) or "").strip().strip('"')).split()), m.group(4) == "..", (False, False), n)
            link.ends = ends[m.group(3)], ends[m.group(5)]
            d.links.append(link)
            continue
        m = re.match(name + r"\s*(\{)?\s*(\})?$", line)
        if m and not STYLE.match(line):
            current = d.boxes[d.box(m.group(1).strip('"'), n)]
            if m.group(2):
                current.name = m.group(2).strip()
            if not m.group(3) or m.group(4):
                current = None
            continue
        if STYLE.match(line):
            styles += 1
        else:
            d.skipped.append((n, line))
    looks(d, styles)


def mermaid_office(d, rows):
    import draw_office
    draw_office.mermaid(d, rows)


def mermaid_state(d, rows):
    d.kind, stack, styles, skip = "state", [], 0, False
    for n, line in statements(rows[1:]):
        if skip:
            skip = line != "end note"
            continue
        before = set(d.boxes)
        m = re.match(r"state\s+\"([^\"]+)\"\s+as\s+([\w.-]+)\s*(\{)?$", line) or re.match(r"state\s+()([\w.-]+)\s*(\{|<<\w+>>)$", line)
        if m and m.group(3) == "{":
            d.groups.append([m.group(1) or m.group(2), [], m.group(2).casefold()])
            if stack:
                stack[-1][1].append((d.groups[-1][2], n))
            stack.append(d.groups[-1])
            continue
        if m:
            box = d.boxes[d.box(m.group(2), n)]
            box.name = m.group(1) or box.name
            box.shape = "decision" if m.group(3) == "<<choice>>" else box.shape
        elif line == "}" and stack:
            stack.pop()
            continue
        elif re.match(r"note\b", line):
            d.skipped.append((n, line))
            skip = ":" not in line
            continue
        elif re.match(r"direction\s+\w+$", line) and not stack:
            d.right = line.split()[1].upper() in ("LR", "RL")
            continue
        else:
            m = re.match(r"(\[\*\]|[\w.-]+)(?:<<\w+>>)?(?::::\w+)?\s*-->\s*(\[\*\]|[\w.-]+)(?::::\w+)?\s*(?::\s*(.*))?$", line)
            named = re.match(r"([\w.-]+)\s*:\s*(.+)$", line)
            if m:
                scope = stack[-1][2] if stack else ""
                a, b = [d.box(f"[*]{kind}{scope}" if x == "[*]" else x, n) for x, kind in ((m.group(1), "start"), (m.group(2), "end"))]
                for key, x, kind in ((a, m.group(1), "start"), (b, m.group(2), "end")):
                    if x == "[*]":
                        d.boxes[key].shape = kind
                d.links.append(Link(a, b, " ".join(plain(m.group(3) or "").split()), line=n))
            elif named:
                box = d.boxes[d.box(named.group(1), n)]
                box.name, box.more = (named.group(2), []) if box.name == named.group(1) else (box.name, box.more + [named.group(2)])
            elif re.fullmatch(r"[\w.-]+", line):
                d.box(line, n)
            elif STYLE.match(line):
                styles += 1
            else:
                d.skipped.append((n, line))
        if stack:
            stack[-1][1] += [(k, n) for k in d.boxes if k not in before]
    looks(d, styles)


# ---------- the whole ----------

def finish(d):
    """Join what belongs together and refuse what cannot be drawn rightly."""
    if d.kind in OFFICE:
        import draw_office
        return draw_office.settle(d)
    if d.kind == "tree" and any(x.text for x in d.links):
        d.kind = "flow"
        d.notes.append("a tree with words at its lines is drawn as a flow")
        for link in d.links:
            link.heads = (False, True)
    if d.kind in ("flow", "state"):
        for link in d.links:                     # [*] is the start where a line leaves it, and the end where one arrives
            for end, kind in (("a", "start"), ("b", "end")):
                if getattr(link, end) == "[*]":
                    key = d.box("[*]" + kind, link.line)
                    d.boxes[key].shape = kind
                    setattr(link, end, key)
        d.boxes.pop("[*]", None)
    names, open_groups = {}, []
    for k, group in enumerate(d.groups):
        names[group[0].casefold()] = k
        if len(group) > 2:
            names[group[2]] = k
    parent = {}
    for k, group in enumerate(d.groups):
        for text, line in group[1]:
            low = " ".join(text.split()).strip('"').casefold()
            if low in names and names[low] != k and low not in d.known:
                child = names[low]
            elif text in d.boxes:
                child = text
            else:
                child = reference(d, text, line)
            if child in parent and parent[child] != k:
                other = d.groups[parent[child]][0]
                raise Trouble(f"line {line}: {text!r} stands in two groups, {other!r} and {group[0]!r}")
            parent[child] = k
    for k in range(len(d.groups)):
        seen, at = {k}, parent.get(k)
        while at is not None:
            if at in seen:
                raise Trouble(f"the groups {d.groups[k][0]!r} and {d.groups[at][0]!r} stand in each other")
            seen.add(at)
            at = parent.get(at)
    d.parent = parent
    for link in d.links:
        for end in (link.a, link.b):
            if end.casefold() in names and end not in parent and not d.boxes[end].more:
                raise Trouble(f"line {link.line}: {end!r} is a group. Lead the connection to a box in it")
    for box in d.boxes.values():
        if d.kind == "flow" and not box.shape and box.name.endswith("?") and sum(x.a in d.boxes and d.boxes[x.a] is box for x in d.links) > 1:
            box.shape = "decision"
        box.shape = box.shape or "box"
    if d.kind == "data":
        merge_keys(d)
    if not (d.boxes or d.rows or d.events or d.skipped):
        raise Trouble("nothing to draw was found in this text")


def merge_keys(d):
    """A key named in the table and again on a line of its own is one connection. The line of its own says more about it."""
    kept = {}
    for link in d.links:
        for box, field, k in ((link.a, link.fields[0], 0), (link.b, link.fields[1], 1)):
            if field and d.boxes[box].fields and field not in [f[0] for f in d.boxes[box].fields]:
                raise Trouble(f"line {link.line}: the table {box!r} has no field {field!r}")
        key = (link.a, link.b, link.fields) if None not in link.fields else (link.a, link.b, link.fields, link.line)
        kept[key] = link
    d.links = list(kept.values())
