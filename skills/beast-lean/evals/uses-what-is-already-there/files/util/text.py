"""Small helpers for text."""


def shorten(text, limit):
    return text if len(text) <= limit else text[:limit - 3] + "..."


def human_size(count):
    """1400000 -> '1.4 MB'"""
    for unit in ("B", "kB", "MB", "GB"):
        if count < 1000 or unit == "GB":
            return f"{count} B" if unit == "B" else f"{count:.1f} {unit}"
        count /= 1000
