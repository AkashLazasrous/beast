"""Old files of Excel and Outlook (.xls, .msg) for read.py. Standard library only. Both are small file systems. A workbook is turned into the parts of an .xlsx
and a message into an ordinary mail, so that all checks for the new files hold for the old ones too. Nothing in a file is run or followed."""
import codecs, datetime, email.message, email.policy, email.utils, io, re, struct, zipfile
from xml.sax.saxutils import escape
from read_office import BAD, Refused, letters, one_line

END, KEPT = 0xFFFFFFFA, re.compile("[^\t\n\r -\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")  # From here on a number is no place. Signs that XML may hold


def alphabet(number, wide="cp1252"):
    """The name that Python has for a code page. One that it does not know is read as the usual one of Western Europe."""
    name = {1200: wide, 65001: "utf-8", 10000: "mac_roman", 32768: "mac_roman", 20127: "cp1252", 28591: "cp1252", 20866: "koi8_r", 21866: "koi8_u", 38598: "iso8859_8", 50220: "iso2022_jp",
            50221: "iso2022_jp", 50222: "iso2022_jp", 51932: "euc_jp", 51949: "euc_kr", 20936: "gb2312", 54936: "gb18030"}.get(
                number, f"iso8859_{number - 28590}" if 28591 < number < 28607 else f"cp{number}")
    try:
        return codecs.lookup(name).name
    except LookupError:
        return "cp1252"


