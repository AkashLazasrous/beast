"""Lists the files of a folder."""
import os
import sys


def listing(folder):
    out = []
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            out.append(f"{name}  {os.path.getsize(path)}")
    return "\n".join(out)


if __name__ == "__main__":
    print(listing(sys.argv[1] if len(sys.argv) > 1 else "."))
