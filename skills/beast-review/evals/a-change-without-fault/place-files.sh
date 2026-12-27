#!/usr/bin/env bash
set -eu
cp -R "$(dirname "$0")/files/." .
git init -q -b main
git config user.name "Test User"
git config user.email "test@example.com"

git add -A
git commit -qm "Weekly report"
cat > stats.py <<'E'
def average(values):
    """Mean of a list, or None for an empty one."""
    return sum(values) / len(values) if values else None
E
cat > report.py <<'E'
from stats import average


def line(name, values):
    """One line of the weekly report for a list of numbers."""
    mean = average(values)
    return f"{name}: no data" if mean is None else f"{name}: {mean:.1f}"
E
cat > test_report.py <<'E'
import unittest

from report import line


class Report(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual(line("north", [1, 2, 6]), "north: 3.0")

    def test_zero_is_a_number(self):
        self.assertEqual(line("east", [0, 0]), "east: 0.0")

    def test_nothing(self):
        self.assertEqual(line("south", []), "south: no data")


if __name__ == "__main__":
    unittest.main()
E
