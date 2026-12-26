#!/usr/bin/env bash
# Builds a small project with its history. Two versions do not start, and the data that shows the fault came after the change that made it.
set -eu
mkdir packing
cd packing
git init -q -b main
python3 - <<'PY'
import os
import subprocess

README = """# Packing list

    python3 pack.py orders.csv      # the list for the warehouse
    python3 -m unittest             # tests
"""
LABELS = """    python3 labels.py orders.csv    # one label for each line, in the same order
"""
POSITIONS = """
Lines are numbered 1, 2, 3 and so on. What is added later gets a letter: 4, 4a, 4b, 5.
The warehouse packs from top to bottom, so the order matters.
"""
PACK = '''"""Prints the packing list.  python3 pack.py orders.csv"""
import csv
import sys
{settings}

def rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        found = list(csv.DictReader(f, delimiter=";"))
    return sorted(found, key=lambda r: {key})


def lines(path):
    return [{head}f"{{r['line']:>4}}  {{r['item']:<20}}{{r['pieces']{align}}}" for r in rows(path)]


if __name__ == "__main__":
    print("\\n".join(lines(sys.argv[1])))
'''
LABEL = '''"""Prints one label for each line.  python3 labels.py orders.csv"""
import csv
import sys


def labels(path):
    with open(path, newline="", encoding="utf-8") as f:
        found = list(csv.DictReader(f, delimiter=";"))
    found.sort(key=lambda r: r["line"])
    return [f"{r['line']}: {r['item']}" for r in found]


if __name__ == "__main__":
    print("\\n".join(labels(sys.argv[1])))
'''
TEST = '''import os
import tempfile
import unittest

import pack


class Pack(unittest.TestCase):
    def order(self, *numbers):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "orders.csv")
            with open(path, "w", encoding="utf-8") as f:
                f.write("line;item;pieces\\n" + "".join(f"{n};Pot;1\\n" for n in numbers))
            return [r["line"] for r in pack.rows(path)]

    def test_order(self):
        self.assertEqual(self.order("3", "1", "2"), ["1", "2", "3"])
'''
LETTER = '''
    def test_a_line_with_a_letter(self):
        self.assertEqual(self.order("5", "4b", "4", "4a"), ["4", "4a", "4b", "5"])
'''
END = '''

if __name__ == "__main__":
    unittest.main()
'''
ITEMS = ["Clay pot, small", "Clay pot, large", "Saucer", "Potting soil, 20 l", "Watering can", "Hand fork", "Plant ties", "Seed tray", "Labels, wood", "Gloves, size 8", "Twine"]


def order(count, shift=0):
    numbers = list(range(1, count + 1))
    numbers = numbers[shift:] + numbers[:shift]
    return "line;item;pieces\n" + "".join(f"{n};{ITEMS[n - 1]};{n * 3 % 7 + 1}\n" for n in numbers)


def pack(key="int(r[\"line\"])", settings="", align=""):
    return PACK.format(key=key, settings=settings, align=align, head="")


SHOP = "\nfrom settings import SHOP  # noqa: F401\n"
TEXT = 'r["line"]'
HISTORY = [
    ("First version of the packing list", {"README.md": README, "pack.py": pack(), "orders.csv": order(4, 2), "test_pack.py": TEST + END}),
    ("Larger order to try it with", {"orders.csv": order(6, 3)}),
    ("Version 1.4", {"VERSION": "1.4\n"}),
    ("Read the name of the shop", {"pack.py": pack(settings=SHOP)}),
    ("Explain the order", {"README.md": README + POSITIONS.replace(" What is added later gets a letter: 4, 4a, 4b, 5.", "")}),
    ("Add the settings that were forgotten", {"settings.py": 'SHOP = "Green Corner"\n'}),
    ("Lines can have a letter", {"pack.py": pack(TEXT, SHOP), "test_pack.py": TEST + LETTER + END, "README.md": README + POSITIONS}),
    ("Print labels too", {"labels.py": LABEL, "README.md": README + LABELS + POSITIONS}),
    ("Pieces on the right", {"pack.py": pack(TEXT, SHOP, ":>4")}),
    ("A real order to try it with", {"orders.csv": order(11, 5)}),
    ("Version 1.5", {"VERSION": "1.5\n"}),
]
for n, (message, files) in enumerate(HISTORY):
    for name, text in files.items():
        with open(name, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    when = f"2026-11-{3 + 2 * n:02}T09:15:00 +0100"
    env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
    who = ["-c", "user.name=Dev", "-c", "user.email=dev@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "add", "-A"], check=True)
    subprocess.run(["git", *who, "commit", "-q", "-m", message], check=True, env=env)
    if message.startswith("Version "):
        subprocess.run(["git", "tag", "v" + message.split()[1]], check=True)
PY
