"""PDF files for read.py, with the standard library alone. Objects are found by looking through the whole file, so a broken index does not matter."""
import base64, collections, html.entities, importlib.util, math, re, shutil, subprocess, sys, time, unicodedata, zlib
from pathlib import Path
from read_office import COMMENTS, HIDDEN, Refused, esc, fenced, link, one_line, table, wanted

STREAM, ALL, PATIENCE = 60_000_000, 400_000_000, 75  # Bytes that one stream and all of them may unpack to, seconds for the check of all pages
S = rb"\0\t\n\f\r "
TOKEN = re.compile(rb"[" + S + rb"]+|%[^\r\n]*|([+-]?(?:\d+(?:\.\d*)?|\.\d+))(?=[" + S + rb"()<>\[\]{}/%]|$)|/([^" + S +
                   rb"()<>\[\]{}/%]*)|\(([^()\\]*)\)|(\()|<([0-9A-Fa-f" + S
                   + rb"]*)>|(<<|>>|[\[\]{}<>)])|([^" + S + rb"()<>\[\]{}/%]+)")
STRING = re.compile(rb"\\([0-7]{1,3}|\r\n|.)|([()])|[^\\()]+", re.S)
ESCAPE = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f", b"\n": b"", b"\r": b"", b"\r\n": b""}
OBJECT = re.compile(rb"(?<!\d)(\d{1,10})[" + S + rb"]{1,20}\d{1,5}[" + S + rb"]{1,20}obj")
BEGIN = re.compile(rb"[" + S + rb"]*stream(\r\n|\n|\r)?")
REF = re.compile(rb"[" + S + rb"]{1,20}\d{1,5}[" + S + rb"]{1,20}R(?=[" + S + rb"()<>\[\]{}/%]|$)")
BROKEN = (TypeError, ValueError, LookupError, AttributeError, ArithmeticError)


class Name(str):
    pass


class Ref(int):
    pass


class Op(bytes):
    pass


class Reader:
    """Values from the source of a PDF, one after the other."""

    def __init__(self, data, at=0):
        self.data, self.at = data, at

    def next(self):
        """A number, Name, bytes, list, dict or Ref. Any other word comes as Op, and the end as an empty Op."""
        while self.at < len(self.data):
            m = TOKEN.match(self.data, self.at)
            self.at = m.end() if m else self.at + 1
            kind = m.lastindex if m else None
            if kind == 1:
                far = REF.match(self.data, self.at) if m[1].isdigit() else None
                self.at = far.end() if far else self.at
                return Ref(m[1]) if far else float(m[1]) if b"." in m[1] else int(m[1])
            if kind == 2:
                return Name(re.sub(rb"#([0-9A-Fa-f]{2})", lambda x: bytes([int(x[1], 16)]), m[2]).decode("latin-1"))
            if kind == 3:
                return m[3]
            if kind == 4:
                return self.string()
            if kind == 5:
                digits = re.sub(rb"[^0-9A-Fa-f]", b"", m[5])
                return bytes.fromhex((digits + b"0" * (len(digits) % 2)).decode())
            if kind == 6 and m[6] == b"[":
                return self.items(b"]")
            if kind == 6 and m[6] == b"<<":
                items = self.items(b">>")
                return {k: v for k, v in zip(items[::2], items[1::2]) if isinstance(k, str)}
            if kind:
                return {b"true": True, b"false": False, b"null": None}.get(m[kind], Op(m[kind]))
        return Op(b"")

    def items(self, end):
        found = []
        while True:
            value = self.next()
            if isinstance(value, Op) and value in (end, b""):
                return found
            found.append(value)

    def string(self):
        """A string with brackets inside or with escaped signs."""
        done, depth = bytearray(), 1
        for m in STRING.finditer(self.data, self.at):
            self.at = m.end()
            depth += {b"(": 1, b")": -1}.get(m[2], 0)
            if not depth:
                break
            done += m[0] if not m[1] else bytes([int(m[1], 8) & 255]) if m[1].isdigit() and m[1] < b"8" else ESCAPE.get(m[1], m[1])
        return bytes(done)


