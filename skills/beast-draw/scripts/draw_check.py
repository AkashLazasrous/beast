"""Looks at a finished SVG, whoever drew it: what overlaps, what does not fit, which arrows lead nowhere, what cannot be read."""
import colorsys
import math
import re
import xml.etree.ElementTree as ET

from draw_paint import contrast, width

NAMED = dict(pair.split() for pair in """
black 000000  white ffffff  red ff0000  green 008000  blue 0000ff  gray 808080  grey 808080  silver c0c0c0  yellow ffff00  orange ffa500
purple 800080  navy 000080  teal 008080  maroon 800000  olive 808000  lime 00ff00  aqua 00ffff  cyan 00ffff  fuchsia ff00ff
magenta ff00ff  pink ffc0cb  brown a52a2a  gold ffd700  crimson dc143c  tomato ff6347  coral ff7f50  salmon fa8072  indigo 4b0082
violet ee82ee  darkblue 00008b  darkgreen 006400  darkred 8b0000  lightgray d3d3d3  lightgrey d3d3d3  darkgray a9a9a9  darkgrey a9a9a9
dimgray 696969  slategray 708090  lightblue add8e6  lightgreen 90ee90  lightyellow ffffe0  steelblue 4682b4  whitesmoke f5f5f5
gainsboro dcdcdc  beige f5f5dc  ivory fffff0  orangered ff4500  royalblue 4169e1  forestgreen 228b22  seagreen 2e8b57  dodgerblue 1e90ff
midnightblue 191970  firebrick b22222  chocolate d2691e  khaki f0e68c  lavender e6e6fa  plum dda0dd  orchid da70d6  turquoise 40e0d0
skyblue 87ceeb""".strip().replace("\n", "  ").split("  "))
INHERIT = ("fill stroke stroke-width font-size font-family font-weight text-anchor marker-start marker-end color visibility letter-spacing "
           "dominant-baseline fill-opacity stroke-opacity direction").split()
NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
SKIP = {"defs", "clipPath", "mask", "pattern", "marker", "symbol", "linearGradient", "radialGradient", "filter", "metadata", "title", "desc", "style", "script",
        "animate", "animateTransform", "set"}


class Item:
    """One visible part: a closed shape, a line or a text."""

    def __init__(self, kind, points, look, z):
        self.kind, self.points, self.look, self.z = kind, points, look, z
        self.text, self.lines, self.heads, self.role, self.reach, self.html, self.solid = "", [], [False, False], "", 0, False, False

    @property
    def area(self):
        xs, ys = [p[0] for p in self.points], [p[1] for p in self.points]
        return min(xs), min(ys), max(xs), max(ys)


# ---------- reading ----------

def numbers(text):
    return [float(x) for x in NUMBER.findall(text or "")]


def length(text, whole=0.0, size=16.0):
    m = re.match(r"\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(%|[a-z]*)", str(text or ""))
    if not m:
        return 0.0
    unit = {"%": whole / 100, "em": size, "rem": 16, "ex": size / 2, "pt": 4 / 3, "mm": 3.7795, "cm": 37.795, "in": 96}.get(m.group(2), 1)
    return float(m.group(1)) * unit


def matrix(text):
    """A transform attribute as the six numbers of a matrix."""
    m = (1, 0, 0, 1, 0, 0)
    for name, inside in re.findall(r"([a-zA-Z]{4,9})\s{0,9}\(([^()]*)\)", (text or "")[:20_000]):
        v = numbers(inside)
        if name == "translate" and v:
            n = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0)
        elif name == "scale" and v:
            n = (v[0], 0, 0, v[-1], 0, 0)
        elif name == "rotate" and v:
            c, s = math.cos(math.radians(v[0])), math.sin(math.radians(v[0]))
            x, y = v[1:3] if len(v) > 2 else (0, 0)
            n = (c, s, -s, c, x - c * x + s * y, y - s * x - c * y)
        elif name == "matrix" and len(v) == 6:
            n = tuple(v)
        elif name in ("skewX", "skewY") and v:
            n = (1, 0, math.tan(math.radians(v[0])), 1, 0, 0) if name == "skewX" else (1, math.tan(math.radians(v[0])), 0, 1, 0, 0)
        else:
            continue
        m = join(m, n)
    return m


def join(m, n):
    a, b, c, d, e, f = m
    return (a * n[0] + c * n[1], b * n[0] + d * n[1], a * n[2] + c * n[3], b * n[2] + d * n[3], a * n[4] + c * n[5] + e, b * n[4] + d * n[5] + f)


def put(m, points):
    return [(m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]) for x, y in points]


def arc(p, rx, ry, turn, large, sweep, q):
    """Points on an elliptical arc from p to q, as the SVG standard defines it."""
    if p == q or not rx or not ry:
        return [q]
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    dx, dy = (p[0] - q[0]) / 2, (p[1] - q[1]) / 2
    x, y = c * dx + s * dy, c * dy - s * dx
    rx, ry = abs(rx), abs(ry)
    grow = math.sqrt(max((x / rx) ** 2 + (y / ry) ** 2, 1))
    rx, ry = rx * grow, ry * grow
    part = math.sqrt(max((rx * ry) ** 2 - (rx * y) ** 2 - (ry * x) ** 2, 0) / max((rx * y) ** 2 + (ry * x) ** 2, 1e-9)) * (-1 if large == sweep else 1)
    cx, cy = part * rx * y / ry, -part * ry * x / rx
    start, end = math.atan2((y - cy) / ry, (x - cx) / rx), math.atan2((-y - cy) / ry, (-x - cx) / rx)
    if sweep and end < start:
        end += 2 * math.pi
    if not sweep and end > start:
        end -= 2 * math.pi
    mx, my, out = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2, []
    for k in range(1, 13):
        t = start + (end - start) * k / 12
        u, v = cx + rx * math.cos(t), cy + ry * math.sin(t)
        out.append((c * u - s * v + mx, s * u + c * v + my))
    return out


