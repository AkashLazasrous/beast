#!/usr/bin/env python3
"""Holds texts and pages to one small brand file. Standard library, no network. Writes nothing without --write.

start             propose a brand file from the colours, fonts, names and words that the project already uses
check PATH ...    colours, fonts, names, words and contrast that do not fit the brand file (- reads a text from standard input)
fix PATH ...      show the safe corrections: names, and colours that are one or two steps off. --write saves them
contrast A B      the contrast of a text colour on a background, and what it is enough for
tokens [--json]   the colours and fonts of the brand file as CSS variables, or as design tokens in JSON
"""
import sys
sys.dont_write_bytecode = True
import argparse, bisect, collections, colorsys, contextlib, difflib, functools, itertools, json, math, os, re, shutil
from pathlib import Path
from urllib.parse import unquote
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # With PYTHONSAFEPATH=1 Python does not look here by itself
from shared import GENERATED, SKIP_DIRS, clean, decode, git, kind_of, mask, patient, piped, read_text, root, setup, slash, start

NAMED = dict(re.findall(r"(\w+) (\w+)", """
aliceblue f0f8ff antiquewhite faebd7 aqua 00ffff aquamarine 7fffd4 azure f0ffff beige f5f5dc bisque ffe4c4 black 000000 blanchedalmond ffebcd blue 0000ff
blueviolet 8a2be2 brown a52a2a burlywood deb887 cadetblue 5f9ea0 chartreuse 7fff00 chocolate d2691e coral ff7f50 cornflowerblue 6495ed cornsilk fff8dc
crimson dc143c cyan 00ffff darkblue 00008b darkcyan 008b8b darkgoldenrod b8860b darkgray a9a9a9 darkgreen 006400 darkgrey a9a9a9 darkkhaki bdb76b darkmagenta 8b008b
darkolivegreen 556b2f darkorange ff8c00 darkorchid 9932cc darkred 8b0000 darksalmon e9967a darkseagreen 8fbc8f darkslateblue 483d8b darkslategray 2f4f4f
darkslategrey 2f4f4f darkturquoise 00ced1 darkviolet 9400d3 deeppink ff1493 deepskyblue 00bfff dimgray 696969 dimgrey 696969 dodgerblue 1e90ff firebrick b22222
floralwhite fffaf0 forestgreen 228b22 fuchsia ff00ff gainsboro dcdcdc ghostwhite f8f8ff gold ffd700 goldenrod daa520 gray 808080 green 008000 greenyellow adff2f
grey 808080 honeydew f0fff0 hotpink ff69b4 indianred cd5c5c indigo 4b0082 ivory fffff0 khaki f0e68c lavender e6e6fa lavenderblush fff0f5 lawngreen 7cfc00
lemonchiffon fffacd lightblue add8e6 lightcoral f08080 lightcyan e0ffff lightgoldenrodyellow fafad2 lightgray d3d3d3 lightgreen 90ee90 lightgrey d3d3d3
lightpink ffb6c1 lightsalmon ffa07a lightseagreen 20b2aa lightskyblue 87cefa lightslategray 778899 lightslategrey 778899 lightsteelblue b0c4de lightyellow ffffe0
lime 00ff00 limegreen 32cd32 linen faf0e6 magenta ff00ff maroon 800000 mediumaquamarine 66cdaa mediumblue 0000cd mediumorchid ba55d3 mediumpurple 9370db
mediumseagreen 3cb371 mediumslateblue 7b68ee mediumspringgreen 00fa9a mediumturquoise 48d1cc mediumvioletred c71585 midnightblue 191970 mintcream f5fffa
mistyrose ffe4e1 moccasin ffe4b5 navajowhite ffdead navy 000080 oldlace fdf5e6 olive 808000 olivedrab 6b8e23 orange ffa500 orangered ff4500 orchid da70d6
palegoldenrod eee8aa palegreen 98fb98 paleturquoise afeeee palevioletred db7093 papayawhip ffefd5 peachpuff ffdab9 peru cd853f pink ffc0cb plum dda0dd
powderblue b0e0e6 purple 800080 rebeccapurple 663399 red ff0000 rosybrown bc8f8f royalblue 4169e1 saddlebrown 8b4513 salmon fa8072 sandybrown f4a460 seagreen 2e8b57
seashell fff5ee sienna a0522d silver c0c0c0 skyblue 87ceeb slateblue 6a5acd slategray 708090 slategrey 708090 snow fffafa springgreen 00ff7f steelblue 4682b4
tan d2b48c teal 008080 thistle d8bfd8 tomato ff6347 turquoise 40e0d0 violet ee82ee wheat f5deb3 white ffffff whitesmoke f5f5f5 yellow ffff00 yellowgreen 9acd32"""))

UNDECIDED = "not decided"
# The headings of the brand file and the columns under them
TABLES = {"Colours": ["Role", "Name", "Value"], "Fonts": ["Use", "Font", "Fallbacks"], "Names": ["Write", "Not"], "Words": ["Avoid", "Better"]}
Colour = collections.namedtuple("Colour", "rgb alpha rounded")  # rounded: a notation that is not exact, so it may be off by 2
Rule = collections.namedtuple("Rule", "path rows")  # What one selector, element or object sets. A row: (property, value, position, full name)
Finding = collections.namedtuple("Finding", "kind page at found advice edit")

# ---------- colours ----------

hexa = lambda rgb: "#%02X%02X%02X" % rgb
whole = lambda channels: tuple(min(255, max(0, round(v))) for v in channels)
steps = lambda a, b: max(abs(x - y) for x, y in zip(a, b))
told = lambda r: f"{math.floor(r * 100 + 1e-9) / 100:.2f}"  # Rounded down, so that 4.499 never reads as a pass
is_shade = lambda c: not c.alpha or c.alpha < 1 and c.rgb in ((0, 0, 0), (255, 255, 255))  # Shadow and light, not a colour


def apart(a, b):
    """How different two colours look: from about 2 one can see it, black to white is 100."""
    red = (a[0] + b[0]) / 512
    return math.sqrt((2 + red) * (a[0] - b[0]) ** 2 + 4 * (a[1] - b[1]) ** 2 + (3 - red) * (a[2] - b[2]) ** 2) / 7.65


def ratio(a, b):
    """Contrast after WCAG 2, from 1 to 21."""
    linear = lambda c: c / 3294.6 if c <= 10 else ((c / 255 + 0.055) / 1.055) ** 2.4
    x, y = sorted(0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b) for r, g, b in (a, b))
    return (y + 0.05) / (x + 0.05)


def oklch(light, chroma, hue):
    """OKLCH to red, green and blue, through what the three kinds of cones in the eye see."""
    a, b = chroma * math.cos(math.radians(hue)), chroma * math.sin(math.radians(hue))
    cones = [(light + p * a + q * b) ** 3 for p, q in ((0.3963377774, 0.2158037573), (-0.1055613458, -0.0638541728), (-0.0894841775, -1.291485548))]
    rows = (4.0767416621, -3.3077115913, 0.2309699292), (-1.2684380046, 2.6097574011, -0.3413193965), (-0.0041960863, -0.7034186147, 1.707614701)
    return [255 * (12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055) for v in (sum(p * c for p, c in zip(row, cones)) for row in rows)]


def parse(text):
    """A colour in any usual notation, or None if it cannot be read."""
    t = text.strip().lower()
    t = "#" + NAMED[t] if t in NAMED else t
    if re.fullmatch(r"#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})", t):
        h = "".join(c * 2 for c in t[1:]) if len(t) < 6 else t[1:]
        return Colour(tuple(bytes.fromhex(h[:6])), int(h[6:] or "ff", 16) / 255, False)
    m = re.fullmatch(r"(rgb|hsl|oklch)a?\(([^()]+)\)", t)
    parts = re.split(r"\s*[,/]\s*|\s+", m.group(2).strip()) if m else []
    number = lambda p, full: 0.0 if p == "none" else float(p[:-1]) / 100 * full if p[-1:] == "%" else float(p[:-3] if p.endswith("deg") else p)
    share = lambda p: min(1, max(0, number(p.rstrip("%"), 1) / 100))
    try:
        one, two, three, alpha = parts + ["1"] * (len(parts) == 3)
        rgb = {"rgb": lambda: [number(p, 255) for p in (one, two, three)], "oklch": lambda: oklch(number(one, 1), number(two, 0.4), number(three, 360)),
               "hsl": lambda: [255 * x for x in colorsys.hls_to_rgb(number(one, 360) / 360 % 1, share(three), share(two))]}[m.group(1)]()
        return Colour(whole(rgb), min(1, max(0, number(alpha, 1))), m.group(1) != "rgb" or one[-1] == "%")
    except (ValueError, OverflowError):
        return None