class Pdf:
    """The objects of a file. Of an object that is there several times, the last version counts."""

    def __init__(self, data):
        self.data, self.objects, self.place, self.trailers, self.faults, self.left = data, {}, {}, [], set(), ALL
        born, at = {}, 0
        while True:
            m = OBJECT.search(data, at)
            if not m:
                break
            n, reader, stop = int(m[1]), Reader(data, m.end()), data.find(b"endobj", m.end())
            value = reader.next()
            begin = BEGIN.match(data, reader.at) if isinstance(value, dict) else None
            at = min(reader.at, stop) if stop > 0 and not begin else reader.at
            self.objects[n], born[n] = value, m.start()
            self.place.pop(n, None)
            if begin:
                length = value.get("Length")
                at = begin.end() + length if type(length) is int and length >= 0 else -1
                if at < 0 or data[at:at + 12].strip()[:9] != b"endstream":
                    at = data.find(b"endstream", begin.end())
                at = at if at >= 0 else len(data)
                self.place[n] = begin.end(), at
                self.trailers += [value] if value.get("Type") == "XRef" else []
        self.trailers += [t for t in (Reader(data, m.end()).next() for m in re.finditer(rb"trailer", data)) if isinstance(t, dict)]
        self.locked = any("Encrypt" in t for t in self.trailers)
        for n in [n for n, v in self.objects.items() if isinstance(v, dict) and v.get("Type") == "ObjStm" and not self.locked]:
            head, first = Reader(self.stream(n) or b""), self.get(self.objects[n].get("First"), int)
            for _ in range(min(self.get(self.objects[n].get("N"), int), 200_000)):
                inner, spot = head.next(), head.next()
                if type(inner) is int and type(spot) is int and born.get(inner, -1) < born[n]:
                    self.objects[inner], born[inner] = Reader(head.data, first + spot).next(), born[n]

    def get(self, value, kind=None):
        """What a reference stands for. With a kind, an empty dict or list if it is something else."""
        for _ in range(20):
            value = self.objects.get(value) if isinstance(value, Ref) else value
        return value if kind is None or isinstance(value, kind) else kind()

    def stream(self, ref):
        """The unpacked content of a stream, or None if it is packed in another way."""
        if ref not in self.place:
            return b""
        (start, end), filters = self.place[ref], self.get(self.objects[ref].get("Filter"))
        data = self.data[start:end]
        for f in map(self.get, filters if isinstance(filters, list) else [filters] if filters else []):
            if f in ("FlateDecode", "Fl"):
                data = self.inflate(data)
            elif f in ("ASCII85Decode", "A85", "ASCIIHexDecode", "AHx"):
                body = re.sub(rb"[" + S + rb"]+", b"", data).split(b"~" if "8" in f else b">")[0]
                try:
                    data = base64.a85decode(body) if "8" in f else bytes.fromhex((body + b"0" * (len(body) % 2)).decode("latin-1"))
                except ValueError:
                    self.faults.add("a damaged stream")
                    return b""
            elif f in ("RunLengthDecode", "RL"):
                done, i = bytearray(), 0
                while i < len(data) and data[i] != 128:
                    done += data[i + 1:i + 2 + data[i]] if data[i] < 128 else data[i + 1:i + 2] * (257 - data[i])
                    i += 2 + data[i] if data[i] < 128 else 2
                data = bytes(done)
            else:
                self.faults.add(f"a part that this reader cannot unpack ({f})")
                return None
        return data

    def inflate(self, data):
        pipe, done = zlib.decompressobj(), b""
        try:
            done = pipe.decompress(data, STREAM)
        except zlib.error:
            pass
        if data and not pipe.eof and len(done) < STREAM:  # Damaged or cut off. Keep what stands before the fault, without its first two bytes and the sum at the end
            pipe, done = zlib.decompressobj(-15), bytearray()
            try:
                for i in range(2, len(data), 16):
                    done += pipe.decompress(data[i:i + 16]) if len(done) < STREAM else b""
            except zlib.error:
                pass
            if not pipe.eof or len(pipe.unused_data) > 3 and pipe.unused_data[:4] != zlib.adler32(done).to_bytes(4, "big"):
                self.faults.add("a damaged stream")
        self.left -= len(done)
        if self.left < 0 or len(done) >= STREAM:
            raise Refused("its streams unpack to more than this reader accepts")
        return bytes(done)

    def pages(self):
        roots = [self.get(t.get("Root"), dict) for t in reversed(self.trailers)] + [v for v in self.objects.values() if isinstance(v, dict)
                                                                                    and v.get("Type") == "Catalog"]
        found, seen, stack = [], set(), [(next((r["Pages"] for r in roots if self.get(r.get("Pages"), dict)), None), {})]
        while stack:
            ref, above = stack.pop()
            page = self.get(ref, dict)
            if id(page) in seen or not page:
                continue
            seen.add(id(page))
            above = {**above, **{k: page[k] for k in ("Resources", "MediaBox", "CropBox", "Rotate") if k in page}}
            stack += [(kid, above) for kid in reversed(self.get(page.get("Kids"), list))]
            found += [{**page, **above}] if "Kids" not in page else []
        if not found:
            found = [v for v in self.objects.values() if isinstance(v, dict) and v.get("Type") == "Page"]
            self.faults.add("the list of its pages is missing, so they come in the order of the file")
        return found


# ---------- fonts ----------

ACCENTS = {"acute": "ACUTE", "grave": "GRAVE", "circumflex": "CIRCUMFLEX", "dieresis": "DIAERESIS", "tilde": "TILDE", "ring": "RING ABOVE",
           "caron": "CARON", "cedilla": "CEDILLA",
           "ogonek": "OGONEK", "macron": "MACRON", "breve": "BREVE", "dotaccent": "DOT ABOVE", "hungarumlaut": "DOUBLE ACUTE",
           "commaaccent": "CEDILLA", "slash": "STROKE", "croat": "STROKE"}
GLYPHS = {name: chr(code) for name, code in html.entities.name2codepoint.items()}
GLYPHS.update(zip("space exclam quotedbl numbersign dollar percent ampersand quotesingle parenleft parenright asterisk plus comma hyphen "
                  "period slash zero one two three four five six seven "
                  "eight nine colon semicolon less equal greater question at bracketleft backslash bracketright asciicircum underscore grave "
                  "braceleft bar braceright asciitilde quoteleft "
                  "quoteright quotedblleft quotedblright quotedblbase quotesinglbase bullet ellipsis germandbls dotlessi minus Euro guillemotleft "
                  "guillemotright guilsinglleft guilsinglright "
                  "fraction periodcentered section paragraph trademark registered copyright degree multiply divide plusminus mu nbspace florin "
                  "sterling onehalf onequarter threequarters onesuperior "
                  "twosuperior threesuperior ordfeminine ordmasculine logicalnot arrowright arrowleft visiblespace sfthyphen".split(),
                  " !\"#$%&'()*+,-./0123456789:;<=>?@[\\]^_`{|}~\u2018\u2019\u201c\u201d\u201e\u201a\u2022\u2026"
                  "\u00df\u0131\u2212\u20ac\u00ab\u00bb\u2039\u203a\u2044\u00b7\u00a7\u00b6\u2122\u00ae\u00a9\u00b0"
                  "\u00d7\u00f7\u00b1\u00b5 \u0192\u00a3\u00bd\u00bc\u00be\u00b9\u00b2\u00b3\u00aa\u00ba\u00ac\u2192\u2190 \u00ad"))
GLYPHS.update({"fi": "fi", "fl": "fl", "ff": "ff", "ffi": "ffi", "ffl": "ffl"})
# Joined letters, forms of Arabic letters and parts of Chinese ones. Other signs stay: m\u00b2 must not become m2
ODD = re.compile("[\xa0\u2e80-\u2fdf\ufb00-\ufdff\ufe70-\ufefc]")
WIDTHS = dict(zip(range(32, 127), [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, *[556] * 10, 278, 278,
                                   584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722,
              278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556,
              556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
              556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]))  # Helvetica, for fonts that do not say how wide their letters are
CODECS = (("UTF16|UCS2", "utf-16-be"), ("^GB", "gbk"), ("B5|HKscs", "big5hkscs"), ("RKSJ|^EUC-", "cp932"), ("^KSC", "cp949"))


def glyph(name):
    """The letter behind the name of a glyph, such as eacute, uni20AC or f_i. None for a name without a meaning."""
    m = re.fullmatch(r"uni((?:[0-9A-Fa-f]{4})+)|u([0-9A-Fa-f]{4,6})", name)
    if name in GLYPHS or len(name) == 1:
        return GLYPHS.get(name, name)
    if m:
        return "".join(chr(min(int(c, 16), 0xFFFD)) for c in re.findall("....", m[1])) if m[1] else chr(min(int(m[2], 16), 0x10FFFF))
    if name.partition(".")[0] and "." in name:
        return glyph(name.partition(".")[0])
    if "_" in name:
        parts = [glyph(p) for p in name.split("_") if p]
        return "".join(parts) if parts and all(parts) else None
    m = re.fullmatch(r"([A-Za-z])([a-z]+)", name)
    case = "CAPITAL" if name[:1].isupper() else "SMALL"
    try:
        return unicodedata.lookup(f"LATIN {case} LETTER {m[1].upper()} WITH {ACCENTS[m[2]]}" if m and m[2] in ACCENTS else f"GREEK {case} LETTER {name.upper()}")
    except KeyError:
        return None


