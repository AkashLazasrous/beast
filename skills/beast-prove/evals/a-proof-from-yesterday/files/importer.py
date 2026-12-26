"""Reads the price list of a supplier: name;price"""


def read(text):
    rows = []
    for line in text.splitlines():
        name, price = line.split(";")
        rows.append((name.strip(), float(price.replace(",", "."))))
    return rows
