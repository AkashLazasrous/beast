"""Word, Excel, PowerPoint, OpenDocument and web pages for read.py. Standard library only. Nothing in a file is run, followed or changed."""
import datetime, html.parser, io, posixpath, re, struct, time, zipfile, zlib
import xml.etree.ElementTree as ET
from decimal import ROUND_HALF_UP, Context, Decimal
from functools import lru_cache
from urllib.parse import urljoin

PART, STREAM, RATIO, PATIENCE = 64_000_000, 1_500_000_000, 400, 60  # Bytes read at once, bytes read bit by bit, how tightly a part may be packed, seconds for one sheet
AGAIN = 20_000_000  # Bytes of parts that were read before. A list of a few KB can name one slide, sheet or chart a million times
BAD = (zipfile.BadZipFile, zlib.error, struct.error, OSError, EOFError, ValueError, LookupError, RuntimeError, ArithmeticError)
DOCTYPE = [("<!" + word).encode(code) for word in ("DOCTYPE", "ENTITY") for code in ("utf-8", "utf-16-le", "utf-16-be")]
YES = ("1", "true", "on")
HIDDEN, HEADERS, BOXES = "Hidden text", "Headers and footers", "Text boxes"
COMMENTS, EQUATIONS = "Comments, as {>>who, when: text<<}", "Equations, in one line of plain signs"
CHANGES, LOOKS = "Pending changes, neither accepted nor refused, as {++added++} and {--deleted--}", "Pending changes of the look alone"
UNDER = "Values that lie unseen under a merged cell"
MERGED = "Merged cells (a short text is repeated, otherwise an arrow points to the cell that holds it)"


class Refused(Exception):
    """This file, or this entry of an archive, was not read. The text says why."""


# ---------- Markdown ----------

class Item(str):
    """A line of a list, so no empty line stands before the next one."""


class Raw(str):
    """Text that is Markdown already."""


class Node:
    """A piece of a document: a tag as in a web page, its settings and what stands inside. Every format with running text is translated into these."""
    __slots__ = ("tag", "at", "kids", "block")

    def __init__(self, tag, at=None, kids=()):
        self.tag, self.at, self.kids = tag, at or {}, list(kids)
        self.block = tag in BLOCK or any(isinstance(k, Node) and k.block for k in self.kids)


BLOCK = set("address article aside blockquote body caption center dd details dialog div dl dt fieldset figcaption figure footer form h1 h2 "
            "h3 h4 h5 h6 header hr html item "
            "legend li main menu nav ol p pre raw section summary table tbody td tfoot th thead tr ul".split())
VOID = set("area base br col embed hr img input link meta source track wbr".split())
FIELDS = set("input option select textarea button".split())
UNSEEN = set("head script style meta link title base rp annotation".split())
MATH = {"mfrac": "{}/{}", "msup": "{}^{}", "mover": "{}^{}", "msub": "{}_{}", "munder": "{}_{}", "msubsup": "{}_{}^{}", "munderover": "{}_{}^{}",
        "mroot": "root_{1}({0})"}
LOOK = {"b": "**", "strong": "**", "i": "*", "em": "*", "bi": "***", "s": "~~", "strike": "~~", "del": "~~", "code": "`", "kbd": "`", "samp": "`", "tt": "`"}
HIDE = (re.compile(r"(?i)display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*[01](?:px|pt|em)?\s*(?:;|$)|"
                   r"opacity\s*:\s*0(?:\.0+)?\s*(?:;|$)|(?:left|top|text-indent)\s*:\s*-\d{3}"))
CROSSED = re.compile(r"(?i)text-decoration[^;]{0,80}line-through")
ENDS = {"li": ({"li"}, {"ul", "ol", "menu"}), "tr": ({"tr"}, {"table"}), "option": ({"option"}, {"select"}), **dict.fromkeys(("dt", "dd"), ({"dt", "dd"}, {"dl"})),
        **dict.fromkeys(("td", "th"), ({"td", "th"}, {"tr", "table"})), **dict.fromkeys(("tbody", "thead", "tfoot"), ({"tbody", "thead", "tfoot"}, {"table"}))}


def size(n):
    return f"{n} bytes" if n < 1000 else f"{n / 1000:.3g} KB" if n < 999_500 else f"{n / 1_000_000:.3g} MB"


def one_line(text):
    return " ".join(str(text).split())


def whole(text, other=0):
    try:
        return int(text)
    except (TypeError, ValueError):
        return other


def esc(text):
    """Text that would turn into markup, or into one of our own marks, gets a backslash."""
    return re.sub(r"<(?=[A-Za-z/!?])|\{(?=\+\+|--|>>)", r"\\\g<0>", text) if "<" in text or "{" in text else text


def struck(text):
    """Crossed-out words no longer count, so they are marked everywhere."""
    return text.replace(text.strip(), f"~~{text.strip()}~~", 1) if text.strip() else text


def fenced(text, kind=""):
    fence = "`" * max(3, 1 + max(map(len, re.findall("`+", text)), default=0))
    return f"{fence}{kind}\n{text.strip(chr(10))}\n{fence}"


def table(rows):
    """A Markdown table with the first row as its head. No pipe or line break in a cell can break it."""
    width = max(map(len, rows))
    cell = lambda text: re.sub(r"(\\*)\|", r"\1\1\\|", one_line(text)) if "|" in text else one_line(text)
    line = lambda row: "| " + " | ".join(map(cell, [*row, *[""] * (width - len(row))])) + " |"
    return "\n".join([line(rows[0]), "|" + "---|" * width, *map(line, rows[1:])])


def spread(text, down):
    """What the other cells of a merged area show. An amount is not repeated, because somebody could add it up twice."""
    return text if len(text) <= 40 and not re.match(r"\W*(?:[A-Z]{3}\s*)?[-+(]?\d", text) else "\u2191" if down else "\u2190"


def grid(rows):
    """Rows of (text, columns, rows) become a plain grid. Returns it and the number of merged areas."""
    plan, merged = {}, 0
    most = max((sum(wide for _, wide, _ in row) for row in rows if all(wide < 50 for _, wide, _ in row)), default=50)  # Web pages write 999 for "all columns"
    for r, row in enumerate(rows):
        c = 0
        for text, wide, high in row:
            while (r, c) in plan:
                c += 1
            wide, high = min(max(wide, 1), max(most - c, 1) if wide >= 50 else 50), min(max(high, 1), len(rows) - r)
            merged += wide > 1 or high > 1
            plan.update({(r + y, c + x): spread(text, y) if x or y else text for y in range(high) for x in range(wide)})
            c += wide
            if len(plan) > 2_000_000:
                raise Refused("a table in it has more than two million cells")
    width = max((c for _, c in plan), default=-1) + 1
    return [[plan.get((r, c), "") for c in range(width)] for r in range(len(rows))], merged


