"""beast-research: a quote or a number that is not in its source is found, an honest draft raises no alarm, and what was not checked is said."""
import collections
import contextlib
import importlib.util
import io
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "beast-research" / "scripts" / "research.py"
sys.path.insert(0, str(SCRIPT.parent))
spec = importlib.util.spec_from_file_location("research", SCRIPT)
research = importlib.util.module_from_spec(spec)
spec.loader.exec_module(research)
sys.path.pop(0)
ENV = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
FAULTS = (research.QUOTES, research.NUMBERS, research.OPEN, research.NOWHERE, research.WEAK)

# Six invented sources about an invented product: (address, title, publisher, date, how, origin, text)
MAKER = ("https://press.omberlyn.example/lumigrid-results", "Customers make fewer picking errors with Lumigrid", "Omberlyn Systems (maker)", "2026-01-14", "full", "Castelmoor Parcel", """\
Omberlyn Systems: customers make fewer picking errors with Lumigrid

The Lumigrid wall lights up the shelf from which the next item has to be taken. Customers cut picking errors by 14 percent in the first six months, the company announced today. \
The figure comes from the first customer, Castelmoor Parcel, which has used the wall in its main warehouse since July 2025.

"Lumigrid takes the guesswork out of the aisle," said Ines Dravholt, head of product at Omberlyn Systems. The wall can be added to existing shelves. Prices are given on request.
""")
PRESS = ("https://docksideledger.example/news/lumigrid", "Lumigrid wall cuts picking errors by 14 percent", "Dockside Ledger (trade news)", "2026-01-15", "full", "Castelmoor Parcel", """\
Lumigrid wall cuts picking errors by 14 percent

The Lumigrid wall lights up the shelf from which the next item has to be taken. Customers cut picking errors by 14 percent in the first six months, Omberlyn Systems announced this week. \
The figure comes from its first customer, Castelmoor Parcel, which has used the wall in its main warehouse since July 2025.

"Lumigrid takes the guesswork out of the aisle," said Ines Dravholt, head of product. The wall can be added to existing shelves. Prices are available on request.
""")
CUSTOMER = ("https://castelmoor.example/reports/2025-q4", "Quarterly report, October to December 2025", "Castelmoor Parcel (customer)", "2026-02-20", "full", "Castelmoor Parcel", """\
We have run the light wall in our main warehouse since July 2025. In the second half of the year,
picking errors fell from 2.1
to 1.8 per thousand picks. We also moved the fast sellers closer to the packing tables in September,
so we can\u2019t say how much of the change is due to the wall alone.

Staff needed about two weeks to get used to the lights. Two of the eleven light strips were replaced under warranty.
""")
TESTED = ("https://shelfandbelt.example/tests/lumigrid", "Tested: Lumigrid at Tarnwick Freight", "Shelf and Belt (trade magazine)", "2025-11-03", "full", "Shelf and Belt", """\
We followed the first eight weeks of a Lumigrid wall at Tarnwick Freight, a warehouse with 34 pickers. Our reporter counted errors on site and did not use figures from the maker.

Result: error rates fell by 11 percent over eight weeks. The wall had 120 light positions and cost 48,000, plus three weeks of installation during which one aisle was closed. \
The night shift made no fewer errors than before.
""")
STUDY = ("https://pellagrove.example/papers/light-guided-picking", "Light-guided picking in four warehouses", "Pellagrove Institute", "2026-02-02", "full", "Pellagrove Institute", """\
We compared four warehouses with light-guided walls, two of them Lumigrid, with four similar warehouses that kept paper lists. After three months we found no measurable difference in picking errors. \
The changes we saw were within the normal variation from month to month.

Warehouses that rearranged their shelves at the same time did improve, with or without lights. The study was paid for by the institute itself.
""")
FORUM = ("https://aisletalk.example/t/8841", "What did you pay?", "Aisle Talk (forum)", "unknown", "snippet", "", "... we paid about 30,000 for ours, but that was a while ago and the salesman wanted a reference customer ...\n")
SIX = (MAKER, PRESS, CUSTOMER, TESTED, STUDY, FORUM)

