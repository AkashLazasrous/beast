"""beast-brand: one brand file, read strictly, and pages held to it without false alarms and without changes that nobody asked for."""
import contextlib
import importlib.util
import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "beast-brand"
SCRIPT = SKILL / "scripts" / "brand.py"
sys.path.insert(0, str(SCRIPT.parent))
spec = importlib.util.spec_from_file_location("brand", SCRIPT)
brand = importlib.util.module_from_spec(spec)
spec.loader.exec_module(brand)
sys.path.pop(0)
sys.modules.pop("shared", None)

BRAND = """# Brand: Quillmere Kettles

## Colours

| Role | Name | Value |
|---|---|---|
| main | teal | #1F5C7A |
| accent | brick | rgb(200, 85, 61) |
| background | paper | hsl(47, 36%, 95%) |
| text | ink | #1b1f27 |
| not decided | white | #FFF |

## Fonts

| Use | Font | Fallbacks |
|---|---|---|
| headings | Spectral | Georgia, serif |
| text | Source Sans 3 | Arial, sans-serif |

## Names

| Write | Not |
|---|---|
| Quillmere Kettles | QuillMere, Quilmere, Quillmere kettles |
| Moor 1.7 | MOOR 1.7, Moor 1,7 |
| e-mail | email, eMail |
| colour | color |

## Words

| Avoid | Better |
|---|---|
| cheap | good value |
| leverage | use |
| world-class | name the fact |
| kindly | please |

Use: repair, spare part, warranty

## Tone

We call the reader "you". We say what happens next. We never shout.

Good: Your new lid left our workshop today.
Bad: The customers get a world-class lid!
"""
LANDING = """<!DOCTYPE html>
<html lang="en">
<head>
<style>
  :root { --teal: #1F5C7A; --paper: rgb(247, 245, 238); }
  body { background: var(--paper); color: #1b1f27; font-family: "Source Sans 3", Arial, sans-serif; }
  h1 { font-family: Spectral, Georgia, serif; color: rgb(31 92 122); }
  .button { background: #1F5C7B; color: #fff; border: 1px solid transparent; }
  .note { border-left: 4px solid hsl(11, 56%, 51%); font-family: Inter, sans-serif; }
  .alert { color: crimson; }
  a { color: inherit; box-shadow: 0 1px 2px rgba(0, 0, 0, .2); }
</style>
</head>
<body>
<p>QuillMere Kettles sells every spare part for ten years.</p>
<p>Our world-class workshop answers within two days!</p>
<p>Write to us by email or go to <a class="email-link cheap" href="mailto:help@example.com">the form</a>.</p>
<p>See <a href="https://example.com/cheap-guide#facade">how to clean the facade of your kettle</a>.</p>
<form><label>Your address <input type="email" name="email"></label></form>
<blockquote>"It was cheap to fix and works like new", says Orla from Porto.</blockquote>
<p>The Moor 1.7 boils a litre in three minutes, and the warranty covers the lid.</p>
<pre><code>button { color: red; } // cheap email</code></pre>
</body>
</html>
"""
NEWS = """# News from Quillmere Kettles

You can now order every spare part for the MOOR 1.7 online.
We are leveraging our workshop in Dresden, so a repair takes two days.

Read [our report](https://example.com/leverage-report.html) or the
[color chart](colours.html). The setting is `email`.

```css
h1 { color: #ABCDEF; }
```

> Kindly send me a cheap one, wrote a customer.

Kindly reply until Friday.
"""
NAMES = "## Names\n\n| Write | Not |\n|---|---|\n| QuillMere | Quill Mere, Quillmere |\n\n## Words\n\n| Avoid | Better |\n|---|---|\n| cheap | good value |\n"
PROGRAMS = {  # Pages with a program in them. The name in the last line is text, all others belong to the program
    "stock.php": """<?php
$ours = ['name' => 'Moor', "brand" => "Quillmere"];
foreach (json_decode(file_get_contents(__DIR__ . '/stock.json')) as $item)
    if ($item->brand === 'Quillmere') $ours[] = Quillmere::named($item->name);
echo '<?xml version="1.0"?>', count($ours) > 1 ? Quillmere::MANY : '';
?>
<p><?= count($ours) ?> kettles <?php if ($a->b > 1): Quillmere::last(); endif ?></p>
<p>Our Quillmere shop</p>
""",
    "open.php": "<p>Our Quillmere shop</p>\n<?php\nif ($a->b) $c = Quillmere::first();\n",
    "break.php": "<?php\n$text = preg_replace('/<br\\s*\\/?>/i', \"\\n\", $html);  // It's a break, and # does not hide this ?>\n<?php\n$a = array('a' => Quillmere::NAME);\n/* The sign ?> */ $b = new Quillmere;\n"
                 "$c = <<<EOT\nIt's ?>\nEOT;\n$d = Quillmere::first();\n?>\n<p>Our Quillmere shop</p>\n",
    "list.ejs": "<% items.filter(i => i.brand === 'Quillmere').forEach(i => { new Quillmere(i); %><li><%= i.name %></li><% }) %>\n<p>Our Quillmere shop</p>\n",
    "list.erb": "<% if @shops.count > 1 && @shop == Quillmere %>x<% end %>\n<p>Our Quillmere shop</p>\n",
    "view.blade.php": "@if ($a->brand === 'Quillmere')\n<b>{{ $a->name }}</b>\n@endif\n<select name=\"brand\"><option>Quillmere</option></select>\n<p>Our Quillmere shop</p>\n",
    "loop.blade.php": "@php\n  $shop = Quillmere::first();\n@endphp\n@foreach (Quillmere::all() as $k)\n  @if ($k instanceof Quillmere && max(1, $k->size) > 3)\n    <b>{{ $k->name }}</b>\n  @endif\n@endforeach\n<p>Our Quillmere shop</p>\n",
    "mail.jinja": "{#\n  Quillmere mail\n#}\n{% comment %} Quillmere {% endcomment %}\n<p>Our Quillmere shop</p>\n",
    "Chain.astro": "{a ? <A /> : b === Quillmere ? (\n  <b>x</b>\n) : c instanceof Quillmere && <C d={() => 1 > 0} />}\n{items.map<Quillmere>((i) => i)}\n<p>Our Quillmere shop</p>\n",
    "Card.astro": """---
const shop = Quillmere.first();
---
<ul>
{items
  .filter((i) => i.brand === 'Quillmere' && new Quillmere(i).size > 2)
  .map((i) => (
    <li class={i.big ? 'a' : 'b'}>{i.name}</li>
  ))}
</ul>
<button onclick={() => {
  if (a) { b(); }
  c = (d) => new Quillmere(d);
}}>Order</button>
<p>Our Quillmere shop</p>
""",
    "Card.svelte": "{#each items.filter(\n  (i) => i.brand === 'Quillmere' && i.kind > Quillmere\n) as i}\n<li>{i.name}</li>\n{/each}\n<p>Our Quillmere shop</p>\n",
    "card.mdx": "import {\n  Quillmere,\n} from './kettles'\n\nexport const pick = (i) =>\n  i > Quillmere\n\n<Card onClick={() => new Quillmere(1)}>Order</Card>\n\n{items.filter((i) =>\n  i > Quillmere)}\n\nOur Quillmere shop\n",
    "pick.mdx": "<Quillmere size={3} onPick={(k) => {\n  go(k)\n}} options={{\n  a: 1,\n\n  b: Quillmere,\n}} />\n\nOur Quillmere shop\n",
    "paths.md": "It is in src/Quillmere and Quillmere/lids.\n\nOur Quillmere shop\n",
}
CLEAN = """<style>
  body { background: #f8f5ee; color: #1B1F27FF; font: 16px/1.5 'Source Sans 3', system-ui, sans-serif; }
  h1 { font-family: 'Spectral', serif; color: hsl(200, 59%, 30%); }
  .button { background: #1F5C7A; color: #FFF; }
  .fade { background: rgba(31, 92, 122, 0.4); fill: url(#facade); }
</style>
<p>You find the number on the base of your kettle. Send us an e-mail about Quillmere Kettles.</p>
<p>He asked unkindly, she cheapened nothing: neither word is on the list.</p>
"""