def one_slip(a, b):
    """Whether two words differ by one letter that is wrong, missing, extra or swapped with the next."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return a[i + 1:] == b[i + 1:] or a[i:] == b[i + 1:] or a[i + 1:] == b[i:] or a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:]


# ---------- reading files ----------

KINDS = {ending: kind for kind, endings in {
    "css": "css scss less pcss", "svg": "svg", "md": "md mdx markdown", "text": "txt text", "json": "json jsonc json5 webmanifest", "hash": "py rb",
    "html": "html htm xhtml vue svelte astro php erb hbs handlebars njk liquid jinja jinja2 j2 twig ejs mjml jsp",
    "code": "js mjs cjs jsx ts mts cts tsx cs java kt go swift dart rs scala"}.items() for ending in endings.split()}
PICTURE = re.compile(r"\.(?:svg|png|jpe?g|gif|webp|avif|ico|eps|ai|pdf)$", re.I)
FOREIGN = re.compile(r"(?:^|/)(?:vendors?|bower_components|pods)/|third[_-]?party|(?:^|[/_-])(?:licen[cs]es?|notices?|ofl)(?:\.(?:txt|md))?$|"
                     r"(?:^|/)(?:requirements[\w.-]*|robots|cmakelists)\.txt$|(?:^|/)(?:bootstrap|normalize|jquery|font-?awesome|foundation|bulma|animate|swiper|slick|"
                     r"select2|leaflet|katex|prism|highlight)[\w.-]*\.(?:css|js)$", re.I)
BUNDLED = re.compile(r"/\*![^*]{0,400}(?:licen[cs]e|\bv?\d+\.\d)|@license|@preserve", re.I)
STRING = r"\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'"
SLASHES = re.compile(r"//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)|(" + STRING + r"|`(?:[^`\\]|\\[\s\S])*`)")  # A comment, or a string as group 1
HASHES = re.compile(r"#[^\n]*|\"\"\"[\s\S]*?(?:\"\"\"|\Z)|(" + STRING + ")")
HIDES = r"(?<![\w\\)\]}])(?:" + STRING + r")|`(?:[^`\\]|\\[\s\S])*(?:`|\Z)|/\*[\s\S]*?(?:\*/|\Z)|(?<![:\w])//[^\n]*|"  # A brace in these closes nothing
BRACES, ROUND = re.compile(HIDES + "[{}]"), re.compile(HIDES + "[()]")
HEREDOC = re.compile(r"<<<[\"']?(\w{1,60})[\"']?[ \t\r]*\n([\s\S]{0,8000}?)\n[ \t]*\1\b")  # A long text in PHP
PHP_END = re.compile(HEREDOC.pattern + r"|\"(?:[^\"\\]|\\[\s\S])*(?:\"|\Z)|'(?:[^'\\]|\\[\s\S])*(?:'|\Z)|/\*[\s\S]*?(?:\*/|\Z)|(?://|#(?!\[))(?:[^\n?]|\?(?!>))*|(\?>)")  # Group 3
TAG = re.compile(r"</?([A-Za-z][\w:.-]{0,60})(?:[^<>\"']|\"[^\"]*\"|'[^']*')*>")
ELEMENT = re.compile("</?>|" + TAG.pattern)
VOID = set("area base br col embed hr img input link meta source track wbr".split())
PAINTED = {**{k: k for k in "fill stroke stop-color flood-color color font-family font-size font-weight".split()}, "bgcolor": "background-color", "face": "font-family"}
ATTRIBUTE = re.compile(r"(?<=[\s\"'])(style|alt|title|placeholder|aria-label|label|content|" + "|".join(PAINTED) +
                       r")\s{0,9}=\s{0,9}(\"[^\"]*\"|'[^']*'|[^\s\"'>]+)", re.I)
INLINE = set("a abbr b bdi bdo big cite dfn em font i ins mark q s small span strong sub sup time tspan u wbr".split())
PAINT = re.compile(r"colou?r|background|\bbg|fill|stroke|border|outline|shadow|gradient|tint|palette|swatch|theme|\bvalue$|\bhex", re.I)
SURE = re.compile(r"\s*(?:#(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)(?:[0-9a-f]{6}|[0-9a-f]{8})|(?:rgb|hsl|oklch)a?\([^()]{1,120}\))\s*", re.I)  # A colour in any surroundings
FAMILY = re.compile(r"font(?:s|[-_]?famil\w*)[\"']?\s*[:=]\s*(?:\[[^\]]*|\{[^{}]*)?$", re.I)
QUERY = re.compile(r"\bselect\b[\s\S]{1,400}\bfrom\b|\binsert\s+into\b|\bupdate\b[\s\S]{1,200}\bset\b|\bdelete\s+from\b|"
                   r"\b(?:create|alter|drop)\s+(?:table|view|index)\b", re.I)
QUOTED = re.compile(r"\u201c[^\u201c\u201d\x01]{1,600}\u201d|\u201e[^\u201c\u201d\u201e\x01]{1,600}[\u201c\u201d]|\u00ab[^\u00ab\u00bb\x01]{1,600}\u00bb|"
                    r"(?<![\w\"])\"(?=[^\s\"])(?:[^\"\n\x01]|\n(?![^\S\n]*\n)){1,600}(?<=\S)\"(?!\w)|(?<![\w'])'(?=[^\s'])(?!(?:s|n|em|tis|twas|til|cause|\d\ds)\b)(?:[^'\n\x01]|(?<=\w)'(?=\w)){1,600}(?<=\S)'(?!\w)", re.I)
NOT_WORDS = [re.compile(p) for p in (  # Links, addresses, paths, and gaps that a program fills
    r"\b(?:https?|ftp|file)://[^\s<>\"'`]+|\b(?:mailto:|www\.|(?:[\w-]{1,63}\.){1,5}(?!js/)[a-z]{2,10}/)[^\s<>\"'`]+",
    r"(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+",
    r"(?<!\S)[^\s/\\]{0,80}(?:[/\\][^\s/\\]{0,80}){2,20}", r"\{[^{}\n]{0,300}\}|%\(\w{1,60}\)")]
blank = lambda text, fill=" ": re.sub(r"[^\n]+", lambda m: fill * len(m.group()), text)
spaces = lambda m: blank(m.group())
label = lambda text: " ".join(text.split()).casefold()  # Links find their address by it, whatever the capitals
anchor = lambda heading: re.sub(r"\s", "-", re.sub(r"[^\w\s-]", "", heading).strip().lower())  # The name that a heading gets for links


def cut(text, start, end, use=None, keep=False):
    """Blank what stands between two patterns, in place, so that every position stays true. `use` gets the inside and its position. With `keep`, what it returns stays."""
    out, at, start, end = [], 0, re.compile(start, re.I | re.M), re.compile(end, re.I | re.M)
    while True:
        a = start.search(text, at)
        b = end.search(text, a.end()) if a else None
        if not b:
            return "".join(out) + text[at:]
        shown = use(text[a.end():b.start()], a.end()) if use else None
        out += [text[at:a.start()], blank(a.group()) + shown + blank(b.group()) if keep else blank(text[a.start():b.end()])]
        at = max(b.end(), a.start() + 1)


def closing(text, at, signs=BRACES):
    """The position behind the brace or bracket that closes the one at `at`, or 0."""
    depth = 0
    for m in signs.finditer(text, at):
        depth += {"{": 1, "(": 1, "}": -1, ")": -1}.get(m.group(), 0)
        if not depth:
            return m.end()
    return 0


def closed(text, start, signs=BRACES):
    """(match, end) of what begins with `start` and goes to the brace or bracket that closes it, one behind the other. Ten that nothing closes are enough."""
    at, open_ = 0, 0
    while open_ < 10 and (m := re.compile(start).search(text, at)):
        end = closing(text, m.end() - 1, signs)
        open_ += not end
        at = end or m.end()
        if end:
            yield m, end


def php(text, use, last):
    """Blank the programs in <? ?>, apart from what `use` returns. A ?> in a string or a comment ends none. `last`: the last one may stay open."""
    out, at = [], 0
    while (start := text.find("<?", at)) >= 0:
        end = next((m.start(3) for m in PHP_END.finditer(text, start + 2) if m.group(3)), len(text))
        if end == len(text) and not last:
            break
        out += [text[at:start], "  ", use(text[start + 2:end], start + 2), " " * len(text[end:end + 2])]
        at = min(end + 2, len(text))
    return "".join(out) + text[at:]


def elements(text):
    """[start, end] of the elements that stand side by side in a program, such as both <p> in `a ? <p>1</p> : <p>2</p>`."""
    bare, at = [], 0
    for m, end in closed(text, r"=\{"):  # A > in a value ends no tag
        bare += [text[at:m.start()], blank(text[m.start():end])]
        at = end
    bare, found, level = "".join(bare) + text[at:], [], 0
    for m in ELEMENT.finditer(bare):
        if level or not bare[m.start() - 1:m.start()].isalnum():  # map<Item>(...) is none
            found += [] if level else [[m.start(), 0]]
            level += -bool(level) if m.group()[1] == "/" else 0 if m.group().endswith("/>") or (m.group(1) or "").lower() in VOID else 1
            found[-1][1] = m.end()
    return found


def mark(mask, start, end):
    mask[start:end] = b"\1" * (end - start)


class Page:
    """A file, its style declarations, and `shown`: the text in place, with everything blanked that readers do not see."""

    def __init__(self, path, name, text, kind=None):
        self.path, self.name, self.text, self.kind = path, name, text, kind or KINDS[name.rsplit(".", 1)[-1].lower()]
        self.names, self.quoted = bytearray(len(text)), bytearray(len(text))  # 1 where a name stands, or somebody is quoted
        self.tied = bytearray(len(text))  # 1 where a program or a link depends on the text
        self.jsx = name.endswith((".astro", ".svelte", ".mdx"))  # Pages with programs in braces
        self.starts = [0] + [m.end() for m in re.finditer("\n", text)]
        self.rules = [Rule("", [("fill", m.group(1), m.start(1), "") for m in re.finditer(r"\w-\[(#[0-9a-fA-F]{3,8})\]", text)])]  # Tailwind writes bg-[#1F5C7A]
        self.shown = {"css": self.css, "svg": self.markup, "html": self.markup, "md": self.markdown, "text": self.plain}.get(self.kind, self.source)(text)
        for pattern in NOT_WORDS:
            self.shown = pattern.sub(spaces, self.shown)
        for m in QUOTED.finditer(self.shown):
            mark(self.quoted, *m.span())

    def place(self, at):
        return f"{self.name}:{bisect.bisect_right(self.starts, at)}"

    def css(self, text, base=0, rule=None):
        """Collect the declarations of a style sheet. With `rule`, the text is what stands inside one rule."""
        for start, end in ((r"/\*", r"\*/|\Z"), (r"(?<=url\()\s*\"", r"\"\s*\)"), (r"(?<=url\()\s*'", r"'\s*\)"), (r"(?<=url\()", r"\)"), (r"#\{", r"\}")):
            text = cut(text, start, end)
        text = re.sub(r"(?<!:)//[^\n]*", spaces, text) if self.name.endswith((".scss", ".less")) else text
        stack, start = [rule or Rule("", [])], 0
        self.rules += [] if rule else stack
        for m in re.finditer(r"[{};]|" + STRING, text + ";"):
            piece, sign = text[start:m.start()], m.group()
            if sign == "{":
                stack.append(Rule((stack[-1].path + " " + " ".join(piece.split()))[-300:].strip(), []))
                self.rules.append(stack[-1])
            elif sign in ";}":
                name, colon, value = piece.partition(":")
                if colon and name.strip():
                    name = name.split()[-1]
                    stack[-1].rows.append((name if is_variable(name) else name.lower(), value, base + m.start() - len(value), name))
                if sign == "}" and len(stack) > 1:
                    stack.pop()
            start = m.end() if sign in "{};" else start
        return ""

    def markup(self, text, base=0):
        """Collect the styles of HTML or SVG, also inside Markdown. Returns the text that readers see, in place."""
        program = lambda inside, at: self.program(inside, base + at)
        if self.kind == "html":  # The languages of templates
            text = cut(text, r"\A---[ \t\r]*$", r"^---[ \t\r]*$", lambda inside, at: self.source(inside, base + at))
        if self.kind == "html" and not self.jsx:
            for start, end in ((r"(?<!\{)\{#", r"#\}"), (r"\{\{!?--", r"--\}\}"), (r"\{%-?\s{0,9}comment\b", r"\bendcomment\b"), (r"\{\{", r"\}\}"), (r"\{%", r"%\}"), (r"=\{", r"\}+(?=[\s/>])")):
                text = cut(text, start, end)
        text = cut(cut(text, "<!--", r"-->|\Z"), "<!", r">|\Z")
        text = cut(php(text, program, self.kind == "html"), "<%", "%>", program, True)
        text = self.blade(text, base) if self.name.endswith(".blade.php") else text
        text = cut(text, r"<style\b[^<>]*>", "</style", lambda inside, at: self.css(inside, base + at))
        text = cut(text, r"<script\b[^<>]*>", "</script", lambda inside, at: self.source(inside, base + at))
        text = self.braces(text, base) if self.jsx else text
        for name in ("pre", "code", "samp", "kbd", "var", "tt"):
            text = cut(text, rf"<{name}\b", rf"</{name}\b")
        cut(text, r"<(?:blockquote|q)\b", r"</(?:blockquote|q)\b", lambda inside, at: mark(self.quoted, base + at, base + at + len(inside)))
        cut(text, r"<option\b(?![^<>]*[\s:]value\s*=)[^<>]*>", "<", lambda inside, at: mark(self.tied, base + at, base + at + len(inside)))  # Its text is what a form sends
        return TAG.sub(lambda m: self.tag(m.group(), base + m.start(), m.group(1).lower()), text)

    def program(self, text, at):
        """A piece of program in a page: blank, apart from the sentences in its strings. A person changes those, because the program may depend on them."""
        mark(self.tied, at, at + len(text))
        texts, bare = list(HEREDOC.finditer(text)), text
        for m in texts:
            bare = bare[:m.start()] + blank(m.group()) + bare[m.end():]
        shown = self.source(bare, at).replace("\x01", " ")
        for m in texts:
            shown = shown[:m.start(2)] + self.markup(re.sub("<[?%]", "  ", m.group(2)), at + m.start(2)) + shown[m.end(2):]
        return shown

    def braces(self, text, base, deep=0):
        """Blank the programs in the braces of Astro, Svelte and MDX, over as many lines as they take. The elements in them are a page again."""
        out, at = [], 0
        for start, end in closed(text, r"(?<!\\)\{"):
            a, shown = start.end(), " "
            for b, c in ((start.end() + b, start.end() + c) for b, c in (elements(text[a:end - 1]) if deep < 20 else ())):
                shown += self.program(text[a:b], base + a) + self.braces(text[b:c], base + b, deep + 1)
                a = c
            shown += self.program(text[a:end - 1], base + a) + " "
            out += [text[at:start.start()], blank(shown) if text[start.start() - 1:start.start()] == "=" else shown]
            at = end
        return "".join(out) + text[at:]

    def blade(self, text, base):
        """Blank the orders of Blade: @php ... @endphp and @if (...)."""
        text, out, at = cut(text, r"(?<![\w@])@php\b(?!\s{0,9}\()", r"@endphp\b", lambda inside, at: self.program(inside, base + at), True), [], 0
        for m, end in closed(text, r"(?<![\w@])@\w{1,40}[ \t]{0,9}\(", ROUND):
            out += [text[at:m.start()], blank(m.group()), self.program(text[m.end():end - 1], base + m.end()), " "]
            at = end
        return "".join(out) + text[at:]

    def tag(self, tag, base, name):
        """Collect the styles of one tag. Returns what readers see of it."""
        if self.kind == "md" and not self.jsx and re.search(r"\n\s*\n", self.text[base:base + len(tag)]):
            return tag  # A lone < in a sentence
        rule, seen, about = Rule(name, []), [], re.search(r"theme-color|description|title|site_name", tag) if name == "meta" else None
        self.rules.append(rule)
        for m in ATTRIBUTE.finditer(tag):
            marks = m.group(2)[0] in "\"'"
            key, value, at = m.group(1).lower(), m.group(2)[1:-1] if marks else m.group(2), m.start(2) + marks
            if key == "style":
                self.css(re.sub(r"&(?:quot|apos|#39|#34);", spaces, value), base + at, rule)
            elif key in PAINTED or key == "content" and about and about.group() == "theme-color":
                if key != "color" or name == "font" or value[:1] == "#":
                    rule.rows.append((PAINTED.get(key, "color"), value, base + at, key))
            elif key != "content" or about:
                seen.append((value, at))
        out = blank(tag, " " if name in INLINE and not seen else "\x01")
        for value, at in seen:
            out = out[:at] + value + out[at + len(value):]
        return out

    def plain(self, text):
        for m in re.finditer(r"(?m)^ {0,3}>[^\n]*(?:\n {0,3}>[^\n]*)*", text):
            if "[!" not in m.group()[:20]:  # > [!NOTE] is a box, not a quotation
                mark(self.quoted, *m.span())
        return text

    def markdown(self, text):
        """Blank the settings, code and link targets, then read it as text with tags."""
        head = re.match(r"---[ \t]*\r?\n[\s\S]{0,20000}?\n---[ \t]*(?=\r?\n|\Z)", text)
        if head:
            text = re.sub(r"(?m)^(?!(?:title|subtitle|description|summary|excerpt):)[^\n]+|^\w+:", spaces, head.group()) + text[head.end():]
        for fence in ("`{4,}", "`{3,}", "~{3,}"):
            text = cut(text, rf"^[ \t>]{{0,40}}(?:(?:[-*+]|\d{{1,9}}[.)])[ \t]{{1,9}})?{fence}[^`\n]*$", rf"^[ \t>]{{0,40}}{fence}[ \t\r]*$|\Z")
        text = re.sub(r"(?m)^(?![ \t>]|[-*+] |\d+[.)] )[^\n]+\n[ \t\r]*\n((?:(?: {4}|\t)[^\n]*(?:\n|\Z)|[ \t\r]*\n)+)",
                      lambda m: text[m.start():m.start(1)] + blank(m.group(1)), text)  # Code that is only indented
        text = re.sub(r"(?<!`)(`{1,3})(?!`)(?:[^\n]|\n(?![^\S\n]*\n)){1,1000}?(?<!`)\1(?!`)", spaces, text)
        labels = {label(name) for name in re.findall(r"(?m)^[ \t>]{0,9}\[([^\]\n]{1,200})\]:", text)}
        for m in re.finditer(r"\[\[[^\[\]\n]{1,200}\]\]|\[([^\[\]]{1,200})\](?!\()", text):
            if not m.group(1) or label(m.group(1)) in labels:
                mark(self.tied, *m.span())
        text = re.sub(r"\]\[([^\]]{0,200})\]", lambda m: m.group() if m.group(1) and label(m.group(1)) not in labels else blank(m.group()), text)
        for pattern in (r"\]\((?:[^()\n]|\([^()\n]{0,200}\)){0,1000}\)", r"\[\^[^\]\n]{1,200}\]", r"(?m)^[ \t>]{0,9}\[[^\]\n]{1,200}\]:[^\n]*",
                        r"(?m)^import (?:\{[^{}]{0,2000}\}[^\n]*|[^\n]{0,300}?['\"][^\n]*)",  # MDX. A block ends with an empty line
                        r"(?m)^export (?:(?:default|const|let|var|function|async|class)\b|[{*])[^\n]*(?:\n(?![ \t\r]*$)[^\n]*)*"):
            text = re.sub(pattern, spaces, text)
        return self.markup(self.plain(text))

    def source(self, text, base=0):
        """Collect the colours and fonts in the strings of a program or of JSON. Returns the sentences in place, with the code blanked."""
        jsx = re.finditer(r"(?<![=-])>([^<>{}=;]{2,2000})(?=[<{])", text) if self.name.endswith(("sx", ".js")) else ()
        last, spans = 0, [(m.start(1), m.group(1)) for m in jsx if re.search(r"[^\W\d_]{2}", m.group(1))]
        for m in (HASHES if self.kind == "hash" else SLASHES).finditer(text):
            value, at, before = (m.group(1) or "")[1:-1], m.start() + 1, text[max(m.start() - 300, 0):m.start()]
            if not value or re.match(r"\s{0,9}:", text[m.end():m.end() + 10]) and before.rstrip()[-1:] in ("", "{", ","):
                continue  # A comment or a key
            if not last or re.search(r"[{}]", text[last:m.start()]):
                self.rules.append(Rule("", []))
            rows, last, line = self.rules[-1].rows, m.end(), before[before.rfind("\n") + 1:]
            key = (re.findall(r"([\w$-]+)(?:[\"']?\s*[:=](?![=>])|[\"']\s*=>)", line) or [""])[-1]
            if "ont" in before and FAMILY.search(before):
                if before.rstrip()[-1:] != ",":  # The first choice of a list
                    rows.append(("font-family", value, base + at, key))
            elif re.search(r"</?[a-z][\w-]{0,40}[\s>/]", value, re.I):
                spans.append((at, self.markup(value, base + at)))
            elif re.search(r"#[0-9a-f]{3}|\b(?:rgb|hsl|oklch)a?\(", value[:2000], re.I) or value in NAMED and re.search(r"[a-z]Color$|^background$|^fill$|^stroke$", key):
                name = ".".join((re.findall(r"([\w$-]+)[\"']?\s*[:=]\s*[\[{]", before) or [""])[-1:] + [key])  # What stands around it often has the real name
                if SURE.fullmatch(value) or PAINT.search(name if key else name + line[-60:]):  # "#facade" can be a place in a page
                    rows.append((re.sub(r"(?<=[a-z0-9])[A-Z]", lambda c: "-" + c.group(), key).lower() or "color", value, base + at, name))
            elif m.group()[0] == "`" and re.search(r"[\w-]\s{0,5}:[^:;{}]{1,200};", value):
                self.css(cut(value, r"\$\{", r"\}"), base + at)
            elif not re.search(r"class(?:name)?s?$", key, re.I) and for_readers(value, key):
                spans.append((at, value))
        out, at = [], 0
        for start, shown in sorted(spans):
            if start >= at:
                out += [blank(text[at:start], "\x01"), shown]
                at = start + len(shown)
        return "".join(out) + blank(text[at:], "\x01")


def for_readers(value, key):
    """Whether a string in code is a sentence or a label, and not a key, a path, a query or a list of classes."""
    if not re.search(r"[^\W\d_]{2}", value) or QUERY.search(value) or len(value) > 5000:
        return False
    if re.search(r"[^\W\d_]{2}[,;:.!?]?\s+[^\W\d_]", value):
        parts = value.split()
        return value != value.lower() or sum(bool(re.search(r"\w[-:_/]\w|\d", p)) for p in parts) * 3 < len(parts)
    labels = r"title|label|text|name|head|caption|description|message|button|alt$|placeholder|brand|company|product|author|subject"
    return value != value.lower() and bool(re.search(labels, key, re.I))


def files_in(folder):
    """What git knows of a folder, so that ignored files stay out. Without git, everything but the usual working folders."""
    names = [n for n in (git("ls-files", "-z", "--cached", "--others", "--exclude-standard", cwd=folder) or "").split("\0") if n]
    for base, dirs, files in os.walk(folder) if not names else ():
        files += [d + "/" for d in dirs if d in SKIP_DIRS and d[0] not in "._"]
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        names += [slash(os.path.relpath(base, folder) + "/" + f) for f in files]
    return sorted(set(names))


def collect(paths, rest, brand=None):
    """Read the files. What is not read is listed in `rest`, by reason. A file that the user names is read in any case."""
    pages, done = [], {os.path.realpath(brand)} if brand else set()
    for given in paths:
        if given == "-":
            pages.append(Page(None, "text", piped(), "md"))
            continue
        for n in files_in(given) if Path(given).is_dir() else [""] if Path(given).is_file() else sys.exit(f"Not found: {given}"):
            path, name = Path(given, n) if n else Path(given), slash(os.path.normpath(os.path.join(given, n)))
            if n.endswith("/"):
                rest["NOT READ, third-party, generated or a test"].append(name + "/")
            if os.path.realpath(path) in done or n and (path.is_symlink() or not path.is_file()):
                continue
            done.add(os.path.realpath(path))
            rest["pictures"] += [name] if PICTURE.search(name) else []
            kind = KINDS.get(name.rsplit(".", 1)[-1].lower())
            foreign = n and (set(n.split("/")[:-1]) & SKIP_DIRS or GENERATED.search(n) or FOREIGN.search(n) or kind_of(n) == "test")
            text = read_text(path, 2_000_000 if n else 20_000_000) if kind and not foreign else ""
            if text and n and kind in ("css", "code", "json") and (len(text) > 1000 * (text.count("\n") + 1) or BUNDLED.search(text[:800])):
                foreign = True
            if kind and not foreign and text is not None:
                pages.append(Page(path, name, text))
            elif foreign or kind or not PICTURE.search(name):
                why = "third-party, generated or a test" if foreign else "too large, no text or no permission" if kind else "another kind of file"
                rest[f"NOT READ, {why}"].append(name)
    return pages


# ---------- what a declaration says ----------

MARK = re.compile(r"#[0-9a-f]{3,9}(?![\w-])|\b(?:rgba?|hsla?|oklch|oklab|lab|lch|hwb|color)\([^()]{1,120}\)|(?<![\w$@.#/-])[a-z]{3,20}(?![\w(./-])", re.I)
GENERIC = set("serif sansserif monospace cursive fantasy math emoji inherit initial unset revert none default".split())
SYSTEM = GENERIC | set("""systemui uiserif uisansserif uimonospace uirounded applesystem blinkmacsystemfont segoeui roboto helveticaneue helvetica arial notosans
liberationsans oxygen ubuntu cantarell firasans droidsans georgia times timesnewroman cambria couriernew courier consolas menlo monaco sfmono sfprotext sfprodisplay
liberationmono dejavusansmono applecoloremoji segoeuiemoji segoeuisymbol notocoloremoji verdana tahoma trebuchetms lucidagrande lucidaconsole""".split())
is_variable = lambda prop: prop[:2] == "--" or prop[0] in "$@"


def colours_of(row):
    """Every colour that a declaration names: (position, as written, Colour or None if it cannot be read)."""
    prop, value, at, _ = row
    inside = value.strip()
    if re.match(r"content$|font|animation|transition|grid|will-|counter|quotes", prop):
        return
    if prop[:2] == "--" and re.fullmatch(r"[\d.]{1,9}(?:deg)?\s+[\d.]{1,9}%\s+[\d.]{1,9}%", inside):  # Component libraries keep only the numbers of hsl()
        yield at + value.index(inside), inside, parse(f"hsl({inside})")
        return
    for m in MARK.finditer(cut(re.sub(STRING, spaces, value), r"(?<=url\()", r"\)")):
        t = m.group()
        if t[0] == "#" or t[-1] == ")" and (parse(t) or not re.search(r"[$@]|\bfrom\b", t)):
            yield at + m.start(), t, parse(t)
        elif t[-1] == ")":
            yield from ((at + m.start() + h.start(), h.group(), parse(h.group())) for h in re.finditer(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b", t))
        elif t.lower() in NAMED and (PAINT.search(prop) or is_variable(prop) and t == inside):
            yield at + m.start(), t, parse(t)


def plain_font(name):
    """SourceSans3-Bold, Source Sans 3 Variable and source-sans-3 are one font."""
    cuts = r"variable|vf|fallback|thin|(?:extra-?|semi-?|demi-?)?(?:light|bold)|regular|book|medium|black|heavy|italic|oblique|normal"
    return re.sub(r"[^a-z0-9]", "", re.sub(rf"(?i)(?:[\s_-]*(?:{cuts}))+$", "", name[:80]).lower())


def fonts_of(row):
    """The fonts that a declaration sets, first choice first."""
    prop, value, _, _ = row
    value = re.sub(r"!\s*(?:important|default)|[\w-]+\([^()]{0,200}\)", " ", value[:600])
    if prop == "font":
        m = re.search(r"(?:^|\s)\d*\.?\d+(?:px|pt|r?em|%|v[wh]|ex|ch)(?:\s*/\s*[\w.%-]+)?\s+([^\d\s/][\s\S]*)$", value)
        value = m.group(1) if m else ""
    elif prop != "font-family" and not (is_variable(prop) and "font" in prop.lower() and re.match(r"\s*(?:[\"'A-Z]|-apple|system-ui|ui-|sans-serif|serif|mono)", value)):
        return []
    parts = (p.strip().strip("\"'").strip() for p in re.findall(r"\"[^\"]*\"|'[^']*'|[^,\"']+", value))
    return [p for p in parts if p and not re.search(r"[$@(){}<>=#]|^--", p)]


# ---------- the brand file ----------

tidy = lambda cell: re.sub(r"^[*`\"\u201c]+|[*`\"\u201d]+$", "", cell.strip()).strip()
decided = lambda cell: bool(re.search(r"\w", cell)) and not cell.lower().startswith(UNDECIDED)
items = lambda cell: [w for w in map(tidy, re.split(r";|,(?!\d)|(?<!\d),", cell)) if decided(w)]  # "Moor 1,7" is one word


class Brand:
    """The brand file, read strictly: what cannot be read is a fault with its line and never a silent gap."""

    def __init__(self, path):
        self.path, self.faults, rows, part, head = slash(path), [], {name: [] for name in TABLES}, "", None
        for n, line in enumerate(map(str.strip, cut(read_text(path) or "", "<!--", r"-->|\Z").splitlines()), 1):
            if line.startswith("|") and part in TABLES:
                cells = [tidy(c.replace("\\|", "|")) for c in re.split(r"(?<!\\)\|", re.sub(r"(?<!\\)\|$", "", line[1:]))]
                if head is None and [c.capitalize() for c in cells] != TABLES[part]:
                    self.faults.append((n, f"the table under {part} needs these columns: | {' | '.join(TABLES[part])} |"))
                elif head and re.search(r"[^|:\s-]", line) and decided(cells[{"Colours": -1, "Fonts": 1}.get(part, 0)]):
                    rows[part].append((n, *(cells + ["", ""])[:3]))
                head = cells
            else:
                part, head = line.strip("# ").capitalize().replace("Colors", "Colours") if line.startswith("##") else part, None
                if part == "Colours" and re.search(r"#[0-9a-f]{3,8}\b|\b(?:rgb|hsl)a?\(", line, re.I):
                    self.faults.append((n, "this colour stands outside the table, so it would not be checked"))
        read = [(next(filter(decided, (name, role)), ""), parse(value)) for _, role, name, value in rows["Colours"]]
        self.colours = [(label, c.rgb, c.rounded) for label, c in read if c]
        self.fonts = [(font, use if decided(use) else "", items(others)) for _, use, font, others in rows["Fonts"]]
        self.tokens = [("color", next(filter(decided, (role, name)), "colour"), parse(value)) for _, role, name, value in rows["Colours"] if parse(value)]
        self.tokens += [("font", use if decided(use) else font, [font, *items(others)]) for _, use, font, others in rows["Fonts"]]
        self.names = [(right, items(wrong)) for _, right, wrong, _ in rows["Names"]]
        self.words = [(w, better) for _, avoid, better, _ in rows["Words"] for w in items(avoid)]
        self.faults += [(n, f'the colour "{value}" cannot be read. Write it as #1F5C7A, rgb(31 92 122) or hsl(200 59% 30%), or write {UNDECIDED}')
                        for n, _, _, value in rows["Colours"] if not parse(value)]
        self.faults += [(n, f'"{w}" is wrong here and right in another row') for n, _, wrong, _ in rows["Names"] for w in items(wrong) if w in dict(self.names)]
        if not self.faults and not any(rows.values()):
            self.faults.append((1, "no table with rules was found. It needs ## Colours with | Role | Name | Value | and so on. "
                                   f"From another kind of guide make one with: start --from {self.path}"))


def find_brand(given, near):
    """The brand file that was named, or the nearest one above the files and the current folder."""
    if given:
        return Path(given) if Path(given).is_file() else sys.exit(f"Not found: {given}")
    for start in map(Path.resolve, map(Path, near)):
        for folder in (start, *start.parents):
            for file in (folder / place / name for place in ("", "docs", ".claude") for name in ("brand.md", "BRAND.md", "Brand.md")):
                if file.is_file():
                    return file
            if (folder / ".git").exists() or folder == Path.home():
                break
    return None


# ---------- check ----------

GAP = r"(?:[^\S\n]|\n(?![^\S\n]*\n)){1,300}"  # Between two words, also over a line end, but not over an empty line
word_pattern = lambda inside, flags=re.I: re.compile(r"(?<![\w@#\\$.:-])(?:" + inside + r")(?![\w@\\]|\.\w|-[a-z0-9])", flags)
squeeze = lambda name: re.sub(r"[\W_]", "", name).lower()
called = lambda colour: hexa(colour[1]) + (f" ({colour[0]})" if colour[0] else "")


def check_colours(pages, brand, rest):
    for page in pages:
        used = {c[0]: c for rule in page.rules for row in rule.rows for c in colours_of(row)}
        if page.kind == "svg" and len({c[1] for c in used.values()}) > 16:
            rest["NOT JUDGED, a picture with more than 16 colours"].append(page.name)
            continue
        for at, written, colour in used.values():
            digits, best = written.lstrip("#").upper(), min(brand.colours, key=lambda b: apart(b[1], colour.rgb)) if colour else None
            typed = next((b for b in brand.colours if written[0] == "#" and len(digits) > 4 and one_slip(digits, hexa(b[1])[1:])), None)
            off, advice, edit = steps(best[1], colour.rgb) if colour else 0, "", None
            if not colour and written[0] != "#":
                rest["NOT JUDGED, a colour notation that this script cannot read"].append(f"{page.place(at)} {written}")
            elif not colour:
                advice = f"is no valid colour, it has {len(digits)} digits" + (f". Probably {called(typed)}" if typed else "")
            elif is_shade(colour):
                rest["NOT JUDGED, transparent black or white, taken for shadow and light"].append(page.place(at))
            elif off <= 2 * (colour.rounded or best[2]):
                pass
            elif off <= 2:
                advice = f"-> {called(best)}, {'one step' if off == 1 else 'two steps'} off, looks like a typing error"
                new = hexa(best[1]) + written[7:]
                edit = (at, written, new.lower() if written == written.lower() else new) if len(written) in (7, 9) and written[0] == "#" else None
            else:
                advice = f"-> {called(typed)}? One digit differs, perhaps a typing error" if typed else f"is not in the brand file. Nearest: {called(best)}"
                advice += f", difference {max(1, apart((typed or best)[1], colour.rgb)):.0f}"
            if advice:
                yield Finding("COLOURS", page, at, written, advice, edit)


def check_fonts(pages, brand, rest):
    """The first choice of every list has to be a font of the brand file. The others only stand in for it."""
    allowed = GENERIC | {plain_font(f) for font, _, others in brand.fonts for f in [font] + others}
    advice = "-> " + " or ".join(font + (f" ({use})" if use else "") for font, use, _ in brand.fonts[:4])
    code_font = any(re.search("code|mono", use, re.I) for _, use, _ in brand.fonts)
    for page, row in ((page, row) for page in pages for rule in page.rules for row in rule.rows):
        names = fonts_of(row)
        for_code = names and (plain_font(names[-1]) in ("monospace", "uimonospace") or re.search(r"mono|code", row[3], re.I))
        if names and plain_font(names[0]) not in allowed and (code_font or not for_code) and not re.search(r"icon|awesome|glyph|emoji|symbol", names[0], re.I):
            yield Finding("FONTS", page, row[2] + max(row[1].find(names[0]), 0), names[0], advice, None)


def loose(name):
    """A name in any capitals, with a space, a hyphen or nothing between its parts."""
    parts = [re.escape(p).replace("&", "&(?:amp;)?") for p in re.split(r"[\s-]+|(?<=[a-z])(?=[A-Z])", name) if p]
    return word_pattern(("(?:" + GAP + "|-)?").join(parts))


def repair(found, wrong, right):
    """What to write instead: the whole name, or only the part of it that is misspelled."""
    words, size = right.split(), len(wrong.split())
    like = lambda part: difflib.SequenceMatcher(None, part.lower(), wrong.lower()).ratio()
    part = max((" ".join(words[i:i + size]) for i in range(max(len(words) - size, 0) + 1)), key=like)
    new = part if part != wrong and like(part) > 0.8 else right
    return new.upper() if found.isupper() and new.islower() else new[:1].upper() + new[1:] if found[:1].isupper() else new


def is_free(page, at, old, new, linked):
    """Whether nothing depends on a name: no program, no path, no link that is found by this text, and no link to the heading in which it stands."""
    end = at + len(old)
    ahead, behind = re.search(r"([^\s/(\[\"']*)/$", page.text[max(at - 80, 0):at]), page.text[end:end + 2]
    path = ahead and not ahead[1][:1].isupper() or behind[:1] == "/" and not behind[1:].isupper()  # src/Quillmere. But Moor/Quillmere are two names
    if page.text[at:end] != old or any(page.tied[at:end]) or path:
        return False
    head = heading(page, at)
    return anchor(head) == anchor(head.replace(old, new)) or not linked(head)


def heading(page, at):
    """The words of the heading in which a place of a Markdown page stands, or an empty text."""
    line = page.text[page.text.rfind("\n", 0, at) + 1:at + 1000].split("\n")
    if page.kind != "md" or not re.match(r" {0,3}(?:#{1,6}[ \t]|<h[1-6]\b)", line[0], re.I) and not re.match(r" {0,3}(?:=+|-+)[ \t\r]*$", "".join(line[1:2])):
        return ""
    return re.sub(r"\]\([^()]*\)|\]\[[^\]]*\]|<[^<>]*>", "", line[0])


def link_ends(pages, near):
    """What the links of a project say behind their #, as letters. A link to a heading often stands in a file that was not given."""
    top = root(near) or (near.parent if near.name in ("docs", ".claude") else near)
    names = [n for n in files_in(top) if KINDS.get(n.rsplit(".", 1)[-1].lower()) in ("md", "html")][:5000]
    texts = [page.text for page in pages] + [read_text(top / n, 2_000_000) or "" for n in names]
    return {bare_end(unquote(a)) for text in texts for a in re.findall(r"#([\w%-]{2,400})", text)}