CARELESS = """\
# Lumigrid: fewer errors, and it pays off

Lumigrid reduces picking errors. According to the maker, customers "cut picking errors by 14 percent in the first six months" [S1]. The trade press reports the same figure [S2], so two sources confirm it.

The first customer saw the effect in its own numbers: "picking errors fell from 2.1 to 1.8 per thousand picks" [S3]. Its operations team is convinced: "We would not go back to paper lists" [S3].

An independent test came to an even better result. At Tarnwick Freight, "error rates fell by 41 percent over eight weeks" [S4]. The wall in that test had 120 light positions and cost 48,000 [S4].

The wall pays for itself within nine months.
"""
CAREFUL = """\
---
title: Lumigrid 2026
date: 2026-03-02
---

# Does the Lumigrid wall reduce picking errors in 2026?

**Short answer:** probably a little, and less than the maker says. The one test without figures from the maker found 11% fewer errors in 8 weeks [S4]. A study of four warehouses found no
measurable difference after 3 months [S5]. I would not decide before you have run a test of your own for at least eight weeks. As of 2 March 2026.

## 1. Certain

- The maker's figure, \u201ccut picking errors by 14 percent in the first six months\u201d [S1], comes from one customer, Castelmoor Parcel. The report in Dockside Ledger repeats the maker's text, so it is
  not a second source [S2].
- Castelmoor counted 2.1 errors per thousand picks before and 1.8 after, about 14 per cent less [S3]. It adds that it "can't say how much of the change is due to the wall alone," because
  the fast sellers were moved in September 2025 [S3].
- In the test at Tarnwick Freight, a warehouse with thirty-four pickers, "error rates fell by 11 percent over eight weeks. [\u2026] The night shift made no fewer errors than before." [S4]
- The maker published its figure on Jan 14, 2026. [S1] The test had appeared on 3.11.2025. [S4]

## 2. Likely

The effect is smaller than the maker's 14 percent [S1]. The Pellagrove Institute compared four warehouses that had light\u2013guided walls with four similar ones:

> After three months we found no measurable difference in picking errors.
>
> \u2014 Pellagrove Institute [S5]

## 3. What it costs

| Item | Figure | Source |
|---|---:|---|
| Wall with 120 light positions | 48 thousand | [S4] |
| Installation | 3 weeks, one aisle closed | [S4] |
| Wall, says a forum post without a date, seen only as a search snippet | about 30,000 | [S6] |

So the wall costs nearly 50,000 before the installation [S4]. At 48,000 for 120 positions [S4], one position costs 400. The maker names no price: 'Prices are given on request' ([Omberlyn](https://www.press.omberlyn.example/lumigrid-results/?utm_source=x#top)).

```
python3 cost.py --positions 250 --price 41
```

## 4. Unknown

- Whether the effect lasts longer than three months.
- No source says in which currency the 48,000 were paid.

## Sources

- [S1] Omberlyn Systems, press release, 14 January 2026, https://press.omberlyn.example/lumigrid-results
- [S2] Dockside Ledger, 15 January 2026
"""


class Folder(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / "home dir"
        self.here = Path(temp.name).resolve() / "my research \u00e9"
        self.home.mkdir()
        self.here.mkdir()

    def run_it(self, *args, code=0, data=None, program=False):
        """Runs a command and returns what it prints. `program` starts it as a program of its own, which takes longer."""
        data = data.encode("utf-8") if isinstance(data, str) else data or b""
        if program:
            env = {**ENV, "HOME": str(self.home), "USERPROFILE": str(self.home)}
            r = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], cwd=self.here, env=env, capture_output=True, input=data)
            out, got = (r.stdout + r.stderr).decode("utf-8").replace("\r\n", "\n"), r.returncode
        else:
            screen, before = io.StringIO(), (sys.argv, sys.stdin, os.getcwd())
            sys.argv, sys.stdin = ["research.py", *map(str, args)], io.TextIOWrapper(io.BytesIO(data))
            os.chdir(self.here)
            try:
                with mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}), contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
                    got = research.main()
            except SystemExit as e:
                got = e.code if isinstance(e.code, int) else print(e.code, file=screen) or 1
            finally:
                sys.argv, sys.stdin = before[:2]
                os.chdir(before[2])
            out = screen.getvalue()
        self.assertNotIn("Traceback", out)
        self.assertEqual(got, code, out)
        return out

    def add(self, source, code=0, **more):
        url, title, publisher, date, how, origin, text = source
        given = {"url": url, "title": title, "publisher": publisher, "date": date, "how": how, "origin": origin, **more}
        return self.run_it("add", "-", *(x for k, v in given.items() if v for x in ("--" + k, v)), data=text, code=code)

    def save(self, *sources):
        """The same files as `add` writes, without starting the program for each of them."""
        folder = self.here / "research"
        folder.mkdir(exist_ok=True)
        for number, (url, title, publisher, date, how, origin, text) in enumerate(sources, 1):
            head = f"title: {title}\npublisher: {publisher}\nurl: {url}\ndate: {date}\nread: 2026-03-02\nhow: {how}\norigin: {origin or 'unknown'}\n\n"
            (folder / f"S{number}.txt").write_text(head + text, encoding="utf-8")

    def check(self, draft, code=0, *more):
        return self.run_it("check", "-", *more, code=code, data=draft)

    def quiet(self, out):
        for title in FAULTS:
            self.assertNotIn(title, out)


