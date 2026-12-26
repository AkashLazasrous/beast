"""Measures text, chooses colours and writes the SVG."""
import hashlib
import math
import re
import unicodedata

import draw_place as place

# Widths of the letters from space to ~ in hundredths of the font size: for each letter the widest of the usual system fonts (Arial, Inter, Roboto, Open Sans)
WIDTHS = ("2829476564987330363655662946294163576162656162576262293066666656996967737367617874285767579075786778"
          "726765746999686863364136575633566157615837616125255525936160616141533661568255565543554368")
WIDE = re.compile("[\u1100-\u11ff\u2e80-\ua4cf\uac00-\ud7a3\uf900-\ufaff\ufe30-\ufe6f\uff00-\uff60\uffe0-\uffe6\U00020000-\U0003ffff]")
RIGHT_TO_LEFT = re.compile("[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufeff]")
FONT = "system-ui, -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif"
FONT_WIDE = "system-ui, -apple-system, 'Segoe UI', Roboto, 'Hiragino Sans', 'Yu Gothic', 'Microsoft YaHei', 'Malgun Gothic', 'Noto Sans CJK SC', Arial, sans-serif"
NAME, MORE, SMALL = 14, 12.5, 12.5      # sizes of the first line of a box, of the lines below it, and of labels
MARGIN = 32


def letter(c):
    n = ord(c)
    if 32 <= n < 127:
        return int(WIDTHS[2 * n - 64:2 * n - 62])
    kind = unicodedata.category(c)
    if kind in ("Mn", "Me", "Cf", "Cc"):
        return 0
    base = unicodedata.normalize("NFD", c)[0]
    if base != c and ord(base) < 127:
        return letter(base)
    if n >= 0x1F000:
        return 137
    if WIDE.match(c) or unicodedata.east_asian_width(c) in "WF":
        return 101
    if 0x900 <= n < 0x1000 or 0x1780 <= n < 0x1800:      # the scripts of South and South East Asia vary a lot
        return 105 if kind == "Lo" else 70
    return {"Lu": 88, "Ll": 70, "Lo": 72}.get(kind, 60 if n < 0x2010 or 0x2018 <= n <= 0x2022 else 102)


def width(text, size=NAME, bold=False):
    """The most room that a text can need in any usual system font."""
    return sum(map(letter, text)) * size * (.0112 if bold else .0106)


def wrap(text, limit, size=NAME, bold=False, most=0):
    """Lines of about the same length that fit into `limit`, or into `most` if a single word needs it. Longer words are cut, best behind a sign such as - or /."""
    if most > limit and not WIDE.search(text):
        limit = max([limit] + [min(most, math.ceil(width(w, size, bold)) + 1) for w in text.split()])
    words = []
    for word in text.split():
        parts = re.findall(f"{WIDE.pattern}[\u3001\u3002\uff0c\uff0e\u300d\uff09]?|[^\u1100-\u11ff\u2e80-\ua4cf\uac00-\ud7a3\uf900-\ufaff]+",
                           word) if WIDE.search(word) else [word]
        for k, part in enumerate(parts):
            glue = k > 0
            while width(part, size, bold) > limit and len(part) > 1:
                cut, used = 0, 0.0
                while used <= limit:
                    used += width(part[cut], size, bold)
                    cut += 1
                cut = max(cut - 1, 1)
                soft = max((m.end() for m in re.finditer(r"[-/_.,:;)\\]|(?<=[a-z])(?=[A-Z])", part[:cut])), default=0)
                cut = soft if soft > cut // 3 else cut
                words.append((part[:cut], glue))
                part, glue = part[cut:], True
            words.append((part, glue))

    def fill(room):
        lines = [""]
        for word, glue in words:
            more = lines[-1] + ("" if glue or not lines[-1] else " ") + word
            if lines[-1] and width(more, size, bold) > room:
                lines.append(word)
            else:
                lines[-1] = more
        return lines
    lines = fill(limit)
    if len(lines) > 1:
        low, high = limit / 3, limit
        for _ in range(7):
            middle = (low + high) / 2
            low, high = (low, middle) if len(fill(middle)) == len(lines) and all(width(x, size, bold) <= middle for x in fill(middle)) else (middle, high)
        lines = fill(high)
    return lines


# ---------- colours ----------

def rgb(colour):
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


def mix(a, b, part):
    return "#" + "".join(f"{round(x + (y - x) * part):02x}" for x, y in zip(rgb(a), rgb(b)))


def light(colour):
    parts = [c / 255 for c in rgb(colour)]
    r, g, b = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in parts]
    return .2126 * r + .7152 * g + .0722 * b


def contrast(a, b):
    x, y = sorted((light(a), light(b)))
    return (y + .05) / (x + .05)


def palette(accent, dark):
    c = {"paper": "#14181f", "ink": "#e9edf3", "soft": "#aeb8c6", "line": "#93a0b3", "box": "#1f2630", "edge": "#66758b", "frame": "#1a1f28",
         "fringe": "#323c4a", "hem": "#4c596b"} if dark else \
        {"paper": "#ffffff", "ink": "#1b2330", "soft": "#526071", "line": "#66758a", "box": "#ffffff", "edge": "#7f8da0", "frame": "#f4f6f9", "fringe": "#dce2ea", "hem": "#a3afbe"}
    to = "#ffffff" if dark else "#000000"
    while contrast(accent, c["box"]) < 5 or contrast(accent, c["frame"]) < 5:
        accent = mix(accent, to, .06)
    c["accent"], c["tint"] = accent, mix(c["paper"], accent, .17 if dark else .09)
    c["rim"] = next(x for x in (mix(c["tint"], accent, part / 20) for part in range(11, 21)) if contrast(x, c["paper"]) >= 3)
    c["on"] = max(("#ffffff", "#14181f"), key=lambda x: contrast(x, accent))
    return c


