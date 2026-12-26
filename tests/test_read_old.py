"""beast-read: old workbooks and Outlook messages give the same tables and mails as the new files, and books are read in their order."""
import argparse
import contextlib
import datetime
import io
import re
import struct
import sys
import tempfile
import time
import tracemalloc
import unittest
import unittest.mock
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills" / "beast-read" / "scripts"))
import read
import read_old
sys.path.pop(0)

NONE, END, TABLE = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD


def compound(files, circle=False, top=1):
    """A compound file with these streams: the table of the blocks, the list of the parts, then the parts. The path of one can name a folder: `VBA/dir`."""
    names, tree = [("Root Entry", 5, b"", "")], {}
    for path, data in files.items():
        parts = path.split("/")
        for n in range(1, len(parts)):
            folder = "/".join(parts[:n])
            if folder not in tree:
                tree[folder] = len(names)
                names.append((parts[n - 1], 1, b"", "/".join(parts[:n - 1])))
        names.append((parts[-1], 2, data, "/".join(parts[:-1])))
    small, tiny, blocks, table = b"", [], [b""] * top, [TABLE] * top

    def put(data):
        """A chain of blocks. Returns the first one."""
        first, count = len(blocks), max((len(data) + 511) // 512, 1)
        for n in range(count):
            blocks.append(data[n * 512:n * 512 + 512].ljust(512, b"\0"))
            table.append(first + n + 1 if n < count - 1 else END)
        return first
    index, places = put(bytes(128 * len(names))), []
    for _, kind, data, _ in names:
        if kind == 2 and len(data) < 4096:
            count = (len(data) + 63) // 64
            places.append(len(tiny) if count else END)
            tiny += [len(tiny) + 1 + n for n in range(count - 1)] + [END] * bool(count)
            small += data.ljust(count * 64, b"\0")
        else:
            places.append(put(data) if kind == 2 else 0)
    places[0], rows = put(small) if small else END, b""
    for n, (name, kind, data, folder) in enumerate(names):
        kids = [k for k, x in enumerate(names) if k and x[3] == (folder + "/" + name if folder else name if n else "")] if kind != 2 else []
        mates = [k for k, x in enumerate(names) if k and x[3] == folder] if n else []
        right = mates[mates.index(n) + 1] if n and n != mates[-1] else NONE
        raw = name.encode("utf-16-le")
        rows += raw.ljust(64, b"\0") + struct.pack("<HBBLLL", len(raw) + 2, kind, 1, NONE, right, kids[0] if kids else NONE) + bytes(36) + struct.pack(
            "<LQ", places[n], len(small) if not n else len(data))
    chains = put(struct.pack(f"<{len(tiny)}L", *tiny).ljust(512, b"\xff")) if tiny else END
    if len(table) > 128 * top:
        return compound(files, circle, top + 1)
    if circle:
        table[places[1]] = places[1]
    for n in range(top):
        blocks[n] = struct.pack("<128L", *(table + [NONE] * 128 * top)[n * 128:n * 128 + 128])
    for n in range(0, len(rows), 512):
        blocks[index + n // 512] = rows[n:n + 512].ljust(512, b"\0")
    head = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(16) + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6) + bytes(10) + struct.pack(
        "<8L", top, index, 0, 4096, chains, bool(tiny), END, 0)
    return head + struct.pack("<109L", *(list(range(top)) + [NONE] * 109)[:109]) + b"".join(blocks)


def rec(kind, body=b"", *more):
    """One record, and what goes on in the next ones."""
    return b"".join(struct.pack("<HH", k, len(b)) + b for k, b in ((kind, body), *((0x3C, m) for m in more)))


def text(words, long=True):
    """A text with its length and the width of its letters in front."""
    wide = any(ord(c) > 255 for c in words)
    return struct.pack("<HB" if long else "<BB", len(words), wide) + words.encode("utf-16-le" if wide else "latin-1")


START = {"globals": rec(0x809, struct.pack("<HHHHLL", 0x600, 5, 0, 0, 0, 0)), "sheet": rec(0x809, struct.pack("<HHHHLL", 0x600, 16, 0, 0, 0, 0)), "chart": rec(0x809, struct.pack("<HHHHLL", 0x600, 32, 0, 0, 0, 0))}
STOP = rec(0x0A)


def xls(sheets, more=b"", strings=None, formats=(), looks=((0, 0),), fonts=(0,) * 4, files=None, start=START, name="Workbook"):
    """A workbook. `sheets` are (name, state, records), `looks` (font, number format), `fonts` the signs of each font."""
    long = name == "Workbook"
    label = lambda x: text(x, False) if long else bytes([len(x)]) + x.encode("cp1251")
    front = start["globals"] + more + b"".join(rec(0x31, struct.pack("<HH", 200, sign) + bytes(12)) for sign in fonts)
    front += b"".join(rec(0x41E, struct.pack("<H", n) + (text(code) if long else label(code))) for n, code in formats) + b"".join(rec(0xE0, struct.pack("<HH", *x) + bytes(16)) for x in looks)
    behind = (strings if strings is not None else b"") + STOP
    size = len(front) + len(behind) + sum(10 + len(label(x[0])) for x in sheets)
    places, bodies = b"", b""
    for title, state, rows, *sort in sheets:
        places += rec(0x85, struct.pack("<LBB", size + len(bodies), state, sort[0] if sort else 0) + label(title))
        bodies += start["sheet"] + rows + STOP
    return compound({name: front + places + behind + bodies, **(files or {})})


def number(r, c, value, look=0):
    return rec(0x203, struct.pack("<HHHd", r, c, look, value))


def words(r, c, given, look=0):
    return rec(0x204, struct.pack("<HHH", r, c, look) + text(given))


def formula(r, c, code, value=0.0, look=0):
    stored = struct.pack("<d", value) if isinstance(value, float) else value
    return rec(6, struct.pack("<HHH", r, c, look) + stored + bytes(6) + struct.pack("<H", len(code)) + code)


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.place = Path(temp.name)

    def read(self, name, data, *args, code=0):
        """(all that was printed, the content alone, the report alone)"""
        path = self.place / name
        path.write_bytes(data)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), unittest.mock.patch.object(sys, "argv", ["read.py", "show", str(path), *args]):
            self.assertEqual(read.main(), code, out.getvalue())
        shown = re.search(r"(?s)\nCONTENT (\w{4}) [^\n]*\n(.*)\nEND \1\n(.*)", out.getvalue())
        return (out.getvalue(), *(shown.groups()[1:] if shown else ("", "")))