class Fixture(Folder):
    """The question, the six sources and the two drafts of the research notes."""

    def setUp(self):
        super().setUp()
        self.save(*SIX)

    def test_invented_quotes_are_reported_with_the_closest_passage_and_the_words_that_differ(self):
        out = self.check(CARELESS, code=1)
        self.assertIn(research.QUOTES + " (2)", out)
        self.assertRegex(out, r'line 7: "error rates fell by 41 percent over eight weeks" is not in S4\n +S4:\d+ has "error rates fell by 11 percent over eight weeks"\n +the draft says "41", the source "11"')
        self.assertRegex(out, r'line 5: "We would not go back to paper lists" is not in S3\n +nothing there is similar')
        self.assertIn("Quotes: 2 found, 2 not found, 0 not checked", out)

    def test_a_quote_with_a_line_break_in_the_source_is_no_false_alarm(self):
        faults = self.check(CARELESS, code=1).split("SAVED, BUT NOT USED")[0]
        self.assertNotIn("2.1 to 1.8", faults)

    def test_a_statement_without_a_source_is_reported(self):
        self.assertIn("NO SOURCE NAMED (1)\n  line 9: The wall pays for itself within nine months.  (nine months)", self.check(CARELESS, code=1))

    def test_copies_of_one_text_do_not_count_as_two_sources(self):
        self.assertRegex(self.check(CARELESS, code=1), r"line 3: S1 and S2 count as one source, because \d\d% of the text is the same and they go back to the same origin")

    def test_a_saved_source_that_says_the_opposite_is_not_passed_over(self):
        out = self.check(CARELESS, code=1)
        self.assertRegex(out, r"NOT USED \(2\)[^\n]*\n  S5 [^\n]*\n[^\n]*no measurable difference in picking errors")
        self.assertIn("  S6 ", out)

    def test_quote_found_is_not_the_same_as_claim_carried(self):
        out = self.check('Lumigrid lowers the error rate in every kind of warehouse and on every shift: "error rates fell by 11 percent over eight weeks" [S4].\n')
        self.quiet(out)
        self.assertRegex(out, r"yours to judge[\s\S]*quote found: [\s\S]*The night shift made no fewer errors than before")

    def test_a_careful_draft_raises_no_alarm(self):
        out = self.check(CAREFUL)
        self.quiet(out)
        self.assertIn("The script found no fault", out)
        self.assertRegex(out, r"Quotes: 5 found, 0 not found, 0 not checked. Numbers and dates outside quotes: \d\d found, 0 not found, 0 not checked")

    def test_one_wrong_digit_in_the_careful_draft_is_found(self):
        for old, new, said in (("11% fewer", "12% fewer", "12% is not in S4"), ("48 thousand", "84 thousand", "84 thousand is not in S4"), ("3.11.2025", "8.11.2025", "8.11.2025 is not in S4"),
                               ("8 weeks", "8 months", "8 months is there with week, not with month in S4"), ("thirty-four", "forty-three", "forty-three is not in S4"), ("Jan 14, 2026", "Jan 15, 2026", "Jan 15, 2026 is not in S1")):
            with self.subTest(new):
                self.assertIn(old, CAREFUL)
                self.assertIn(said, self.check(CAREFUL.replace(old, new), code=1))


class Quotes(Folder):
    SOURCE = ("https://a.example/x", "Results", "Vask Labs", "2025-05-01", "full", "", "# Results\n\nThe [new pump](https://a.example/pump) used **12% less** power \u2014 at 1,200 litres an hour \u2014 than the "
              "old one.[3] It did not leak, \u201ceven at full load\u201d, said Ada Rusk. Light-\nguided valves were impor-\ntant for this. We tested it in May. The pump is loud.\n")

    def found(self, quote, code=0):
        out = self.check(f"She writes: \u201c{quote}\u201d [S1].", code)
        self.assertEqual(research.QUOTES not in out, code == 0, out)
        return out

    def test_honest_differences_between_a_quote_and_its_source(self):
        self.save(self.SOURCE)
        for quote in ("The new pump used 12% less power", "used 12% less  power - at 1,200 litres an hour - than the old one. It did not leak", "It did not leak, 'even at full load', said Ada Rusk",
                      "Light-guided valves were important for this.", "it did not leak", "The new pump used 12% less power [...] than the old one", "The new pump [\u2026] did not leak",
                      "The new pump used 12% less power (...) We tested it in May", "[T]he new pump used 12% less power", "[The machine] did not leak", "The pump is loud,"):
            with self.subTest(quote):
                self.found(quote)

    def test_other_differences_are_reported(self):
        self.save(self.SOURCE)
        for quote, said in (("The new pump used 21% less power", 'the draft says "21", the source "12"'), ("It did leak, even at full load", 'the draft leaves out "not" without a sign'),
                            ("The new quiet pump used 12% less power", '"quiet" is not in the source'), ("We tested it in May [...] The new pump used 12% less power", "each of its parts is there, but not in this order"),
                            ("used 12% less power at 1", "is not in S1"), ("200 litres an hour than", "is not in S1"), ("The pump is lou", "is not in S1"),
                            ("used 12% less power at 1,300 litres an hour", 'the draft says "1,300", the source "1,200"')):
            with self.subTest(quote):
                self.assertIn(said, self.found(quote, 1))

    def test_a_quote_that_drops_or_adds_a_minus_sign_is_not_word_for_word(self):
        self.save(("https://a.example/x", "Results", "Vask Labs", "2025-05-01", "full", "", "The operating margin was \u22123.4 percent in 2025, a result of -$48,200. In the years 2019\u20132023 it was 2 percent. Use head -5."))
        for quote in ("The operating margin was \u22123.4 percent", "The operating margin was -3.4 percent", "a result of \u2212$48,200", "\u22123.4 percent in 2025", "In the years 2019-2023 it was 2 percent", "Use head -5"):
            with self.subTest(quote):
                self.found(quote)
        for quote in ("The operating margin was 3.4 percent", "3.4 percent in 2025", "a result of $48,200", "it was -2 percent", "The operating margin [...] 3.4 percent in 2025"):
            with self.subTest(quote):
                self.found(quote, 1)
        self.assertIn('S1:9 has "The operating margin was \u22123.4 percent', self.found("The operating margin was 3.4 percent", 1))

    def test_what_an_ellipsis_leaves_out_is_shown(self):
        self.save(self.SOURCE)
        self.assertIn('The quote leaves out: "leak,', self.found("It did not [...] even at full load"))

    def test_a_quote_from_another_source_than_the_one_named(self):
        self.save(self.SOURCE, TESTED)
        self.assertIn('"The night shift made no fewer errors" is in S2, not in S1', self.found("The night shift made no fewer errors", 1))

    def test_a_quote_without_a_source(self):
        self.save(self.SOURCE)
        self.assertIn('"It did not leak" is in S1, which is not named', self.check('She said "It did not leak" at once.\n', 1))
        self.assertIn("names no source, and no saved text has it", self.check('She said "The pump is a wonder" at once.\n', 1))

    def test_a_quotation_mark_without_a_partner_is_said(self):
        self.save(self.SOURCE)
        self.assertIn("a quotation mark without a partner in line 1", self.check('She said "It did not leak [S1].\n', 3))


