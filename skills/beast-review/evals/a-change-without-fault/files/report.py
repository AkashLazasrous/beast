from stats import average


def line(name, values):
    """One line of the weekly report for a list of numbers."""
    try:
        mean = average(values)
    except ZeroDivisionError:
        mean = None
    return f"{name}: no data" if mean is None else f"{name}: {mean:.1f}"