# role: (fill, stroke). Only these colours occur in a drawing
ROLES = {"paper": ("paper", None), "ink": ("ink", None), "soft": ("soft", None), "head": ("line", None), "line": (None, "line"), "box": ("box", "edge"),
         "lid": (None, "edge"), "frame": ("frame", "hem"),
         "rule": (None, "fringe"), "choice": ("tint", "rim"), "main": ("accent", "accent"), "on": ("on", None), "accent": ("accent", None), "tint": ("tint", None),
         "mark": (None, "accent"), "zone": ("accent", "rim"),
         "dot": ("ink", None), "ring": ("paper", "ink"), "deep": (None, "ink")}


class Sheet:
    """Collects the parts of a drawing and writes them as one file."""

    def __init__(self, title, about, theme, accent):
        self.title, self.about, self.theme = title, about, theme
        self.colours = {"light": palette(accent, False), "dark": palette(accent, True)}
        self.parts, self.used, self.wide, self.right, self.bottom = [], [], False, 0, 0

    def look(self, role):
        if role not in self.used:
            self.used.append(role)
        fill, stroke = ROLES[role]
        c = self.colours["dark" if self.theme == "dark" else "light"]
        return f'class="{role}" fill="{c[fill] if fill else "none"}"' + (f' stroke="{c[stroke]}"' if stroke else "")

    def add(self, text):
        self.parts.append(text)

    def rect(self, x, y, w, h, role, radius=8, more=""):
        self.add(f'<rect x="{num(x)}" y="{num(y)}" width="{num(w)}" height="{num(h)}" rx="{num(radius)}" {self.look(role)}{more}/>')

    def path(self, d, role, more=' stroke-width="1.5"'):
        self.add(f'<path d="{d}" {self.look(role)}{more}/>')

    def text(self, lines, x, y, role="ink", size=NAME, bold=False, anchor="middle", step=None):
        """Lines of text. `y` is the base line of the first."""
        step = step or round(size * 1.3)
        turned = any(RIGHT_TO_LEFT.search(line) for line in lines)
        self.wide = self.wide or any(WIDE.search(line) for line in lines)
        if turned and anchor != "middle":
            anchor = {"start": "end", "end": "start"}[anchor]
        looks = self.look(role) + (f' font-size="{num(size)}"' if size != NAME else "") + (' font-weight="600"' if bold else "") + (f' text-anchor="{anchor}"'
                if anchor != "start" else "")
        looks += ' direction="rtl"' if turned else ""
        spans = "".join(f'<tspan x="{num(x)}" y="{num(y + k * step)}">{escape(line)}</tspan>' for k, line in enumerate(lines))
        self.add(f"<text {looks}>{spans}</text>" if len(lines) > 1 else f'<text x="{num(x)}" y="{num(y)}" {looks}>{escape(lines[0])}</text>')

    def finish(self, w, h, spoken):
        """The complete SVG. Names and styles start with a sign made from the content, so that two drawings on one page do not disturb each other."""
        head, top = [], MARGIN
        if self.title or self.about:
            body, self.parts = self.parts, []
            room = max(w - 2 * MARGIN, 360)
            names = wrap(self.title, room, 20, True) if self.title else []
            abouts = wrap(self.about, min(room, 760), 14) if self.about else []
            if names:
                self.text(names, MARGIN, top + 18, "ink", 20, True, "start", 26)
                top += 26 * len(names)
                w = max(w, max(width(x, 20, True) for x in names) + 2 * MARGIN)
            if abouts:
                self.text(abouts, MARGIN, top + 15, "soft", 14, False, "start", 20)
                top += 20 * len(abouts) + 4
                w = max(w, max(width(x, 14) for x in abouts) + 2 * MARGIN)
            head, self.parts, top = self.parts, body, top + 18
        w, h = math.ceil(w), math.ceil(h + top)
        body = head + [f'<g transform="translate({num((w - self.right) / 2 if self.right else 0)} {num(top)})">'] + self.parts + ["</g>"]
        paper = f'<rect width="{w}" height="{h}" {self.look("paper")}/>'
        sign = "d" + hashlib.sha256("\n".join([self.title, *body]).encode("utf-8", "replace")).hexdigest()[:8]
        style = ""
        if self.theme == "auto":
            c = self.colours["dark"]
            rules = "".join(f"#{sign} .{r}{{" + (f"fill:{c[ROLES[r][0]]}" if ROLES[r][0] else "") + (";" if all(ROLES[r]) else "") + (f"stroke:{c[ROLES[r][1]]}"
                    if ROLES[r][1] else "") + "}" for r in self.used)
            style = f"<style>@media (prefers-color-scheme:dark){{{rules}}}</style>\n"
        font = FONT_WIDE if self.wide else FONT
        return (f'<svg xmlns="http://www.w3.org/2000/svg" id="{sign}" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-labelledby="{sign}-t {sign}-d" '
                f'font-family="{font}" font-size="{NAME}">\n'
                f'<title id="{sign}-t">{escape(self.title or "Drawing")}</title>\n<desc id="{sign}-d">{escape(spoken)}</desc>\n{style}{paper}\n'
                + "\n".join(body) + "\n</svg>\n"), w, h


def num(x):
    return f"{x:.1f}".rstrip("0").rstrip(".") if x % 1 else str(int(x))


def escape(text):
    text = re.sub("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff\u202a-\u202e\u2066-\u2069]", "", str(text))
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


# ---------- boxes ----------

def inner(box, limit, bold=True):
    """Lines of a box: its name, and below it the smaller lines."""
    return wrap(box.name, limit, NAME, bold), [line for more in box.more for line in wrap(more, limit, MORE)], bold


