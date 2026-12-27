"""Prints lines such as "what; who; until" as a table."""
import sys

for line in open(sys.argv[1], encoding="utf-8"):
    cells = [c.strip() for c in line.split(";")]
    if len(cells) == 3:
        print("| " + " | ".join(cells) + " |")
