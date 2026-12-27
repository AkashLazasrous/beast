"""beast-decide: numbers are free everywhere, links work both ways, the index follows the files, and nothing is made up."""
import contextlib
import datetime
import importlib.util
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ.update(GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="maintenance.auto", GIT_CONFIG_VALUE_0="false",  # Or a new Git still tidies up while a test deletes its folder
                  GIT_CONFIG_KEY_1="commit.gpgsign", GIT_CONFIG_VALUE_1="false")  # Or every commit asks a user who signs for a password
ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "beast-decide" / "scripts" / "decide.py"
sys.path.insert(0, str(SCRIPT.parent))
spec = importlib.util.spec_from_file_location("decide", SCRIPT)
decide = importlib.util.module_from_spec(spec)
spec.loader.exec_module(decide)
sys.path.pop(0)
TODAY = datetime.date.today()
ago = lambda days: str(TODAY - datetime.timedelta(days=days))


def record(number, title, day="2025-03-04", status="accepted", who="Mira Tolvan", more="", options="- Leave it. Rejected: too slow."):
    fields = [f"**{k}**: {v}\n" for k, v in (("Date", day), ("Status", status), ("Deciders", who)) if v]
    return f"# ADR-{number:04d}: {title}\n\n{''.join(fields)}{more}\n## Context\nThe shop is slow.\n\n## Decision\nWe do it.\n" + (f"\n## Alternatives considered\n{options}\n" if options else "")