STANDARD = {**{i: chr(i) for i in range(32, 127)}, **{
    i: glyph(name) for i, name in zip((39, 96, *range(161, 176), *range(177, 181), *range(182, 190), 191, 208, 225, 227, 232, 233, 234, 235, 241, 245,
            248, 249, 250, 251), "quoteright quoteleft iexcl cent sterling fraction yen florin section curren quotesingle quotedblleft "
                                 "guillemotleft guilsinglleft guilsinglright fi fl ndash dagger Dagger "
            "periodcentered paragraph bullet quotesinglbase quotedblbase quotedblright guillemotright ellipsis permil iquest mdash AElig "
            "ordfeminine Lslash Oslash OElig ordmasculine aelig dotlessi lslash "
            "oslash oelig germandbls".split())}}


class Font:
    """Which letters the codes of a font stand for, and how wide they are."""

    def __init__(self, pdf, info):
        get, self.map, self.widths, self.codec, self.why, self.size = pdf.get, {}, {}, None, "", 1
        low = get(next(iter(get(info.get("DescendantFonts"), list)), None), dict)
        about, coding, name = get((low or info).get("FontDescriptor"), dict), get(info.get("Encoding")), str(get(info.get("BaseFont")))
        self.bold = bool(re.search(r"(?i)bold|black|heavy|semib|demi", name))
        self.default = get(low.get("DW")) or 1000 if low else get(about.get("MissingWidth")) or (600 if "cour" in name.lower() else None)
        known = self.read_map(pdf.stream(info["ToUnicode"]) or b"") if isinstance(info.get("ToUnicode"), Ref) else {}
        if info.get("Subtype") == "Type0":
            self.size, w, i = self.size if known else 2, get(low.get("W"), list), 0
            while i + 1 < len(w):
                a, b = get(w[i]), get(w[i + 1])
                many = isinstance(b, list)
                self.widths.update(zip(range(a, a + len(b)), map(get, b)) if many else dict.fromkeys(range(a, min(b, a + 70_000) + 1), get(w[i + 2])))
                i += 2 if many else 3
            self.codec = next((codec for pattern, codec in CODECS if re.search(pattern, str(coding))), None) if not known else None
            self.why = "" if known or self.codec else "a font without a map from its signs to letters"
        else:
            self.size = 1
            base = coding if isinstance(coding, str) else get(coding.get("BaseEncoding")) if isinstance(coding, dict) else None
            codec = {"WinAnsiEncoding": "cp1252", "MacRomanEncoding": "mac_roman"}.get(base)
            inner = pdf.stream(about["FontFile"]) or b"" if not base and isinstance(about.get("FontFile"), Ref) else b""
            self.map = {i: bytes([i]).decode(codec or "cp1252", "ignore")
                        for i in range(256)} if codec or base is None and info.get("Subtype") != "Type1" else dict(STANDARD)
            self.map.update({int(code): glyph(sign.decode("latin-1"))
                             for code, sign in re.findall(rb"dup\s{1,9}(\d{1,3})\s{0,9}/([^\s/]{1,60})\s{1,9}put", inner[:200_000])})
            at, odd = 0, 0
            for x in map(get, get(coding.get("Differences"), list)) if isinstance(coding, dict) else ():
                if isinstance(x, str):
                    self.map[at] = glyph(x)
                    odd, at = odd + (self.map[at] is None), at + 1
                elif isinstance(x, (int, float)):
                    at = int(x)
            self.why = f"a font with {odd} glyph names that mean nothing" if odd else "a font that does not name its letters"
            scale = 1000 * abs(get(get(info.get("FontMatrix"), list)[0])) if info.get("Subtype") == "Type3" and get(info.get("FontMatrix"), list) else 1
            self.widths = {(get(info.get("FirstChar")) or 0) + i: w * scale for i, w in enumerate(map(get, get(info.get("Widths"), list))) if isinstance(w, (int, float))}
        self.map.update(known)

    def read_map(self, source):
        """The table from codes to letters that a careful program puts into the file."""
        found, text = {}, lambda raw: ODD.sub(lambda m: unicodedata.normalize("NFKC", m[0]), raw.decode("utf-16-be", "ignore"))
        first = Reader(source.partition(b"begincodespacerange")[2]).next()
        self.size = len(first) if type(first) is bytes and first else 2
        for kind in (b"beginbfchar", b"beginbfrange"):
            for part in source.split(kind)[1:]:
                reader = Reader(part.partition(b"endbf")[0])
                while True:
                    code, last = reader.next(), reader.next()
                    if type(code) is not bytes or type(last) is not bytes:
                        break
                    if kind == b"beginbfchar":
                        found[int.from_bytes(code, "big")] = text(last)
                        continue
                    first, target = int.from_bytes(code, "big"), reader.next()
                    for i in range(min(int.from_bytes(last, "big") - first + 1, 65536)):
                        if type(target) is list and i < len(target) and type(target[i]) is bytes:
                            found[first + i] = text(target[i])
                        elif type(target) is bytes and target:
                            found[first + i] = text(((int.from_bytes(target, "big") + i) % 256 ** len(target)).to_bytes(len(target), "big"))
        return found

    def letters(self, raw):
        """(letter or None, width, True for a space of one byte) for every sign of a string."""
        i = 0
        while i < len(raw):
            step = self.size if self.codec in (None, "utf-16-be") else 1 + (raw[i] > 128)
            piece = raw[i:i + step]
            code, i = int.from_bytes(piece, "big"), i + step
            width = self.widths.get(code, self.default)
            yield piece.decode(self.codec, "replace") if self.codec else self.map.get(code), (
                width if width is not None else WIDTHS.get(code, 556)) / 1000, step == 1 and code == 32


# ---------- pages ----------

def mul(a, b):
    return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3], a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3], a[4] * b[0] + a[5] * b[2] + b[4],
            a[4] * b[1] + a[5] * b[3] + b[5])


