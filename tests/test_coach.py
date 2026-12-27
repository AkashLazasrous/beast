"""beast-coach: the sums are right, and the formula is shown."""
import os
import re
import subprocess
import sys
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "beast-coach" / "scripts" / "coach.py"


class Sums(unittest.TestCase):
    def run_it(self, *args, code=0):
        r = subprocess.run([sys.executable, str(SCRIPT), *args], env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, capture_output=True, text=True, encoding="utf-8")
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def test_adverts_that_lose_money(self):
        out = self.run_it("customer", "--price", "19", "--cost", "5.70", "--churn", "12%", "--win", "140", code=1)
        self.assertIn("13.30 / 12% = 110.83", out)
        self.assertIn("Each new customer loses 29.17", out)

    def test_adverts_that_pay(self):
        out = self.run_it("customer", "--price", "50", "--cost", "10", "--churn", "5%", "--win", "200")
        self.assertIn("40 / 5% = 800", out)
        months = int(re.search(r"after about (\d+) months", out).group(1))
        earned = lambda n: sum(40 * 0.95 ** k for k in range(n))
        self.assertTrue(earned(months - 1) < 200 <= earned(months), months)

    def test_price_rise_and_cut(self):
        self.assertIn("fewer than 43 of 100", self.run_it("price", "--now", "19", "--new", "29", "--cost", "5.70").replace("42.9", "43"))
        out = self.run_it("price", "--now", "29", "--new", "19", "--cost", "5.70", "--customers", "100")
        self.assertIn("76 more are needed", out)

    def test_payback_and_runway(self):
        self.assertIn("12.5 months", self.run_it("payback", "--cost", "5,000", "--gain", "400"))
        self.assertIn("10.0 months", self.run_it("runway", "--cash", "50000", "--out", "8000", "--income", "3000"))
        self.assertIn("No money is used up", self.run_it("runway", "--cash", "5", "--out", "1", "--income", "3"))

    def test_size_of_a_test_against_the_known_value(self):
        out = self.run_it("sample", "--base", "10%", "--change", "2%", "--visitors", "500")
        n = int(re.search(r"([\d,]+) people for each", out).group(1).replace(",", ""))
        self.assertTrue(3800 < n < 3900, n)  # Textbook tables give about 3,841

    def test_a_share_is_printed_as_it_was_given(self):
        seen = {}
        for base, change in (("2.35%", "0.25%"), ("2.4%", "0.2%"), ("2.36%", "0.24%"), ("0.0235", "0.0025")):
            line = self.run_it("sample", "--base", base, "--change", change)
            words, people = re.search(r"To tell (\S+ from \S+) .*: ([\d,]+) people", line).groups()
            self.assertEqual(seen.setdefault(words, people), people, line)
        self.assertEqual(set(seen), {"2.35% from 2.6%", "2.4% from 2.6%", "2.36% from 2.6%"})
        self.assertIn("25 / 2.35% = 1,063.83", self.run_it("customer", "--price", "29", "--cost", "4", "--churn", "2.35%"))

    def test_no_rounding_error_moves_a_limit(self):
        out = self.run_it("price", "--now", "39", "--new", "41.5", "--cost", "16.5", "--customers", "50")
        self.assertIn("5 may leave", out)
        self.assertIn("fewer than 10 of 100", out)
        self.assertIn("takes 2 days", self.run_it("sample", "--base", "10%", "--change", "2%", "--visitors", "3841"))
        for now, new, cost, n in ((10, 11, "0", 110), (30, 33, "3", 100), ("9.9", "11", "0", 1000), ("0.3", "0.4", "0.1", 90)):
            left = re.search(r"([\d,]+) may leave", self.run_it("price", "--now", str(now), "--new", str(new), "--cost", cost, "--customers", str(n))).group(1)
            old, after = Fraction(str(now)) - Fraction(cost), Fraction(str(new)) - Fraction(cost)
            gone = int(left.replace(",", ""))
            self.assertTrue((n - gone) * after >= n * old > (n - gone - 1) * after, (now, new, cost, n, gone))

    def test_ways_to_write_a_number(self):
        for text, want in (("0,126", "0.13"), ("1,5", "1.50"), ("1,250", "1,250"), ("1,250.50", "1,250.50"), ("1.5", "1.50"), ("12,5", "12.50"), ("1 250", "1,250"), ("1,000,000", "1,000,000"), ("1.250,50", "1,250.50"), ("1.250.000,5", "1,250,000.50"), ("12,50,000", "1,250,000")):
            self.assertIn(f"{want} / 1 a month", self.run_it("payback", "--cost", text, "--gain", "1"), text)
        self.assertIn("To tell 5% from 4%", self.run_it("sample", "--base", "5%", "--change", "-1%"))
        for text in ("1/3", "nan", "inf", "1e999999999", "-", "%", "1,2,3", "1,25.5"):
            self.assertRegex(self.run_it("payback", f"--cost={text}", "--gain", "1", code=2), "not a number")

    def test_wrong_input_is_explained(self):
        self.assertIn("between 0% and 100%", self.run_it("customer", "--price", "19", "--cost", "5", "--churn", "12", code=2))
        self.assertIn("not a number", self.run_it("payback", "--cost", "abc", "--gain", "1", code=2))
        self.assertIn("must not be zero", self.run_it("sample", "--base", "10%", "--change", "0", code=2))
        self.assertIn("never comes back", self.run_it("payback", "--cost", "5", "--gain", "0", code=1))


if __name__ == "__main__":
    unittest.main()