class Project(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        self.repo = Path(temp.name).resolve() / "my repo é"
        self.repo.mkdir()
        os.chdir(self.repo)
        for name, value in {"HOME": temp.name, "USERPROFILE": temp.name, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CEILING_DIRECTORIES": temp.name}.items():
            old = os.environ.get(name)
            self.addCleanup(lambda name=name, old=old: os.environ.__setitem__(name, old) if old is not None else os.environ.pop(name, None))
            os.environ[name] = value

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path

    def read(self, name):
        return (self.repo / name).read_bytes().decode("utf-8")

    def git(self, *args, day=None, cwd=None):
        env = {**os.environ, **({"GIT_AUTHOR_DATE": day + "T12:00:00", "GIT_COMMITTER_DATE": day + "T12:00:00"} if day else {})}
        return subprocess.run(["git", *map(str, args)], cwd=cwd or self.repo, env=env, check=True, capture_output=True, text=True, encoding="utf-8").stdout

    def start(self):
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "T")
        self.git("config", "user.email", "t@example.com")
        self.write("app.py", "x = 1\n")
        self.commit("2024-01-01")

    def commit(self, day=None):
        self.git("add", "-A")
        self.git("commit", "-qm", "work", day=day)

    def decide(self, *args, code=0, cwd=None):
        """Runs a command in this process, which is quicker than a new one."""
        os.chdir(cwd or self.repo)
        out, before = io.StringIO(), sys.argv
        sys.argv = ["decide.py", *map(str, args)]
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                try:
                    got = decide.main()
                except SystemExit as e:
                    got = e.code if isinstance(e.code, int) else 1
                    out.write("" if isinstance(e.code, int) else str(e.code))
        finally:
            sys.argv = before
        self.assertEqual(got or 0, code, out.getvalue())
        return out.getvalue()

    def snapshot(self):
        return {p.relative_to(self.repo).as_posix(): p.read_bytes() for p in sorted(self.repo.rglob("*")) if p.is_file() and ".git" not in p.parts}

    def shop(self):
        """Eight records, an index and two code files with the faults that people report."""
        folder = "docs/adr/"
        self.write(folder + "0001-record-decisions.md", record(1, "Record decisions", "2025-11-04"))
        self.write(folder + "0002-send-orders-through-a-queue.md", record(2, "Send orders through a queue", "2025-11-18"))
        self.write(folder + "0003-store-prices-in-cents.md", record(3, "Store prices as whole cents", "2025-12-02"))
        self.write(folder + "0004-keep-sessions-in-the-database.md", record(4, "Keep sessions in the database", "2026-01-13"))
        self.write(folder + "0004-retry-failed-payments.md", record(4, "Retry failed payments three times", "2026-01-14"))
        self.write(folder + "0005-publish-order-events.md", record(5, "Publish order events", "2026-02-03", more="**Supersedes**: ADR-0002\n"))
        self.write(folder + "0006-cache-prices-for-one-hour.md", record(6, "Cache prices for one hour", "2026-02-10", "superseded by [ADR-0009](0009-cache-prices-until-they-change.md)"))
        self.write(folder + "0007-host-in-one-region.md", record(7, "Host in one region", day="", who="", options=""))
        self.write(folder + "README.md", "# Decisions\n\n| ADR | Title | Status | Date |\n|---|---|---|---|\n| [0001](0001-record-decisions.md) | Record decisions | accepted | 2025-11-04 |\n"
                   "| [0002](0002-send-orders-through-a-queue.md) | Send orders through a queue | proposed | 2025-11-18 |\n| [0003](0003-prices-as-integers.md) | Store prices as whole cents | accepted | 2025-12-02 |\n"
                   "| [0004](0004-keep-sessions-in-the-database.md) | Keep sessions in the database | accepted | 2026-01-13 |\n")
        self.write("src/payment_retry.py", '"""Waiting times."""\n\n# Three tries and no more: see ADR-0004.\nWAIT_SECONDS = (2, 10, 60)\n')
        self.write("src/session_store.py", '"""Login sessions."""\n\n# Why the database: see ADR-0004.\nMAX_AGE_HOURS = 12\n')


class Numbers(Project):
    def test_two_people_on_two_branches_do_not_get_the_same_number(self):
        self.start()
        self.write("docs/adr/0005-a.md", record(5, "A"))
        self.commit()
        self.git("checkout", "-q", "-b", "other")
        self.write("docs/adr/0006-b.md", record(6, "B"))
        self.commit()
        self.git("checkout", "-q", "main")
        out = self.decide("new", "Use one queue")
        self.assertIn("FILE: docs/adr/0007-use-one-queue.md", out)
        self.assertIn("because 6 is taken: 0006-b.md on other", out)
        self.assertIn("and all branches (2, remote ones as of the last fetch)", out)

    def test_a_branch_that_exists_only_on_the_server_counts_once_it_was_fetched(self):
        self.start()
        self.write("docs/adr/0001-a.md", record(1, "A"))
        self.commit()
        self.git("checkout", "-q", "-b", "far")
        self.write("docs/adr/0011-b.md", record(11, "B"))
        self.commit()
        self.git("checkout", "-q", "main")
        self.git("clone", "-q", ".", "../copy é")
        self.assertIn("0012-use-one-queue.md", self.decide("new", "Use one queue", cwd=self.repo.parent / "copy é"))

    def test_a_number_that_a_record_already_names_is_taken_and_gaps_are_not_filled(self):
        self.shop()
        out = self.decide("new", "Cache prices until they change")
        self.assertIn("FILE: docs/adr/0010-cache-prices-until-they-change.md", out)
        self.assertIn("because 9 is taken: docs/adr/0006-cache-prices-for-one-hour.md:4", out)
        self.assertIn("not at other branches, because this is no git repository", out)

    def test_a_number_that_somebody_reserved_in_the_index_is_taken(self):
        self.write("docs/adr/0001-a.md", record(1, "A"))
        self.write("docs/adr/README.md", "| ADR | Title | Status |\n|---|---|---|\n| [0001](0001-a.md) | A | accepted |\n| 0002 | Search | planned |\n| ADR-0003 | Mail | planned |\n")
        self.assertIn("FILE: docs/adr/0004-use-one-queue.md", self.decide("new", "Use one queue"))

    def test_other_numbers_in_the_text_are_not_taken_for_records(self):
        self.write("docs/adr/0003-a.md", record(3, "A", more="\nPort 8080, RFC 7231, 40 of 2026, ADR of 2026, 0800 calls, ADR 2026-10-12, step 12, ISO 0012, see [plan](../plans/0044-plan.md).\n"))
        self.assertIn("0004-use-one-queue.md", self.decide("new", "Use one queue"))

    def test_several_numbers_in_one_breath_are_all_seen(self):
        self.write("docs/adr/0001-a.md", record(1, "A", more="\nSee ADR-0002, 0003 and 0007. ADRs 8 and 9 follow in 10 days.\n"))
        self.assertIn("because 9 is taken", self.decide("new", "Use one queue"))

    def test_double_numbers_with_different_names_are_found_and_end_with_an_error(self):
        self.shop()
        out = self.decide("check", code=1)
        self.assertIn("docs/adr/0004-retry-failed-payments.md:1  0004 is also the number of 0004-keep-sessions-in-the-database.md, which is older. "
                      "Repair: renumber docs/adr/0004-retry-failed-payments.md 10", out)



STYLES = {  # file: (text of a record, new file, lines that the skeleton must have in this order, what it must not have)
    "adr-tools": ("doc/adr/0004-use-mail.md", "# 4. Use mail\n\nDate: 2025-01-10\n\n## Status\n\nAccepted\n\n## Context\n\nx\n\n## Decision\n\nx\n\n## Consequences\n\nx\n",
                  "doc/adr/0005-use-a-queue.md", ["# 5. Use a queue", "Date: TODAY", "## Status", "Proposed", "## Context", "## Decision", "not known}", "## Consequences"], "Deciders"),
    "Nygard": ("doc/arch/adr/adr-007.md", "# ADR 7: Use mail\n\n## Status\nAccepted\n\n## Context\nx\n\n## Decision\nx\n\n## Consequences\nx\n",
               "doc/arch/adr/adr-008-use-a-queue.md", ["# ADR 8: Use a queue", "## Status\nProposed", "## Context\n{", "## Consequences"], "Date"),
    "MADR 4": ("docs/decisions/0000-use-mail.md", "---\nstatus: accepted\ndate: 2025-01-10\ndecision-makers:\n  - Mira\n  - Jonas\n---\n# Use mail\n\n## Context and Problem Statement\n\nx\n\n## Considered Options\n\n* Mail\n* Fax\n\n"
               "## Decision Outcome\n\nChosen option: Mail\n\n### Consequences\n\n* Good\n\n## Pros and Cons of the Options\n\n### Mail\n\nx\n",
               "docs/decisions/0001-use-a-queue.md", ["---\nstatus: proposed", "date: TODAY", "decision-makers: {who decided, by name}\n---", "# Use a queue", "## Considered Options", "- {Rejected", "## Decision Outcome", "### Consequences"], "### Mail"),
    "MADR 2": ("docs/adr/0004-use-mail.md", "# Use mail\n\n* Status: accepted\n* Deciders: Mira <!-- optional -->\n* Date: 2025-01-10\n\n## Context and Problem Statement\n\nx\n\n## Considered Options\n\n* Mail\n* Fax\n\n## Decision Outcome\n\nx\n\n"
               "### Positive Consequences\n\nx\n\n### Negative Consequences\n\nx\n",
               "docs/adr/0005-use-a-queue.md", ["# Use a queue", "* Status: proposed", "* Deciders: {who decided, by name}\n", "* Date: TODAY", "### Positive Consequences"], "optional"),
    "dates": ("docs/adr/2025-01-10-use-mail.md", "# Use mail\n\n## Context\nx\n\n## Decision\nx\n\n## Alternatives\nx\n\n## Consequences\nx\n",
              "docs/adr/TODAY-use-a-queue.md", ["# Use a queue", "## Context", "## Decision", "## Alternatives", "## Consequences"], "ADR-"),
    "log4brains": ("docs/adr/20250110-use-mail.md", "# Use mail\n\n- Status: accepted\n- Date: 2025-01-10\n\n## Context\n\nx\n\n## Decision\n\nx\n",
                   "docs/adr/DAY-use-a-queue.md", ["# Use a queue", "- Status: proposed", "- Date: TODAY"], "NUMBER"),
    "free form": (".agents/adr/0001-use-mail.md", "# Use mail\n\nFax is slow, so we use mail.\n\n## The constraint: one mail for each order\n\nx\n",
                  ".agents/adr/0002-use-a-queue.md", ["# ADR-0002: Use a queue", "**Deciders**: {who decided, by name}", "## Alternatives considered"], "The constraint"),
}


class Style(Project):
    def test_a_project_keeps_its_own_style(self):
        for name, (file, text, new, wanted, unwanted) in STYLES.items():
            with self.subTest(name):
                self.write(file, text)
                out = self.decide("new", "Use a queue").replace(str(TODAY), "TODAY").replace(TODAY.strftime("%Y%m%d"), "DAY")
                self.assertIn(f"FILE: {new}\n", out)
                at = 0
                for part in wanted:
                    self.assertIn(part, out[at:])
                    at = out.index(part, at)
                self.assertNotIn(unwanted, out.split("-" * 20)[1])
                shutil.rmtree(self.repo / file.split("/")[0])

    def test_the_first_record_gets_our_short_form(self):
        before = self.snapshot()
        out = self.decide("new", "Store prices as whole cents.")
        self.assertIn("FILE: docs/adr/0001-store-prices-as-whole-cents.md (the folder is new)", out)
        self.assertIn(f"# ADR-0001: Store prices as whole cents\n\n**Date**: {TODAY}\n**Status**: proposed\n**Deciders**: {{", out)
        self.assertEqual(self.snapshot(), before)
        self.decide("new", "Store prices as whole cents", "--status", "accepted", "--write")
        self.assertIn("**Status**: accepted", self.read("docs/adr/0001-store-prices-as-whole-cents.md"))
        out = self.decide("check", code=1)
        self.assertIn("nobody named who decided, no rejected option", out)
        self.assertRegex(out, r"0001-store-prices-as-whole-cents.md:5  5 places in \{ \} are not filled in")

    def test_titles_in_other_scripts_and_with_strange_signs(self):
        for title, slug in (("Café orders don't use C# / .NET", "café-orders-dont-use-c-net"), ("விலைகளை பைசாவில் சேமி", "விலைகளை-பைசாவில்-சேமி"), ("../../etc/passwd", "etc-passwd"), ("***", "decision"),
                            ("long words " * 30, "long-words-long-words-long-words-long-words-long-words-long-words-long")):
            with self.subTest(title):
                self.assertIn(f"FILE: docs/adr/0001-{slug}.md", self.decide("new", title))
        self.decide("new", " ", code=1)

    def test_an_existing_file_is_never_overwritten(self):
        self.write("docs/adr/2025-01-10-a.md", "# A\n\n## Decision\nx\n")
        self.decide("new", "Use a queue", "--write")
        self.write(f"docs/adr/{TODAY}-use-a-queue.md", "mine")
        self.assertIn("Not written", self.decide("new", "Use a queue", "--write", code=1))
        self.assertEqual(self.read(f"docs/adr/{TODAY}-use-a-queue.md"), "mine")


    def test_a_new_record_has_a_title_even_if_the_last_one_underlines_its_own(self):
        self.write("docs/adr/0001-a.md", "ADR 1: A\n========\n\nStatus: Accepted\nDate: 2025-01-10\n\n## Context\nx\n\n## Decision\nx\n\n## Alternatives\nNot known.\n")
        self.assertIn(f"\n# 2. Use a queue\n\nStatus: Proposed\nDate: {TODAY}\n", self.decide("new", "Use a queue"))

    def test_a_new_record_divides_the_consequences_as_the_last_one_does(self):
        self.write("docs/adr/0001-a.md", "# ADR-0001: A\n\n**Status**: accepted\n**Date**: 2025-01-10\n\n## Context\nx\n\n## Decision\nx\n\n## Alternatives Considered\n### Mail\n- Why not: slow\n\n"
                   "## Consequences\n### Positive\n- x\n### Negative\n- x\n### Risks (with mitigation)\n- x\n### Billing needs a reader\nx\n")
        out = self.decide("new", "Use a queue")
        self.assertRegex(out, r"## Consequences\n### Positive\n- \{.+\}\n### Negative\n- \{.+\}\n### Risks \(with mitigation\)\n- \{.+\}\n")
        self.assertNotIn("Billing", out)
        self.assertNotIn("Mail", out)

    def test_a_new_record_keeps_a_table_at_the_top(self):
        body = "\n## Context\nx\n\n## Decision\nx\n\n## Alternatives\nNot known.\n"
        for table, wanted in (("| Status | Accepted |\n|---|---|\n| Supersedes | ADR-0009 |\n| Date | 2025-01-10 |\n", f"| Status | Proposed |\n|---|---|\n| Date | {TODAY} |\n"),
                              ("| Field | Value |\n|---|---|\n| **Date** | 2025-01-10 |\n| **Status** | accepted |\n", f"| Field | Value |\n|---|---|\n| **Date** | {TODAY} |\n| **Status** | proposed |\n"),
                              ("| Status | Date | Ticket |\n|---|---|---|\n| accepted | 2025-01-10 | X-12 |\n", f"| Status | Date | Ticket |\n|---|---|---|\n| proposed | {TODAY} |  |\n")):
            with self.subTest(table):
                self.write("docs/adr/0001-a.md", f"# ADR-0001: A\n\n{table}{body}")
                self.assertIn(f"# ADR-000{'2' if '0009' not in table else '10'}: Use a queue\n\n{wanted}\n## Context".replace("000" + "10", "0010"), self.decide("new", "Use a queue"))


class Afterwards(Project):
    def test_a_record_written_later_says_so_and_carries_both_dates(self):
        out = self.decide("new", "Host in one region", "--decided", "2025-03-04", "--write")
        self.assertIn(f"# ADR-0001: Host in one region\n\nWritten afterwards, on {TODAY}.\n\n**Date**: 2025-03-04\n**Status**: accepted", out)
        self.assertNotIn("WRITTEN LATER", self.decide("check", code=1))

    def test_a_date_is_only_as_exact_as_it_is_known(self):
        self.assertIn("**Date**: 2025-03\n", self.decide("new", "Host in one region", "--decided", "2025-03"))
        self.assertIn("**Date**: not known\n", self.decide("new", "Host in one region", "--decided", "unknown"))
        self.assertNotIn("afterwards", self.decide("new", "Host in one region", "--decided", ago(3)))
        for wrong in ("last spring", "2025-13", "2025-02-30", ago(-9)):
            self.assertIn("as exact as it is known", self.decide("new", "X", "--decided", wrong, code=2))

    def test_a_late_record_that_looks_as_if_it_was_written_in_time_is_found(self):
        self.start()
        self.write("docs/adr/0001-a.md", record(1, "A", "2025-03-04"))
        self.write("docs/adr/0002-b.md", record(2, "B", "2025-08-01"))
        self.commit("2025-08-05")
        out = self.decide("check", code=1)
        self.assertIn("docs/adr/0001-a.md:3  decided 2025-03-04, written 2025-08-05, 154 days later", out)
        self.assertNotIn("0002-b.md", out)
        self.write("docs/adr/0001-a.md", record(1, "A", "2025-03-04", more="\nWritten afterwards, on 2025-08-05.\n"))
        self.assertIn("no faults", self.decide("check"))

    def test_two_dates_far_apart_without_a_word_about_it(self):
        self.write("docs/adr/0001-a.md", record(1, "A", "2025-03-04", more="**Written**: 2025-09-01\n"))
        self.assertIn("docs/adr/0001-a.md:3  decided 2025-03-04, written 2025-09-01, 181 days later", self.decide("check", code=1))
        self.write("docs/adr/0001-a.md", record(1, "A", "2025-03-04", more="**Written**: 2025-03-10\n"))
        self.assertIn("no faults", self.decide("check"))

    def test_a_folder_that_moved_and_a_first_commit_are_no_late_records(self):
        self.start()
        self.write("adr/0001-a.md", record(1, "A", "2024-02-01"))
        self.commit("2024-02-02")
        self.git("mv", "adr", "decisions")
        self.commit("2025-08-05")
        self.assertIn("no faults", self.decide("check"))
        shutil.rmtree(self.repo / ".git", onerror=lambda f, path, e: (os.chmod(path, 0o700), f(path)))
        self.start()
        out = self.decide("check")
        self.assertIn("git does not show when 1 of the records were written", out)

    def test_a_date_that_is_not_exact_gets_the_benefit_of_the_doubt(self):
        for text, day in (("4 March 2025", "2025-12-31"), ("2025-03", "2025-03-31"), ("2025", "2025-12-31"), ("2025/03/04 (late)", "2025-03-04"),
                          ("soon", "None"), ("2025-19-01", "None"), ("", "None")):
            self.assertEqual(str(decide.when(text)), day, text)


class Replace(Project):
    def test_one_step_sets_the_status_and_both_links(self):
        self.shop()
        self.write("docs/adr/0010-cache-prices-until-they-change.md", record(10, "Cache prices until they change", "2026-03-01"))
        before = self.snapshot()
        out = self.decide("replace", 3, 10)
        self.assertIn("docs/adr/0003-store-prices-in-cents.md:4\n  - **Status**: accepted\n  + **Status**: superseded by [ADR-0010](0010-cache-prices-until-they-change.md)", out)
        self.assertIn("docs/adr/0010-cache-prices-until-they-change.md:5\n  + **Supersedes**: [ADR-0003](0003-store-prices-in-cents.md)", out)
        self.assertEqual(self.snapshot(), before)
        self.decide("replace", 3, 10, "--write")
        out = self.decide("check", code=1)
        self.assertNotIn("0010-cache", out.split("INDEX")[0])
        self.assertNotIn("0003", out.split("INDEX")[0])
        self.assertIn("Nothing to do", self.decide("replace", 3, 10, "--write"))

    def test_who_accepted_it_and_when_and_what_it_amends_stays_readable(self):
        self.write("docs/adr/0003-c.md", record(3, "C", "2024-01-01"))
        for status, kept in (("Accepted on 2024-05-02 by Marta and Jon, trial until June",) * 2, ("Accepted, amends [ADR-0003](0003-c.md)",) * 2, ("accepted, partially superseded by ADR-0003",) * 2,
                             ("2024-05-02: Accepted",) * 2, ("Accepted", ""), ("superseded by ADR-0009", ""), ("Superseded", "")):
            with self.subTest(status):
                self.write("docs/adr/0001-a.md", record(1, "A", "2024-05-02", status))
                self.write("docs/adr/0002-b.md", record(2, "B", "2025-02-01"))
                self.decide("replace", 1, 2, "--write")
                line = next(x for x in self.read("docs/adr/0001-a.md").splitlines() if "Status" in x)
                self.assertEqual(line.lower(), f"**status**: superseded by [ADR-0002](0002-b.md){f' (was {kept})' * bool(kept)}".lower())
                self.assertIn("no faults", self.decide("check"))
                self.assertIn("Not in force: 1 replaced (0001)", self.decide("current"))
                self.assertIn("Nothing to do", self.decide("replace", 1, 2))
        self.write("docs/adr/README.md", "| ADR | Title | Status |\n|---|---|---|\n| [0001](0001-a.md) | A | accepted |\n| [0002](0002-b.md) | B | accepted |\n| [0003](0003-c.md) | C | accepted |\n")
        self.write("docs/adr/0001-a.md", record(1, "A", "2024-05-02", "superseded by ADR-0002 (was accepted by Marta)"))
        self.decide("index", "--write")
        self.assertIn("| [0001](0001-a.md) | A | superseded by ADR-0002 |\n", self.read("docs/adr/README.md"))

    def test_a_comment_behind_a_setting_stays_a_comment(self):
        for was, now in (("accepted # by Mira, see #12", "superseded by [A] # by Mira, see #12"), ('"accepted" # by Mira', '"superseded by [A]" # by Mira'), ('"accepted, see #12"', '"superseded by [A] (was accepted, see #12)"')):
            with self.subTest(was):
                for n, name in ((1, "a"), (2, "b")):
                    self.write(f"docs/adr/000{n}-{name}.md", f"---\nstatus: {was}\ndate: 2025-02-01 # a Saturday\ndeciders: Mira\n---\n\n# {name}\n\n## Context\nx\n\n## Decision\nx\n\n## Alternatives\nNot known.\n")
                self.decide("replace", 1, 2, "--write")
                self.assertIn(f"\nstatus: {now.replace('[A]', '[ADR-0002](0002-b.md)')}\n", self.read("docs/adr/0001-a.md"))
                self.assertIn("no faults", self.decide("check"))

    def test_the_front_matter_stays_readable_for_other_programs(self):
        head, told = "---\nstatus: {}\ndate: 2025-0{}-01\ndeciders: Mira\n---\n\n# {}\n\n## Decision\nx\n\n## Alternatives\nNot known.\n", "accepted, partly superseded by [ADR-0002](0002-b.md). Still holds: the {0}big{0} rule, see #3"
        for was, now in (("accepted", f'"{told.format(chr(39))}"'), ('"accepted"', f'"{told.format(chr(39))}"'), ("'accepted'", f"'{told.format(chr(34))}'"), ('"accepted" # since May', f'"{told.format(chr(39))}" # since May')):      # in YAML a colon and a # need quotation marks around the text
            with self.subTest(was):
                self.write("docs/adr/0001-a.md", head.format(was, 1, "A"))
                self.write("docs/adr/0002-b.md", head.format(was, 2, "B"))
                self.decide("replace", 1, 2, "--keeps", 'the "big" rule, see #3', "--write")
                self.assertIn(f"\nstatus: {now}\n", self.read("docs/adr/0001-a.md"))
                mark = was[0] if was[0] in "\"'" else '"'
                self.assertIn(f"\nsupersedes: {mark}[ADR-0001](0001-a.md) in part{mark}\n", self.read("docs/adr/0002-b.md"))
                self.assertIn("no faults", self.decide("check"))
        for n, title in ((3, "Storage: choice 1"), (4, 'Storage: the "big" one')):
            self.write(f"docs/adr/storage-{n}.md", head.format("accepted", n, title))
        self.decide("replace", "storage-3", "storage-4", "--write")
        self.assertIn("\nstatus: \"superseded by [Storage: the 'big' one](storage-4.md)\"\n", self.read("docs/adr/storage-3.md"))
        self.assertIn('\nsupersedes: "[Storage: choice 1](storage-3.md)"\n', self.read("docs/adr/storage-4.md"))

    def test_a_status_in_a_table_is_read_and_changed_in_its_place(self):
        body = "\n## Decision\nx\n\n## Alternatives\nNot known.\n"
        for table in ("| Status | {s} |\n|---|---|\n{n}| Date | {d} |\n| Deciders | Mira |\n", "| Field    | Value |\n|:---------|------:|\n| **Date** | {d} |\n| **Status** | {s} |\n{n}| **Owner** | Mira |\n",
                      "| Status | Date | Decided by |\n|---|---|---|\n| {s} | {d} | Mira |\n{n}"):
            with self.subTest(table):
                self.write("docs/adr/0001-a.md", f"# ADR-0001: A\n\n{table.format(s='Accepted', d='2024-05-02', n='')}{body}")
                self.write("docs/adr/0002-b.md", f"# ADR-0002: B\n\n{table.format(s='Accepted', d='2025-02-01', n='')}{body}")
                self.assertIn("no faults", self.decide("check"))
                self.decide("replace", 1, 2, "--write")
                self.assertEqual(self.read("docs/adr/0001-a.md"), f"# ADR-0001: A\n\n{table.format(s='Superseded by [ADR-0002](0002-b.md)', d='2024-05-02', n='')}{body}")
                row = "\nSupersedes [ADR-0001](0001-a.md)\n" if "Decided by" in table else "| **Supersedes** | [ADR-0001](0001-a.md) |\n" if "**" in table else "| Supersedes | [ADR-0001](0001-a.md) |\n"
                self.assertEqual(self.read("docs/adr/0002-b.md"), f"# ADR-0002: B\n\n{table.format(s='Accepted', d='2025-02-01', n=row)}{body}")
                self.assertIn("no faults", self.decide("check"))

    def test_an_index_is_only_asked_for_where_there_is_one(self):
        self.write("docs/adr/0001-a.md", record(1, "A"))
        self.assertIn("then run check.", self.decide("new", "B", "--status", "accepted", "--write"))
        self.assertIn("Then run check.", self.decide("replace", 1, 2, "--write"))
        self.write("docs/adr/README.md", "# How we decide\n")
        self.assertIn("then run check.", self.decide("new", "C", "--status", "accepted", "--write"))
        self.write("docs/adr/README.md", "- [1](0001-a.md)\n")
        self.assertIn("then run index --write and check.", self.decide("new", "D", "--write"))
        self.assertIn("Then run index --write and check.", self.decide("replace", 2, 3, "--write"))

    def test_only_the_missing_side_is_added(self):
        self.shop()
        out = self.decide("replace", "ADR-0002", "0005", "--write")
        self.assertIn("0005-publish-order-events.md already says that it supersedes 0002", out)
        self.assertEqual(self.read("docs/adr/0005-publish-order-events.md").count("Supersedes"), 1)
        self.assertNotIn("0005 replaces it", self.decide("check", code=1))

    def test_in_the_form_and_the_words_of_the_project(self):
        self.write("doc/adr/0001-a.md", "# 1. A\n\nDate: 2025-01-10\n\n## Status\n\nSuperceded by [2. B](0002-b.md)\n\n## Context\n\nx\n")
        self.write("doc/adr/0002-b.md", "# 2. B\n\nDate: 2025-02-10\n\n## Status\n\nAccepted\n\nSupercedes [1. A](0001-a.md)\n\n## Context\n\nx\n")
        self.write("doc/adr/0003-c.md", "# 3. C\n\nDate: 2025-03-10\n\n## Status\n\nAccepted\n\n## Context\n\nx\n")
        self.decide("replace", 2, 3, "--write")
        self.assertIn("## Status\n\nSuperceded by [3. C](0003-c.md)\n\nSupercedes [1. A](0001-a.md)\n", self.read("doc/adr/0002-b.md"))
        self.assertIn("## Status\n\nAccepted\n\nSupercedes [2. B](0002-b.md)\n\n## Context", self.read("doc/adr/0003-c.md"))
        self.write("docs/decisions/0001-a.md", "---\nstatus: accepted\ndate: 2025-01-10\n---\n# A\n\n## Decision Outcome\nx\n")
        self.write("docs/decisions/0002-b.md", "---\nstatus: accepted\ndate: 2025-02-10\n---\n# B\n\n## Decision Outcome\nx\n")
        self.decide("replace", 1, 2, "--write", "--folder", "docs/decisions")
        self.assertIn("status: superseded by [ADR-0002](0002-b.md)\n", self.read("docs/decisions/0001-a.md"))
        self.assertIn('status: accepted\nsupersedes: "[ADR-0001](0001-a.md)"\n', self.read("docs/decisions/0002-b.md"))

    def test_links_work_in_a_project_with_several_parts(self):
        self.write("docs/adr/0012-one-login.md", record(12, "One login for all parts", "2025-05-01"))
        self.write("packages/shop/docs/adr/0003-own-login.md", record(3, "The shop has its own login"))
        self.write("packages/pay/docs/adr/0003-cards.md", record(3, "Cards only"))
        self.assertIn("3 can mean 2 records", self.decide("replace", 3, 12, code=3))
        self.decide("replace", "packages/shop/docs/adr/0003-own-login.md", 12, "--write")
        link = re.search(r"superseded by \[ADR-0012\]\((.+)\)", self.read("packages/shop/docs/adr/0003-own-login.md"))[1]
        self.assertTrue((self.repo / "packages/shop/docs/adr" / link).is_file())
        self.assertIn("(../../packages/shop/docs/adr/0003-own-login.md)", self.read("docs/adr/0012-one-login.md"))
        self.assertIn("no faults", self.decide("check"))
        self.assertIn("0004-use-one-queue.md", self.decide("new", "Use one queue", "--folder", "packages/shop"))  # 0012 belongs to the other folder

    def test_what_makes_no_sense_is_refused(self):
        self.shop()
        self.write("docs/adr/0010-new.md", record(10, "New", "2026-03-01", "proposed"))
        before = self.snapshot()
        self.assertIn('0010 is not in force (proposed), so 0003 still counts', self.decide("replace", 3, 10, "--write", code=1))
        self.assertIn("The order is: replace OLD NEW", self.decide("replace", 5, 3, "--write", code=1))
        self.assertIn("mean the same record", self.decide("replace", 3, 3, "--write", code=1))
        self.write("docs/adr/0011-newer.md", record(11, "Newer", "2026-04-01", "proposed", more="**Supersedes**: ADR-0003\n"))
        self.assertIn("this would be a circle", self.decide("replace", 11, 3, "--write", code=1))
        before = self.snapshot()
        self.assertIn("4 can mean 2 records. Name the file:", self.decide("replace", 4, 5, "--write", code=3))
        self.assertIn("no record 99", self.decide("replace", 99, 5, "--write", code=1))
        self.assertEqual(self.snapshot(), before)

    def test_a_comment_beside_the_status_and_a_record_without_a_status(self):
        self.write("docs/adr/0001-a.md", "# A\n\n* Status: accepted <!-- optional -->\n* Date: 2025-01-10\n\n## Decision\nx\n")
        self.write("docs/adr/0002-b.md", "# B\n\nWe use b.\n")
        self.decide("replace", 1, 2, "--write")
        self.assertIn("* Status: superseded by [ADR-0002](0002-b.md) <!-- optional -->\n", self.read("docs/adr/0001-a.md"))
        self.assertEqual(self.read("docs/adr/0002-b.md"), "# B\n\nSupersedes [ADR-0001](0001-a.md)\n\nWe use b.\n")
        self.write("docs/adr/0003-c.md", record(3, "C"))
        self.decide("replace", 2, 3, "--write")
        self.assertIn("# B\n\n**Status**: superseded by [ADR-0003](0003-c.md)\n", self.read("docs/adr/0002-b.md"))
        self.assertIn("Nothing to do", self.decide("replace", 2, 3))

    def test_line_ends_and_encoding_stay_as_they_were(self):
        text = record(1, "Café orders").replace("\n", "\r\n")
        self.write("docs/adr/0001-a.md", b"\xef\xbb\xbf" + text.encode("utf-8"))
        self.write("docs/adr/0002-b.md", record(2, "B").replace("\n", "\r\n").replace("shop", "caf\u00e9").encode("cp1252"))
        self.decide("replace", 1, 2, "--write")
        one, two = (self.repo / "docs/adr/0001-a.md").read_bytes(), (self.repo / "docs/adr/0002-b.md").read_bytes()
        self.assertEqual(one, b"\xef\xbb\xbf" + text.replace("**: accepted", "**: superseded by [ADR-0002](0002-b.md)").encode("utf-8"))
        self.assertEqual((two.count(b"\r\n"), two.count(b"caf\xe9")), (two.count(b"\n"), 1))
        self.assertIn(b"\r\n**Supersedes**: [ADR-0001](0001-a.md)\r\n", two)


class House(Project):
    """A folder of a club or a small firm with words of its own gets no foreign ones."""

    LIST = "# Decisions\n\n| No. | Decision | Status |\n|---|---|---|\n| 0001 | Record on the old computer | in force |\n| 0002 | Recordings as MP3 | in force |\n"

    def setUp(self):
        super().setUp()
        page = "# {0} {1}\n\nStatus: in force\nDecided: {2} by Lena and Marek\n\n## What it was about\n\nIt has to play.\n\n## What we chose\n\nThis.\n\n## What we did not choose\n\n- WAV: too large.\n"
        self.write("docs/decisions/0001-old-computer.md", page.format("0001", "Record on the old computer", "2024-02-06"))
        self.write("docs/decisions/0002-mp3.md", page.format("0002", "Recordings as MP3", "2024-02-06"))
        self.write("docs/decisions/0003-opus.md", page.format("0003", "Recordings as Opus", "2026-01-08"))

    def test_its_own_words_and_numbers_are_kept(self):
        self.decide("replace", "2", "3", "--write")
        self.assertIn("Status: replaced by [0003](0003-opus.md)\n", self.read("docs/decisions/0002-mp3.md"))
        self.assertIn("Status: in force\nReplaces: [0002](0002-mp3.md)\n", self.read("docs/decisions/0003-opus.md"))
        self.assertIn("3 records, no faults", self.decide("check"))

    def test_what_still_holds_is_said_and_the_old_record_stays_in_force(self):
        out = self.decide("replace", "2", "3", "--keeps", "the rule for the file names.", "--write")
        self.assertIn("Status: in force, partly replaced by [0003](0003-opus.md). Still holds: the rule for the file names\n", self.read("docs/decisions/0002-mp3.md"))
        self.assertIn("Replaces: [0002](0002-mp3.md) in part\n", self.read("docs/decisions/0003-opus.md"))
        self.assertIn("0002  Recordings as MP3", self.decide("current"), out)
        self.assertIn("3 records, no faults", self.decide("check"))

    def test_a_replaced_record_has_nothing_left_to_keep(self):
        self.decide("replace", "1", "2", "--write")
        self.assertIn("--keeps needs a status", self.decide("replace", "1", "2", "--keeps", "x", code=1))

    def test_a_list_without_links_is_left_to_the_user(self):
        self.write("docs/decisions/README.md", self.LIST)
        self.assertIn("has a list of its own, without links, from line 5 to 6", self.decide("index", "--write", code=3))
        self.assertEqual(self.read("docs/decisions/README.md"), self.LIST)

    def test_options_under_other_headings_count(self):
        for name in ("What we did not choose", "Why not the others", "Other ways we looked at", "Not chosen", "What we didn't take"):
            self.write("docs/decisions/0001-old-computer.md", f"# 0001 A\n\nStatus: in force\nDecided: 2024-02-06 by Lena\n\n## {name}\n\n- WAV: too large.\n- FLAC: too large as well.\n")
            self.assertIn("no faults", self.decide("check"), name)


class Current(Project):
    def test_one_short_line_for_each_decision_in_force(self):
        for n in range(1, 41):
            self.write(f"docs/adr/{n:04d}-choice-{n}.md", record(n, f"Choice {n}", status="accepted" if n > 35 else f"superseded by ADR-{n + 1:04d}") + "Word " * 300)
        out = self.decide("current").splitlines()
        self.assertEqual(out[0], "0036  Choice 36  (2025-03-04)  docs/adr/0036-choice-36.md")
        self.assertEqual(len(out), 6)
        self.assertIn("Not in force: 35 replaced (0001, 0002,", out[5])

    def test_a_replaced_record_that_still_says_accepted_is_not_listed_as_in_force(self):
        self.shop()
        out = self.decide("current")
        self.assertNotIn("0002  Send orders", out)
        self.assertIn('0002 still says "accepted", but 0005 replaces it', out)
        self.assertIn("0006 was replaced by 0009-cache-prices-until-they-change.md, which does not exist here", out)
        self.assertIn("0007  Host in one region  (no date)", out)

    def test_a_status_word_in_the_title_of_another_record_is_not_the_status(self):
        self.write("doc/adr/0001-a.md", "# 1. Open the shop API\n\n## Status\n\nSuperceded by [2. Close it](0002-b.md)\n\n## Decision\n\nx\n")
        self.write("doc/adr/0002-b.md", "# 2. Close it\n\n## Status\n\n2025-01-10: Proposed\n2025-02-10: Accepted\n\nSupercedes [1. Open the shop API](0001-a.md)\n\n## Decision\n\nx\n")
        self.assertEqual(self.decide("current"), "0002  Close it  (no date)  doc/adr/0002-b.md\nNot in force: 1 replaced (0001)\n")

    def test_status_words(self):
        for text, wanted in (("Accepted (v2.3; amended v2.6)", "force"), ("implemented", "force"), ("Proposed, awaiting approval", "open"), ("Superceded by [3. X](0003-x.md)", "replaced"), ("~~accepted~~ rejected", "gone"),
                             ("accepted, partially superseded by 0005", "force"), ("Vigente", ""), ("", "")):
            self.assertEqual(decide.state(text), wanted, text)

    def test_a_part_of_a_decision_that_was_replaced_leaves_the_rest_in_force(self):
        self.write("docs/adr/0001-a.md", record(1, "A"))
        self.write("docs/adr/0002-b.md", record(2, "B", "2025-06-01", more="**Supersedes**: ADR-0001 in part\n"))
        self.assertIn("0001  A", self.decide("current"))
        self.assertIn("no faults", self.decide("check"))

    def test_a_decision_that_was_replaced_in_part_says_what_still_holds(self):
        self.write("docs/adr/0001-a.md", record(1, "Orders and files together"))
        self.write("docs/adr/0002-b.md", record(2, "Files on their own", "2025-06-01"))
        self.decide("replace", 1, 2, "--keeps", "orders stay in the database", "--write")
        self.assertEqual(self.decide("current"), "0001  Orders and files together  (2025-03-04, accepted, partly superseded by ADR-0002. Still holds: orders stay in the database)  docs/adr/0001-a.md\n"
                                                 "0002  Files on their own  (2025-06-01)  docs/adr/0002-b.md\n")
        for status, words in (("accepted", ", partly replaced by 0002"), ("proposed", "")):      # only the newer record says it, and a proposal replaces nothing yet
            self.write("docs/adr/0001-a.md", record(1, "Orders and files together"))
            self.write("docs/adr/0002-b.md", record(2, "Files on their own", "2025-06-01", status, more="**Supersedes**: ADR-0001 in part\n"))
            self.assertIn(f"0001  Orders and files together  (2025-03-04{words})  docs", self.decide("current"))

    def test_a_proposal_replaces_nothing_yet(self):
        self.write("docs/adr/0001-a.md", record(1, "A"))
        self.write("docs/adr/0002-b.md", record(2, "B", status="proposed", more="**Supersedes**: ADR-0001\n"))
        out = self.decide("current")
        self.assertIn("0001  A", out)
        self.assertIn("Not in force: 1 only proposed (0002)", out)

    def test_records_without_a_status_are_listed_and_marked(self):
        self.write("docs/adr/0001-a.md", record(1, "A"))
        self.write("docs/adr/0002-b.md", record(2, "B", status=""))
        self.write("docs/adr/0003-c.md", record(3, "C", status="Vigente"))
        out = self.decide("current")
        self.assertIn("0002  B  (2025-03-04, no status)", out)
        self.assertIn('0003  C  (2025-03-04, status "Vigente")', out)

    def test_folders_of_all_kinds_are_found(self):
        self.start()
        for folder in ("docs/adr", "docs/decisions", "doc/adr", "adr", "architecture/decisions", "docs/architecture-decisions", ".agents/adr", "packages/shop/docs/adr"):
            self.write(f"{folder}/0001-{folder.replace('/', '-').strip('.')}.md", record(1, folder))
        self.write("notes/.adr-dir", "why we did it\n")
        self.write("notes/why we did it/0001-notes.md", record(1, "From the notes"))
        self.write("node_modules/x/docs/adr/0001-foreign.md", record(1, "Foreign"))
        self.write("src/decisions/engine.py", "x = 1\n")
        out = self.decide("current")
        self.assertEqual(out.count("0001  "), 9, out)
        self.assertNotIn("Foreign", out)
        self.assertEqual(self.decide("current", "--folder", "packages/shop").count("0001  "), 1)
        self.assertIn("FILE: packages/shop/docs/adr/0002-use-a-queue.md", self.decide("new", "Use a queue", cwd=self.repo / "packages/shop"))
        self.assertIn("Say which one is meant with --folder", self.decide("new", "Use a queue", code=3))

    def test_no_records(self):
        self.assertIn("No decision records below", self.decide("current", code=3))
        self.assertIn("No decision records below", self.decide("check", code=3))
        self.assertIn("nothing to list", self.decide("index", code=3))


class Check(Project):
    def test_every_planted_fault_with_its_line(self):
        self.shop()
        out = self.decide("check", code=1)
        for text in ("docs/adr: 8 records, 7 faults", 'docs/adr/0002-send-orders-through-a-queue.md:4  0002 says "accepted", but 0005 replaces it. Repair: replace 0002 0005',
                     "docs/adr/0006-cache-prices-for-one-hour.md:4  names 0009-cache-prices-until-they-change.md, which does not exist here",
                     'docs/adr/README.md:6  says "proposed" for 0002, the record says "accepted"', "docs/adr/README.md:7  names 0003-prices-as-integers.md, which is now 0003-store-prices-in-cents.md",
                     "docs/adr/README.md:8  has no entry for 0004-retry-failed-payments.md, 0005-publish-order-events.md, 0006-cache-prices-for-one-hour.md, 0007-host-in-one-region.md",
                     "docs/adr/0007-host-in-one-region.md:1  no date, nobody named who decided, no rejected option", "NOTE: this is no git repository"):
            self.assertIn(text, out)

    def test_good_records_give_no_alarm(self):
        self.write("docs/adr/0001-a.md", record(1, "A", status="superseded by [ADR-0002](0002-b.md)"))
        self.write("docs/adr/0002-b.md", record(2, "B", more="**Supersedes**: [ADR-0001](0001-a.md)\n", options="Not known. Nobody wrote it down."))
        self.write("docs/adr/0003-c.md", record(3, "C", options="") + "\nWe looked at ADR 1 and ADR-0002. A mailbox was rejected. ![x](0003-flow.png) [x](https://example.com/docs/adr/0099-x.md) `ADR-NNNN`\n\n```\nADR-0098\n```\n<!-- ADR-0097 -->\n")
        self.write("docs/adr/0003-flow.png", b"\x89PNG\x00")
        self.write("docs/adr/template.md", "# ADR-NNNN: {title}\n\n**Status**: proposed | accepted\n")
        self.write("docs/adr/README.md", "# Decisions\n\n- [ADR-0001](0001-a.md) - A (superseded)\n- [ADR-0002](0002-b.md) - B (Accepted)\n- [ADR-0003](0003-c.md) - C, about accepted orders\n\nSee [the guide](../guide.md).\n")
        self.assertIn("docs/adr: 3 records, no faults", self.decide("check"))

    def test_links_that_only_one_side_knows_and_links_that_lead_nowhere(self):
        self.write("docs/adr/0001-a.md", record(1, "A", status="superseded by ADR-0002"))
        self.write("docs/adr/0002-b.md", record(2, "B") + "\nSee [the old one](0007-gone.md) and ADR-0008.\n")
        self.write("docs/adr/0003-c.md", record(3, "C", status="superseded", more="**Replaces**: ADR-0009\n"))
        out = self.decide("check", code=1)
        self.assertIn("docs/adr/0002-b.md:1  does not name 0001, which says that it was replaced by 0002. Repair: replace 0001 0002", out)
        self.assertIn("docs/adr/0002-b.md:16  names 0007-gone.md, which does not exist here", out)
        self.assertIn("docs/adr/0002-b.md:16  names 0008, which does not exist here", out)
        self.assertIn("docs/adr/0003-c.md:6  names 0009, which does not exist here", out)
        self.assertIn("docs/adr/0003-c.md:4  0003 was replaced, but does not say by what", out)

    def test_nobody_is_pushed_to_make_up_a_rejected_option(self):
        for options, fault in (("Not known.", ""), ("- Mail. Rejected: slow.", ""), ("", "no rejected option"), ("- TODO", "no rejected option"), ("None", "no rejected option"), ("- {Rejected option, why, and where}", "no rejected option"),
                               ("No other way was looked at.", "")):
            with self.subTest(options):
                self.write("docs/adr/0001-a.md", record(1, "A").split("\n## Alternatives")[0] + f"\n## Alternatives considered\n{options}\n")
                out = self.decide("check", code=1 if fault else 0)
                self.assertIn(fault or "no faults", out)
        self.write("docs/adr/0001-a.md", record(1, "A", options="") + "\n## Considered Options\n\n* The queue\n")
        self.assertIn("no rejected option", self.decide("check", code=1))  # The one that was chosen is no rejected one
        self.write("docs/adr/0001-a.md", record(1, "A", options="") + "\n## Considered Options\n\nNot known.\n")
        self.assertIn("no faults", self.decide("check"))

    def test_a_field_that_no_record_has_is_the_style_and_not_forty_faults(self):
        for n in range(1, 41):
            self.write(f"docs/adr/{n:04d}-a{n}.md", record(n, f"A{n}", who=""))
        out = self.decide("check")
        self.assertIn("NOTE: docs/adr: nobody named who decided in any of the 40 records", out)
        self.assertLess(len(out), 600)

    def test_long_records_and_long_lists(self):
        for n in range(1, 31):
            self.write(f"docs/adr/{n:04d}-a{n}.md", record(n, f"A{n}") + "word " * 400)
        out = self.decide("check", code=1)
        self.assertRegex(out, r"docs/adr/0001-a1.md:1  4\d\d words, the limit is 400")
        self.assertIn("and 15 more, shown by --all", out)
        self.assertIn("0030-a30.md", self.decide("check", "--all", code=1))


class Index(Project):
    def rows(self, *names):
        for n, name in enumerate(names, 1):
            self.write(f"docs/adr/{n:04d}-{name.lower()}.md", record(n, name, f"2025-0{n}-01", "rejected" if name == "Dolphin" else "accepted"))

    def after(self, text):
        self.write("docs/adr/README.md", text)
        self.decide("index", "--write")
        got = self.read("docs/adr/README.md")
        self.assertIn("already matches the files", self.decide("index"))
        self.assertNotIn("INDEX", self.decide("check"))
        return got

    def test_the_stale_index_is_repaired_and_the_change_is_shown_first(self):
        self.shop()
        before = self.snapshot()
        out = self.decide("index")
        self.assertIn("+ | [0005](0005-publish-order-events.md) | Publish order events | accepted | 2026-02-03 |", out)
        self.assertIn("Nothing was changed", out)
        self.assertEqual(self.snapshot(), before)
        self.decide("index", "--write")
        text = self.read("docs/adr/README.md")
        self.assertEqual([re.search(r"\((.+?)\)", x)[1] for x in text.splitlines()[4:]], [r for r in sorted(p.name for p in (self.repo / "docs/adr").iterdir()) if r != "README.md"])
        self.assertIn("| [0002](0002-send-orders-through-a-queue.md) | Send orders through a queue | accepted | 2025-11-18 |", text)
        self.assertNotIn("INDEX", self.decide("check", code=1))

    def test_an_index_with_dead_entries_alone(self):
        self.rows("Apple")
        self.assertEqual(self.after("# Index\n\n- [Old](0007-old.md)\n"), "# Index\n\n| ADR | Title | Status | Date |\n|---|---|---|---|\n| [0001](0001-apple.md) | Apple | accepted | 2025-01-01 |\n")

    def test_the_list_of_adr_tools(self):
        self.rows("Apple", "Bear", "Cat")
        self.assertEqual(self.after("# Architecture Decision Records\n\n* [1. Apple](0001-apple.md)\n* [9. Gone](0009-gone.md)\n"),
                         "# Architecture Decision Records\n\n* [1. Apple](0001-apple.md)\n* [2. Bear](0002-bear.md)\n* [3. Cat](0003-cat.md)\n")

    def test_a_list_with_status_and_date(self):
        self.rows("Apple", "Bear", "Cat", "Dolphin")
        self.assertEqual(self.after("Intro.\n\n- [ADR-0001](0001-apple.md) - Apple (accepted, 2025-01-01)\n- [ADR-0002](0002-bear.md) - Bear (proposed), see the wiki\n\nEnd.\n"),
                         "Intro.\n\n- [ADR-0001](0001-apple.md) - Apple (accepted, 2025-01-01)\n- [ADR-0002](0002-bear.md) - Bear (accepted), see the wiki\n- [ADR-0003](0003-cat.md) - Cat (accepted, 2025-03-01)\n"
                         "- [ADR-0004](0004-dolphin.md) - Dolphin (rejected, 2025-04-01)\n\nEnd.\n")

    def test_a_list_that_hides_that_a_decision_was_replaced_in_part(self):
        self.rows("Apple", "Bear")
        table = "| ADR | Title | Status |\n|---|---|---|\n| [0001](0001-apple.md) | Apple | accepted |\n| [0002](0002-bear.md) | Bear | accepted |\n"
        self.write("docs/adr/README.md", table)
        self.assertIn("no faults", self.decide("check"))
        self.decide("replace", 1, 2, "--keeps", "the peel", "--write")
        self.assertIn('INDEX. Repair: index --write\n  docs/adr/README.md:3  says "accepted" for 0001', self.decide("check", code=1))
        self.assertEqual(self.after(table), table.replace("Apple | accepted", "Apple | accepted, partly superseded by ADR-0002. Still holds: the peel"))

    def test_newest_first_with_a_column_that_is_written_by_hand(self):
        self.rows("Apple", "Bear", "Cat")
        self.assertEqual(self.after("| # | Titel | Status | Note |\n|---|---|---|---|\n| 2 | [Bear](0002-bear.md) | \u2705 Accepted | ask Mira |\n| 1 | [Apple](0001-apple.md) | Proposed | old |\n"),
                         "| # | Titel | Status | Note |\n|---|---|---|---|\n| 3 | [Cat](0003-cat.md) | \u2705 Accepted |  |\n| 2 | [Bear](0002-bear.md) | \u2705 Accepted | ask Mira |\n| 1 | [Apple](0001-apple.md) | Accepted | old |\n")

    def test_a_title_that_begins_with_a_status_word_is_left_alone(self):
        for n, title in enumerate(("Open banking for all", "Accepted payment methods", "[RFC] Draft | final"), 1):
            self.write(f"docs/adr/{n:04d}-a{n}.md", record(n, title, f"2025-0{n}-01"))
        text = self.after("| ADR | Status | Title |\n|---|---|---|\n| [Open banking](0001-a1.md) | proposed | Open banking, short |\n| [0002](0002-a2.md) | accepted | Accepted payment methods |\n")
        self.assertEqual(text, "| ADR | Status | Title |\n|---|---|---|\n| [Open banking](0001-a1.md) | accepted | Open banking, short |\n| [0002](0002-a2.md) | accepted | Accepted payment methods |\n"
                               "| [0003](0003-a3.md) | accepted | [RFC] Draft \\| final |\n")
        (self.repo / "docs/adr/README.md").unlink()
        self.assertIn("* [(RFC) Draft | final](0003-a3.md)\n", self.after("* [Open banking for all](0001-a1.md)\n* [Accepted payment methods](0002-a2.md)\n"))

    def test_no_index_yet_and_a_readme_without_a_list(self):
        self.write("docs/adr/0001-a.md", record(1, "Apple | Pear", "2025-01-01"))
        self.assertIn("docs/adr/README.md:1\n  + # Decisions\n", self.decide("index"))
        self.write("docs/adr/README.md", "# How we decide\n")
        self.assertIn("NOTE: docs/adr/README.md has no list with links to the records, so there was nothing to compare", self.decide("check"))
        self.assertEqual(self.after("# How we decide\n\nTogether.\n\n"),
                         "# How we decide\n\nTogether.\n\n| ADR | Title | Status | Date |\n|---|---|---|---|\n| [0001](0001-a.md) | Apple \\| Pear | accepted | 2025-01-01 |\n")


class Renumber(Project):
    FILE = "docs/adr/0004-retry-failed-payments.md"

    def test_unclear_places_are_listed_and_nothing_changes_without_a_list(self):
        self.shop()
        before = self.snapshot()
        for extra in ((), ("--write",)):
            out = self.decide("renumber", self.FILE, 10, *extra)
            sure, unclear = out.split("UNCLEAR, can also mean 0004-keep-sessions-in-the-database.md")
            self.assertIn(self.FILE + ":1  # ADR-0004: Retry failed payments", sure)
            self.assertIn("src/payment_retry.py:3  # Three tries and no more: see ADR-0004.", unclear)
            self.assertIn("src/session_store.py:3  # Why the database: see ADR-0004.", unclear)
            self.assertNotIn("0004-keep-sessions-in-the-database.md:1", out)
            self.assertIn("Not searched: commit messages, pull requests, other branches", out)
        self.assertEqual(self.snapshot(), before)

    def test_only_confirmed_places_change(self):
        self.shop()
        self.start()
        self.write("docs/guide.md", "See [ADR-0004](adr/0004-retry-failed-payments.md), [ADR-0004](adr/0004-keep-sessions-in-the-database.md) and `docs/adr/0004-retry-failed-payments.md`.\n")
        sure, unclear = self.decide("renumber", self.FILE, 10).split("UNCLEAR")
        self.assertIn("docs/guide.md:1", sure)
        self.assertNotIn("docs/guide.md", unclear)  # A link says which record it means
        self.decide("renumber", self.FILE, "10", "--write", "--places", "src/payment_retry.py:3")
        self.assertFalse((self.repo / self.FILE).exists())
        self.assertTrue(self.read("docs/adr/0010-retry-failed-payments.md").startswith("# ADR-0010: Retry failed payments three times\n"))
        self.assertIn("see ADR-0010.", self.read("src/payment_retry.py"))
        self.assertIn("see ADR-0004.", self.read("src/session_store.py"))
        self.assertEqual(self.read("docs/guide.md"), "See [ADR-0010](adr/0010-retry-failed-payments.md), [ADR-0004](adr/0004-keep-sessions-in-the-database.md) and `docs/adr/0010-retry-failed-payments.md`.\n")
        self.assertNotIn("is also the number", self.decide("check", code=1))
        self.assertEqual(self.git("log", "--oneline").count("\n"), 1)

    def test_what_is_refused(self):
        self.shop()
        before = self.snapshot()
        self.assertIn("9 is taken: docs/adr/0006-cache-prices-for-one-hour.md:4. The next free number is 10", self.decide("renumber", self.FILE, 9, "--write", "--places", "all", code=1))
        self.assertIn("Not among the unclear places: src/other.py:1", self.decide("renumber", self.FILE, 10, "--write", "--places", "src/other.py:1", code=1))
        self.assertIn("4 can mean 2 records", self.decide("renumber", 4, 10, code=3))
        self.assertEqual(self.snapshot(), before)

    def test_a_write_protected_record_is_not_replaced_by_another_file(self):
        self.write("docs/adr/0001-a.md", record(1, "A"))
        before, real = self.snapshot(), os.access
        os.access = lambda path, mode: not mode & os.W_OK  # The system lets root write everywhere
        try:
            self.assertIn("it is write-protected. Nothing was changed", self.decide("renumber", "docs/adr/0001-a.md", 2, "--write", "--places", "none", code=1))
        finally:
            os.access = real
        self.assertEqual(self.snapshot(), before)

    def test_every_spelling_and_a_file_that_git_does_not_know(self):
        self.write("doc/adr/0004-a.md", "# 4. A\n\n## Status\n\nAccepted\n\n## Decision\n\nWait 4 days.\n")
        self.write("doc/adr/0005-b.md", "# 5. B\n\n## Status\n\nAccepted\n\nAmends [4. A](0004-a.md)\n\n## Decision\n\nLike ADR 4, but shorter. ADRs 3, 4 and 5.\n")
        self.write("a.ts", "// ADR4, adr-0004, ADR #4, ADR_0004; not ADR 40, ADR-0014 or 4\n")
        self.decide("renumber", "doc/adr/0004-a.md", 6, "--write", "--places", "all")
        self.assertEqual(self.read("a.ts"), "// ADR6, adr-0006, ADR #6, ADR_0006; not ADR 40, ADR-0014 or 4\n")
        self.assertIn("# 6. A\n", self.read("doc/adr/0006-a.md"))
        self.assertIn("Wait 4 days", self.read("doc/adr/0006-a.md"))
        self.assertIn("Amends [6. A](0006-a.md)\n\n## Decision\n\nLike ADR 6, but shorter. ADRs 3, 6 and 5.", self.read("doc/adr/0005-b.md"))


class Hostile(Project):
    def test_a_record_that_cannot_be_written_takes_the_others_back(self):
        first, bad = self.write("docs/adr/0001-a.md", record(1, "A")), self.repo / "gone/0002-b.md"
        before, out = first.read_bytes(), io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaisesRegex(SystemExit, "Nothing was changed: gone/0002-b.md could not be written"):
            decide.finish(decide.Library(), {first: (["a"], ["b"], "utf-8"), bad: ([], ["c"], "utf-8")}, True)
        self.assertEqual(first.read_bytes(), before)

    def test_strange_files_are_named_and_stop_nothing(self):
        self.write("docs/adr/0001-good.md", record(1, "Good"))
        self.write("docs/adr/0002-empty.md", "")
        self.write("docs/adr/0003-binary.md", b"\x00\x01\x02" * 50)
        self.write("docs/adr/0004-broken.md", b"# ADR-0004: Caf\xe9 \xff\n\n**Status**: accepted\n")
        self.write("docs/adr/-0005 it's \"quoted\".md" if os.name != "nt" else "docs/adr/-0005 it's quoted.md", record(5, "Odd name"))
        self.write("docs/adr/0006-front.md", "---\nstatus: accepted\n" + "x: y\n" * 5)
        self.write("docs/adr/0007-fence.md", "# ADR-0007: F\n\n```\n**Status**: rejected\n")
        with open(self.repo / "docs/adr/0008-huge.md", "wb") as f:
            f.truncate(50_000_000)
        if os.name != "nt":
            os.symlink(self.repo / "docs", self.repo / "docs/adr/circle")
            os.symlink("/etc/hostname", self.repo / "docs/adr/0010-outside.md")
            os.symlink("0011-self.md", self.repo / "docs/adr/0011-self.md")
            os.mkfifo(self.repo / "docs/adr/0012-pipe.md")
        start = time.time()
        out = self.decide("check", code=1)
        self.assertIn("docs/adr/0003-binary.md:1  is no text", out)
        self.assertIn("docs/adr/0008-huge.md:1  is no text, is larger than 2 MB", out)
        self.assertIn("0002-empty.md:1  no date, no status", out)
        out = self.decide("current")
        self.assertIn("0001  Good", out)
        self.assertIn("0003 could not be read", out)
        self.assertRegex(self.decide("new", "Use a queue"), r"FILE: docs/adr/00(09|13)-use-a-queue.md")
        self.decide("index")
        self.assertLess(time.time() - start, 20)

    def test_the_worst_texts_are_read_quickly(self):
        lib = decide.Library()
        for text in ("[" * 200_000, "[](<" * 50_000, "<!--" * 50_000, " " * 200_000 + "x", "#" * 200_000, "ADR 1" + ", 1" * 66_000, "**" * 100_000, "| " * 100_000, "{a b c " * 30_000, "status: " * 25_000, "superseded by " * 14_000, "0001 " * 40_000,
                     "## Status\n" * 5_000, "(" * 200_000, "| status |" + " " * 200_000 + "x|y", "|" + "-" * 200_000 + "x", "|-" * 100_000):
            with self.subTest(text[:12]):
                start = time.time()
                r = decide.Record(Path("0001-x.md"), "0001-x.md", f"# {text}\n\n**Status**: {text}\n\n## Alternatives\n{text}\n")
                for line in {*r.lines[:9], text[:200_000]}:
                    lib.named(self.repo, line, True)
                    decide.CHAIN.match(line), decide.TOLD.search(line), decide.GAP.search(line), decide.REJECTED.search(line), decide.AFTERWARDS.search(line), decide.plain(line)
                    decide.field_in(line), decide.when(line), decide.LABEL.match(line), decide.EMPTY.match(line[:300]), decide.RULE.match(line)
                r.lacks()
                self.assertLess(time.time() - start, 8)

    def test_secrets_and_hidden_signs_are_not_passed_on(self):
        token = "gh" + "p_" + "aB3dE5fG7hJ9" * 3
        self.write("docs/adr/0001-a.md", record(1, f"Use {token} \x1b[31mred \u202eevil"))
        self.write("docs/adr/0002-b.md", record(2, "B"))
        self.write("a.py", f"TOKEN = '{token}'  # ADR-0001\n")
        out = self.decide("current") + self.decide("index") + self.decide("replace", 1, 2) + self.decide("renumber", 1, 3)
        for text in (token, "\x1b", "\u202e"):
            self.assertNotIn(text, out)

    def test_a_folder_named_by_a_file_of_the_project_cannot_lead_outside(self):
        outside = self.repo.parent / "secret"
        outside.mkdir()
        (outside / "0001-private.md").write_text(record(1, "Private"), encoding="utf-8")
        self.write(".adr-dir", "../secret\n")
        self.assertIn("No decision records", self.decide("current", code=3))
        self.assertIn("FILE: docs/adr/0001-use-a-queue.md", self.decide("new", "Use a queue"))
        self.assertIn("Private", self.decide("current", "--folder", "../secret"))  # The user may name it

    def test_a_failed_write_changes_nothing(self):
        self.write("docs/adr/0001-a.md", record(1, "A"))
        self.write("docs/adr/0002-b.md", record(2, "B"))
        before, real = self.snapshot(), Path.write_bytes

        def fail(path, data):
            if path.name == "0002-b.md" and b"Supersedes" in data:
                raise OSError(28, "No space left on device")
            return real(path, data)

        Path.write_bytes = fail
        try:
            self.assertIn("Nothing was changed", self.decide("replace", 1, 2, "--write", code=1))
        finally:
            Path.write_bytes = real
        self.assertEqual(self.snapshot(), before)


class CommandLine(Project):
    def run_script(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.repo, capture_output=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "ascii"})

    def test_as_a_program_with_every_command(self):
        self.shop()
        self.write("docs/adr/0008-a.md", record(8, "Café விலை"))
        r = self.run_script("current")
        self.assertEqual((r.returncode, r.stderr), (0, b""))
        self.assertIn("Café விலை", r.stdout.decode("utf-8"))
        self.assertEqual(self.run_script("check").returncode, 1)
        self.assertEqual(self.run_script("new").returncode, 2)
        self.assertEqual(self.run_script("new", "x", "--write", "--print").returncode, 2)
        for name in ("current", "new", "replace", "check", "index", "renumber"):
            self.assertIn(name.encode(), self.run_script("--help").stdout)

    def test_it_leaves_nothing_behind(self):
        self.shop()
        before = self.snapshot()
        for args in (("current",), ("check",), ("index",), ("new", "x"), ("replace", "2", "5"), ("renumber", "docs/adr/0004-retry-failed-payments.md", "10")):
            self.run_script(*args)
        self.assertEqual(self.snapshot(), before)

    @unittest.skipIf(os.name == "nt", "Windows reports a closed pipe in another way")
    def test_a_reader_that_stops_early_makes_no_noise(self):
        self.shop()
        reading, writing = os.pipe()
        os.close(reading)  # As if `head` had already seen enough
        try:
            r = subprocess.run([sys.executable, str(SCRIPT), "current"], cwd=self.repo, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, stdout=writing, stderr=subprocess.PIPE)
        finally:
            os.close(writing)
        self.assertEqual((r.returncode, r.stderr), (3, b""))


if __name__ == "__main__":
    unittest.main()