Word = collections.namedtuple("Word", "x0 y x1 size text turn bold unseen after")  # `after` is True if a space stands before the word
JOINED = re.compile("[\u0900-\u0dff\u0e00-\u109f\u1780-\u17ff]")  # Scripts from Hindi and Tamil to Khmer, whose letters change places and shapes when they are drawn
FILL, STROKE = (b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*"), (b"S", b"s")


class Page:
    """Everything that a page draws: words with their places, pictures, and signs without a meaning."""

    def __init__(self, pdf, info, end):
        self.pdf, self.info, self.words, self.pictures, self.known, self.unknown, self.count, self.why, self.fonts, self.end = pdf, info, [], 0, 0, 0, 0, set(), {}, end
        self.lines, self.areas, self.struck = [], [], []
        box = [v for v in map(pdf.get, pdf.get(info.get("CropBox") or info.get("MediaBox"), list)) if isinstance(v, (int, float))]
        self.box = (min(box[0], box[2]), min(box[1], box[3]), max(box[0], box[2]), max(box[1], box[3])) if len(box) == 4 else (0, 0, 612, 792)
        parts = pdf.get(info.get("Contents"))
        source = b"\n".join(pdf.stream(r) or b"" for r in (parts if isinstance(parts, list) else [info.get("Contents")]) if isinstance(r, Ref))
        self.draw(source, pdf.get(info.get("Resources"), dict), (1, 0, 0, 1, 0, 0), 0)
        self.strike()

    def paint(self, shape, matrix, dark, thick=0):
        """Keep the box around each part of a drawing: thin level lines may strike out words, and on a dark area white words can be seen.
        Such an area can also be a thick line, or a gradient of many thin strips."""
        wide = thick * math.hypot(matrix[2], matrix[3]) / 2
        for part in filter(None, shape):
            xs, ys = zip(*((matrix[0] * x + matrix[2] * y + matrix[4], matrix[1] * x + matrix[3] * y + matrix[5]) for x, y in part))
            box = min(xs), min(ys), max(xs), max(ys)
            if box[3] - box[1] < 4 and wide < 2:
                self.lines.append(box)
            if dark is not None or wide >= 2 and len(part) == 2:
                self.areas.append((box[0] - wide, box[1] - wide, box[2] + wide, box[3] + wide, dark is not False))

    def strike(self):
        """Mark the words that a line runs through. A line that is clearly longer than its words belongs to a drawing or a table."""
        rows, marked = collections.defaultdict(list), {}
        for w in self.words if self.lines else ():
            for y in range(int(w.y + 0.12 * w.size), int(w.y + 0.5 * w.size) + 1) if w.turn == 0 and not w.unseen and w.size < 1000 else ():
                rows[y].append(w)
        for x0, y0, x1, y1 in self.lines:
            y = (y0 + y1) / 2
            hit = [w for w in rows.get(int(y), ()) if 0.12 * w.size < y - w.y < 0.5 * w.size > 4 * (y1 - y0) and min(x1, w.x1) - max(x0, w.x0) > 0.6 * (w.x1 - w.x0)]
            left, right = min((w.x0 for w in hit), default=0), max((w.x1 for w in hit), default=0)
            if hit and max(left - x0, x1 - right) < max(0.4 * hit[0].size, 0.15 * (right - left)):
                marked.update({id(w): w._replace(text=f"~~{w.text}~~") for w in hit})
        self.words, self.struck = [marked.get(id(w), w) for w in self.words], list(marked.values())

    def written(self, begin, unknown, text):
        """Signs that were drawn since then get the letters that the file writes beside them. In other scripts what is drawn counts, as people see it."""
        drawn = self.words[begin:]
        if drawn and JOINED.search(text) and max(w.y for w in drawn) - min(w.y for w in drawn) < drawn[0].size:
            self.words[begin:], self.unknown = [drawn[0]._replace(x1=max(w.x1 for w in drawn), text=text)], unknown

    def font(self, resources, name):
        ref = self.pdf.get(resources.get("Font"), dict).get(name)
        if name not in self.fonts or self.fonts[name][0] != ref:
            info = self.pdf.get(ref, dict)
            self.fonts[name] = ref, Font(self.pdf, info) if info else None
        return self.fonts[name][1]

    def show(self, raw, now, matrix):
        """One string: cut into words, each with its place on the page. Returns how far it goes."""
        font, size, far, begin, text, gap = now["font"], now["size"], 0.0, 0.0, "", False
        if font is None:
            return 0.0
        a, b, c, d, e, f = mul(matrix, now["ctm"])
        height, turn = abs(size) * math.hypot(c, d), round(math.atan2(b, a) / (math.pi / 2)) % 4
        place = lambda x: (a * x + c * now["rise"] + e, b * x + d * now["rise"] + f)

        def done():
            nonlocal text
            (x0, y0), (x1, y1) = place(begin), place(far)
            left, low, right, high = self.box
            unseen = ("invisible" if now["mode"] in (3, 7) else "tiny" if height < 1 else "" if left - 5 <= x0 <= right + 5 and low - 5 <= y0 <= high + 5
                      else "outside the page")
            if now["white"] and not unseen and now["mode"] in (0, 4) and text and len(self.areas) < 5000:  # In a map or a plan, nobody could tell
                x, y = (x0 + x1) / 2, (y0 + y1) / 2
                unseen = "white on white" * (not next((dark for x2, y2, x3, y3, dark in reversed(self.areas) if x2 <= x <= x3 and y2 <= y <= y3), False))
            x0, y, x1 = [(x0, y0, x1), (y0, -x0, y1), (-x0, -y0, -x1), (-y0, x0, -y1)][turn]
            if text:
                self.words.append(Word(x0, y, x1, height or 1, text, turn, font.bold, unseen, gap))
            text = ""
        for letter, width, blank in font.letters(raw):
            step = (width * size + now["space"] + now["wide"] * blank) * now["scale"]
            if letter is None:
                self.unknown += 1
                self.why.add(font.why)
            if letter is not None and not letter.strip("\0 \t\r\n\xa0"):
                done()
                gap = True
                begin = far + step
            else:
                self.known += letter is not None
                text += "\ufffd" if letter is None else letter
            far += step
        done()
        return far

    def draw(self, source, resources, ctm, depth):
        """Follow the drawing commands. Of the colours, only white counts."""
        get, reader, stack, args, shape, spans = self.pdf.get, Reader(source), [], [], [], []
        now = {"ctm": ctm, "font": None, "size": 1.0, "space": 0.0, "wide": 0.0, "scale": 1.0, "lead": 0.0, "rise": 0.0, "mode": 0, "white": False, "line": 1.0}
        plain = {b"Tc": "space", b"Tw": "wide", b"TL": "lead", b"Ts": "rise", b"Tr": "mode", b"w": "line"}
        text = line = (1, 0, 0, 1, 0, 0)
        while True:
            value = reader.next()
            if not isinstance(value, Op):
                args.append(value)
                continue
            self.count += 1
            if not value or self.count % 2000 == 0 and time.monotonic() > self.end:
                break
            a, args = args[-60:], []
            try:
                if value in (b"Tj", b"TJ", b"'", b'"'):
                    if value in (b"'", b'"'):
                        text = line = mul((1, 0, 0, 1, 0, -now["lead"]), line)
                    if value == b'"':
                        now["wide"], now["space"] = a[-3], a[-2]
                    for x in a[-1] if value == b"TJ" else a[-1:]:
                        far = self.show(x, now, text) if isinstance(x, bytes) else -x / 1000 * now["size"] * now["scale"]
                        text = mul((1, 0, 0, 1, far, 0), text)
                elif value in (b"Td", b"TD", b"T*"):
                    if value == b"TD":
                        now["lead"] = -a[-1]
                    text = line = mul((1, 0, 0, 1, *(a[-2:] if value != b"T*" else (0, -now["lead"]))), line)
                elif value == b"Tm":
                    text = line = tuple(map(float, a[-6:])) if len(a) > 5 else line
                elif value == b"BT":
                    text = line = (1, 0, 0, 1, 0, 0)
                elif value == b"Tf":
                    now["font"], now["size"] = self.font(resources, a[-2]), float(a[-1])
                elif value in plain:
                    now[plain[value]] = a[-1] + 0
                elif value in (b"m", b"l", b"c", b"v", b"y"):
                    shape += [[]] if value == b"m" or not shape else []
                    shape[-1] += zip(a[::2], a[1::2])
                elif value == b"re":
                    shape.append([tuple(a[-4:-2]), (a[-4] + a[-2], a[-3] + a[-1])])
                elif value in FILL or value in STROKE or value == b"n":
                    self.paint(shape if value != b"n" else (), now["ctm"], None if value in STROKE else not now["white"], now["line"] if value in STROKE else 0)
                    shape = []
                elif value in (b"g", b"rg", b"k", b"sc", b"scn", b"cs"):
                    now["white"] = a == [1] and value == b"g" or a == [1, 1, 1] or a == [0, 0, 0, 0]
                elif value in (b"BMC", b"BDC"):
                    about = a[-1] if isinstance(a[-1], dict) else get(get(resources.get("Properties"), dict).get(a[-1]), dict)
                    spans.append((len(self.words), self.unknown, said(get(about.get("ActualText")) or b"")))
                elif value == b"EMC" and spans:
                    self.written(*spans.pop())
                elif value == b"sh":
                    self.areas.append((*self.box, True))
                elif value == b"Tz":
                    now["scale"] = a[-1] / 100
                elif value == b"cm":
                    now["ctm"] = mul(tuple(map(float, a[-6:])), now["ctm"]) if len(a) > 5 else now["ctm"]
                elif value == b"q" and len(stack) < 500:
                    stack.append(dict(now))
                elif value == b"Q" and stack:
                    now = stack.pop()
                elif value == b"gs" and "Font" in get(get(resources.get("ExtGState"), dict).get(a[-1]), dict):
                    ref, now["size"] = map(get, get(get(resources["ExtGState"], dict)[a[-1]], dict)["Font"])
                    now["font"] = Font(self.pdf, ref)
                elif value == b"Do":
                    ref = get(resources.get("XObject"), dict).get(a[-1])
                    x = get(ref, dict)
                    if x.get("Subtype") == "Image":
                        self.pictures += 1
                        self.paint([[(0, 0), (1, 1)]], now["ctm"], True)
                    if x.get("Subtype") == "Form" and depth < 8:
                        inner = tuple(map(get, get(x.get("Matrix"), list))) or (1, 0, 0, 1, 0, 0)
                        self.draw(self.pdf.stream(ref) or b"", get(x.get("Resources"), dict) or resources, mul(inner, now["ctm"]), depth + 1)
                elif value == b"BI":  # A picture inside the commands: go on behind its end mark
                    self.pictures += 1
                    self.paint([[(0, 0), (1, 1)]], now["ctm"], True)
                    begin = re.compile(rb"\bID[" + S + rb"]").search(source, reader.at)
                    end = re.compile(rb"[" + S + rb">~]EI(?=[" + S + rb"]|$)").search(source, begin.end() if begin else reader.at)
                    reader.at = end.end() if end else len(source)
            except BROKEN:
                self.pdf.faults.add("drawing commands that make no sense")


# ---------- the order of reading ----------

Piece = collections.namedtuple("Piece", "x0 x1 y size text bold")
LEFTWARD = re.compile("[\u0590-\u08ff]")


def rows_of(words):
    """Words that stand on one line. Their middles count, so that small raised figures stay in their line."""
    rows = []  # (middle and size of the biggest word, all words)
    for w in sorted(words, key=lambda w: (-(w.y + 0.35 * w.size), w.x0)):
        middle = w.y + 0.35 * w.size
        if rows and abs(rows[-1][0] - middle) < 0.4 * max(w.size, rows[-1][1]):
            row = rows.pop()
            rows.append((middle, w.size, [*row[2], w]) if w.size > row[1] else (*row[:2], [*row[2], w]))
        else:
            rows.append((middle, w.size, [w]))
    return [sorted(row, key=lambda w: w.x0) for _, _, row in rows]


def starts(rows):
    """Where the lines of a further column of running text begin, although the gap before it is small: at the same place in many lines, with words on both sides."""
    found = collections.Counter(round(w.x0) for row in rows for a, w in zip(row[3:], row[4:-3]) if w.x0 - a.x1 > 0.7 * w.size)
    return {x for x, n in found.items() if n >= 8}


def pieces_of(row, edges=()):
    """Words of a line joined into pieces. A gap that is wider than a letter starts a new one, and a smaller one at the edge of a column."""
    done = []
    for w in row:  # A piece is as big as its own biggest word. In the same line, a headline can stand in the next column
        last = done[-1] if done else Piece(0, w.x0, w.y, w.size, "", False)
        gap = w.x0 - last.x1
        raised = w.size < 0.85 * last.size and w.y > last.y + 0.15 * last.size and w.text.isdigit() and gap < 0.3 * last.size and re.search(r"[\w)]$", last.text)
        if done and gap < (0.7 if round(w.x0) in edges else 1.1) * min(last.size, w.size):
            if last.text == w.text and abs(gap) > 0 and w.x0 - last.x0 < 0.3 * w.size:
                continue  # Drawn twice to look bold
            text = last.text + ("^" if raised else " " if gap > 0.17 * w.size or w.after and gap > 0.05 * w.size else "") + w.text
            big = w if w.size > last.size else last
            done[-1] = Piece(last.x0, max(last.x1, w.x1), big.y, big.size, text.replace("~~ ~~", " ").replace("~~~~", ""), last.bold and w.bold)
        else:
            done.append(Piece(w.x0, w.x1, w.y, w.size, w.text, w.bold))
    return [p._replace(text=leftward(p.text)) if len(LEFTWARD.findall(p.text)) > len(p.text) / 3 else p for p in done]


def leftward(text):
    """Arabic and Hebrew were read from the left, so their letters come backwards. Numbers inside them do not."""
    turned = text[::-1].translate(str.maketrans("()[]{}<>", ")(][}{><"))
    return re.sub(r"[0-9A-Za-z][0-9A-Za-z.,:/%-]*", lambda m: m[0][::-1], turned)


def text_in(words):
    return " ".join(p.text for row in rows_of(words) for p in pieces_of(row))


def begins(piece):
    """Whether this may be the first line of a sentence or of a cell."""
    return piece.text[0].isupper() or piece.text[0].isdigit()


def prose(rows):
    """Whether lines are running text: long pieces that fill most of their column. The cells of a table do not, and in a list nearly each line begins anew."""
    found = [p for row in rows for p in row]
    if sum(map(begins, found)) > 0.8 * len(found):
        return False
    width = max(p.x1 for p in found) - min(p.x0 for p in found)
    return sum(len(p.text) for p in found) >= 14 * len(found) and sum(p.x1 - p.x0 for p in found) >= 0.6 * width * len(found)


def columns(rows):
    """Blocks of lines in the order of reading. Where an empty strip runs down between columns of running text, the left ones come first."""
    best, seen = (0, 0, 0, 0.0), []
    for i, row in enumerate(rows):
        for a, b in zip(row, row[1:]):
            left, right, sides, j = a.x1, b.x0, [0, 0], i
            if any(i < end and x0 < right and x1 > left for end, x0, x1 in seen):
                continue  # Part of a strip that began further up
            while j < len(rows) and (j == i or rows[j - 1][0].y - rows[j][0].y < 4 * rows[j][0].size):
                middle = (left + right) / 2
                x0, x1 = max([p.x1 for p in rows[j] if p.x0 < middle] + [left]), min([p.x0 for p in rows[j] if p.x0 >= middle] + [right])
                if x1 - x0 < max(0.75 * rows[j][0].size, 6):
                    break
                left, right, j = x0, x1, j + 1
                sides = [sides[0] + any(p.x0 < middle for p in rows[j - 1]), sides[1] + any(p.x0 >= middle for p in rows[j - 1])]
            seen.append((j, left, right))
            best = max(best, (min(sides), i, j, (left + right) / 2))
    count, i, j, x = best
    sides = [[part for part in ([p for p in row if (p.x0 < x) == first] for row in rows[i:j]) if part] for first in (True, False)]
    parts, several = [columns(side) for side in sides] if count >= 3 else [], [row for row in rows[i:j] if len(row) > 2]
    cells = sum(all(map(begins, row)) for row in several) > 0.15 * len(several)  # In a table, the texts of a row all begin in the same line
    if parts and all(prose(side) or len(part) > 1 and not cells for side, part in zip(sides, parts)):  # One side can hold two more columns
        return columns(rows[:i]) + parts[0] + parts[1] + columns(rows[j:])
    return [rows] if rows else []


def lattice(rows, i):
    """The longest run of lines from here on whose pieces stand under each other. Returns its end and the columns as [left, right]."""
    cols, end, several = [], i, 0
    for j in range(i, len(rows)):
        row = rows[j]
        if len(row) < 2 and not several or j > i and rows[j - 1][0].y - row[0].y > 4 * row[0].size:
            break
        spans = sorted([*cols, *([p.x0, p.x1] for p in row)])
        merged = [list(spans[0])]
        for x0, x1 in spans[1:]:
            if x0 < merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], x1)
            else:
                merged.append([x0, x1])
        if len(merged) < max(len(cols), len(row)):
            break  # This line would melt two columns into one
        cols = merged
        if len(row) > 1:
            several, end = several + 1, j + 1
    return (end, cols, several)


