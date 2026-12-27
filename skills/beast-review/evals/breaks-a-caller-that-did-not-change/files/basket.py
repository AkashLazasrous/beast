from prices import price_of


def total(items):
    return round(sum(price_of(name) * count for name, count in items), 2)
