"""Open orders as CSV on standard output."""
import csv
import json
import sys


def rows(orders):
    for order in orders:
        if order["state"] == "open":
            yield [order["id"], order["customer"], order["date"], f"{order['total']:.2f}"]


def main(path, out=sys.stdout):
    with open(path, encoding="utf-8") as f:
        orders = json.load(f)
    writer = csv.writer(out)
    writer.writerow(["id", "customer", "date", "total"])
    for row in rows(orders):
        writer.writerow(row)


if __name__ == "__main__":
    main(sys.argv[1])