class Workbooks(Case):
    def test_an_old_workbook_reads_like_the_new_one(self):
        """The same workbook in both formats. LibreOffice wrote the old one."""
        old = self.read("a.xls", (ROOT / "tests" / "files" / "read" / "shipments.xls").read_bytes())
        new = self.read("a.xlsx", (ROOT / "skills" / "beast-read" / "evals" / "the-total-that-does-not-add-up" / "files" / "shipments.xlsx").read_bytes())
        self.assertRegex(old[0], r"^a\.xls: old Excel workbook, [\d.]+ KB, 5 sheet\(s\)")
        same = lambda x: x.replace("very hidden", "hidden")  # LibreOffice does not keep the difference
        for line in same(new[1]).split("\n"):
            if "Lead time" not in line and not line.startswith(("| 4 ", "| 7 ")):  # It calculated one formula that had no value, and wrote two texts anew
                self.assertIn(line, same(old[1]))
        for part in ("Shipments H5 (Unknown Author): Credit for damaged goods, agreed by phone.", "Shipments: I4:I5 =ROUND(H4*0.19,2)", 'Shipments: L7 =IF(E7>4,"heavy","light")',
                     "Shipments: E8, H8 =SUM(E4:E7)", "Totals that include hidden rows, so they differ from the sum of the visible ones: 2. Shipments: E8, H8", "Shipments: G7 #DIV/0!", "Shipments: M (Margin)"):
            self.assertIn(part, old[2])

    def test_numbers_dates_signs_and_errors(self):
        rk = lambda value, sign: struct.pack("<L", ((value << 2) | sign) & 0xFFFFFFFF)
        rows = (words(0, 0, "Kind") + words(0, 1, "Größe 東") + words(0, 2, "More") + number(1, 0, 1234.5, 1) + number(1, 1, 46000.75, 2) + rec(0x27E, struct.pack("<HHH", 1, 2, 0) + rk(-5, 2))
                + rec(0xBD, struct.pack("<HH", 2, 0) + struct.pack("<H", 0) + rk(12345, 3) + struct.pack("<H", 3) + rk(1250, 3) + struct.pack("<H", 1))
                + rec(0x27E, struct.pack("<HHH", 2, 2, 0) + struct.pack("<d", 0.5)[4:]) + rec(0x205, struct.pack("<HHHBB", 3, 0, 0, 1, 0)) + rec(0x205, struct.pack("<HHHBB", 3, 1, 0, 42, 1))
                + number(3, 2, 1e300) + number(4, 0, float("inf")))
        looks = ((0, 0), (0, 200), (0, 22), (0, 10))
        for more, day in ((b"", "2025-12-09 18:00"), (rec(0x22, b"\1\0"), "2029-12-10 18:00")):
            _, shown, report = self.read("a.xls", xls([("Table", 0, rows)], more, formats=((200, '#,##0.00 "EUR"'),), looks=looks))
            self.assertIn("| row | Kind [A] | Größe 東 [B] | More [C] |", shown)
            self.assertIn(f"| 2 | 1,234.50 EUR | {day} | -5 |\n| 3 | 123.45 | 1250.00% | 0.5 |\n| 4 | TRUE | #N/A | ", shown)
        self.assertIn("Error cells: 1. Table: B4 #N/A", report)

    def test_what_is_hidden_merged_noted_and_linked(self):
        note = rec(0x5D, struct.pack("<HHHH", 21, 18, 25, 7) + bytes(14)) + rec(0x1B6, struct.pack("<HH6xHHH4x", 0, 0, 9, 16, 0), b"\0Paid ", b"\0back") + rec(0x1C, struct.pack("<HHHH", 1, 1, 0, 7) + text("Mira Voss"))
        box = rec(0x5D, struct.pack("<HHHH", 21, 18, 6, 8) + bytes(14)) + rec(0x1B6, struct.pack("<HH6xHHH4x", 0, 0, 5, 16, 0), b"\1" + "Draft".encode("utf-16-le"))
        way = "https://example.com/a".encode("utf-16-le") + b"\0\0"
        link = rec(0x1B8, struct.pack("<4H", 1, 1, 0, 0) + bytes(16) + struct.pack("<LL", 2, 3) + b"\xe0\xc9\xeay\xf9\xba\xce\x11\x8c\x82\0\xaa\0K\xa9\x0b" + struct.pack("<L", len(way)) + way)
        rows = (b"".join(words(0, c, x) for c, x in enumerate(("Order", "Net", "Secret"))) + rec(0x208, struct.pack("<8H", 2, 0, 3, 255, 0, 0, 0x120, 15)) + rec(0x7D, struct.pack("<6H", 2, 2, 2000, 0, 1, 0))
                + b"".join(words(r, 0, f"A-{r}") + number(r, 1, 10.0 * r) + number(r, 2, 1.0) for r in (1, 2, 3)) + rec(0xE5, struct.pack("<5H", 1, 1, 2, 0, 0)) + rec(0x14, text("&LDraft 3, page &P"))
                + START["chart"] + number(0, 0, 9.0) + STOP + rec(0x1B0, struct.pack("<HH4HH4H", 1, 0, 1, 3, 1, 1, 1, 1, 3, 1, 1)) + note + box + link)
        _, shown, report = self.read("a.xls", xls([("Open", 0, rows), ("Rates", 1, number(0, 0, 5.0)), ("Deep", 2, number(0, 0, 6.0)), ("Old macro", 1, b"", 1), ("Picture", 0, b"", 2)]))
        self.assertIn("| 2 | [A-1](https://example.com/a) | 10 | 1 |\n| 3 (hidden) | ", shown)
        self.assertIn('## Sheet "Rates", hidden', shown)
        self.assertIn('## Sheet "Deep", very hidden', shown)
        for part in ("Open B2 (Mira Voss): Paid back", "Hidden rows with content: 1. Open: row 3", "Hidden columns with content: 1. Open: C (Secret)", "Open: A2:A3", "Draft 3, page", 'Text boxes: 1. Open: "Draft"',
                     "Conditional formats, whose colours may carry a meaning: 1. Open B2:B4", "Old macro (Excel 4 macros)", "Picture (chartsheet)"):
            self.assertIn(part, report)

    def test_a_text_that_goes_over_two_records_and_one_that_is_crossed_out(self):
        long = "Lorem 東 ipsum"
        first = struct.pack("<LL", 3, 3) + text("plain") + struct.pack("<HB", len(long), 0) + b"Lorem "  # The rest is wide, and says so after the border
        rich = struct.pack("<HBH", 9, 8, 2) + b"900 1,000" + struct.pack("<4H", 0, 5, 4, 0)
        table = rec(0xFC, first, b"\1" + long[6:].encode("utf-16-le") + rich)
        rows = b"".join(rec(0xFD, struct.pack("<HHHL", r, c, look, k)) for r, c, look, k in ((0, 0, 0, 0), (0, 1, 0, 1), (1, 0, 0, 2), (1, 1, 1, 0), (2, 0, 0, 7)))
        _, shown, _ = self.read("a.xls", xls([("S", 0, rows)], strings=table, looks=((0, 0), (5, 0)), fonts=(0, 0, 0, 0, 8)))  # There is no font number 4
        self.assertIn(f"| row | plain [A] | {long} [B] |", shown)
        self.assertIn("| 2 | ~~900 ~~1,000 | ~~plain~~ |".replace("~~900 ~~", "~~900~~ "), shown)
        self.assertIn("| 3 | [text 7 is missing] |  |", shown)

    def test_formulas(self):
        ref, area = lambda r, c: struct.pack("<BHH", 0x44, r, c | 0xC000), lambda a, b, c: struct.pack("<BHHHH", 0x25, a, b, c | 0xC000, c | 0xC000)
        total = area(1, 3, 1) + b"\x19\x10\0\0"
        price = ref(1, 0) + b"\x1f" + struct.pack("<d", 0.19) + b"\x05" + b"\x1e\2\0" + b"\x21" + struct.pack("<H", 27)
        word = ref(1, 1) + b"\x1e\5\0\x0d" + b"\x17\x03\0big" + b"\x17\0\0" + b"\x22\x03\1\0"
        far = b"\x3a" + struct.pack("<HHH", 0, 0, 0) + b"\x3b" + struct.pack("<HHHHH", 0, 0, 1, 0x4001, 0x4001) + b"\x22\x02\x07\0"
        shared = rec(0x4BC, struct.pack("<HHBBH", 4, 5, 3, 3, 0) + struct.pack("<H", 14) + b"\x4c" + struct.pack("<HH", 0xFFFF, 0xC0FE) + b"\x4c" + struct.pack("<HH", 0, 0xC0FF)[:4] + b"\x03\x15\0\0"[:4])
        shared = rec(0x4BC, struct.pack("<HHBBBB", 4, 5, 3, 3, 0, 2) + struct.pack("<H", 12) + b"\x4c" + struct.pack("<HH", 0xFFFF, 0xC0FE) + b"\x4c" + struct.pack("<HH", 0, 0xC0FF) + b"\x03\x15")
        same = b"\1" + struct.pack("<HH", 4, 3)
        rows = (b"".join(words(0, c, x) for c, x in enumerate(("A", "B", "C", "D"))) + rec(0x208, struct.pack("<8H", 2, 0, 3, 255, 0, 0, 0x120, 15)) + b"".join(number(r, 1, r * 1.5) for r in (1, 2, 3))
                + formula(4, 1, total, 9.0) + formula(1, 2, price, 0.29) + formula(2, 2, word, b"\0\0\0\0\0\0\xff\xff") + rec(0x207, text("big")) + formula(3, 2, far, 7.0) + formula(4, 3, same, 3.0) + shared + formula(5, 3, same, 4.0)
                + formula(5, 1, b"\x18\x0a\0\0", 1.0) + formula(5, 2, ref(1, 1), b"\2\0\x07\0\0\0\xff\xff"))
        more = rec(0x1AE, struct.pack("<HH", 2, 0x401)) + rec(0x17, struct.pack("<H3H", 1, 0, 1, 1))
        out, shown, report = self.read("a.xls", xls([("S", 0, rows), ("Year 2026", 0, number(0, 0, 2.0))], strings=more))
        for part in ("S: B5 =SUM(B2:B4)", "S: C2 =ROUND(A2*0.19,2)", 'S: C3 =IF(B2>5,"big","")', "S: C4 =MAX('Year 2026'!$A$1,'Year 2026'!B$1:B$2)", "S: D5:D6 =(B4+C5)", "Error cells: 1. S: C6 #DIV/0!",
                     "Totals that include hidden rows, so they differ from the sum of the visible ones: 1. S: B5", "Formulas whose words could not be read (the table shows their stored values): 1. S: B6"):
            self.assertIn(part, report)
        self.assertIn("| 3 (hidden) |  | 3 | big |", shown)

    def test_a_workbook_of_1995(self):
        start = {"globals": rec(0x809, struct.pack("<HHHH", 0x500, 5, 0, 0)), "sheet": rec(0x809, struct.pack("<HHHH", 0x500, 16, 0, 0))}
        label = lambda r, c, x: rec(0x204, struct.pack("<HHHH", r, c, 0, len(x)) + x.encode("cp1251"))
        note = "Цена без НДС".encode("cp1251")
        rows = label(0, 0, "Товар") + label(0, 1, "Цена") + label(1, 0, "Чай") + number(1, 1, 12.5) + rec(0x1C, struct.pack("<HHH", 1, 1, len(note)) + note[:5]) + rec(0x1C, struct.pack("<HHH", 0xFFFF, 0, 7) + note[5:])
        _, shown, report = self.read("a.xls", xls([("Лист", 0, rows)], rec(0x42, struct.pack("<H", 1251)), start=start, name="Book"))
        self.assertIn('## Sheet "Лист", A1:B2\n\n| row | Товар [A] | Цена [B] |', shown)
        self.assertIn("| 2 | Чай | 12.5 |", shown)
        self.assertIn("Лист B2 (unknown): Цена без НДС", report)

    def test_what_travels_along_and_who_made_it(self):
        made = struct.pack("<LLLL", 2, 1252, 30, 10) + b"Mira Voss\0\0\0"
        facts = struct.pack("<HHL16sL", 0xFFFE, 0, 0, bytes(16), 1) + bytes(16) + struct.pack("<L", 48) + struct.pack("<LLLLLL", 60, 2, 1, 24, 4, 32) + made
        out, _, report = self.read("a.xls", xls([("S", 0, number(0, 0, 1.0))], files={"\x05SummaryInformation": facts, "_VBA_PROJECT_CUR/VBA/Module1": b"x", "_VBA_PROJECT_CUR/VBA/dir": b"x", "MBD0001/Package": b"y" * 5000}))
        self.assertIn(", by Mira Voss, 1 sheet(s)", out)
        self.assertIn("Macros, neither read nor run: 1. modules Module1", report)
        self.assertIn("Embedded files, not read: 1. MBD0001", report)

    def test_locked_cut_and_circular_files(self):
        self.assertIn("NOT READ: a.xls: it is protected with a password", self.read("a.xls", xls([("S", 0, b"")], rec(0x2F, bytes(6))), code=1)[0])
        whole = xls([("S", 0, b"".join(number(r, 0, 1.0) for r in range(2000)))])
        out, shown, _ = self.read("a.xls", whole[:20000], code=1)
        self.assertIn("DAMAGED: its part Workbook is cut off", out)
        self.assertIn("\nRow 900: 1\n", shown)
        for data in (whole[:600], whole[:1100], whole[:512] + bytes(5000), compound({"Workbook": b"nothing" * 900}), compound({"Workbook": b"x" * 5000}, circle=True), compound({"Workbook": b""})):
            self.assertIn("NOT READ: a.xls: ", self.read("a.xls", data, code=1)[0])
        for name, part, reason in (("a.vsd", "VisioDocument", "old drawing (.vsd). Save it as .vsdx"), ("a.doc", "WordDocument", "old Word document (.doc). Save it as .docx"), ("a.ppt", "PowerPoint Document", "old presentation (.ppt)"),
                                   ("a.xlsx", "EncryptedPackage", "protected with a password"), ("a.db", "Data", "old file of an old Office program")):
            self.assertIn(reason, self.read(name, compound({part: b"x"}), code=1)[0])

    def test_folders_inside_each_other_do_not_fill_the_memory(self):
        def row(name, kind, child):
            raw = name.encode("utf-16-le")
            return raw.ljust(64, b"\0") + struct.pack("<HBBLLL", len(raw) + 2, kind, 1, NONE, NONE, child) + bytes(36) + struct.pack("<LQ", END, 0)
        chain = row("Root Entry", 5, 1) + b"".join(row("a" * 31, 1, n + 1) for n in range(1, 4000)) + row("Workbook", 2, NONE)
        data = bytearray(compound({"x": chain}))
        index = struct.unpack_from("<L", data, 48)[0]
        data[48:52] = data[(index + 1) * 512 + 244:][:4]  # Now the content of x is the list of the parts
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        self.assertIn("NOT READ: a.xls: ", self.read("a.xls", bytes(data), code=1)[0])
        self.assertLess(tracemalloc.get_traced_memory()[1], 20 * len(data))

    def test_sheets_that_all_name_one_place_are_read_once(self):
        data = bytearray(xls([("Main", 0, words(0, 0, "Only once")), ("Twin", 0, words(0, 0, "Two")), ("Last", 0, words(0, 0, "Three"))]))
        spots = [m.end() for m in re.finditer(rb"\x85\0\x0c\0", data)]
        data[spots[1]:spots[1] + 4] = data[spots[0]:spots[0] + 4]
        _, shown, report = self.read("a.xls", bytes(data))
        self.assertEqual((shown.count("Only once"), shown.count("Three")), (1, 1))
        self.assertIn("Sheets of another kind, not read: 1. Twin (worksheet)", report)

    def test_no_byte_that_is_wrong_ends_in_a_traceback(self):
        whole = (ROOT / "tests" / "files" / "read" / "shipments.xls").read_bytes()
        want = argparse.Namespace(sheet=None, range=None, pages=None, slides=None, member=None, limit=None, look=False, path=None)
        for n in range(0, len(whole), 53):
            for new in (0, 255):
                with contextlib.suppress(read.Refused):
                    read.convert(whole[:n] + bytes([new]) + whole[n + 1:], "a.xls", want)