bare_end = lambda words: squeeze(words).rstrip("0123456789")  # The second heading with the same words gets a number


def check_names(pages, brand, rest):
    text = lambda page, span: " ".join(page.shown[slice(*span)].replace("&amp;", "&").split())
    ends = functools.lru_cache(None)(lambda: link_ends(pages, Path(brand.path).resolve().parent))
    linked = lambda head: bare_end(head) in ends()
    for page in pages:
        spans = {right: [m.span() for m in loose(right).finditer(page.shown)] for right, _ in brand.names}
        for right, span in ((right, span) for right in spans for span in spans[right] if text(page, span) == right):
            mark(page.names, *span)
        for right, w in ((right, w) for right, wrong in brand.names for w in wrong):
            exact = squeeze(w) in squeeze(right) and not w.islower()  # Capitals count if the letters are the same
            pattern = word_pattern(GAP.join(map(re.escape, w.split())), 0 if exact else re.I)
            for m in (m for m in pattern.finditer(page.shown) if not any(page.names[m.start():m.end()])):
                span = spans[right][max(bisect.bisect_right(spans[right], (m.start(), len(page.text))) - 1, 0)] if spans[right] else m.span()
                span = span if span[0] <= m.start() and m.end() <= span[1] else m.span()  # QuillMere kettles is one fault, not two
                found = text(page, span)
                new = right if span != m.span() else repair(found, w, right)
                mark(page.names, *span)
                yield Finding("NAMES", page, span[0], found, "-> " + new, (span[0], found, new) if is_free(page, span[0], found, new, linked) else None)


