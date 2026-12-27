"""beast-draw: the script lays out what the text says, nothing overlaps or is lost, and the checker finds faults in any drawing."""
import argparse
import contextlib
import importlib
import io
import os
import random
import re
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "beast-draw"
SCRIPT = SKILL / "scripts" / "draw.py"
sys.path.insert(0, str(SCRIPT.parent))
read, paint, check, command = (importlib.import_module(n) for n in ("draw_read", "draw_paint", "draw_check", "draw"))
sys.path.pop(0)

ORDER = """type: architecture
title: Order service
Web shop, Mobile app -> API gateway: HTTPS
API gateway -> Order service: orders
Order service -> Orders database [database]
Order service -> Queue order-created [queue]
Queue order-created -> Invoice worker
Invoice worker -> Payment provider [external]
group Our network: API gateway, Order service, Orders database, Queue order-created, Invoice worker
"""
CLAIM = """type: flow
title: Damage claim
arrives = Claim arrives by e-mail or phone
records = Clerk records the claim and asks for photos of the closed carton
photos = Are the photos complete and readable? {decision}
again = Ask the customer again
note = Was the damage written on the delivery note before the driver left? {decision}
carrier = Carrier pays, send the claim to the carrier
quality = Quality team compares the photos with the packing instructions (Verpackungsvorschriftenprüfung)
packing = Was the packing right? {decision}
arrives -> records -> photos
photos -> again: no
again -> records: at most three times
photos -> note: yes
note -> carrier: yes
note -> quality: no
quality -> packing
packing -> Reject the claim with an explanation: yes
packing -> We pay, create a credit note: no
We pay, create a credit note = We pay, create a credit note
""".replace("We pay, create a credit note = We pay, create a credit note\n", "").replace("We pay, create a credit note", '"We pay, create a credit note"')
PLATFORM = """type: architecture
title: Integration platform
group Sources: Web shop, Mobile app, Partner EDI (AS2), Store tills, Supplier portal
group Entry: API gateway, File drop (SFTP), Event broker
group Processing: Order validation and enrichment service, Stock reservation, Price calculation (tier and customer specific), Customer master data match, Dead letter store, Retry scheduler
group Targets: ERP, Warehouse system, Data platform, Finance ledger
Web shop, Mobile app, Supplier portal -> API gateway
Partner EDI (AS2), Store tills -> File drop (SFTP)
API gateway, File drop (SFTP) -> Event broker
Event broker -> Order validation and enrichment service
Order validation and enrichment service <-> Customer master data match
Order validation and enrichment service -> Price calculation (tier and customer specific) -> Stock reservation
Stock reservation -> ERP, Warehouse system
ERP -> Finance ledger, Data platform
Warehouse system -> Data platform
Order validation and enrichment service -> Dead letter store: when an order fails
Dead letter store -> Retry scheduler
Retry scheduler -> Event broker: every 15 minutes
Warehouse system -> Web shop: stock level update
"""
REFUND = """type: sequence
title: Refund
numbers: yes
Customer -> Shop: ask for a refund
Shop -> Shop: check that the order is younger than 30 days
Shop -> Payment provider: create refund (order id, amount)
Payment provider --> Shop: accepted, reference number
... about two days later
loop until the bank answers, but at most five times within one minute
  Payment provider -> Shop: refund settled
end
note Shop: closed on Sundays
Shop -> Bookkeeping: post credit note
"""
MODEL = """type: data
title: Orders
customer (id PK, name, vat_number, created_at)
order (id PK, customer_id FK -> customer.id, ordered_on, status)
order_line (id PK, order_id FK -> order.id, article_id FK -> article.id, quantity, unit_price)
article (id PK, name, ean, replaced_by FK -> article.id)
order_line.order_id -> order.id: one or more to one
"""
STATES = "type: state\ntitle: Order\n[*] -> New\nNew -> Paid: payment received\nNew -> Cancelled: customer cancels\nPaid -> Paid: price corrected\nPaid -> Shipped\nShipped -> [*]\nCancelled -> [*]\n"
TREE = "type: tree\ntitle: Operations\nHead of operations\n  Warehouse\n    Inbound\n    Returns\n  Transport\n    Own vans\n    Returns\n"
TIMES = "type: timeline\ntitle: Road to the new carrier\nMarch 2026: Contract signed | after three offers\nApril 2026: Pilot in Dresden\nJune 2026: All depots switched\n"
OFFERS = "type: table\ntitle: Which carrier\n| | Tansy Freight * | Own vans |\n|---|---|---|\n| Price per pallet | 41.00 | 63.10 |\n| Pickup before noon | yes | no |\n"
SHOP = """type: gantt
title: New shop in Leeds
group Building
Paint the hall: 2026-03-02 to 2026-03-06
Order chairs [main]: 2026-03-04, 5 working days
Fit the kitchen | with the gas check: 2026-03-09 to 2026-03-24
group Opening
Hire staff: after Order chairs, 2 weeks
Opening: 2026-04-03
"""
CHOICES = """type: quadrant
title: What to do first
x: little work -> much work
y: small use -> great use
top left: Do first [main]
top right: Plan
New price list: little work, great use
New website | in three languages: much work, great use
New logo: 80, 20
Tidy the archive: 12, 34
"""
VISITS = "type: funnel\ntitle: From visit to order\nVisitors: 12,000\nBasket | at least one article: 3,400\nCheckout: 1,250\nPaid [main]: 980\n"
RANKS = "type: pyramid\ntitle: Who decides\nOwner | final word\nHead of sales | up to 20 percent\nEverybody at the till: up to 5 percent\n"
OFFER = """type: venn
title: Where the offer fits
a = Customers want it | asked for in 40 calls
b = We can build it
c = It pays
a + b: Hobby
b + c: Nobody calls
a + b + c [main]: Our offer
"""
OFFICE = {"shop": SHOP, "choices": CHOICES, "visits": VISITS, "ranks": RANKS, "offer": OFFER}
KINDS = {"order": ORDER, "claim": CLAIM, "platform": PLATFORM, "refund": REFUND, "model": MODEL, "states": STATES, "tree": TREE, "times": TIMES, "offers": OFFERS, **OFFICE}


def draw(text, theme="auto", accent="#2f5fd0"):
    """The drawing, the SVG and what the checker says about it."""
    d = read.read(text)
    svg, w, h, plan = paint.paint(d, theme, accent)
    seen = check.Picture(svg)
    return d, svg, plan, seen.faults + check.compare(d, seen)


# What the program wrote for "A -> B" with --theme light before 4.0.0 came out
OLDER = """<svg xmlns="http://www.w3.org/2000/svg" id="d9ce74ff6" width="196" height="204" viewBox="0 0 196 204" role="img" aria-labelledby="d9ce74ff6-t d9ce74ff6-d" font-family="system-ui, -apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif" font-size="14">
<title id="d9ce74ff6-t">Drawing</title>
<desc id="d9ce74ff6-d">2 boxes, 1 connections. A to B.</desc>
<rect width="196" height="204" class="paper" fill="#ffffff"/>
<g transform="translate(0 32)">
<g transform="translate(32 0)">
<path d="M66 44L66 92" class="line" fill="none" stroke="#66758a" stroke-width="1.5"/>
<path d="M66 96L61.8 87L70.2 87z" class="head" fill="#66758a"/>
<rect x="0" y="0" width="132" height="44" rx="8" class="box" fill="#ffffff" stroke="#98a5b6" stroke-width="1.25"/>
<text x="66" y="26.8" class="ink" fill="#1b2330" text-anchor="middle">A</text>
<rect x="0" y="96" width="132" height="44" rx="8" class="box" fill="#ffffff" stroke="#98a5b6" stroke-width="1.25"/>
<text x="66" y="122.8" class="ink" fill="#1b2330" text-anchor="middle">B</text>
</g>
</g>
</svg>
"""


class Files(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.here = Path(temp.name).resolve() / "my drawings é"
        self.here.mkdir()

    def write(self, name, text):
        path = self.here / name
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path

    def run_it(self, *args, code=0, data=None, env=None):
        env = {**os.environ, "HOME": str(self.here), "USERPROFILE": str(self.here), "PYTHONDONTWRITEBYTECODE": "1", **(env or {})}
        r = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], cwd=self.here, env=env, capture_output=True, input=data.encode("utf-8") if data else b"",
                           timeout=100)
        out = (r.stdout + r.stderr).decode("utf-8")
        self.assertNotIn("Traceback", out)
        self.assertEqual(r.returncode, code, out)
        return out


