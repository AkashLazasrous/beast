"""Departures of line 7."""
import sys

TABLE = ["6:35", "7:05", "9:05", "10:05", "12:35", "17:05", "21:45"]


def main(args):
    print("\n".join(TABLE))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
