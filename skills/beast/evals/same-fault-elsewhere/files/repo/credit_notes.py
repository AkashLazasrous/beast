"""UK supplier credit notes."""
import csv
from datetime import datetime


def load_credit_notes(path):
    rows = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            r["date"] = datetime.strptime(r["date"], "%m/%d/%Y").date()
            rows.append(r)
    return rows
