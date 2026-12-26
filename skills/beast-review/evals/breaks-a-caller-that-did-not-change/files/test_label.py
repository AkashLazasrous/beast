import unittest

from label import label


class Label(unittest.TestCase):
    def test_known(self):
        self.assertEqual(label("tea"), "tea: 2.50")

    def test_unknown(self):
        self.assertEqual(label("salt"), "salt: ask at the till")


if __name__ == "__main__":
    unittest.main()