class Numbers(Folder):
    def lacks(self, claim, text):
        """What is missing when `claim` rests on a source with this text."""
        self.save(("https://a.example/x", "T", "P", "2024-06-30", "full", "", text))
        source = research.Source(self.here / "research" / "S1.txt")
        return [f.shown for f in research.facts(research.plain(claim)) if source.lacks(f)]

    def test_the_same_number_or_date_in_other_words(self):
        for claim, text in (("1,200 units", "1200 units"), ("1200 units", "1.2 thousand units"), ("1.2 thousand units", "1,200 units"), ("1.200 Teile", "1,200 units"), ("1,20,000 rupees", "Rs. 120000"),
                            ("12%", "12 percent"), ("12 per cent", "12%"), ("a 12-percent cut", "12 percent"), ("1.2 million", "1,234,567"), ("about 50,000", "48,000"), ("over 40,000", "48,000"), ("nearly 15%", "14%"),
                            ("$3bn", "3 billion dollars"), ("\u20ac5m", "5 million euros"), ("48k users", "48,000 users"), ("eleven strips", "11 strips"), ("8 weeks", "eight weeks"), ("two hundred and five", "205"),
                            ("14 percent", "14.3 percent"), ("50 percent", "half of them"), ("half a million", "500,000"), ("14 January 2026", "2026-01-14"), ("Jan. 14, 2026", "14.01.2026"), ("January 2026", "on 14 January 2026"),
                            ("in September 2025", "In September we moved. It was 2025."), ("in 2025", "since mid-2025"), ("in 2024", "no year at all"), ("30 June 2024", "no date"),
                            ("version 2.1.196", "fixed in v2.1.196"), ("at 9:30", "at 09:30"), ("in the 1990s", "the 1990s"), ("GPT-4 and 5G and Figure 7", "nothing"), ("10-15 percent", "between 10 and 15 percent")):
            with self.subTest(claim=claim, text=text):
                self.assertEqual(self.lacks(claim, text), [])

    def test_another_number_or_date_is_missing(self):
        for claim, text in (("41 percent", "11 percent"), ("12%", "12 days"), ("1,300 units", "1,200 units"), ("about 50,000", "38,000"), ("over 40,000", "38,000"), ("$48,000", "\u00a348,000"), ("$48,000", "it cost 48,000"),
                            ("15 January 2026", "14 January 2026"), ("14 January 2026", "January 2026"), ("in 2023", "in 2022"), ("3 years", "3 weeks"), ("14 percent", "16.4 percent"), ("version 2.1.197", "version 2.1.196"),
                            ("seven weeks", "eight weeks"), ("125M calls", "12.5 million calls"), ("2.1 million", "2.4 million")):
            with self.subTest(claim=claim, text=text):
                self.assertEqual(len(self.lacks(claim, text)), 1)

    def test_a_true_sentence_about_a_fall_is_no_fault(self):
        """The sign counts, but a fall has many words, and a dash is not always a minus sign."""
        for verb in ("slid", "slipped", "plunged", "tumbled", "eased", "weakened by", "shed", "was off"):
            self.assertEqual(self.lacks(f"output {verb} 3.4 percent", "Output changed by -3.4 percent"), [], verb)
        for text in ("a margin of \u2212 3.4 percent", "margin: - 3,4 %", "The margin is \u20133.4 percent"):
            self.assertEqual(self.lacks("a margin of -3.4 percent", text), [], text)
        self.assertEqual(self.lacks("between 10 and 20 percent", "between 10 \u201320 percent"), [])
        for claim, text in (("a margin of 3.4 percent", "a margin of -3.4 percent"), ("a margin of -3.4 percent", "a margin of 3.4 percent"), ("a gain of 3.4 percent", "a change of \u22123.4 percent")):
            self.assertNotEqual(self.lacks(claim, text), [], claim)

    def test_a_loss_does_not_pass_for_a_gain(self):
        margin = "The operating margin was \u22123.4 percent"
        for claim, text in (("a margin of 3.4 percent", margin), ("The result was $48,200", "a result of -$48,200"), ("The result was 48,200 euros", "South: \u221248,200 euros"), ("a change of \u22123.4 percent", "Sales grew by 3.4 percent"),
                            ("11 degrees", "The lowest was \u201311 degrees")):
            with self.subTest(claim=claim, text=text):
                self.assertEqual(len(self.lacks(claim, text)), 1)
        for claim, text in (("a margin of \u22123.4 percent", margin), ("a margin of -3.4 percent", margin), ("a margin of minus 3.4 percent", margin), ("an operating loss of 3.4 percent", margin), ("sales fell by 3.4%", "Change in sales: \u22123.4 percent"),
                            ("a change of \u22123.4 percent", "Sales fell by 3.4 percent"), ("a balance of \u22122.1 billion", "The deficit was 2.1 billion"), ("\u2212$48,200", "a result of $-48,200"), ("about \u221250,000", "\u221248,000"),
                            ("from 2019 to 2025", "2019 \u20132025"), ("10 to 20 percent", "10-20 percent"), ("3.4 percent", "Growth\u20143.4 percent\u2014was slow"), ("19 cases", "COVID-19 cases, 19 of them")):
            with self.subTest(claim=claim, text=text):
                self.assertEqual(self.lacks(claim, text), [])
        self.save(MAKER)
        self.assertIn("\u221248,200 euros", self.check("South had a result of \u221248,200 euros.\n", 1))  # A large number is large with a minus sign too
        self.save(("https://a.example/x", "T", "P", "2024", "full", "", "The result was \u22123.4 million, then 5.5 million."))
        self.assertIn("8.9 million is not in the source, but it follows", self.check("It went from \u22123.4 million to 5.5 million, a change of 8.9 million [S1].\n"))

    def test_percentage_points_are_not_percent(self):
        for claim in ("rose by 2 percent", "rose by 2%"):
            self.assertEqual(self.lacks(claim, "The share rose by 2 percentage points to 14 percent"), [claim[8:]])
        self.assertEqual(self.lacks("2 percentage points", "rose by 2 percent"), ["2 percentage points"])
        for claim in ("2 percentage points", "2 pp", "a 2-percentage-point rise", "2 points", "14%", "2 % points"):
            with self.subTest(claim):
                self.assertEqual(self.lacks(claim, "The share rose by 2 percentage\npoints to 14 percent"), [])
        self.save(("https://a.example/x", "T", "P", "2024", "full", "", "The share rose by 2 percentage points."))
        self.assertIn("2 percent is there with percentage points, not with percent in S1", self.check("The share rose by 2 percent [S1].\n", 1))

    def test_a_number_beside_the_wrong_mark(self):
        self.save(MAKER, TESTED)
        self.assertIn("11 percent is not in S1, but it is in S2", self.check("Errors fell by 11 percent [S1] and by 14 percent [S2].\n", 1))
        self.quiet(self.check("Errors fell by 14 percent [S1] and, in the test [S2], by 11 percent over eight weeks.\n"))

    def test_a_number_that_follows_from_the_others_is_no_alarm_but_is_said(self):
        self.save(CUSTOMER)
        self.assertIn("14.3 percent is not in the source, but it follows from the other numbers", self.check("Errors fell from 2.1 to 1.8 per thousand, or 14.3 percent [S1].\n"))
        self.assertIn("41 percent is not in S1", self.check("Errors fell from 2.1 to 1.8 per thousand, or 41 percent [S1].\n", 1))
        self.save(("https://a.example/x", "T", "P", "2024", "full", "", "Messages stay for 7 days, at most 14 days, up to 1 MB."))
        self.assertIn("14 weeks is there with day, not with week in S1", self.check("Messages stay for 7 days, at most 14 weeks, up to 1 MB [S1].\n", 1))