def measure(boxes):
    """One width for all boxes, as small as the texts allow, and the lines and size of each box."""
    strong = any(b.more for b in boxes.values())      # names are bold where boxes have smaller lines, in all boxes or in none
    words = lambda b: max([width(w, NAME, strong) for w in re.findall(r"\S+", b.name)] + [width(w, MORE) for m in b.more for w in m.split()] + [0])
    plain = [b for b in boxes.values() if b.shape not in ("start", "end") and not b.fields]
    general = 132
    for general in (132, 148, 164, 180, 196, 212):
        lines = [sum(map(len, inner(b, general - 28, strong)[:2])) for b in plain]
        if not lines or max(lines) <= 3 and sum(lines) <= 1.7 * len(lines):
            break
    sharp = [b for b in plain if b.shape == "decision"]
    kind_of_choice = "decision" if all(len(wrap(b.name, general * .62)) <= 2 and not b.more and words(b) <= general * .62 for b in sharp) else "hexagon"
    texts, sizes, shapes = {}, {}, {}
    for key, b in boxes.items():
        shapes[key] = kind_of_choice if b.shape == "decision" else b.shape
        if b.shape in ("start", "end"):
            texts[key], sizes[key] = ([], [], False), (20, 20)
            continue
        if b.fields:
            tags = max(width(" ".join(f[1]), 12, True) for f in b.fields)
            types = max(width(f[2], 12) for f in b.fields)
            wide = max([width(b.name, NAME, True) + 28] + [width(f[0]) for f in b.fields] + [168]) if not types else 0
            wide = max(wide, max(width(f[0]) for f in b.fields) + types + tags + 28 + 14 * bool(types) + 14 * bool(tags), width(b.name, NAME, True) + 28, 168)
            texts[key], sizes[key] = ([b.name], [], True), (math.ceil(wide / 2) * 2, place.TABLE_HEAD + place.TABLE_ROW * len(b.fields) + 6)
            continue
        side = {"hexagon": 2 * place.NOTCH + 12, "queue": 28 + 2 * place.DISH, "round": 36}.get(shapes[key], 28)
        wide = general if shapes[key] not in ("hexagon", "queue", "decision") else general + 16
        if shapes[key] == "decision":
            lines = wrap(b.name, general * .62)
            texts[key], sizes[key] = (lines, [], False), (wide, 64 if len(lines) == 1 else 84)
            continue
        wide = max(wide, min(math.ceil(words(b) + side), 340))
        first, more, bold = inner(b, wide - side, strong)
        texts[key] = (first, more, bold)
        sizes[key] = (wide, 26 + 18 * len(first) + (16 * len(more) + 2 if more else 0) + (place.DISH + 2 if b.shape == "database" else 0))
    return texts, sizes, shapes


def paint_box(s, box, shape, rect, text, main):
    x, y, w, h = rect
    role, d = "main" if main else "choice" if shape in ("decision", "hexagon") else "box", place.DISH
    line = ' stroke-width="1.25"'
    if shape == "start":
        s.add(f'<circle cx="{num(x + w / 2)}" cy="{num(y + h / 2)}" r="{num(w / 2)}" {s.look("dot")}/>')
        return
    if shape == "end":
        s.add(f'<circle cx="{num(x + w / 2)}" cy="{num(y + h / 2)}" r="{num(w / 2 - .75)}" {s.look("ring")} stroke-width="1.5"/>')
        s.add(f'<circle cx="{num(x + w / 2)}" cy="{num(y + h / 2)}" r="{num(w / 2 - 4.5)}" {s.look("dot")}/>')
        return
    if shape in ("decision", "hexagon"):
        n = place.NOTCH
        spots = [(x + w / 2, y), (x + w, y + h / 2), (x + w / 2, y + h), (x, y + h / 2)] if shape == "decision" else [(x + n, y), (x + w - n, y), (x + w, y + h / 2),
                (x + w - n, y + h), (x + n, y + h), (x, y + h / 2)]
        s.add(f'<polygon points="{" ".join(num(a) + "," + num(b) for a, b in spots)}" {s.look(role)}{line} stroke-linejoin="round"/>')
    elif shape == "database":
        s.path(f"M{num(x)} {num(y + d)}a{num(w / 2)} {d} 0 0 1 {num(w)} 0v{num(h - 2 * d)}a{num(w / 2)} {d} 0 0 1 {num(-w)} 0z", role, line)
        s.path(f"M{num(x)} {num(y + d)}a{num(w / 2)} {d} 0 0 0 {num(w)} 0", "lid", line)
    elif shape == "queue":
        s.path(f"M{num(x + d)} {num(y)}h{num(w - 2 * d)}a{d} {num(h / 2)} 0 0 1 0 {num(h)}h{num(2 * d - w)}a{d} {num(h / 2)} 0 0 1 0 {num(-h)}z", role, line)
        s.path(f"M{num(x + w - d)} {num(y)}a{d} {num(h / 2)} 0 0 0 0 {num(h)}", "lid", line)
    else:
        s.rect(x, y, w, h, role, h / 2 if shape == "round" else 8, line + (' stroke-dasharray="5 4"' if shape == "external" else ""))
    if box.fields:
        paint_fields(s, box, x, y, w)
        return
    first, more, bold = text
    tall = 18 * len(first) + (16 * len(more) + 2 if more else 0)
    middle = x + w / 2 - (d / 2 if shape == "queue" else 0)
    top = y + h / 2 - tall / 2 + (d / 2 + 1 if shape == "database" else 0)
    s.text(first, middle, top + 13.8, "on" if main else "ink", NAME, bold, step=18)
    if more:
        s.text(more, middle, top + 18 * len(first) + 14, "on" if main else "soft", MORE, step=16)