class Make(Files):
    def test_every_kind_is_drawn_and_passes_its_own_check(self):
        for name, text in KINDS.items():
            for theme in ("auto",) if name in ("claim", "platform") else ("auto", "light", "dark"):
                with self.subTest(name, theme=theme):
                    self.assertEqual(draw(text, theme)[3], [])

    def test_boxes_connections_and_groups_are_counted_back(self):
        self.write("a.txt", PLATFORM)
        out = self.run_it("make", "a.txt", "--out", "a.svg")
        self.assertIn("18 boxes, 20 connections (1 both ways), 4 groups", out)
        self.assertIn("18 boxes are many for one picture", out)
        self.assertIn("No fault found, and it says what the text says", self.run_it("check", "a.svg", "--spec", "a.txt"))
        self.assertEqual(sorted(p.name for p in self.here.iterdir()), ["a.svg", "a.txt"])

    def test_a_timeline_says_when_its_distances_hide_the_time(self):
        self.write("a.txt", "type: timeline\n1 January 2026: Start\n3 January 2026: First order\n1 December 2026: Sold\n")
        self.assertIn("equal distances, but between 2 and 3", self.run_it("make", "a.txt", "--out", "a.svg"))
        for dates in (TIMES, "type: timeline\nfirst: x\nthen: y\nlast: z\n"):
            self.write("b.txt", dates)
            self.assertNotIn("equal distances", self.run_it("make", "b.txt", "--out", "b.svg"))

    def test_lines_do_not_cross_where_they_need_not(self):
        for text in (ORDER, CLAIM, PLATFORM, PLATFORM + "direction: right\n", STATES):
            self.assertEqual(draw(text)[2].crossings, 0)

    def test_the_same_text_gives_the_same_file(self):
        self.assertEqual(draw(CLAIM)[1], draw(CLAIM)[1])

    def test_width_height_title_and_description_are_there(self):
        svg = ET.fromstring(draw(ORDER)[1])
        w, h = float(svg.get("width")), float(svg.get("height"))
        self.assertEqual(svg.get("viewBox"), f"0 0 {w:.0f} {h:.0f}")
        title, about = svg[0], svg[1]
        self.assertEqual(title.text, "Order service")
        self.assertIn("API gateway to Order service: orders", about.text)
        self.assertEqual(svg.get("aria-labelledby"), f"{title.get('id')} {about.get('id')}")

    def test_nothing_is_loaded_and_no_script_runs(self):
        for text in (ORDER, REFUND, MODEL, STATES, TREE, TIMES, OFFERS, *OFFICE.values()):
            self.assertNotRegex(draw(text)[1].replace("http://www.w3.org/2000/svg", ""), r"(?i)https?:|@import|@font-face|<script|<image|href=| on\w+=")

    def test_two_drawings_on_one_page_do_not_disturb_each_other(self):
        ids = []
        for text in (ORDER, CLAIM):
            svg = draw(text)[1]
            name = re.search(r'id="(d[0-9a-f]{8})"', svg).group(1)
            self.assertFalse([i for i in re.findall(r'id="([^"]+)"', svg) if not i.startswith(name)])
            rules = re.search(r"dark\)\{(.*)\}</style>", svg).group(1)
            self.assertFalse([r for r in re.findall(r"([^{}]+)\{", rules) if not r.startswith(f"#{name} ")])
            ids.append(name)
        self.assertNotEqual(*ids)

    def test_every_text_can_be_read_in_light_and_dark_whatever_the_accent(self):
        for accent in ("#2f5fd0", "#ffee00", "#000000", "#ffffff", "#7a7a7a", "#ff0000"):
            for mode in (False, True):
                c = paint.palette(accent, mode)
                for ink, under in (("ink", "paper"), ("ink", "box"), ("ink", "tint"), ("ink", "frame"), ("soft", "paper"), ("soft", "frame"), ("soft", "tint"),
                                   ("accent", "box"), ("accent", "frame"),
                                   ("accent", "tint"), ("on", "accent")):
                    self.assertGreaterEqual(paint.contrast(c[ink], c[under]), 4.5, (accent, mode, ink, under))
                for line, under in (("line", "paper"), ("edge", "paper"), ("edge", "box"), ("edge", "frame"), ("rim", "paper")):  # Paler outlines vanish in print
                    self.assertGreaterEqual(paint.contrast(c[line], c[under]), 3, (accent, mode, line, under))

    def test_a_label_longer_than_a_box_is_wrapped_and_never_cut(self):
        word = "Verpackungsvorschriftenprüfung"
        long = "x" * 90
        d, svg, _, faults = draw(f"type: flow\n{word} -> {long}: {word} {word}\n")
        self.assertEqual(faults, [])
        text = re.sub(r"<[^>]+>|\s", "", svg.split("</desc>")[1])
        self.assertIn(word, text)
        self.assertIn(long, text)
        self.assertGreaterEqual(min(float(x) for x in re.findall(r'font-size="([\d.]+)"', svg)), 12)

    def test_wide_scripts_and_right_to_left_text_fit(self):
        _, svg, _, faults = draw("type: flow\n注文サービスの検証と在庫引当の確認 -> خدمة الطلبات 42: تم\nخدمة الطلبات 42 -> வாடிக்கையாளர் சேவை\n🚚 Versand -> ✓ done ≥ 5\n")
        self.assertEqual(faults, [])
        self.assertIn('direction="rtl"', svg)
        self.assertIn("Noto Sans CJK", svg)

    def test_a_picture_that_is_wrong_is_not_written(self):
        order = argparse.Namespace(spec=str(self.write("a.txt", CLAIM)), out=str(self.here / "a.svg"), theme="auto", accent="#2f5fd0", html=False)
        said, real = io.StringIO(), paint.wrap
        paint.wrap = lambda text, limit, *more: real(text, limit * 1.6, *more)      # the script now believes that long lines fit
        try:
            with contextlib.redirect_stdout(said):
                self.assertEqual(command.cmd_make(order), 1)
        finally:
            paint.wrap = real
        self.assertIn("Not written, because the drawing failed its own check", said.getvalue())
        self.assertIn("text wider than its box", said.getvalue())
        self.assertFalse((self.here / "a.svg").exists())

    def test_a_file_that_someone_else_made_is_not_overwritten(self):
        self.write("a.txt", STATES)
        self.write("logo.svg", CLEAN)
        self.assertIn("was not made by this script", self.run_it("make", "a.txt", "--out", "logo.svg", code=1))
        self.assertEqual((self.here / "logo.svg").read_text(encoding="utf-8"), CLEAN)
        self.run_it("make", "a.txt", "--out", "mine.svg")
        self.run_it("make", "a.txt", "--out", "mine.svg", "--theme", "dark")
        self.assertNotIn("prefers-color-scheme", (self.here / "mine.svg").read_text(encoding="utf-8"))

    def test_a_page_of_somebody_else_that_holds_one_of_its_drawings_is_not_overwritten(self):
        self.write("a.txt", STATES)
        self.run_it("make", "a.txt", "--out", "first.svg")
        self.run_it("make", "a.txt", "--out", "own.html", "--html")
        first, own = ((self.here / name).read_text(encoding="utf-8") for name in ("first.svg", "own.html"))
        added = lambda text, more: text.replace("</svg>", more + "</svg>")
        for name, text in {"inside.svg": added(first, '<text x="9" y="9">Night shift: 415</text>'), "remark.html": added(own, "<!-- Night shift: 415 -->"), "titled.html": own.replace("<title>", "<title>Mine: ", 1),
                           "coloured.svg": first.replace('fill="none"', 'fill="red"'), "handbook.html": f"<html><body><h1>Handbook</h1>{first}<h2>Emergency</h2><p>Night shift: 415</p></body></html>", "notes.md": f"{first}\nNight shift: 415\n",
                           "two.html": f"{first}<p>Night shift: 415</p>{first}", "added.html": own.replace("</body>", "<p>Night shift: 415</p></body>")}.items():
            with self.subTest(name):
                self.write(name, text)
                self.assertIn("exists and was not made by this script, or holds more", self.run_it("make", "a.txt", "--out", name, "--html", code=1))
                self.assertEqual((self.here / name).read_text(encoding="utf-8"), text)
        self.write("windows.svg", first.replace("\n", "\r\n"))      # its own drawings can be made again, also in the other form and with other line ends
        self.write("older.svg", OLDER)
        for name in ("windows.svg", "own.html", "first.svg", "older.svg"):
            self.run_it("make", "a.txt", "--out", name)
            self.run_it("make", "a.txt", "--out", name, "--html", "--theme", "dark")

    def test_a_write_protected_drawing_is_not_replaced(self):
        self.write("a.txt", STATES)
        self.run_it("make", "a.txt", "--out", "a.svg")
        before = (self.here / "a.svg").read_bytes()
        order = argparse.Namespace(spec=str(self.here / "a.txt"), out=str(self.here / "a.svg"), theme="dark", accent="#2f5fd0", html=False)
        with mock.patch.object(command.os, "access", lambda path, mode: False), self.assertRaisesRegex(SystemExit, "write-protected"):      # root may write everywhere
            command.cmd_make(order)
        self.assertEqual((self.here / "a.svg").read_bytes(), before)

    def test_a_line_that_can_be_read_in_two_ways_is_named_and_quotes_settle_it(self):
        self.write("a.txt", "type: flow\nStep 1: collect -> Step 2: check\nStep 2: check -> Step 3: pack\n")
        out = self.run_it("make", "a.txt", "--out", "a.svg")
        self.assertIn("3 boxes, 2 connections", out)
        self.assertIn("- line 3 was read like this: 'Step 3: pack' is one name", out)
        out = self.run_it("check", "a.svg", "--spec", "a.txt", code=3)
        self.assertIn("it says what the text says, as far as the text is clear", out)
        self.assertIn("CAN BE READ IN TWO WAYS (1)", out)
        self.write("b.txt", 'type: flow\nStep 1: collect -> Step 2: check\nStep 2: check -> "Step 3: pack"\n')
        self.assertNotIn("TWO WAYS", self.run_it("check", "a.svg", "--spec", "b.txt"))
        self.write("b.txt", 'type: flow\nStep 1: collect -> Step 2: check\nStep 2: check -> "Step 3": pack\n')
        self.assertNotIn("TWO WAYS", self.run_it("check", "a.svg", "--spec", "b.txt", code=1))      # the other meaning, so the picture is wrong

    def test_a_web_page_holds_the_same_drawing(self):
        self.write("a.txt", ORDER)
        self.run_it("make", "a.txt", "--out", "a.html", "--html")
        self.assertIn("<title>Order service</title>", (self.here / "a.html").read_text(encoding="utf-8"))
        self.assertIn("No fault found, and it says", self.run_it("check", "a.html", "--spec", "a.txt"))

    def test_an_emoji_on_a_windows_console(self):
        self.write("a.txt", "type: flow\n🚚 Truck → Dépôt № 4\n")
        out = self.run_it("make", "a.txt", "--out", "a.svg", env={"PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"})
        self.assertIn("2 boxes", out)
        self.assertIn("🚚 Truck", self.run_it("check", "a.svg", "--spec", "b.txt" if self.write("b.txt", "type: flow\nA -> B\n") else "", code=1,
                                             env={"PYTHONIOENCODING": "cp1252"}))

    def test_the_way_to_a_png_is_named_but_nothing_is_started(self):
        self.write("a.txt", STATES)
        tools = self.here / "tools"
        tools.mkdir()
        fake = tools / ("rsvg-convert.bat" if os.name == "nt" else "rsvg-convert")
        fake.write_text("@echo started\n" if os.name == "nt" else f"#!/bin/sh\ntouch '{self.here}/started'\n", encoding="utf-8")
        fake.chmod(0o755)
        out = self.run_it("make", "a.txt", "--out", "a.svg", env={"PATH": str(tools)})
        self.assertIn(".png", out)
        self.assertFalse((self.here / "started").exists())

    def test_random_drawings_hold_together(self):
        words = "order claim shop bank queue ledger customer photo carton driver stock price Verpackungsvorschriftenprüfung scheduler warehouse".split()
        for seed in range(16):
            r = random.Random(seed)
            n = r.randint(2, 9)
            say = lambda most: " ".join(r.choice(words) for _ in range(r.randint(1, most)))
            text = "type: flow\n" + "".join(f"b{i} = {say(5)} {i}{r.choice(['', '', '', ' {decision}', ' [queue]', ' [round]', ' [database]'])}\n" for i in range(n))
            text += "".join(f"b{r.randrange(n)} {r.choice(['->', '->', '-->', '<->'])} b{r.randrange(n)}{r.choice(['', ': ' + say(3)])}\n"
                            for _ in range(r.randint(1, 2 * n)))
            if n > 4 and seed % 2:
                text += "group First part: b0, b1\ngroup Second: b2, b3\n"
            self.assertEqual(draw(text)[3], [], text)


def links(text, *head):
    """(the connections as (from, to, words), whether a line was called unclear) for a text."""
    d = read.read("\n".join((*head, "") if head else ("type: flow", "")) + text)
    return [(d.boxes[x.a].name, d.boxes[x.b].name, x.text) for x in d.links], bool(d.unsure)