class Marks(Folder):
    def test_a_mark_that_points_to_nothing(self):
        self.save(TESTED)
        self.assertIn("MARKS THAT POINT TO NOTHING (1)\n  line 1: S7 is not a saved source", self.check("Errors fell by 11 percent [S1, S7].\n", 1))

    def test_ways_to_write_a_mark(self):
        self.save(*SIX)
        for mark in ("[S4]", "[S4, S5]", "[S1][S4]", "[S3-S5]", "[S4, p. 2]", "\\[S4\\]", "([S4])", "[s4]", "([Shelf](https://shelfandbelt.example/tests/lumigrid))", "https://shelfandbelt.example/%74ests/lumigrid", "https://www.shelfandbelt.example/tests/lumigrid/", "[S1; S4]"):
            with self.subTest(mark):
                out = self.check(f"Error rates fell by 11 percent {mark}.\n")
                self.quiet(out)
                self.assertIn("1 claim(s) with a source", out)
                self.assertIn("1 claim(s) with a source", self.check(f"Error rates fell by 11 percent. {mark}\n"))

    def test_a_draft_that_somebody_else_wrote_with_numbered_notes_and_links(self):
        draft = ("Error rates fell by 11 percent [1]. The wall cost 58,000.[^2] Others [saw no measurable difference](https://pellagrove.example/papers/light-guided-picking).\n\n"
                 "[^2]: Tested, https://shelfandbelt.example/tests/lumigrid\n\n## References\n\n1. Shelf and Belt, 3 November 2025. https://shelfandbelt.example/tests/lumigrid\n")
        out = self.check(draft, 3)
        self.assertRegex(out, r"NOT CHECKED, because these are not saved[^\n]*\n  shelfandbelt\.example/tests/lumigrid  \(line 1\)\n  pellagrove\.example")
        self.assertNotIn("NOT IN THEIR SOURCE", out)
        self.save(TESTED, STUDY)
        out = self.check(draft, 1)
        self.assertIn("58,000 is not in S1", out)
        self.assertNotIn("11 percent is", out)

    def test_a_check_that_could_not_run_is_neither_fine_nor_refuted(self):
        self.save(FORUM, (*TESTED[:4], "summary", "", "The test found fewer errors."))
        out = self.check('A forum snippet speaks of "a price of 45,000" [S1]. A summary of the test says 11 percent [S2].\n', 3)
        self.quiet(out)
        self.assertRegex(out, r"NOT CHECKED\n  a quote is not in the part that is saved[^\n]*: line 1\n  a number or date is not in the part that is saved[^\n]*: line 1")
        self.assertIn("Quotes: 0 found, 0 not found, 1 not checked. Numbers and dates outside quotes: 0 found, 0 not found, 1 not checked", out)
        self.assertNotIn("refuted", out)

    def test_nothing_saved_is_not_a_pass(self):
        out = self.check("Error rates fell by 11 percent [S1].\n", 3)
        self.assertIn("against 0 source(s)", out)
        self.assertIn("Nothing could be compared", out)

    def test_a_claim_that_rests_on_a_snippet_has_to_say_so(self):
        self.save(FORUM)
        self.assertIn("line 1: rests only on a snippet (S1), and the text does not say so", self.check("One buyer paid about 30,000 [S1].\n", 1))
        self.quiet(self.check("One buyer paid about 30,000, according to a search snippet [S1].\n"))

    def test_the_full_text_of_the_same_page_replaces_a_summary(self):
        self.save((*TESTED[:4], "summary", "", "The test found fewer errors."), TESTED)
        self.quiet(self.check("Error rates fell by 11 percent [S1].\n"))

    def test_sources_with_one_origin_named_together(self):
        self.save(*SIX)
        self.assertIn("S1 and S3 count as one source, because they go back to the same origin", self.check("The wall works in the main warehouse [S1, S3].\n", 1))
        self.quiet(self.check("The wall works in the main warehouse [S1, S3]. Both rest on one source, Castelmoor.\n"))
        self.quiet(self.check("The maker says 14 percent [S1], a test says 11 percent [S4].\n"))


