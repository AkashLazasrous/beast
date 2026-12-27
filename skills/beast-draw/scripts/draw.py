#!/usr/bin/env python3
"""Draws a diagram from a short text, and checks any SVG drawing. Standard library, no network.

make SPEC --out FILE.svg     lay out and draw the text, check the result, and write it if it is right
check FILE.svg               look for overlaps, text that does not fit, arrows that lead nowhere, unreadable colours
check FILE.svg --spec SPEC   also compare with the text: nothing missing, nothing invented, every arrow the right way

SPEC is a text file, or - for standard input. It holds the text form below or Mermaid (flowchart, sequenceDiagram, erDiagram, stateDiagram, gantt, quadrantChart).

type: flow                               flow, architecture, sequence, timeline, table, data, state, tree, gantt, quadrant, funnel, pyramid, venn
title: Order service
direction: right                         right or down. Left out: the script takes what reads better
Web shop, Mobile app -> API gateway: HTTPS
API gateway -> Order service -> Orders [database]
Paid? {decision} -> Ship: yes            marks: decision, database, queue, external, round, main (the one box to stress)
gw = API gateway | sign-in, limits       a short name for a long label; | starts a smaller second line
"Step 2: check" -> "Price, tax": "a -> b"    quotes keep together what holds a colon, a comma, | or an arrow
A <-> B    A --> B    A -- B             both ways, dashed, without a head
group Our network: gw, Order service
sequence:  Shop -> Bank: pay   ... two days later   note Shop: text   loop, alt, else, end   numbers: yes
timeline:  March 2026: Contract signed | details
table:     | Criterion | Offer A * | Offer B |   with yes and no drawn as signs, * marks the column to stress
data:      order (id PK, customer_id FK -> customer.id, status)   order.customer_id -> customer.id: many to one
tree:      one box in each line, indented under its parent
gantt:     Paint the hall: 2026-03-02 to 2026-03-06   Order chairs: 2026-03-04, 5 working days   Hire staff: after Order chairs, 2 weeks   Opening: 2026-03-20
           group Building   on a line of its own, its tasks follow   months: Jan Feb ...   twelve words, if the text is not in English
quadrant:  x: little work -> much work   y: small use -> great use   top left: Do first   New website: much work, great use   or in numbers: 80, 65
funnel:    Visitors: 12,000 | details   from the top to the bottom. The script works out what part is left. pyramid: the same lines as even bands
venn:      a = Customers want it   b = We can build it   a + b: Our offer [main]
"""
import sys
sys.dont_write_bytecode = True
import argparse, contextlib, difflib, hashlib, html, os, re, shlex, shutil, subprocess, tempfile
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # With PYTHONSAFEPATH=1 Python does not look here by itself
from shared import clean, clip, mask, patient, piped, read_text, setup, slash, start
import draw_check, draw_paint, draw_read

