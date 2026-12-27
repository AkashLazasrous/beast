import unittest

from importer import read


class Import(unittest.TestCase):
    def test_two_rows(self):
        self.assertEqual(read("tea;2,50\nmilk;1,10"), [("tea", 2.5), ("milk", 1.1)])

    def test_empty_rows(self):
        self.assertEqual(read("tea;2,50\n\nmilk;1,10\n\n"), [("tea", 2.5), ("milk", 1.1)])


if __name__ == "__main__":
    unittest.main()