def forms(phrase):
    """A word with its regular endings: leverage also finds leveraging, but cheap does not find cheapened."""
    out = []
    for w in re.split(r"[\s-]+", phrase):
        stem, ends = (w[:-1], "e|es|ed|ing|er|est") if w[-1:] == "e" else (w[:-1], "y|ies|ied|ying|ier|iest") if w[-1:] == "y" else (w, "|s|es|ed|ing|er|est")
        out.append(re.escape(stem) + f"(?:{ends})" if len(w) > 3 and w.isalpha() else re.escape(w))
    return ("(?:" + GAP + "|-)").join(out)


def check_words(pages, brand, rest):
    words = sorted(brand.words, key=lambda w: -len(w[0]))
    pattern = word_pattern("|".join(f"({forms(w)})" for w, _ in words))
    for page in pages:
        for m in pattern.finditer(page.shown):
            better = words[m.lastindex - 1][1]
            if not any(page.names[m.start():m.end()]) and page.shown[m.end():m.end() + 1] != "-":
                advice = f"-> {better}" if decided(better) else "is to be avoided. The brand file names no better word"
                yield Finding("WORDS", page, m.start(), " ".join(m.group().split()), advice, None)


# ---------- contrast ----------

def one_colour(row, known):
    """The one colour that a declaration sets once its variables are filled in, or None for a picture, a gradient or an unknown variable."""
    value = row[1][:400]
    for _ in range(8):
        m = re.search(r"var\(\s*(--[\w-]+)\s*(?:,([^()]*))?\)|([$@][\w-]+)", value)
        value = (value[:m.start()] + (known.get(m.group(1) or m.group(3)) or m.group(2) or "url(") + value[m.end():])[:400] if m else value
    found = [] if re.search(r"url\(|gradient|image|var\(|[$@]", value) else [c for _, _, c in colours_of((row[0], value, 0, ""))]
    return found[0] if len(found) == 1 and found[0] and found[0].alpha else None


