#!/usr/bin/env python3
"""Build the files for people who do not use the plugin. Standard library only.

    python3 tools/package.py FOLDER

beast.skill        the whole family in one skill, for Claude apps that take a single upload
beast-NAME.skill   one member alone

An upload accepts only a few keys at the top of SKILL.md and only one SKILL.md in each package, so the other keys are left out
and the family lies in family/ as guide.md. Tests and test cases stay out. The same input always gives the same files.
"""
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"
KEYS = ("name", "description", "license", "compatibility", "metadata")
TEXT = (".md", ".py", ".json", ".txt", ".css", ".html", ".svg", ".sh")
STYLE = re.compile(r"(?m) To keep it on, the user can choose the style .*$")  # Only the plugin has a style
NEEDS_CLAUDE_CODE = {"beast-brief", "beast-doctor", "beast-recall", "beast-ship"}  # They read this computer's sessions, settings or repositories


def split(text):
    """(top part, body) of a SKILL.md."""
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        sys.exit("A SKILL.md has no top part.")
    return m.group(1), text[m.end():]


def top(text):
    """The keys that an upload accepts, with the lines that belong to them."""
    out, keep = [], False
    for line in text.split("\n"):
        key = re.match(r"([A-Za-z-]+):", line)
        keep = key.group(1) in KEYS if key else keep
        out += [line] if keep else []
    if not any(x.startswith("license:") for x in out):
        out.append("license: MIT")
    return "---\n" + "\n".join(out) + "\n---\n"


def body(text):
    """Without the lines about text that was typed after a command, which only Claude Code fills in."""
    text = re.sub(r'(?m)^The user\'s text stands after the command.*"\$0".*\n\n?', "", text)
    text = STYLE.sub("", text)
    return re.sub(r'which begins with "\$0"\. If a dollar sign and a zero still stand there, none was given:', "or, if none is given,", text).replace("`/beast`, or,", "`/beast`, or")


def files(folder):
    """{path inside the skill: bytes}"""
    out = {}
    for path in sorted(folder.rglob("*")):
        parts = path.relative_to(folder).parts
        if not path.is_file() or path.is_symlink() or parts[0] in ("evals", "tests") or "__pycache__" in parts or path.suffix in (".pyc", ".orig", ".rej") or path.name.endswith("~") or any(p.startswith(".") for p in parts):
            continue
        data = path.read_bytes()
        out["/".join(parts)] = data.replace(b"\r\n", b"\n") if path.suffix in TEXT else data
    return out


def single(name):
    """One skill as it is uploaded."""
    out = files(SKILLS / name)
    head, rest = split(out["SKILL.md"].decode("utf-8"))
    out["SKILL.md"] = (top(head) + body(rest)).encode("utf-8")
    return out


def members():
    return sorted(p.parent.name for p in SKILLS.glob("beast-*/SKILL.md"))


def whole():
    """The manager with its family inside."""
    out = single("beast")
    for name in members():
        for path, data in files(SKILLS / name).items():
            if path == "SKILL.md":
                head, rest = split(data.decode("utf-8"))
                about = next(x for x in head.split("\n") if x.startswith("description:"))
                rest = STYLE.sub("", rest).replace("/SKILL.md`", "/guide.md`")
                path, data = "guide.md", f"---\nname: {name}\n{about}\n---\n{rest}".encode("utf-8")
            out[f"family/{name}/{path}"] = data
    return out


def write(target, name, content):
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as box:
        for path in sorted(content, key=lambda p: (p != "SKILL.md", p)):
            info = zipfile.ZipInfo(f"{name}/{path}", (2026, 1, 1, 0, 0, 0))
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, (0o755 if path.endswith((".py", ".sh")) else 0o644) << 16
            box.writestr(info, content[path])


def main():
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        sys.exit(__doc__)
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    todo = {"beast": whole(), **{n: single(n) for n in members() if n not in NEEDS_CLAUDE_CODE}}
    for name, content in todo.items():
        write(folder / f"{name}.skill", name, content)
        print(f"{name}.skill: {len(content)} files, {(folder / f'{name}.skill').stat().st_size // 1024} kB")


if __name__ == "__main__":
    main()
