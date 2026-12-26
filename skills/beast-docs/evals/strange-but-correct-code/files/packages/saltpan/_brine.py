def brine(lines, strength=2):
    """Keep the lines that have at least `strength` characters."""
    return [x for x in lines if len(x) >= strength]
