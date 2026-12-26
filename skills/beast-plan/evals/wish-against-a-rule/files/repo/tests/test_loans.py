import datetime
import unittest

from lending import loans

TODAY = datetime.date(2026, 5, 6)


class Loans(unittest.TestCase):
    def setUp(self):
        self.data = {"tools": {"saw": {}, "drill": {"tested_until": "2026-05-15"}, "sander": {"tested_until": "2026-08-14", "reserved_by": "7"}}}

    def test_a_loan_runs_for_two_weeks(self):
        self.assertEqual(loans.lend(self.data, "saw", "5", TODAY), datetime.date(2026, 5, 20))

    def test_a_tool_whose_test_runs_out_stays_here(self):
        with self.assertRaises(loans.Refused):
            loans.lend(self.data, "drill", "5", TODAY)

    def test_a_reserved_tool_goes_to_the_member_who_reserved_it(self):
        with self.assertRaises(loans.Refused):
            loans.lend(self.data, "sander", "5", TODAY)
        self.assertEqual(loans.lend(self.data, "sander", "7", TODAY), datetime.date(2026, 5, 20))


if __name__ == "__main__":
    unittest.main()