class Pages(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.top = Path(temp.name).resolve() / "my pages é"
        self.top.mkdir()
        home = str(self.top.parent)
        for patch in (mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}),):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.top)

    def write(self, name, text):
        path = self.top / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path

    def run_it(self, *args, code=0, data=""):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), mock.patch.object(sys, "argv", ["brand.py", *map(str, args)]), mock.patch.object(sys, "stdin", io.StringIO(data)):
            try:
                got = brand.main()
            except SystemExit as e:
                got = e.code if isinstance(e.code, int) else 1
                out.write(e.code if isinstance(e.code, str) else "")
        self.assertIn(got, (0, 1) if code is None else (code,), out.getvalue())
        return out.getvalue()

    def check(self, code=0, brand_text=BRAND, **files):
        """Check pages given as name_ending=text and return the output."""
        self.write("brand.md", brand_text)
        names = [self.write(k.replace("_", "."), v).name for k, v in files.items()]
        return self.run_it("check", *names, code=code)


class Faults(Pages):
    def test_texts_and_pages_are_looked_at_and_every_marked_fault_has_its_line(self):
        out = self.check(1, landing_html=LANDING, news_md=NEWS, reply_txt="Best regards\nMira from Quillmere kettles\n")
        for row in ("landing.html:15  QuillMere Kettles -> Quillmere Kettles", "landing.html:17  email -> e-mail", "news.md:3  MOOR 1.7 -> Moor 1.7", "news.md:7  color -> colour",
                    "reply.txt:2  Quillmere kettles -> Quillmere Kettles", "landing.html:8  #1F5C7B -> #1F5C7A (teal), one step off", "landing.html:10  crimson is not in the brand file. Nearest: #C8553D (brick)",
                    "landing.html:9  Inter -> Spectral (headings) or Source Sans 3 (text)", "landing.html:16  world-class -> name the fact", "news.md:4  leveraging -> use", "news.md:15  Kindly -> please"):
            self.assertIn(row, out)
        self.assertEqual(len(re.findall(r"(?m)^  \S+:\d+  ", out)), 11, out)

    def test_links_class_names_code_and_quotations_raise_no_alarm(self):
        out = self.check(1, landing_html=LANDING, news_md=NEWS)
        self.assertRegex(out, r"LEFT ALONE, somebody is quoted \(3\): .*cheap \(landing.html:20\)")
        found = out.split("CHECKED:")[0]
        for word in ("cheap", "facade", "ABCDEF", "red ", "inherit", "transparent", "leverage-report", "rgba(0"):
            self.assertNotIn(word, found)
        self.assertIn("No fault found", self.check(a_txt="See https://example.com/cheap?a=email, cheap@example.com, docs/cheap/lids and @cheap #cheap {email} cheap.html.\n",
                                                   b_css="a { outline: 1px solid #ABCDEF00; background: url(cheap/ABCDEF.png#facade) } /* color: red */\n"))

    def test_a_clean_page_stays_clean_in_every_notation(self):
        self.assertIn("No fault found", self.check(page_html=CLEAN))

    def test_a_table_with_two_columns_gives_the_words_and_not_the_reasons(self):
        text = BRAND.replace("| cheap | good value |\n| leverage | use |\n| world-class | name the fact |\n| kindly | please |",
                             "| Turnkey | Overused |\n| Frictionless | Vague |\n| Disrupt | Aggressive |\n| Ecosystem, synergy | Jargon |")
        out = self.check(1, text, a_txt="A turnkey, frictionless ecosystem disrupts the synergies.\nOverused, vague, aggressive jargon is fine here.\n")
        self.assertEqual(re.findall(r"a\.txt:(\d+)  (\w+) ->", out), [("1", "turnkey"), ("1", "frictionless"), ("1", "ecosystem"), ("1", "disrupts"), ("1", "synergies")])

    def test_what_cannot_be_read_in_the_brand_file_stops_the_check_with_its_line(self):
        out = self.check(1, BRAND.replace("#1b1f27", "dark ink"), a_css="a { color: #123456 }\n")
        self.assertIn("Nothing was checked", out)
        self.assertRegex(out, r'brand\.md:10  the colour "dark ink" cannot be read')
        self.assertIn("brand.md:12  this colour stands outside the table", self.check(1, BRAND.replace("\n## Fonts", "- moss: #336644\n\n## Fonts"), a_css=""))
        self.assertIn("needs these columns: | Role | Name | Value |", self.check(1, BRAND.replace("| Role | Name | Value |", "| Colour | Hex |"), a_css=""))
        self.assertIn("is wrong here and right in another row", self.check(1, BRAND.replace("| color |", "| e-mail |"), a_css=""))
        self.assertIn("start --from", self.check(1, "# House style\n\nWe like blue.\n", a_css=""))

    def test_undecided_parts_are_named_as_not_checked(self):
        text = "## Colors\n\n| Role | Name | Value |\n|---|---|---|\n| not decided | not decided | not decided |\n\n## Words\n\n| Avoid | Better |\n|---|---|\n| cheap | |\n"
        out = self.check(1, text, a_html="<p style='color: #abc123; font-family: Inter'>cheap</p>")
        self.assertIn("cheap is to be avoided", out)
        self.assertRegex(out, r"NOT CHECKED: tone, logo and pictures.*names \(nothing.*colours \(nothing.*fonts \(nothing")

    def test_contrast_is_computed_and_never_rounded_up(self):
        for a, b, want in (("000", "fff", "21.00"), ("777777", "white", "4.47"), ("767676", "#fff", "4.54"), ("595959", "white", "7.00"), ("#C8553D", "white", "4.35"), ("rgba(0,0,0,.5)", "white", "3.94")):
            self.assertIn(f"{want} to 1", self.run_it("contrast", a, b, code=0 if float(want) >= 4.5 else 1), (a, b))
        close = next((x, y) for x in range(100, 130) for y in range(200, 256) if 4.495 <= brand.ratio((x, x, x + 9), (y, 255, y)) < 4.5)
        self.assertIn("4.49 to 1", self.run_it("contrast", "%02x%02x%02x" % (close[0], close[0], close[0] + 9), "%02xff%02x" % (close[1], close[1]), code=1))
        self.assertIn("cannot be read: teal-ish", self.run_it("contrast", "teal-ish", "white", code=1))

    def test_pairs_in_one_rule_or_element_and_large_text(self):
        out = self.check(1, a_css=":root { --bg: #fff }\n.small { color: #C8553D; background: var(--bg) }\n.big { color: #C8553D; background: #fff; font-size: 24px }\n"
                                  ".bold { color: #C8553D; background: #fff; font: bold 19px Spectral }\n.off:disabled { color: #F7F5EE; background: #fff }\n.photo { color: #fff; background: url(a.png) }\n",
                         mail_html="<td bgcolor=#C8553D style='color:#fff'>Order</td>")
        self.assertEqual(re.findall(r"(\S+)  \S+ on \S+ has (\S+)", out), [("a.css:2", "4.35"), ("mail.html:1", "4.35")])
        self.assertIn("CONTRAST (2)", out)
        self.assertIn("NOT JUDGED, contrast on a gradient, a picture", out)

    def test_a_suggested_correction_passes_the_check(self):
        out = self.check(1, landing_html=LANDING, news_md=NEWS, a_css=".x { color: #C8553D; background: #fff }\n")
        self.run_it("fix", "landing.html", "news.md", "--write", code=1)
        again = self.run_it("check", "landing.html", "news.md", code=1)
        self.assertNotIn("NAMES", again)
        self.assertNotIn("typing error", again)
        shade = re.search(r"Text that works: (#\w+)", out).group(1)
        self.assertNotIn("CONTRAST", self.check(0, a_css=f".x {{ color: {shade}; background: #fff }}\n"))
        for text, ground in (("777", "fff"), ("C8553D", "F7F5EE"), ("101820", "1F5C7A"), ("ffff00", "ffffff"), ("0000ff", "000000")):
            for better in re.findall(r"4\.5: (#\w+) as text", self.run_it("contrast", text, ground, "--fix", code=1)):
                self.assertIn("  enough for normal text", self.run_it("contrast", better, ground))

    def test_the_proposal_can_be_read_again(self):
        self.write("style.css", ":root { --teal: #1F5C7A; --sand: #F7F5EE }\nh1 { color: var(--teal); font-family: Spectral, serif }\n")
        self.write("index.html", "<title>Lids | Quillmere Kettles</title><footer>&copy; 2026 Quillmere Kettles. All rights reserved.</footer>")
        self.assertIn("Written: docs/brand.md", self.run_it("start", "--write", "docs/brand.md"))
        self.assertIn("(2 colours, 1 fonts, 1 names, 0 words to avoid)", self.run_it("check", "."))
        self.assertIn("THERE IS A BRAND FILE ALREADY", self.run_it("start"))

    def test_nothing_is_written_without_being_told_and_no_file_is_replaced(self):
        self.write("brand.md", BRAND)
        self.write("landing.html", LANDING)
        self.write("app/global.css", "a { color: #1F5C7B }\n")
        state = lambda: {p.relative_to(self.top).as_posix(): p.read_bytes() for p in self.top.rglob("*") if p.is_file()}
        before = state()
        self.run_it("start")
        self.run_it("check", ".", code=1)
        self.assertIn("Nothing was saved", self.run_it("fix", ".", code=1))
        self.assertIn("exists already", self.run_it("start", "--write", "app/global.css", code=1))
        self.assertIn("exists already", self.run_it("start", "--write", "brand.md", code=1))
        self.assertIn("unrecognized arguments: --write", self.run_it("check", ".", "--write", code=2))  # check may run without a question, so it must not be able to write
        self.assertEqual(state(), before)

    def test_a_proposal_has_only_values_of_the_project(self):
        self.write("tokens.css", ":root { --coral: #F07B61; --mint: #A9DEC8; --purple: #6A4C93; --error: #B3261E }\n.a { color: var(--error) }\n")
        self.write("package.json", '{"name": "lid-shop", "productName": "Lid Shop"}')
        out = self.run_it("start")
        self.assertEqual(set(re.findall(r"#[0-9A-F]{6}", out)), {"#F07B61", "#A9DEC8", "#6A4C93", "#B3261E"})
        for row in ("| not decided | coral | #F07B61 |", "| not decided | mint |", "| not decided | purple |", "| errors | error | #B3261E |", "# Brand: Lid Shop", "| Lid Shop | not decided |"):
            self.assertIn(row, out)
        for part in ("Use: not decided", "## Tone\n\nnot decided", "Good: not decided", "- Logo: not decided", "| not decided | not decided |"):
            self.assertIn(part, out)

    def test_what_is_not_read_is_said(self):
        self.write("brand.md", BRAND)
        self.write("web/vendor/lib.css", "a { color: #ABCDEF }\n")
        self.write("web/kit.css", "/*! kit v5.1 | MIT License */\na { color: #ABCDEF }\n")
        self.write("web/app.min.css", "a{color:#ABCDEF}")
        self.write("web/photo.png", b"\x89PNG\x00\x01")
        self.write("web/plan.docx", b"PK\x03\x04")
        self.write("web/odd.txt", b"\x00\x01\x02\x03" * 50)
        self.write("web/big.css", "a { color: #ABCDEF }\n" * 110_000)
        self.write("web/tests/test_x.css", "a { color: #ABCDEF }\n")
        out = self.run_it("check", "web", code=3)
        self.assertIn("Nothing to check here", out)
        self.assertRegex(out, r"NOT READ, third-party, generated or a test \(4\)")
        self.assertRegex(out, r"NOT READ, too large, no text or no permission \(2\): web/big.css, web/odd.txt")
        self.assertRegex(out, r"NOT READ, another kind of file \(1\): web/plan.docx")
        self.assertIn("#ABCDEF is not in the brand file", self.run_it("check", "web/vendor/lib.css", code=1))

    def test_paths_have_one_kind_of_slash_and_any_folder_works(self):
        self.write("docs/BRAND.md", BRAND)
        self.write("web/a b/ü.css", "a { color: #ABCDEF }\n")
        self.assertIn("web/a b/ü.css:1", self.run_it("check", "web", code=1))
        os.chdir(self.top / "web")
        out = self.run_it("check", "a b", code=1)
        self.assertIn("  a b/ü.css:1", out)
        self.assertNotIn("\\", out)

    def test_no_rules_that_the_brand_file_does_not_have(self):
        self.assertIn("No fault found", self.check(**{"logo-icon_svg": "<svg><title>Lid</title><path fill='#1F5C7A'/></svg>", "IMG 001_md": "HELLO!!! This is a very long line. " * 40}))

    def test_many_findings_stay_short(self):
        out = self.check(1, a_css="".join(f".a{n} {{ color: #3B82F6 }}\n.b{n} {{ color: #{n:02x}00{n:02x} }}\n" for n in range(60)))
        self.assertIn("a.css:1  #3B82F6 is not in the brand file. Nearest: #1F5C7A (teal), difference", out)
        self.assertIn("Also a.css:3, a.css:5, a.css:7 and 56 more", out)
        self.assertIn("others. Check one file or folder alone to see them", out)
        self.assertLess(len(out), 4000)

    def test_a_line_can_be_switched_off(self):
        out = self.check(a_css="a { color: #ABCDEF } /* brand-ok: colour of a partner */\n", b_md="The word cheap. <!-- brand-ok -->\n")
        self.assertIn("LEFT ALONE, the line says brand-ok (2): #ABCDEF (a.css:1), cheap (b.md:1)", out)

    def test_every_command_and_file_that_the_skill_names_exists(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        for path in re.findall(r"\$\{CLAUDE_SKILL_DIR\}/([\w./-]+\w)", text) + re.findall(r"`((?:references|scripts)/[\w./-]+)`", text):
            self.assertTrue((SKILL / path).is_file(), path)
        used = set(re.findall(r"`S (\w+)", text))
        self.assertEqual(used, {"start", "check", "fix", "contrast", "tokens"})
        for command in used:
            shown = self.run_it(command, "--help")
            for option in re.findall(rf"`S {command}[^`]*`", text):
                for flag in re.findall(r"--[a-z]+", option):
                    self.assertIn(flag, shown, option)


class Details(Pages):
    def test_only_the_wrong_part_of_a_name_is_replaced(self):
        out = self.check(1, a_txt="Quilmere opened. QuillMere kettles closed.\nEmail us at noon, no EMAIL later. MOOR 1.7 and moor 1.7.\nAsk Quillmere\nkettles today.\n\nQuillmere\n\nkettles are round.\n")
        self.assertEqual(re.findall(r"a\.txt:\d+  (.+)", out), ["Quilmere -> Quillmere", "QuillMere kettles -> Quillmere Kettles", "Email -> E-mail", "EMAIL -> E-MAIL", "MOOR 1.7 -> Moor 1.7", "Quillmere kettles -> Quillmere Kettles"])

    def test_a_right_name_that_contains_a_wrong_one_is_right(self):
        text = BRAND.replace("| Moor 1.7 | MOOR 1.7, Moor 1,7 |", "| Kettle Club & Friends | Kettle Club, Cheap Club |\n| Cheap Lid Day | |")
        out = self.check(1, text, a_html="<p>The Kettle Club &amp; Friends meet on Cheap Lid Day. Kettle Club members pay less.</p>")
        self.assertEqual(re.findall(r"a\.html:1  (.+)", out), ["Kettle Club -> Kettle Club & Friends"])

    def test_fonts(self):
        out = self.check(1, a_css="a { font-family: SourceSans3-Bold, Inter }\nb { font: italic 12px/1.4 \"Open Sans\", Arial }\ncode { font-family: ui-monospace, Menlo, monospace }\n"
                                  "i { font-family: 'Font Awesome 6 Free' }\np { font-family: Verdana, sans-serif }\nq { font-family: var(--x), sans-serif }\n",
                         t_ts="export default { theme: { fontFamily: { body: ['Lato', 'Arial', 'sans-serif'], mono: ['Fira Code', 'monospace'] }, fontSize: '12px' } }\n")
        self.assertEqual(re.findall(r"(\S+)  (.+?) ->", out), [("a.css:2", "Open Sans"), ("a.css:5", "Verdana"), ("t.ts:1", "Lato")])
        self.assertIn("a.css:3  ui-monospace", self.check(1, BRAND.replace("| text | Source", "| code | Menlo | |\n| text | Source"), a_css="\n\ncode { font-family: ui-monospace, monospace }\n"))

    def test_program_files_and_json(self):
        out = self.check(1, app_tsx="const s = { color: '#1F5C7B', title: 'Buy cheap' };\ndocument.querySelector('#facade'); const q = 'SELECT email FROM users';\n// a cheap comment\n"
                                    "return <a href='#facade' className='bg-cheap text-[#ABCDEF] email-link'>Our cheap lid</a>;\n",
                         texts_json='{"title": "QuillMere", "type": "email", "email": "Send us an email", "$teal": "#1F5C7B"}\n',
                         job_py='"""cheap"""\nLOG = "The email was sent"  # "a cheap way"\nurl = "https://example.com/cheap"\n')
        for row in ("app.tsx:1  #1F5C7B ->", "app.tsx:4  #ABCDEF is not", "app.tsx:1  cheap -> good value. Also app.tsx:4", "texts.json:1  QuillMere ->", "job.py:2  email -> e-mail. Also texts.json:1"):
            self.assertIn(row, out)
        self.assertRegex(out, r"NAMES \(3\)[\s\S]*COLOURS \(3\)[\s\S]*WORDS \(2\)")

    def test_typing_errors_in_colours(self):
        out = self.check(1, a_css="a { color: #1F0C7A }\nb { color: #1F5CA7 }\ni { color: #1F5C7 }\np { color: #1E5C7ACC }\nq { color: teal }\nu { color: lab(50% 40 59) }\n")
        self.assertIn("#1F0C7A -> #1F5C7A (teal)? One digit differs, perhaps a typing error, difference", out)
        self.assertIn("#1F5CA7 -> #1F5C7A (teal)? One digit differs", out)
        self.assertIn("#1F5C7 is no valid colour, it has 5 digits. Probably #1F5C7A (teal)", out)
        self.assertIn("a.css:5  teal is not in the brand file", out)
        self.assertRegex(out, r"NOT JUDGED, a colour notation that this script cannot read \(1\): a.css:6 lab")
        self.assertIn("+p { color: #1F5C7ACC }", self.run_it("fix", "a.css", code=1))

    def test_corrections_keep_encoding_line_ends_and_quotations(self):
        text = 'Größe: 5 €\r\nQuillMere Kettles, "QuillMere is cheap", said Orla.\r\n'
        for name, data in (("a.txt", text.encode("cp1252")), ("b.txt", text.encode("utf-8-sig")), ("c.txt", text.encode("utf-16"))):
            path = self.write(name, data)
            self.write("brand.md", BRAND)
            self.assertIn(f"SAVED: {name}", self.run_it("fix", name, "--write"))
            encoding = {"a.txt": "cp1252", "b.txt": "utf-8-sig", "c.txt": "utf-16"}[name]
            self.assertEqual(path.read_bytes(), text.replace("QuillMere Kettles", "Quillmere Kettles").encode(encoding))
        self.assertEqual(sorted(p.name for p in self.top.iterdir()), ["a.txt", "b.txt", "brand.md", "c.txt"])

    def test_a_program_in_a_page_is_never_rewritten_as_if_it_were_text(self):
        self.write("brand.md", NAMES)
        for name, text in PROGRAMS.items():
            with self.subTest(name):
                path = self.write(name, text)
                self.assertIn("1 safe change(s) in 1 file(s)", self.run_it("fix", name, "--write", code=None))
                self.assertEqual(path.read_text(encoding="utf-8"), text.replace("Our Quillmere shop", "Our QuillMere shop"))

    def test_sentences_in_the_program_of_a_page_are_still_looked_at_and_left_to_a_person(self):
        self.write("brand.md", NAMES)
        text = "<?php\n$a = ['title' => 'Welcome to Quillmere', 'brand' => 'Quillmere'];  // cheap\nif ($b->cheap) echo \"<p style='color: #123456'>A cheap lid</p>\";\necho <<<HTML\n<p>It's Quillmere's</p>\nHTML;\n?>\n"
        self.write("a.php", text)
        self.write("b.astro", "<ul>\n{items.map((i) => (\n  <li>{i.name} from Quillmere</li>\n))}\n{\n  big ? 'Our Quillmere lids' : 'none'\n}\n</ul>\n")
        out = self.run_it("check", "a.php", "b.astro", code=1)
        self.assertIn("a.php:2  Quillmere -> QuillMere. Also a.php:2, a.php:5, b.astro:3 and 1 more", out)
        self.assertIn("a.php:3  cheap -> good value\n", out)
        self.assertIn("1 safe change(s) in 1 file(s).", self.run_it("fix", "a.php", "b.astro", "--write", code=1))
        self.assertEqual((self.top / "a.php").read_text(encoding="utf-8"), text)
        self.assertIn("{i.name} from QuillMere</li>", (self.top / "b.astro").read_text(encoding="utf-8"))

    def test_a_link_still_finds_its_address_after_a_correction(self):
        self.write("brand.md", NAMES)
        text = ("Buy in [our shop][Quill Mere] or at shop.example/Quillmere, see [Quill  Mere] and [[Quillmere]].[^Quillmere]\n\n- [Lids](#lids-of-quill-mere)\n- [Names](#quillmere-names)\n\n"
                "## Lids of Quill Mere\n\n## Quillmere names\n\n## Prices of Quill Mere\n\n> [Quill Mere]: https://example.com/shop\n\n[^Quillmere]: Since 1998.\n")
        path = self.write("guide.md", text)
        self.run_it("fix", ".", "--write", code=1)
        self.assertEqual(path.read_text(encoding="utf-8"), text.replace("## Quillmere names", "## QuillMere names").replace("Prices of Quill Mere", "Prices of QuillMere"))
        self.assertIn("NAMES (3)", self.run_it("check", "guide.md", code=1))

    def test_a_heading_keeps_its_name_as_long_as_a_link_leads_to_it(self):
        self.write("brand.md", NAMES)
        self.write("README.md", "- [Lids](docs/lids.md#lids-of-quill-mere)\n- [Start](docs/lids.md#-start-with-quill-mere)\n- [Two](docs/lids.md#notes-by-quill-mere-1)\n- [L](docs/lids.md#l%C3%B6sungen-von-quill-mere)\n- [B](docs/lids.md#boilers-of-quill-mere)\n")
        text = ("Lids of Quill Mere\n------------------\n\n## \U0001f680 Start with Quill Mere\n\n## Notes by [Quill Mere](https://example.com)\n\n## L\u00f6sungen von Quill Mere\n\n"
                "<h2 align=\"center\">Boilers of Quill Mere</h2>\n\n")
        path = self.write("docs/lids.md", text + "Prices of Quill Mere\n====================\n\nQuill Mere/Fen sell lids.\n")
        self.assertIn("2 safe change(s)", self.run_it("fix", "docs/lids.md", "--write", code=1))  # The links stand in a file that was not given
        self.assertEqual(path.read_text(encoding="utf-8"), text + "Prices of QuillMere\n===================="  "\n\nQuillMere/Fen sell lids.\n")

    def test_a_label_of_a_link_can_go_over_two_lines(self):
        self.write("brand.md", NAMES)
        text = "Buy at [the Quill Mere\nshop] or in [the annex][the Quill Mere\nannex].\n\n[the Quill Mere shop]: https://example.com/a\n[the Quill Mere annex]: https://example.com/b\n"
        path = self.write("a.md", text)
        self.assertIn("0 safe change(s)", self.run_it("fix", "a.md", "--write", code=1))
        self.assertEqual(path.read_text(encoding="utf-8"), text)

    def test_a_file_that_was_not_read_is_no_clean_file(self):
        self.write("brand.md", NAMES)
        self.write("en.yml", "title: Welcome to Quillmere\n")
        self.assertIn("NOT READ, another kind of file (1): en.yml", self.run_it("fix", "en.yml", code=3))

    def test_what_stands_in_single_quotes_is_a_quotation_too_and_an_apostrophe_is_none(self):
        self.write("brand.md", NAMES)
        self.write("a.txt", "'Quillmere is cheap', said Orla. It's Quillmere's lid, the kettles' cheap one.\n")
        out = self.run_it("check", "a.txt", code=1)
        self.assertRegex(out, r"NAMES \(1\)[\s\S]*WORDS \(1\)[\s\S]*LEFT ALONE, somebody is quoted \(2\)")
        self.write("b.txt", "'We love Quillmere, it's great', said Orla.\nIn the '90s Quillmere sold lids to the farmers' wives.\n'Tis Quillmere at the smiths' guild. Ask 'em at Quillmere, for the kids' sake.\n")
        self.assertRegex(self.run_it("check", "b.txt", code=1), r"NAMES \(3\)\n  b.txt:2  Quillmere -> QuillMere. Also b.txt:3, b.txt:3\n[\s\S]*LEFT ALONE, somebody is quoted \(1\): Quillmere \(b.txt:1\)")

    def test_a_write_protected_file_is_not_replaced(self):
        self.write("brand.md", NAMES)
        signed = self.write("signed.txt", "Our Quillmere shop\n")
        signed.chmod(0o444)
        self.addCleanup(signed.chmod, 0o644)
        may = lambda path, mode: not mode & os.W_OK or bool(os.stat(path).st_mode & stat.S_IWUSR)  # The system lets root write everywhere
        with mock.patch.object(brand.os, "access", may):
            out = self.run_it("fix", ".", "--write", code=1)
        self.assertIn("NOT SAVED: signed.txt. It is write-protected", out)
        self.assertEqual(signed.read_text(encoding="utf-8"), "Our Quillmere shop\n")

    def test_a_file_that_cannot_be_saved_does_not_stop_the_others(self):
        self.write("brand.md", NAMES.replace("| QuillMere |", "| \u0141\u00f3d\u017a Tea | Lodz Tea |\n| QuillMere |"))
        self.write("a.txt", "Our Quillmere shop\n")
        self.write("b.txt", "Gr\u00f6\u00dfe, Lodz Tea\n".encode("cp1252"))
        self.write("c.txt", "Our Quillmere shop\n")
        self.write("d.txt", "Our Quillmere shop\n")
        real = Path.write_bytes

        def write(path, data):
            if ".c.txt" in path.name:
                raise PermissionError(13, "Permission denied")
            return real(path, data)

        with mock.patch.object(Path, "write_bytes", write):
            out = self.run_it("fix", ".", "--write", code=1)
        for part in ("SAVED: a.txt", "NOT SAVED: b.txt. Its encoding, cp1252, has no sign for a letter of the right name", "NOT SAVED: c.txt. Permission denied", "SAVED: d.txt",
                     "4 safe change(s) in 4 file(s). 2 of the files could not be saved"):
            self.assertIn(part, out)
        self.assertEqual((self.top / "b.txt").read_bytes(), "Gr\u00f6\u00dfe, Lodz Tea\n".encode("cp1252"))
        self.assertEqual(sorted(p.name for p in self.top.iterdir()), ["a.txt", "b.txt", "brand.md", "c.txt", "d.txt"])

    def test_names_in_code_are_shown_but_not_changed(self):
        self.check(1, app_js="const t = 'Write to QuillMere now';\n")
        self.assertIn("0 safe change(s) in 0 file(s).", self.run_it("fix", "app.js", "--write", code=1))

    def test_secrets_in_a_changed_line_are_hidden(self):
        token = "gh" + "p_" + "aB3dE5fG7hJ9" * 3
        self.check(1, a_txt=f"QuillMere uses {token}\n")
        self.assertNotIn(token, self.run_it("fix", "a.txt", code=1))

    def test_a_text_from_the_chat(self):
        self.write("brand.md", BRAND)
        self.assertIn("text:2  cheap -> good value", self.run_it("check", "-", code=1, data="Hello,\na cheap lid.\n"))

    def test_without_a_brand_file(self):
        self.write("a.css", "a { color: red }\n")
        self.assertIn("Make a proposal with: start", self.run_it("check", "a.css", code=3))
        self.assertIn("Not found: nowhere.md", self.run_it("check", "a.css", "--brand", "nowhere.md", code=1))


class Start(Pages):
    def test_tokens_as_css_and_as_json(self):
        self.write("brand.md", BRAND.replace("| not decided | white | #FFF |", '| text | shade | rgb(27 31 39 / 60%) |\n| not decided | not decided | #FFF |').replace("| text | Source Sans 3 |", '| text | Odd"; } body { color: red |'))
        self.assertEqual(self.run_it("tokens"), "/* From brand.md. Change a value there, not here. */\n:root {\n  --color-main: #1F5C7A;\n  --color-accent: #C8553D;\n  --color-background: #F7F5EE;\n  --color-text: #1B1F27;\n"
                         '  --color-text-2: #1B1F2799;\n  --color-colour: #FFFFFF;\n  --font-headings: "Spectral", "Georgia", serif;\n  --font-text: "Odd\\"; } body { color: red", "Arial", sans-serif;\n}\n')
        tree = json.loads(self.run_it("tokens", "--json"))
        self.assertEqual(tree["color"]["text-2"], {"$type": "color", "$value": "#1B1F2799"})
        self.assertEqual(tree["font"]["headings"], {"$type": "fontFamily", "$value": ["Spectral", "Georgia", "serif"]})
        (self.top / "brand.md").unlink()
        self.assertIn("No brand file was found", self.run_it("tokens", code=3))

    def test_evidence_with_counts_and_places(self):
        self.write("css/site.css", ":root { --teal: #1F5C7A; --body-font: 'Source Sans 3', Arial, sans-serif }\nh1 { color: var(--teal); font-family: Spectral, serif }\nh2 { font-family: Spectral, serif }\n"
                                   "body { font-family: var(--body-font) }\na, .b { background: var(--teal) }\np { background: #1F5C7B }\n.x { color: hsl(200, 59%, 30%) }\n")
        self.write("img/logo-dark.svg", "<svg><path fill='#1F5C7A'/></svg>")
        for n in range(3):
            self.write(f"page{n}.html", f"<title>Page {n} | Quillmere Kettles</title><p>Order a spare part from Quillmere Kettles. We repair it.</p><footer>© 2026 Quillmere Kettles</footer>")
        self.write("old.md", "Ask QuillMere Kettles for it. The Moor 1.7 is no MOOR 1.7. A quillMere, a QuillMere.\n")
        out = self.run_it("start")
        self.assertRegex(out, r"#1F5C7A 5 times, called teal, as text 2, .*\. css/site\.css:1, css/site\.css:7, img/logo-dark\.svg:1")
        self.assertIn("#1F5C7B (css/site.css:6) is almost #1F5C7A", out)
        self.assertRegex(out, r"Quillmere Kettles \(copyright line, page0\.html:1\)\n    Quillmere Kettles: 9 times")
        for part in ("QuillMere Kettles: 1 times, old.md:1", "| Quillmere Kettles | QuillMere Kettles, QuillMere |", "Moor 1.7 (written in several ways)", "LOGO FILES: img/logo-dark.svg", "- Logo: img/logo-dark.svg",
                     "| headings | Spectral | serif |", "| text | Source Sans 3 | Arial, sans-serif |", "| not decided | teal | #1F5C7A |", "repair 3"):
            self.assertIn(part, out)

    def test_tokens_tailwind_and_scss(self):
        self.write("tokens.json", '{"color": {"brand": {\n  "moss": {\n    "$value": "#336644", "$type": "color"\n  },\n  "sand": { "$value": "#F7F5EE" }\n}}}\n')
        self.write("tailwind.config.js", "module.exports = { theme: { extend: {\n  colors: {\n    accent: '#C8553D',\n  },\n  fontFamily: { heading: ['Spectral', 'serif'] },\n} } }\n")
        self.write("_vars.scss", "$link-color: oklch(0.45 0.075 233); // blue\n$body-font: \"Source Sans 3\", sans-serif;\n")
        out = self.run_it("start")
        for part in ("| not decided | moss | #336644 |", "| not decided | sand | #F7F5EE |", "| accent | accent | #C8553D |", "| links | link |", "| headings | Spectral | not decided |", "| text | Source Sans 3 | sans-serif |"):
            self.assertIn(part, out)

    def test_an_existing_style_guide_is_read(self):
        self.write("style-guide.md", "# Style\n\n| Name | Hex | RGB | Usage |\n|---|---|---|---|\n| Deep Teal | #1F5C7A | rgb(31,92,122) | Buttons, links |\n\n- **Brick:** #C8553D (sales)\n\nSee issue #123456 and [this](x.md#facade).\n")
        out = self.run_it("start", "--from", "style-guide.md")
        self.assertIn("READ THESE YOURSELF, they may be a style guide: style-guide.md", out)
        self.assertIn("| Buttons, links | deep teal | #1F5C7A |", out)
        self.assertIn("| not decided | brick | #C8553D |", out)
        self.assertNotIn("123456 |", out)

    def test_nothing_to_learn_from(self):
        self.assertIn("No style sheet, page or text was found", self.run_it("start", code=3))
        self.assertIn("Not found: nowhere", self.run_it("start", "--from", "nowhere", code=1))


class Hostile(Pages):
    def test_the_worst_texts_are_read_quickly_and_keep_their_length(self):
        self.write("brand.md", BRAND)
        rules = brand.Brand(self.top / "brand.md")
        for ending, parts in {"html": ("<a \"", "<!--", "<q>", "color=\"", "{{"), "md": ("`", " ", "\u201c", "> ", "](", "Quillmere kettles ", "cheap "), "css": ("={", "url(", "/*", "--a:"),
                              "tsx": ("<a '", "{", "\"a\":", "`"), "py": ("'", "#f"), "svg": ("<style>",), "txt": ("a/", "a@", "'a "), "php": ("<? ?>", "<? '", "<<<A\n", "<? <<<A\n", "<? /*", "<? # ?", "<? \"\\", "<%", "<option>"), "blade.php": ("@a(", "@php ", "@a()", "@a('"), "j2": ("{#", "{{--", "{% comment ", "={"),
                              "astro": ("{", "{<a>", "{'", "{`\\`", "{/*", "<a b={", "{<a b={", "{<a/>:}", "={}", "{</a>"), "mdx": ("{<a>", "import {", "export const a = {\n", "[a]:", "[a][")}.items():
            for part in parts:
                start = time.time()
                page = brand.Page(None, "a." + ending, (part * 60_000)[:60_000] + "\nQuilmere")
                rest = brand.collections.defaultdict(list)
                for check in (brand.check_names, brand.check_colours, brand.check_fonts, brand.check_words, brand.check_contrast):
                    list(check([page], rules, rest))
                brand.tally([page])
                brand.spellings([page])
                self.assertLess(time.time() - start, 12, (part, ending))
                self.assertEqual(len(page.shown), 0 if ending == "css" else len(page.text), (part, ending))

    def test_broken_and_odd_files(self):
        self.write("brand.md", BRAND)
        self.write("empty.css", "")
        self.write("broken.json", '{"title": "QuillMere", ')
        self.write("broken.svg", "<svg><path fill='#ABCDEF'")
        self.write("-dash.md", "A cheap lid")
        self.write("odd.html", b"<p>" + b"\xff\xfe\xfa" * 5 + b" cheap</p>")
        self.write("line ends.css", "a{\r\n color: #ABCDEF;\r\n}\r\n")
        out = self.run_it("check", ".", code=1)
        for part in ("broken.json:1  QuillMere -> Quillmere", "-dash.md:1  cheap -> good value. Also odd.html:1", "line ends.css:2  #ABCDEF"):
            self.assertIn(part, out)

    def test_links_outside_and_in_a_circle(self):
        self.write("brand.md", BRAND)
        self.write("web/a.css", "a { color: #ABCDEF }\n")
        outside = self.top.parent / "outside.css"
        outside.write_text("a { color: #FEDCBA }\n", encoding="utf-8")
        try:
            os.symlink(outside, self.top / "web" / "out.css")
            os.symlink(self.top / "web", self.top / "web" / "again", target_is_directory=True)
            os.symlink("loop.css", self.top / "web" / "loop.css")
        except OSError:
            self.skipTest("links are not allowed here")
        out = self.run_it("check", "web", code=1)
        self.assertNotIn("#FEDCBA", out)
        self.assertEqual(out.count("#ABCDEF"), 1)

    def test_as_a_program_with_git(self):
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=self.top, check=True)
        self.write(".gitignore", "secret.md\n")
        self.write("secret.md", "cheap\n")
        self.write("brand.md", BRAND)
        self.write("a é.md", "Our cheap lid\n")
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "ascii"}
        r = subprocess.run([sys.executable, str(SCRIPT), "check", "."], cwd=self.top, env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, r.stderr), (1, ""))
        self.assertIn("  a é.md:1  cheap -> good value", r.stdout)
        self.assertNotIn("secret", r.stdout)

    @unittest.skipIf(os.name == "nt", "Windows reports a closed pipe in another way")
    def test_a_reader_that_stops_early_makes_no_noise(self):
        self.write("brand.md", BRAND)
        self.write("a.md", "Our cheap lid\n")
        reading, writing = os.pipe()
        os.close(reading)  # As if `head` had already seen enough
        try:
            r = subprocess.run([sys.executable, str(SCRIPT), "check", "a.md"], cwd=self.top, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, stdout=writing, stderr=subprocess.PIPE)
        finally:
            os.close(writing)
        self.assertEqual((r.returncode, r.stderr), (3, b""))


if __name__ == "__main__":
    unittest.main()
