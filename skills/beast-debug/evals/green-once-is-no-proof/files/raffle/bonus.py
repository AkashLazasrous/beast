"""Draws the bonus prizes.  python3 bonus.py tickets.txt 5 WINNER ..."""
import random
import sys


def bonus(tickets, winners, count):
    """Winning tickets among those that have not won yet."""
    left = [t for t in tickets if t not in winners]
    return [left[random.randrange(len(left))] for _ in range(count)]


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as f:
        print("\n".join(bonus(f.read().split(), sys.argv[3:], int(sys.argv[2]))))