def paint_fields(s, box, x, y, w):
    s.path(f"M{num(x)} {num(y + place.TABLE_HEAD)}h{num(w)}", "lid", ' stroke-width="1.25"')
    s.text([box.name], x + 14, y + 22, "ink", NAME, True, "start")
    for k, (name, tags, kind) in enumerate(box.fields):
        base = y + place.TABLE_HEAD + (k + .5) * place.TABLE_ROW + 5
        s.text([name], x + 14, base, anchor="start")
        if tags:
            s.text([" ".join(tags)], x + w - 14, base, "accent" if "PK" in tags else "soft", 12, True, "end")
        if kind:
            s.text([kind], x + w - 14 - (width(" ".join(tags), 12, True) + 10 if tags else 0), base, "soft", 12, anchor="end")


# ---------- lines ----------

def paint_line(s, points, heads, dash=False, ends=None, role="line"):
    """A line with round corners. Arrow heads are plain shapes, because some programs do not draw markers."""
    points, tips = [tuple(p) for p in points], []
    for k, (tip, before) in enumerate(((points[0], points[1]), (points[-1], points[-2]))):
        long = math.hypot(tip[0] - before[0], tip[1] - before[1]) or 1
        ux, uy = (tip[0] - before[0]) / long, (tip[1] - before[1]) / long
        at = lambda back, side: (tip[0] - ux * back - uy * side, tip[1] - uy * back + ux * side)
        if heads[k]:
            tips.append("M" + "L".join(num(a) + " " + num(b) for a, b in (tip, at(9, 4.2), at(9, -4.2))) + "z")
            points[0 if k == 0 else -1] = at(4, 0)
        if ends and ends[k]:
            tips += foot(ends[k], at)
    d = f"M{num(points[0][0])} {num(points[0][1])}"
    for before, p, after in zip(points, points[1:], points[2:]):
        a, b = math.dist(before, p), math.dist(p, after)
        r = min(10, a / 2, b / 2)
        if r < 1:
            d += f"L{num(p[0])} {num(p[1])}"
            continue
        x1, y1 = p[0] + (before[0] - p[0]) * r / a, p[1] + (before[1] - p[1]) * r / a
        x2, y2 = p[0] + (after[0] - p[0]) * r / b, p[1] + (after[1] - p[1]) * r / b
        d += f"L{num(x1)} {num(y1)}Q{num(p[0])} {num(p[1])} {num(x2)} {num(y2)}"
    d += f"L{num(points[-1][0])} {num(points[-1][1])}"
    s.path(d, role, ' stroke-width="1.5"' + (' stroke-dasharray="6 4"' if dash else ""))
    for tip in tips:
        s.path(tip, "head" if tip.endswith("z") and role == "line" else "accent" if tip.endswith("z") else role, "" if tip.endswith("z") else ' stroke-width="1.5"')


def foot(kind, at):
    """The signs of a data model at the end of a line: three toes for many, a bar for one, a ring for none."""
    p = lambda back, side: "{} {}".format(*map(num, at(back, side)))
    out = []
    if kind.endswith("n"):
        out.append(f"M{p(0, 6)}L{p(11, 0)}L{p(0, -6)}")
        if kind == "1n":
            out.append(f"M{p(15, 6)}L{p(15, -6)}")
    else:
        out.append(f"M{p(8, 6)}L{p(8, -6)}")
    if kind[0] == "0":
        x, y = at(16 if kind == "0n" else 14, 0)
        out.append(f"M{num(x - 4)} {num(y)}a4 4 0 1 0 8 0a4 4 0 1 0 -8 0")
    return out


# ---------- the kinds with boxes and lines ----------

def paint_graph(d, s, room=1.0):
    texts, sizes, shapes = measure(d.boxes)
    links = [(x.a, x.b) for x in d.links]
    rows = {k: len(b.fields) for k, b in d.boxes.items() if b.fields}
    if d.kind == "data":
        for k in d.boxes:
            rows.setdefault(k, 0)
    fields = [tuple((next((i for i, f in enumerate(d.boxes[box].fields, 1) if f[0] == field), 0) if field else 0) for box,
                    field in ((x.a, x.fields[0]), (x.b, x.fields[1]))) for x in d.links]
    lines = [wrap(x.text, 132, SMALL, False, 260) if x.text else [] for x in d.links]
    labels = [(max(width(t, SMALL) for t in ls), 15 * len(ls) - 2) if ls else None for ls in lines]
    parent = {k: d.parent.get(k) for k in d.boxes}
    parent.update({g: d.parent.get(g) for g in range(len(d.groups))})
    names = {g: (width(d.groups[g][0], SMALL, True), 13) for g in range(len(d.groups))}
    order = {k: n for n, k in enumerate(d.boxes)}
    met, back = {}, set()
    for n, (a, b) in enumerate(links):
        if b in met and met[b] < met.get(a, 1e9) and a != b:
            back.add(n)
        met.setdefault(a, len(met))
        met.setdefault(b, len(met))
    both = {n for n, x in enumerate(d.links) if all(x.heads)}
    plan = place.best(d.boxes, links, parent, shapes, sizes, rows, fields, labels, names, back, both, d.right,
                      {way: tuple(round(g * room) for g in gaps) for way, gaps in (((True, (96, 44)), (False, (96, 44))) if d.kind == "data"
                              else ((True, (68, 38)), (False, (56, 52))))})
    x0, y0, x1, y1 = plan.edge
    for x, y, w, h, _ in plan.labels.values():
        x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x + w), max(y1, y + h)
    s.add(f'<g transform="translate({num(MARGIN - x0)} {num(-y0)})">')
    depth = lambda g: 0 if parent.get(g) is None else 1 + depth(parent[g])
    for g in sorted(plan.frames, key=depth):
        x, y, w, h = plan.frames[g]
        s.rect(x, y, w, h, "frame", 12)
    for g, (x, y, w, h) in plan.names.items():
        s.text([d.groups[g][0]], x, y + 11, "soft", SMALL, True, "start")
    for n, link in enumerate(d.links):
        paint_line(s, plan.lines[n], link.heads, link.dash, link.ends)
    for k, box in d.boxes.items():
        paint_box(s, box, shapes[k], plan.boxes[k], texts[k], box.main)
    for n, (x, y, w, h, side) in plan.labels.items():
        s.text(lines[n], x + {"start": 0, "middle": w / 2, "end": w}[side], y + 11, "soft", SMALL, anchor=side, step=15)
    s.add("</g>")
    s.right = x1 - x0 + 2 * MARGIN
    return s.right, y1 - y0 + MARGIN, plan