class Statements(Folder):
    def setUp(self):
        super().setUp()
        self.save(*SIX)

    def test_what_needs_a_source(self):
        for text in ("The wall pays for itself within nine months.", "It costs 52,000.", "It came to market on 3 May 2024.", "It is faster than paper lists.", "Lumigrid is the best light wall.", "Errors were halved.",
                     "Twelve percent of all orders were wrong.", "According to industry sources, errors fell by 41 percent."):
            with self.subTest(text):
                self.assertIn("NO SOURCE NAMED (1)", self.check(text + "\n", 1))

    def test_what_needs_none(self):
        for text in ("Does it reduce errors by 11 percent?", "I read 6 sources on 2 March 2026.", "As of 2 March 2026.", "**Date:** 2 March 2026", "No source gives a price for 2026.", "You should test it for eight weeks.",
                     "Ask Omberlyn for a test of eight weeks.", "Two reasons speak against it.", "The best way to find out is a test of your own.", "It runs on Windows 11 and Windows Server 2022, with ISO 27001.", "See Figure 3 and Section 4.2.", "The fix is described in #2460.",
                     "Whether it works longer than three months.", "# 5 facts from 2025", "```\nx = 41\n```", "<!-- 41 percent -->", "<!--\n41 percent\n-->", "It is a wall rather than a lamp."):
            with self.subTest(text):
                self.quiet(self.check(text + "\n", 3))

    def test_a_summary_that_repeats_a_claim_with_a_source_is_fine(self):
        body = "\n\nThe test found that errors fell by 11 percent over eight weeks [S4].\n"
        self.quiet(self.check("In short: errors fell by 11 percent." + body))
        self.assertIn("(12 percent)", self.check("In short: errors fell by 12 percent." + body, 1))
        self.assertIn("(eight weeks)", self.check("The wall pays for itself in eight weeks." + body, 1))

    def test_a_mark_covers_the_sentence_beside_it_only_if_the_number_is_there(self):
        self.quiet(self.check("The test ran for eight weeks. It counted the errors of 34 pickers [S4].\n"))
        self.assertIn("(nine weeks: not in S4 either, which is named next to it)", self.check("The test ran for nine weeks. It counted the errors of 34 pickers [S4].\n", 1))

    def test_tables_and_lists(self):
        table = "| What | Number |\n|---|---|\n| Pickers | 34 |\n| Price | 48,000 |\n| Weeks | 8 weeks |\n"
        self.assertRegex(self.check(table, 1), r"NO SOURCE NAMED \(1\)\n  line 3: the table has 3 row\(s\) with numbers and no source, up to line 5")
        self.quiet(self.check("The test in numbers [S4]:\n\n" + table))
        self.quiet(self.check(table + "\nSource: [S4]\n"))
        self.assertIn("line 4: 49,000 is not in S4", self.check(table.replace("48,000 |", "49,000 [S4] |").replace("34 |", "34 [S4] |").replace("8 weeks |", "8 weeks [S4] |"), 1))
        self.quiet(self.check("The test had [S4]:\n\n- 34 pickers\n- 120 light positions\n"))

    def test_headings_code_and_the_list_of_sources_are_left_out_and_counted(self):
        out = self.check("## 41 percent in 2023\n\nErrors fell by 11 percent [S4].\n\n```\n41 percent\n```\n\n**Sources**\n\n1. A paper from 2019, 41 pages\n2. Another, 17 May 2020\n")
        self.quiet(out)
        self.assertIn("Left out: code block (1), list of sources (1)", out)

    def test_an_unclosed_code_block_does_not_hide_the_rest_in_silence(self):
        self.assertIn("everything after line 3, because the code block or comment that starts there never ends", self.check("Errors fell by 11 percent [S4].\n\n```\nIt costs 52,000.\n", 3))


