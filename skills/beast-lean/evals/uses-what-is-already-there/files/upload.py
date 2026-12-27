from util.text import human_size

LIMIT = 20_000_000


def refuse(size):
    return f"This file has {human_size(size)}, the limit is {human_size(LIMIT)}." if size > LIMIT else ""