def is_large(rows, path):
    """Whether the rule sets large text: from 24 px, or from 18.66 px in bold."""
    said = " ".join(rows[k][1][:200] for k in ("font-weight", "font", "font-size") if k in rows)
    size = (re.findall(r"(?<![\d.])(\d{0,4}\.?\d{1,4})(px|pt|r?em)\b", said) or [None])[-1]
    if not size:
        return bool(re.search(r"(?:^|[\s,>])h[12]$", path)) and "font" not in rows and "font-size" not in rows
    pixels = float(size[0]) * {"px": 1, "pt": 4 / 3}.get(size[1], 16)
    return pixels >= 24 or pixels >= 18.66 and bool(re.search(r"bold|[789]00", said))


def on_top(text, ground):
    return whole(x * text.alpha + y * (1 - text.alpha) for x, y in zip(text.rgb, ground.rgb)), ground.rgb


def check_contrast(pages, brand, rest):
    """Text and background that one rule or element sets. Variables count with the value of the usual theme, and only if they have one value there."""
    other_theme = lambda path: re.search(r"dark|light|night|contrast|scheme|(?<!@)theme", path, re.I) and not re.search(r"(?:^|,)\s*:root\s*(?:,|$)", path)
    known = {}
    for row in (row for page in pages for rule in page.rules if not other_theme(rule.path) for row in rule.rows if is_variable(row[0])):
        value = re.sub(r"!\w+", "", row[1]).strip()
        known[row[0]] = value if known.get(row[0], value) == value else ""
    for page, rule in ((page, rule) for page in pages for rule in page.rules):
        rows = {row[0]: row for row in rule.rows}
        back = max((rows[k] for k in ("background", "background-color") if k in rows), key=lambda r: r[2], default=None)
        if "color" not in rows or not back or "disabled" in rule.path or re.fullmatch(r"\s*(?:inherit|transparent|none|unset|initial)\s*", back[1]):
            continue
        variables = {} if other_theme(rule.path) else {**known, **{p: r[1].strip() for p, r in rows.items() if is_variable(p)}}
        text, ground = one_colour(rows["color"], variables), one_colour(back, variables)
        if not text or not ground or ground.alpha < 1:
            rest["NOT JUDGED, contrast on a gradient, a picture, something transparent, or with a variable that is unknown or changes"].append(page.place(back[2]))
            continue
        (text, ground), need = on_top(text, ground), 3 if is_large(rows, rule.path) else 4.5
        got, better = ratio(text, ground), "No brand colour repairs it"
        for what, old, other in (("Background", ground, text), ("Text", text, ground)) if got < need else ():
            fits = sorted((c for c in brand.colours if ratio(c[1], other) >= need), key=lambda c: apart(c[1], old))[:2]
            better = f"{what} that works: " + ", ".join(f"{called(c)} {told(ratio(c[1], other))}" for c in fits) if fits else better
        if got < need:
            large = " (3 from 24 px, or 18.7 px in bold)" if got >= 3 else ""
            yield Finding("CONTRAST", page, rows["color"][2], f"{hexa(text)} on {hexa(ground)}", f"has {told(got)} to 1 and needs {need}{large}. {better}", None)