# ---------- sequence ----------

def paint_sequence(d, s):
    keys, high = list(d.boxes), 0
    at = {k: n for n, k in enumerate(keys)}
    heads = {}
    for k in keys:
        box = d.boxes[k]
        first, more = wrap(box.name, 150, NAME, True, 280), [line for m in box.more for line in wrap(m, 150, MORE, False, 280)]
        heads[k] = (first, more)
        high = max(high, 24 + 18 * len(first) + (16 * len(more) + 2 if more else 0))
    wide = [max(104, max([width(x, NAME, True) for x in heads[k][0]] + [width(x, MORE) for x in heads[k][1]]) + 32) for k in keys]
    gaps, right, steps, number, inside = [(a + b) / 2 + 24 for a, b in zip(wide, wide[1:])], wide[-1] / 2, [], 0, []

    def claim(spot, need):
        """The space to the right of a life line has to be this wide."""
        nonlocal right
        if spot < len(gaps):
            gaps[spot] = max(gaps[spot], need)
        else:
            right = max(right, need)
    for k, step in enumerate(d.steps):           # every label gets the gap beside its sender, so that no life line runs through it
        if step[0] == "message":
            link, i, j = step[1], at[step[1].a], at[step[1].b]
            number += 1
            mark = f"{number}" if d.numbers else ""
            extra = width(mark, SMALL, True) + 6 if mark else 0
            lines = wrap(link.text, 168 if i == j else 196, SMALL, False, 280) if link.text else []
            room = max([width(x, SMALL) for x in lines] or [0]) + extra
            claim(i if j >= i else i - 1, room + (62 if i == j else 28))
            steps.append(("message", link, lines, mark, extra, room, i, j))
        elif step[0] == "note":
            spots = sorted(at[k] for k in step[1])
            steps.append(("note", spots[0], spots[-1], wrap(step[2], 180 if spots[0] == spots[-1] else 260, SMALL)))
        elif step[0] in ("open", "else"):
            if step[0] == "open":                # the life lines that a block spans: those of the messages up to its end
                depth, used = 0, []
                for s2 in d.steps[k:]:
                    depth += (s2[0] == "open") - (s2[0] == "close")
                    used += [at[s2[1].a], at[s2[1].b]] if s2[0] == "message" else [at[x] for x in s2[1]] if s2[0] == "note" else []
                    if not depth:
                        break
                inside.append((min(used, default=0), max(used, default=-1)))
            if not inside:
                raise ValueError(f"`{step[1]}` stands outside a block")
            if step[2]:
                claim(inside[-1][0], min(width(step[2], SMALL, True), 170) + 24)
            steps.append((step[0], step[1], step[2], *inside[-1]))
        else:
            if step[0] == "close" and not inside:
                raise ValueError("there is one `end` too many")
            inside = inside[:-1] if step[0] == "close" else inside
            steps.append(step)
    if inside:
        raise ValueError("a block such as `loop` or `alt` has no `end`")
    middle = [max(wide[0] / 2, 72 if any(x[0] == "open" for x in steps) else 0)]
    for g in gaps:
        middle.append(middle[-1] + (max(g, max(gaps) if max(gaps) < 1.35 * min(gaps) else g)))
    full = middle[-1] + right
    y, cuts, blocks, stack, later, ends = high + 26, [], [], [], [], [0, full]
    for step in steps:
        if step[0] == "message":
            _, link, lines, mark, extra, room, i, j = step
            tall = 15 * len(lines)
            if i == j:
                x, top = middle[i], y + max(0, (tall - 26) / 2)
                later.append(("line", [(x, top), (x + 34, top), (x + 34, top + 26), (x, top + 26)], link))
                later.append(("label", lines, mark, x + 44 + extra, top + 13 - tall / 2 + 11.5, "start"))
                for b in stack:
                    b[6] = max(b[6], x + 54 + room)
                y = max(y + tall, top + 26) + 24
                continue
            way = 1 if j > i else -1
            line = y + tall + (6 if lines else 0)
            later.append(("line", [(middle[i], line), (middle[j], line)], link))
            near = middle[i], middle[i + way]
            later.append(("label", lines, mark, (near[0] + near[1]) / 2 - (room - extra) / 2 + extra / 2 if mark else (near[0] + near[1]) / 2, y + 10.5, "start" if mark
                          else "middle"))
            y = line + 26
        elif step[0] == "gap":
            lines = wrap(step[1], max((stack[-1][6] - stack[-1][5] if stack else full) - 60, 90), SMALL) if step[1] else [""]
            tall = 15 * len(lines) + 20
            cuts.append((y - 4, y - 4 + tall))
            if step[1]:
                low, end = (stack[-1][5], stack[-1][6]) if stack else (0, full)
                half = max(width(x, SMALL) for x in lines) / 2 + 14
                later.append(("label", lines, "", (low + end) / 2, y - 4 + tall / 2 - 7.5 * len(lines) + 11, "middle"))
                for a, b in ((low, (low + end) / 2 - half), ((low + end) / 2 + half, end)):
                    if b - a > 20:
                        later.append(("rule", a, b, y - 4 + tall / 2))
            y += tall + 14
        elif step[0] == "note":
            _, i, j, lines = step
            half = max(width(x, SMALL) for x in lines) / 2 + 14
            x0, x1 = min(middle[i] - 40, (middle[i] + middle[j]) / 2 - half), max(middle[j] + 40, (middle[i] + middle[j]) / 2 + half)
            later.append(("note", x0, y - 4, x1 - x0, 15 * len(lines) + 16, lines))
            for b in stack:                      # a block reaches around everything in it
                b[5:] = min(b[5], x0 - 10), max(b[6], x1 + 10)
            ends = [min(ends[0], x0), max(ends[1], x1)]
            y += 15 * len(lines) + 32
        elif step[0] in ("open", "else"):
            _, kind, words, i, j = step
            lines = wrap(words, (middle[i + 1] - middle[i] if i + 1 < len(keys) else right) - 24, SMALL, True) if words else []
            if step[0] == "open":
                deep = 6 * len(stack)
                stack.append([y - 2, kind, i, j, [(y - 2, lines)], middle[i] - 62 + deep, middle[j] + (62 - deep if j < len(keys) - 1 else max(right - deep, 62))])
            else:
                stack[-1][4].append((y, lines))
            for b in stack:
                b[6] = max([b[6]] + [middle[i] + 20 + width(x, SMALL, True) for x in lines])
            y += 32 + 15 * max(len(lines) - 1, 0) if kind else 0
        else:
            block = stack.pop()
            if block[1] and block[3] >= 0:
                blocks.append((*block, y - 4, len(stack)))
                ends = [min(ends[0], block[5]), max(ends[1], block[6])]
                y += 16
    s.add(f'<g transform="translate({num(MARGIN - ends[0])} 0)">')
    for top, kind, i, j, parts, x0, x1, low, _ in sorted(blocks, key=lambda b: b[8]):
        s.rect(x0, top, x1 - x0, low - top, "frame", 8)
        s.text([kind], x0 + 10, top + 18, "accent", SMALL, True, "start")
        for at_y, lines in parts:
            if at_y != top:
                s.path(f"M{num(x0)} {num(at_y - 2)}H{num(x1)}", "rule", ' stroke-width="1.25" stroke-dasharray="5 4"')
            if lines:
                s.text(lines, middle[i] + 10, at_y + 18, "soft", SMALL, True, "start", 15)
    for k, x in zip(keys, middle):
        top = high
        for a, b in cuts + [(y, y)]:
            if a > top:
                s.path(f"M{num(x)} {num(top)}V{num(a)}", "lid", ' stroke-width="1.25"')
            top = b
    for part in later:
        if part[0] == "line":
            paint_line(s, part[1], part[2].heads, part[2].dash)
        elif part[0] == "label" and part[1]:
            _, lines, mark, x, base, anchor = part
            s.text(lines, x, base, "soft", SMALL, anchor=anchor, step=15)
            if mark:
                s.text([mark], x - 6, base, "accent", SMALL, True, "end")
        elif part[0] == "rule":
            s.path(f"M{num(part[1])} {num(part[3])}H{num(part[2])}", "rule", ' stroke-width="1.25"')
        elif part[0] == "note":
            _, x, top, w, h, lines = part
            s.rect(x, top, w, h, "choice", 6, ' stroke-width="1.25"')
            s.text(lines, x + w / 2, top + 19, "ink", SMALL, step=15)
    for k, x, w in zip(keys, middle, wide):
        first, more = heads[k]
        s.rect(x - w / 2, 0, w, high, "main" if d.boxes[k].main else "box", 8, ' stroke-width="1.25"')
        tall = 18 * len(first) + (16 * len(more) + 2 if more else 0)
        s.text(first, x, high / 2 - tall / 2 + 13.8, "on" if d.boxes[k].main else "ink", NAME, True, step=18)
        if more:
            s.text(more, x, high / 2 - tall / 2 + 18 * len(first) + 14, "on" if d.boxes[k].main else "soft", MORE, step=16)
    s.add("</g>")
    s.right = ends[1] - ends[0] + 2 * MARGIN
    return s.right, y + MARGIN, None