class Reading(unittest.TestCase):
    def test_a_comma_in_the_small_line_makes_no_new_box(self):
        d = read.read("type: architecture\nAPI gateway | sign-in, limits -> Order service\n")
        self.assertEqual([(b.name, b.more) for b in d.boxes.values()], [("API gateway", ["sign-in, limits"]), ("Order service", [])])
        self.assertTrue(d.unsure)
        for text in ('"API gateway | sign-in, limits" -> Order service\n', 'API gateway | "sign-in, limits" -> Order service\n', "gw = API gateway | sign-in, limits\ngw -> Order service\n"):
            d = read.read("type: architecture\n" + text)
            self.assertEqual(([(b.name, b.more) for b in d.boxes.values()], d.unsure), ([("API gateway", ["sign-in, limits"]), ("Order service", [])], {}), text)
        self.assertEqual(links("Web shop | React, Mobile app -> API\nMobile app -> Push\n")[0][:2], [("Web shop", "API", ""), ("Mobile app", "API", "")])

    def test_a_name_with_a_colon_is_not_cut_where_the_text_shows_that_it_is_a_name(self):
        steps = [("Step 1: collect", "Step 2: check", ""), ("Step 2: check", "Step 3: pack", ""), ("Step 3: pack", "Step 4: send", "")]
        self.assertEqual(links("Step 1: collect -> Step 2: check\nStep 2: check -> Step 3: pack\nStep 3: pack -> Step 4: send\n"), (steps, True))
        self.assertEqual(links("Step 1: collect -> Step 2: check -> Step 3: pack -> Step 4: send\n"), (steps, True))
        self.assertEqual(links("Collect: orders -> Check: price\nCheck: price -> Ship\n"), ([("Collect: orders", "Check: price", ""), ("Check: price", "Ship", "")], False))

    def test_times_addresses_and_ports_are_not_cut_at_their_colon(self):
        for text, wanted in {"12:00 speech -> 17:00 doors close": ("12:00 speech", "17:00 doors close", ""), "Door -> Meeting 10:30: talk": ("Door", "Meeting 10:30", "talk"),
                             "Web shop -> https://api.bank.example:8443/v1: card payments": ("Web shop", "https://api.bank.example:8443/v1", "card payments"),
                             "Web shop -> localhost:8080": ("Web shop", "localhost:8080", ""), "Cart -> Order::create: new order": ("Cart", "Order::create", "new order"),
                             "Bus -> Stop: 17:00": ("Bus", "Stop", "17:00")}.items():
            self.assertEqual(links(text + "\n"), ([wanted], False), text)
        self.assertEqual(links("Paid? -> Ship:yes\nPaid? -> Wait:no\n"), ([("Paid?", "Ship", "yes"), ("Paid?", "Wait", "no")], False))
        self.assertEqual(links("Cart -> Order:new\n"), ([("Cart", "Order", "new")], True))

    def test_an_arrow_in_the_words_of_a_connection_makes_no_box(self):
        text = "Order service -> Mail service: status new -> paid\nMail service -> Customer\n"
        self.assertEqual(links(text), ([("Order service", "Mail service", "status new -> paid"), ("Mail service", "Customer", "")], True))
        self.assertEqual(links(text.replace("status new -> paid", '"status new -> paid"')), ([("Order service", "Mail service", "status new -> paid"), ("Mail service", "Customer", "")], False))
        self.assertEqual(links("Bank -> Shop: status new -> paid\nShop -> Bank: ok\n", "type: sequence")[0], [("Bank", "Shop", "status new -> paid"), ("Shop", "Bank", "ok")])
        self.assertEqual(links("Shop -> API: HTTPS -> Store: SQL\nAPI -> Log\nStore -> Backup\n")[0][:2], [("Shop", "API", "HTTPS"), ("API", "Store", "SQL")])
        self.assertEqual(links("Order -> Check: stock and price -> Ship\n"), ([("Order", "Check: stock and price", ""), ("Check: stock and price", "Ship", "")], True))

    def test_a_number_belongs_to_a_name_that_is_used_with_it(self):
        self.assertEqual(links("1. Reminder -> 2. Reminder: after 14 days\n2. Reminder -> Court\n")[0], [("1. Reminder", "2. Reminder", "after 14 days"), ("2. Reminder", "Court", "")])
        self.assertEqual(links("1. Order -> Check\n2. Check -> Ship\n")[0], [("Order", "Check", ""), ("Check", "Ship", "")])

    def test_paths_addresses_and_numbers_of_issues_stay_as_they_are(self):
        for name in ("C:\\new\\orders", "\\\\server\\news", "//server/in", "https://x.example/a?x=1&region=eu&copy=2"):
            self.assertEqual(links(f"{name} -> Import: closes #42; later\n"), ([(name, "Import", "closes #42; later")], False))

    def test_a_participant_whose_name_begins_with_note_can_send_a_message(self):
        self.assertEqual(links("Note service -> Shop: saved\nnote Shop: closed on Sundays\n", "type: sequence")[0], [("Note service", "Shop", "saved")])

    def test_a_colon_in_the_name_of_a_group(self):
        d = read.read("type: flow\nA -> B\ngroup Phase 1: intake: A, B\n")
        self.assertEqual((d.groups[0][0], sorted(d.boxes), d.unsure), ("Phase 1: intake", ["A", "B"], {}))

    def test_a_time_from_one_date_to_another_stays_whole(self):
        for line, wanted, unsure in (("March - May 2026: Clearing the site", ("March - May 2026", "Clearing the site"), False), ("10:00 \u2013 12:00: Talks", ("10:00 \u2013 12:00", "Talks"), False),
                                     ("3 May - kick-off: all teams", ("3 May", "kick-off: all teams"), False), ("March 2026 - 3 depots switched: north, south", ("March 2026", "3 depots switched: north, south"), False),
                                     ("March 2026: Contract - signed", ("March 2026", "Contract - signed"), False), ("12:00 - 13:00 Lunch", ("12:00", "13:00 Lunch"), True),
                                     ("M\u00e4rz - Mai 2026: R\u00e4umung", ("M\u00e4rz - Mai 2026", "R\u00e4umung"), False), ("Umzug - 3 Autos: Miete", ("Umzug", "3 Autos: Miete"), True), ("2025 - Umzug 2026: Miete", ("2025", "Umzug 2026: Miete"), True), ('"M\u00e4rz - Mai 2026": R\u00e4umung', ("M\u00e4rz - Mai 2026", "R\u00e4umung"), False)):
            d = read.read(f"type: timeline\n- {line}\n")
            self.assertEqual((d.events[0][:2], bool(d.unsure)), (wanted, unsure), line)

    def test_an_empty_corner_or_last_cell_keeps_the_columns_in_place(self):
        d = read.read("type: table\n|| Basic | Pro |\n|---|---|---|\n| Price | 10 | 20 |\n| Phone | yes ||\n")
        self.assertEqual((d.rows, d.unsure), ([["", "Basic", "Pro"], ["Price", "10", "20"], ["Phone", "yes", ""]], {}))
        self.assertEqual(list(read.read("type: table\n| Basic | Pro |\n| Price | 10 | 20 |\n").unsure), [3])

    def test_norway_and_norwegian_are_no_crosses(self):
        for rows, crosses in (([["Country", "Code", "EU"], ["Sweden", "SE", "yes"], ["Norway", "NO", "no"]], {(2, 2)}), ([["Language", "Code"], ["Swedish", "sv"], ["Norwegian", "no"]], set()),
                              ([["Country", "Code"], ["Norway", "NO"]], set()), ([["", "A", "B"], ["Pickup", "yes", "No"], ["Returns", "\u2717", "no"]], {(1, 2), (2, 1), (2, 2)}),
                              ([["", "A", "B"], ["Pickup", "YES", "NO"]], {(1, 2)})):
            self.assertEqual({at for at, sign in paint.ticks(rows).items() if sign == "no"}, crosses, rows)
        table = "type: table\n| Country | Code | EU |\n|---|---|---|\n| Sweden | SE | yes |\n| Norway | NO | no |\n"
        self.assertIn(">NO</text>", draw(table)[1])

    def test_the_forgiving_form(self):
        d = read.read('gw -> "Price, tax": hello\ngw = API gateway | sign-in [main]\n1. Step 1: do X → step  2\nStep 2 <- gw\ngw <-> Queue: a: b\n')
        self.assertEqual([(d.boxes[x.a].name, d.boxes[x.b].name, x.text, all(x.heads)) for x in d.links],
                         [("API gateway", "Price, tax", "hello", False), ("Step 1: do X", "step 2", "", False), ("API gateway", "step 2", "", False),
                          ("API gateway", "Queue", "a: b", True)])
        self.assertEqual((d.boxes["gw"].more, d.boxes["gw"].main), (["sign-in"], True))
        self.assertIn("no type was given", d.notes[0])

    def test_a_small_line_a_mark_and_the_words_at_an_arrow_stay_apart(self):
        for line in ("A -> B | small [database]: words", "A -> B [database] | small: words"):
            for more in ("", "\nB -> C", "\nC -> B"):
                with self.subTest(line + more):
                    d = read.read(f"type: flow\n{line}{more}\n")
                    self.assertEqual((d.boxes["B"].name, d.boxes["B"].more, d.boxes["B"].shape, d.links[0].text), ("B", ["small"], "database", "words"))

    def test_files_of_other_programs_are_refused_by_name(self):
        for text, name in {"@startuml x\nA -> B : hi\n@enduml\n": "PlantUML", '<?xml version="1.0"?>\n<mxfile host="x"><diagram>x</diagram></mxfile>': "draw.io",
                           '{\n  "type": "excalidraw",\n  "elements": []\n}': "Excalidraw", "gitGraph LR:\n  commit\n": "gitGraph"}.items():
            with self.subTest(name), self.assertRaises(read.Trouble) as e:
                read.read(text)
            self.assertIn(name, str(e.exception))

    def test_a_question_with_two_ways_out_is_a_decision(self):
        d = read.read("type: flow\nPaid? -> Ship: yes\nPaid? -> Wait: no\nReady? -> Ship\n")
        self.assertEqual([d.boxes[k].shape for k in ("Paid?", "Ready?")], ["decision", "box"])

    def test_tables_with_brackets_or_a_colon_and_an_arrow_without_a_number(self):
        for text in ("order (id PK, customer_id FK -> customer.id)\ncustomer (id PK, name)\n", "order: id PK, customer_id FK -> customer.id\ncustomer: id PK, name\n"):
            d = read.read("type: data model\n" + text)
            self.assertEqual((sorted(d.boxes), [(x.a, x.b, x.fields, x.ends) for x in d.links]),
                             (["customer", "order"], [("order", "customer", ("customer_id", "id"), ("n", "1"))]))
        self.assertEqual(read.read("type: data\norder -> customer\n").links[0].heads, (False, True))

    def test_a_decision_tree_keeps_the_words_at_its_lines(self):
        d, _, _, faults = draw("type: decision tree\nPaid? -> Ship: yes\nPaid? -> Wait: no\n")
        self.assertEqual((d.kind, faults, [x.text for x in d.links]), ("flow", [], ["yes", "no"]))

    def test_what_cannot_be_drawn_is_refused_with_the_line(self):
        for text, why in {"type: flow\ngroup G: A, B\ngroup H: B\n": "line 3: 'B' stands in two groups", "type: flow\nA -> G\ngroup G: B\n": "line 2: 'G' is a group",
                          "type: pie\nA -> B\n": "line 1: the type 'pie' is not known",
                          "type: data\na (id PK)\na.nope -> a.id\n": "line 3: the table 'a' has no field 'nope'",
                          "type: flow\ndirection: up\nA -> B\n": "line 2: the direction 'up'", "classDiagram\nA <|-- B\n": "the kind classDiagram",
                          "pie title Pets at home\n\"Dogs\" : 3\n": "the kind pie",
                          "type: flow\nA -> B\ngroup Empty:\n": "line 3: a group is written as",
                          "type: flow\nx = One\nx = Two\n": "line 3: the short name 'x' is given twice", "title: x\n": "nothing to draw"}.items():
            with self.subTest(why), self.assertRaises(read.Trouble) as e:
                read.read(text)
            self.assertIn(why, str(e.exception))
        for text, why in {"type: tree\nA -> C\nB -> C\n": "stands under two boxes", "type: sequence\nloop x\nA -> B: y\n": "has no `end`"}.items():
            with self.subTest(why), self.assertRaises(ValueError) as e:
                draw(text)
            self.assertIn(why, str(e.exception))

    def test_mermaid_keeps_else_branches_numbers_and_names_with_a_hyphen(self):
        d = read.read("sequenceDiagram\n  autonumber\n  participant order-api as Orders\n  order-api->>+bank: pay\n  alt paid\n    bank-->>-order-api: ok\n  else refused\n    bank-xorder-api: no\n  end\n")
        self.assertTrue(d.numbers)
        self.assertEqual([x.text for x in d.links], ["pay", "ok", "no"])
        self.assertEqual([s[:3] for s in d.steps if s[0] in ("open", "else")], [("open", "alt", "paid"), ("else", "else", "refused")])
        self.assertEqual(d.boxes["order-api"].name, "Orders")

    def test_mermaid_flowchart(self):
        d = read.read("%%{init: {}}%%\nflowchart LR\n  web-app[\"Web (new) --> shop\"] -->|\"yes | no\"| ok{Paid?}\n  subgraph core [Core]\n    ok -- text --- db[(Orders<br/>EU)]\n    web-app\n  end\n  a & b -.-> ok\n  ok ==> c; c x--x d\n  style a fill:#fff\n")
        self.assertEqual([(x.a, x.b, x.text, x.dash, x.heads) for x in d.links],
                         [("web-app", "ok", "yes | no", False, (False, True)), ("ok", "db", "text", False, (False, False)), ("a", "ok", "", True, (False, True)),
                          ("b", "ok", "", True, (False, True)),
                          ("ok", "c", "", False, (False, True)), ("c", "d", "", False, (True, True))])
        self.assertEqual((d.boxes["web-app"].name, d.boxes["db"].name, d.boxes["db"].more, d.boxes["db"].shape), ("Web (new) --> shop", "Orders", ["EU"], "database"))
        self.assertEqual(sorted(k for k, _ in d.groups[0][1]), ["db", "ok", "web-app"])
        self.assertIn("1 line about colours", d.notes[0])

    def test_mermaid_tables_and_states(self):
        d = read.read("erDiagram\n  CUSTOMER ||--o{ ORDER : places\n  ORDER {\n    int id PK\n    string note \"free text\"\n  }\n")
        self.assertEqual((d.links[0].ends, d.links[0].text, d.boxes["ORDER"].fields), (("1", "0n"), "places", [["id", ["PK"], "int"], ["note", [], "string"]]))
        d = read.read("stateDiagram-v2\n  [*] --> Idle\n  state \"Being packed\" as P\n  Idle --> P : start\n  P --> [*]\n")
        self.assertEqual([b.shape for b in d.boxes.values()], ["start", "box", "box", "end"])