def nearest(colour, other, need):
    """The nearest shade of the same hue that reaches the contrast, or None."""
    h, l, s = colorsys.rgb_to_hls(*(c / 255 for c in colour))
    shades = (whole(255 * c for c in colorsys.hls_to_rgb(h, x, s)) for step in range(511) for x in (l - step / 510, l + step / 510) if 0 <= x <= 1)
    return next((c for c in shades if ratio(c, other) >= need), None)


# ---------- commands ----------

def cmd_contrast(a):
    text, ground = (parse(c) or parse("#" + c) or sys.exit(f"This colour cannot be read: {c}") for c in a.colours)
    if ground.alpha < 1:
        sys.exit("The second colour is transparent. Give the colour that people see in its place.")
    text, ground = on_top(text, ground)
    got = ratio(text, ground)
    print(f"{told(got)} to 1: {hexa(text)} on {hexa(ground)}")
    for need, what in ((4.5, "normal text"), (3, "large text (24 px, or 18.7 px in bold), icons and borders of controls"), (7, "the strictest level")):
        print(f"  {'enough' if got >= need else 'NOT ENOUGH'} for {what}, which needs {need}")
    for need in (4.5, 3) if a.fix else ():
        shades = [(nearest(x, y, need), y, what) for x, y, what in ((text, ground, "text"), (ground, text, "background"))]
        nearby = " or ".join(f"{hexa(c)} as {what} ({told(ratio(c, y))})" for c, y, what in shades if c)
        print(f"Nearest shade for {need}: " + ("it passes already" if got >= need else nearby))
    return 0 if got >= 4.5 else 1


def cmd_tokens(a):
    """Prints and never writes. The brand file stays the one place where a value is changed."""
    path = find_brand(a.brand, ["."])
    if not path:
        print("No brand file was found. Make a proposal with: start")
        return 3
    brand, rows, taken = Brand(path), [], set()
    for kind, name, value in brand.tokens:
        base = re.sub(r"[\W_]+", "-", name.lower()).strip("-") or kind
        name = next(n for n in itertools.chain([base], (f"{base}-{k}" for k in itertools.count(2))) if (kind, n) not in taken)
        taken.add((kind, name))
        rows.append((kind, name, value))
    if a.json:
        tree = {kind: {n: {"$type": "color" if k == "color" else "fontFamily", "$value": css(v) if k == "color" else v} for k, n, v in rows if k == kind} for kind in ("color", "font")}
        print(json.dumps({kind: group for kind, group in tree.items() if group}, indent=2, ensure_ascii=False))
    else:
        print(clean(f"/* From {path.name}. Change a value there, not here. */\n:root {{\n" + "".join(
            f"  --{k}-{n}: {css(v) if k == 'color' else ', '.join(f if plain_font(f) in GENERIC else json.dumps(f, ensure_ascii=False) for f in v)};\n" for k, n, v in rows) + "}"))
    for line, fault in brand.faults:
        print(clean(f"NOT IN IT, {slash(path)}:{line}: {fault}"), file=sys.stderr)
    return 1 if brand.faults else 0


def css(colour):
    return hexa(colour.rgb) + ("%02X" % round(colour.alpha * 255)) * (colour.alpha < 1)


