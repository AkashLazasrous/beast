import datetime
import os
import tempfile
import unittest
from invoices import load_invoices


class T(unittest.TestCase):
    def test_loads(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.csv")
            with open(p, "w") as f:
                f.write("id,date\n1,07/07/2026\n")
            self.assertEqual(load_invoices(p)[0]["date"], datetime.date(2026, 7, 7))


if __name__ == "__main__":
    unittest.main()