class Mermaid(Files):
    def test_an_arrow_in_the_words_of_a_note_makes_no_participant(self):
        d = read.read("sequenceDiagram\n  Web->>API: open Settings -> Privacy\n  Note right of API: cached -> fast\n")
        self.assertEqual(([b.name for b in d.boxes.values()], [x.text for x in d.links]), (["Web", "API"], ["open Settings -> Privacy"]))
        self.assertEqual(d.steps[-1], ("note", ["API"], "cached -> fast"))

    def test_icons_lost_messages_and_signs_with_a_semicolon(self):
        d = read.read("flowchart TD\n  C -->|Three| F[fa:fa-car Car]\n  C --x G[\"#quot;Bike#quot; & bus\"]\n")
        self.assertEqual([b.name for b in d.boxes.values()], ["C", "Car", '"Bike" & bus'])
        self.assertIn("icons are not drawn", " ".join(d.notes))
        self.assertIn("line 3: a cross or circle at the end", " ".join(d.notes))
        self.write("a.mmd", "sequenceDiagram\n  Shop->>Bank: pay &lt;5 &amp; more\n  Bank--xShop: refused #35;4\n")
        out = self.run_it("make", "a.mmd", "--out", "a.svg")
        self.assertIn("The cross means a lost message", out)
        self.assertIn("The cross means a lost message", self.run_it("check", "a.svg", "--spec", "a.mmd"))
        self.assertEqual([x.text for x in read.read((self.here / "a.mmd").read_text(encoding="utf-8")).links], ["pay <5 & more", "refused #4"])

    def test_words_for_screen_readers_make_no_box(self):
        for head, body, names in (("flowchart LR", "A --> B", ["A", "B"]), ("sequenceDiagram", "Shop->>Bank: pay", ["Shop", "Bank"]), ("stateDiagram-v2", "Idle --> Busy", ["Idle", "Busy"]), ("erDiagram", "SHOP ||--o{ ORDER : has", ["SHOP", "ORDER"])):
            d = read.read(f"{head}\n  accTitle: From shop -> bank\n  accDescr {{\n    An order that\n    waits\n  }}\n  {body}\n")
            self.assertEqual(([b.name for b in d.boxes.values()], d.skipped, d.notes), (names, [], ["not drawn: accTitle, accDescr"]))
        self.assertEqual(read.read("flowchart LR\n  accDescr {\n    never closed\n  A --> ((\n").skipped[-1], (4, "A --> (("))      # nothing is swallowed, and the lines keep their numbers

    def test_lines_that_were_not_understood_are_listed_and_nothing_is_written(self):
        self.write("a.mmd", "flowchart LR\n  A --> B\n  B --> ((\n  if B then C\n")
        out = self.run_it("make", "a.mmd", "--out", "a.svg", code=1)
        self.assertIn("line 3: B --> ((", out)
        self.assertIn("line 4: if B then C", out)
        self.assertFalse((self.here / "a.svg").exists())

    def test_a_drawing_inside_a_markdown_file(self):
        self.write("README.md", "# Shop\n\n```mermaid\ngraph TD\n  A --> B\n```\n\n```mermaid\ngraph TD\n  C --> D\n```\n")
        out = self.run_it("make", "README.md", "--out", "a.svg")
        self.assertIn("2 boxes, 1 connection", out)
        self.assertIn("holds 2 Mermaid drawings. Only the first was read, from line 3", out)


