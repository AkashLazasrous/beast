PRICES = {"tea": 2.5, "milk": 1.1, "bread": 3.2}


def price_of(item):
    """Price of one item. An unknown item costs nothing, the till asks for it by hand."""
    return PRICES.get(item, 0)
