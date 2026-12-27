"""Cleans address lines."""
import importlib

_LAZY = {"brine": "_brine"}


def rinse(line, *, keep_case=False):
    """Remove spaces around a line, and write it small unless keep_case is set."""
    return line.strip() if keep_case else line.strip().lower()


def __getattr__(name):
    if name in _LAZY:
        return getattr(importlib.import_module("." + _LAZY[name], __name__), name)
    raise AttributeError(name)
