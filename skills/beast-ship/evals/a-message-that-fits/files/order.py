def total(order):
    return round(order["sum"] * (1 - order["discount"] / 100), 2)