# ---------- timeline, table, tree ----------

def paint_timeline(d, s):
    s.add(f'<g transform="translate({MARGIN} 0)">')
    across = d.right if d.right is not None else len(d.events) <= 6 and max(width(w) for e in d.events for t in (e[1], *e[2]) for w in t.split() or [""]) < 140
    dates, strong = max(width(e[0], NAME, True) for e in d.events), any(e[2] for e in d.events)
    if across:
        step = max(172, dates + 24)
        s.path(f"M0 26H{num(step * len(d.events) - 24)}", "lid", ' stroke-width="1.5"')
        low = 0
        for k, (date, name, more) in enumerate(d.events):
            x, y = k * step, 56
            s.add(f'<circle cx="{num(x + 5)}" cy="26" r="5" {s.look("accent")}/>')
            s.text([date], x, 12, "accent", NAME, True, "start")
            lines = wrap(name, step - 26, NAME, strong)
            s.text(lines, x, y, "ink", NAME, strong, "start", 18)
            y += 18 * len(lines)
            rest = [line for m in more for line in wrap(m, step - 26, MORE)]
            if rest:
                s.text(rest, x, y + 1, "soft", MORE, False, "start", 16)
                y += 16 * len(rest)
            low = max(low, y - 8)
        s.add("</g>")
        s.right = step * len(d.events) - 24 + 2 * MARGIN
        return s.right, low + MARGIN, None
    x, y, wide = min(dates, 150) + 26, 0, 0
    blocks = []
    for date, name, more in d.events:
        days, lines, rest = wrap(date, 150, NAME, True), wrap(name, 440, NAME, strong), [line for m in more for line in wrap(m, 440, MORE)]
        blocks.append((y, days, lines, rest))
        wide = max([wide] + [width(t, NAME, strong) for t in lines] + [width(t, MORE) for t in rest])
        y += max(18 * len(days), 18 * len(lines) + 16 * len(rest)) + 22
    s.path(f"M{num(x)} 9V{num(blocks[-1][0] + 9)}", "lid", ' stroke-width="1.5"')
    for top, days, lines, rest in blocks:
        s.add(f'<circle cx="{num(x)}" cy="{num(top + 9)}" r="5" {s.look("accent")}/>')
        s.text(days, x - 20, top + 14, "accent", NAME, True, "end", 18)
        s.text(lines, x + 20, top + 14, "ink", NAME, strong, "start", 18)
        if rest:
            s.text(rest, x + 20, top + 14 + 18 * len(lines), "soft", MORE, False, "start", 16)
    s.add("</g>")
    s.right = x + 20 + wide + 2 * MARGIN
    return s.right, y - 22 + MARGIN, None


