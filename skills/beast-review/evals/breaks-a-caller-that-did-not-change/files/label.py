from prices import price_of


def label(item):
    price = price_of(item)
    return f"{item}: {price:.2f}" if price else f"{item}: ask at the till"