def outlook(given, fixed=None, people=(), files=(), top=True, code="001F"):
    """The streams of a message: {number: text or bytes}, numbers and times, recipients (kind, name, address), attachments (name, content or another message)."""
    store = lambda number, x: (f"__substg1.0_{number}{'0102' if isinstance(x, bytes) else code}", x if isinstance(x, bytes) else x.encode("utf-16-le" if code == "001F" else "cp1251"))
    row = lambda tag, value: struct.pack("<LL", tag, 6) + value.ljust(8, b"\0")
    out = {"__properties_version1.0": bytes(32 if top else 24) + b"".join(row(*x) for x in (fixed or {}).items()), **dict(store(*x) for x in given.items())}
    for n, (kind, name, address) in enumerate(people):
        folder = f"__recip_version1.0_#{n:08X}/"
        out |= {folder + "__properties_version1.0": bytes(8) + row(0x0C150003, struct.pack("<L", kind)), **{folder + k: v for k, v in (store("3001", name), store("39FE", address))}}
    for n, (name, data) in enumerate(files):
        folder = f"__attach_version1.0_#{n:08X}/"
        out |= {folder + "__properties_version1.0": bytes(8), folder + store("3707", name)[0]: store("3707", name)[1]}
        out |= {folder + "__substg1.0_37010102": data} if isinstance(data, bytes) else {f"{folder}__substg1.0_3701000D/{k}": v for k, v in data.items()}
    return out