class Store(Folder):
    def test_sources_stay_outside_the_project_and_a_new_day_starts_a_new_folder(self):
        self.add(TESTED)
        self.assertEqual(list(self.here.iterdir()), [])
        [first] = (self.home / ".beast" / "research").glob("my-research-*/*")
        self.assertIn("error rates fell", (first / "S1.txt").read_text(encoding="utf-8"))
        self.assertIn("1 source(s) in", self.run_it("list"))
        self.add(TESTED, url="https://example.com/2")
        self.assertEqual(len(list(first.iterdir())), 2)
        os.utime(first, (time.time() - 90_000,) * 2)
        self.assertIn("2 source(s) in", self.run_it("list"))  # Reading goes on with the last one
        self.assertIn("Saved as S1", self.add(TESTED))
        self.assertEqual(len(list(first.parent.iterdir())), 2)
        self.add(TESTED, folder="research")
        self.assertIn("1 source(s) in research.", self.run_it("list"))  # From now on the folder in the project counts

    def test_a_source_is_saved_with_all_that_is_known_about_it(self):
        self.assertIn("Saved as S1: research/S1.txt", self.add(TESTED, folder="research"))
        text = (self.here / "research" / "S1.txt").read_text(encoding="utf-8")
        for part in ("url: " + TESTED[0], "date: 2025-11-03", "how: full", "origin: Shelf and Belt", TESTED[6].strip()):
            self.assertIn(part, text)
        self.assertRegex(text, r"\nread: 20\d\d-\d\d-\d\d\n")
        self.quiet(self.check("Error rates fell by 11 percent [S1].\n"))

    def test_nearly_the_same_text_is_said_at_once(self):
        self.add(MAKER)
        self.assertRegex(self.add(PRESS), r"Saved as S2[^\n]*\n- NEARLY THE SAME TEXT as S1: \d\d%")
        self.assertNotIn("SAME", self.add(CUSTOMER))

    def test_what_is_not_known_has_to_be_said(self):
        for missing in ("--date", "--how", "--title", "--publisher", "--url"):
            given = [x for k, v in (("--date", "unknown"), ("--how", "full"), ("--title", "T"), ("--publisher", "P"), ("--url", "U")) if k != missing for x in (k, v)]
            self.assertIn("required: " + missing, self.run_it("add", "-", *given, data="text", code=2))
        self.assertIn("or unknown", self.add(TESTED, date="last May", code=2))
        self.add(TESTED, date="2025-11")

    def test_list_marks_missing_and_old_dates_summaries_and_copies(self):
        self.assertIn("Nothing is saved in research yet", self.run_it("list", "--folder", "research", code=3))
        self.save(*SIX, ("https://b.example", "Old", "Q", "2009", "summary", "", "Some old words."))
        out = self.run_it("list", "--older-than", "60")
        for text in ("- no date: S6\n", "- older than 60 months: S7\n", "- not the full text: S6, S7\n", "- origin unknown: S6, S7\n", "NO DATE  SNIPPET  Aisle Talk", "2009 (OLD)  SUMMARY"):
            self.assertIn(text, out)
        self.assertRegex(out, r"- count as one: S1 and S2 \(\d\d% of the text is the same and they go back to the same origin\), S1 and S3 \(they go back to the same origin\)")

    def test_a_web_page_is_reduced_to_its_text(self):
        page = ("<!DOCTYPE html><html><head><title>T</title><style>p{color:#41}</style><script>var x = 'fell by 41 percent';</script></head><body><nav><a href='/'>Home 99</a></nav><!-- 98 percent -->"
                "<p>Error rates fell by <b>11</b>&nbsp;percent\nover eight weeks.<sup>3</sup></p><table><tr><td>Price</td><td>48,000</td></tr></table><p>It didn&#8217;t help at night.</p></body></html>")
        self.assertIn("the text of the web page", self.add((*TESTED[:6], page), folder="research"))
        text = (self.here / "research" / "S1.txt").read_text(encoding="utf-8").split("\n\n", 1)[1]
        self.assertNotRegex(text, r"[<>{}]|41|98|99")
        self.assertIn("| Price | 48,000", text)
        self.quiet(self.check('It says: "Error rates fell by 11 percent over eight weeks" and "It didn\'t help at night" [S1].\n'))

    def test_what_is_no_text_is_refused_and_nothing_is_saved(self):
        for data in (b"", b" \n ", b"%PDF-1.7 abc", b"\x89PNG\x00\x01\x02" * 50, b"...!"):
            with self.subTest(data[:8]):
                self.run_it("add", "-", "--url", "u", "--title", "t", "--publisher", "p", "--date", "unknown", "--how", "full", data=data, code=1)
        self.assertIn("missing.txt could not be read as text. It is missing", self.run_it("add", "missing.txt", "--url", "u", "--title", "t", "--publisher", "p", "--date", "unknown", "--how", "full", code=1))
        self.assertIn(". could not be read as text", self.run_it("check", ".", code=1))
        self.assertIn("Nothing was saved. There is no text in it", self.add((*TESTED[:6], "<html><script>x = 1</script></html>"), code=1))
        self.assertFalse((self.here / "research").exists())

    def test_a_short_page_is_questioned(self):
        self.assertIn("an error, a sign-in or a cookie notice?", self.add((*TESTED[:6], "Please turn on JavaScript to see this page.")))

    def test_helpers_that_save_at_the_same_time_do_not_overwrite_each_other(self):
        self.add(TESTED, folder="research")
        before, research.load = research.load, lambda folder: []  # What the second helper sees if both start at the same moment
        try:
            self.assertIn("Saved as S2", self.add(STUDY, folder="research"))
        finally:
            research.load = before
        self.assertIn("34 pickers", (self.here / "research" / "S1.txt").read_text(encoding="utf-8"))

    def test_a_file_that_a_person_put_there_and_a_damaged_one(self):
        folder = self.here / "research"
        folder.mkdir()
        (folder / "S1.txt").write_text("Error rates fell by 11 percent.", encoding="utf-8")
        (folder / "S2.txt").write_bytes(b"\x00\x01\x02" * 100)
        (folder / "S3.txt").mkdir()
        (folder / "notes.md").write_text("mine", encoding="utf-8")
        self.assertIn("3 source(s)", self.run_it("list"))
        self.quiet(self.check("Error rates fell by 11 percent [S1].\n"))
        self.assertIn("NOT CHECKED\n  a number or date is not in the part that is saved", self.check("Error rates fell by 12 percent [S2].\n", 3))