def aligned(rows):
    """Lines as they stand, with blanks for the gaps."""
    letters = sum(len(p.text) for row in rows for p in row) or 1
    wide, left, done = max(sum(p.x1 - p.x0 for row in rows for p in row) / letters, 0.1), min(p.x0 for row in rows for p in row), []
    for row in rows:
        line = ""
        for p in row:
            line = (line + "  " * bool(line)).ljust(min(int((p.x0 - left) / wide), 400)) + p.text
        done.append(line)
    return fenced("\n".join(done))


def layout(words, body, levels, out):
    """Markdown blocks for one page. Headlines and tables are guesses from sizes and places."""
    done, last = [], None
    for turn in sorted({w.turn for w in words}, key=lambda t: -sum(w.turn == t for w in words)):
        lines = rows_of([w for w in words if w.turn == turn])
        edges = starts(lines)
        for rows in columns([pieces_of(row, edges) for row in lines]):
            i, last = 0, None
            while i < len(rows):
                end, cols, several = lattice(rows, i)
                inside = [[[p.text for p in row if x0 <= p.x0 < x1 + 0.01] for x0, x1 in cols] for row in rows[i:end]]
                cells = [[" ".join(cell) for cell in row] for row in inside]
                listed = cells and all(re.fullmatch(r"\W|(\d{1,3}|[A-Za-z]|[ivxIVX]{1,4})[.)]|\W?\d{1,2}\W?|", row[0]) for row in cells) and len(cols) == 2
                if (several >= 3 or several == 2 and len(cols) > 2) and not listed:
                    doubt = any(len(cell) > 1 or re.fullmatch(r"[\d.,]+ [\d.,]+", " ".join(cell)) for row in inside for cell in row) or (
                        sum(not c for row in cells for c in row) > 0.5 * len(cells) * len(cols))
                    done.append(aligned(rows[i:end]) if doubt else table([[esc(c) for c in row] for row in cells]))
                    out.mark("Lines with doubtful columns, given as aligned text" if doubt else "Tables, guessed from the places of the words")
                    i, last = end, None
                    continue
                row, i = rows[i], i + 1
                text, big, near = esc(" ".join(p.text for p in row) if listed else "    ".join(p.text for p in row)), max(
                    p.size for p in row), last is not None and last.y - row[0].y < 1.7 * max(last.size, row[0].size)
                level = levels.get(round(big * 2)) if len(text) < 200 and re.search(r"[^\W\d_]{2}", text) else None
                if level:
                    if near and round(last.size * 2) == round(big * 2) and done[-1].startswith("#"):
                        done[-1] += " " + text
                    else:
                        done.append("#" * level + " " + text)
                        out.mark("Headlines, guessed from the size of the letters")
                elif near and round(last.size * 2) == round(row[0].size * 2) and last.bold == all(p.bold for p in row) and not done[-1].startswith(("#", "|", "```")):
                    broken = re.search(r"([^\W\d_]{2,})[-\u00ad]$", done[-1]) and re.match(r"[a-z\u00df-\u00ff]", text)
                    head, _, rest = text.partition(" ") if broken else ("", "", text)
                    done[-1] = done[-1][:-1] + head + ("\n" + rest) * bool(rest) if broken else done[-1] + "\n" + text
                else:
                    done.append(f"**{text}**" if all(p.bold for p in row) and len(text) < 100 else text)
                last = Piece(0, 0, row[0].y, big if level else row[0].size, "", all(p.bold for p in row))
    return done