def cmd_check(a):
    path = find_brand(a.brand, [p for p in a.paths if p != "-"] + ["."])
    if not path:
        print("No brand file was found: there is no brand.md in the project folder, in docs or in .claude. Make a proposal with: start")
        return 3
    brand, rest, found = Brand(path), collections.defaultdict(list), []
    if brand.faults:
        print(f"Nothing was checked, because the brand file has {len(brand.faults)} fault(s)")
        print("\n".join(clean(f"  {brand.path}:{n}  {why}") for n, why in sorted(brand.faults)))
        return 1
    pages = collect(a.paths, rest, path)
    checks = {"names": (brand.names, check_names), "colours": (brand.colours, check_colours), "fonts": (brand.fonts, check_fonts), "words": (brand.words, check_words),
              "contrast": (True, check_contrast)}
    for f in (f for rules, check in checks.values() if rules for f in check(pages, brand, rest)):
        start = f.page.text.rfind("\n", 0, f.at) + 1
        line, quoted = f.page.text[start:start + 2000].split("\n")[0], f.kind in ("NAMES", "WORDS") and f.page.quoted[f.at]
        if quoted or "brand-ok" in line:
            rest["LEFT ALONE, " + ("somebody is quoted" if quoted else "the line says brand-ok")].append(f"{f.found} ({f.page.place(f.at)})")
        else:
            found.append(f)
    if a.what == "fix" and pages:
        return change(found, a.write)
    for title in ("NAMES", "COLOURS", "FONTS", "WORDS", "CONTRAST"):
        rows = collections.OrderedDict()
        for f in sorted((f for f in found if f.kind == title), key=lambda f: (f.page.name, f.at)):
            rows.setdefault(f"{f.found} {f.advice}", []).append(f.page.place(f.at))
        if rows:
            legend = "  difference: from 2 one can see it, black to white is 100" if any("difference" in r for r in rows) else ""
            print(f"{title} ({sum(map(len, rows.values()))}){legend}")
        for text, places in sorted(rows.items(), key=lambda r: ("typing error" not in r[0], -len(r[1])))[:25]:
            also = (f". Also {', '.join(places[1:4])}" if places[1:] else "") + (f" and {len(places) - 4} more" if len(places) > 4 else "")
            print(clean(mask(f"  {places[0]}  {text}{also}")))
        if len(rows) > 25:
            print(f"  and {len(rows) - 25} others. Check one file or folder alone to see them")
    if not found:
        print("No fault found." if pages else "Nothing to check here.")
    sizes = f"{len(brand.colours)} colours, {len(brand.fonts)} fonts, {len(brand.names)} names, {len(brand.words)} words to avoid"
    print(clean(f"CHECKED: {len(pages)} file(s) against {brand.path} ({sizes})"))
    leftovers(rest)
    undecided = "".join(f", {name} (nothing decided in the brand file)" for name, (rules, _) in checks.items() if not rules)
    print("NOT CHECKED: tone, logo and pictures, which need a reader" + undecided)
    return 1 if found else 0 if pages else 3


def leftovers(rest):
    for title, places in rest.items():
        if places and title != "pictures":
            print(clean(f"{title} ({len(places)}): " + ", ".join(places[:4]) + (" ..." if len(places) > 4 else "")))


def save(page, text):
    """Write a changed page in its old encoding. Returns why that did not work, or an empty text."""
    if not page.path:
        return "It came from standard input"
    target = Path(os.path.realpath(page.path))
    fresh = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        data = target.read_bytes()
        encoding = decode(data)[1]
        if not os.access(target, os.W_OK):  # Putting another file in its place needs only the rights of the folder
            return "It is write-protected"
        if page.text.encode(encoding, "replace") != data:
            return "Its encoding cannot be kept"
        fresh.write_bytes(text.encode(encoding))
        shutil.copymode(target, fresh)
        patient(lambda: os.replace(fresh, target))
        return ""
    except UnicodeError:
        return f"Its encoding, {encoding}, has no sign for a letter of the right name"
    except OSError as e:
        with contextlib.suppress(OSError):
            fresh.unlink()
        return e.strerror or str(e)


def change(found, write):
    """Show the safe corrections, and save them if asked. Names in code are left to a person, because a program may depend on the text."""
    pages, count, left = collections.OrderedDict(), 0, 0
    for f in found:
        if f.edit and (f.kind == "COLOURS" or f.page.kind in ("html", "svg", "md", "text")):
            pages.setdefault(f.page, []).append(f.edit)
    for page, edits in pages.items():
        text, count = page.text, count + len(edits)
        for at, old, new in sorted(edits, reverse=True):
            text = text[:at] + new + text[at + len(old):]
        for row in difflib.unified_diff(page.text.split("\n"), text.split("\n"), page.name, page.name, n=0, lineterm=""):
            print(clean(mask(row.rstrip()))[:400])
        if write:
            why = save(page, text)
            left += bool(why)
            print(clean(f"NOT SAVED: {page.name}. {why}, so change it by hand" if why else f"SAVED: {page.name}"))
    print(f"{count} safe change(s) in {len(pages)} file(s)." + (f" {left} of the files could not be saved, see above." if left else "" if write or not count else
                                                               " Nothing was saved. Do that with --write."))
    if len(found) > count:
        print(f"{len(found) - count} other finding(s) need a person. See them with check.")
    return 1 if len(found) > count or left or count and not write else 0


# ---------- start ----------

ROLES = (("main", "primary|main"), ("second", "secondary"), ("accent", "accent|highlight"), ("links", "links?"), ("errors", "error|danger|destructive"),
         ("success", "success|positive"), ("warnings", "warn|warning"))
USES = (("shadow", "shadow"), ("background", "background"), ("lines", "border|outline|stroke"), ("text", "(?:^|-)color$"), ("fill", "^fill$"))
PLACES = (("headings", r"h[1-6]|head\w*|titles?|display"), ("code", "pre|code|mono"), ("text", "body|html|p|text|sans|base"))
VAGUE = set("color colors colour colours clr palette theme themes extend value default hex base root token tokens primitive semantic font fonts family".split())
STOP = set("""about above after again against almost along already also although always among another anything around because been before being below between both
cannot could does doing done down during each either else enough even ever every everything from have having here however into itself just keep know later least less
like made make many maybe might more most much must need needs never next nothing often once only other others over perhaps please quite rather really same should
since some something sometimes soon still such take than that their them then there therefore these they thing things this those though through together under until
upon using very want well were what when where whether which while whole will with within without would your yours""".split())
SMALL = "The|An?|Our|Your|My|In|On|At|To|Of|For|From|With|This|That|We|You|He|She|It|They|And|Or|But|If|When|Is|As|By|No|Not|All|Ask|See|How|Why"  # No start of a name
STATED = (("copyright line", r"(?:\u00a9|&copy;|\([cC]\)|[Cc]opyright)[\s\d,\u2013-]{1,20}(?:by )?([A-Z][\w&'\u2019-]+(?:[ \t]+[A-Z&][\w&'\u2019-]*){0,4})(?<!Reserved)"),
          ("site name", r"(?:og:site_name|application-name)\"[^<>]{0,200}content=\"([^\"]{2,60})"), ("text for the logo", r"\balt=\"([^\"]{2,60}?) logo\""),
          ("settings", r"\"(?:name|short_name|displayName|productName|company|brand)\"\s*:\s*\"(?=[^\"\n]{0,60}[A-Z])([^\"\n]{2,60})\""))
GUIDE_COLOUR = re.compile(r"(?<![\w/(\"'=&])#(?=[0-9a-fA-F]*[a-fA-F])[0-9a-fA-F]{6}\b")  # In the text of a style guide
top = lambda counter: (counter.most_common(1) or [("", 0)])[0]
which = lambda table, text: next((k for k, words in table if re.search(rf"(?:^|[\s,>.$@-])(?:{words})(?![a-z])", text, re.I)), "")
use_in = lambda prop: next((u for u, words in USES if re.search(words, prop)), "")


def tally(pages):
    """What the project uses: a table for colours and one for fonts, with the number of uses, their kinds, their names and their places. Most used first."""
    colours, fonts, defined = {}, {}, {}
    rows = [(page.place(row[2]), rule.path, row, is_variable(row[0])) for page in pages for rule in page.rules for row in rule.rows]

    def add(table, key, place, use="", name="", role=""):
        e = table.setdefault(key, {"n": 0, "as": collections.Counter(), "names": collections.Counter(), "places": [], "role": role})
        e["as"].update([use] if use else [])
        e["names"].update([name] if name else [])
        e["n"] += 1
        e["places"].append(place)
    for place, path, row, variable in rows:
        name = " ".join([w.lower() for w in re.split(r"[-_.\s$@]+", row[3]) if len(w) > 2 and w.lower() not in VAGUE][-3:])
        for c in (c for _, _, c in colours_of(row) if c and not is_shade(c)):
            key = next((k for k in colours if steps(k, c.rgb) <= 2), c.rgb) if c.rounded else c.rgb
            use = "" if variable else use_in(row[0])
            add(colours, key, place, use, "" if use else name)
            defined.update({row[0]: (colours, key)} if variable else {})
        for font in (f for f in fonts_of(row)[:1] if plain_font(f) not in GENERIC):
            key = next((k for k in fonts if plain_font(k) == plain_font(font)), font)
            add(fonts, key, place, which(PLACES, row[3] if variable or not path else path), ", ".join(fonts_of(row)[1:5]))
            defined.update({row[0]: (fonts, key)} if variable else {})
    for place, path, row, variable in rows:
        for table, key in (defined[v] for v in re.findall(r"--[\w-]+|[$@][\w-]+", row[1]) if v in defined and not variable):
            add(table, key, place, which(PLACES, path) if table is fonts else use_in(row[0]))
    for page, n, line in ((page, n, line) for page in pages if page.kind in ("md", "text") for n, line in enumerate(page.text.split("\n"), 1)):
        for rgb in {parse(m.group()).rgb for m in GUIDE_COLOUR.finditer(line)} if "#" in line and not re.search(r"[{};]", line) else ():
            cells = [tidy(re.sub(r"^\s*(?:[-*+]|\d+\.)\s", "", c)) for c in re.split(r"[|:]", line) if not re.search(r"[#(]", c) and re.search(r"[A-Za-z]{2}", c)]
            name, role = cells[0].lower() if cells and len(cells[0].split()) < 5 else "", cells[-1][:60] if line.strip()[0] == "|" and len(cells) > 1 else ""
            add(colours, rgb, f"{page.name}:{n}", "", name, role)
    return [collections.OrderedDict(sorted(t.items(), key=lambda x: -x[1]["n"])) for t in (colours, fonts)]