def ticks(rows):
    """{(row, column): yes or no} for the cells that are drawn as a sign. "NO" can be Norway and "no" Norwegian: it stays a word beside other codes of two
    letters, and in capitals if no YES stands in the table."""
    cells = {(r, c): text for r, row in enumerate(rows) for c, text in enumerate(row) if r}
    code = lambda text: len(text) == 2 and text.isalpha() and text.lower() not in ("no", "ok")
    codes = {c for (_, c), text in cells.items() if code(text)}
    return {at: TICK[text.lower()] for at, text in cells.items() if text.lower() in TICK
            and not (text.lower() == "no" and at[1] in codes) and not (text == "NO" and "YES" not in cells.values())}


TICK = {"yes": "yes", "\u2713": "yes", "\u2714": "yes", "\u2705": "yes", "no": "no", "\u2717": "no", "\u2718": "no", "\u274c": "no", "\u2715": "no", "\u2716": "no"}


def paint_table(d, s):
    count = max(map(len, d.rows))
    rows = [r + [""] * (count - len(r)) for r in d.rows]
    main = {k for k, c in enumerate(rows[0]) if c.endswith("*")}
    rows[0] = [c.rstrip("* ") for c in rows[0]]
    signs = ticks(rows)
    mark = lambda r, c: signs.get((r, c))
    bold = lambda r, c: r == 0 or c == 0 and count > 2
    natural = [max(28 if mark(r, c) else width(rows[r][c], NAME, bold(r, c)) for r in range(len(rows))) for c in range(count)]
    least = [max([min(width(w, NAME, bold(r, c)), 200) for r in range(len(rows)) for w in rows[r][c].split()] + [28]) for c in range(count)]
    limit = 260
    while limit > 90 and sum(min(n, max(limit, m)) + 28 for n, m in zip(natural, least)) > 1040:
        limit -= 10
    wide = [math.ceil(max(min(n, max(limit, m)), 40)) for n, m in zip(natural, least)]
    left = [sum(w + 28 for w in wide[:c]) for c in range(count + 1)]
    number = [all(re.fullmatch(r"[^\w\s]?\s?[-+]?[\d.,' ]+\s?[%\u20ac$\u00a3]?|", rows[r][c]) for r in range(1, len(rows)))
              and any(rows[r][c] for r in range(1, len(rows))) for c in range(count)]
    cells = [[wrap(rows[r][c], wide[c], NAME, bold(r, c)) for c in range(count)] for r in range(len(rows))]
    high = [18 * max(map(len, row)) + 18 for row in cells]
    s.add(f'<g transform="translate({MARGIN} 0)">')
    total, y = sum(high), 0
    for c in main:
        s.rect(left[c], 0, wide[c] + 28, total + 6, "tint", 8)
    for r, row in enumerate(cells):
        for c, lines in enumerate(row):
            x, sign, centred = left[c] + 14, mark(r, c), any(mark(q, c) for q in range(1, len(rows)))
            if sign:
                m, n = left[c] + 14 + wide[c] / 2, y + high[r] / 2
                shape = f"M{num(m - 6)} {num(n)}l4.5 4.5l8 -9" if sign == "yes" else f"M{num(m - 4.5)} {num(n - 4.5)}l9 9m0 -9l-9 9"
                look = s.look("mark" if sign == "yes" else "line") + ' stroke-width="2" stroke-linecap="round" stroke-linejoin="round"'
                s.add(f'<path d="{shape}" role="img" aria-label="{escape(rows[r][c])}" {look}/>')
            elif rows[r][c]:
                anchor = "middle" if centred else "end" if number[c] else "start"
                s.text(lines, x + (wide[c] / 2 if centred else wide[c] if number[c] else 0), y + 22, "ink" if r else "accent" if c in main else "ink", NAME, bold(r, c),
                       anchor, 18)
        y += high[r]
        if r < len(rows) - 1:
            s.path(f"M0 {num(y)}H{num(left[-1])}", "lid" if r == 0 else "rule", f' stroke-width="{1.5 if r == 0 else 1}"')
    s.add("</g>")
    s.right = left[-1] + 2 * MARGIN
    return s.right, y + 6 + MARGIN - 6, None


