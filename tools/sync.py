#!/usr/bin/env python3
"""Copy tools/shared.py into every skill that uses it. `--check` only reports copies that differ."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "tools" / "shared.py"


def copies():
    return sorted((ROOT / "skills").glob("*/scripts/shared.py"))


def main():
    wanted = SOURCE.read_bytes().replace(b"\r\n", b"\n")
    different = [p for p in copies() if p.read_bytes().replace(b"\r\n", b"\n") != wanted]
    if "--check" not in sys.argv[1:]:
        for path in different:
            path.write_bytes(wanted)
    for path in different:
        print(("differs: " if "--check" in sys.argv[1:] else "updated: ") + path.relative_to(ROOT).as_posix())
    print(f"{len(copies())} copies, {len(different)} " + ("different" if "--check" in sys.argv[1:] else "updated"))
    return 1 if different and "--check" in sys.argv[1:] else 0


if __name__ == "__main__":
    sys.exit(main())