class Messages(Case):
    WHEN = struct.pack("<Q", int((datetime.datetime(2026, 3, 12, 9, 15) - datetime.datetime(1601, 1, 1)).total_seconds()) * 10_000_000)
    HEAD = {"0037": "Offer 東 for March", "0C1A": "Voss, Mira", "5D01": "mira@example.com"}

    def test_a_message_with_files_and_another_message_inside(self):
        inner = outlook({"0037": "Old offer", "0C1A": "Tomas", "1000": "The price was 80 EUR."}, top=False)
        data = compound(outlook({**self.HEAD, "001A": "IPM.Note", "1000": "The price is 65 EUR.\r\nBest, Mira\r\n"}, {0x00390040: self.WHEN},
                                [(1, "Tomas Brandl", "tomas@example.com"), (2, "Büro", "office@example.com")], [("prices.csv", b"zone,price\nNorth,65\n"), ("Old offer", inner), ("photo.png", b"\x89PNG\r\n\x1a\n" + bytes(40))]))
        out, shown, report = self.read("a.msg", data)
        self.assertIn("a.msg: Outlook message, ", out)
        self.assertTrue(shown.startswith('From: "Voss, Mira" <mira@example.com>\nTo: Tomas Brandl <tomas@example.com>\nCc: Büro <office@example.com>\nDate: 2026-03-12 09:15+00:00\nSubject: Offer 東 for March\n'), shown[:300])
        for part in ("The price is 65 EUR.\nBest, Mira", "| North | 65 |", "### Old offer", "The price was 80 EUR."):
            self.assertIn(part, shown)
        self.assertIn("Attachments that were not read: 1. photo.png", report)
        self.assertIn("| North | 65 |", self.read("a.msg", data, "--member", "prices.csv")[1])

    def test_a_page_a_formatted_text_and_an_old_alphabet(self):
        page = "<html><body><p>Pay by <b>3 May</b></p><p style='display:none'>secret</p></body></html>".encode("cp1251")
        _, shown, report = self.read("a.msg", compound(outlook({**self.HEAD, "1013": page})))
        self.assertIn("Pay by **3 May**", shown)
        self.assertIn('Hidden text: 1. HTML version: "secret"', report)
        packed = bytes.fromhex("2D0000002B0000004C5A4675F1C5C7A703000A007263706731323542320AF32068656C090020627705B06C647D0A800FA0")  # The example in the description of this format
        self.assertIn("\n\nhello world", self.read("a.msg", compound(outlook({**self.HEAD, "1009": packed})))[1])
        plain = rb"{\rtf1\ansi Pay \strike 80\strike0  65 EUR}"
        self.assertIn("Pay ~~80~~ 65 EUR", self.read("a.msg", compound(outlook({**self.HEAD, "1009": struct.pack("<LL4sL", len(plain) + 12, len(plain), b"MELA", 0) + plain})))[1])
        _, shown, _ = self.read("a.msg", compound(outlook({"0037": "Цена", "1000": "Чай стоит 12"}, {0x3FFD0003: struct.pack("<L", 1251)}, code="001E")))
        self.assertIn("Subject: Цена\n\nЧай стоит 12", shown)

    def test_a_formatted_copy_that_the_message_calls_out_of_date(self):
        rtf, plain = rb"{\rtf1\ansi Dear Tomas,\par the price is 80 EUR, delivery on 3 April.\par Best, Mira}", "Dear Tomas,\r\nthe price is 65 EUR, delivery on 4 May.\r\nBest, Mira\r\n"
        pack = struct.pack("<LL4sL", len(rtf) + 12, len(rtf), b"MELA", 0) + rtf
        _, text, report = self.read("a.msg", compound(outlook({**self.HEAD, "1000": plain, "1009": pack}, {0x0E1F000B: b"\0"})))      # PidTagRtfInSync
        self.assertIn("65 EUR, delivery on 4 May", text)
        self.assertNotIn("80 EUR", text)
        self.assertNotIn("rarely show", report)

    def test_what_is_crossed_out_or_hidden_is_told_when_the_plain_words_stand_beside_the_formatted_text(self):
        def both(plain, rtf, code=0):
            """Outlook keeps the plain words of each message, whatever else it holds."""
            pack = struct.pack("<LL4sL", len(rtf) + 12, len(rtf), b"MELA", 0) + rtf
            return self.read("a.msg", compound(outlook({**self.HEAD, "1000": plain, "1009": pack})), code=code)
        _, shown, report = both("We agreed on 80 65 EUR.", rb"{\rtf1\ansi We agreed on \strike 80\strike0  65 EUR. {\v for you alone}}")
        self.assertTrue(shown.endswith("\n\nWe agreed on ~~80~~ 65 EUR."), shown)
        self.assertIn('Hidden text: 1. formatted version: "for you alone"', report)
        _, shown, report = both("The fee is 80 65 EUR.", rb"{\rtf1\ansi The fee is {\deleted 80}{\revised  65} EUR.}")
        self.assertIn("The fee is {--80--}{++ 65++} EUR.", shown)
        self.assertIn("neither accepted nor refused", report)
        for start in (rb"\fromtext ", rb"\b "):  # What somebody typed as plain text, or in bold letters alone, stays as it was typed
            _, shown, report = both("Item    Price\r\n  Crate    12\r\n", rb"{\rtf1\ansi" + start + rb"Item    Price\par   Crate    12\par}")
            self.assertTrue(shown.endswith("\n\nItem    Price\n  Crate    12"), shown)
            self.assertIn("NOT CARRIED OVER: nothing found", report)
        self.assertIn("nothing found", both("See below << OLE Object: Worksheet >> and <<File: a.docx>>", rb"{\rtf1\ansi See below {\object x} and}")[2])
        out, shown, _ = both("It costs 65 EUR.", b"\x01noise \x02" * 9, code=1)
        self.assertTrue(shown.endswith("\n\nIt costs 65 EUR."), shown)
        self.assertIn("DAMAGED: its formatted text cannot be read", out)

    def test_what_was_pasted_from_another_program_is_no_message(self):
        """Such an object lies in the same place as a message that was attached, but holds the parts of its own program."""
        sheet = (ROOT / "skills" / "beast-read" / "evals" / "the-total-that-does-not-add-up" / "files" / "shipments.xlsx").read_bytes()
        about = {"\x01CompObj": b"x" * 100, "\x01Ole": b"y" * 20}
        inner = outlook({"0037": "Old offer", "1000": "The price was 80 EUR."}, top=False)
        _, shown, report = self.read("a.msg", compound(outlook({**self.HEAD, "1000": "See below."}, files=[
            ("Old sheet", {**about, "Workbook": b"\x09\x08\x10\0" * 500}), ("New sheet", {**about, "Package": sheet}), ("Old offer", inner)])), "--max-chars", "90000")
        self.assertIn("- Old sheet (application/octet-stream, 2 KB): not read: ", shown)
        self.assertRegex(shown, r"- New sheet \(application/octet-stream, [\d.]+ KB\): read\n- Old offer \(message/rfc822, \d+ bytes\): read\n")
        self.assertIn('## Sheet "Shipments"', shown)
        self.assertIn("The price was 80 EUR.", shown)
        self.assertNotIn("MIME-Version", shown)
        self.assertRegex(report, r"Attachments that were not read: 1\. Old sheet \(application/octet-stream, 2 KB\): it is neither text")

    def test_an_attached_message_is_read_whatever_its_subject_ends_with(self):
        inner = outlook({"0037": "Emailing: Invoice.pdf", "1000": "It is 80 EUR."}, top=False)
        data = compound(outlook({**self.HEAD, "1000": "See below."}, files=[("Emailing: Invoice.pdf", inner), ("Invoice.pdf", b"no PDF at all")]))
        _, shown, report = self.read("a.msg", data)
        self.assertIn("### Emailing: Invoice.pdf\n\nSubject: Emailing: Invoice.pdf\n\nIt is 80 EUR.", shown)
        self.assertIn("Attachments that were not read: 1. Invoice.pdf (application/octet-stream, 13 bytes): it is no PDF", report)
        self.assertIn("It is 80 EUR.", self.read("a.msg", data, "--member", "Emailing: Invoice.pdf")[1])

    def test_attachments_that_all_name_one_content_are_refused_and_messages_inside_messages_are_not(self):
        data = bytearray(compound(outlook({"1000": "Hello"}, files=[("0.bin", bytes(range(256)) * 400), *((f"{n}.bin", b"x") for n in range(1, 60))])))
        rows = [m.start() for m in re.finditer(re.escape("__substg1.0_37010102".encode("utf-16-le")), data)]
        for at in rows[1:]:
            data[at + 116:at + 128] = data[rows[0] + 116:rows[0] + 128]
        self.assertIn("NOT READ: a.msg: its parts lie on top of each other", self.read("a.msg", bytes(data), code=1)[0])
        inner = outlook({"0037": "12", "1000": "Text 12."}, top=False)
        for n in range(11, 0, -1):
            inner = outlook({"0037": str(n), "1000": f"Text {n}."}, files=[(str(n + 1), inner)], top=False)
        _, shown, report = self.read("b.msg", compound(outlook({"1000": "Hello"}, files=[("1", inner)])))
        self.assertIn("Text 3.", shown)
        self.assertIn("4 (message/rfc822, ", report)
        self.assertIn("): too deep", report)

    def test_a_meeting_says_what_is_missing_and_odd_heads_do_not_stop_it(self):
        _, shown, report = self.read("a.msg", compound(outlook({"0037": "Yard\r\nBcc: x@example.com", "0C1A": "/O=ORG/CN=<MIRA>;(", "0E04": "a@@b; <", "001A": "IPM.Schedule.Meeting.Request", "1000": "See you."})))
        self.assertIn("Subject: Yard Bcc: x@example.com\n", shown)
        self.assertIn("Fields that only Outlook shows, such as the time and place of a meeting: 1. IPM.Schedule.Meeting.Request", report)
        self.assertIn("(no sender, date or subject)\n\nHello", self.read("a.msg", compound(outlook({"1000": "Hello"})))[1])
        self.assertIn("To: time2talk", self.read("a.msg", compound(outlook({"0E04": "time2talk@\u6f6e\u6c69\u6e65\ue5a6\ub98e\u71a4", "1000": "Hello"})))[1])  # The library breaks this one in two