# ---------- the whole file ----------

def said(raw):
    """A text that stands outside the pages, such as a title or a note."""
    if not isinstance(raw, bytes):
        return one_line(raw or "")
    text = raw.decode("utf-16", "replace") if raw[:2] in (b"\xfe\xff", b"\xff\xfe") else raw.decode("utf-8-sig",
            "replace") if raw[:3] == b"\xef\xbb\xbf" else raw.decode("cp1252", "replace")
    return one_line(text)


def ranges(numbers):
    """1, 2, 3, 7 as 1-3, 7."""
    done = []
    for n in sorted(numbers):
        if done and done[-1][1] == n - 1:
            done[-1][1] = n
        else:
            done.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in done)


def helper(data, path):
    """The pages as another program reads them that is installed already: (name, list of texts)."""
    code = ("import sys, pypdf; sys.stdout.reconfigure(encoding='utf-8', errors='replace'); print('\\f'.join(p.extract_text() or '' for p in "
            "pypdf.PdfReader(sys.argv[1]).pages))")
    file, found = str(path.resolve()) if path else "-", {name: shutil.which(name) for name in ("pdftotext", "mutool")}
    calls = [("pdftotext", [found["pdftotext"], "-q", "-layout", "-enc", "UTF-8", file, "-"])] if found["pdftotext"] else []
    calls += [("mutool", [found["mutool"], "draw", "-q", "-F", "txt", "-o", "-", file])] if found["mutool"] and path else []
    calls += [("pypdf", [sys.executable, "-c", code, file])] if path and importlib.util.find_spec("pypdf") else []
    for name, call in calls:
        try:  # Started in the folder of this script, so that no module lying beside the PDF is loaded
            done = subprocess.run(call, input=b"" if path else data, capture_output=True, timeout=60, cwd=str(Path(__file__).resolve().parent))
        except (OSError, subprocess.SubprocessError):
            continue
        text = done.stdout.decode("utf-8", "replace").replace("\r\n", "\n")
        if text.strip("\f\n "):
            return name, text.split("\f")
    return "", []