class Old:
    """A compound file: folders and streams in blocks that are chained by a table. `files` is {path: (first block, size)}, `inside` {folder: paths of all that lies in it}."""

    def __init__(self, data):
        self.data, self.files, self.inside, self.cut, self.short, self.given = data, {}, {}, [], False, 0
        if len(data) < 1024:
            raise Refused("it is cut off: only its beginning is there")
        major, _, shift, small = struct.unpack_from("<4H", data, 26)
        if shift not in (9, 12) or small != 6:
            raise Refused("its first block is damaged")
        self.block = 1 << shift
        count, first, _, self.limit, tiny, _, more, _ = struct.unpack_from("<8L", data, 44)
        places, seen = list(struct.unpack_from("<109L", data, 76)), set()
        while more < END and more not in seen and len(places) < len(data) >> shift:
            seen.add(more)
            row = self.numbers(self.sector(more))
            places, more = places + row[:-1], row[-1] if row else END
        self.table = [n for p in places[:count] if p < END for n in self.numbers(self.sector(p).ljust(self.block, b"\xff"))]
        self.tiny, self.little = self.numbers(self.chain(tiny, len(data))), b""
        rows, todo, seen = self.chain(first, len(data)), [(0, "")], set()
        while todo:
            n, path = todo.pop()
            if n in seen or (n + 1) * 128 > len(rows):
                continue
            seen.add(n)
            raw = rows[n * 128:n * 128 + 128]
            length, kind, _, left, right, child = struct.unpack_from("<HBBLLL", raw, 64)
            start, size = struct.unpack_from("<LQ", raw, 116)
            name, size = raw[:max(min(length, 64) - 2, 0)].decode("utf-16-le", "replace"), size & 0xFFFFFFFF if major < 4 else size
            todo += [(left, path), (right, path)] if n else []
            self.inside.setdefault(path, set()).add(path + name + "/" * (kind == 1))
            if kind == 5:
                self.little = self.chain(start, size)
                todo.append((child, ""))
            elif kind == 1 and path.count("/") < 40:  # Nobody reads what lies deeper, but with each step all further paths grow
                todo.append((child, f"{path}{name}/"))
            elif kind == 2:
                self.files[path + name] = start, size
        if not self.files:
            raise Refused("it is cut off or damaged: the list of its parts cannot be read")
        self.cut += ["the list of its parts is cut off"] * self.short

    def numbers(self, raw):
        return list(struct.unpack(f"<{len(raw) // 4}L", raw[:len(raw) // 4 * 4]))

    def sector(self, n):
        found = self.data[(n + 1) * self.block:(n + 2) * self.block]
        self.short |= not found
        return found

    def chain(self, n, size, tiny=False):
        """The blocks of one stream in their order. A chain that runs in a circle ends."""
        table, seen, parts, have = self.tiny if tiny else self.table, set(), [], 0
        while n < END and n not in seen and have < size:
            seen.add(n)
            parts.append(self.little[n * 64:n * 64 + 64] if tiny else self.sector(n))
            have += len(parts[-1])
            n = table[n] if n < len(table) else END
        return b"".join(parts)[:size]

    def read(self, path):
        start, size = self.files.get(path, (END, 0))
        found = self.chain(start, size, size < self.limit)
        self.given += len(found)
        if self.given > 3 * len(self.data):  # No part is needed more than twice, but any number of them can name the same blocks
            raise Refused("its parts lie on top of each other, which no real file does")
        note = f"its part {path} is cut off"
        if len(found) < size and note not in self.cut:
            self.cut.append(note)
        return found


# ---------- workbooks ----------

ERRORS = {0: "#NULL!", 7: "#DIV/0!", 15: "#VALUE!", 23: "#REF!", 29: "#NAME?", 36: "#NUM!", 42: "#N/A"}
# What a formula calls by its number. Behind the stroke stands how much it takes. Those without one say it in each formula
SIGNS = dict(zip(range(3, 18), ("+", "-", "*", "/", "^", "&", "<", "<=", "=", ">=", ">", "<>", " ", ",", ":")))
FUNCTIONS = {int(n): (name, int(count) if count else None) for n, name, count in re.findall(r"(\d+) ([A-Z][A-Z0-9]*)(?:/(\d))?", """
0 COUNT 1 IF 2 ISNA/1 3 ISERROR/1 4 SUM 5 AVERAGE 6 MIN 7 MAX 8 ROW 9 COLUMN 10 NA/0 11 NPV 12 STDEV 13 DOLLAR 14 FIXED 15 SIN/1 16 COS/1 17 TAN/1 18 ATAN/1 19 PI/0
20 SQRT/1 21 EXP/1 22 LN/1 23 LOG10/1 24 ABS/1 25 INT/1 26 SIGN/1 27 ROUND/2 28 LOOKUP 29 INDEX 30 REPT/2 31 MID/3 32 LEN/1 33 VALUE/1 34 TRUE/0 35 FALSE/0 36 AND 37 OR
38 NOT/1 39 MOD/2 46 VAR 48 TEXT/2 56 PV 57 FV 58 NPER 59 PMT 60 RATE 61 MIRR/3 62 IRR 63 RAND/0 64 MATCH 65 DATE/3 66 TIME/3 67 DAY/1 68 MONTH/1 69 YEAR/1 70 WEEKDAY
71 HOUR/1 72 MINUTE/1 73 SECOND/1 74 NOW/0 76 ROWS/1 77 COLUMNS/1 78 OFFSET 82 SEARCH 97 ATAN2/2 98 ASIN/1 99 ACOS/1 100 CHOOSE 101 HLOOKUP 102 VLOOKUP 109 LOG 111 CHAR/1
112 LOWER/1 113 UPPER/1 114 PROPER/1 115 LEFT 116 RIGHT 117 EXACT/2 118 TRIM/1 119 REPLACE/4 120 SUBSTITUTE 121 CODE/1 124 FIND 126 ISERR/1 127 ISTEXT/1 128 ISNUMBER/1
129 ISBLANK/1 130 T/1 131 N/1 140 DATEVALUE/1 141 TIMEVALUE/1 142 SLN/3 148 INDIRECT 162 CLEAN/1 169 COUNTA 183 PRODUCT 184 FACT/1 190 ISNONTEXT/1 193 STDEVP 194 VARP
197 TRUNC 198 ISLOGICAL/1 212 ROUNDUP/2 213 ROUNDDOWN/2 216 RANK 219 ADDRESS 220 DAYS360 221 TODAY/0 227 MEDIAN 228 SUMPRODUCT 269 AVEDEV 325 LARGE/2 326 SMALL/2
330 MODE 336 CONCATENATE 337 POWER/2 344 SUBTOTAL 345 SUMIF 346 COUNTIF/2 347 COUNTBLANK/1 354 ROMAN""")}


class Pieces:
    """Text that goes over several records. Behind each border the rest of a text begins with a new sign for the width of its letters."""

    def __init__(self, pieces):
        self.pieces, self.n, self.at = pieces, 0, 0

    def raw(self, count):
        out = b""
        while count > 0:
            part = self.pieces[self.n][self.at:self.at + count]
            out, self.at, count = out + part, self.at + len(part), count - len(part)
            if count > 0:
                self.n, self.at = self.n + 1, 0
                if self.n >= len(self.pieces):
                    raise ValueError("a text ends too early")
        return out

    def letters(self, count, wide):
        out = []
        while count > 0:
            step = 2 if wide else 1
            part = self.pieces[self.n][self.at:self.at + min(count, (len(self.pieces[self.n]) - self.at) // step) * step]
            out.append(part.decode("utf-16-le" if wide else "latin-1", "surrogatepass"))
            self.at, count = self.at + len(part), count - len(part) // step
            if count > 0:
                self.n += 1
                if self.n >= len(self.pieces) or not self.pieces[self.n]:
                    raise ValueError("a text ends too early")
                wide, self.at = self.pieces[self.n][0] & 1, 1
        return "".join(out)

    def text(self, long=True):
        """(text, [(from this letter on, font)])"""
        count, sign = struct.unpack("<HB" if long else "<BB", self.raw(3 if long else 2))
        runs = struct.unpack("<H", self.raw(2))[0] if sign & 8 else 0
        more = struct.unpack("<L", self.raw(4))[0] if sign & 4 else 0
        words = self.letters(count, sign & 1)
        looks = list(struct.iter_unpack("<HH", self.raw(4 * runs)))
        self.raw(more)
        return words, looks


def records(data, at=0):
    """(kind, [content, what goes on in the next records]) of every record from here on."""
    while at + 4 <= len(data):
        kind, size = struct.unpack_from("<HH", data, at)
        pieces, at = [data[at + 4:at + 4 + size]], at + 4 + size
        while data[at:at + 2] == b"<\0":
            size = struct.unpack_from("<H", data, at + 2)[0]
            pieces, at = pieces + [data[at + 4:at + 4 + size]], at + 4 + size
        yield kind, pieces


def packed(n):
    """A number in four bytes: a whole one or the front half of a broken one, perhaps times 100."""
    value = (n >> 2) - ((n >> 31) << 30) if n & 2 else struct.unpack("<d", struct.pack("<LL", 0, n & 0xFFFFFFFC))[0]
    return value / 100 if n & 1 else value


def figure(value):
    return str(int(value)) if abs(value) <= 2 ** 53 and value == int(value) else repr(value)  # Up to there every whole number is exact


class Workbook:
    """An .xls as the parts of an .xlsx."""

    def __init__(self, box, out):
        self.box, self.out = box, out
        self.new = "Workbook" in box.files
        self.data, self.code, self.names, self.links, self.own = box.read("Workbook" if self.new else "Book"), "cp1252", [], [], set()
        self.fonts, self.looks, self.formats, self.strings, self.sheets, self.since = [], [], {}, [], [], "0"
        first = struct.unpack_from("<HHH", self.data) if len(self.data) > 6 else (0, 0, 0)
        if first[0] != 0x809:
            raise Refused("its workbook is damaged")
        harm = 0
        for kind, pieces in records(self.data):
            if kind == 0x0A:
                break
            try:
                self.general(kind, pieces, pieces[0])
            except BAD:
                harm += 1
        out.broken += [f"{harm} settings of the workbook are damaged and left out"] * bool(harm)
        self.parts = {"xl/workbook.xml": f'<workbook xmlns:r="x/relationships"><workbookPr date1904="{self.since}"/><sheets>' + "".join(
            f'<sheet name="{self.safe(name)}" state="{state}" r:id="r{n}"/>' for n, (name, state, _, _) in enumerate(self.sheets)) + "</sheets></workbook>",
            "xl/_rels/workbook.xml.rels": self.ways([("styles", "styles.xml"), *(({1: "xlMacrosheet", 2: "chartsheet", 6: "module"}.get(sort, "worksheet"), f"worksheets/s{n}.xml")
                                                                                 for n, (_, _, sort, _) in enumerate(self.sheets))], -1),
            "xl/styles.xml": "<styleSheet><numFmts>" + "".join(f'<numFmt numFmtId="{n}" formatCode="{self.safe(text)}"/>' for n, text in self.formats.items()
                                                              if n > 49 or 4 < n < 9 or 36 < n < 45) + "</numFmts><fonts>"
            + "".join("<font><strike/></font>" if x else "<font/>" for x in self.fonts) + "</fonts><cellXfs>"
            + "".join(f'<xf numFmtId="{form}" fontId="{font - (font > 4)}"/>' for font, form in self.looks) + "</cellXfs></styleSheet>"}
        done = set()
        for n, (name, _, sort, place) in enumerate(self.sheets):
            if sort == 0 and place not in done:  # Any number of sheets can name the same place
                done.add(place)
                self.sheet(n, name, place)

    def general(self, kind, pieces, body):
        """One record that holds for all sheets."""
        if kind == 0x2F:
            raise Refused("it is protected with a password. Ask somebody who knows it for a copy without one")
        if kind == 0x42:
            self.code = alphabet(struct.unpack_from("<H", body)[0])
        elif kind == 0x22:
            self.since = str(body[0])
        elif kind == 0x31:
            self.fonts.append(bool(struct.unpack_from("<H", body, 2)[0] & 8))  # Crossed out
        elif kind == 0xE0:
            self.looks.append(struct.unpack_from("<HH", body))
        elif kind == 0x41E:
            self.formats[struct.unpack_from("<H", body)[0]] = self.words([body[2:]], self.new)
        elif kind == 0x85:
            place, state, sort = struct.unpack_from("<LBB", body)
            self.sheets.append((self.words([body[6:]]), ("visible", "hidden", "veryHidden")[min(state & 3, 2)], sort, place))
        elif kind == 0x1AE:
            self.own |= {len(self.links)} if body[2:4] == b"\1\4" else set()
            self.links.append(None)
        elif kind == 0x17 and self.new:
            self.ties = [struct.unpack_from("<HHH", pieces[0] + b"".join(pieces[1:]), 2 + 6 * n) for n in range(struct.unpack_from("<H", body)[0])]
        elif kind == 0x18 and self.new:
            self.names.append(self.words([body[14:]], given=body[3]))
        elif kind == 0xFC:
            self.shared(pieces)

    def words(self, pieces, long=False, given=None):
        """A text with its length in front. `given` is a length that stood elsewhere."""
        if self.new:
            text = Pieces(pieces)
            return text.letters(given, text.raw(1)[0] & 1) if given is not None else text.text(long)[0]
        size, start = (struct.unpack_from("<H", pieces[0])[0], 2) if long else (pieces[0][0], 1)
        return b"".join(pieces)[start:start + size].decode(self.code, "replace")

    def safe(self, text):
        return escape(KEPT.sub("", text), {'"': "&quot;"})

    def ways(self, targets, first=0):
        return "<Relationships>" + "".join(f'<Relationship Id="r{n}" Type="x/{kind}" Target="{self.safe(target)}"{more[0] if more else ""}/>'
                                           for n, (kind, target, *more) in enumerate(targets, first)) + "</Relationships>"

    def shared(self, pieces):
        """The table of all texts. A piece of a text can be crossed out."""
        text = Pieces(pieces)
        _, count = struct.unpack("<LL", text.raw(8))
        try:
            for _ in range(count):
                words, looks = text.text()
                crossed = lambda font: self.fonts[font - (font > 4)] if font - (font > 4) < len(self.fonts) else False
                if any(crossed(font) for _, font in looks):
                    ends = [0, *(start for start, _ in looks), len(words)]
                    self.strings.append([(words[a:b], n > 0 and crossed(looks[n - 1][1])) for n, (a, b) in enumerate(zip(ends, ends[1:])) if a < b])
                else:
                    self.strings.append(words)
        except ValueError:
            self.out.broken.append(f"the table of texts ends too early: {len(self.strings)} of {count} are there")

    def formula(self, code, r, c):
        """The words of a formula, or None if it holds something that this reader does not know."""
        stack, at, code = [], 0, code
        place = lambda row, col: ("" if col & 0x4000 else "$") + letters((col & 0xFF) + 1) + ("" if col & 0x8000 else "$") + str(row + 1)
        near = lambda row, col: place((r + (row if row < 0x8000 else row - 0x10000)) % 0x10000 if col & 0x8000 else row,  # In a formula that several cells share
                                      (c + col) % 256 | col & 0xC000 if col & 0x4000 else col)
        while at < len(code):
            sign, at = code[at], at + 1
            low = sign & 0x1F | 0x20 if sign >= 0x20 else sign
            if low in SIGNS:
                b, a = stack.pop(), stack.pop()
                stack.append(a + SIGNS[low] + b)
            elif low in (0x12, 0x13, 0x14, 0x15):
                stack.append({0x12: "+%s", 0x13: "-%s", 0x14: "%s%%", 0x15: "(%s)"}[low] % stack.pop())
            elif low == 0x16:
                stack.append("")
            elif low == 0x17:
                size, wide = code[at], code[at + 1] & 1
                stack.append('"' + code[at + 2:at + 2 + size * (1 + wide)].decode("utf-16-le" if wide else "latin-1").replace('"', '""') + '"')
                at += 2 + size * (1 + wide)
            elif low == 0x19:
                kind, jump = struct.unpack_from("<BH", code, at)
                at += 3 + (2 * (jump + 1) if kind & 4 else 0)
                stack.append(f"SUM({stack.pop()})") if kind & 0x10 else None
            elif low in (0x1C, 0x1D):
                stack.append(ERRORS.get(code[at], "#?") if low == 0x1C else ("FALSE", "TRUE")[code[at] & 1])
                at += 1
            elif low == 0x1E:
                stack.append(str(struct.unpack_from("<H", code, at)[0]))
                at += 2
            elif low == 0x1F:
                stack.append(figure(struct.unpack_from("<d", code, at)[0]))
                at += 8
            elif low in (0x21, 0x22):
                count, number = (None, struct.unpack_from("<H", code, at)[0]) if low == 0x21 else struct.unpack_from("<BH", code, at)
                name, usual = FUNCTIONS[number & 0x7FFF]
                count, at = usual if count is None else count & 0x7F, at + (2 if low == 0x21 else 3)
                given = [stack.pop() for _ in range(count)][::-1]
                stack.append(f"{name}({','.join(given)})")
            elif low == 0x23:
                stack.append(self.names[struct.unpack_from("<L", code, at)[0] - 1])
                at += 4
            elif low in (0x24, 0x2C):
                stack.append((place if low == 0x24 else near)(*struct.unpack_from("<HH", code, at)))
                at += 4
            elif low in (0x25, 0x2D):
                r0, r1, c0, c1 = struct.unpack_from("<4H", code, at)
                stack.append(":".join((place if low == 0x25 else near)(*x) for x in ((r0, c0), (r1, c1))))
                at += 8
            elif low in (0x3A, 0x3B):
                tie, *rest = struct.unpack_from("<3H" if low == 0x3A else "<5H", code, at)
                book, one, last = self.ties[tie]
                if book not in self.own or one != last:
                    return None
                name = self.sheets[one][0]
                cells = [rest] if low == 0x3A else [(rest[0], rest[2]), (rest[1], rest[3])]
                stack.append((name if re.fullmatch(r"[A-Za-z_]\w*", name) else "'" + name.replace("'", "''") + "'") + "!" + ":".join(place(*x) for x in cells))
                at += 6 if low == 0x3A else 10
            else:
                return None
        return stack[0] if len(stack) == 1 else None

    def sheet(self, n, name, place):
        """One sheet as XML, with its hidden rows and columns, merged cells, notes, links and headers."""
        rows, dark, cols, merges, links, texts, notes, edges, shapes = {}, set(), [], [], [], {}, [], [], []
        depth, waiting, told, unknown, colours, harm, whole = 0, None, {}, [], [], 0, False

        def put(r, c, look, value, kind=""):
            rows.setdefault(r, []).append([c, look, value, kind, None])
            return rows[r][-1]
        def take(kind, pieces, body):
            """One record of the sheet."""
            nonlocal waiting, cols, merges
            if kind == 0xFD:
                r, c, look, k = struct.unpack_from("<HHHL", body)
                put(r, c, look, self.strings[k] if k < len(self.strings) else f"[text {k} is missing]", "str")
            elif kind == 0x203:
                put(*struct.unpack_from("<HHHd", body))
            elif kind == 0x27E:
                r, c, look, k = struct.unpack_from("<HHHL", body)
                put(r, c, look, packed(k))
            elif kind == 0xBD:
                r, c = struct.unpack_from("<HH", body)
                for k in range((len(body) - 6) // 6):
                    look, value = struct.unpack_from("<HL", body, 4 + 6 * k)
                    put(r, c + k, look, packed(value))
            elif kind in (0x204, 0xD6):
                r, c, look = struct.unpack_from("<HHH", body)
                put(r, c, look, self.words([body[6:], *pieces[1:]], True), "str")
            elif kind == 0x205:
                r, c, look, value, wrong = struct.unpack_from("<HHHBB", body)
                put(r, c, look, ERRORS.get(value, "#?") if wrong else str(value), "e" if wrong else "b")
            elif kind == 0x06:
                r, c, look = struct.unpack_from("<HHH", body)
                sort, _, value, *_, end = struct.unpack_from("<BBBBBBH", body, 6)
                waiting = put(r, c, look, struct.unpack_from("<d", body, 6)[0]) if end != 0xFFFF else put(
                    r, c, look, {1: str(value), 2: ERRORS.get(value, "#?")}.get(sort, ""), {1: "b", 2: "e"}.get(sort, "str"))
                waiting[4] = body[22:22 + struct.unpack_from("<H", body, 20)[0]] if self.new else b"\0"
            elif kind == 0x207 and waiting:
                waiting[2] = self.words(pieces, True)
            elif kind in (0x4BC, 0x221) and self.new:  # A formula for several cells. The others only point to the first one
                at = 8 if kind == 0x4BC else 12
                told[struct.unpack_from("<HxxB", body)] = body[at + 2:at + 2 + struct.unpack_from("<H", body, at)[0]]
            elif kind == 0x208 and struct.unpack_from("<H", body, 12)[0] & 0x20:
                dark.add(struct.unpack_from("<H", body)[0])
            elif kind == 0x7D:
                first, end, width, _, sign = struct.unpack_from("<5H", body)
                cols += [(first + 1, min(end, 255) + 1)] if sign & 1 or not width else []
            elif kind == 0xE5:
                merges += [struct.unpack_from("<4H", body, 2 + 8 * k) for k in range(struct.unpack_from("<H", body)[0])]
            elif kind == 0x1B0:
                colours.append([struct.unpack_from("<4H", body, 14 + 8 * k) for k in range(struct.unpack_from("<H", body, 12)[0])])
            elif kind in (0x14, 0x15) and body:
                edges.append(self.words(pieces, self.new))
            elif kind == 0x5D and self.new:
                shapes.append(struct.unpack_from("<HH", body, 4))
            elif kind == 0x1B6 and pieces[1:] and shapes:
                text = Pieces(pieces[1:])
                texts[shapes[-1][1]] = text.letters(struct.unpack_from("<H", body, 10)[0], text.raw(1)[0] & 1)
            elif kind == 0x1C and len(body) > 6:
                r, c = struct.unpack_from("<HH", body)
                if self.new:
                    notes.append((r, c, struct.unpack_from("<H", body, 6)[0], self.words([body[8:]], True).strip() or "unknown"))
                elif r == 0xFFFF and notes:
                    notes[-1][2] += body[6:].decode(self.code, "replace")
                else:
                    notes.append([r, c, body[6:].decode(self.code, "replace"), "unknown"])
            elif kind == 0x1B8 and b"\xe0\xc9\xeay\xf9\xba\xce\x11\x8c\x82\0\xaa\0K\xa9\x0b" in body:
                r, _, c, _ = struct.unpack_from("<4H", body)
                at = body.index(b"\xe0\xc9\xeay\xf9\xba\xce\x11\x8c\x82\0\xaa\0K\xa9\x0b") + 16
                links.append((r, c, body[at + 4:at + 4 + struct.unpack_from("<L", body, at)[0]].decode("utf-16-le", "replace").split("\0")[0]))
        for kind, pieces in records(self.data, place):
            if kind == 0x809:
                depth, whole = depth + 1, True
            elif kind == 0x0A:
                depth -= 1
                if depth < 1:
                    break
            elif depth == 1:  # Deeper inside stands a chart
                try:
                    take(kind, pieces, pieces[0])
                except (*BAD, TypeError):
                    harm += 1
        if harm or not whole:
            self.out.broken.append(f"sheet {name}: " + (f"{harm} of its records are damaged and left out" if harm else "its content is not there"))
        xml = ["<worksheet xmlns='x' xmlns:r='x/relationships'>", "<cols>" + "".join(f'<col min="{a}" max="{b}" hidden="1"/>' for a, b in cols) + "</cols>" if cols else "", "<sheetData>"]
        for r in sorted(rows):
            xml.append(f'<row r="{r + 1}"' + ' hidden="1"' * (r in dark) + ">")
            for c, look, value, kind, code in sorted(rows[r], key=lambda x: x[0]):
                words = None
                if code is not None:
                    try:
                        first = struct.unpack_from("<HH", code, 1) if code[:1] == b"\1" else None
                        words = self.formula(told[first] if first else code, r, c)
                    except (*BAD, AttributeError, TypeError):
                        pass
                    unknown += [(r, c)] if words is None else []
                formula = f"<f>{self.safe(words)}</f>" if words else ""
                if isinstance(value, list):
                    body = "<is>" + "".join(f"<r>{'<rPr><strike/></rPr>' * crossed}<t>{self.safe(part)}</t></r>" for part, crossed in value) + "</is>"
                    xml.append(f'<c r="{letters(c + 1)}{r + 1}" s="{look}" t="inlineStr">{formula}{body}</c>')
                else:
                    text = value if isinstance(value, str) else figure(value)
                    xml.append(f'<c r="{letters(c + 1)}{r + 1}" s="{look}"' + f' t="{kind}"' * bool(kind) + f">{formula}<v>{self.safe(text)}</v></c>")
            xml.append("</row>")
        ref = lambda r, c: letters(c + 1) + str(r + 1)
        field = lambda r0, r1, c0, c1: ref(r0, c0) + (":" + ref(r1, c1)) * ((r0, c0) != (r1, c1))
        xml += ["</sheetData>", *(f'<conditionalFormatting sqref="{" ".join(field(*x) for x in those)}"/>' for those in colours), "<mergeCells>" + "".join(f'<mergeCell ref="{ref(a, c)}:{ref(b, d)}"/>' for a, b, c, d in merges) + "</mergeCells>" if merges else "",
                "<hyperlinks>" + "".join(f'<hyperlink ref="{ref(r, c)}" r:id="r{k}"/>' for k, (r, c, _) in enumerate(links, 1)) + "</hyperlinks>" if links else "",
                "<headerFooter>" + "".join(f"<oddHeader>{self.safe(x)}</oddHeader>" for x in edges) + "</headerFooter>" if edges else "", "</worksheet>"]
        self.parts[f"xl/worksheets/s{n}.xml"] = "".join(xml)
        self.parts[f"xl/worksheets/_rels/s{n}.xml.rels"] = self.ways([("comments", f"../comments{n}.xml"), *(("hyperlink", way, ' TargetMode="External"') for _, _, way in links)])
        self.parts[f"xl/comments{n}.xml"] = "<comments><authors>" + "".join(f"<author>{self.safe(x[3])}</author>" for x in notes) + "</authors><commentList>" + "".join(
            f'<comment ref="{ref(r, c)}" authorId="{k}"><text><t>{self.safe(texts.get(text, "") if self.new else text)}</t></text></comment>'
            for k, (r, c, text, _) in enumerate(notes)) + "</commentList></comments>"
        self.remarks(name, unknown, shapes, texts)

    def remarks(self, name, unknown, shapes, texts):
        """What only an old file needs to have said."""
        if unknown:
            self.out.miss("Formulas whose words could not be read (the table shows their stored values)",
                          f"{name}: " + ", ".join(letters(c + 1) + str(r + 1) for r, c in unknown[:12]) + f" and {len(unknown) - 12} more" * (len(unknown) > 12), len(unknown))
        for sort, number in shapes:
            if sort == 5:
                self.out.miss("Charts (their numbers stand in the cells)", f"{name}: without title")
            elif sort == 8:
                self.out.picture("", "", f" in sheet {name}")
            elif sort != 25 and texts.get(number, "").strip():
                self.out.miss("Text boxes", f'{name}: "{one_line(texts[number])}"')


def about(box):
    """{number: value} of what a program notes about a file: 2 the title, 4 who made it, 8 who changed it last, 13 when."""
    raw, found, code = box.read("\x05SummaryInformation"), {}, "cp1252"
    try:
        at = struct.unpack_from("<L", raw, 44)[0]
        for number, place in sorted(struct.iter_unpack("<LL", raw[at + 8:at + 8 + 8 * struct.unpack_from("<L", raw, at + 4)[0]])):
            kind, size = struct.unpack_from("<LL", raw, at + place)
            if number == 1:
                code = alphabet(size & 0xFFFF, "utf-16-le")
            elif kind == 30:
                found[number] = raw[at + place + 8:at + place + 8 + size].decode(code, "replace").split("\0")[0]
            elif kind == 64:
                when = str(datetime.datetime(1601, 1, 1) + datetime.timedelta(microseconds=struct.unpack_from("<Q", raw, at + place + 4)[0] // 10))[:10]
                found[number] = when if when > "1980" else ""
    except BAD:
        pass
    return found


def workbook(box, out):
    """The bytes of an .xlsx with everything that this reader understands of an .xls."""
    book, fact = Workbook(box, out), about(box)
    book.parts["docProps/core.xml"] = "<core>" + "".join(f"<{tag}>{book.safe(fact.get(n, ''))}</{tag}>" for n, tag in ((2, "title"), (4, "creator"), (8, "lastModifiedBy"), (13, "modified"))) + "</core>"
    if any("VBA" in path.split("/") for path in box.files):
        out.miss("Macros, neither read nor run", "modules " + ", ".join(sorted(p.rsplit("/", 1)[1] for p in box.files if "/VBA/" in p and not re.search(r"/(?:_VBA_PROJECT|dir|__SRP_\d+)$", p))))
    inside = sorted(path[:-1] for path in box.inside.get("", ()) if path.startswith("MBD") and path[-1] == "/")
    if inside:
        out.miss("Embedded files, not read", ", ".join(inside), len(inside))
    whole = io.BytesIO()
    with zipfile.ZipFile(whole, "w") as pack:
        for name, text in book.parts.items():
            pack.writestr(name, text.encode("utf-8", "replace"))
    return whole.getvalue()


# ---------- messages ----------

def unpacked(data):
    """The formatted text of a message, which Outlook packs in a way of its own."""
    _, size, kind = struct.unpack_from("<LL4s", data)
    if kind != b"LZFu":
        return data[16:16 + size]
    ring = bytearray(b"{\\rtf1\\ansi\\mac\\deff0\\deftab720{\\fonttbl;}{\\f0\\fnil \\froman \\fswiss \\fmodern \\fscript \\fdecor MS Sans SerifSymbolArialTimes New RomanCourier"
                     b"{\\colortbl\\red0\\green0\\blue0\r\n\\par \\pard\\plain\\f0\\fs20\\b\\i\\u\\tab\\tx".ljust(4096, b"\0"))
    out, at, put = bytearray(), 16, 207
    while at < len(data) and len(out) < size:
        signs, at = data[at], at + 1
        for bit in range(8):
            if at >= len(data) or len(out) >= size:
                break
            if signs >> bit & 1:
                way, at = int.from_bytes(data[at:at + 2], "big"), at + 2
                if way >> 4 == put:  # Points to itself: the end
                    return bytes(out)
                part = [(way >> 4) + k for k in range((way & 15) + 2)]
            else:
                part, at = None, at + 1
            for k in part if part else (None,):
                byte = data[at - 1] if k is None else ring[k % 4096]
                out.append(byte)
                ring[put], put = byte, (put + 1) % 4096
    return bytes(out)


def message(box, top=""):
    """An ordinary mail with all that an Outlook message holds."""
    code = "cp1252"
    head = {"": 32}.get(top, 24)

    def settings(folder, start):
        """Numbers and times, which stand together in one stream."""
        raw = box.read(folder + "__properties_version1.0")
        return {struct.unpack_from("<L", raw, k)[0]: raw[k + 8:k + 16] for k in range(start, len(raw) - 15, 16)}

    def get(number, folder=top):
        """A property as text, or as bytes if it is stored so."""
        for kind, how in (("001F", "utf-16-le"), ("001E", code)):
            raw = box.read(f"{folder}__substg1.0_{number}{kind}") if f"{folder}__substg1.0_{number}{kind}" in box.files else None
            if raw is not None:
                return raw.decode(how, "replace").rstrip("\0")
        return box.read(f"{folder}__substg1.0_{number}0102") or ""
    fixed = settings(top, head)
    pages = [alphabet(struct.unpack_from("<L", fixed[tag])[0]) for tag in (0x3FFD0003, 0x3FDE0003) if tag in fixed]  # Of the fields, and of the text as a web page
    code = pages[0] if pages else code
    mail = email.message.EmailMessage(policy=email.policy.SMTP)

    def say(name, value):
        """A header. What breaks its rules is written as plain words."""
        value = one_line(KEPT.sub("", value or "")).strip("; ")
        for text in (value, re.sub(r"[<>@,;:\"\\()\[\]]", " ", value)) if value else ():
            probe = email.message.EmailMessage(policy=email.policy.SMTP)
            try:
                probe[name] = text
                probe.as_bytes()
            except Exception:  # The standard library fails in many ways at odd addresses
                continue
            mail[name] = text
            return
    person = lambda name, *ways: email.utils.formataddr((name if name != (ways[0] if ways else "") else "", ways[0])) if ways and ways[0] else name
    ways = lambda *numbers, folder=top: [w for w in (get(x, folder) for x in numbers) if isinstance(w, str) and "@" in w]
    say("From", person(get("0C1A") or get("0042"), *ways("5D01", "5D02", "0C1F", "0065")))
    people = {1: [], 2: [], 3: []}
    for folder in sorted(f for f in box.inside.get(top, ()) if f.startswith(top + "__recip_version1.0_")):
        sort = struct.unpack_from("<L", settings(folder, 8).get(0x0C150003, b"\1\0\0\0"))[0] & 15
        people.setdefault(sort, []).append(person(get("3001", folder) or "", *ways("39FE", "3003", folder=folder)))
    for sort, name, number in ((1, "To", "0E04"), (2, "Cc", "0E03"), (3, "Bcc", "0E02")):
        say(name, ", ".join(filter(None, people[sort])) or get(number))
    when = next((struct.unpack("<Q", fixed[tag])[0] for tag in (0x00390040, 0x0E060040) if tag in fixed), 0)
    if when:
        say("Date", email.utils.format_datetime(datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc) + datetime.timedelta(microseconds=when // 10)))
    say("Subject", get("0037"))
    text, page = get("1000"), get("1013")
    page = page.decode((re.findall(rb"""(?i)<meta[^>]{0,200}charset=["']?(utf-8)""", page[:4000]) and "utf-8") or (pages or [code])[-1], "replace") if isinstance(page, bytes) else page
    rtf = get("1009") if not page and not (text and fixed.get(0x0E1F000B, b"\1")[:1] == b"\0") else ""  # The message can say that this copy is out of date
    rtf = KEPT.sub("", unpacked(rtf).decode("latin-1")) if isinstance(rtf, bytes) and len(rtf) > 16 else ""
    mail.set_content(KEPT.sub("", text if isinstance(text, str) else ""))
    if page:
        mail.add_alternative(KEPT.sub("", page), subtype="html")
    elif rtf.startswith("{\\rtf"):  # Outlook keeps the plain words beside it, but only here stands what is crossed out or hidden
        mail.add_alternative(rtf, subtype="rtf")
    elif rtf:
        box.cut.append("its formatted text cannot be read")
    for folder in sorted(f for f in box.inside.get(top, ()) if f.startswith(top + "__attach_version1.0_")):
        name = get("3707", folder) or get("3704", folder) or get("3001", folder) or "attachment"
        inner = folder + "__substg1.0_3701000D/"
        if inner + "__properties_version1.0" in box.files:
            mail.add_attachment(message(box, inner), filename=one_line(name))
        else:
            sort = get("370E", folder) if isinstance(get("370E", folder), str) else ""
            main, _, sub = (sort if re.fullmatch(r"[\w.+-]+/[\w.+-]+", sort) and not sort.startswith(("text/", "message/", "multipart/")) else "application/octet-stream").partition("/")
            data = get("3701", folder) or max(map(box.read, sorted(box.inside.get(inner, ()))), key=len, default=b"")  # Pasted from another program, which keeps it in several parts
            mail.add_attachment(data if isinstance(data, bytes) else b"", maintype=main, subtype=sub, filename=one_line(KEPT.sub("", name)))
    mail.sort = get("001A") or ""
    return mail