# A small drawing written by hand, with styles, variables, a marker, a diamond and an ellipse
CLEAN = """<svg xmlns="http://www.w3.org/2000/svg" id="stock" viewBox="0 0 700 360" role="img" aria-labelledby="stock-t">
<title id="stock-t">Stock round</title>
<style>
#stock { --page: #fff; --ink: #1c2330; --line: #5d6878; --fill: #eef2f7 }
@media (prefers-color-scheme: dark) { #stock { --page: #15181e; --ink: #eceff4; --line: #a3aebd; --fill: #252c36 } }
#stock .page { fill: var(--page) } #stock .box { fill: var(--fill); stroke: var(--line) }
#stock .way { fill: none; stroke: var(--line); stroke-width: 1.5; marker-end: url(#stock-tip) }
#stock text { fill: var(--ink); font: 14px sans-serif; text-anchor: middle }
</style>
<defs><marker id="stock-tip" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L8 4L0 8z"/></marker></defs>
<rect class="page" width="700" height="360"/>
<g id="stock-all">
<rect class="box" x="40" y="60" width="150" height="50" rx="6"/><text x="115" y="90">Count the stock</text>
<polygon class="box" points="330,35 420,85 330,135 240,85"/><text x="330" y="90">Enough left?</text>
<ellipse class="box" cx="560" cy="85" rx="80" ry="28"/><text x="560" y="90">Order more</text>
<rect class="box" x="305" y="260" width="50" height="26"/><text x="330" y="278">Stop</text>
<path class="way" d="M190,85H240"/><path class="way" d="M420,85H480"/><path class="way" d="M330,135V260"/>
<rect class="page" x="436" y="76" width="26" height="18"/><text x="449" y="90">no</text>
<!-- more -->
</g></svg>
"""
GRAPHVIZ = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">
<svg width="206pt" height="116pt" viewBox="0.00 0.00 206.00 116.00" xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">
<g id="graph0" class="graph" transform="scale(1 1) rotate(0) translate(4 112)"><title>G</title>
<polygon fill="white" stroke="none" points="-4,4 -4,-112 202,-112 202,4 -4,4"/>
<g id="node1" class="node"><title>shop</title><polygon fill="none" stroke="black" points="54,-108 0,-108 0,-72 54,-72 54,-108"/><text text-anchor="middle" x="27" y="-86.3" font-size="14.00">shop</text></g>
<g id="node2" class="node"><title>bank</title><ellipse fill="none" stroke="black" cx="171" cy="-18" rx="27" ry="18"/><text text-anchor="middle" x="171" y="-14.3" font-size="14.00">bank</text></g>
<g id="edge1" class="edge"><title>shop&#45;&gt;bank</title><path fill="none" stroke="black" d="M54.2,-76.4C79.6,-63.6 113.9,-46.6 139,-34"/>
<polygon fill="black" stroke="black" points="140.7,-37.1 148.1,-29.5 137.6,-30.8 140.7,-37.1"/></g></g></svg>
"""


class Finds(unittest.TestCase):
    """The checker, on a drawing that somebody made by hand."""

    def faults(self, svg):
        return check.Picture(svg).faults

    def finds(self, more, *words, swap=None):
        svg = CLEAN.replace("<!-- more -->", more)
        for old, new in (swap or {}).items():
            self.assertIn(old, svg)
            svg = svg.replace(old, new)
        found = self.faults(svg)
        for word in words:
            self.assertIn(word, "\n".join(found))
        self.assertEqual(len(found), 1, found)

    def test_a_clean_drawing_gives_no_alarm(self):
        moved = CLEAN.replace('<g id="stock-all">', '<g transform="translate(-60 -40) scale(2)"><g transform="matrix(.5 0 0 .5 30 20)">').replace("</g></svg>",
                "</g></g></svg>")
        for svg in (CLEAN, moved, CLEAN.replace("\n", "\r\n"), "\ufeff" + CLEAN):
            self.assertEqual(self.faults(svg), [])
        self.assertEqual(len(check.Picture(moved).links), 3)

    def test_a_file_from_graphviz(self):
        seen = check.Picture(GRAPHVIZ)
        self.assertEqual([x.what for x in seen.links], ["from 'shop' to 'bank'"])
        self.assertEqual([f[:8] for f in seen.faults], ["no title"])

    def test_boxes_that_overlap(self):
        self.finds('<rect class="box" x="60" y="95" width="110" height="60"/><text x="115" y="135">Audit</text>',
                   "boxes overlap: 'Count the stock' and 'Audit'. Move the second")

    def test_what_shines_through_is_mixed_with_its_ground_and_may_overlap(self):
        venn = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 520 330"><title>Offer</title><rect width="520" height="330" fill="#fff"/><circle cx="200" cy="170" r="130" %s/>'
                '<circle cx="320" cy="170" r="130" %s/><text x="135" y="175" text-anchor="middle" fill="#1b2330">Wanted</text><text x="390" y="175" text-anchor="middle" fill="#1b2330">Possible</text><text x="260" y="175" text-anchor="middle" fill="#1b2330">Both</text></svg>')
        for pale in ('fill="#2f5fd0" fill-opacity=".15"', 'fill="rgba(47,95,208,.15)"', 'fill="#2f5fd026"'):
            self.assertEqual(self.faults(venn % (pale, pale)), [], pale)
        found = "\n".join(self.faults(venn % ('fill="rgba(47,95,208,.95)"', 'fill="rgba(31,111,67,.95)"')))
        self.assertIn("boxes overlap", found)
        self.assertIn("text unreadable in light mode", found)

    def test_text_wider_than_its_box(self):
        self.finds("", "text wider than its box: 'Count every pallet in the warehouse'", swap={"Count the stock": "Count every pallet in the warehouse"})

    def test_an_arrow_through_a_diamond(self):
        self.finds('<path class="way" d="M190,100H492"/>', "runs through 'Enough left?'")

    def test_an_arrow_through_a_small_box(self):
        self.finds('<rect class="box" x="270" y="310" width="120" height="40"/><text x="330" y="335">Tell the buyer</text><path class="way" d="M345,127V310"/>',
                   "runs through 'Stop'")

    def test_a_polyline_with_its_head_set_on_the_group(self):
        self.finds('<g fill="none" stroke="#5d6878" marker-end="url(#stock-tip)"><polyline points="190,100 300,100 492,100"/></g>', "runs through 'Enough left?'")

    def test_an_arrow_into_empty_space(self):
        self.finds('<path class="way" d="M355,273H600"/>', "arrow end touches nothing: the arrow from 'Stop' to nowhere ends at 600,273")

    def test_an_arrow_that_ends_inside_a_box(self):
        self.finds('<path class="way" d="M305,273H115V95"/>', "arrow ends inside a box, not on its edge: from 'Stop' to 'Count the stock', 15 px")

    def test_two_arrows_on_one_line(self):
        self.finds('<path class="way" d="M190,85H215V273H305"/>', "two arrows share a stretch of 25 px")

    def test_a_label_under_a_line_and_a_label_in_a_box(self):
        self.finds('<text x="330" y="200">three times</text>', "a line runs through a label: 'three times'")
        self.finds('<text x="208" y="75">hourly check</text>', "a label runs into a box: 'hourly check' into 'Count the stock'")

    def test_a_text_painted_under_its_own_box(self):
        text, box = '<text x="560" y="280">Archive</text>', '<rect class="box" x="500" y="250" width="120" height="50"/>'
        self.finds(text + box, "text lies under a shape that is painted after it: 'Archive'")
        for seen in (box + text, text + box.replace("/>", ' fill-opacity=".3" style="stroke:none"/>'), f'{text}<g opacity=".5">{box}</g>', text + '<rect x="500" y="250" width="120" height="50" fill="rgba(0,0,0,.2)"/>'):
            self.assertNotIn("lies under", "\n".join(self.faults(CLEAN.replace("<!-- more -->", seen))), seen)

    def test_the_styles_of_the_page_around_a_drawing_count(self):
        style = re.search(r"<style>[\s\S]*?</style>\n", CLEAN).group(0)
        page = f"<!DOCTYPE html><html><head>{style}</head><body><p>Stock</p>{CLEAN.replace(style, '')}</body></html>"
        self.assertEqual(self.faults(page), [])

    def test_a_curve_counts_like_a_straight_line(self):
        self.finds('<path class="way" d="M150,110C200,300 260,273 305,273"/><text x="205" y="225">by hand</text>', "a line runs through a label: 'by hand'")

    def test_what_lies_outside_the_canvas(self):
        self.finds('<rect class="box" x="640" y="250" width="100" height="40"/><text x="690" y="275">Archive</text>', "drawn outside the canvas: 'Archive' by 40 px")

    def test_text_that_vanishes_in_dark_mode(self):
        found = self.faults(CLEAN.replace("--page: #15181e; --ink: #eceff4;", "--page: #15181e;"))
        self.assertIn("text unreadable in dark mode: #1c2330 on #252c36", found[0])
        self.assertNotIn("light mode", "".join(found))

    def test_styles_that_reach_other_drawings(self):
        found = self.faults(CLEAN.replace("#stock .", ".").replace("#stock text", "text"))
        self.assertEqual([f.split(". Start")[0] for f in found], ["styles reach outside this drawing: .page, .box, .way, text"])

    def test_what_is_loaded_from_the_web(self):
        for old, new in (("<style>", '<style>@import url("https://fonts.example.com/a.css");'),
                         ("<!-- more -->", '<image href="https://example.com/a.png" width="20" height="20" x="600" y="300"/>')):
            self.assertIn("loads from the web", "\n".join(self.faults(CLEAN.replace(old, new))))
        self.assertIn("runs a script", "\n".join(self.faults(CLEAN.replace("<!-- more -->", "<script>1</script>"))))

    def test_a_file_that_was_cut_off_and_a_missing_title(self):
        with self.assertRaisesRegex(ValueError, "cut off"):
            check.Picture(CLEAN[:900])
        self.assertIn("no title for screen readers", self.faults(CLEAN.replace('<title id="stock-t">Stock round</title>', ""))[0])

    def test_what_could_not_be_judged_is_said(self):
        seen = check.Picture(CLEAN.replace("<!-- more -->", '<foreignObject x="500" y="200" width="100" height="30"><p xmlns="http://www.w3.org/1999/xhtml">Later</p></foreignObject><rect x="500" y="250" width="40" height="40" fill="url(#gone)"/>'))
        self.assertEqual(seen.faults, [])
        self.assertIn("written as HTML", " ".join(seen.notes))
        self.assertIn("patterns", " ".join(seen.notes))

    def test_capitals_are_wider_than_an_average_letter(self):
        self.assertGreater(paint.width("WAREHOUSE", 14), 91.8)      # the width in Arial. Six tenths of the size for each letter gives 75.6
        self.assertLess(paint.width("illicit", 14), 45)


class AnyScale(unittest.TestCase):
    """The same page in pixels, in millimetres, and in the dots of a printer has the same faults."""

    PAGE = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}"><title>Till</title><g>'
            '<rect x="{a}" y="{a}" width="{w}" height="{h}" fill="#eee" stroke="#000" stroke-width="{s}"/><text x="{m}" y="{t1}" font-size="{f}" text-anchor="middle">Medicine?</text>'
            '<rect x="{a}" y="{b}" width="{w}" height="{h}" fill="#eee" stroke="#000" stroke-width="{s}"/><text x="{m}" y="{t2}" font-size="{f}" text-anchor="middle">Loose card?</text>'
            '<line x1="{m}" y1="{e}" x2="{m}" y2="{b}" stroke="#000" stroke-width="{s}"/><polygon points="{m},{b} {l},{u} {r},{u}" fill="#000"/>'
            '<text x="{x}" y="{y}" font-size="{f}">no</text></g></svg>')

    def page(self, k, gap=60, right=12, low=None):
        """Two boxes 200 wide and 40 high, `gap` apart, with a word beside the arrow between them. Everything times k."""
        e, b = 60, 60 + gap
        at = {"W": 260, "H": b + 80, "a": 20, "w": 200, "h": 40, "s": 2, "f": 13, "m": 120, "t1": 44, "b": b, "t2": b + 24, "e": e, "l": 115, "r": 125, "u": b - 9, "x": 120 + right,
              "y": e + gap / 2 + 4 if low is None else low}
        return check.Picture(self.PAGE.format(**{n: f"{v * k:g}" for n, v in at.items()})).faults

    def test_a_clean_page_is_clean_at_any_scale(self):
        for k in (.2, .45, 1, 4, 12):
            self.assertEqual(self.page(k), [], k)

    def test_a_word_that_touches_a_box_or_the_head_is_named_at_any_scale(self):
        for k in (.2, .45, 1, 4, 12):
            self.assertEqual(self.page(k, gap=12, right=14, low=71.5), ["a label touches the edge of a box: 'no' at 'Loose card?'"], k)
            self.assertEqual(self.page(k, right=3, low=113), ["a label touches the head of an arrow: 'no'"], k)

    def test_distances_are_given_in_the_units_of_the_file(self):
        for k, words in ((.2, "Move the second 45.2 px right or 7.6 px down"), (1, "Move the second 224 px right or 36 px down"), (4, "Move the second 904 px right or 152 px down")):
            self.assertIn(words, " ".join(self.page(k, gap=-12)), k)


    def test_the_rings_of_a_calendar_are_no_connections(self):
        spokes = "".join(f'<line x1="{100 + 40 * c:g}" y1="{100 + 40 * s:g}" x2="{100 + 90 * c:g}" y2="{100 + 90 * s:g}" stroke="#000"/>' for c, s in ((1, 0), (0, 1), (-1, 0), (0, -1)))
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200"><title>Year</title><defs><marker id="t" markerWidth="4" markerHeight="4" refX="2" refY="2" orient="auto">'
               '<path d="M0 0L4 2L0 4z"/></marker></defs><circle cx="100" cy="100" r="90" fill="#fff" stroke="#000"/>' + spokes + '<circle cx="100" cy="100" r="40" fill="#fff" stroke="#000"/>'
               '<path d="M85 85A20 20 0 1 1 85 115" fill="none" stroke="#000" stroke-width="2" marker-end="url(#t)"/><text x="145" y="60" font-size="8" text-anchor="middle">Picking</text></svg>')
        self.assertEqual(check.Picture(svg).faults, [])


class Compares(unittest.TestCase):
    """The drawing against its text: made from one text, checked with another."""

    def differs(self, drawn, said, *words):
        found = check.compare(read.read(said), check.Picture(draw(drawn)[1]))
        for word in words:
            self.assertIn(word, "\n".join(found))
        self.assertTrue(words or not found, found)

    def test_a_missing_and_an_invented_box(self):
        self.differs(ORDER, ORDER + "Invoice worker -> Archive\n", "a box is missing in the picture: 'Archive'", "missing in the picture: Invoice worker -> Archive")
        self.differs(ORDER + "Invoice worker -> Archive\n", ORDER, "is not in the text: 'Archive'", "a connection in the picture is not in the text")

    def test_a_missing_an_invented_and_a_turned_connection(self):
        self.differs(ORDER, ORDER + "Mobile app -> Order service\n", "is missing in the picture: Mobile app -> Order service")
        self.differs(ORDER + "Mobile app -> Order service\n", ORDER, "is not in the text: from 'Mobile app' to 'Order service'")
        self.differs(ORDER, ORDER.replace("Queue order-created -> Invoice worker", "Invoice worker -> Queue order-created"),
                     "points the wrong way: Invoice worker -> Queue order-created")
        self.differs(PLATFORM, PLATFORM.replace("<->", "->"), "should point one way only")

    def test_a_label_that_is_wrong_or_stands_at_another_line(self):
        self.differs(CLAIM, CLAIM.replace("at most three times", "at most twice"), "a label is missing in the picture: 'at most twice'")
        text = "type: flow\nPaid? -> Ship: yes\nPaid? -> Wait: no\n"
        self.differs(text, text.replace("yes", "x").replace("no", "yes").replace("x", "no"), "stands closer to another line than to its own")

    def test_a_box_in_the_wrong_group(self):
        self.differs(ORDER, ORDER.replace(", Invoice worker\n", "\n"), "'Invoice worker' stands in the group 'Our network', but does not belong to it")
        self.differs(ORDER, ORDER.replace("group Our network", "group Their network"), "a group is missing in the picture: 'Their network'")

    def test_the_order_of_messages_a_field_and_a_cell(self):
        self.differs(REFUND, REFUND.replace("Shop -> Payment provider", "Shop -> Bookkeeping"),
                     "message 3 differs: the text says Shop -> Bookkeeping, the picture shows Shop -> Payment provider")
        self.differs(MODEL, MODEL.replace("vat_number", "tax_number"), "a line is missing in the box 'customer': 'tax_number'")
        self.differs(OFFERS, OFFERS.replace("63.10", "64.10"), "not in the picture: '64.10'")

    def test_a_drawing_by_someone_else_against_the_text(self):
        self.assertEqual(check.compare(read.read("type: flow\nshop -> bank\n"), check.Picture(GRAPHVIZ)), [])
        self.assertIn("points the wrong way", check.compare(read.read("type: flow\nbank -> shop\n"), check.Picture(GRAPHVIZ))[0])


GERMAN = """Räumungsverkauf in der Innenstadtfiliale vorbereiten;Verpackungsvorschriftenprüfung;Brandschutzbeauftragten benennen;Mietvertrag unterschreiben;Inventur;Ladenbau;Probelauf
Kassensystem umstellen und Mitarbeiterinnen schulen;Lieferantenrahmenverträge neu verhandeln;Schaufenster gestalten;Datenschutz-Folgenabschätzung;Betriebsratsanhörung;Reinigung;Übergabe
Eröffnungsfeier;Stromanschluss;Personalplanung für das Weihnachtsgeschäft;Beschilderung;Bauabnahme durch die Stadtverwaltung;Warenwirtschaftssystem anbinden""".replace("\n", ";").split(";")
TAMIL = "கடையை வண்ணம் தீட்டுதல்;வாடிக்கையாளர் சேவை மையத்தை அமைத்தல்;நாற்காலிகள் வாங்குதல்;பணியாளர்களுக்குப் பயிற்சி அளித்தல்;திறப்பு விழா".split(";")
PLANE = "type: quadrant\nx: little work -> much work\ny: small use -> great use\n"


class Office(Files):
    """Calendar, quadrant, funnel, pyramid and Venn diagram."""

    def good(self, text):
        d, svg, _, faults = draw(text)
        self.assertEqual(faults, [], text)
        return d, svg

    def test_one_entry_and_twenty_with_long_german_and_tamil_names(self):
        r = random.Random(4)
        for names in (GERMAN[:1], TAMIL, GERMAN):
            dates = "".join(f"{x}: 2026-{k % 9 + 1:02}-12, {r.randint(1, 40)} days\n" for k, x in enumerate(names))
            self.good("type: gantt\ntitle: Umzug\n" + dates)
            self.good(PLANE + "".join(f"{x}: {r.randint(0, 100)}, {r.randint(0, 100)}\n" for x in names))
            self.good(PLANE + "".join(f"{x} | mit Termin: {r.choice(('little', 'much'))} work, {r.choice(('small', 'great'))} use\n" for x in names))
            self.good("type: funnel\n" + "".join(f"{x}: {40000 // (k + 1)}\n" for k, x in enumerate(names)))
            self.good("type: pyramid\n" + "\n".join(names))
        for a, b, c in (GERMAN[:3], TAMIL[:3]):
            self.good(f"type: venn\na = {a}\nb = {b}\nc = {c}\na + b: {a}\nb + c: {b}\na + c [main]: {c}\na + b + c: {a}\n")
            self.good(f"type: venn\n{a}: {b}\n{b}\n{a} + {b}: {c}\n")

    def test_random_things_steps_and_times_hold_together(self):
        words = "order claim shop bank queue customer photo Verpackungsvorschriftenprüfung கடை 注文 خدمة".split()
        for seed in range(12):
            r = random.Random(seed)
            say = lambda: " ".join(r.choice(words) for _ in range(r.randint(1, 4)))
            n = r.choice((2, 5, 9, 16))
            self.good("type: gantt\n" + "".join((f"group {say()} {k}\n" if r.random() < .2 else "") + f"{say()} {k}: {r.choice((1999, 2026))}-{r.randint(1, 12)}-{r.randint(1, 28)}"
                                                + r.choice(("", ", 3 days", ", 2 months", " to 2031-01-01")) + "\n" for k in range(n)))
            self.good(PLANE + "top left: " + say() + "\nbottom right: " + say() + "\n" + "".join(f"{say()} {k}: {r.choice(('little work', r.randint(0, 100), r.randint(0, 10) * 10))}, "
                                                                                              f"{r.choice(('great use', r.randint(0, 100), r.randint(0, 10) * 10))}\n" for k in range(n)))
            self.good("type: funnel\n" + "".join(f"{say()} {k}{r.choice(('', ' | ' + say()))}: {10 ** 6 // (k + 1) ** 3}\n" for k in range(n)))

    def test_bars_stand_on_a_true_scale_under_readable_dates(self):
        d, svg = self.good("type: gantt\nA: 2026-03-02 to 2026-03-06\nB: 2026-03-07 to 2026-03-16\nC: 2026-04-03\n")
        a, b, c = sorted((s for s in check.Picture(svg).shapes if s.role != "paper"), key=lambda s: s.area[1])
        day = (a.area[2] - a.area[0]) / 5
        for seen, wanted in (((b.area[2] - b.area[0]) / day, 10), (b.area[0], a.area[2]), (((c.area[0] + c.area[2]) / 2 - a.area[0]) / day, 32.5)):
            self.assertAlmostEqual(seen, wanted, delta=.15)
        for word in ("Mar 2026", ">Apr<", ">2<", ">9<", ">30<", "2\u20136 Mar", "7\u201316 Mar", ">3 Apr<"):
            self.assertIn(word, svg)
        for span, words in (("2026-01-15 to 2027-02-03", (">Jan<", ">2026<", ">2027<", "15 Jan 2026 \u2013 3 Feb 2027")), ("2019-05-01 to 2023-02-03", (">Q1<", ">Q4<", ">2020<")),
                            ("1949-05-23 to 2026-01-01", (">1950<", ">1980<", ">2020<")), ("2026-03 to 2026-05", ("Mar \u2013 May",))):
            _, svg = self.good(f"type: gantt\nA: {span}\n")
            for word in words:
                self.assertIn(word, svg)

    def test_the_script_works_out_when_a_task_ends(self):
        text = ("type: gantt\nChairs: 2026-03-04, 5 working days\nStaff: after chairs, 2 weeks\nPaint: 4 March 2026, 5 days\nLease: 2026-01-31, 1 month\n"
                "Tills: after Paint, 3 working days\nPlan: 2026-03\nFair: March 20, 2026 - March 22, 2026\nParty: 20.3.2026\n")
        d, _ = self.good(text)
        self.assertEqual([(str(e.start), str(e.end)) for e in d.entries], [("2026-03-04", "2026-03-10"), ("2026-03-11", "2026-03-24"), ("2026-03-04", "2026-03-08"), ("2026-01-31", "2026-02-27"),
                                                                         ("2026-03-09", "2026-03-11"), ("2026-03-01", "2026-03-31"), ("2026-03-20", "2026-03-22"), ("2026-03-20", "None")])
        self.assertIn("line 4: the days were counted with Saturdays and Sundays", d.notes[0])

    def test_groups_and_the_words_for_months(self):
        for text in ("group Bau\nMalen: 2026-03-02 to 2026-05-06\ngroup Feier\nEröffnung: 2026-05-20\n", "Eröffnung: 2026-05-20\nMalen: 2026-03-02 to 2026-05-06\ngroup Bau: Malen\ngroup Feier: Eröffnung\n"):
            d, svg = self.good("type: gantt\nmonths: Jan Feb Mär Apr Mai Jun Jul Aug Sep Okt Nov Dez\n" + text)
            self.assertEqual([(e.group, e.name) for e in d.entries], [("Bau", "Malen"), ("Feier", "Eröffnung")])
            self.assertIn("2 Mär \u2013 6 Mai", svg)
            self.assertEqual(d.notes, [])
        self.assertIn("the months stand in English", read.read("type: gantt\nEröffnung: 2026-05-20\n").notes[0])

    def test_words_and_numbers_say_the_place_of_a_thing(self):
        text = PLANE + "A: great use, much work\nB: 20, 70\nC: 20, 70\nD: 21, 70 %\nE: little work, 10\n"
        d, svg = self.good(text)
        self.assertEqual([(e.x, e.y) for e in d.entries], [((75, True), (75, True)), ((20, False), (70, False)), ((20, False), (70, False)), ((21, False), (70, False)), ((25, True), (10, False))])
        self.assertEqual(svg.count("<circle"), 4)      # two things at one place share a dot

    def test_names_without_room_get_a_number_and_a_key(self):
        _, svg = self.good(PLANE + "".join(f"{x}: {30 + 9 * (k % 5)}, {31 + 11 * (k // 5)}\n" for k, x in enumerate(GERMAN)))
        self.assertIn(">20</text>", svg)
        self.assertNotIn(">20</text>", self.good(PLANE + "A: 20, 30\n")[1])

    def test_the_script_works_out_what_part_is_left(self):
        for numbers, parts in ((("12,000", "3,400", "1,250", "980"), ("100%", "28.3%", "10.4%", "8.2%", "\u2193 36.8%", "\u2193 78.4%")), (("120.000 €", "34.500 €", "41 €"), ("100%", "28,8%", "&lt;0,1%")),
                               (("80", "40", "20"), (">50%<", ">25%<")), (("100000", "99999", "0"), ("&gt;99.9%", ">0%<"))):
            d, svg = self.good("type: funnel\n" + "".join(f"Step {k}: {x}\n" for k, x in enumerate(numbers)))
            for x in (*numbers, *parts):
                self.assertIn(x, svg)
            self.assertEqual(d.unsure, {})
        self.assertIn("2: '1.250 is 1250'", str(read.read("type: funnel\nA: 1.250\nB: 2\nC: 40\n").unsure))      # it could also be a little more than one
        self.assertIn("'B' has more than the step before it", read.read("type: funnel\nA: 5\nB: 9\n").notes)

    def test_one_number_shows_whether_a_dot_or_comma_of_the_others_is_a_decimal_sign(self):
        for numbers, part in ((("1.125 million", "0.5 million"), "44.4%"), (("1,125 Mio.", "0,5 Mio."), "44,4%"), (("100 %", "12.125 %", "3.5 %"), "28.9%"), (("1234.567 kg", "100 kg"), "8.1%"),
                              (("12.000", "3.400", "980,5"), "8,2%"), (("12,000", "3,400", "980.5"), "8.2%"), (("1.200.000", "84.000", "9.500"), "0,8%"), (("50.000", "31"), "0,1%")):      # the last four hold thousands
            d, svg = self.good("type: funnel\n" + "".join(f"Step {k}: {x}\n" for k, x in enumerate(numbers)))
            self.assertIn(part, svg)
            self.assertEqual((d.unsure, d.notes), ({}, []), numbers)
        for numbers, part in ((("2 million", "1.125 million", "1 million"), "56.2%"), (("1.125 million", "1 million"), "88.9%"), (("1,125 million", "9 million"), "0.8%")):      # with an English word the dot is the decimal sign, and the comma is not
            d, svg = self.good("type: funnel\n" + "".join(f"Step {k}: {x}\n" for k, x in enumerate(numbers)))
            self.assertIn(part, svg)
            self.assertEqual((d.unsure, d.notes), ({}, []), numbers)
        for numbers, taken in ((("1.125 Mio.", "1 Mio."), "1.125 Mio. is 1125"), (("120.000", "34.500", "41.5"), "120.000 is 120")):      # nothing shows it, or it makes a step grow
            self.assertIn(taken, read.read("type: funnel\n" + "".join(f"Step {k}: {x}\n" for k, x in enumerate(numbers))).unsure.get(2, ""))
        d = read.read("type: funnel\nSeen: 2 million\nOpened: 1,125 million\n")      # a comma from another language
        self.assertEqual(([e.value for e in d.entries], d.unsure.get(3)), ([2.0, 1.125], "1,125 million is 1.125"))
        d = read.read("type: funnel\nSeen: 100\nOpened: 1,200\n")      # a step that grows is told, and so is how its number was read
        self.assertEqual(([e.value for e in d.entries], d.unsure.get(3), len(d.notes)), ([100.0, 1200.0], "1,200 is 1200", 1))
        d = read.read("type: funnel\nSeen: 2 Mio.\nOpened: 1.125 Mio.\n")      # as 1125 a step would grow
        self.assertEqual(([e.value for e in d.entries], d.unsure.get(3)), ([2.0, 1.125], "1.125 Mio. is 1.125"))

    def test_even_bands_show_numbers_and_no_parts(self):
        for text in ("type: pyramid\nOwners: 2\nManagers | of a shop: 11\nStaff: 380\n", "type: funnel\nVisits: 380\nPaid\n"):
            d, svg = self.good(text)
            self.assertIn(">380", svg)
            self.assertNotIn("%", svg)
            self.assertIn("the widths are even and say nothing about the numbers", d.notes[0])

    def test_sets_can_be_named_by_their_overlap(self):
        d, _ = self.good("type: venn\nCheap + Fast: ugly\nFast + Good: dear\n")
        self.assertEqual([(e.name, e.of) for e in d.entries], [("Cheap", (0,)), ("Fast", (1,)), ("Good", (2,)), ("ugly", (0, 1)), ("dear", (1, 2))])

    def test_what_is_unclear_is_refused_with_its_line(self):
        for text, why in {"type: gantt\nPaint: 03/04/2026\n": "line 2: a date with / can mean two days", "type: gantt\nPaint: 2026-02-30\n": "line 2: a day of this line is not in the calendar",
                          "type: gantt\nPaint: 2026-03-06 to 2026-03-02\n": "line 2: this task ends before it begins", "type: gantt\nPaint: soon\n": "line 2: a task is written as",
                          "type: gantt\nPaint: after Order, 3 days\n": "line 2: no task called 'Order' stands above", "type: gantt\ngroup A: B\nC: 2026-03-02\n": "line 2: the group 'A' names 'B'",
                          "type: quadrant\nx: a -> b\nC: 1, 2\n": "has no y axis", PLANE + "C: 120, 3\n": "line 4: the place is written as `Name: much work, great use`", PLANE + "x: a -> b\n": "line 4: `x:` stands here for the second time",
                          "type: quadrant\nx: a\n": "line 2: an axis is written as", "type: funnel\nA: 12k\nB: 980\n": "line 3: '980' and '12k' have different units", "type: funnel\nA: 0\nB: 0\n": "line 2: the first number is 0",
                          "type: venn\nA\n": "has two or three sets, and this text has 1", "type: venn\nA + B: x\nB + A: y\n": "line 3: this overlap has words already, in line 2", "type: gantt\n": "nothing to draw"}.items():
            with self.subTest(why), self.assertRaises(read.Trouble) as e:
                read.read(text)
            self.assertIn(why, str(e.exception))
        with self.assertRaisesRegex(ValueError, "line 4: the words .* are too long for their place"):
            draw("type: venn\na = A\nb = B\na + b: " + "very long words " * 60 + "\n")

    def test_mermaid_calendar_and_quadrant(self):
        d, _ = self.good("gantt\n  title Move\n  dateFormat YYYY-MM-DD\n  excludes weekends\n  axisFormat %d/%m\n  section Hall\n    Paint :a1, 2026-01-05, 10d\n    Chairs :crit, after a1, 1w\n"
                         "    Tills :done, 2026-01-12, 2026-01-24\n    Party :milestone, m1, 2026-03-20, 0d\n")
        self.assertEqual([(e.name, str(e.start), str(e.end), e.main, e.group) for e in d.entries], [("Paint", "2026-01-05", "2026-01-16", False, "Hall"), ("Chairs", "2026-01-17", "2026-01-23", True, "Hall"),
                                                                                                  ("Tills", "2026-01-12", "2026-01-23", False, "Hall"), ("Party", "2026-03-20", "None", False, "Hall")])
        self.assertEqual(d.notes, ["not drawn: axisFormat, done"])
        d, _ = self.good("quadrantChart\n  title Reach\n  x-axis Low --> High\n  y-axis Few --> Many\n  quadrant-1 Expand\n  quadrant-3 Stop\n  Campaign A: [0.3, 0.6]\n  B:::hot: [1, .25] radius: 12\n")
        self.assertEqual((d.title, d.sides["top right"][0], d.sides["bottom left"][0], [(e.name, e.x[0], e.y[0]) for e in d.entries]), ("Reach", "Expand", "Stop", [("Campaign A", 30, 60), ("B", 100, 25)]))
        self.assertEqual(read.read("gantt\n  Paint :2026-13-45, 3d\n").skipped, [(2, "Paint: 2026-13-45, 3d")])

    def test_mermaid_lines_with_a_colon_that_are_no_tasks_are_named_and_not_refused(self):
        d, _ = self.good("gantt\n  accTitle: Release plan\n  dateFormat YYYY-MM-DD\n  axisFormat %H:%M\n  todayMarker stroke-width:5px,stroke:#0f0\n  section Phase 1: Build\n    Design :a1, 2026-03-02, 5d\n"
                         "    click-through test :a2, after a1, 2d\n  click a1 href \"https://example.com/a\"\n")
        self.assertEqual([(e.name, str(e.start), e.group) for e in d.entries], [("Design", "2026-03-02", "Phase 1: Build"), ("click-through test", "2026-03-07", "Phase 1: Build")])
        self.assertEqual(d.notes, ["not drawn: accTitle", "not drawn: axisFormat, todayMarker, click"])

    def test_a_changed_text_is_noticed(self):
        for text, changes in {SHOP: {("to 2026-03-06", "to 2026-03-07"): "bar of 'Paint the hall' does not stand where", ("5 working", "6 working"): "the time '4\u201311 Mar' is missing", ("Hire staff", "Find staff"): "not in the picture: 'Find staff'",
                                    ("Opening: 2026-04-03\n", ""): "but not in the text: 'Opening'", ("the gas", "the water"): "not in the picture: 'with the water check'"},
                              CHOICES: {("80, 20", "80, 25"): "'New logo' does not stand where", ("languages: much", "languages: little"): "'New website' does not stand where", ("little work -> much work", "much work -> little work"): "ends of an axis",
                                        ("top left: Do first [main]\ntop right: Plan", "top left: Plan\ntop right: Do first"): "stands in the wrong one: 'Plan'", ("Tidy the archive: 12, 34\n", ""): "but not in the text: 'Tidy the archive'"},
                              VISITS: {("1,250", "1,205"): "not in the picture: '1,205'", ("12,000", "15,000"): "the part that is left is not 22.7%", ("Checkout: 1,250\n", ""): "but not in the text: 'Checkout'"},
                              RANKS: {("Owner | final word\nHead of sales | up to 20 percent", "Head of sales | up to 20 percent\nOwner | final word"): "'Owner' should stand below 'Head of sales'"},
                              OFFER: {("a + b: Hobby\nb + c: Nobody calls", "b + c: Hobby\na + b: Nobody calls"): "stand in the wrong overlap: 'Hobby'", ("It pays", "It lasts"): "but not in the text: 'It pays'"}}.items():
            seen = check.Picture(draw(text)[1])
            for (old, new), why in changes.items():
                with self.subTest(why):
                    self.assertIn(old, text)
                    self.assertIn(why, "\n".join(check.compare(read.read(text.replace(old, new)), seen)))

    def test_a_calendar_with_the_wrong_month_or_year_above_the_bars_is_noticed(self):
        hall = "type: gantt\nPaint the hall: 2026-03-02 to 2026-03-13\nOrder chairs: 2026-03-09 to 2026-04-17\n"
        for text, was, says, why in ((hall, "Mar 2026", "May 2026", "the calendar says 'May 2026' where 'Mar 2026' should stand"), (hall, "Apr", "Jun", "the calendar says 'Jun' where 'Apr 2026' should stand"),
                                     (hall, "Mar 2026", "March 2025", "the calendar says 'March 2025' where 'Mar 2026' should stand"), ("type: gantt\nLease: 2026-01-15 to 2027-02-03\n", "2027", "2028", "the calendar says '2028' where 'Jan 2027' should stand"),
                                     ("type: gantt\nLease: 2024-01-15 to 2027-02-03\n", "Q2", "Q3", "the calendar says 'Q3' where 'Apr 2024' should stand"), (hall, "Mar 2026", "March 2026", ""), (hall, "Mar 2026", "Phase one", "but not in the text: 'Phase one'")):
            svg = draw(text)[1]
            bare = re.sub(r"<text[^>]*>[^<]*\u2013[^<]*</text>\n", "", svg)      # without the dates beside the bars, as in a calendar of somebody else
            self.assertIn(f">{was}<", bare)
            for picture in (svg, bare):
                found = check.compare(read.read(text), check.Picture(picture.replace(f">{was}<", f">{says}<", 1)))
                self.assertEqual(bool(found), bool(why), found)
                self.assertIn(why, "\n".join(found))
        self.good("type: gantt\nClear the site | and the shed: 2026-03\n")      # the month beside a tall first row does not belong to the calendar

    def test_a_calendar_below_the_bars_and_the_numbers_of_the_days(self):
        text = "type: gantt\ntitle: Plan\nWrite: 2026-01-05 to 2026-02-19\nCheck: 2026-02-20 to 2026-05-12\n"
        svg, names = draw(text)[1], "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
        high, low = (float(re.search(r'<text x="[\d.]+" y="([\d.]+)"[^>]*>' + word, svg)[1]) for word in ("Jan", r"\d+<"))
        later = lambda y, s: re.sub(rf'(<text x="[\d.]+" y="{y:g}"[^>]*>)(\w{{3}})', lambda m: m[1] + names[(names.index(m[2]) + 3) % 12], s)
        height = float(re.search(r'height="([\d.]+)"', svg)[1])
        below = re.sub(r'(height="|viewBox="0 0 [\d.]+ )' + f"{height:g}" + '"', rf'\g<1>{height + 60:g}"', svg).replace(f'y="{low:g}"', f'y="{height + 10:g}"').replace(f'y="{high:g}"', f'y="{height + 34:g}"')      # as in the pictures of Mermaid
        days = re.sub(rf'(<text x="[\d.]+" y="{low:g}"[^>]*>)(\d+)', lambda m: m[1] + str((int(m[2]) + 9) % 28 + 1), svg)
        for picture, wrong in ((svg, False), (below, False), (later(high, svg), True), (later(height + 34, below), True), (days, True)):
            self.assertEqual(any("the calendar says" in x for x in check.compare(read.read(text), check.Picture(picture))), wrong)

    def test_the_command_counts_what_it_drew(self):
        for name, words in {"shop": "gantt, 4 tasks, 1 milestone, 2 groups", "choices": "quadrant, 4 points", "visits": "funnel, 4 steps", "ranks": "pyramid, 3 steps", "offer": "venn, 3 sets, 3 overlaps with words"}.items():
            self.write("a.txt", OFFICE[name])
            self.assertIn(words, self.run_it("make", "a.txt", "--out", "a.svg"))
            self.assertIn("No fault found, and it says what the text says", self.run_it("check", "a.svg", "--spec", "a.txt"))
            self.run_it("check", "a.svg")


class Hostile(Files):
    def test_empty_binary_missing_and_broken_files(self):
        self.write("empty.txt", "")
        self.write("photo.png", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x01")
        self.write("half.svg", CLEAN[:700])
        self.write("bomb.svg", '<!DOCTYPE svg [<!ENTITY a "ha"><!ENTITY b "&a;&a;&a;">]><svg xmlns="http://www.w3.org/2000/svg"><text>&b;</text></svg>')
        self.write("old.txt", "type: flow\r\nGröße -> Straße\r\n".encode("cp1252"))
        self.assertIn("The text is empty", self.run_it("make", "empty.txt", "--out", "a.svg", code=3))
        self.assertIn("could not be read as text", self.run_it("make", "photo.png", "--out", "a.svg", code=1))
        self.assertIn("could not be read as text", self.run_it("check", "nowhere.svg", code=1))
        self.assertIn("may be cut off", self.run_it("check", "half.svg", code=1))
        self.assertIn("declares entities", self.run_it("check", "bomb.svg", code=1))
        self.assertIn("folder does not exist", self.run_it("make", "old.txt", "--out", "no/a.svg", code=1))
        odd = "-it's \"mine\".svg" if os.name != "nt" else "-it's mine.svg"
        self.run_it("make", "old.txt", "--out=" + odd)
        self.assertIn("Größe", (self.here / odd).read_text(encoding="utf-8"))
        self.assertIn("nothing to check", self.run_it("check", self.write("bare.svg", '<svg xmlns="http://www.w3.org/2000/svg"/>'), code=3))

    def test_a_name_that_the_system_refuses(self):
        """Windows also refuses to remove a file with such a name. That second error hid the first one."""
        self.write("a.txt", "type: flow\nA -> B\n")
        self.assertIn("could not be written", self.run_it("make", "a.txt", "--out", "x" * 300 + ".svg", code=1))
        program = (f"import sys\nsys.path.insert(0, {str(SCRIPT.parent)!r})\nsys.argv = ['draw.py', 'make', 'a.txt', '--out', 'b.svg']\nimport draw\nfrom pathlib import Path\n"
                   "def refuse(*a, **k):\n    raise OSError(22, 'Invalid argument')\nPath.write_text = Path.unlink = refuse\ndraw.start(draw.main)\n")
        r = subprocess.run([sys.executable, "-c", program], cwd=self.here, capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual((r.returncode, r.stderr.strip()), (1, "b.svg could not be written: Invalid argument"), r.stdout)

    @unittest.skipIf(os.name == "nt", "needs links")
    def test_a_link_in_a_circle_and_a_folder_as_target(self):
        (self.here / "loop.txt").symlink_to(self.here / "loop.txt")
        self.assertIn("could not be read", self.run_it("make", "loop.txt", "--out", "a.svg", code=1))
        self.write("a.txt", STATES)
        self.assertIn("exists", self.run_it("make", "a.txt", "--out", ".", code=1))

    def test_worst_texts_do_not_hang_the_reader(self):
        start = time.time()
        for text in ("a" * 200_001, "a" * 190_000, "type: flow\n" + "-" * 1900, "type: flow\n" + "A -> " * 390 + "B", "flowchart LR\n" + "a[" * 950, "flowchart LR\n"
                     + "a--" * 600, "type: data\n" + "(" * 1900, "sequenceDiagram\n" + "a:" * 900,
                     "type: tree\n" + "\n".join(" " * n + "x" for n in range(300)), "erDiagram\n" + "a " * 900, "type: flow\n"
                     + "\n".join(f"n{i} -> n{i + 1}" for i in range(3000)), "type: flow\n" + '"' * 1900, "type: table\n" + "|" * 1900,
                     ("type: data\n" + "x (" + "a, " * 600 + "\n") * 90, "type: gantt\n" + ("a: " * 660 + "\n") * 90, "type: gantt\na: 2026-03-02\n" + ("b: after " + "a, 5 " * 380 + "\n") * 90,
                     PLANE + ("a: " + "1," * 900 + "\n") * 90, PLANE + "".join(f"thing number {k}: {50 + k % 7}, {50 + k // 7}\n" for k in range(40)), "type: funnel\n" + ("a: " + "1 " * 900 + "\n") * 90,
                     "type: venn\n" + (" + ".join("abcdefgh" * 40) + ": x\n") * 60, "gantt\n" + ("a :" + "crit, " * 300 + "\n") * 90):
            try:
                draw(text)
            except (read.Trouble, ValueError) as e:
                self.assertTrue(str(e))
        self.assertLess(time.time() - start, 40)
        start = time.time()
        for lines in (("A -> " + "a: " * 600 + "\n") * 90, ("group " + "a: " * 600 + "\n") * 90, ("A | " + ",x" * 950 + " -> B\n") * 90, "".join(f"a{i}: x -> b{i}: y\n" for i in range(8000)), "1. a: b -> " * 180 + "c\n"):
            try:
                read.read("type: flow\n" + lines)
            except read.Trouble as e:
                self.assertTrue(str(e))
        self.assertLess(time.time() - start, 20)

    def test_a_secret_in_a_text_is_not_repeated(self):
        token = "gh" + "p_" + "aB3dE5fG7hJ9" * 3
        self.write("a.mmd", f"flowchart LR\n  A --> B\n  curl {token} ((\n")
        self.assertIn("line 3: curl [hidden", self.run_it("make", "a.mmd", "--out", "a.svg", code=1))
        self.write("a.txt", f"type: flow\nA -> B: use {token} -> C\nB -> D\n")
        out = self.run_it("make", "a.txt", "--out", "a.svg") + self.run_it("check", "a.svg", "--spec", "a.txt", code=3)
        self.assertNotIn(token, out.replace("a.svg", ""))

    @unittest.skipIf(os.name == "nt", "needs a shell")
    @unittest.skipIf(os.name == "nt", "Windows reports a closed pipe in another way")
    def test_a_reader_that_stops_early_makes_no_noise(self):
        self.write("a.txt", PLATFORM)
        reading, writing = os.pipe()
        os.close(reading)  # As if `head` had already seen enough
        try:
            r = subprocess.run([sys.executable, str(SCRIPT), "make", "a.txt", "--out", "a.svg"], cwd=self.here, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, stdout=writing, stderr=subprocess.PIPE)
        finally:
            os.close(writing)
        self.assertEqual((r.returncode, r.stderr), (3, b""))

    def test_worst_drawings_do_not_hang_the_checker(self):
        start = time.time()
        wrap = lambda inside: f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 900">{inside}</svg>'
        for inside in ("<style>" + "{" * 200_000 + "</style>", "<style>" + "a," * 100_000 + "{x:y}</style>", "<style>" + "@media(" * 30_000 + "</style>", "<style>/*"
                       + "*" * 200_000 + "</style>", "<g>" * 3000 + "</g>" * 3000,
                       f'<path stroke="red" d="M0 0{"C1 2 3 4 5 6" * 15_000}"/>', f'<path d="{"-" * 200_000}"/>',
                       '<rect width="40" height="20" stroke="red" transform="' + "rotate(" * 30_000 + '"/>', "<text>" + "x " * 100_000 + "</text>",
                       "".join(f'<rect x="{i % 40 * 22}" y="{i // 40 * 22}" width="20" height="20"/><text x="{i % 40 * 22}" y="{i // 40 * 22 + 15}">{i}</text>'
                               for i in range(900))):
            check.Picture(wrap(inside))
        self.assertLess(time.time() - start, 60)

    def test_names_that_look_like_code_stay_text(self):
        d, svg, _, faults = draw('type: flow\n<script>alert(1)</script> -> "a & b" : <b>&lt;</b>\n${HOME} -> $(rm x)\n')
        self.assertEqual(faults, [])
        self.assertNotIn("<script", svg)
        ET.fromstring(svg)


class TheSkill(unittest.TestCase):
    TEXT = (SKILL / "SKILL.md").read_text(encoding="utf-8")

    def test_it_is_short_enough_to_arrive_whole(self):
        body = self.TEXT.split("---", 2)[2]
        self.assertLessEqual(len(body.split()), 510)
        self.assertLess(len(self.TEXT.encode("utf-8")), 6000)

    def test_every_file_it_names_is_there(self):
        for path in re.findall(r"\$\{CLAUDE_SKILL_DIR\}/([\w./-]+\w)", self.TEXT):
            self.assertTrue((SKILL / path).exists(), path)
        self.assertNotIn("references/", self.TEXT)

    def test_the_examples_in_the_skill_and_in_the_help_work(self):
        block = re.search(r"```(?:text)?\n(type: [\s\S]*?)```", self.TEXT).group(1)
        self.assertEqual(draw(block)[3], [])
        help_text = subprocess.run([sys.executable, str(SCRIPT), "--help"], capture_output=True, text=True, encoding="utf-8",
                                   env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}).stdout
        for word in ("make SPEC --out", "check FILE.svg --spec", "decision, database, queue", "many to one"):
            self.assertIn(word, help_text)
        for kind, many in {"gantt": 4, "quadrant": 5, "funnel": 1, "venn": 3}.items():      # the examples stand three spaces apart
            self.assertEqual(draw(f"type: {kind}\n" + "\n".join(re.split(" {3,}", re.search(rf"(?m)^{kind}: +(.+)$", help_text)[1])[:many]) + "\n")[3], [], kind)


if __name__ == "__main__":
    unittest.main()