class Books(Case):
    def book(self, spine="b a", more=None, items=""):
        page = lambda title, words: f'<?xml version="1.0"?><!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml"><head><title>x</title></head><body><h1>{title}</h1><p>{words}</p></body></html>'
        plan = ('<package xmlns="http://www.idpf.org/2007/opf"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>The Yard</dc:title><dc:creator>Mira Voss</dc:creator></metadata><manifest>'
                '<item id="a" href="text/z.xhtml"/><item id="b" href="text/one%20two.xhtml"/><item id="n" href="nav.xhtml" properties="nav"/>' + items + "</manifest><spine>" + "".join(f'<itemref idref="{x}"/>' for x in spine.split()) + "</spine></package>")
        files = {"mimetype": "application/epub+zip", "META-INF/container.xml": '<container xmlns="urn:x"><rootfiles><rootfile full-path="OPS/plan.opf"/></rootfiles></container>', "OPS/plan.opf": plan,
                 "OPS/text/z.xhtml": page("Second", "Then it rained."), "OPS/text/one two.xhtml": page("First", "A gate."), "OPS/nav.xhtml": page("Contents", "1, 2"), "OPS/text/lost.xhtml": page("Lost", "Nobody lists me."), "OPS/look.css": "p {}", **(more or {})}
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for name, data in files.items():
                z.writestr(name, data)
        return out.getvalue()

    def test_chapters_come_in_the_order_of_reading(self):
        out, shown, report = self.read("a.epub", self.book("b a gone", items='<item id="gone" href="text/gone.xhtml"/>'))
        self.assertIn("a.epub: EPUB book, ", out)
        self.assertIn(", title: The Yard, by Mira Voss, 3 chapter files", out)
        self.assertEqual(shown, "# First\n\nA gate.\n\n# Second\n\nThen it rained.")
        self.assertIn("Chapters that the file names but does not hold: 1. OPS/text/gone.xhtml", report)
        self.assertIn("Pages that are in no chapter: 1. OPS/text/lost.xhtml", report)
        self.assertEqual(self.read("a.epub", self.book(), "--member", "z.xhtml")[1], "# Second\n\nThen it rained.")
        self.assertIn('Go on with: --member "OPS/text/one two.xhtml"', self.read("a.epub", self.book(more={"OPS/text/one two.xhtml": "<html><body><h1>First</h1>" + "<p>A gate.</p>" * 90 + "</body></html>"}), "--max-chars", "500")[0])

    def test_a_chapter_that_is_named_many_times_is_read_once(self):
        """The order of a small book can name one long chapter 20,000 times, also in capital letters."""
        long = "<html><body><h1>Second</h1>" + "<p>Then it rained.</p>" * 300 + "</body></html>"
        start = time.time()
        out, shown, _ = self.read("a.epub", self.book("b " + "a c " * 10_000 + "b", {"OPS/text/z.xhtml": long}, '<item id="c" href="TEXT/Z.xhtml#two"/>'), "--full")
        self.assertIn(", 2 chapter files", out)
        self.assertEqual((shown.count("# First"), shown.count("# Second")), (1, 1))
        pages = {f"OPS/extra{n}.html": "x" for n in range(3000)}
        items = "".join(f'<item id="x{n}" href="extra{n}.html"/>' for n in range(3000))
        self.assertIn("Pages that are in no chapter: 3002. ", self.read("a.epub", self.book("a", pages, items))[0])
        self.assertLess(time.time() - start, 10)

    def test_a_book_that_is_too_large_is_read_as_far_as_it_may_and_says_so(self):
        with unittest.mock.patch.object(read, "ALL", 300):
            _, shown, report = self.read("a.epub", self.book("a b n"))
        self.assertEqual(shown, "# Second\n\nThen it rained.")
        self.assertIn("Chapters that were not opened, because the book is large: 2\n  - OPS/text/one two.xhtml\n  - OPS/nav.xhtml", report)

    def test_a_locked_book_and_one_without_an_order(self):
        locked = '<encryption xmlns="urn:x" xmlns:e="urn:e"><e:EncryptedData><e:CipherData><e:CipherReference URI="OPS/text/z.xhtml"/></e:CipherData></e:EncryptedData></encryption>'
        self.assertIn("its chapters are locked by a copy protection", self.read("a.epub", self.book(more={"META-INF/encryption.xml": locked}), code=1)[0])
        self.assertIn("First", self.read("a.epub", self.book(more={"META-INF/encryption.xml": locked.replace("text/z.xhtml", "font.otf")}))[1])
        self.assertIn("| OPS/look.css |", self.read("a.epub", self.book(""))[1])


if __name__ == "__main__":
    unittest.main()