def counter(n, kind):
    """A number the way a list shows it: 3, c, C, iii or III."""
    low, text = kind.lower(), ""
    if ("letter" in low or "alpha" in low) and 0 < n < 200:
        text = chr(97 + (n - 1) % 26) * ((n - 1) // 26 + 1)
    elif "roman" in low and 0 < n < 4000:
        for v, sign in zip((1000, 900, 500, 400, 100, 90, 50, 40, 10, 9, 5, 4, 1), "m cm d cd c xc l xl x ix v iv i".split()):
            text, n = text + sign * (n // v), n % v
    return (text.upper() if "uc" in low or "upper" in low else text) or (f"{n:02}" if low == "decimalzero" else str(n))


def link(text, url, base=""):
    """A link with its target. Scripts and places in the same file are no targets worth keeping."""
    url = (url or "").strip()
    if not text or not url or re.match(r"(?i)#|javascript:|data:|vbscript:", url):
        return text
    try:
        url = urljoin(base, url)
    except ValueError:
        pass
    return url if text == url else f"[{text}]({re.sub('[ ()<>]', lambda m: '%%%02X' % ord(m[0]), url)})"


class Web:
    """Turns nodes into Markdown. What cannot be seen in the document goes into the report instead."""

    def __init__(self, out, base="", hide=()):
        self.out, self.base, self.hide, self.place, self.after, self.count = out, base, set(hide), "", [], {}
        self.margin = False  # True while a header is read

    def words(self, kids):
        return "".join(k if isinstance(k, str) else " " if k.tag in ("br", "img") else struck(self.words(k.kids)) if LOOK.get(k.tag) == "~~"
                       else self.words(k.kids) + " " * k.block for k in kids)

    def where(self):
        return f" in {self.place[:60]}" if self.place else ""

    def gone(self, k):
        """True for a node that a reader does not see. Its words are kept for the report."""
        if k.tag in UNSEEN or not ("hidden" in k.at or k.tag in ("template", "noscript") or self.hide and names(k) & self.hide or HIDE.search(k.at.get("style", ""))):
            return k.tag in UNSEEN
        if self.words(k.kids).strip():
            self.out.miss(HIDDEN, f'"{self.words(k.kids)}"{self.where()}')
        return True

    def inline(self, kids):
        done, last, field = [], None, False
        for k in kids:
            before, last, boxed, field, spot = last, None, field, isinstance(k, Node) and k.tag in FIELDS, len(done)
            if isinstance(k, str):
                done.append(k if isinstance(k, Raw) else esc(re.sub(r"[ \t\r\n\f\xa0]+", " ", k)))
            elif k.tag == "br":
                done.append("\n")
            elif k.tag in MATH:  # One half must not become 12
                parts = [t if re.fullmatch(r"\w*", t) else f"({t})" for t in (self.inline([x]).strip() for x in k.kids if isinstance(x, Node))]
                done.append(MATH[k.tag].format(*parts, "", "", ""))
            elif not self.gone(k):
                text, sign = self.inline(k.kids), LOOK.get(k.tag)
                core, left, right, near = text.strip(), text[:len(text) - len(text.lstrip())], text[len(text.rstrip()):], done[-1][-1:] if done else ""
                if k.tag == "img":
                    text = self.out.picture(k.at.get("alt"), k.at.get("src", ""), self.where(), self.base)
                elif k.tag == "a":
                    text = left + link(core, k.at.get("href"), self.base) + right
                elif k.tag == "option" or k.tag == "input" and k.at.get("type") in ("checkbox", "radio"):
                    text = ("[x] " if {"checked", "selected"} & set(k.at) else "[ ] ") + (core + " ") * bool(core)
                elif k.tag == "input" and k.at.get("type") not in ("hidden", "password", "image", "file"):
                    text = esc(k.at.get("value", ""))
                elif k.tag == "rt" and core:  # How a word is read, in small signs above it
                    text = f"({core})"
                elif k.tag == "msqrt":
                    text = f"root({core})"
                elif k.tag == "sup" and re.fullmatch(r"[-+\u2212]?\d+", core.strip("*~")) and re.search(r"[^\W_]$|\)$", (done or [""])[-1].rstrip("*~`")):
                    text = "^" + text  # 10 to the power of 6 must not become 106
                elif sign and core and before == k.tag and not left and done[-1].endswith(sign):  # Two halves of one word
                    done[-1], text, last = done[-1][:-len(sign)], core + sign + right, k.tag
                elif sign and core and (left or sign == "~~" or not near.isalnum() or not core[0].isalnum()):  # In the middle of a word, other signs would only break it
                    text, last = left + sign + core + sign + right, k.tag
                done.append(text)
            if (field or boxed) and re.search(r"\w$", "".join(done[:spot][-1:])) and re.match(r"[\w\[]", "".join(done[spot:])):
                done.insert(spot, " ")  # The fields of a form are boxes, so 12 and 5 must not become 125
        return "".join(done)

    def blocks(self, kids):
        """Markdown blocks. Text and inline nodes that stand side by side become one paragraph."""
        done, line = [], []
        for k in [*kids, None]:
            if k is not None and (isinstance(k, str) or not k.block):
                line.append(k)
                continue
            text, line = re.sub(r" ?\n ?", "\n", re.sub(r"[ \t]+", " ", self.inline(line))).strip(), []
            done += [re.sub(r"^(#{1,6}\s|>|```)", r"\\\1", text)] if text else []
            done += self.block(k) if k is not None and not self.gone(k) else []
        return done

    def flat(self, kids):
        """All in one line. Of a table in it, the line under the head goes."""
        return one_line(re.sub(r"\n\|(?:---\|)+", "", " ".join(self.blocks(kids))))

    def block(self, k):
        if re.fullmatch("h[1-6]", k.tag):
            level, text = int(k.tag[1]), one_line(self.inline(k.kids)).replace("**", "")
            self.place = text or self.place
            self.out.map += ["  " * (level - 1) + text] if text else []
            return ["#" * level + " " + text] if text else []
        if k.tag == "item":
            text = self.flat([Node("div", kids=k.kids)])
            return [Item("   " * k.at["depth"] + (k.at["label"] + " ").lstrip() + text)] if text else []
        if k.tag in ("raw", "pre"):
            return [k.kids[0] if k.tag == "raw" else fenced(self.words(k.kids))]
        if k.tag == "blockquote":
            text = "\n\n".join(self.blocks(k.kids))
            return ["> " + (k.at.get("lead", "") + text).replace("\n", "\n> ")] if text else []
        if k.tag in ("ul", "ol", "menu"):
            return self.list(k)
        return self.table(k) if k.tag == "table" else ["---"] if k.tag == "hr" else self.blocks(k.kids)

    def list(self, node):
        back = "reversed" in node.at
        done, n = [], whole(node.at.get("start"), sum(isinstance(k, Node) and k.tag == "li" for k in node.kids) if back else 1)
        kind = {"a": "alphaLc", "A": "alphaUc", "i": "romanLc", "I": "romanUc"}.get(node.at.get("type"), "")
        for li in (Node("div", kids=[k]) if isinstance(k, str) else k for k in node.kids):  # Browsers show text that stands in no point, too
            if self.gone(li) or li.tag != "li" and not self.words([li]).strip():
                continue
            # A list inside a list belongs to the item before it
            lines, mark = "\n".join(self.blocks(li.kids if li.tag == "li" else [li])).split("\n"), "   " if done else ""
            if li.tag == "li":
                n = whole(li.at.get("value"), n)
                mark, n = counter(n, kind) + ". " if node.tag == "ol" else "- ", n - 1 if back else n + 1
            done.append(Item((mark + "\n   ".join(lines)).rstrip()))
        return done

    def table(self, node):
        rows, done = [], []

        def collect(n, row=None):
            for k in n.kids:
                if isinstance(k, str) or not k.block or k.tag == "caption":  # Text between the cells comes before the table, as in a browser
                    done.extend(self.blocks([k] if isinstance(k, str) or k.tag != "caption" else k.kids))
                elif self.gone(k):
                    continue
                elif k.tag in ("td", "th"):
                    if row is None:
                        rows.append(row := [])
                    row.append(k)
                else:
                    rows.extend([[]] if k.tag == "tr" else [])
                    collect(k, rows[-1] if k.tag == "tr" else row)
        collect(node)
        cells = [c for row in rows for c in row]
        holds = lambda n: any(isinstance(k, Node) and k.block and (k.tag == "table" or holds(k)) for k in n.kids)
        layout = len(cells) < 2 or node.at.get("role") in ("presentation", "none")
        if not layout and any(map(holds, cells)):  # Mostly layout, too. But two rows with two texts each may be a real table
            letters = [[len(self.words(c.kids).strip()) for c in row] for row in rows]
            real = sum(sum(map(bool, row)) > 1 for row in letters) > 1
            layout = not real or type(self) is Web or max(map(max, filter(None, letters))) > 500
            self.out.miss("Tables with a table inside, taken apart: their cells stand below each other", f'"{one_line(self.words(cells))[:60]}"', int(real and layout))
        if layout:
            return done + [b for c in cells for b in self.blocks(c.kids)]
        plain, merged = grid([[(self.flat(c.kids), whole(c.at.get("colspan"), 1), whole(c.at.get("rowspan"), 1)) for c in row] for row in rows])
        self.out.mark(MERGED, count=merged)
        return done + [table(plain)] if any(map(any, plain)) else done

    def give(self, nodes):
        """Print nodes one after the other, each followed by the notes and boxes that hang on it."""
        for node in nodes:
            self.out.blocks += self.blocks([node])
            while self.after:
                self.out.blocks += self.blocks([self.after.pop(0)])

    def label(self, key, depth, kind, pattern, starts):
        """The number of the next point in a list. Word and OpenDocument files hold only the rule, so the counting is done here."""
        count = self.count.setdefault(key, {})
        for i in range(depth + 1):
            count.setdefault(i, starts(i) - (i == depth))
        count[depth] += 1
        for i in [i for i in count if i > depth]:
            del count[i]
        return re.sub(r"%([1-9])", lambda m: counter(count.get(int(m[1]) - 1, 1), kind(int(m[1]) - 1)), pattern)


class Page(html.parser.HTMLParser):
    """Builds nodes from a web page, also from one with missing end tags.

    What never ends is read here and not by Python. Before the middle of 2025 Python searched for the end of each such tag again, up to the end of
    the page, which takes hours if there are thousands. Since then it leaves out the rest of the page without a word."""

    def __init__(self, crossed=()):
        super().__init__(convert_charrefs=True)
        self.root, self.every, self.remarks, self.crossed = Node("body"), [], 0, crossed
        self.stack = [self.root]

    def read(self, text):
        at = text.rfind(">") + 1  # Behind the last one no tag is whole. Only a remark that begins there still hides the rest
        loose, sign, hidden = text[at:].partition("<!--")
        self.sections = text.rfind("]]>")
        self.feed(text[:at] + loose.replace("<", "&lt;") + sign + hidden)
        self.close()

    def whole(self, i, k):
        """The end of a tag. With a quote in it that never ends, it is text up to the next >."""
        if k < 0:
            k = self.rawdata.find(">", i) + 1 or len(self.rawdata)
            self.handle_data(html.unescape(self.rawdata[i:k]))
        return k

    def parse_starttag(self, i):
        return self.whole(i, super().parse_starttag(i))

    def parse_endtag(self, i):
        return self.whole(i, super().parse_endtag(i))

    def parse_comment(self, i, report=1):
        k = super().parse_comment(i, report)
        if k < 0:  # As in a browser, it hides the rest
            self.handle_comment("")
        return k if k >= 0 else len(self.rawdata)

    def parse_html_declaration(self, i):
        if not self.rawdata.startswith("<![", i):
            return super().parse_html_declaration(i)
        self.handle_comment("")
        end = "]]>" if self.rawdata[i:i + 9].upper() == "<![CDATA[" and i < self.sections else ">"
        return self.rawdata.find(end, i) + len(end)

    def handle_starttag(self, tag, attrs):
        what, stop = ENDS.get(tag) or ({"p"} if tag in BLOCK else set(), {"td", "th", "table"})
        at = next((i for i in range(len(self.stack) - 1, 0, -1) if self.stack[i].tag in what or self.stack[i].tag in stop), 0)
        if at and self.stack[at].tag in what:
            del self.stack[at:]
        node = Node(tag, {k: v or "" for k, v in attrs})
        # An old price can be crossed out by its style or its class. The line also runs through all paragraphs and cells inside
        line = (CROSSED.search(node.at.get("style", "")) or self.crossed and names(node) & self.crossed
                or node.block and any(LOOK.get(n.tag) == "~~" for n in self.stack))
        node.kids += [Node("s")] if line and tag not in VOID else []
        self.every.append(node)
        self.stack[-1].kids.append(node)
        for above in reversed(self.stack) if node.block else ():
            if above.block:
                break
            above.block = True
        if tag not in VOID and len(self.stack) < 120:  # Deeper than that, everything stands on one level
            self.stack += [node, *node.kids]

    def handle_endtag(self, tag):
        wall = () if tag in ("tr", "table", "tbody", "thead", "tfoot") else ("td", "th")
        at = next((i for i in range(len(self.stack) - 1, 0, -1) if self.stack[i].tag == tag or self.stack[i].tag in wall), 0)
        if at and self.stack[at].tag == tag:
            del self.stack[at:]

    def handle_data(self, data):
        self.stack[-1].kids.append(data)

    def handle_comment(self, data):
        self.remarks += 1


def names(node):
    """The classes and the id of a node, as a style sheet writes them."""
    return {"." + c for c in node.at.get("class", "").split()} | {"#" + node.at.get("id", "")}


def hiding(css, look=HIDE):
    """Names of classes and ids that a style sheet hides on every screen, or that it gives another look."""
    found, depth, head = set(), 0, ""
    for piece in re.split(r"([{}])", css):
        if piece in ("{", "}"):
            depth = max(depth + (1 if piece == "{" else -1), 0)
        elif depth == 0:
            head = piece
        elif depth == 1 and "@" not in head and look.search(piece):
            found |= {name.strip() for name in head.split(",") if re.fullmatch(r"[.#][\w-]+", name.strip())}
    return found


def web(text, out):
    words, css, crossed = Web(out).words, "", ()
    for _ in range(2):  # Rules can stand behind what they cross out, so then the page is read once more
        page = Page(crossed)
        page.read(text)
        css = "".join(words(n.kids) for n in page.every if n.tag == "style")
        crossed = hiding(css, CROSSED)
        if not crossed:
            break
    first = lambda tag: next((n for n in page.every if n.tag == tag), Node(tag))
    out.facts += ["title: " + one_line(words(first("title").kids))[:120]] if words(first("title").kids).strip() else []
    Web(out, first("base").at.get("href", ""), hiding(css)).give([page.root])
    for n in page.every:
        if n.tag == "script":
            out.miss("Scripts, left out", n.at.get("src") or one_line(words(n.kids))[:60])
        elif n.tag in ("iframe", "frame", "embed", "object", "video", "audio"):
            out.miss("Frames, sound and video, not loaded", n.at.get("src") or n.at.get("data") or n.tag)
    out.miss("Remarks in the source", count=page.remarks)
    if "Scripts, left out" in out.missed and sum(map(len, out.blocks)) < 300:
        out.miss("Content that scripts would build in a browser", "the page itself holds almost no text")


# ---------- the parts of a file ----------

def unpack(box, info, limit):
    """One entry of a ZIP file as a stream. Its size is judged before anything is unpacked."""
    if info.flag_bits & 1:
        raise Refused("protected with a password")
    if info.compress_type not in (0, 8):
        raise Refused(f"packed with method {info.compress_type}, which this reader cannot unpack")
    if info.file_size > limit or info.file_size > 1_000_000 and info.file_size > RATIO * max(info.compress_size, 1):
        raise Refused(f"unpacks to {size(info.file_size)} from {size(info.compress_size)}, which is over the limit")
    return box.open(info)


def rescue(data):
    """What can still be unpacked from a ZIP file without its end: name -> bytes. The last entry may be cut."""
    found, at = {}, data.find(b"PK\x03\x04")
    while 0 <= at < len(data) - 30 and len(found) < 5000:
        flags, method, _, _, packed, _, n, more = struct.unpack_from("<HHIIIIHH", data, at + 6)
        name, start, body = data[at + 30:at + 30 + n].decode("utf-8", "replace"), at + 30 + n + more, bytearray()
        at = start + packed
        if method == 0:
            body += data[start:at]
        elif method == 8:
            inflate, at = zlib.decompressobj(-15), start
            try:
                while not inflate.eof and at < len(data) and len(body) < PART:
                    body += inflate.decompress(data[at:at + 65536], PART)
                    at = min(at + 65536, len(data))
                at -= len(inflate.unused_data)
            except zlib.error:
                pass
        if body and not flags & 1:
            found[name] = bytes(body)
        at = data.find(b"PK\x03\x04", at)
    return found


def short(root):
    """Drops the addresses in front of the names, because two sets of them are in use. Ids of relations keep an r: in front."""
    for e in root.iter():
        e.tag = e.tag[e.tag.find("}") + 1:]
        if any("}" in k for k in e.attrib):
            e.attrib = {("r:" if k.partition("}")[0].endswith("/relationships") else "") + k[k.find("}") + 1:]: v for k, v in e.attrib.items()}
    return root


class Package:
    """The parts of a ZIP based file. If its end is missing, the parts that are left are taken from the front."""

    def __init__(self, data, out):
        self.out, self.box, self.loose, self.texts, self.opened, self.again = out, None, {}, {}, set(), 0
        self.rels = lru_cache(None)(self.rels)  # The notes of a document all ask for the same list
        try:
            self.box = zipfile.ZipFile(io.BytesIO(data))
        except BAD:
            self.loose = rescue(data)
        self.names = [i.filename for i in self.box.infolist()] if self.box else list(self.loose)
        self.at = {n.replace("\\", "/").lstrip("/").lower(): n for n in self.names}
        if not self.box:
            lost = [p for p in (t.get("PartName", "").lstrip("/") for t in self.tree("[Content_Types].xml").iter("Override")) if p not in self]
            out.broken.append("the end of the ZIP is missing, so the file is cut off. " + (f"Lost: {', '.join(lost[:12])}" if lost
                                                                                           else f"{len(self.names)} parts could still be read"))
        main = [t for k, t, outside in self.rels("").values() if k == "officeDocument" and not outside] + ["word/document.xml", "xl/workbook.xml", "ppt/presentation.xml"]
        self.main = next((t for t in main if t in self), None)

    def __contains__(self, name):
        return name.lower() in self.at

    def open(self, name, limit=PART):
        name = self.at[name.lower()]
        self.again += (self.box.getinfo(name).file_size if self.box else len(self.loose[name])) * (name in self.opened)
        self.opened.add(name)
        if self.again > AGAIN:
            raise Refused(f"it names its part {name} again and again, which no real file does")
        try:
            return unpack(self.box, self.box.getinfo(name), limit) if self.box else io.BytesIO(self.loose[name])
        except Refused as e:
            raise Refused(f"its part {name} is {e}" if str(e)[0] == "p" else f"its part {name} {e}")

    def read(self, name):
        try:
            with self.open(name) as f:
                return f.read()
        except BAD as e:
            self.out.broken.append(f"{name} is damaged ({one_line(e)}), so nothing of it was read")
            return b""

    def tree(self, name):
        """The root element of a part, with short names. An empty element if there is no such part. Of damaged XML, what stands before the fault is kept."""
        data, root = self.read(name) if name in self else b"", ET.Element("none")
        if any(mark in data for mark in DOCTYPE):
            raise Refused("its XML declares a document type or entities. Office programs never write that, and it can be used to read other files or to fill the memory")
        try:
            root = ET.fromstring(data) if data else root
        except ET.ParseError as fault:
            pull = ET.XMLPullParser(("start",))
            pull.feed(data)
            try:
                root = next(pull.read_events())[1]
            except (StopIteration, ET.ParseError):
                pass
            self.out.broken.append(f"{name} is damaged ({fault}). Only what stands before that place could be read")
        fields = {t for f in short(root).iter("fld") for t in f}
        self.texts[name] = [t.text for t in root.iter() if t.tag in ("t", "delText") and t.text and t not in fields]
        return root

    def stream(self, name, holder, *tags):
        """Elements of a large part one after the other as (short name, element). Each is thrown away after its use."""
        names, above, tail = {}, None, b""
        try:
            with self.open(name, STREAM) as f:
                pull, more = ET.XMLPullParser(("start", "end")), f.read(1 << 18)
                while more:
                    if any(mark in tail + more for mark in DOCTYPE):
                        raise Refused("its XML declares a document type or entities")
                    pull.feed(more)
                    for event, e in pull.read_events():
                        tag = names.get(e.tag) or names.setdefault(e.tag, e.tag[e.tag.find("}") + 1:])
                        if event == "start":
                            above = e if tag == holder else above
                        elif tag in tags:
                            yield tag, e
                            if above is not None:
                                above.clear()
                    tail, more = more[-40:], f.read(1 << 18)
        except (ET.ParseError, *BAD) as fault:
            self.out.broken.append(f"{name} is damaged ({one_line(fault)}). Only what stands before that place could be read")

    def rels(self, part):
        """What a part refers to: id -> (kind, target, True if it lies outside the file)."""
        folder, _, base = part.rpartition("/")
        found = {}
        for r in self.tree(f"{folder}/_rels/{base}.rels".lstrip("/")):
            outside, target = r.get("TargetMode") == "External", r.get("Target", "")
            inner = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
            found[r.get("Id")] = (r.get("Type", "").rsplit("/", 1)[-1], target if outside else inner, outside)
        return found


NO_REL = ("", "", False)


def of_kind(rels, *kinds):
    return list(dict.fromkeys(target for kind, target, outside in rels.values() if kind in kinds and not outside))


def val(e, name, key="val"):
    """The value of a child such as <w:ilvl w:val="1"/>, or None."""
    e = e.find(name) if e is not None else None
    return e.get(key) if e is not None else None


def on(e, name):
    """Whether a switch such as <w:b/> is there and not turned off."""
    e = e.find(name) if e is not None else None
    return e is not None and e.get("val", "1") not in ("0", "false", "off", "none")


def choice(e):
    """Some content is stored twice, as Choice for new programs and as Fallback for old ones. Reading both would double it."""
    return e if e.find("Choice") is None else e.find("Choice")


def within(node, *names):
    """Elements with these names below a node, but not those inside another match."""
    for e in choice(node):
        if e.tag in names:
            yield e
        else:
            yield from within(e, *names)


def text_of(node, name="t"):
    """All text below a node. A new line in it becomes a space, so that two numbers never melt into one."""
    return "".join(" " if e.tag in ("br", "p") else e.text or "" for e in (node.iter() if node is not None else ()) if e.tag in (name, "br", "p"))


def attached(pkg, out):
    """Who wrote the file, and what travels along in it: macros, embedded files, sound, links to other files, signatures."""
    fact = {e.tag: one_line(e.text or "") for part in ("docProps/core.xml", "meta.xml") for e in pkg.tree(part).iter()}
    first, last = fact.get("initial-creator") or fact.get("creator"), fact.get("lastModifiedBy") or fact.get("initial-creator") and fact.get("creator")
    facts = ("title:", fact.get("title"), 120), ("by", first, 60), ("last changed by", last, 60), ("on", fact.get("modified") or fact.get("date"), 10)
    out.facts += [f"{word} {fact[:n]}" for word, fact, n in facts if fact]
    for name in pkg.names:
        low = name.lower()
        if low.endswith("vbaproject.bin"):
            found = dict.fromkeys(m.decode("latin-1") for m in re.findall(rb"(?:Document|Module|Class|BaseClass)=([\w .-]{1,60})", pkg.read(name)))
            out.miss("Macros, neither read nor run", "modules " + ", ".join(found) if found else name)
        for label, pattern in (("Macros, neither read nor run", r"(basic|scripts)/.+/(?!script-l[bc]\.|dialog-l[bc]\.)[^/]+\.(xml|py|js|bsh)$"),
                               ("Embedded files (read one with --member)", r"(.*/embeddings/|.*/activex/.*\.bin$)"),
                               ("Sound and video", r".*media/[^/]+\.(mp[34]|m4[av]|wav|wma|wmv|avi|mov|webm|ogg)$"),
                               ("Links to other workbooks, whose stored values may be old", r"xl/externallinks/[^/_]+\.xml$"),
                               ("Digital signatures, not checked", r"_xmlsignatures/sig|meta-inf/documentsignatures")):
            if re.match(pattern, low):
                out.miss(label, ", ".join(t for _, t, _ in pkg.rels(name).values()) or name if "Links" in label else name)


def caption(e):
    """The title of a chart or an axis. It is typed there, or it comes from a cell."""
    title = e.find("title") if e is not None else None
    return one_line(text_of(title)) or one_line(text_of(title, "v"))


def chart(pkg, part, out):
    """The numbers behind a chart as a table, as far as the file stores them. Their unit is often told by the title of an axis alone."""
    root, lines = pkg.tree(part), []
    unit = lambda axis: next((f", drawn in {x.get('val')}" for x in axis.iter() if x.tag in ("builtInUnit", "custUnit")), "")
    axes = [caption(a) + unit(a) for a in root.iter() if a.tag.endswith("Ax") and caption(a)]
    title = caption(root.find("chart")) + f" (axes: {'; '.join(axes)})" * bool(axes)
    points = lambda s, *names: {whole(p.get("idx")): p.findtext("v") or "" for n in names if s.find(n) is not None for p in s.find(n).iter("pt")}
    for s in root.iter("ser"):
        own = {whole(val(d, "idx")): one_line(text_of(d.find("tx"))) for d in s.iter("dLbl")}  # What somebody wrote beside single points
        values = {i: f"{v} ({esc(own[i])})" if own.get(i) else v for i, v in points(s, "val", "yVal").items()}
        lines.append((esc(text_of(s.find("tx"), "v")), points(s, "cat", "xVal"), values))
    spots = sorted({i for _, _, values in lines for i in values})
    out.miss("Points of a chart after the first 200", title or part, max(len(spots) - 200, 0))
    if not spots:
        out.miss("Charts without stored numbers", title or part)
        return Node("p", kids=[f"(chart {title})"])
    labels = {i: esc(t) for _, names, _ in lines for i, t in names.items()}
    return Node("raw", kids=[Raw(table([["Chart " + esc(title), *(name for name, _, _ in lines)],
                                        *([labels.get(i, ""), *(values.get(i, "") for _, _, values in lines)] for i in spots[:200])]))])


def equation(e):
    """An equation in one line of plain signs: (a+b)/c, x^2, a_i."""
    part = lambda name: "".join(map(equation, e.findall(name)))
    group = lambda text: text if re.fullmatch(r"\w*|\([^()]*\)", text) else f"({text})"
    sign = lambda name, other: next((x.get("val", "") for x in e.iter(name)), other)
    if e.tag == "t" or e.tag.endswith("Pr"):
        return re.sub(r"[\u2061-\u2064]", " ", e.text or "") if e.tag == "t" else ""
    if e.tag == "f":
        return f"{group(part('num'))}/{group(part('den'))}"
    if e.tag in ("sSup", "sSub", "sSubSup", "nary"):
        ends = "".join(mark + group(part(name)) for mark, name in (("_", "sub"), ("^", "sup")) if part(name))
        return sign("chr", "\u222b") + ends + " " + part("e") if e.tag == "nary" else group(part("e")) + ends
    if e.tag == "rad":
        return f"root{'_' + part('deg') if part('deg') else ''}({part('e')})"
    if e.tag == "d":
        return sign("begChr", "(") + ", ".join(map(equation, e.findall("e"))) + sign("endChr", ")")
    return "[" + "; ".join(", ".join(map(equation, row.findall("e"))) for row in e.findall("mr")) + "]" if e.tag == "m" else "".join(map(equation, e))


def smart(pkg, part, out):
    """The texts of a SmartArt drawing as a list."""
    texts = [t for t in (one_line(text_of(p)) for p in pkg.tree(part).iter("pt") if p.get("type", "node") in ("node", "asst")) if t]
    out.miss("Arrangement of SmartArt drawings, whose texts are given as a list", texts[0] if texts else part)
    return [Node("item", {"label": "-", "depth": 0}, [t]) for t in texts]


# Words that stand around the number of a page in common languages
PAGE_WORDS = set("page pages pg p pp no of sheet slide seite seiten blatt folie s von sur de pag pagina p\u00e1g p\u00e1gina hoja di van blz sida side av af sivu str "
                 "strana strona stranica od z din sayfa halaman dari \u0441\u0442\u0440 \u0441\u0442\u0440\u0430\u043d\u0438\u0446\u0430 \u0438\u0437 "
                 "\u7b2c \u9875 \u9801 \u5171 \u7b2c\u9875 \u5171\u9875 \u30da\u30fc\u30b8 \ucabd oldal trang "
                 "\u0441\u0442\u043e\u0440\u0456\u043d\u043a\u0430 \u0441\u0442\u043e\u0440 \u0437 "
                 "\u03c3\u03b5\u03bb\u03af\u03b4\u03b1 \u03c3\u03b5\u03bb \u03b1\u03c0\u03cc \u0635\u0641\u062d\u0629 \u0645\u0646 \u05e2\u05de\u05d5\u05d3 \u05de\u05ea\u05d5\u05da".split())


def says(text, paged=True):
    """The words and numbers of a header, without those around the number of the page. That number itself has to be taken out before."""
    text = re.sub(r"\b([a-z]) (?=[a-z]\b)", r"\1", text.lower())  # Word itself writes "P a g e | 1"
    return set(re.findall(r"[^\W_]+", text)) - (PAGE_WORDS if paged else set())


def edge(out, text, paged, seen):
    """A header or footer is worth a line, unless it holds only the number of the page."""
    text = one_line(text)
    out.miss(HEADERS, f'"{text}"', int(text not in seen and bool(says(text, paged))))
    seen.add(text)


def unplaced(pkg, out):
    """A comparison at the end: all words that were read so far have to stand in the Markdown or in the report. The others are named here."""
    bare, lost, near, far = lambda text: re.sub(r"[\W\d_]", "", text), {}, 0, 0
    have = bare("".join([*out.blocks, *(d for group in (out.missed, out.marked) for _, details in group.values() for d in details)]))
    for name, text in ((n, t) for n, texts in pkg.texts.items() if not re.search("slide(Layout|Master)", n) for t in texts if bare(t)):
        spot = have.find(bare(text), near, near + 5_000)  # Most words follow right behind the last ones
        if spot >= 0:
            near = spot
            continue
        spot = have.find(bare(text), far, far + 50_000)  # Others do so in the report, or in the notes
        spot = spot if spot >= 0 else have.find(bare(text))
        far = max(spot, 0)
        lost.update({one_line(text): name} if spot < 0 else {})
    for text, name in lost.items():
        out.miss("Words that found no place in the Markdown", f'"{text}" ({name})')


# ---------- Word ----------

PAGE_FIELD = re.compile(r"\s*(?:PAGE|NUMPAGES|SECTIONPAGES|SECTION)\b")
BARE_FIELD = re.compile(r"\s*(?:MACROBUTTON\s+\S+\s+(?=\S)|(?=EQ\s))(.*)", re.S)  # A place to fill in, or an old equation: they show their own code
WINGDINGS = {0xB7: "\u2022", 0xA7: "\u2022", 0xD8: "\u2022", 0xFC: "\u2713", 0xE0: "\u2192", 0xFE: "[x]", 0xFD: "[x]", 0x78: "[x]", 0xA8: "[ ]", 0x6F: "[ ]", 0x71: "[ ]"}
SYMBOL = {**{i: chr(i) for i in range(32, 65)}, **dict(zip(range(0x61, 0x7B),
        "\u03b1\u03b2\u03c7\u03b4\u03b5\u03c6\u03b3\u03b7\u03b9\u03d5\u03ba\u03bb\u03bc\u03bd\u03bf\u03c0\u03b8\u03c1\u03c3\u03c4\u03c5\u03d6\u03c9\u03be\u03c8\u03b6")),
          0xB0: "\u00b0", 0xB1: "\u00b1", 0xA3: "\u2264", 0xB3: "\u2265", 0xB4: "\u00d7", 0xB9: "\u2260", 0xAE: "\u2192", 0xB7: "\u2022",
          0x57: "\u03a9", 0x44: "\u0394", 0x53: "\u03a3"}


class Word(Web):
    """A Word file. Changes and comments stand in the text with marks of their own. What has no place in it goes into the report."""

    def __init__(self, pkg, out, root):
        super().__init__(out)
        self.pkg, self.rel, self.line, self.fields, self.open, self.moves, self.move = pkg, pkg.rels(pkg.main), [], [], {}, {}, None
        self.near, self.serial, self.used, self.numbers, self.quoted, self.quiet = None, 0, set(), {}, set(), ()
        parts = lambda kind: [e for path in of_kind(self.rel, kind) for e in pkg.tree(path)]
        self.styles, rules = {s.get("styleId"): s for s in parts("styles") if s.tag == "style"}, parts("numbering")
        self.levels = {a.get("abstractNumId"): {whole(x.get("ilvl")): x for x in a.findall("lvl")} for a in rules if a.tag == "abstractNum"}
        styled = {val(a, "styleLink"): a.get("abstractNumId") for a in rules}  # A list can hold no rule itself but name a list style, which has one
        real = {a.get("abstractNumId"): styled.get(val(a, "numStyleLink") or "", a.get("abstractNumId")) for a in rules if a.tag == "abstractNum"}
        self.nums = {n.get("numId"): (real.get(val(n, "abstractNumId")), {whole(o.get("ilvl")): o for o in n.findall("lvlOverride")}) for n in rules if n.tag == "num"}
        self.notes = {(kind, n.get("id")): (n, path) for kind in ("footnotes", "endnotes") for path in of_kind(self.rel, kind) for n in pkg.tree(path)
                      if n.get("type", "normal") == "normal"}
        more, self.comments = {e.get("paraId"): e for e in parts("commentsExtended")}, {}
        for c in parts("comments"):
            state = next((more[p.get("paraId")] for p in c.iter("p") if p.get("paraId") in more), {})
            self.comments[c.get("id")] = (c, ", reply" * bool(state.get("paraIdParent")) + ", resolved" * (state.get("done") in YES))
        self.give(self.nodes(root))
        for m in self.moves.values():
            if "to" not in m:
                out.mark(CHANGES, f'moved "{one_line(m["text"])}" ({m["who"]}){m["from"]} to a place that this file does not hold')
        for key, (c, _) in self.comments.items():
            if key not in self.quoted:
                out.miss("Comments without a place in the text", f'{c.get("author") or "unknown"}: "{self.flat(self.nodes(c))}"')
        unplaced(pkg, out)
        seen, self.margin = set(), True
        for path in dict.fromkeys(of_kind(self.rel, "header", "footer")):
            root, self.rel, self.place = pkg.tree(path), pkg.rels(path), ""
            text = " ".join(self.words([n]) for n in [*self.nodes(root), *self.after]) + "".join(f' watermark "{t.get("string")}"' for t in root.iter("textpath"))
            edge(out, text, any(PAGE_FIELD.match(f.text or f.get("instr") or "") for f in root.iter() if f.tag in ("instrText", "fldSimple")), seen)
            self.after = []

    def of_style(self, style, test):
        """The first answer that a style, or one of those it is based on, gives."""
        for _ in range(20):
            found = test(self.styles[style]) if style in self.styles else None
            if found is not None or style not in self.styles:
                return found
            style = val(self.styles[style], "basedOn")

    def heading(self, pPr, style):
        """Level 1 to 9, or 0. A German Word calls the style berschrift2, but its name inside is still "heading 2"."""
        def level(s):
            m, deep = re.fullmatch(r"heading ([1-9])|title", (val(s, "name") or "").lower()), val(s.find("pPr"), "outlineLvl")
            return whole(m[1], 1) if m else whole(deep) + 1 if deep is not None else None
        own = val(pPr, "outlineLvl")
        return (whole(own) + 1 if own is not None else self.of_style(style, level) or 0) % 10

    def number(self, pPr, style):
        """The label and the depth of a numbered paragraph."""
        own = pPr.find("numPr") if pPr is not None else None
        of_style = lambda key: self.of_style(style, lambda s: val(s.find("pPr/numPr"), key))
        num, depth = val(own, "numId") or of_style("numId"), whole(val(own, "ilvl") or of_style("ilvl"))
        abstract, override = self.nums.get(num, (None, {}))
        rule = lambda i: next((x for x in (override[i].find("lvl") if i in override else None, self.levels.get(abstract, {}).get(i)) if x is not None), None)
        if rule(depth) is None:
            return "", 0
        count, begin = self.count.setdefault(abstract, {}), val(override.get(depth), "startOverride")
        if begin and num not in self.used:  # A second list with the same rule goes on counting, unless it says for this level where to start
            self.used.add(num)
            count[depth] = whole(begin) - 1
        kind = lambda i: "decimal" if on(rule(depth), "isLgl") and val(rule(i), "numFmt") != "decimalZero" else val(rule(i), "numFmt") or "decimal"
        kept = {i: n for i, n in count.items() if i > depth and rule(i) is not None and whole(val(rule(i), "lvlRestart"), 9) <= depth}
        label = self.label(abstract, depth, kind, val(rule(depth), "lvlText") or "", lambda i: whole(val(rule(i), "start"), 1))
        count.update(kept)  # Levels that do not start again below a new point
        return "-" if kind(depth) == "bullet" else label, depth

    def nodes(self, parent):
        """The paragraphs and tables below an element, one after the other."""
        for e in choice(parent):
            if e.tag in ("p", "tbl"):
                yield self.paragraph(e) if e.tag == "p" else self.rows(e)
            elif e.tag in ("altChunk", "subDoc"):
                self.out.miss("Parts from other files, not read", self.rel.get(e.get("r:id"), NO_REL)[1])
            elif not e.tag.endswith("Pr"):
                yield from self.nodes(e)

    def paragraph(self, p):
        outer, self.line, self.serial, pPr = self.line, [], self.serial + 1, p.find("pPr")
        style = val(pPr, "pStyle")
        level, (label, depth) = self.heading(pPr, style), self.number(pPr, style)
        self.runs(p, bool(self.of_style(style, lambda s: on(s.find("rPr"), "vanish") or None)))
        for mark in (pPr.find("rPr/ins"), pPr.find("rPr/del")) if pPr is not None else ():
            if mark is not None:  # The end of the paragraph itself was added or deleted, so the change goes on in the next one
                if self.near != (*self.author(mark), self.serial, self.last()):
                    self.log(mark, "(a paragraph break)" if self.words(self.line).strip() else "(an empty paragraph)")
                self.near = (*self.author(mark), self.serial + 1, 0)
        self.restyled(self.line, pPr)
        kids, self.line = self.line, outer
        if level and self.words(kids).strip():
            return Node(f"h{min(level, 6)}", kids=[Raw(label + " " if label else ""), *kids])
        return Node("item", {"label": label, "depth": depth}, kids) if label else Node("p", kids=kids)

    def rows(self, tbl):
        """A table. A cell that goes on from the row above makes that one longer."""
        done, above = [], {}
        for tr in within(tbl, "tr"):
            col, marks, outer = whole(val(tr.find("trPr"), "gridBefore")), [m for m in (tr.find("trPr/ins"), tr.find("trPr/del")) if m is not None], self.quiet
            kids, self.quiet = [Node("td") for _ in range(min(col, 60))], [m.tag for m in marks]  # One change for the row, not one more for each cell
            for tc in within(tr, "tc"):
                pr = tc.find("tcPr")
                wide, merge = whole(val(pr, "gridSpan"), 1), pr.find("vMerge") if pr is not None else None
                if merge is not None and merge.get("val") != "restart" and col in above:
                    above[col].at["rowspan"] += 1
                    under = one_line(self.words(self.nodes(tc))) if next(tc.iter("r"), None) is not None else ""
                    if under:
                        self.out.miss(UNDER, f'"{under}"')
                else:
                    above[col] = Node("td", {"colspan": wide, "rowspan": 1}, self.nodes(tc))
                    kids.append(above[col])
                col += wide
            self.quiet = outer
            for m in marks:
                self.log(m, "(table row) " + re.sub(r"\{\+\+|\{--|\+\+\}|--\}", "", " | ".join(one_line(self.words(k.kids)) for k in kids)))
            done.append(Node("tr", kids=kids))
        return Node("table", kids=done)

    def cut(self, start):
        """Take the pieces after this place out of the line."""
        kids = self.line[start:]
        del self.line[start:]
        return kids

    def runs(self, node, hidden=False):
        """Everything inside a paragraph, added to the line."""
        for e in choice(node):
            tag, start = e.tag, len(self.line)
            if tag == "r":
                self.run(e, hidden)
            elif tag in ("moveToRangeStart", "moveFromRangeStart"):
                self.move = e.get("name")
            elif tag == "commentRangeStart":
                self.open[e.get("id")] = (self.serial, start)
            elif tag in ("oMath", "oMathPara"):
                self.line.append(one_line(equation(e)))
                self.out.mark(EQUATIONS)
            elif tag == "sdt" and e.find("sdtPr/checkbox") is not None:
                self.line.append("[x]" if val(e, "sdtPr/checkbox/checked") in YES else "[ ]")
            elif not tag.endswith("Pr"):
                self.runs(e, hidden)
                if tag in ("ins", "del", "moveTo", "moveFrom"):
                    self.change(e, self.cut(start))
                elif tag == "fldSimple":
                    self.field(start, e.get("instr", ""))
                elif tag == "hyperlink":
                    _, target, outside = self.rel.get(e.get("r:id"), NO_REL)
                    self.line.append(Node("a", {"href": target if outside else ""}, self.cut(start)))

    def run(self, r, hidden):
        rPr, start = r.find("rPr"), len(self.line)
        if rPr is not None and (rPr.find("vanish") is not None or val(rPr, "rStyle")):
            hidden = on(rPr, "vanish") if rPr.find("vanish") is not None else hidden or bool(self.of_style(val(rPr, "rStyle"),
                    lambda s: on(s.find("rPr"), "vanish") or None))
        for e in r:
            tag, kind = e.tag, e.get("fldCharType")
            if tag in ("t", "delText"):
                self.line.append(self.signs(e.text or "", val(rPr, "rFonts", "ascii")))
            elif tag == "sym":
                code = int(e.get("char"), 16) if re.fullmatch("[0-9A-Fa-f]{1,4}", e.get("char", "")) else 0x20
                self.line.append(self.signs(chr(code | 0xF000 if code < 256 else code), e.get("font")))
            elif tag in ("tab", "ptab", "noBreakHyphen"):
                self.line.append("-" if tag == "noBreakHyphen" else " ")
            elif tag in ("br", "cr") and e.get("type") not in ("page", "column"):
                self.line.append(Node("br"))
            elif tag == "instrText" and self.fields:
                self.fields[-1][0] += e.text or ""
            elif kind == "begin":
                self.fields.append(["", (0, 0)])
                for box in e.iter("checkBox"):
                    self.line.append("[x]" if on(box, "checked") or box.find("checked") is None and on(box, "default") else "[ ]")
                for box in e.iter("ddList"):  # The answer that was chosen from a list
                    self.line += [x.get("val") or "" for x in box.findall("listEntry")[whole(val(box, "result") or val(box, "default")):][:1]]
            elif kind == "separate" and self.fields:
                self.fields[-1][1] = (self.serial, start)
            elif kind == "end" and self.fields:
                code, (serial, at) = self.fields.pop()
                if serial:
                    self.field(at if serial == self.serial else 0, code)
                elif BARE_FIELD.match(code):
                    self.line.append(one_line(BARE_FIELD.match(code)[1]))
            elif tag in ("footnoteReference", "endnoteReference"):
                self.note(tag[:-9] + "s", e.get("id"))
            elif tag == "commentReference":
                self.comment(e.get("id"))
            elif tag == "ruby":  # The word first, and behind it how it is read
                for part in e.findall("rubyBase") + e.findall("rt"):
                    at = len(self.line)
                    self.runs(part, hidden)
                    self.line.append(Node(part.tag, kids=self.cut(at)))
            elif tag in ("drawing", "pict", "object", "AlternateContent"):
                self.drawing(e)
        kids = self.cut(start)
        if self.words(kids).strip():
            self.restyled(kids, rPr)
            if hidden:
                key, tail = ("hidden", self.serial, start), self.where()
                self.out.miss(HIDDEN, f'"{self.words(kids)}"{tail}', joins=tail if self.near == key else None)
                self.near = key
                return
            for tag in ("b" * on(rPr, "b") + "i" * on(rPr, "i"), "s" * (on(rPr, "strike") or on(rPr, "dstrike")), "sup" * (val(rPr, "vertAlign") == "superscript")):
                kids = [Node(tag, kids=kids)] if tag else kids
        self.line += kids

    def signs(self, text, font):
        """Letters of a picture font stand in a private range of numbers. Those that are known get their real sign, the others are named."""
        def sign(m):
            found = (SYMBOL if font == "Symbol" else WINGDINGS).get(ord(m[0]) & 0xFF)
            if not found:
                self.out.miss("Signs of a picture font, shown as [?]", f"{font or 'unknown font'} {ord(m[0]) & 0xFF:02X}{self.where()}")
            return found or "[?]"
        return re.sub("[\uf000-\uf0ff]" + "|[!-\xff]" * (font in ("Symbol", "Wingdings")), sign, text)

    def field(self, start, code):
        """The result of a field: a link gets its target, and the number of the page is dropped from a header."""
        target, kids = re.match(r'\s*HYPERLINK\s+"([^"]+)"', code), self.cut(start)
        if not (self.margin and PAGE_FIELD.match(code)):
            self.line += [Node("a", {"href": target[1]}, kids)] if target else kids

    def author(self, e):
        return e.tag, e.get("author") or "unknown", (e.get("date") or "")[:10]

    def log(self, e, text, joins=False):
        """One more pending change for the report, or a further piece of the last one."""
        tag, who, day = self.author(e)
        if tag not in self.quiet:
            tail = f" ({who}, {day}{self.where()})"
            self.out.mark(CHANGES, f'{"" if joins else "added " if tag == "ins" else "deleted "}"{text}"{tail}', joins=tail if joins else None)

    def restyled(self, kids, pr):
        """A pending change of the look alone. Neighbouring runs of one change count once."""
        for e in pr if pr is not None and self.words(kids).strip() else ():
            if e.tag in ("rPrChange", "pPrChange"):
                key, tail = (*self.author(e), self.serial), " ({1}, {2}{0})".format(self.where(), *self.author(e)[1:])
                self.out.miss(LOOKS, f'"{self.words(kids)}"{tail}', joins=tail if self.near == key else None)
                self.near = key

    def last(self):
        """The last piece of the line. Only a change that starts right behind the closing mark of another one can go on with it."""
        return self.line[-1] if self.line else 0

    def change(self, e, kids):
        text = self.words(kids)
        if not text.strip():
            self.line += kids
        elif e.tag in ("ins", "del"):
            left, right = map(Raw, ("{++", "++}") if e.tag == "ins" else ("{--", "--}"))
            joins = self.near == (*self.author(e), self.serial, self.last())  # Word cuts one change into pieces where the look differs
            self.log(e, " " * (joins and not self.line) + text, joins)
            self.line = [*self.line[:-1], *kids, right] if joins and self.line else [*self.line, left, *kids, right]
            self.near = (*self.author(e), self.serial, right)
        else:
            move = self.moves.setdefault(self.move or text, {"n": len(self.moves) + 1, "text": text, "who": ", ".join(self.author(e)[1:]), "from": " from further down"})
            if e.tag == "moveFrom":
                move["from"] = " from " + (self.place or "the start")
                self.line.append(Raw(f"{{--moved text {move['n']} stood here--}}"))
            else:
                tail, joins = f" ({move['who']}){move['from']} to {self.place or 'the start'}", "to" in move
                self.out.mark(CHANGES, f'{"" if joins else "moved "}"{text}"{tail}', joins=tail if joins else None)
                self.line += [Raw("{++"), *kids, Raw(f"++}} (moved text {move['n']})")]
                move["to"] = True

    def comment(self, key):
        if key in self.comments and key not in self.quoted:
            self.quoted.add(key)
            (c, state), (serial, start) = self.comments[key], self.open.get(key, (None, 0))
            about = one_line(self.words(k for k in self.line[start:] if not isinstance(k, Raw))) if serial == self.serial else ""
            head = f"{c.get('author') or 'unknown'}{', ' + c.get('date')[:10] if c.get('date') else ''}{state}" + (f', on "{about[:60]}"' if about else "")
            self.line.append(Raw(f"{{>>{head}: {self.flat(self.nodes(c))}<<}}"))
            self.out.mark(COMMENTS)

    def note(self, kind, key):
        if (kind, key) in self.notes and (kind, key) not in self.numbers:
            node, path = self.notes[kind, key]
            self.numbers[kind, key] = f"[^{'e' * (kind == 'endnotes')}{1 + sum(k[0] == kind for k in self.numbers)}]"
            keep, self.rel = self.rel, self.pkg.rels(path)
            self.after.append(Node("raw", kids=[Raw(f"{self.numbers[kind, key]}: {self.flat(self.nodes(node))}")]))
            self.rel = keep
        self.line.append(Raw(self.numbers.get((kind, key), "")))

    def drawing(self, node):
        found, alt = list(within(node, "txbxContent", "pic", "chart", "relIds", "imagedata", "OLEObject", "textpath")), next(
            (d.get("descr") or d.get("title") for d in node.iter("docPr")), "")
        for e in found:
            target = next((self.rel[x.get(k)][1] for x in e.iter() for k in ("r:embed", "r:link", "r:dm", "r:id") if x.get(k) in self.rel), "")
            if e.tag == "txbxContent" or e.get("string") and not self.margin:  # A box, or words that are drawn. In a header, such words are a watermark
                self.after.append(Node("blockquote", {"lead": "[text box] "}, self.nodes(e) if e.tag == "txbxContent" else [e.get("string")]))
                self.out.mark(BOXES + ", after the paragraph they hang on", count=int(not self.margin))
            elif e.tag in ("pic", "imagedata"):
                own = next((c.get("descr") for c in e.iter("cNvPr")), None) or e.get("title")
                self.line.append(Node("img", {"alt": own or alt or "", "src": target}))
            elif e.tag in ("chart", "relIds"):
                self.after += [chart(self.pkg, target, self.out)] if e.tag == "chart" else smart(self.pkg, target, self.out)
        if not found:
            self.line.append(text_of(node.find("Fallback")))  # An emoji
            self.out.miss("Drawn shapes without text", (alt or "a shape") + self.where(), int(not self.line[-1]))


# ---------- numbers and dates in cells ----------

DOLLAR = '"$"#,##0{0};("$"#,##0{0})'
FORMATS = {1: "0", 2: "0.00", 3: "#,##0", 4: "#,##0.00", 9: "0%", 10: "0.00%", 11: "0.00E+00", 17: "mmm-yy", 18: "h:mm", 19: "h:mm:ss",
           20: "h:mm", 21: "h:mm:ss", 22: "d/m/yy h:mm",
           45: "mm:ss", 46: "[h]:mm:ss", 47: "mm:ss.0", 48: "0.0E+0", 49: "@", **dict.fromkeys((5, 6, 42), DOLLAR.format("")),
           **dict.fromkeys((7, 8, 44), DOLLAR.format(".00")),
           **dict.fromkeys((37, 38, 41), "#,##0;(#,##0)"), **dict.fromkeys((39, 40, 43), "#,##0.00;(#,##0.00)"),
           **dict.fromkeys((14, 15, 16, *range(27, 32), 36, *range(50, 55), 57, 58), "d/m/yy"), **dict.fromkeys((32, 33, 34, 35, 55, 56), "h:mm")}
TOKEN = re.compile(r'"([^"]*)"?|\\(.)|[_*].|\[([^\]]*)\]?|(General|AM/PM|A/P|E[+-]|.)', re.S | re.I)
COMPARE = {"<": lambda a, b: a < b, ">": lambda a, b: a > b, "=": lambda a, b: a == b, "<=": lambda a, b: a <= b, ">=": lambda a, b: a >= b, "<>": lambda a, b: a != b}


@lru_cache(5000)
def sections(code):
    """A number format as up to four lists of (kind, text). lit is plain text, in stood in [brackets], sign has a meaning."""
    parts = [[]]
    for m in TOKEN.finditer(code):
        if m[4] == ";":
            parts.append([])
        elif m[4] or m[3] or m[1] or m[2]:
            parts[-1].append(("sign", m[4]) if m[4] else ("in", m[3]) if m[3] else ("lit", m[1] or m[2]))
    return parts


def plain(value, digits):
    """A number without a format: no exponent, and none of the noise behind the 15th digit. However large it is, it keeps its cents."""
    digits = min(max(digits, len(str(int(abs(value)))) + 2), 15)
    return format(Decimal(f"{value:.{digits}g}"), "f") if 1e-9 < abs(value) < 1e21 or not value else f"{value:.{digits}g}"


def moment(value, part, start):
    """A day count as 2026-03-31, 14:15 or both. Dates always look like this, because 03/04 can be read in two ways.
    None if the format is no date, and nothing if the calendar has no such day."""
    signs = "".join(t.lower() for k, t in part if k == "sign" and t.isalpha())
    run, exact = next((t.lower() for k, t in part if k == "in" and re.fullmatch("(?i)h+|m+|s+", t)), ""), ("sign", ".") in part
    if not run and not set(signs) & set("dmyhs"):
        return None
    days, rest = divmod(round(value * 86400, 3 if exact else 0), 86400)
    tail = lambda s: (f":{s:06.3f}".rstrip("0").rstrip(".") if exact else f":{int(s):02}") if "s" in signs or run == "ss" else ""
    if run:  # Hours that run past a day stay hours
        total = days * 86400 + rest
        return (f"{int(total)}" if run[0] == "s" else f"{int(total // 60)}" + tail(total % 60) if run[0] == "m"
                else f"{int(total // 3600)}:{int(total % 3600 // 60):02}" + tail(total % 60))
    clock = "h" in signs or "s" in signs
    try:
        day = (datetime.date(1904, 1, 1) if start == 1904 else datetime.date(1899, 12, 30)) + datetime.timedelta(int(days) + (start == 1900 and 0 < days < 60))
    except OverflowError:
        return ""
    text = day.isoformat() if start == 1904 or days else "1900-01-00"
    text = text if "d" in signs or "y" not in signs else text[:7] if "m" in signs else text[:4]
    hours = (f"{int(rest // 3600):02}:" if "h" in signs else "") + f"{int(rest % 3600 // 60):02}" + tail(rest % 60)
    return " ".join([text] * (bool(set(signs) & set("dy")) or "mmm" in signs or not clock) + [hours] * clock)


@lru_cache(100_000)
def show(raw, code, start=1900, digits=15):
    """A stored number the way its cell shows it."""
    try:
        value = float(raw)
        parts, minus = sections(code), value < 0
        exact = Decimal(repr(value))
    except (ValueError, ArithmeticError):
        return raw
    if not exact.is_finite():
        return raw
    tests = [next((re.fullmatch(r"([<>=]{1,2})(-?[\d.]+)", t) for k, t in p if k == "in" and t[0] in "<>="), None) for p in parts]
    shown = lambda p: {t.strip() for k, t in p if k == "lit" or k == "sign" and len(t) == 1 and t not in "#0?.,%/@"} - {""}
    if any(tests):
        part = next((p for p, m in zip(parts, tests) if not m or COMPARE.get(m[1], COMPARE["="])(value, float(m[2]))), parts[-1])
        minus = minus and not {"-", "("} & shown(part)
    else:
        part = parts[1] if minus and len(parts) > 1 else parts[2] if value == 0 and len(parts) > 2 else parts[0]
        # Many formats only paint a loss red. If the part for them shows no sign or word of its own, the minus stays
        minus = minus and shown(part) <= shown(parts[0])
    spots, power = [i for i, (k, t) in enumerate(part) if k == "sign" and t in "#0?"], next((t for k, t in part if k == "sign" and t[0] in "Ee" and len(t) == 2), "")
    date = moment(abs(value), part, start)
    if date == "" or date and value < 0:  # Hours can be missing, but there is no day before the first one
        date = "-" + date if re.fullmatch(r"\d+(:\d\d)+(\.\d+)?", date) else plain(value, digits)
    literal = lambda k, t: t if k == "lit" else t[1:].split("-")[0] if k == "in" and t[0] == "$" else ""
    if date is not None or not part:
        return date if date is not None else "" if ";" in code else plain(value, digits)
    if not spots or ("sign", "/") in part:  # No places for digits, or a fraction: the number as it is
        return ("-" * minus + "".join(plain(abs(value), digits) if k == "sign" and t.lower() in ("general", "@", "/") else t if k == "sign"
                                      and t not in "#0?,. " else literal(k, t) for k, t in part)).strip()
    dot = next((i for i, x in enumerate(part) if x == ("sign", ".")), len(part))
    left, right = [i for i in spots if i < dot], [i for i in spots if i > dot]
    if power:
        return "-" * minus + f"{abs(value):.{sum(dot < i < part.index(('sign', power)) for i in spots)}E}"
    shrink = len(re.match(",*", "".join(t if k == "sign" else "x" for k, t in part[spots[-1] + 1:]))[0])
    big = Context(prec=400)
    exact = abs(exact).scaleb(2 * part.count(("sign", "%")) - 3 * shrink, big).quantize(Decimal(1).scaleb(-len(right)), ROUND_HALF_UP, big)
    full, _, small = format(exact, "f").partition(".")
    full = full.lstrip("0").rjust(sum(part[i][1] == "0" for i in left), "0")
    while small and small[-1] == "0" and part[right[len(small) - 1]][1] != "0":
        small = small[:-1]
    commas, done = bool(left) and ("sign", ",") in part[left[0]:left[-1]], ["-" * minus]
    for i, (k, t) in enumerate(part):
        if i in left:  # Places are filled from the right. The first one takes all digits that are left over
            rest = len(left) - left.index(i)
            done += [full[-d] + "," * (commas and d % 3 == 1 and d > 1) for d in range(len(full) if i == left[0] else min(rest, len(full)), rest - 1, -1)]
        elif i in right:
            done.append(small[right.index(i):][:1])
        else:
            done.append(literal(k, t) if k != "sign" else t if t not in "?.," or t == "." and small else "")
    return "".join(done).strip()


# ---------- workbooks ----------

REF = re.compile(r"(?<![A-Za-z0-9_.])(\$?)([A-Z]{1,3})(\$?)(\d{1,7})(?![\w(.])")
FORMULAS = "Formulas (the table shows their stored values)"
PRINT_CODE = re.compile(r'&(?:"[^"]*"|K(?:[0-9A-F]{6}|\d\d[+-]\d{3})|\d{1,3} ?|[PN][+-]\d+|.)', re.I)  # In headers of a sheet: font, colour, size, page, date and so on


@lru_cache(20_000)
def column(name):
    n = 0
    for c in name:
        n = n * 26 + ord(c) - 64
    return n


@lru_cache(20_000)
def letters(n):
    text = ""
    while n > 0:
        n, rest = divmod(n - 1, 26)
        text = chr(65 + rest) + text
    return text


def area(ref):
    """A1:F50, B:D, 3:10 or C7 as (first column, first row, last column, last row)."""
    a, _, b = ref.replace("$", "").partition(":")
    ends = [re.fullmatch(r"([A-Z]{0,3})(\d{0,7})", x) for x in (a, b or a)]
    if not a or not all(ends):
        raise ValueError(f"{ref} is no range of cells")
    return column(ends[0][1]) or 1, int(ends[0][2] or 1), column(ends[1][1]) or 16384, int(ends[1][2] or 1048576)


def moved(formula, down, right):
    """The formula as it reads after copying it to another cell."""
    return REF.sub(lambda m: f"{m[1]}{m[2] if m[1] else letters(column(m[2]) + right)}{m[3]}{m[4] if m[3] else int(m[4]) + down}", formula)


def spans(cells):
    """Cells (row, column) as short ranges: I4:I5, K7."""
    best = None
    for turn in (1, -1):
        done = []
        for r, c in sorted(cells, key=lambda x: x[::turn]):
            if done and done[-1][1] == ((r, c - 1) if turn > 0 else (r - 1, c)):
                done[-1][1] = (r, c)
            else:
                done.append([(r, c), (r, c)])
        best = done if best is None or len(done) < len(best) else best
    return ", ".join(":".join(letters(c) + str(r) for r, c in dict.fromkeys(ends)) for ends in best[:12]) + (f" and {len(best) - 12} more" if len(best) > 12 else "")


class Sheet:
    """One sheet on its way to a table. Rows are kept until the limit is reached, after that they are only counted."""

    def __init__(self, out, name, hidden, want, left):
        self.out, self.name, self.hidden, self.left, self.look, self.part = out, name, hidden, left, want.look, bool(want.range)
        self.c0, self.r0, self.c1, self.r1 = area(want.range) if want.range else (1, 1, 16384, 1048576)
        self.top, self.rows, self.next, self.last, self.used, self.dark, self.unseen, self.links, self.merges = [], [], None, 0, set(), set(), [], {}, []
        # Formulas by their shape, totals with the rows they add up, and other cells for the report by label
        self.formulas, self.sums, self.found, self.letters = {}, [], {}, 0

    def holds(self, r, c):
        return self.c0 <= c <= self.c1 and self.r0 <= r <= self.r1

    def needs(self, r):
        """Whether the texts of this row are needed: to show them, or to find the names of the columns."""
        return len(self.top) < 30 or self.next is None and self.r0 <= r <= self.r1

    def find(self, label, r, c, text=""):
        self.found.setdefault(label, []).append((r, c, text))

    def formula(self, r, c, text):
        self.formulas.setdefault(moved(text, 2_000_000 - r, 18_000 - c), [text, []])[1].append((r, c))
        m = re.search(r"\b(?:SUM|AVERAGE|COUNTA?|MIN|MAX)\(([A-Z]{1,3})(\d+):\1(\d+)\)", text)
        if m and len(self.sums) < 5000:
            self.sums.append((r, c, int(m[2]), int(m[3])))

    def add(self, r, cells, hidden):
        """One row as {column: (text, True if it is text and no number)}."""
        self.top += [(r, cells)] if len(self.top) < 30 else []
        cells = {c: cell for c, cell in cells.items() if self.holds(r, c)}
        if cells:
            self.last = max(self.last, r)
            self.used.update(cells)
            self.unseen += [r] if hidden else []
            letters_here = sum(len(t) + t.count("|") for t, _ in cells.values())
            if self.next is None and self.left is not None and (self.rows or self.left <= 0) and self.room(letters_here) < 0:
                self.next = r
            if self.next is None:
                self.rows.append((r, hidden, cells))
                self.letters += letters_here

    def room(self, more=0):
        """Characters that are left after the table so far and this many letters more. Every row has a border for each column in use."""
        return self.left - self.letters - more - (len(self.rows) + 4) * (3 * len(self.used) + 14)

    def names(self):
        """The row that names the columns: the first one that is filled nearly across, if it holds mostly text. Returns (row, {column: name})."""
        most = max(len(cells) for _, cells in self.top)
        for r, cells in self.top:
            if len(cells) >= max(2, 0.6 * most):
                texts = sum(is_text or bool(re.fullmatch(r"(19|20)\d\d(-\d\d)*", t)) for t, is_text in cells.values())
                return (r, {c: one_line(t) for c, (t, _) in cells.items()}) if texts >= 0.6 * len(cells) else (0, {})
        return 0, {}

    def finish(self):
        """The table, a line for the map, and what the report has to say about this sheet."""
        out, title = self.out, f'Sheet "{self.name}"' + f", {self.hidden}" * bool(self.hidden)
        if self.hidden:
            out.mark("Hidden sheets", self.name)
        if not self.used:
            out.map.append(f"{title}: no content")
            return out.miss("Ranges without content" if self.part else "Empty sheets", self.name)
        head, names = self.names()
        cols = sorted(self.used)
        ref = f"{letters(cols[0] if self.part else 1)}{self.r0 if self.part else 1}:{letters(cols[-1])}{self.last}"
        out.map.append(f"{title}, {ref}" + (f", names in row {head}: " + ", ".join(f"{t[:30]} [{letters(c)}]" for c, t in sorted(names.items())) if names else ""))
        tell = lambda note, label, cells, texts=(): note(label,
                f"{self.name}: " + (", ".join(texts[:12]) + f" and {len(texts) - 12} more" * (len(texts) > 12) if texts else spans(cells)) if cells else "", len(cells))
        tell(out.mark, "Hidden rows with content", self.unseen, ["row " + str(r) for r in self.unseen])
        dark = [c for c in cols if c in self.dark]
        tell(out.mark, "Hidden columns with content", dark, [letters(c) + (f" ({names[c]})" if c in names else "") for c in dark])
        merges = [m for m in self.merges if m[0] <= self.c1 and m[2] >= self.c0 and m[1] <= self.r1 and m[3] >= self.r0]
        tell(out.mark, MERGED, merges, [f"{letters(a)}{b}:{letters(c)}{d}" for a, b, c, d in merges])
        for text, cells in self.formulas.values():
            out.miss(FORMULAS, f"{self.name}: {spans(cells)} ={text}", len(cells))
        rows = set(self.unseen)
        totals = [(r, c) for r, c, a, b in self.sums if any(a <= n <= b for n in rows)] if rows else []
        tell(out.miss, "Totals that include hidden rows, so they differ from the sum of the visible ones", totals)
        for label, cells in self.found.items():
            tell(out.miss, label, [x[:2] for x in cells], [letters(c) + str(r) + " " + t for r, c, t in cells] if cells[0][2] else ())
        if self.look or self.next is not None and not self.rows:
            return out.stop(f'--sheet "{self.name}"')
        out.add(f"## {esc(title)}, {ref}")
        kept = {r: cells for r, _, cells in self.rows}
        for c0, r0, c1, r1 in self.merges:
            if r0 > head and c0 in kept.get(r0, ()):
                for r, c in ((r, c) for r in range(r0, min(r1, self.last) + 1) if r in kept for c in cols if c0 <= c <= c1 and (r, c) != (r0, c0)):
                    if kept[r].get(c, ("",))[0]:
                        out.miss(UNDER, f"{self.name}: {letters(c)}{r} {kept[r][c][0]}")
                    kept[r][c] = (spread(kept[r0][c0][0], r > r0), True)
        text = lambda r, c, cells: link(esc(one_line(cells.get(c, ("",))[0])), self.links.get((r, c)))
        body = [(r, hidden, cells) for r, hidden, cells in self.rows if r > head]
        cols = [c for c in cols if c in names or any(cells.get(c, ("",))[0] for _, _, cells in body)]
        for r, _, cells in self.rows:
            if r < head or not names and len(cols) < 2:  # A title above the table, or a sheet with a single column
                out.add(Item(f"Row {r}: " + "; ".join(f"{letters(c)} " * (len(cells) > 1) + text(r, c, cells) for c in sorted(cells))))
        if names or len(cols) > 1:
            top = ["row", *(f"{esc(names.get(c, ''))} [{letters(c)}{', hidden' * (c in self.dark)}]".strip() for c in cols)]
            out.add(table([top, *([f"{r}{' (hidden)' * hidden}", *(text(r, c, cells) for c in cols)] for r, hidden, cells in body)]))
        if self.next is not None:
            out.stop(f'--sheet "{self.name}" --range {letters(cols[0])}{self.next}:{letters(cols[-1])}{self.last}')
        return None


def sheets(out, want, every, read):
    """Read the sheets that are wanted. `every` lists (name, "" or the word for a hidden one, where it lies)."""
    out.used.update(("sheet", "range"))
    names, left = [name for name, _, _ in every], want.limit
    out.facts.append(f"{len(names)} sheet(s)")
    if want.sheet:
        every = [s for s in every if s[0] == want.sheet] or [s for s in every if s[0].lower().strip() == want.sheet.lower().strip()]
        if not every:
            raise Refused(f"it has no sheet {want.sheet}. Its sheets: {', '.join(names)}")
    elif want.range:
        every = [next((s for s in every if not s[1]), every[0])]
    for name, hidden, place in every:
        sheet = Sheet(out, name, hidden, want, left)
        if read(sheet, place) is not False:
            sheet.finish()
        left = None if sheet.left is None else 0 if sheet.next is not None else max(sheet.room(), 0)


def rich(e):
    """The text of a cell without the reading aid that Japanese files keep beside it."""
    crossed = lambda k: any(x.tag.endswith("}strike") and x.get("val") not in ("0", "false") for x in k.iter())
    text = lambda k: "".join(t.text or "" for t in k if t.tag.endswith("}t"))
    return "".join(k.text or "" if k.tag.endswith("}t") else struck(text(k)) if crossed(k) else text(k) for k in e if k.tag.endswith(("}t", "}r")))


def excel(pkg, out, book, want):
    rel = pkg.rels(pkg.main)
    style, start = [*map(pkg.tree, of_kind(rel, "styles")), ET.Element("none")][0], 1904 if val(book, "workbookPr", "date1904") in YES else 1900
    own = {whole(f.get("numFmtId")): f.get("formatCode") for f in style.iter("numFmt")}
    codes = [own.get(i) or FORMATS.get(i, "General") for x in style.findall("cellXfs/xf") for i in [whole(x.get("numFmtId"))]]
    fonts = [on(f, "strike") for f in style.findall("fonts/font")] or [False]
    crossed = {i for i, x in enumerate(style.findall("cellXfs/xf")) if fonts[min(whole(x.get("fontId")), len(fonts) - 1)]}  # Styles that cross out a whole cell
    strings = [rich(si) for p in of_kind(rel, "sharedStrings") if p in pkg for _, si in pkg.stream(p, "sst", "si")]
    people, edges = {p.get("id"): p.get("displayName") for part in of_kind(rel, "person") for p in pkg.tree(part)}, set()

    def text_in(x, raw, formula):
        """(text, True if it is text) of a cell that has a stored value."""
        kind, style = x.get("t", "n"), whole(x.get("s"))
        if kind == "s":
            return strings[int(raw)] if raw.isdigit() and int(raw) < len(strings) else f"[text {raw} is missing]", True
        if kind == "n":
            code = codes[style] if style < len(codes) else "General"
            short = code == "General" and len(raw) < 11 and raw.replace(".", "", 1).isdigit() and (raw[-1] != "0" or raw.isdigit())  # Most cells need no work
            return raw if short or code == "General" and raw.isdigit() else show(raw, code, start, 10 if formula else 15) or f"(hidden by its format: {raw})", False
        return {"0": "FALSE", "1": "TRUE"}.get(raw, raw) if kind == "b" else raw, kind == "str"

    def read(sheet, place):
        kind, part, _ = place
        if kind != "worksheet" or part not in pkg:
            out.map.append(f'Sheet "{sheet.name}": {kind or "missing"}')
            out.miss("Sheets of another kind, not read", f"{sheet.name} ({'Excel 4 macros' if 'acro' in kind else kind or 'missing in the file'})")
            return False
        r, shared, began, rel = 0, {}, time.monotonic(), pkg.rels(part)
        for tag, e in pkg.stream(part, "sheetData", "row", "cols", "mergeCells", "hyperlinks", "conditionalFormatting", "headerFooter"):
            if tag == "row":
                r, c, cells = whole(e.get("r"), r + 1), 0, {}
                needed = sheet.needs(r)
                if time.monotonic() - began > PATIENCE:
                    out.miss("Rows that were not looked at, because it took too long", f"{sheet.name} from row {r}")
                    break
                for x in e:
                    c = column(x.get("r").rstrip("0123456789")) if x.get("r") else c + 1
                    inside, raw, formula, cell = sheet.holds(r, c), None, None, None
                    for y in x:
                        if y.tag.endswith("}f"):
                            formula = y
                            if y.text and y.get("si"):  # Filled down. The other cells only point here, also from another range
                                shared[y.get("si")] = y.text, r, c
                        elif y.tag.endswith("}v") and (inside or needed):
                            raw = y.text or ""
                        elif y.tag.endswith("}is") and (inside or needed):
                            cell = rich(y), True
                    if formula is not None and inside:
                        text, si = formula.text or "", formula.get("si")
                        if not text and si in shared:
                            text = moved(shared[si][0], r - shared[si][1], c - shared[si][2])
                        sheet.formula(r, c, text)
                        if not raw and x.get("t") != "str":
                            cell = f"(not calculated: ={text})", True
                            sheet.find("Formulas without a stored value (opening and saving the file in a spreadsheet program fills them)", r, c)
                    if x.get("t") == "e" and inside:
                        sheet.find("Error cells", r, c, raw or "")
                    if cell is None and raw is not None:
                        cell = text_in(x, raw, formula is not None) if needed and raw else ("", False)
                    if cell and (cell[0] or not needed):
                        cells[c] = cell if not crossed or whole(x.get("s")) not in crossed else (struck(cell[0]), cell[1])
                        if inside and cell[0] == f"(hidden by its format: {raw})":
                            sheet.find("Values that their format hides", r, c)
                if cells:
                    sheet.add(r, cells, e.get("hidden") in YES or e.get("ht") == "0")
            elif tag == "cols":
                sheet.dark.update(n for x in e if x.get("hidden") in YES or x.get("width") == "0"
                                  for n in range(whole(x.get("min")), min(whole(x.get("max")), 16384) + 1))
            elif tag == "mergeCells":
                sheet.merges = [area(x.get("ref")) for x in e]
            elif tag == "headerFooter":
                for x in e:
                    edge(out, PRINT_CODE.sub(lambda m: "&" if m[0] == "&&" else " ", x.text or ""), "&P" in (x.text or "").upper(), edges)
            elif tag == "hyperlinks":
                sheet.links.update({area(x.get("ref"))[1::-1]: rel[x.get("r:id")][1] for x in short(e) if rel.get(x.get("r:id"), NO_REL)[2]})
            else:
                out.miss("Conditional formats, whose colours may carry a meaning", f"{sheet.name} {e.get('sqref', '')}")
        threads = [x for p in of_kind(rel, "threadedComment") for x in pkg.tree(p)]
        notes = [(x.get("ref"), people.get(x.get("personId"), "unknown") + ", reply" * bool(x.get("parentId")), text_of(x, "text")) for x in threads]
        for root in map(pkg.tree, of_kind(rel, "comments")):  # Beside a thread, Excel keeps a note that only says that there is a thread
            who = dict(enumerate(a.text or "unknown" for a in root.iter("author")))
            notes += [(x.get("ref"), who.get(whole(x.get("authorId")), "unknown"), text_of(x.find("text"))) for x in root.iter("comment")
                      if x.get("ref") not in {n[0] for n in notes[:len(threads)]}]
        for ref, who, text in notes:
            c, r, _, _ = area(ref)
            if sheet.holds(r, c):
                out.miss("Notes on cells", f"{sheet.name} {ref} ({who}): {one_line(text)}")
        for p in of_kind(rel, "drawing"):
            own = pkg.rels(p)
            for x in within(pkg.tree(p), "pic", "chart", "sp", "relIds"):
                if x.tag == "pic":
                    out.picture(next(x.iter("cNvPr"), {}).get("descr"), own.get(next(x.iter("blip"), {}).get("r:embed"), NO_REL)[1], f" in sheet {sheet.name}")
                elif x.tag == "chart":
                    out.miss("Charts (their numbers stand in the cells)",
                             f"{sheet.name}: " + (caption(pkg.tree(own.get(x.get("r:id"), NO_REL)[1]).find("chart")) or "without title"))
                else:
                    text = one_line(text_of(pkg.tree(own.get(x.get("r:dm"), NO_REL)[1]) if x.tag == "relIds" else x))
                    out.miss(BOXES, f'{sheet.name}: "{text}"', int(bool(text)))
        return True
    words = {"visible": "", "veryHidden": "very hidden"}
    sheets(out, want, [(s.get("name") or "", words.get(s.get("state", "visible"), s.get("state")), rel.get(s.get("r:id"), NO_REL)) for s in book.iter("sheet")], read)


# ---------- slides ----------

def wanted(text, last):
    """A list such as 2-4,7 or 5- as a set of numbers. Without one, everything is wanted."""
    found = set() if text else set(range(1, last + 1))
    for part in text.replace(" ", "").split(",") if text else ():
        m = re.fullmatch(r"(\d{1,6})(-?)(\d{0,6})", part)
        if not m:
            raise Refused(f"{part} is no page or slide. Use a list such as 2-4,7")
        found.update(range(int(m[1]), min(int(m[3] or last) if m[2] else int(m[1]), last) + 1))
    if not found and last:
        raise Refused(f"it has only {last} of them, so {text} is not there")
    return found


def in_order(shapes):
    """Things on a slide in the order of reading: from top to bottom, and from left to right where they stand side by side."""
    rows = []
    for top, left, high, thing in sorted(shapes, key=lambda s: s[:2]):
        if not rows or top + high / 2 >= rows[-1][0]:
            rows.append((top + high, []))
        rows[-1][1].append((left, len(rows[-1][1]), thing))
    return [thing for _, row in rows for _, _, thing in sorted(row, key=lambda x: x[:2])]


def slide(web, n, hidden, shapes, more):
    """One slide. `shapes` are (top, left, height, node), the title has title=True in its settings. `more` are speaker notes and comments."""
    first = next((s for s in shapes if s[3].at.get("title")), None)
    title = one_line(web.words([first[3]])) if first else ""
    head = f"Slide {n}{' (hidden)' * hidden}{': ' * bool(title)}{title}"
    web.out.stop(f"--slides {n}-")
    web.out.add("## " + esc(head))
    web.out.map.append(head)
    web.out.mark("Hidden slides", head, int(hidden))
    web.place = f"slide {n}"
    web.give([*in_order([s for s in shapes if s is not first]), *more])


class Slides(Web):
    """A PowerPoint file."""

    def __init__(self, pkg, out, root, want):
        super().__init__(out)
        self.pkg, rel = pkg, pkg.rels(pkg.main)
        people, design_of = {a.get("id"): a.get("name") for p in of_kind(rel, "commentAuthors", "authors") for a in pkg.tree(p)}, lru_cache(None)(pkg.tree)
        parts, design = [rel.get(s.get("r:id"), NO_REL)[1] for s in root.iter("sldId")], {}
        out.used.add("slides")
        out.facts.append(f"{len(parts)} slide(s)")
        for n in sorted(wanted(want.slides, len(parts))):
            page, self.rel, more, self.serial = pkg.tree(parts[n - 1]), pkg.rels(parts[n - 1]), [], str(n)
            self.layers = [design_of(p) for layout in of_kind(self.rel, "slideLayout") for p in (layout, *of_kind(pkg.rels(layout), "slideMaster"))]
            for sp in (sp for layer in self.layers for sp in layer.iter("sp") if next(sp.iter("ph"), None) is None and text_of(sp).strip()):
                design.setdefault(one_line(text_of(sp)), set()).add(n)
            slides, spots = self.rel, of_kind(self.rel, "notesSlide")
            for p in spots:
                self.rel = pkg.rels(p)
                more += [Node("blockquote", {"lead": "Speaker notes: "}, self.text(sp.find("txBody"), False)) for sp in pkg.tree(p).iter("sp")
                         if val(sp, "nvSpPr/nvPr/ph", "type") in (None, "body")]
            self.rel = slides
            for c in (c for p in of_kind(self.rel, "comments") for c in pkg.tree(p).iter() if c.tag in ("cm", "reply")):
                words = one_line(c.findtext("text") or text_of(c.find("txBody")))
                more.append(Node("raw", kids=[Raw(f"{{>>{people.get(c.get('authorId'), 'unknown')}, "
                                                  f"{(c.get('dt') or c.get('created') or '')[:10]}{', reply' * (c.tag == 'reply')}: {esc(words)}<<}}")]))
                out.mark(COMMENTS)
            slide(self, n, page.get("show") in ("0", "false"), list(self.shapes(page.find("cSld/spTree"))), more)
        unplaced(pkg, out)
        for text, slides in design.items():
            out.miss("Texts of the slide design", f'"{text}" on {len(slides)} slide(s)')

    def spot(self, e, ph):
        """(x, y, height) of a shape. A placeholder without a place of its own has the one of the layout or the master."""
        like = lambda p: p is not None and (p.get("idx") == ph.get("idx") and "idx" in ph.attrib or p.get("type", "body") == ph.get("type", "body"))
        others = [sp for layer in self.layers for sp in layer.iter("sp") if like(next(sp.iter("ph"), None))] if ph is not None else []
        place = next((x for s in [e, *others] for x in (s.find("spPr/xfrm"), s.find("xfrm")) if x is not None), None)
        return tuple(whole(val(place, *k)) for k in (("off", "x"), ("off", "y"), ("ext", "cy")))

    def shapes(self, tree, dx=0.0, dy=0.0, fx=1.0, fy=1.0):
        """(top, left, height, node) of every shape. What stands in a group is measured in the scale of the group."""
        for e in tree if tree is not None else ():
            if e.tag == "AlternateContent":
                yield from self.shapes(choice(e), dx, dy, fx, fy)
            elif e.tag == "grpSp":
                num = lambda name, key: whole(val(e.find("grpSpPr/xfrm"), name, key))
                sx, sy = (f * (num("ext", k) or 1) / (num("chExt", k) or num("ext", k) or 1) for f, k in ((fx, "cx"), (fy, "cy")))
                yield from self.shapes(e, dx + fx * num("off", "x") - sx * num("chOff", "x"), dy + fy * num("off", "y") - sy * num("chOff", "y"), sx, sy)
            elif e.tag in ("sp", "pic", "graphicFrame", "cxnSp"):
                ph = next(e.iter("ph"), None)
                kind = ph.get("type", "obj") if ph is not None else ""
                typed = " ".join(r.findtext("t") or "" for r in e.iter("r"))  # The day and the number of a slide are fields, unless somebody typed them
                kids = self.content(e, kind) if kind not in ("sldNum", "dt") or says(typed) - {self.serial} else []
                x, y, high = self.spot(e, ph)
                about = next(e.iter("cNvPr"), ET.Element("none"))
                if kids:
                    yield dy + fy * y, dx + fx * x, fy * high, Node("div",
                            {"title": kind in ("title", "ctrTitle"), **({"hidden": ""} if about.get("hidden") in YES else {})}, kids)

    def content(self, e, kind):
        target = lambda x, key: self.rel.get(x.get(key), NO_REL)[1]
        if e.tag == "pic":
            return [Node("p", kids=[Node("img", {"alt": next(e.iter("cNvPr")).get("descr") or "",
                                                 "src": next((target(b, "r:embed") or target(b, "r:link") for b in e.iter("blip")), "")})])]
        kids = []
        for x in within(e, "tbl", "chart", "relIds", "txBody"):
            if x.tag == "tbl":
                cell = lambda c: Node("td", {"colspan": c.get("gridSpan"), "rowspan": c.get("rowSpan")}, self.text(c.find("txBody"), False))
                for c in x.iter("tc"):
                    if {c.get("hMerge"), c.get("vMerge")} & set(YES) and one_line(text_of(c)):
                        self.out.miss(UNDER, f'"{one_line(text_of(c))}"')
                kids.append(Node("table", kids=[Node("tr", kids=[cell(c) for c in tr.findall("tc") if not {c.get("hMerge"), c.get("vMerge")} & set(YES)])
                                                for tr in x.findall("tr")]))
            elif x.tag == "txBody":
                kids += self.text(x, kind in ("body", "obj"))
            else:
                kids += [chart(self.pkg, target(x, "r:id"), self.out)] if x.tag == "chart" else smart(self.pkg, target(x, "r:dm"), self.out)
        return kids

    def text(self, body, listed):
        """Paragraphs of a shape. In the main text of a slide each one is a point of a list, unless the file says otherwise."""
        done, count = [], {}
        for p in body.findall("p") if body is not None else ():
            pPr, kids = p.find("pPr"), []
            for r in p:
                rPr, flag = r.find("rPr"), lambda key: r.find("rPr") is not None and r.find("rPr").get(key) or ""
                if r.tag == "br" or r.tag in ("r", "fld") and not r.get("type", "").startswith("slidenum"):
                    piece = Node("br") if r.tag == "br" else (r.findtext("t") or "").replace("\x0b", " ")
                    for tag in ("b" * (flag("b") in YES) + "i" * (flag("i") in YES), "s" * (flag("strike") not in ("", "noStrike")),
                                "sup" * (whole(flag("baseline")) > 0)):
                        piece = Node(tag, kids=[piece]) if tag else piece
                    _, target, outside = self.rel.get(val(rPr, "hlinkClick", "r:id"), NO_REL)
                    kids.append(Node("a", {"href": target}, [piece]) if outside else piece)
                for e in within(r, "oMath") if r.tag in ("m", "AlternateContent") else ():
                    kids.append(one_line(equation(e)))
                    self.out.mark(EQUATIONS)
            if not self.words(kids).strip():
                continue
            depth, auto = whole(pPr.get("lvl")) if pPr is not None else 0, pPr.find("buAutoNum") if pPr is not None else None
            count = {d: n for d, n in count.items() if d < depth or d == depth and auto is not None}
            if auto is not None:
                count[depth], kind = count.get(depth, whole(auto.get("startAt"), 1) - 1) + 1, auto.get("type", "")
                label = "(" * ("Both" in kind) + counter(count[depth], kind) + (")" if "Paren" in kind else "." * ("Plain" not in kind))
            else:
                label = "-" * (pPr.find("buChar") is not None or listed and pPr.find("buNone") is None if pPr is not None else listed)
            done.append(Node("item", {"label": label, "depth": depth}, kids) if label else Node("p", kids=kids))
        return done


# ---------- OpenDocument ----------

class Open(Web):
    """An OpenDocument text or presentation."""
    SHAPES = ("frame", "custom-shape", "g", "rect", "ellipse", "circle", "line", "connector", "polygon", "path", "caption")

    def __init__(self, pkg, out, root, want):
        super().__init__(out)
        both = pkg.tree("styles.xml"), root
        self.pkg, self.both = pkg, both
        self.look = {e.get("name"): e for tree in both for e in tree.iter("style")}
        self.rules = {e.get("name"): {whole(x.get("level")): x for x in e} for tree in both for e in tree.iter("list-style")}
        self.rules[""] = {whole(x.get("level")): x for x in both[0].iter("outline-level-style")}
        self.changes, self.notes, self.runs = {r.get("id"): r for r in root.iter("changed-region")}, 0, {}
        pages = list(root.iter("page"))
        if root.find("body/spreadsheet") is not None:
            return self.book(root.find("body/spreadsheet"), want)
        if not pages:
            return self.give(self.nodes(root.find("body/text")) if root.find("body/text") is not None else ())
        out.used.add("slides")
        out.facts.append(f"{len(pages)} slide(s)")
        for n in sorted(wanted(want.slides, len(pages))):
            shapes, more = [], []
            for e in pages[n - 1]:
                shapes += self.placed(e) if e.tag in self.SHAPES else []
                more += [Node("blockquote", {"lead": "Speaker notes: "}, self.nodes(x))
                         for x in e.iter("text-box")] if e.tag == "notes" else self.piece(e) if e.tag == "annotation" else []
            slide(self, n, self.style(pages[n - 1], "drawing-page-properties", "visibility") == "hidden", shapes, more)

    def edges(self):
        """Headers and footers. The number of a page is no text. In sheets, also names, days and times are only filled in when they are printed."""
        (styles, root), self.margin = self.both, True
        blank, seen = ("page-number", "page-count") + ("sheet-name", "file-name", "title", "date", "time") * (root.find("body/spreadsheet") is not None), set()
        for e in [*styles.iter(), *root.findall("body/presentation/*")]:
            if re.match("(header|footer|date-time-decl)(-|$)", e.tag) and not e.tag.endswith(("style", "properties", "rows")) and e.get("display") != "false":
                fields = [f for f in e.iter() if f.tag in blank]
                for f in fields:
                    f.text = ""
                edge(self.out, " ".join([e.text or "", *(self.words([n]) for n in [*self.nodes(e), *self.after])]), bool(fields), seen)
                self.after = []

    def style(self, e, group, key):
        """A setting from the style of an element, or from the one it is based on."""
        name = e.get("style-name")
        for _ in range(10):
            found = self.look[name].find(group) if name in self.look else None
            if found is not None and key in found.attrib or name not in self.look:
                return found.get(key) if found is not None else None
            name = self.look[name].get("parent-style-name")

    def crossed(self, e):
        """Whether a line runs through the text. In sheets, only its type is noted."""
        return any(self.style(e, "text-properties", "text-line-through-" + key) not in (None, "none") for key in ("style", "type"))

    def placed(self, e):
        if e.tag == "g":
            return [s for x in e if x.tag in self.SHAPES for s in self.placed(x)]
        x, y, high = (float((re.match(r"-?[\d.]+", e.get(k) or "") or ["0"])[0]) for k in ("x", "y", "height"))
        kids = self.shape(e, "")
        return [(y, x, high, Node("div", {"title": e.get("class") == "title"}, kids))] if kids else []

    def shape(self, e, lead):
        """What stands in a frame or a drawn shape. If a frame holds several forms of one content, the first one counts."""
        inner = next((x for x in e if x.tag in ("text-box", "table", "object", "object-ole", "image", "plugin")), None) if e.tag == "frame" else e
        about = {x.tag: x.text or "" for x in e if x.tag in ("title", "desc")}
        if inner is None or inner.tag in ("object-ole", "plugin"):
            self.out.miss("Embedded objects and sound", (e.get("name") or "without a name") + self.where())
            return []
        if inner.tag == "image":
            return [Node("p", kids=[Node("img", {"alt": about.get("desc") or about.get("title") or "", "src": inner.get("href") or ""})])]
        if inner.tag == "object":
            root = self.pkg.tree(posixpath.normpath((inner.get("href") or "") + "/content.xml"))
            sign = next((x.text or "" for x in root.iter("annotation") if "StarMath" in x.get("encoding", "")), None)
            if sign is None:
                self.out.miss("Embedded objects and sound",
                              f"{e.get('name') or 'an object'} ({'chart' if next(root.iter('chart'), None) is not None else 'unknown kind'}){self.where()}")
                return []
            self.out.mark(EQUATIONS)
            return [Node("p", kids=[one_line(sign)])]
        nodes = [Node("div", kids=self.shape(x, lead)) for x in inner
                 if x.tag in self.SHAPES] if e.tag == "g" else [Node("table", kids=self.rows(inner))] if inner.tag == "table" else list(self.nodes(inner))
        if lead and self.words(nodes).strip() and inner.tag != "table":
            self.out.mark(BOXES + ", after the paragraph they hang on", count=int(not self.margin))
            return [Node("blockquote", {"lead": lead}, nodes)]
        return nodes

    def nodes(self, parent):
        for e in parent:
            if e.tag in ("p", "h"):
                begin = e.get("start-value") or "1" * (e.get("restart-numbering") == "true")
                yield self.paragraph(e, self.number("", whole(e.get("outline-level"), 1) - 1, begin) if e.tag == "h" else "", 0)
            elif e.tag == "list":
                style = e.get("style-name")  # A list counts for itself, unless it goes on with the last one of its style, or with one that it names
                run = self.runs.get(e.get("continue-list") or "") or e.get("continue-numbering") == "true" and self.runs.get(style) or id(e)
                self.runs.update({e.get("id"): run, style: run})
                yield from self.points(e, style, 0, run)
            elif e.tag == "table":
                yield Node("table", kids=self.rows(e))
            elif e.tag in self.SHAPES:
                yield from self.shape(e, "[text box] ")
            elif e.tag not in ("tracked-changes", "sequence-decls", "forms", "variable-decls", "user-field-decls", "table-of-content-source",
                               "enhanced-geometry", "title", "desc"):
                yield Node("div", {"hidden": ""} if e.get("display") == "none" else {}, self.nodes(e))

    def paragraph(self, e, label, depth):
        kids = self.kids(e)
        if self.style(e, "text-properties", "display") == "none":
            return Node("p", {"hidden": ""}, kids)
        if e.tag == "h" or self.look.get(e.get("style-name"), e).get("parent-style-name") == "Title" or e.get("style-name") == "Title":
            return Node(f"h{min(max(whole(e.get('outline-level'), 1), 1), 6)}", kids=[Raw(label + " " * bool(label)), *kids])
        return Node("item", {"label": label, "depth": depth}, kids) if label else Node("p", kids=kids)

    def points(self, e, style, depth, run):
        """A list. The number belongs to the first paragraph of a point, and a point without a paragraph has none."""
        for point in e:
            fresh = point.tag == "list-item"
            for k in point:
                if k.tag == "list":
                    yield from self.points(k, k.get("style-name") or style, depth + 1, run)
                elif k.tag in ("p", "h"):
                    yield self.paragraph(k, self.number(point.get("style-override") or style, depth, point.get("start-value"), run) if fresh else "", depth)
                    fresh = False
                elif k.tag != "number":
                    yield from self.nodes([k])

    def number(self, style, depth, begin=None, run=""):
        if begin:
            self.count.setdefault(run, {})[depth] = whole(begin) - 1
        rule = lambda i: self.rules.get(style, {}).get(i + 1, ET.Element("none"))
        kinds = {"a": "alphaLc", "A": "alphaUc", "i": "romanLc", "I": "romanUc", "0": "decimalZero"}
        own, kind = rule(depth), lambda i: kinds.get((rule(i).get("num-format") or "")[:1], "decimal")
        if not own.get("num-format"):
            return "-" * bool(style)
        pattern = ".".join(f"%{i + 1}" for i in range(depth + 1 - whole(own.get("display-levels"), 1), depth + 1) if rule(i).get("num-format"))
        return self.label(run, depth, kind, (own.get("num-prefix") or "") + pattern + (own.get("num-suffix") or ""), lambda i: whole(rule(i).get("start-value"), 1))

    def rows(self, e):
        done = []
        for r in within(e, "table-row"):
            done.append(Node("tr", kids=[Node("td", {"colspan": c.get("number-columns-spanned"), "rowspan": c.get("number-rows-spanned")}, self.nodes(c))
                                         for c in r if c.tag == "table-cell" for _ in range(min(whole(c.get("number-columns-repeated"), 1), 60))]))
            for text in filter(None, (self.flat(self.nodes(c)) for c in r if c.tag == "covered-table-cell")):
                self.out.miss(UNDER, f'"{text}"')
        return done

    def kids(self, e):
        """What stands inside a paragraph."""
        done = [e.text or ""]
        for k in e:
            done += [*self.piece(k), k.tail or ""]
        return done

    def piece(self, k):
        if k.tag in ("s", "tab", "line-break"):
            return [Node("br") if k.tag == "line-break" else " "]
        if k.tag == "a":
            return [Node("a", {"href": k.get("href") or ""}, self.kids(k))]
        if k.tag == "ruby-text":
            return [Node("rt", kids=self.kids(k))]
        if k.tag == "note":
            self.notes += 1
            self.after.append(Node("raw", kids=[Raw(f"[^{self.notes}]: {self.flat(self.nodes(k.find('note-body')))}")]))
            return [Raw(f"[^{self.notes}]")]
        if k.tag == "annotation":
            fact = {x.tag: x.text or "" for x in k}
            more = ", reply" * bool(k.get("parent-name")) + ", resolved" * (k.get("resolved") == "true")
            self.out.mark(COMMENTS)
            words = self.flat(self.nodes(x for x in k if x.tag in ("p", "list")))
            return [Raw(f"{{>>{fact.get('creator') or 'unknown'}, {fact.get('date', '')[:10]}{more}: {words}<<}}")]
        if k.tag in ("change", "change-start", "change-end"):
            return self.change(k)
        if k.tag == "content-control" and k.get("checkbox") == "true":
            return ["[x]" if k.get("checked") == "true" else "[ ]"]
        if k.tag in self.SHAPES:
            nodes = self.shape(k, "[text box] ")
            inline = len(nodes) == 1 and nodes[0].tag == "p"
            self.after += [] if inline else nodes
            return nodes[0].kids if inline else []
        if k.tag != "span":
            return self.kids(k)
        get = lambda key: self.style(k, "text-properties", key) or ""
        if get("display") == "none":
            return [Node("span", {"hidden": ""}, self.kids(k))]
        kids = self.kids(k)
        for tag in ("b" * (get("font-weight") == "bold") + "i" * (get("font-style") == "italic"), "s" * self.crossed(k),
                    "sup" * get("text-position").startswith("super")):
            kids = [Node(tag, kids=kids)] if tag else kids
        return kids

    def change(self, k):
        """The ends of a passage that was added, or the place of one that was deleted."""
        region = self.changes.get(k.get("change-id"))
        kind = region[0].tag if region is not None and len(region) else ""
        if k.tag == "change-end" or kind not in ("insertion", "deletion", "format-change"):
            return [Raw("++}")] if kind == "insertion" else []
        info = {x.tag: x.text or "" for x in region.iter()}
        who, text = f"({info.get('creator') or 'unknown'}, {info.get('date', '')[:10]}{self.where()})", one_line(
            self.words(self.nodes(x for x in region[0] if x.tag != "change-info")))
        if kind == "format-change":
            self.out.miss(LOOKS, who)
        elif info.get("move-id") and kind == "deletion":
            self.out.mark(CHANGES, f'moved "{text}" {who}')
            return [Raw("{--moved text stood here--}")]
        elif kind == "deletion":
            self.out.mark(CHANGES, f'deleted "{text}" {who}')
            return [Raw("{--" + esc(text) + "--}")]
        elif not info.get("move-id"):
            self.out.mark(CHANGES, "added text " + who)
        return [Raw("{++")] if kind == "insertion" else []

    def book(self, body, want):
        """The sheets of an OpenDocument table. The text of a cell is stored the way it is shown."""
        out, self.room = self.out, 2_000_000

        def read(sheet, e):
            c, r = 1, 1
            for x in within(e, "table-column"):
                many = whole(x.get("number-columns-repeated"), 1)
                sheet.dark.update(range(c, min(c + many, 16385)) if x.get("visibility") in ("collapse", "filter") else ())
                c += many
            for row in within(e, "table-row"):
                cells, c, many = {}, 1, whole(row.get("number-rows-repeated"), 1)
                for x in row:
                    wide, stamp = min(whole(x.get("number-columns-repeated"), 1), 16384), re.sub(r"T00:00:00$|:00$", "", x.get("date-value") or "").replace("T", " ")
                    text, value = stamp or one_line(" ".join(self.words(self.kids(p)) for p in x if p.tag == "p")), x.get("value") or ""
                    if value[:1] == "-" and text and not re.search("[-(<\u2013\u2212\u25b2-\u25bf]", text):  # The cell shows a loss only by its colour
                        text = "-" + text
                    unseen = bool(value) and not text
                    text = f"(hidden by its format: {value})" if unseen else struck(text) if self.crossed(x) else text
                    formula = re.sub(r"^\w+:=|\[\.?|\]|(?<=:)\.", "", x.get("formula") or "").replace(";", ",")
                    for n in range(c, c + wide) if text or formula else ():
                        cells[n] = (text, x.get("value-type") == "string")
                        if formula not in ("", "TRUE()", "FALSE()") and sheet.holds(r, n):
                            sheet.formula(r, n, formula)
                        if formula and re.match(r"#|Err:", text) and sheet.holds(r, n):
                            sheet.find("Error cells", r, n, text)
                        if unseen and sheet.holds(r, n):
                            sheet.find("Values that their format hides", r, n)
                        sheet.links.update({(r, n): a.get("href") for a in x.iter("a")})
                        right, down = whole(x.get("number-columns-spanned"), 1) - 1, whole(x.get("number-rows-spanned"), 1) - 1
                        sheet.merges += [(n, r, n + right, r + down)] if right or down else []
                    for note in x.findall("annotation") if sheet.holds(r, c) else ():
                        out.miss("Notes on cells", f"{sheet.name} {letters(c)}{r} ({note.findtext('creator') or 'unknown'}): "
                                                   f"{one_line(' '.join(self.words(self.kids(p)) for p in note.findall('p')))}")
                    c += wide
                fits = min(many, max(self.room // max(len(cells), 1), 1)) if cells else 0  # A few bytes can ask for a million rows
                self.room -= fits * len(cells)
                for n in range(r, r + fits):
                    sheet.add(n, dict(cells), row.get("visibility") in ("collapse", "filter"))
                out.miss("Rows that only repeat the one above, left out because there are too many", f"{sheet.name}: rows {r + fits} to {r + many - 1}", many - fits if cells else 0)
                r += many
            self.place, drawn = f"sheet {sheet.name}", [x for name in self.SHAPES for x in e.iter(name)]
            grouped = {y for x in drawn for y in x.iter() if y is not x}
            for nodes in (self.shape(x, "") for x in drawn if x not in grouped):
                text = one_line(self.words(nodes)) if self.flat(nodes) else ""  # Printing them also counts the pictures
                out.miss(BOXES, f'{sheet.name}: "{text}"', int(bool(text)))
        sheets(out, want, [(e.get("name") or "", "hidden" * (self.style(e, "table-properties", "display") == "false"), e) for e in body if e.tag == "table"], read)


def opendocument(pkg, out, want):
    if b"encryption-data" in (pkg.read("META-INF/manifest.xml") if "META-INF/manifest.xml" in pkg else b""):
        raise Refused("it is protected with a password")
    Open(pkg, out, pkg.tree("content.xml"), want).edges()