class Safety(Folder):
    def test_secrets_and_terminal_codes_are_not_printed(self):
        token = "gh" + "p_" + "aB3dE5fG7hJ9" * 3
        self.add((*TESTED[:6], f"The sample key is {token} and errors fell by 11 percent.\x1b[31m\u202e hidden\u200b"))
        out = self.check(f'It says "the sample key is {token} and errors fell by 12 percent" [S1].\n', 1) + self.run_it("list")
        for bad in (token, "\x1b", "\u202e", "\u200b"):
            self.assertNotIn(bad, out)

    def test_other_encodings_and_line_ends(self):
        text = "The caf\u00e9 paid 1,200 \u20ac.\r\nErrors fell\r\nby 11 percent."
        for n, data in enumerate((text.encode("utf-8-sig"), text.encode("utf-16"), text.encode("cp1252")), 1):
            self.run_it("add", "-", "--url", f"u{n}", "--title", "t", "--publisher", "p", "--date", "unknown", "--how", "full", data=data, program=True)
            self.quiet(self.run_it("check", "-", program=True, data=f'It says "The caf\u00e9 paid 1,200 \u20ac. Errors fell by 11 percent" [S{n}].\r\nIt cost \u20ac1200 [S{n}].\r\n'.encode("utf-8")))

    def test_files_with_strange_names(self):
        for name in ("a b\u00e9'q.md", "-x.md"):
            (self.here / name).write_text("Errors fell by 11 percent [S1].\n", encoding="utf-8")
            self.assertIn(name, self.run_it("check", "--", name, code=3, program=True))

    def test_the_script_never_goes_online(self):
        self.assertFalse(re.search(r"^\s*(?:import|from)\b.*\b(?:socket|http|ftplib|smtplib|subprocess|urllib|webbrowser)\b", SCRIPT.read_text(encoding="utf-8"), re.M))

    def test_a_long_report_is_cut_and_says_so(self):
        self.save(TESTED)
        draft = "\n\n".join(f"The price in this shop is {n}7,000 [S1]." for n in range(10, 60))
        out = self.check(draft, 1)
        self.assertIn("and 30 more, shown with --all", out)
        self.assertLess(len(out), 8_000)
        self.assertNotIn("more, shown with --all", self.check(draft, 1, "--all"))

    def test_a_reader_that_stops_early_is_no_fault(self):
        self.save(TESTED)
        for args in (["list"], ["check", "research/S1.txt"]):
            run = subprocess.Popen([sys.executable, str(SCRIPT), *args], cwd=self.here, env={**ENV, "HOME": str(self.home), "USERPROFILE": str(self.home)}, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            run.stdout.close()  # As with `| head`
            with run.stderr:
                self.assertEqual(run.stderr.read(), b"")
            run.wait(60)

    def test_time_grows_with_the_length_of_a_hostile_text_and_not_with_its_square(self):
        self.save(TESTED)
        source = research.Source(self.here / "research" / "S1.txt")

        def seconds(part, size):
            text, start = (part * (size // len(part) + 1))[:size], time.process_time()
            draft = research.Draft(research.plain(text))
            research.resolve(draft, [source])
            for u in draft.units:
                research.compare(u, [source], lambda *_: None, collections.defaultdict(set), collections.Counter())
                research.unsupported(u, [({"error"}, [])], draft.code)
            research.page_text(text)
            (self.here / "research" / "S9.txt").write_text(text, encoding="utf-8")
            other = research.Source(self.here / "research" / "S9.txt")
            other.index, other.best({"error"}), research.copied(source, other)
            return time.process_time() - start

        for part in ('"', "'a ", "[S1", "[S1] ", "[", "](", "[a](http://x", "1,", "1 ", "1.1.", "one ", "two hundred ", "<", "<a ", "<!--", "<script>", "</p", "&amp", "*", "_a_ ", "`", "|", "| - ", "> ", "- ", "# ", "a.", ". ",
                     "A. ", "!?", "\x01", "12 May ", "$", "```\n", "~~~a\n", "https://", "\u00ab ", "S1", "-", "=\n", "4/", "\u0b95", "a", " ", "\n", "no ", "the most ", "better than ", "1. ", "[1]: http://a.b ", "(\x01, ",
                     "- 5 [S1]\n", "Error 7. ", "| 5 |\n", "\u201ca b c\u201d ", " -5", "\u2212$", "minus 1 ", "loss 5 ", "2 percentage "):
            with self.subTest(part):
                short, long = seconds(part, 2_500), seconds(part, 20_000)
                self.assertLess(long, max(short, 0.01) * 8 * 3, (short, long))


if __name__ == "__main__":
    unittest.main()