MARKUP = {"StrikeOut": "struck out", "Highlight": "marked", "Underline": "underlined", "Squiggly": "underlined", "Redact": "wants to remove", "Caret": "inserts"}


def beside(doc, page, info, out, n):
    """What lies on a page without being drawn in it: links, notes and form fields."""
    get, done = doc.get, []
    for a in (get(x, dict) for x in get(info.get("Annots"), list)):
        kind, target = a.get("Subtype"), said(get(get(a.get("A"), dict).get("URI")))
        spots = [[v for v in map(get, get(a.get(key), list)) if isinstance(v, (int, float))] for key in ("QuadPoints", "Rect")]
        spots = [spots[0][i:i + 8] for i in range(0, len(spots[0]) - 7, 8)] or spots[1:] * (len(spots[1]) == 4)  # Marked words can stand on several lines
        inside = lambda w, s: min(s[::2]) - 2 <= (w.x0 + w.x1) / 2 <= max(s[::2]) + 2 and min(s[1::2]) - 2 <= w.y + 0.3 * w.size <= max(s[1::2]) + 2
        under = text_in([w for w in page.words if w.turn == 0 and any(inside(w, s) for s in spots)]) if kind == "Link" and target or kind in MARKUP else ""
        if kind == "Link" and target and spots:
            done.append("Link: " + (link(esc(under), target) or target))
        elif kind == "Widget":
            up, names, value, field = a, [], None, None
            for _ in range(8):  # A field takes its name, kind and value from the fields above it
                names += [said(get(up["T"]))] if "T" in up else []
                value, field = get(up.get("V")) if value is None else value, field or get(up.get("FT"))
                up = get(up.get("Parent"), dict)
            if names or value:
                value = "signature, not checked" if field == "Sig" and value else said(value) if not isinstance(value, list) else ", ".join(map(said, map(get, value)))
                done.append(f"Form field {'.'.join(reversed(names))} = {esc(value) or '(empty)'}")
                out.mark("Form fields")
        elif kind in MARKUP or said(get(a.get("Contents"))) and kind != "Popup":
            words, about = esc(said(get(a.get("Contents")))), f" {MARKUP[kind]}" + f' "{esc(under)}"' * (kind != "Caret") if kind in MARKUP else ""
            done.append(f"{{>>{said(get(a.get('T'))) or 'unknown'}{about}{': ' * bool(words)}{words}<<}}")
            out.mark(COMMENTS)
        elif kind and kind not in ("Link", "Popup"):
            out.miss("Stamps and drawings that were added to a page", f"page {n}: {kind} {get(a.get('Name')) or ''}")
    return ["\n".join(done)] if done else []