def flatten(d):
    """A path as a list of (points, closed). Curves become short straight pieces."""
    out, points, at, start, last, hand = [], [], (0.0, 0.0), (0.0, 0.0), "", None
    tokens = re.findall(r"[MmZzLlHhVvCcSsQqTtAa]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", d or "")
    k, need = 0, {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
    sign = ""
    while k < len(tokens) and len(tokens) < 200_000:
        if tokens[k].isalpha():
            sign, k = tokens[k], k + 1
        elif sign in ("", "Z", "z"):
            break
        big, count = sign.upper(), need.get(sign.upper(), 0)
        v = tokens[k:k + count]
        if len(v) < count or any(x.isalpha() for x in v):
            break
        v, k = [float(x) for x in v], k + count
        ox, oy = at if sign.islower() else (0, 0)
        if big == "Z":
            if points:
                out.append((points, True))
            points, at = [], start
            last = big
            continue
        if big == "M":
            if len(points) > 1:
                out.append((points, False))
            at = start = (v[0] + ox, v[1] + oy)
            points, sign = [at], "l" if sign == "m" else "L"
            last = big
            continue
        points = points or [at]
        if big in "LHV":
            at = (v[0] + ox, v[1] + oy) if big == "L" else (v[0] + ox, at[1]) if big == "H" else (at[0], v[0] + oy)
            points.append(at)
        elif big == "A":
            to = (v[5] + ox, v[6] + oy)
            points += arc(at, v[0], v[1], v[2], bool(v[3]), bool(v[4]), to)
            at = to
        else:
            pairs = [(v[i] + ox, v[i + 1] + oy) for i in range(0, count, 2)]
            if big in "ST":
                mirror = (2 * at[0] - hand[0], 2 * at[1] - hand[1]) if hand and last in ("CS" if big == "S" else "QT") else at
                pairs = [mirror] + pairs
            hand, a = pairs[-2], [at] + pairs
            for n in range(1, 11):
                t, row = n / 10, a
                while len(row) > 1:
                    row = [(p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t) for p, q in zip(row, row[1:])]
                points.append(row[0])
            at = pairs[-1]
        last = big
    if len(points) > 1:
        out.append((points, False))
    return out


class Style:
    """The style rules of a drawing, for light or dark mode."""

    def __init__(self, texts, notes, faults):
        self.rules, self.dark, order = [], False, 0
        self.leaks = []
        for text in texts:
            text = "".join(part.partition("*/")[2] if n else part for n, part in enumerate(text[:400_000].split("/*")))
            for m in re.finditer(r"@import\s+(?:url\()?\s*[\"']?([^\"');\s]{1,300})", text):
                faults.append(f"loads from the web: {m.group(1)}")
            stack, at = [], 0
            for m in re.finditer(r"[{};]", text):
                head, sign, at = text[at:m.start()].strip()[:20_000], m.group(0), m.end()
                if sign == "{":
                    stack.append([head, []])
                elif stack and head:
                    stack[-1][1].append(head)
                if sign == "}" and stack:
                    head, body = stack.pop()
                    around = " ".join(h for h, _ in stack)
                    if head.startswith("@") or "@keyframes" in around or not body:
                        if head.startswith("@font-face"):
                            faults.extend(f"loads from the web: {u}" for b in body for u in re.findall(r"url\(\s*[\"']?((?:https?:)?//[^\"')\s]{1,300})", b))
                        continue
                    scheme = re.search(r"prefers-color-scheme\s*:\s*(dark|light)", around)
                    if around and not scheme:
                        notes.add("style rules for special cases, such as print")
                        continue
                    self.dark = self.dark or bool(scheme and scheme.group(1) == "dark")
                    given = {k.strip().lower() if not k.strip().startswith("--") else k.strip(): v.strip() for k, _, v in (b.partition(":") for b in body)}
                    for one in head.split(","):
                        parts = self.selector(one.strip())
                        if parts is None:
                            notes.add("some style rules with special selectors")
                            continue
                        order += 1
                        weight = tuple(sum(p[k] is not None and len(p[k]) for p in parts if not isinstance(p, str)) for k in (1, 2, 0))
                        self.rules.append((weight, order, parts, given, scheme and scheme.group(1)))
                        if not one.strip().startswith("#"):
                            self.leaks.append(one.strip())
        self.rules.sort(key=lambda r: r[:2])

    @staticmethod
    def selector(text):
        """[(tag, ids, classes), '>' or ' ', ...] or None if it holds something else."""
        parts = re.sub(r"\s*>\s*", " > ", text).split()
        out = []
        for p in parts:
            if p == ">":
                out.append(">")
                continue
            m = re.fullmatch(r"([a-zA-Z*][\w-]*|\*)?((?:[.#][\w-]+|:root)*)", p)
            if not m:
                return None
            rest = m.group(2)
            root = ":root" in rest
            out.append(("svg" if root else None if m.group(1) in (None, "*") else m.group(1), re.findall(r"#([\w-]+)", rest), re.findall(r"\.([\w-]+)", rest)))
        return out or None

    @staticmethod
    def fits(part, node):
        tag, names = node[0], node[2]
        return (part[0] is None or part[0] == tag) and all(i == node[1] for i in part[1]) and all(c in names for c in part[2])

    def match(self, parts, chain):
        """Does the selector fit the last node of the chain?"""
        if not self.fits(parts[-1], chain[-1]):
            return False
        i, k, direct = len(parts) - 2, len(chain) - 2, False
        while i >= 0:
            if parts[i] == ">":
                direct, i = True, i - 1
                continue
            while k >= 0 and not self.fits(parts[i], chain[k]):
                if direct:
                    return False
                k -= 1
            if k < 0:
                return False
            i, k, direct = i - 1, k - 1, False
        return True

    def of(self, node, chain, above, mode):
        got = {k: v for k, v in above.items() if k in INHERIT or k.startswith("--")}
        got.update({k: v for k, v in node.attrib.items() if k in INHERIT or k in ("opacity", "display", "marker", "stop-color")})
        for _, _, parts, given, scheme in self.rules:
            if (scheme is None or scheme == mode) and self.match(parts, chain):
                got.update(given)
        for item in (node.get("style") or "").split(";"):
            k, _, v = item.partition(":")
            if v:
                got[k.strip()] = v.strip()
        if "marker" in got:
            got["marker-start"] = got["marker-end"] = got["marker"]
        if "font" in got:
            m = re.search(r"(\d+(?:\.\d+)?)(px|pt|em)", got["font"])
            if m:
                got["font-size"] = m.group(0)
            if re.search(r"\b(bold|[6-9]00)\b", got.pop("font")):
                got["font-weight"] = "600"
        for k, v in list(got.items()):
            for _ in range(5):
                if "var(" not in str(v):
                    break
                v = re.sub(r"var\(\s*(--[\w-]+)\s*(?:,\s*([^()]*))?\)", lambda m: str(got.get(m.group(1), m.group(2) or "")), v)
            got[k] = v.replace("!important", "").strip()
        got["font-size"] = str(length(got.get("font-size", "16"), length(above.get("font-size", "16")), length(above.get("font-size", "16"))))
        return got


def colour(text, look, tones, notes):
    """List of possible colours (more than one for a gradient), or None for nothing visible."""
    text = str(text or "").strip().lower()
    if text in ("none", "transparent", ""):
        return None
    if text == "currentcolor":
        return colour(look.get("color", "black"), {}, tones, notes)
    m = re.match(r"url\(\s*[\"']?#([^\"')]+)", text)
    if m:
        got = tones.get(m.group(1))
        if not got:
            notes.add("fills that are patterns")
        return got or ["?"]
    m = re.fullmatch(r"#([0-9a-f]{3,8})", text)
    if m:
        h = m.group(1)
        h = "".join(c * 2 for c in h[:3]) if len(h) in (3, 4) else h
        return None if len(h) == 8 and h[6:] < "20" else ["#" + h[:6]]
    v = numbers(text)
    if text.startswith("rgb") and len(v) > 2:
        return None if len(v) > 3 and v[3] < .12 else ["#" + "".join(f"{max(0, min(255, round(x * 2.55 if '%' in text else x))):02x}" for x in v[:3])]
    if text.startswith("hsl") and len(v) > 2:
        return ["#" + "".join(f"{round(x * 255):02x}" for x in colorsys.hls_to_rgb(v[0] % 360 / 360, v[2] / 100, v[1] / 100))]
    if text in NAMED:
        return ["#" + NAMED[text]]
    notes.add(f"the colour {text[:30]!r}")
    return ["?"]


class Reader:
    """Walks through the file and lists everything visible, in the order of painting."""

    def __init__(self, root, style, mode, notes):
        self.style, self.mode, self.notes, self.items, self.z = style, mode, notes, [], 0
        self.names = {e.get("id"): e for e in root.iter() if e.get("id")}
        self.tones = {}
        for name, e in self.names.items():
            if e.tag in ("linearGradient", "radialGradient"):
                stops = [style.of(s, [(s.tag, s.get("id"), (s.get("class") or "").split())], {}, mode).get("stop-color", "black") for s in e.iter("stop")]
                self.tones[name] = [c for s in stops for c in colour(s, {}, {}, notes) or []]
        box = numbers(root.get("viewBox"))
        self.view = box if len(box) == 4 and box[2] > 0 and box[3] > 0 else [0, 0, length(root.get("width"), 300), length(root.get("height"), 150)]
        self.walk(root, [], {}, (1, 0, 0, 1, 0, 0), 0)

    def walk(self, node, chain, above, m, deep):
        tag = node.tag
        if not isinstance(tag, str) or tag in SKIP or tag[:1] == "{" or deep > 60 or len(self.items) > 20_000:
            return
        chain = chain + [(tag, node.get("id"), (node.get("class") or "").split())]
        look = self.style.of(node, chain, above, self.mode)
        if look.get("display") == "none" or look.get("visibility") == "hidden" or look.get("opacity") in ("0", "0.0"):
            return
        look["--seen"] = str(float(above.get("--seen", 1)) * (numbers(look.get("opacity"))[:1] or [1])[0])      # a group can be see-through as a whole
        m = join(m, matrix(node.get("transform") or look.get("transform")))
        get = lambda k, whole=0.0: length(node.get(k), whole, float(look["font-size"]))
        w, h, points = self.view[2], self.view[3], []
        if tag == "rect":
            x, y, a, b = get("x", w), get("y", h), get("width", w), get("height", h)
            r = min(get("rx", w) or get("ry", h), a / 2, b / 2) if a > 0 and b > 0 else 0
            if a > 0 and b > 0:
                corners = [(x + a - r, y + r, -90), (x + a - r, y + b - r, 0), (x + r, y + b - r, 90), (x + r, y + r, 180)]
                points = [(u + r * math.cos(math.radians(t + 15 * k)), v + r * math.sin(math.radians(t + 15 * k))) for u, v, t in corners for k in range(7)]
                self.add("shape", put(m, points if r > 2 else [(x, y), (x + a, y), (x + a, y + b), (x, y + b)]), look)
        elif tag in ("circle", "ellipse"):
            rx, ry = (get("r", w),) * 2 if tag == "circle" else (get("rx", w), get("ry", h))
            if rx > 0 and ry > 0:
                many = 32 if max(rx, ry) < 60 else 128      # with few corners a large circle is more than a pixel too small
                points = [(get("cx", w) + rx * math.cos(t * math.tau / many), get("cy", h) + ry * math.sin(t * math.tau / many)) for t in range(many)]
                self.add("shape", put(m, points), look)
        elif tag == "line":
            self.add("line", put(m, [(get("x1", w), get("y1", h)), (get("x2", w), get("y2", h))]), look)
        elif tag in ("polyline", "polygon"):
            v = numbers(node.get("points"))
            points = list(zip(v[::2], v[1::2]))
            if len(points) > 1:
                closed = tag == "polygon" or points[0] == points[-1] or colour(look.get("fill", "black"), look, self.tones, self.notes)
                self.add("shape" if closed and len(points) > 2 else "line", put(m, points), look)
        elif tag == "path":
            for points, closed in flatten(node.get("d")):
                filled = colour(look.get("fill", "black"), look, self.tones, self.notes)
                shape = len(points) > 2 and (closed or filled or math.dist(points[0], points[-1]) < .5 and len(points) > 3)
                self.add("shape" if shape else "line", put(m, points), look)
        elif tag == "text":
            self.words(node, chain, look, m)
            return
        elif tag == "foreignObject":
            text = " ".join(" ".join(node.itertext()).split())
            x, y, a, b = get("x", w), get("y", h), get("width", w), get("height", h)
            if text and a > 0 and b > 0:
                item = self.add("text", put(m, [(x, y), (x + a, y), (x + a, y + b), (x, y + b)]), look)
                item.fill, item.text, item.lines, item.html = ["?"], text, [(item.points, text)], True
                self.notes.add("the colour of labels written as HTML, and whether lines run through them")
            return
        elif tag == "image":
            self.notes.add("pictures inside the drawing")
        elif tag == "use":
            name = (node.get("href") or node.get("{http://www.w3.org/1999/xlink}href") or "").lstrip("#")
            if name in self.names and self.names[name].tag != "symbol":
                self.walk(self.names[name], chain, look, join(m, (1, 0, 0, 1, get("x", w), get("y", h))), deep + 10)
            else:
                self.notes.add("symbols that are used by reference")
        elif tag not in ("svg", "g", "a", "switch"):
            self.notes.add(f"elements of the kind {tag}")
        if tag == "svg" and len(chain) > 1:
            box, wide, high = numbers(node.get("viewBox")), get("width", w), get("height", h)
            grow = min(wide / box[2], high / box[3]) if len(box) == 4 and box[2] > 0 and box[3] > 0 and wide and high else 1
            m = join(m, (grow, 0, 0, grow, get("x", w), get("y", h)))
            m = join(m, (1, 0, 0, 1, -box[0], -box[1])) if len(box) == 4 else m
        for child in node:
            self.walk(child, chain, look, m, deep + 1)

    def add(self, kind, points, look):
        self.z += 1
        if len(points) > 200:                    # fine enough for a judgement, and quick
            points = points[::len(points) // 100] + points[-1:]
        item = Item(kind, points, look, self.z)
        item.fill, item.stroke = colour(look.get("fill", "black"), look, self.tones, self.notes), colour(look.get("stroke", "none"), look, self.tones, self.notes)
        if numbers(look.get("fill-opacity", look.get("opacity", "1")))[:1] and numbers(look.get("fill-opacity", look.get("opacity", "1")))[0] < .12:
            item.fill = None
        ink = str(look.get("fill", "black"))     # solid is what hides everything behind it for certain
        item.solid = "url(" not in ink and len(numbers(ink)) < 4 and not re.fullmatch(r"\s*#(?:\w{4}|\w{8})\s*", ink) and float(look["--seen"]) > .9 \
            and (numbers(look.get("fill-opacity"))[:1] or [1])[0] > .9
        spare = re.fullmatch(r"\s*#(?:\w{3}(\w)|\w{6}(\w\w))\s*", ink)
        item.veil = float(look["--seen"]) * (numbers(look.get("fill-opacity"))[:1] or [1])[0] * (numbers(ink)[3] if ink.lower().strip().startswith("rgba") and len(numbers(ink)) > 3
                                                                                             else int((spare[1] or "") * 2 or spare[2], 16) / 255 if spare else 1)
        item.thick = length(look.get("stroke-width", "1"))
        if kind == "line":
            for k, side in enumerate(("marker-start", "marker-end")):
                m = re.search(r"#([^\"')]+)", str(look.get(side, "")))
                if m and m.group(1) in self.names:
                    mark = self.names[m.group(1)]
                    box, long = numbers(mark.get("viewBox")), length(mark.get("markerWidth", "3")) * (item.thick if mark.get("markerUnits") != "userSpaceOnUse" else 1)
                    span = box[2] if len(box) == 4 and box[2] else length(mark.get("markerWidth", "3"))
                    item.heads[k] = True
                    item.reach = max(item.reach, min((1 - length(mark.get("refX", "0")) / span) * long, 40) if span else 0)
                elif m:
                    self.notes.add("arrow heads that the file does not hold")
        if item.fill or item.stroke or kind == "text":
            self.items.append(item)
        return item

    def words(self, node, chain, look, m):
        """A text with its lines. Every tspan with a place of its own starts a new line."""
        rows, size = [], float(look["font-size"])
        at = [length(node.get("x"), self.view[2], size) + length(node.get("dx"), 0, size), length(node.get("y"), self.view[3], size) + length(node.get("dy"), 0, size)]

        def take(e, look, top):
            nonlocal at
            size = float(look["font-size"])
            if not top:
                if e.get("x") is not None or e.get("y") is not None or e.get("dy") is not None and length(e.get("dy"), 0, size) > size * .5:
                    at = [length(e.get("x"), self.view[2], size) if e.get("x") is not None else at[0], length(e.get("y"), self.view[3], size) if e.get("y") is not None
                          else at[1]]
                    rows.append([at, "", look])
                at = [at[0] + length(e.get("dx"), 0, size), at[1] + length(e.get("dy"), 0, size)]
                if rows:
                    rows[-1][0] = at
            if e.text and e.text.strip():
                if not rows:
                    rows.append([at, "", look])
                rows[-1][1] += e.text
            for child in e:
                if child.tag in ("tspan", "a"):
                    link = chain + [(child.tag, child.get("id"), (child.get("class") or "").split())]
                    take(child, self.style.of(child, link, look, self.mode), False)
                elif child.tag == "textPath":
                    self.notes.add("text along a path")
                if child.tail and child.tail.strip() and rows:
                    rows[-1][1] += child.tail
        take(node, look, True)
        lines = []
        for (x, y), text, face in rows:
            text = " ".join(text.split())
            if not text:
                continue
            size, bold = float(face["font-size"]), re.match(r"bold|[6-9]00", face.get("font-weight", "")) is not None
            wide = width(text, size, bold) * .92 if "mono" not in face.get("font-family", "").lower() else .6 * size * len(text)
            wide += length(face.get("letter-spacing", "0"), 0, size) * len(text)
            wide = length(node.get("textLength")) or wide
            anchor = face.get("text-anchor", "start")
            if face.get("direction") == "rtl" and anchor != "middle":
                anchor = "start" if anchor == "end" else "end"
            left = x - (wide / 2 if anchor == "middle" else wide if anchor == "end" else 0)
            base = y + {"middle": .3, "central": .35, "hanging": .8, "text-before-edge": .9}.get(face.get("dominant-baseline", ""), 0) * size
            lines.append((put(m, [(left, base - .74 * size), (left + wide, base - .74 * size), (left + wide, base + .2 * size), (left, base + .2 * size)]), text, face))
        if lines:
            item = self.add("text", [p for points, _, _ in lines for p in points], lines[0][2])
            item.lines, item.text = [(points, text) for points, text, _ in lines], " ".join(t for _, t, _ in lines)
            scale = math.sqrt(abs(m[0] * m[3] - m[1] * m[2])) or 1
            item.size, item.bold = float(lines[0][2]["font-size"]) * scale, re.match(r"bold|[6-9]00", lines[0][2].get("font-weight", "")) is not None


# ---------- geometry ----------

def within(points, p):
    inside, (x, y) = False, p
    for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def gap(a, b, p):
    """Distance from the point p to the straight piece from a to b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / ((dx * dx + dy * dy) or 1)))
    return math.hypot(a[0] + t * dx - p[0], a[1] + t * dy - p[1])


def rim(shape, p):
    return min(gap(a, b, p) for a, b in zip(shape.points, shape.points[1:] + (shape.points[:1] if shape.kind != "line" else [])))


def meet(a, b, room=0.0):
    return a[0] < b[2] + room and b[0] < a[2] + room and a[1] < b[3] + room and b[1] < a[3] + room


def deep(shape, points, room):
    """The first point of a line that lies inside a shape, further than `room` from its edge."""
    area = shape.area
    for a, b in zip(points, points[1:]):
        if not meet((min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])), area):
            continue
        steps = min(int(math.dist(a, b) / 2) + 1, 2000)
        for k in range(steps + 1):
            p = (a[0] + (b[0] - a[0]) * k / steps, a[1] + (b[1] - a[1]) * k / steps)
            if area[0] < p[0] < area[2] and area[1] < p[1] < area[3] and within(shape.points, p) and rim(shape, p) > room:
                return p
    return None


def span_at(shape, y):
    """From where to where a shape reaches at the height y."""
    xs = [a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) for a, b in zip(shape.points, shape.points[1:] + shape.points[:1]) if (a[1] > y) != (b[1] > y)]
    return (min(xs), max(xs)) if xs else None


# ---------- what is what ----------

MOST = 1500      # parts that are looked at


def short(text, size=48):
    text = " ".join(text.split())
    return repr(text if len(text) <= size else text[:size - 3].rstrip() + "...")


class Picture:
    """A finished drawing with its boxes, frames, arrows and texts, and the faults that can be seen without the source."""

    def __init__(self, text):
        self.faults, self.notes, around = [], set(), []
        if re.search(r"<!ENTITY", text[:200_000], re.I):
            raise ValueError("the file declares entities. It was not read, because such files can be made to swallow all memory")
        if re.search(r"<(?:!doctype\s+)?html\b", text[:5000], re.I):
            m = re.search(r"<svg\b[\s\S]*?</svg\s*>", text)
            if not m:
                raise ValueError("this page holds no SVG drawing")
            around, text = re.findall(r"<style\b[^<>]*>([^<]*)", text.replace(m.group(0), "")), m.group(0)      # the styles of the page count for the drawing too
        try:
            root = ET.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", text.lstrip("\ufeff")))
        except (ET.ParseError, ValueError) as e:
            raise ValueError(f"this is no complete SVG, it may be cut off: {e}")
        for e in root.iter():
            if isinstance(e.tag, str):
                e.tag = e.tag.replace("{http://www.w3.org/2000/svg}", "")
        if root.tag != "svg":
            raise ValueError(f"the file holds {root.tag[:40]!r} and no SVG drawing")
        self.outside_world(root)
        if "<?xml-stylesheet" in text:
            self.notes.add("styles that stand in another file")
        own = [e.text or "" for e in root.iter("style")]
        style = Style(around + own, self.notes, self.faults)
        self.titled = any(e.tag == "title" and (e.text or "").strip() for e in root) or bool(root.get("aria-label"))
        read = Reader(root, style, "light", self.notes)
        self.view, self.items = read.view, read.items[:MOST]
        if len(read.items) > MOST:
            self.notes.add(f"{len(read.items) - MOST} of {len(read.items)} parts, because there are so many")
        self.dark = Reader(root, style, "dark", self.notes).items[:MOST] if style.dark else None
        self.leaks = list(dict.fromkeys(Style(own, set(), []).leaks))
        self.spoken = [bare(e.get("aria-label")) for e in root.iter() if e is not root and e.get("aria-label")]
        self.zoom()
        self.sort()
        self.judge()

    def zoom(self):
        """All distances below are meant for writing of about 12 px. A page drawn in millimetres or for a printer is brought to that size first."""
        sizes = sorted(i.size for i in self.items if getattr(i, "size", 0) and i.kind == "text")
        middle = sizes[len(sizes) // 2] if sizes else 12
        self.k = k = 1 if 8 <= middle <= 36 else max(.02, min(50, 12 / middle))
        if k != 1:
            self.view, wide = [v * k for v in self.view], lambda points: [(x * k, y * k) for x, y in points]
            for i in self.items:
                i.points, i.lines, i.thick, i.reach = wide(i.points), [(wide(points), text) for points, text in i.lines], i.thick * k, i.reach * k
                if i.kind == "text" and hasattr(i, "size"):
                    i.size *= k

    def px(self, v, up=False):
        """A distance in the units of the file."""
        v = round(v / self.k, 6)
        return f"{math.ceil(round(v * 10, 4)) / 10:g}" if self.k > 1 and up else f"{round(v, 1):g}" if self.k > 1 else str(math.ceil(v) if up else round(v))

    def outside_world(self, root):
        for e in root.iter():
            for k, v in e.attrib.items():
                name = k.split("}")[-1]
                if name in ("href", "src") and e.tag not in ("a",) and re.match(r"\s*(?:https?:)?//",
                        v) or name != "xmlns" and re.search(r"url\(\s*[\"']?(?:https?:)?//", v):
                    self.faults.append(f"loads from the web: {v[:100]}")
                elif re.match(r"on[a-z]+$", name):
                    self.faults.append(f"runs a script: {name}")
            if e.tag == "script":
                self.faults.append("runs a script: a script element")

    def sort(self):
        """Tell boxes, frames, arrow heads, covers behind labels and lines apart by their form and place."""
        w, h = self.view[2], self.view[3]
        self.shapes, self.lines = [i for i in self.items if i.kind == "shape"], [i for i in self.items if i.kind == "line"]
        self.texts = [i for i in self.items if i.kind == "text"]
        ends = [(line, k) for line in self.lines for k in (0, 1)]
        for s in self.shapes:
            a = s.area
            s.size, s.inside, s.owner = (a[2] - a[0], a[3] - a[1]), [], None
            if s.size[0] >= .96 * w and s.size[1] >= .96 * h:
                s.role = "paper"
            elif max(s.size) <= 24 and s.fill and len(set(s.points)) <= 6:
                for line, k in ends:
                    tip, back = line.points[-k], line.points[-2 if k else 1]
                    if line.heads[k] or not meet((tip[0], tip[1]) * 2, a, 4) or not (within(s.points, tip) or rim(s, tip) < 3):
                        continue
                    far = max(s.points, key=lambda p: (p[0] - back[0]) * (tip[0] - back[0]) + (p[1] - back[1]) * (tip[1] - back[1]))
                    if math.dist(line.points[0], line.points[-1]) + sum(map(math.dist, line.points, line.points[1:])) > 24:
                        s.role, line.heads[k], line.points = "head", True, [*line.points[:-1], far] if k else [far, *line.points[1:]]
                        break
        for v in self.lines:                     # a head drawn as an open angle
            if len(v.points) == 3 and max(v.area[2] - v.area[0], v.area[3] - v.area[1]) <= 20:
                for line, k in ends:
                    if line is not v and math.dist(line.points[-k], v.points[1]) < 2.5 and line.role != "head":
                        v.role, line.heads[k] = "head", True
                        break
        self.lines = [x for x in self.lines if x.role != "head"]
        body = [s for s in self.shapes if not s.role]
        for s in body:
            beneath = self.behind(self.items, self.middle(s), s.z)
            if not s.stroke and s.fill and s.fill == (beneath or ["#ffffff"]):
                s.role = "cover"
            elif max(s.size) < 9:
                s.role = "dot"
        body = sorted((s for s in body if not s.role), key=lambda s: s.size[0] * s.size[1])
        for t in self.texts:
            spots = [self.center(points) for points, _ in t.lines]
            t.home = next((s for s in body if s.z < t.z and sum(within(s.points, p) for p in spots) * 2 > len(spots)), None)
            if t.home:
                t.home.inside.append(t)
        for n, s in enumerate(body):             # a badge, a band or a double rim belongs to the box around it
            for big in body[n + 1:]:
                if not s.owner and all(within(big.points, p) or rim(big, p) < 1.5 for p in s.points):
                    near = sum(rim(big, p) < 2.5 for p in s.points)
                    if max(s.size) < 30 or near >= 2 or s.size[0] * s.size[1] > .78 * big.size[0] * big.size[1]:
                        s.owner = big
        for s in body:
            if not s.owner and not s.inside:     # a lid or a bump without text belongs to the labelled box that it overlaps
                s.owner = next((b for b in body if b.inside and not b.owner and b is not s and overlap(s, b) and s.size[0] * s.size[1] < b.size[0] * b.size[1]), None)
        self.body, self.boxes = body, []
        for s in body:
            top = self.top(s)
            if top is not s:
                top.inside += s.inside
        for s in body:
            if not s.owner:
                s.text = " ".join(t.text for t in sorted(s.inside, key=lambda t: (round(self.center(t.points)[1] / 4), t.points[0][0])))
                self.boxes.append(s)
        led = [x for x in self.lines if any(x.heads)]
        for s in self.boxes:                     # a frame holds other boxes, or whole arrows, such as a loop in a sequence
            s.frame = any(b is not s and b.text and all(within(s.points, p) or rim(s, p) < 1.5 for p in b.points) for b in self.boxes) or \
                      bool(s.text) and any(within(s.points, p) and within(s.points, q) and min(rim(s, p), rim(s, q)) > 8 for x in led for p,
                                           q in [(x.points[0], x.points[-1])])
        self.free = [t for t in self.texts if not t.home or self.top(t.home).frame]

    @staticmethod
    def top(s):
        for _ in range(20):
            if not s.owner:
                break
            s = s.owner
        return s

    @staticmethod
    def center(points):
        return sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points)

    @staticmethod
    def middle(s):
        a = s.area
        return (a[0] + a[2]) / 2, (a[1] + a[3]) / 2

    @staticmethod
    def behind(items, p, z):
        """Colours of the topmost filled shape under a point."""
        for s in sorted((s for s in items if s.kind == "shape" and s.fill and s.z < z), key=lambda s: -s.z):
            a = s.area
            if a[0] <= p[0] <= a[2] and a[1] <= p[1] <= a[3] and within(s.points, p):
                if s.veil > .9 or "?" in s.fill:
                    return s.fill
                under = Picture.behind(items, p, s.z) or ["#ffffff"]
                return ["?"] if "?" in under else [mixed(c, under[0], s.veil) for c in s.fill]
        return None

    # ---------- the faults ----------

    def judge(self):
        say, (x0, y0, w, h) = self.faults.append, self.view
        real = [b for b in self.boxes if not b.frame]
        labelled = [b for b in real if b.text]
        for n, a in enumerate(labelled):
            for b in labelled[n + 1:]:
                if a.veil < .6 and b.veil < .6 and overlap(a, b):
                    self.notes.add("shapes that shine through each other, as in a Venn diagram")
                elif overlap(a, b):
                    p, q = a.area, b.area
                    if p[0] + p[1] > q[0] + q[1]:
                        a, b, p, q = b, a, q, p
                    right, down = self.px(p[2] - q[0] + 24, True), self.px(p[3] - q[1] + 24, True)
                    say(f"boxes overlap: {short(a.text)} and {short(b.text)}. Move the second {right} px right or {down} px down")
        for s in self.boxes:
            if s.frame:
                for b in labelled:
                    if overlap(s, b) and not all(within(s.points, p) or rim(s, p) < 1.5 for p in b.points):
                        say(f"a box stands across the edge of a frame: {short(b.text)}")
        for t in self.texts:
            for points, text in t.lines:
                a, b = self.center([points[0], points[3]]), self.center([points[1], points[2]])      # the left and the right end
                spots = [(a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k) for k in (.05, .5, .95)]
                if not t.html and any(s.z > t.z and s.solid and s.fill not in (None, ["?"]) and all(within(s.points, p) for p in spots) for s in self.shapes):
                    say(f"text lies under a shape that is painted after it: {short(text)}. Move the text behind that shape in the file")
                if t.home and t.fill != ["?"]:
                    left, top, right, low = min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points), max(p[1] for p in points)
                    spans = [span_at(t.home, top + (low - top) * k) for k in (.25, .75)]
                    if None in spans:
                        say(f"text runs out of its box at the top or bottom: {short(text)}")
                    elif left < max(s[0] for s in spans) - 1 or right > min(s[1] for s in spans) + 1:
                        room = max(0, min(s[1] for s in spans) - max(s[0] for s in spans))
                        say(f"text wider than its box: {short(text)} needs {self.px(right - left)} px and has {self.px(room)}")
        self.arrows()
        self.labels(labelled)
        for i in self.items:
            a, name = i.area, i.text or (self.top(i).text if i.kind == "shape" and i.role == "" else "")
            if i.role != "paper" and (a[0] < x0 - 1.5 or a[1] < y0 - 1.5 or a[2] > x0 + w + 1.5 or a[3] > y0 + h + 1.5) and not (i.kind == "text" and i.home):
                over = max(x0 - a[0], y0 - a[1], a[2] - x0 - w, a[3] - y0 - h)
                say(f"drawn outside the canvas: {short(name) if name else 'a ' + i.kind} by {self.px(over, True)} px")
        self.contrasts()
        if not self.titled:
            say("no title for screen readers: add a <title> as the first element")
        if self.leaks:
            say("styles reach outside this drawing: " + ", ".join(self.leaks[:8])
                + ". Start each selector with the id of the svg, otherwise two drawings on one page disturb each other")
        self.faults = list(dict.fromkeys(self.faults))

    def touch(self, p, line):
        """What the end of a line touches: (box, frame, line, text) or a way in which it fails."""
        room, best = 3 + line.thick + line.reach, None
        for s in self.body:
            a = s.area
            if not (a[0] - room <= p[0] <= a[2] + room and a[1] - room <= p[1] <= a[3] + room):
                continue
            far, top = rim(s, p), self.top(s)
            if far <= room:
                rank = (top.frame, not top.text, far)
                if best is None or rank < best[0]:
                    best = (rank, "box", top)
            elif within(s.points, p) and not top.frame and (best is None or best[0][0]):
                best = ((.5, 0, far), "inside", top)
        if best:
            return best[1:]
        for other in self.lines:
            if other is not line and not (other.heads[0] or other.heads[1]) and rim(other, p) <= room:
                return "line", other
        for t in self.free:
            a = t.area
            if a[0] - 12 <= p[0] <= a[2] + 12 and a[1] - 10 <= p[1] <= a[3] + 10:
                return "text", t
        return "nothing", None

    def arrows(self):
        """Every arrow starts and ends on the edge of a shape, crosses no other, and lies on no other."""
        say, self.links = self.faults.append, []
        name = lambda hit: ("a small shape" if hit[0] == "box" else "a line" if hit[0] == "line" else "nowhere") if not hit[1] or not hit[1].text else short(hit[1].text)
        real = [b for b in self.boxes if not b.frame]
        for line in self.lines:
            line.hits = [self.touch(p, line) for p in (line.points[0], line.points[-1])]
            head = any(line.heads)
            one, two = line.hits[0][1], line.hits[1][1]
            if not head:                         # without a head it counts if it joins two boxes with names, or leaves a box and comes back to it
                if any(hit[0] not in ("box", "inside") for hit in line.hits) or one is not two and (one.text == two.text or not one.text or not two.text):
                    continue
                if one is two and (sum(map(math.dist, line.points, line.points[1:])) < 60 or not any(not within(one.points, p) and rim(one, p) > 8 for p in line.points)):
                    continue
            line.what = f"from {name(line.hits[0])} to {name(line.hits[1])}" if line.heads[1] or not head else f"from {name(line.hits[1])} to {name(line.hits[0])}"
            self.links.append(line)
        users = [x[1] for line in self.links for x in line.hits if x[0] == "box"]
        real = [b for b in real if b.text or any(b is u for u in users)]
        for line in self.links:
            named = any(getattr(hit[1], "text", "") for hit in line.hits)      # an arrow for decoration, such as the turn of a circle, joins nothing with a name
            for (kind, thing), p, tip in zip(line.hits, (line.points[0], line.points[-1]), line.heads):
                if kind == "nothing":
                    say(f"arrow end touches nothing: the arrow {line.what} ends at {self.px(p[0])},{self.px(p[1])}")
                elif kind == "inside" and named and (thing.z < line.z or tip):
                    say(f"arrow ends inside a box, not on its edge: {line.what}, {self.px(rim(thing, p))} px inside {short(thing.text)}")
            ends = [hit[1] for hit in line.hits if hit[0] in ("box", "inside")]
            for b in real:
                mine = any(b is e for e in ends)
                if mine and any(hit[0] == "inside" for hit in line.hits):
                    continue
                p = deep(b, line.points, 6 + line.thick + line.reach if mine else 1.5 + line.thick / 2)
                if p:
                    how, thing = "through its own box" if mine else "behind" if b.z > line.z else "through", short(b.text) if b.text else "a small shape"
                    say(f"arrow crosses a shape: {line.what} runs {how} {thing} at {self.px(p[0])},{self.px(p[1])}")
        for n, a in enumerate(self.links):
            for b in self.links[n + 1:]:
                long = shared(a, b)
                if long > 6 and (any(a.heads) and any(b.heads) or not any(x is y for _, x in a.hits for _, y in b.hits)):
                    say(f"two arrows share a stretch of {self.px(long)} px: {a.what} and {b.what}")

    @staticmethod
    def strikes(shape, box, room):
        """Does the edge of a shape come nearer than `room` to a rectangle?"""
        corners = [(box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3])]
        rounds, sides = list(zip(shape.points, shape.points[1:] + shape.points[:1])), list(zip(corners, corners[1:] + corners[:1]))
        near = min(min(gap(p, q, c) for c in corners) for p, q in rounds)
        near = min(near, min(min(gap(p, q, c) for c in shape.points) for p, q in sides))
        inside = any(box[0] < x < box[2] and box[1] < y < box[3] for x, y in shape.points)
        side = lambda a, b, c: (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        crossed = any(side(a, b, p) * side(a, b, q) < 0 and side(p, q, a) * side(p, q, b) < 0 for a, b in rounds for p, q in sides)
        return inside or crossed or near < room

    def labels(self, labelled):
        say = self.faults.append
        for t in self.free:
            for points, text in t.lines:
                a = min(p[0] for p in points) + 1.5, min(p[1] for p in points) + 2, max(p[0] for p in points) - 1.5, max(p[1] for p in points) - 2
                spot = Item("shape", [(a[0], a[1]), (a[2], a[1]), (a[2], a[3]), (a[0], a[3])], {}, 0)
                for line in self.lines:
                    p = not t.html and meet(line.area, a) and deep(spot, line.points, 0)
                    if p and not any(line.z < s.z < t.z and s.fill and within(s.points, p) and within(s.points, self.center(points)) for s in self.shapes):
                        say(f"a line runs through a label: {short(text)}" + (f", the arrow {line.what}" if hasattr(line, "what") else ""))
                        break
                size = (max(p[1] for p in points) - min(p[1] for p in points)) / .94
                ink = a[0], a[1] - 2, a[2], a[1] - 2 + size * (.94 if re.search(r"[gjpqy,;()\[\]{}|Q]", text) else .74)      # where the letters themselves stand
                level = abs(points[0][1] - points[1][1]) < 1
                for b in labelled:
                    if t.home is b or within(b.points, self.center(points)):
                        continue
                    if overlap(spot, b):
                        say(f"a label runs into a box: {short(text)} into {short(b.text)}")
                    elif level and not t.html and meet(ink, b.area, b.thick / 2 if b.stroke else 0) and self.strikes(b, ink, b.thick / 2 if b.stroke else 0):
                        say(f"a label touches the edge of a box: {short(text)} at {short(b.text)}")
                for s in self.shapes:
                    if s.role == "head" and level and not t.html and meet(ink, s.area) and self.strikes(s, ink, 0):
                        say(f"a label touches the head of an arrow: {short(text)}")
                        break
        rows = [(t, (min(p[0] for p in points) + 1, min(p[1] for p in points) + 3, max(p[0] for p in points) - 1, max(p[1] for p in points) - 3), text)
                for t in self.texts for points, text in t.lines]
        rows.sort(key=lambda r: r[1][0])
        for n, (t, a, text) in enumerate(rows):
            for u, b, other in rows[n + 1:]:
                if b[0] >= a[2]:
                    break
                if t is not u and meet(a, b):
                    say(f"two texts lie on each other: {short(text)} and {short(other)}")

    def contrasts(self):
        """Every text and arrow against what lies under it, in light and in dark mode."""
        for mode, items in (("light", self.items), ("dark", self.dark)):
            if items is None:
                continue
            found = {}
            arrows = {x.z for x in self.links}
            for t in items:
                line = t.kind == "line"
                if t.kind == "shape" or line and t.z not in arrows:
                    continue
                ink = t.stroke if line else t.fill
                p = t.points[len(t.points) // 2] if line and len(t.points) > 2 else self.center(t.points[:2]) if line else self.center(t.lines[0][0]) if t.lines else None
                if not ink or p is None or line and max(t.area[2] - t.area[0], t.area[3] - t.area[1]) < 20:
                    continue
                under = self.behind(items, p, t.z)
                if under is None:
                    under = ["#ffffff"] if mode == "light" else ["#14181f"]
                    self.notes.add("the background, because the file has none of its own. White was assumed" + (", and nearly black in dark mode" if self.dark else ""))
                if "?" in ink + under:
                    continue
                worst = min(contrast(a, b) for a in ink for b in under)
                if worst < (1.6 if line else 3 if t.size >= 24 or t.size >= 18.6 and t.bold else 4.5):
                    found.setdefault((line, ink[0], under[0], round(worst, 1)), []).append(t.text)
            for (line, ink, under, worst), texts in found.items():
                what = "arrow hardly visible" if line else "text unreadable" if worst < 3 else "text too pale"
                self.faults.append(f"{what} in {mode} mode: {ink} on {under}, contrast {worst} instead of {'at least 1.6' if line else '4.5'}"
                                   + ("" if line else f": {short(texts[0])}" + (f" and {len(texts) - 1} more" if len(texts) > 1 else "")))


def mixed(ink, under, part):
    """The colour that is seen where a see-through colour lies on another."""
    return "#" + "".join(f"{round(int(ink[k:k + 2], 16) * part + int(under[k:k + 2], 16) * (1 - part)):02x}" for k in (1, 3, 5))


def overlap(a, b):
    """Do two shapes lie on each other by more than a hair, without one being inside the other?"""
    if not meet(a.area, b.area, -1.5):
        return False
    inner = lambda s, big: all(within(big.points, p) or rim(big, p) < 1.5 for p in s.points)
    if inner(a, b) or inner(b, a):
        return False
    return bool(deep(a, b.points + b.points[:1], 1.5) or deep(b, a.points + a.points[:1], 1.5))


def shared(a, b):
    """How many pixels two lines run on top of each other."""
    total = 0.0
    for p, q in zip(a.points, a.points[1:]):
        for r, s in zip(b.points, b.points[1:]):
            if not meet((min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1])), (min(r[0], s[0]), min(r[1], s[1]), max(r[0], s[0]), max(r[1], s[1])), 1.5):
                continue
            long = math.dist(p, q)
            if long < .5:
                continue
            ux, uy = (q[0] - p[0]) / long, (q[1] - p[1]) / long
            far = [abs((x[0] - p[0]) * uy - (x[1] - p[1]) * ux) for x in (r, s)]
            if max(far) < 1.5:
                t = sorted((x[0] - p[0]) * ux + (x[1] - p[1]) * uy for x in (r, s))
                total += max(0, min(long, t[1]) - max(0, t[0]))
    return total


# ---------- the drawing against its source ----------

def bare(text):
    """Text without spaces and capital letters, because lines may break anywhere."""
    return re.sub(r"\s+", "", str(text)).casefold()


def compare(d, p):
    """What the text asks for and the picture lacks, and what the picture shows and the text does not hold."""
    if d.entries:
        import draw_office
        return draw_office.compare(d, p)
    if d.kind in ("table", "timeline"):
        cells = [c.rstrip("* ") if n == 0 else c for n, row in enumerate(d.rows) for c in row] + [x for date, name, more in d.events for x in (date, name, *more)]
        there = [bare(t.text) for t in p.texts] + p.spoken
        whole = "".join(there)
        return [f"not in the picture: {short(c)}" for c in cells if c and bare(c) not in there and bare(c) not in whole]
    out, name = [], lambda k: d.boxes[k].name if d.boxes[k].shape not in ("start", "end") else d.boxes[k].shape
    boxes, found = [b for b in p.boxes if not b.frame], {}
    for k, box in d.boxes.items():
        if box.shape in ("start", "end"):
            touched = [(line, n) for line in p.links for n, hit in enumerate(line.hits) if hit[0] == "box" and not hit[1].text]
            mine = [line.hits[n][1] for line, n in touched if (n == 0) == (box.shape == "start")]
            found[k] = mine[0] if mine else None
            continue
        want = {bare(box.name + " ".join(box.more)), bare(box.name)}
        hits = [b for b in boxes if bare(b.text) in want and b not in found.values()]
        if box.fields:
            hits = [b for b in boxes if b not in found.values() and b.inside and bare(min(b.inside, key=lambda t: t.area[1]).text) == bare(box.name)]
        found[k] = hits[0] if hits else None
        if not hits:
            out.append(f"a box is missing in the picture: {short(box.name)}")
            continue
        texts = [bare(t.text) for t in hits[0].inside]
        for lacking in [f[0] for f in box.fields if bare(f[0]) not in texts] + [m for m in box.more if bare(m) not in bare(hits[0].text)]:
            out.append(f"a line is missing in the box {short(box.name)}: {short(lacking)}")
        if len(hits) > sum(k2 not in found and {bare(b.name), bare(b.name + " ".join(b.more))} & want != set() for k2, b in d.boxes.items()) + 1 and d.kind != "sequence":
            out.append(f"a box stands in the picture {len(hits)} times: {short(box.name)}")
    known = [b for b in found.values() if b]
    for b in boxes:
        if b.text and not any(b is k for k in known) and not (d.kind == "sequence"):
            out.append(f"a box in the picture is not in the text: {short(b.text)}")
    key = {id(b): k for k, b in found.items() if b}
    lanes = [(p.middle(b)[0], k) for k, b in found.items() if b] if d.kind == "sequence" else []

    def end(line, n):
        """The box that a line leads to. In a sequence the life line stands for it."""
        kind, thing = line.hits[n]
        if lanes:
            x = line.points[-n][0]
            near = min(lanes, key=lambda lane: abs(lane[0] - x))
            return near[1] if abs(near[0] - x) < 4 else None
        return key.get(id(thing)) if kind in ("box", "inside") else None

    drawn, wanted = [], [x for x in d.links]
    for line in p.links:
        a, b = end(line, 0), end(line, 1)
        drawn.append([a, b, line] if line.heads[1] or not line.heads[0] else [b, a, line])
    drawn.sort(key=lambda x: x[2].area[1] if lanes else 0)
    if lanes:
        have, want = [(a, b) for a, b, _ in drawn], [(x.a, x.b) for x in wanted]
        if have != want:
            first = next((n for n, (x, y) in enumerate(zip(have + [None], want + [None])) if x != y), 0)
            told = lambda pair: f"{name(pair[0]) if pair[0] else '?'} -> {name(pair[1]) if pair[1] else '?'}" if pair else "nothing"
            said, shown = [told(pairs[first] if first < len(pairs) else None) for pairs in (want, have)]
            out.append(f"message {first + 1} differs: the text says {said}, the picture shows {shown}")
        texts = [bare(t.text) for t in p.texts]
        for x in wanted + [s for s in d.steps if s[0] in ("gap", "note")]:
            text = x.text if not isinstance(x, tuple) else x[-1]
            if text and bare(text) not in texts:
                out.append(f"a label is missing in the picture: {short(text)}")
        return out
    match = {}
    for x in wanted:
        for test in (lambda a, b, line: (a, b) == (x.a, x.b) and all(line.heads) == all(x.heads), lambda a, b, line: (a, b) == (x.a, x.b) or {a, b} == {x.a, x.b}
                     and (not any(line.heads) or all(x.heads))):
            hit = next((n for n, (a, b, line) in enumerate(drawn) if n not in match.values() and test(a, b, line)
                        and (not x.text or closest(p, line, x.text))), None)
            hit = next((n for n, (a, b, line) in enumerate(drawn) if n not in match.values() and test(a, b, line)), None) if hit is None else hit
            if hit is not None:
                match[id(x)] = hit
                break
        if id(x) not in match:
            turned = any((b, a) == (x.a, x.b) for n, (a, b, _) in enumerate(drawn) if n not in match.values())
            out.append(f"a connection {'points the wrong way' if turned else 'is missing in the picture'}: {name(x.a)} -> {name(x.b)}")
        elif all(x.heads) != all(drawn[match[id(x)]][2].heads) and any(x.heads):
            out.append(f"a connection should {'point both ways' if all(x.heads) else 'point one way only'}: {name(x.a)} -> {name(x.b)}")
        elif x.text and not closest(p, drawn[match[id(x)]][2], x.text):
            missing = bare(x.text) not in [bare(t.text) for t in p.texts]
            out.append(f"a label {'is missing in the picture' if missing else 'stands closer to another line than to its own'}: "
                       f"{short(x.text)} at {name(x.a)} -> {name(x.b)}")
    for n, (a, b, line) in enumerate(drawn):
        if n not in match.values() and (a or b) and not any((b, a) == (x.a, x.b) and id(x) not in match for x in wanted):
            out.append(f"a connection in the picture is not in the text: {line.what}")
    for title, _, members in [(g[0], n, [k for k, q in d.parent.items() if within_group(d, q, n) and k in d.boxes]) for n, g in enumerate(d.groups)]:
        frames = [b for b in p.boxes if b.frame and any(bare(t.text) == bare(title) for t in b.inside)]
        if not frames:
            out.append(f"a group is missing in the picture: {short(title)}")
            continue
        inside = {k for k, b in found.items() if b and all(within(frames[0].points, q) or rim(frames[0], q) < 1.5 for q in b.points)}
        out += [f"{short(name(k))} should stand in the group {short(title)}"
                for k in sorted(set(members) - inside)] + [f"{short(name(k))} stands in the group {short(title)}, but does not belong to it"
                                                           for k in sorted(inside - set(members))]
    return out


def within_group(d, q, n):
    while q is not None:
        if q == n:
            return True
        q = d.parent.get(q)
    return False


def closest(p, line, text):
    """Does a label with this text stand closer to this line than to any other?"""
    for t in p.texts:
        if bare(t.text) == bare(text):
            a = t.area
            spots = [(a[0], a[1]), (a[2], a[1]), (a[0], a[3]), (a[2], a[3]), ((a[0] + a[2]) / 2, a[1]), ((a[0] + a[2]) / 2, a[3]), (a[0], (a[1] + a[3]) / 2),
                     (a[2], (a[1] + a[3]) / 2)]
            box = Item("shape", [(a[0], a[1]), (a[2], a[1]), (a[2], a[3]), (a[0], a[3])], {}, 0)
            far = lambda other: min([rim(other, s) for s in spots] + [0 if deep(box, other.points, 0) else 1e9] + [rim(box, q) for q in other.points])
            mine = far(line)
            if mine < 40 and all(other is line or far(other) >= mine - 1 for other in p.links):
                return True
    return False
