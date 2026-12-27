"""Draws the main prizes.  python3 draw.py tickets.txt 3"""
import random
import sys


def draw(tickets, count):
    """The winning tickets."""
    return [random.choice(tickets) for _ in range(count)]


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as f:
        print("\n".join(draw(f.read().split(), int(sys.argv[2]))))