def pdf(data, out, want):
    """Read a PDF. Returns (name, bytes) if a file inside it was asked for."""
    out.used.update(("pages", "member"))
    doc = Pdf(data)
    name, others = helper(data, want.path) if doc.locked or not want.look else ("", [])
    if doc.locked and not others:
        raise Refused("it is locked. Either it needs a password, or its author restricted it. The second kind opens with pdftotext, mutool "
                      "or pypdf, if one of them is installed")
    get, end = doc.get, time.monotonic() + PATIENCE
    fact = get(next((t["Info"] for t in doc.trailers if "Info" in t), None), dict)
    out.facts += [f"{word} {said(get(fact[key]))[:120]}" for word, key in (("title:", "Title"), ("by", "Author")) if key in fact
                  and said(get(fact[key])) and not doc.locked]
    files = {said(get(v.get("UF") or v.get("F"))): get(v["EF"], dict) for v in doc.objects.values() if isinstance(v, dict) and "EF" in v}
    if want.member:
        if want.member not in files:
            raise Refused(f"it holds no file {want.member}. Files inside: {', '.join(files) or 'none'}")
        return want.member, doc.stream(files[want.member].get("F") or files[want.member].get("UF")) or b""
    for f in files:
        out.miss("Embedded files (read one with --member)", f)
    out.miss("Scripts, neither read nor run", count=sum(isinstance(v, dict) and "JS" in v for v in doc.objects.values()))
    infos = doc.pages() if not doc.locked else [{}] * max(len(others) - (not others[-1].strip()), 1)
    if not infos:
        raise Refused("no page could be found in it. The file is damaged or cut off")
    if any("missing" in f for f in doc.faults) or b"%%EOF" not in data[-4096:]:
        out.broken.append("its end is missing, so the file is cut off. " * (b"%%EOF" not in data[-4096:]) + "The pages were put together from what could be found")
    out.facts.append(f"{len(infos)} page(s)")
    chosen, pages, late = sorted(wanted(want.pages, len(infos))), {}, []
    for n in chosen:
        if time.monotonic() > end:
            late.append(n)
        elif not doc.locked:
            pages[n] = Page(doc, infos[n - 1], end)
    sizes = collections.Counter()
    for page in pages.values():
        for w in page.words:
            sizes[round(w.size * 2)] += len(w.text)
    body = sizes.most_common(1)[0][0] if sizes else 20
    levels = {s: min(i, 4) for i, s in enumerate(sorted((s for s in sizes if s >= 1.18 * body), reverse=True), 1)}
    groups, taken, blank = collections.defaultdict(list), [], lambda t: " ".join(re.sub(r"[^\w]+", " ",
            t.translate({0xFB00: "ff", 0xFB01: "fi", 0xFB02: "fl", 0xAD: ""})).split()).lower()
    for n in chosen:
        page, other = pages.get(n), others[n - 1] if n <= len(others) else ""
        out.stop(f"--pages {n}-")
        out.add(f"--- page {n} of {len(infos)} ---")
        full = want.limit is None or sum(map(len, out.blocks)) <= want.limit
        if page is None:
            taken += [n] if other.strip() else []
            out.blocks += [fenced(other.rstrip())] if other.strip() and full else []
            continue
        seen = [w for w in page.words if not w.unseen]
        over = [w for w in page.words if w.unseen == "invisible"] if page.pictures else []
        for reason in {w.unseen for w in page.words if w.unseen and w not in over}:
            out.miss(HIDDEN, f'"{text_in([w for w in page.words if w.unseen == reason])}" on page {n} ({reason})')
        if page.struck:
            out.mark("Words with a line through them, as ~~words~~", f'"{text_in(page.struck)}" on page {n}')
        found = seen + over
        ours, theirs = collections.Counter(blank(" ".join(text_in([w for w in page.words if w.turn == t])  # Hidden words were found, too
                                                          for t in range(4))).split()), collections.Counter(blank(other).split())
        better = sum((theirs - ours).values()) > max(5, 0.15 * sum(theirs.values())) or page.unknown and sum(theirs.values()) > 5
        hint = "The letters of this page cannot be read" if page.unknown and not page.known else ""
        if not found and not better:
            kind = "scan" if page.pictures else "drawn" if page.count > 60 else "empty"
            hint = {"scan": "This page is a picture without text (a scan)", "drawn": "This page is drawn in lines. If it shows text, it cannot be read",
                    "empty": "This page is empty"}[kind]
            groups[kind].append(n)
        if page.unknown:
            out.miss("Pages with letters that cannot be read", f"page {n}: {page.unknown} of {page.unknown + page.known} letters, {', '.join(sorted(page.why))}")
        groups["over"] += [n] if over else []
        groups["turned"] += [n] if get(page.info.get("Rotate")) in (90, 180, 270) else []
        groups["pictures"] += [n] * page.pictures if found else []
        first = one_line(" ".join(w.text for w in max(rows_of(found)[:12], key=lambda r: max(w.size for w in r)))) if found else hint
        out.map.append(f"page {n}: {hint}" if hint else f"page {n}: {first[:80]} ({sum(ours.values())} words)")
        if full and not want.look:
            if better:
                taken.append(n)
                out.add(fenced(other.rstrip()))
            elif hint:
                out.add(f"[{hint}. Look at it as a picture.]" if "empty" not in hint else f"[{hint}.]")
            else:
                out.blocks += ["[The text of this page is invisible and lies over a picture.]"] * bool(over)
                out.blocks += [re.sub("\ufffd+", "[?]", b) for b in layout(found, body, levels, out)]
            out.blocks += beside(doc, page, page.info, out, n)
    out.broken += [f"it holds {fault}, so text can be missing or wrong" for fault in sorted(doc.faults) if not re.search("missing|unpack" if name else "missing", fault)]
    label = {"scan": "Pages without text, only a picture (scans)", "drawn": "Pages drawn in lines, whose text cannot be read", "empty": "Empty pages",
             "pictures": "Pictures, not looked at"}
    for kind, text in label.items():
        out.miss(text, f"page {ranges(set(groups[kind]))}", len(groups[kind]))
    out.miss("Pages that were not looked at, because it took too long (choose them with --pages)", ranges(late), len(late))
    out.bare = not taken and not any(page.known for page in pages.values())
    out.mark("Invisible text over a picture (it comes from text recognition, so check it against the picture)", f"page {ranges(groups['over'])}", len(groups["over"]))
    out.mark("Pages that lie on their side", f"page {ranges(groups['turned'])}", len(groups["turned"]))
    if doc.locked:
        out.miss("Check for scans, hidden text, notes and form fields", f"the file is locked, and only {name} could open it")
    out.mark(f"Pages in the words of {name}, which found more there than this reader", f"page {ranges(taken)}", len(taken))
    out.facts.append(f"checked against {name}" if name and not doc.locked else f"read by {name}" if name else "read without the help of another program")
    return None