def spellings(pages):
    """Names that some place states, or that the texts write with other capitals: [(name, evidence, {spelling: places})], and other words with a capital."""
    stated, capital, ways, out = collections.OrderedDict(), collections.Counter(), collections.defaultdict(dict), []
    for page in pages:
        for what, pattern in STATED if re.search(r"(?:^|/)(?:package|manifest|app|composer|site|brand[\w-]*)\.(?:json|webmanifest)$", page.name) else STATED[:3]:
            for m in re.finditer(pattern, page.shown if what == "copyright line" else page.text):  # Not the licence in a comment
                stated.setdefault(m.group(1).strip(), f"{what}, {page.place(m.start())}")
        for m in word_pattern(rf"(?!(?:{SMALL})\b)[A-Z][\w&]+(?:[ -][A-Z\d][\w.]*\w){{0,2}}", 0).finditer(page.shown):
            ways[squeeze(m.group())].setdefault(m.group(), []).append(page.place(m.start()))
            capital.update([m.group()] if page.shown[m.start() - 2:m.start() - 1].islower() else [])
    odd = [max(w, key=lambda s: (len(w[s]), not s.isupper())) for w in ways.values() if len(w) > 1 and any(re.search(r"[a-z][A-Z]|\d", s) for s in w)]
    for name, source in [*stated.items(), *((n, "written in several ways") for n in odd if n not in stated)][:12]:
        found = {s: places for part in (name, *name.split()) for s, places in ways[squeeze(part)].items() if s not in name.split()}
        for page, m in ((page, m) for page in pages for m in loose(name).finditer(page.shown)):
            found.setdefault(" ".join(m.group().split()), [page.place(m.start())])
        out.append((name, source, dict(sorted(found.items(), key=lambda f: -len(f[1])))))
    return out, [f"{w} {n}" for w, n in capital.most_common(20) if not any(w in found for _, _, found in out)][:10]


def evidence(title, table, show):
    """Print what is used, and return what is used often enough to propose it."""
    almost = {c: k for k in list(table)[:60] for c in table if show is hexa and c != k and steps(c, k) <= 2 and (table[c]["n"], c) < (table[k]["n"], k)}
    often = [k for k, e in table.items() if k not in almost and (len(table) < 4 or e["n"] > 1 or show is hexa and e["names"])][:12]
    seldom = [f"{show(k)} ({table[k]['places'][0]})" for k in table if k not in often and k not in almost]
    print(f"{title}: {len(table)}")
    for key in often:
        e, kinds = table[key], ", ".join(f"{k} {v}" for k, v in table[key]["as"].most_common(3))
        about = (f", called {top(e['names'])[0]}" if show is hexa and e["names"] else "") + (f", as {kinds}" if kinds else "")
        print(clean(f"  {show(key)} {e['n']} times{about}. {', '.join(e['places'][:3])}"))
    if seldom:
        print(clean("  left out, seldom used: " + ", ".join(seldom[:6]) + (f" and {len(seldom) - 6} more" if len(seldom) > 6 else "")))
    for c, k in list(almost.items())[:6]:
        print(clean(f"  {show(c)} ({table[c]['places'][0]}) is almost {show(k)}, perhaps a typing error"))
    return often


def cmd_start(a):
    rest, sources = collections.defaultdict(list), a.source or ["."]
    pages, there = collect(sources, rest), find_brand(None, sources)
    if there:
        print(f"THERE IS A BRAND FILE ALREADY: {slash(there)}. Use that one. This proposal is only for comparing.")
    if not pages:
        print("No style sheet, page or text was found here. Name a folder with --from.")
        return 3
    (colours, fonts), (names, others) = tally(pages), spellings(pages)
    pictures, ending = rest.pop("pictures"), lambda words, files: [p for p in files if re.search(words, p.rsplit("/", 1)[-1], re.I)]
    logos = ending(r"logo|wordmark|brandmark|favicon", pictures)
    everything = [*(p.name for p in pages), *pictures, *rest.get("NOT READ, another kind of file", [])]
    guides = ending(r"(?:brand|style-?guide|guideline|tone-?of-?voice|tokens).*\.(?:md|pdf|docx|json|txt)$", everything)
    print(clean(f"READ: {len(pages)} file(s)" + (". READ THESE YOURSELF, they may be a style guide: " + ", ".join(guides[:8]) if guides else "")))
    chosen, families = evidence("COLOURS", colours, hexa), [f for f in evidence("FONTS", fonts, str) if plain_font(f) not in SYSTEM][:5]
    print(f"NAMES: {len(names)}")
    for name, source, used in names:
        print(clean(f"  {name} ({source})" + "".join(f"\n    {s}: {len(p)} times, {', '.join(p[:3])}" for s, p in used.items())))
    known = {w for name, _, _ in names for w in name.lower().split()}
    count = collections.Counter(w for page in pages for w in re.findall(r"[^\W\d_]{4,}", page.shown.lower()) if w not in STOP | known)
    wording = ", ".join(f"{w} {n}" for w, n in count.most_common(12) if n > 2)
    print(clean(f"  others with a capital: {', '.join(others) or 'none'}\nWORDS used often: {wording or 'none'}\nLOGO FILES: {', '.join(logos[:8]) or 'none'}"))
    leftovers(rest)
    rows = {"Colours": [], "Fonts": [(top(fonts[f]["as"])[0], f, top(fonts[f]["names"])[0]) for f in families],
            "Names": [(name, ", ".join(s for s in used if s != name and not s.isupper() and not s.islower())) for name, _, used in names]}
    for c in chosen:
        e, name, (use, n) = colours[c], top(colours[c]["names"])[0], top(colours[c]["as"])
        rows["Colours"].append((e["role"] or which(ROLES, name) or (use if 2 < n >= sum(e["as"].values()) * 0.6 else ""), name, hexa(c)))
    line = lambda cells: "| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |\n"
    title = next((name for name, source, _ in names if source != "written in several ways"), UNDECIDED)
    body = f"# Brand: {title}\n\nPeople and scripts read this file. Keep the headings and the tables. "
    body += f"\"{UNDECIDED}\" means that nobody has decided it yet: ask, do not guess.\n"
    for title, head in TABLES.items():
        body += f"\n## {title}\n\n" + line(head) + line(["---"] * len(head)) + "".join(line(c or UNDECIDED for c in row) for row in rows.get(title) or [[""] * len(head)])
    body += f"\nUse: {UNDECIDED}" + (f" (used often so far: {wording})" if wording else "")
    body += f"\n\n## Tone\n\n{UNDECIDED}\n\nGood: {UNDECIDED}\nBad: {UNDECIDED}\n\n## Message\n\n"
    body += "".join(f"- {point}: {UNDECIDED}\n" for point in ("For whom", "What they get", "Why they can believe it", "In one sentence")) + "\n## Logo and pictures\n\n"
    body += f"- Logo: {', '.join(logos[:4]) or UNDECIDED}\n- Space around it, smallest size, backgrounds: {UNDECIDED}\n- Pictures: {UNDECIDED}\n"
    print("\nPROPOSAL\n\n" + clean(body))
    if not a.write:
        print("Nothing was written. When the user has agreed: --write brand.md")
        return 0
    if Path(a.write).exists():
        sys.exit(f"NOT WRITTEN: {slash(a.write)} exists already. Choose another name, or change that file by hand.")
    Path(a.write).parent.mkdir(parents=True, exist_ok=True)
    Path(a.write).write_text(clean(body), encoding="utf-8")
    print(f"Written: {slash(a.write)}")
    return 0


def main():
    setup()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="what", required=True)
    s = sub.add_parser("start")
    s.add_argument("--from", dest="source", nargs="+", metavar="PATH", help="files or folders to learn from, otherwise this folder")
    s.add_argument("--write", metavar="FILE", help="save the proposal, never over an existing file")
    for name in ("check", "fix"):
        s = sub.add_parser(name)
        s.add_argument("paths", nargs="+", metavar="PATH", help="files, folders (without what git ignores), or - for a text from standard input")
        s.add_argument("--brand", metavar="FILE", help="the brand file, otherwise the nearest brand.md")
    s.add_argument("--write", action="store_true", help="save the corrections")
    s = sub.add_parser("contrast")
    s.add_argument("colours", nargs=2, metavar="COLOUR", help="text, then background, in quotes or without the #")
    s.add_argument("--fix", action="store_true", help="also name the nearest shade that passes")
    s = sub.add_parser("tokens")
    s.add_argument("--json", action="store_true", help="design tokens in JSON instead of CSS")
    s.add_argument("--brand", metavar="FILE", help="the brand file, otherwise the nearest brand.md")
    a = p.parse_args()
    return {"tokens": cmd_tokens, "start": cmd_start, "check": cmd_check, "fix": cmd_check, "contrast": cmd_contrast}[a.what](a)


if __name__ == "__main__":
    start(main)