def paint_tree(d, s):
    children, above = {k: [] for k in d.boxes}, {}
    for link in d.links:
        if link.b in above or link.a == link.b:
            raise ValueError(f"line {link.line}: {d.boxes[link.b].name!r} stands under two boxes, so this is no tree. Use the type flow")
        above[link.b] = link.a
        children[link.a].append(link.b)
    texts, sizes, shapes = measure(d.boxes)
    roots, order, depth = [k for k in d.boxes if k not in above], [], {}
    stack = [(k, 0) for k in reversed(roots)]
    while stack:
        k, level = stack.pop()
        order.append(k)
        depth[k] = level
        stack += [(c, level + 1) for c in reversed(children[k])]
    if len(order) < len(d.boxes):
        raise ValueError("some boxes stand under each other in a circle, so this is no tree. Use the type flow")
    leaves, wide = sum(not children[k] for k in order), max(w for w, _ in sizes.values())
    right = d.right if d.right is not None else leaves * (wide + 24) > 1080
    axis = 0 if right else 1
    thick = [max(sizes[k][axis] for k in order if depth[k] == n) for n in range(max(depth.values()) + 1)]
    start = [sum(thick[:n]) + (60 if right else 48) * n for n in range(len(thick))]
    size, room, spot, after = {k: sizes[k][1 - axis] for k in order}, {}, {}, 14 if right else 24
    for k in reversed(order):                    # each branch gets a strip of its own, wide enough for the box and for everything under it
        below = sum(room[c] for c in children[k]) + after * (len(children[k]) - 1) + (10 if right and children[k] and k not in roots else 0)
        room[k] = max(size[k], below if children[k] else 0)
    begin, cursor = {}, 0
    for k in roots:
        begin[k], cursor = cursor, cursor + room[k] + after
    for k in order:
        at = begin[k] + (room[k] - sum(room[c] for c in children[k]) - after * (len(children[k]) - 1)) / 2
        for c in children[k]:
            begin[c], at = at, at + room[c] + after
    for k in reversed(order):
        low, high = begin[k] + size[k] / 2, begin[k] + room[k] - size[k] / 2
        wish = (spot[children[k][0]] + spot[children[k][-1]]) / 2 if children[k] else low
        wish = next((spot[c] for c in children[k] if abs(spot[c] - wish) < 24), wish)      # no tiny steps in a line
        spot[k] = max(low, min(high, wish))
    place_of = {k: (start[depth[k]], spot[k] - sizes[k][1] / 2) if right else (spot[k] - sizes[k][0] / 2, start[depth[k]]) for k in order}
    s.add(f'<g transform="translate({MARGIN - min(x for x, _ in place_of.values()):.1f} 0)">')
    for link in d.links:
        (x, y), (w, h), (u, v), (a, b) = place_of[link.a], sizes[link.a], place_of[link.b], sizes[link.b]
        if right:
            turn = start[depth[link.b]] - 30
            line = [(x + w, y + h / 2), (turn, y + h / 2), (turn, v + b / 2), (u, v + b / 2)]
        else:
            turn = start[depth[link.b]] - 24
            line = [(x + w / 2, y + h), (x + w / 2, turn), (u + a / 2, turn), (u + a / 2, v)]
        if abs(line[1][0] - line[2][0]) + abs(line[1][1] - line[2][1]) < 1:
            line = [line[0], line[3]]
        paint_line(s, line, (False, False), role="lid")
    for k in order:
        paint_box(s, d.boxes[k], shapes[k], (*place_of[k], *sizes[k]), texts[k], d.boxes[k].main or k in roots and len(roots) == 1)
    s.add("</g>")
    s.right = max(place_of[k][0] + sizes[k][0] for k in order) - min(x for x, _ in place_of.values()) + 2 * MARGIN
    return s.right, max(place_of[k][1] + sizes[k][1] for k in order) + MARGIN, None


# ---------- the whole drawing ----------

def spoken(d):
    """The drawing in words, for people who cannot see it."""
    name = lambda k: d.boxes[k].name if d.boxes[k].shape not in ("start", "end") else d.boxes[k].shape
    if d.kind == "table":
        out = [f"Table with {len(d.rows[0])} columns and {len(d.rows) - 1} rows"] + ["; ".join(f"{h.rstrip('* ')}: {c}" for h, c in zip(d.rows[0], row))
                for row in d.rows[1:]]
    elif d.entries:
        import draw_office
        out = draw_office.told(d)
    elif d.kind == "timeline":
        out = [f"Timeline with {len(d.events)} entries"] + [f"{date}: {' '.join([text, *more])}" for date, text, more in d.events]
    else:
        lines = [f"{name(x.a)} {'and' if all(x.heads) else 'to'} {name(x.b)}" + (f": {x.text}" if x.text else "") for x in d.links]
        out = [f"{len(d.boxes)} boxes, {len(d.links)} connections" + (f", {len(d.groups)} groups" if d.groups
                else "")] + [f"{g[0]}: {', '.join(name(b) if b in d.boxes else b for b in g[2])}" for g in told(d)] + lines
    text = ""
    for n, part in enumerate(out):
        if len(text) > 1400:
            text += f" And {len(out) - n} more."
            break
        text += " " + part.rstrip(".") + "."
    return (d.about + " " + text).strip()


def told(d):
    return [(g[0], n, [k for k, p in d.parent.items() if p == n and k in d.boxes]) for n, g in enumerate(d.groups)]


def paint(d, theme, accent, room=1.0):
    """The SVG text of a drawing with its width, height and layout."""
    parts, most = {"table": (len(d.rows) * max(map(len, d.rows), default=0), 600), "timeline": (len(d.events), 60), "tree": (len(d.boxes), 150),
                   "sequence": (len(d.steps) + 5 * len(d.boxes), 200), "gantt": (len(d.entries), 60), "quadrant": (len(d.entries), 40), "funnel": (len(d.entries), 24),
                   "venn": (len(d.entries), 7)}.get(
        d.kind, (max(len(d.boxes), len(d.links) // 2), 50))
    if not parts:
        raise ValueError("nothing to draw was found in this text")
    if parts > most:
        raise ValueError(f"{parts if d.kind != 'sequence' else len(d.steps)} parts are too many for one picture. Split the text")
    s = Sheet(d.title, d.about, theme, accent)
    how = {"sequence": paint_sequence, "timeline": paint_timeline, "table": paint_table, "tree": paint_tree}.get(d.kind)
    if d.entries:
        import draw_office
        w, h, plan = draw_office.paint(d, s, room)
    else:
        w, h, plan = how(d, s) if how else paint_graph(d, s, room)
    return *s.finish(w, h, spoken(d)), plan