OURS = re.compile(r'<svg xmlns="http://www\.w3\.org/2000/svg" id="(d[0-9a-f]{8})"[^\n]*\n<title[^\n>]*>([^\n]*)</title>\n<desc[^\n]*\n(?:<style>[^\n]*\n)?<rect[^\n]*\n([\s\S]*)\n</svg>\n?')
DARK = "@media (prefers-color-scheme:dark){body{background:#14181f}}"
PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width">
<title>%s</title>
<style>body{margin:0;background:%s}%ssvg{display:block;margin:auto;max-width:100%%;height:auto}</style>
</head>
<body>
%s</body>
</html>
"""


def is_ours(path):
    """Whether a file holds a drawing of this script and nothing else, alone or in the page that --html writes. A page of somebody else can hold one too,
    and somebody can have added to it by hand. The name of a drawing is the sum of its content, so that shows."""
    text = (read_text(path) or "").replace("\r\n", "\n")
    m = OURS.search(text)
    sums = [hashlib.sha256(f"{title}\n{m[3]}".encode("utf-8", "replace")).hexdigest()[:8] for title in (html.unescape(m[2]), "")] if m else []
    pages = [PAGE % (m[2], *look, m[0]) for look in (("#fff", DARK), ("#fff", ""), ("#14181f", ""))] if m else []
    return bool(m) and m[1][1:] in sums and text.strip() in [x.strip() for x in (m[0], *pages)]


def say(text):
    print(mask(clean(text)))


def load(path):
    text = piped() if path == "-" else read_text(path)
    if text is None:
        sys.exit(f"This file could not be read as text: {path}")
    if not text.strip():
        print("The text is empty, so there is nothing to draw.")
        sys.exit(3)
    try:
        d = draw_read.read(text.lstrip("\ufeff"))
    except draw_read.Trouble as e:
        sys.exit(mask(clean(f"Not drawn: {e}.")))
    if d.skipped:
        print("Not drawn, because these lines were not understood. Write them in the text form, or leave them out and tell the user:")
        for n, line in d.skipped[:20]:
            say(f"  line {n}: {clip(line, 150)}")
        if len(d.skipped) > 20:
            print(f"  and {len(d.skipped) - 20} more")
        sys.exit(1)
    return d


def count(n, word):
    return f"{n} {word}{'' if n == 1 else 'es' if word.endswith('x') else 's'}"


def size_of(d):
    if d.kind == "table":
        return f"{count(len(d.rows) - 1, 'row')}, {count(len(d.rows[0]), 'column')}"
    if d.kind == "timeline":
        return count(len(d.events), "date")
    if d.entries:
        import draw_office
        return draw_office.size(d)
    both = sum(all(x.heads) for x in d.links)
    return ", ".join([count(len(d.boxes), "box"), count(len(d.links), "connection") + (f" ({both} both ways)" if both else "")] + ([count(len(d.groups), "group")]
            if d.groups else []))


def day_of(text):
    """About the day on which a date begins, as a number, or None. Good enough to tell two days from a year."""
    iso = re.search(r"\b(\d{4})-(\d\d)(?:-(\d\d))?\b", text)
    year = iso or re.search(r"\b(1\d{3}|20\d\d)\b", text)
    month = int(iso[2]) if iso else next((k for k, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1) if re.search(rf"\b{m}", text, re.I)), 1)
    day = int(iso[3] or 1) if iso else int((re.search(r"\b([12]?\d|3[01])\b", text) or [0, 1])[1])
    return year and int(year[1]) * 365.25 + month * 30.4 + day


def doubts(d):
    """What the text may hold by mistake."""
    days = [day_of(e[0]) for e in d.events]
    gaps = [b - a for a, b in zip(days, days[1:])] if None not in days else []
    if gaps and max(gaps) > 4 * min(gaps) > 0:
        yield (f"the dates stand at equal distances, but between {round(min(gaps))} and {round(max(gaps))} days lie between them. "
               "If the user has to see that, add the line `about: The distances are not to scale`")
    names = [b.name for b in d.boxes.values() if b.shape not in ("start", "end")] + [e.name for e in d.entries]
    for n, a in enumerate(names[:200]):
        for b in names[n + 1:200]:
            if abs(len(a) - len(b)) < 3 and min(len(a), len(b)) > 4 and re.sub(r"\d", "", a) != re.sub(r"\d", "", b) and difflib.SequenceMatcher(None, a.casefold(),
                    b.casefold()).ratio() > .88:
                yield f"{a!r} and {b!r} look alike. If they are one box, write them alike"
    linked = {k for x in d.links for k in (x.a, x.b)}
    alone = [b.name for k, b in d.boxes.items() if k not in linked]
    if alone and d.kind not in ("tree",) and len(d.boxes) > 1:
        yield "without any connection: " + ", ".join(alone[:8]) + (f" and {len(alone) - 8} more" if len(alone) > 8 else "")
    if len(d.boxes) > 12 and d.kind != "sequence":
        yield f"{len(d.boxes)} boxes are many for one picture. Offer the user an overview with at most 12 and one picture for each part"


def two_ways(d):
    """Name the lines whose meaning was a guess. A picture that agrees with a wrong guess is still wrong, so the comparison cannot settle them."""
    if d.unsure:
        print(f"CAN BE READ IN TWO WAYS ({len(d.unsure)}). Compare with what is meant, then settle it in the text: "
              "quotes around what belongs together, one arrow in a line:")
        for n, taken in list(d.unsure.items())[:20]:
            say(f"- line {n} was read like this: {clip(taken, 200)}")
        if len(d.unsure) > 20:
            print(f"- and {len(d.unsure) - 20} more")


def viewer(file, w, h):
    """The command that turns the file into a PNG, if a program for it is installed."""
    png = str(Path(tempfile.gettempdir()) / (Path(file).stem + ".png"))
    places = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
    places += [str(Path(os.environ.get(v, "C:/")) / p) for v in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData")
               for p in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe")]
    chrome = next(filter(None, map(shutil.which, ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "msedge", "microsoft-edge"))),
                  None) or next((p for p in places if Path(p).is_file()), None)
    if chrome:
        args = [chrome, "--headless", "--hide-scrollbars", "--disable-background-networking", f"--window-size={max(w, 500)},{h}", "--force-device-scale-factor=2",
                f"--screenshot={png}", Path(file).resolve().as_uri()]
        if getattr(os, "geteuid", lambda: 1)() == 0:
            args.insert(2, "--no-sandbox")
    elif shutil.which("rsvg-convert"):
        args = ["rsvg-convert", "-z", "2", "-o", png, str(file)]
    elif shutil.which("inkscape"):
        args = ["inkscape", str(file), "--export-type=png", f"--export-filename={png}", "--export-dpi=192"]
    else:
        return None
    return subprocess.list2cmdline(args) if os.name == "nt" else shlex.join(args)


def cmd_make(a):
    d, out = load(a.spec), Path(a.out)
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", a.accent):
        sys.exit("The accent colour is written as #RRGGBB, for example #2f5fd0.")
    if not out.parent.is_dir():
        sys.exit(f"This folder does not exist: {slash(out.parent)}")
    try:
        taken = out.is_dir() or out.exists() and not is_ours(out)
    except OSError as e:  # A name that is too long
        sys.exit(f"{slash(out)} could not be written: {e.strerror or e}")
    if taken:
        sys.exit(f"{slash(out)} exists and was not made by this script, or holds more than its drawing. Choose another name.")
    if out.exists() and not os.access(out, os.W_OK):
        sys.exit(f"{slash(out)} is write-protected. Choose another name.")
    faults = []
    for room in (1, 1.35, 1.8):                  # a layout that fails its own check gets another try with more room
        try:
            svg, w, h, plan = draw_paint.paint(d, a.theme, a.accent.lower(), room)
        except ValueError as e:
            sys.exit(mask(clean(f"Not drawn: {e}.")))
        picture = draw_check.Picture(svg)
        faults = picture.faults + draw_check.compare(d, picture)
        if not faults:
            break
    if faults:
        print("Not written, because the drawing failed its own check. Split the text into two pictures, or shorten labels:")
        for f in faults[:10]:
            say("- " + f)
        return 1
    if a.html:
        ground = "#14181f" if a.theme == "dark" else "#fff"
        dark = DARK if a.theme == "auto" else ""
        svg = PAGE % (draw_paint.escape(d.title or "Drawing"), ground, dark, svg)
    fresh = out.with_name(f"{out.name}.{os.getpid()}.tmp")
    try:
        fresh.write_text(svg, encoding="utf-8")
        patient(lambda: os.replace(fresh, out))
    except OSError as e:
        with contextlib.suppress(OSError):  # Windows refuses to look for a name that it does not allow
            fresh.unlink()
        sys.exit(f"{slash(out)} could not be written: {e.strerror or e}")
    say(f"{slash(out)}: {'pyramid' if d.sides.get('pyramid') else d.kind}, {size_of(d)}, {w} x {h} px, " + ("light and dark mode" if a.theme == "auto" else a.theme + " mode"))
    print("Checked: everything in the text is in the picture, nothing overlaps, all text fits"
          + (f". Lines cross {plan.crossings} times, at right angles" if plan and plan.crossings else ""))
    for note in d.notes + list(doubts(d)):
        say("Note: " + note)
    two_ways(d)
    look = viewer(out, w, h)
    print("To look at it, run this and open the PNG: " + look if look else "No program was found that turns it into a PNG. Open it in a browser")
    return 0


def cmd_check(a):
    text = read_text(a.file)
    if text is None:
        sys.exit(f"This file could not be read as text: {a.file}")
    d = load(a.spec) if a.spec else None
    try:
        p = draw_check.Picture(text)
    except ValueError as e:
        sys.exit(mask(clean(f"{slash(a.file)}: {e}.")))
    boxes = [b for b in p.boxes if b.text and not b.frame]
    if not p.items or not (boxes or p.texts or p.links):
        print(f"{slash(a.file)}: no box, arrow or text was found, so there was nothing to check.")
        return 3
    faults = p.faults + (draw_check.compare(d, p) if d else [])
    parts = [count(len(boxes), "box"), count(len(p.links), "connection"), count(sum(b.frame for b in p.boxes), "frame"), count(len(p.texts), "text")]
    say(f"{slash(a.file)}: {', '.join(parts)}, " + ("light and dark mode" if p.dark else "one colour mode"))
    agrees = ", and it says what the text says" + ", as far as the text is clear" * bool(d.unsure) if d else ""
    print(f"FAULTS ({len(faults)})" if faults else "No fault found" + agrees)
    for f in faults[:40]:
        say("- " + f)
    if len(faults) > 40:
        print(f"- and {len(faults) - 40} more")
    if p.notes:
        print("Not judged: " + "; ".join(clean(n) for n in sorted(p.notes)))
    if d:
        for note in d.notes:
            say("Note: " + note)
        two_ways(d)
    else:
        print("Whether the content is right was not checked. For that, give the text it was made from: --spec")
    return 1 if faults else 3 if d and d.unsure else 0


def main():
    setup()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="what", required=True)
    s = sub.add_parser("make")
    s.add_argument("spec", help="the text, or - for standard input")
    s.add_argument("--out", required=True, help="the file to write, and the only one")
    s.add_argument("--theme", choices=("auto", "light", "dark"), default="auto", help="auto follows the reader's system")
    s.add_argument("--accent", default="#2f5fd0", help="one colour for what is stressed, as #RRGGBB")
    s.add_argument("--html", action="store_true", help="write a web page that holds the drawing")
    s = sub.add_parser("check")
    s.add_argument("file")
    s.add_argument("--spec", help="the text that the drawing was made from")
    a = p.parse_args()
    return {"make": cmd_make, "check": cmd_check}[a.what](a)


if __name__ == "__main__":
    start(main)
