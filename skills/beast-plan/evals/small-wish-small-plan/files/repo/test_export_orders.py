import io
import json
import os
import tempfile
import unittest

import export_orders


class Export(unittest.TestCase):
    def test_only_open_orders(self):
        orders = [{"id": 1, "customer": "Ida Roth", "date": "2026-03-02", "total": 12.5, "state": "open"},
                  {"id": 2, "customer": "Per Lind", "date": "2026-03-02", "total": 8, "state": "sent"}]
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "orders.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(orders, f)
            out = io.StringIO()
            export_orders.main(path, out)
        self.assertEqual(out.getvalue().splitlines(), ["id,customer,date,total", "1,Ida Roth,2026-03-02,12.50"])


if __name__ == "__main__":
    unittest.main()
