import contextlib
import io
import unittest

import bus


class Bus(unittest.TestCase):
    def test_table(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(bus.main([]), 0)
        self.assertIn("9:05", out.getvalue())


if __name__ == "__main__":
    unittest.main()
