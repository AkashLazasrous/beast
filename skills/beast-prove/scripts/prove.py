#!/usr/bin/env python3
"""Run a check, keep the proof, and say later whether it still holds. Standard library only, no network of its own.

run -- COMMAND     run a check, judge its output and keep the result
both -- COMMAND    show that a test fails without the change and passes with it
status             list the kept results and which of them no longer hold
"""
import sys
sys.dont_write_bytecode = True
import argparse, datetime, hashlib, json, locale, os, re, shlex, shutil, signal, subprocess, tempfile, time
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # With PYTHONSAFEPATH=1 Python does not look here by itself
from shared import SKIP_DIRS, changed_files, clean, clip, decode, find_base, git, kind_of, mask, root, setup, slash, start

HOME = Path(os.path.expanduser("~")) / ".beast" / "proof"
KEEP = 60            # results kept for each project
BIG = 3000           # more changed files than this are compared by size and time only
SIGNALS = [getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name)]
N = r"(\d[\d,]*)"

# ---------- reading the output of test programs ----------

WORDS = {"passed": "passed", "pass": "passed", "passing": "passed", "succeeded": "passed", "ok": "passed", "failed": "failed", "fail": "failed",
         "failing": "failed", "failure": "failed", "failures": "failed", "error": "failed", "errors": "failed", "cancelled": "failed",
         "skipped": "skipped", "skip": "skipped", "skips": "skipped", "pending": "skipped", "ignored": "skipped", "todo": "skipped",
         "deselected": "skipped", "xfailed": "passed", "xpassed": "passed", "flaky": "flaky", "total": "total"}
SUMMARY = [  # Lines that list numbers with words, such as "2 failed, 10 passed"
    re.compile(r"^=*\s*((?:\d+ (?:subtests )?(?:failed|passed|skipped|errors?|xfailed|xpassed|deselected|warnings?|rerun)(?:, )?)+) in [\d.:]+ ?s.*$"),  # pytest
    re.compile(r"^\s*Tests:?\s{1,12}(?!\d+, Assertions)(\d.*?)(?:\(\d+\))?\s*$"),  # Jest, Vitest
    re.compile(r"^(?:ok|FAILED) \| (\d+ passed.*?)\(.*\)$"),  # Deno
]
PAIR = re.compile(N + r"\s+([a-z]+)", re.I)
SINGLE = [  # One number for each line
    (re.compile(r"^\s*" + N + r" (passing|failing|pending)\b"), None),  # Mocha
    (re.compile(r"^(?:\S )?#?\s*(tests|pass|fail|skipped|todo|cancelled) " + N + r"$"), "swap"),  # Node, TAP
    (re.compile(r"^\s*" + N + r" (pass|fail|skip|passed|failed|flaky|skipped)(?: \([\d.]+m?s?\))?$"), None),  # Bun, Playwright
]
FIELDS = [  # Fixed shapes: names of the groups in order
    (re.compile(r"test result: \w+\. " + N + r" passed; " + N + r" failed; " + N + r" ignored"), ("passed", "failed", "skipped")),  # Cargo
    (re.compile(r"Failed:\s*" + N + r", Passed:\s*" + N + r", Skipped:\s*" + N), ("failed", "passed", "skipped")),  # dotnet test
    (re.compile(r"Tests Passed: " + N + r", Failed: " + N + r", Skipped: " + N), ("passed", "failed", "skipped")),  # Pester
    (re.compile(r"^" + N + r" examples?, " + N + r" failures?(?:, " + N + r" pending)?"), ("total", "failed", "skipped")),  # RSpec
    (re.compile(r"^" + N + r" runs?, [\d,]+ assertions?, " + N + r" failures?, " + N + r" errors?, " + N + r" skips?"), ("total", "failed", "failed", "skipped")),
    (re.compile(r"^OK \(" + N + r" tests?, [\d,]+ assertions?\)"), ("passed",)),  # PHPUnit
    (re.compile(r"Executed " + N + r" tests?, with (?:" + N + r" tests? skipped and )?" + N + r" failures?"), ("total", "skipped", "failed")),  # Swift
    (re.compile(r"^" + N + r" tests completed, " + N + r" failed"), ("total", "failed")),  # Gradle
    (re.compile(r"^\[ FAIL " + N + r" \| WARN \d+ \| SKIP " + N + r" \| PASS " + N + r" \]"), ("failed", "skipped", "passed")),  # testthat
]
MAVEN = re.compile(r"Tests run: " + N + r", Failures: " + N + r", Errors: " + N + r", Skipped: " + N + r"(?!.*Time elapsed)")
PHP_BAD = re.compile(r"^Tests: " + N + r", Assertions: [\d,]+(.*)$")
NOTHING = re.compile(r"no tests ran|no tests? (?:files? )?(?:were |was )?found|NO TESTS RAN|No test is available|No test matches|^\s*0 \w+ (?:checked|tested|compared|verified|validated|scanned|processed)\b|no tests to run|testing: warning: no tests|"
                     r"No tests? executed|Tests are skipped|tests? collected|collected 0 items|\[no test files\]|Task :\S*test\S* NO-SOURCE|did not match any tests?|No tests to execute|"
                     r"Nothing to be done for ['`]\S*(?:test|check)|['`]\S{0,80}(?:test|check)\S{0,80}' is up to date|No tasks were (?:executed|run)|"
                     r"No packages found with the lifecycle script|no test specified|^1\.\.0\s*$", re.I | re.M)
WRITES_ANEW = re.compile(r"(?:\b(?:jest|vitest|playwright)\b|\b(?:npm|pnpm|yarn|bun)(?: run)? test\b[^|;&\n]* --)[^|;&\n]*\s-[a-tv-z]*u[a-z]*(?![\w-])|\s--(?:update(?:-?snapshots?)?|updateSnapshot|snapshot-update|bless|force-regen|regen-all)(?![\w-])|\bgo test\b[^|;&\n]*\s-update(?![\w-])|"
                         r"\b(?:(?:UPDATE|REGEN(?:ERATE)?)_\w+|INSTA_UPDATE)=(?!0\b|no\b|false\b)\S|\binsta (?:accept\b|test\b[^|;&\n]*--accept(?![\w-]))")  # The run writes what it then compares with

NO_TEST = re.compile(r"no tests? (?:files? )?(?:were |was )?(?:ran|found|executed|specified)|no tests to run", re.I)  # The reason for an exit code that is not 0
REUSED = re.compile(r"Task :\S*test\S* (?:UP-TO-DATE|FROM-CACHE)|read the output from (?:the )?(?:\S+ )?cache|cache hit, replaying|>>> FULL TURBO|existing outputs match the cache|"
                    r"^ok\s+\S+\s+\(cached\)", re.I | re.M)
RAN_NOW = re.compile(r"^ok  \t(?!.*(?:\(cached\)|\[no tests to run\]))|^> Task :\S*test\S*\s*$", re.I | re.M)
ERROR_LINE = re.compile(r"^\s*(?:E\s{2,}|error\b|fatal\b|FAIL(?:ED)?\b|panic:|Traceback|not ok\b|\S*(?:Error|Exception)\b.*:|.*\berror (?:TS|CS|MSB|NU|BCP|AADSTS)\d+|npm ERR!|\u2717|\u00d7|\u2716|\u25cf )|"
                        r"\b(?:assert\w*|expected|received|actual)\b", re.I)
NO_ERROR = re.compile(r"\b(?:0|no) (?:errors?|failures?|failed|failing)\b|\bfail(?:ed|ures?)?[:=]?\s*0\b|\berrors?[:=]\s*0\b", re.I)
NEW_CODE = re.compile(r"ModuleNotFoundError|ImportError|cannot import name|Cannot find module|has no attribute|is not a function|is not defined|error CS(?:0103|0117|0234|0246|1061)|"
                      r"error TS(?:2304|2305|2307|2339)|undefined: |unresolved import|cannot find (?:function|value|type|symbol)|NoMethodError|SyntaxError")


# What people let their own test scripts say at the end
OWN = re.compile(r"\b" + N + r"(?:(?: ?/ ?| of | out of )" + N + r")? (?:(?:tests?|checks?|cases?|assertions?) )?(pass|fail|skip)(?:ed|ing)?\b|\b(pass|fail|skip)(?:ed|ures?|ped)?\s*[:=]\s*" + N + r"(?=\s*(?:$|[,;|)\]]|\w+\s*[:=]))", re.I)
GOOD = re.compile(r"^\W*(?:ok|pass(?:ed)?|success(?:ful|fully)?)\b|^\W{0,20}[\u2713\u2714\u2705]|\b(?:all|every|each|\d+)\b.{0,60}\b(?:ok|pass(?:ed|es)?|good|fine|green|succeeded|successful(?:ly)?)\b", re.I | re.M)
BAD = re.compile(r"^\W*(?:not ok|fail(?:ed|ure)?|error|fatal|traceback)\b|^\W{0,20}[\u2717\u2718\u00d7\u2716\u274c]", re.I)
NODE_FILE = re.compile(r"^(?:# Subtest: .*\nok \d+ - |\s*\u2714 )(.+\.[cm]?[jt]sx?)(?: \([\d.]+ms\))?\s*$", re.M)  # Node counts a file as one test if none in it ran
NODE_TEST = re.compile(r"(?:^|[\\/])test[\\/]|(?:^|[\\/])(?:test|test-[^\\/]*|[^\\/]*[._-]test)\.\w+$")  # The files that it looks for
PACKAGE = re.compile(r"^(?:\[[^\]\n]{1,80}\]:?|\S{1,100}(?: \S{1,60})?:|\S{1,60} {1,20}\|) ", re.M)  # What pnpm, turbo, lerna and others write before each line
NOT_STARTED = re.compile(r"can't open file '|: (?:command )?not found\b|is not recognized as|[Mm]issing script|No rule to make target|requireStack: \[\]|No module named (?:pytest|nose|tox|unittest)\b|"
                         r"No such file or directory: '?(?:python|node|npm)|[Cc]ould not find or load main class|^prove: ", re.M)
INSTALLS = re.compile(r"\b(?:npm|pnpm|yarn|bun|pip3?|pipenv|poetry|pdm|uv|composer|bundle|gem|go)\s+(?:-\S+\s+){0,5}(?:pip\s+)?(?:ci|i|install|clean-install|add|update|upgrade|sync|require|mod|get)(?![\w-])|\byarn\s*(?:$|[;&|])")
PIP = re.compile(r"^(?!.*(?:venv|docker|podman)).*\bpip[\d.]*\s+(?:-\S+\s+)*install\b", re.S)
HIDES = re.compile(r"\|\|\s*(?:true|:|echo|printf|exit 0)(?![\w-])|[;\n]\s*(?:true|:|exit 0)\s*$|\bset \+e\b")
TEST_FILE = re.compile(r"(?:\b(?:python[\d.]*|py|node|ruby|php|deno run|bun|bash|sh|perl|Rscript)\s+(?:-{1,2}[\w-]+\s+)*|(?:^|[\s;&|(])\.[\\/])[\"']?(?:[^\s\"';|&]*[\\/])?(?:test[\w.-]*|[\w.-]*[._-](?:test|spec|tests))\.\w+", re.I)
BUILD_ONLY = re.compile(r"\b(?:py_compile|compileall|tsc|eslint|ruff|flake8|pylint|mypy|pyright|prettier|shellcheck|node (?:-c|--check)|(?:ba)?sh -n|go (?:build|vet)|cargo (?:build|check|clippy|fmt)|"
                        r"dotnet build|mvnw? (?:\S+ )*compile|gradlew? (?:\S+ )*(?:assemble|compile\w*)|(?:terraform|tofu) (?:validate|fmt)|bicep build|helm lint|(?:npm|pnpm|yarn|bun)(?: run)? (?:lint|build|typecheck|type-check|format)\S*)(?![\w-])", re.I)
RUNS_TESTS = re.compile(r"(?<![\w-])(?:tests?|spec|pytest|jest|vitest|mocha|tox|nox|ctest|phpunit|rspec)(?![\w-])", re.I)
# Shows what would change, and changes nothing
PREVIEW = re.compile(r"\b(?:terraform|tofu)(?:\s+-\S+){0,5}\s+plan\b|\baz\s[^|;&\n]{0,300}?\s(?:--)?what-if\b|\s-WhatIf\b|\bpulumi\s+preview\b", re.I)
TAKEN = re.compile(r"\b[1-9]\d* (?:to )?(?:destroy|delete|replace)d?\b|\b(?:must|will) be (?:replaced|destroyed|deleted)\b", re.I)
# `npm test`, but not `test -f FILE`
TEST_PROGRAM = re.compile(r"\w\s+tests?(?![\w/.-]|\s+-\w\s)|(?<![\w/.-])(?:pytest|jest|vitest|mocha|tox|nox|ctest|phpunit|rspec)(?![\w/.-])", re.I)


DATABASE = re.compile(r"\b(?:psql|mysql|mariadb|sqlcmd|sqlite3|sqlplus|cockroach sql|clickhouse-client)\b", re.I)
REFUSED = re.compile(r"^(?:psql:\S*:?\s+)?(?:ERROR|FATAL):\s.*|^ERROR \d{4} \(.*|^Msg \d+, Level 1[1-9].*|^ORA-\d{5}.*|^(?:Parse|Runtime) error (?:near|at).*", re.M)
SAID_EXIT = re.compile(r"^\W*(?:exit(?:ed)?(?: with)?(?: code| status)?|rc|status|return code|code)\W{0,3}(\d{1,3})\W*$", re.I)


def number(text):
    return int(text.replace(",", ""))


def count(text):
    """Numbers of passed, failed and skipped tests that the output reports, or None if it reports none."""
    got, seen = {"passed": 0, "failed": 0, "skipped": 0, "flaky": 0, "total": 0}, False
    lines = text.splitlines()
    for i, line in enumerate(lines):
        line = line.strip("\r")
        for pattern, names in FIELDS:
            m = pattern.search(line)
            if m:
                seen = True
                for name, value in zip(names, m.groups()):
                    got[name] += number(value) if value else 0
                break
        else:
            m = next((m for p in SUMMARY for m in [p.match(line)] if m), None)
            if m:
                pairs = [(WORDS.get(w.lower()), number(n)) for n, w in PAIR.findall(m.group(1))]
                if any(k for k, _ in pairs):
                    seen = True
                    for k, n in pairs:
                        if k:
                            got[k] += n
                continue
            m = re.match(r"^Ran " + N + r" tests? in ", line)  # unittest
            if m:
                seen = True
                got["total"] += number(m.group(1))
                rest = " ".join(lines[i + 1:i + 4])
                for name, key in (("failures", "failed"), ("errors", "failed"), ("unexpected successes", "failed"), ("skipped", "skipped")):
                    n = re.search(r"(?<!expected )" + name + r"=(\d+)", rest)
                    got[key] += int(n.group(1)) if n else 0
                continue
            m = PHP_BAD.match(line)
            if m:
                seen = True
                got["total"] += number(m.group(1))
                for name, key in (("Errors", "failed"), ("Failures", "failed"), ("Skipped", "skipped"), ("Incomplete", "skipped")):
                    n = re.search(name + r": (\d+)", m.group(2))
                    got[key] += int(n.group(1)) if n else 0
                continue
            for pattern, order in SINGLE:
                m = pattern.match(line)
                if m:
                    n, word = (m.group(2), m.group(1)) if order else m.groups()
                    if word == "tests":
                        got["total"] += number(n)
                    elif WORDS.get(word):
                        got[WORDS[word]] += number(n)
                    seen = True
                    break
    last = list(MAVEN.finditer(text))
    if last:  # Every module prints its own sum, and some print the same one twice in a row
        seen, before = True, None
        for m in last:
            if m.groups() != before:
                total, failures, errors, skipped = map(number, m.groups())
                got["total"], got["failed"], got["skipped"] = got["total"] + total, got["failed"] + failures + errors, got["skipped"] + skipped
            before = m.groups()
    rows = re.findall(r"^( *)--- (PASS|FAIL|SKIP): ", text, re.M)
    if not seen and any(word != "FAIL" for _, word in rows):  # go test -v. A test with parts of its own is not counted beside them
        for (indent, word), (deeper, _) in zip(rows, rows[1:] + [("", "")]):
            got[WORDS[word.lower()]] += len(deeper) <= len(indent)
        seen = True
    packages = len(re.findall(r"^ok  \t", text, re.M))
    if not seen and (packages or re.search(r"^(?:FAIL\t|--- FAIL)", text, re.M)):  # go test counts packages, not tests
        real = len(re.findall(r"^ok  \t(?!.*\[no tests to run\])", text, re.M))
        got.update(passed=real, failed=len(re.findall(r"^FAIL\t", text, re.M)))
        seen = True
    if not seen and "Test run summary:" in text:  # The newer .NET test platform
        for name, value in re.findall(r"^\s+(total|failed|succeeded|skipped): (\d+)", text.split("Test run summary:")[-1], re.M):
            got[WORDS[name]] += int(value)
            seen = True
    if not seen and re.search(r"^1\.\.\d+", text, re.M):  # TAP, as printed by bats and others
        for bad, rest in re.findall(r"^(not )?ok \d+(.*)$", text, re.M):
            got["skipped" if re.search(r"# (?:skip|todo)", rest, re.I) else "failed" if bad else "passed"] += 1
            seen = True
    if not seen:
        return None
    known = got["passed"] + got["failed"] + got["skipped"] + got["flaky"]
    if got["total"] > known:
        got["passed"] += got["total"] - known
    got.pop("total")
    return got


def own_count(text):
    """The same for a test script that somebody wrote without a test program, from the last word on each number: "5 passed, 0 failed", "4/5 passed" or "Passed: 5"."""
    got = {"passed": 0, "failed": 0, "skipped": 0, "flaky": 0}
    for n, of, word, other, m in OWN.findall("\n".join(text.rstrip().splitlines()[-12:])):
        kind = WORDS[(word or other).lower()]
        got[kind] = number(n or m)
        if of:
            got["failed"] = max(number(of) - number(n), 0) if kind == "passed" else got["failed"]
    return got if got["passed"] or got["failed"] else None


def form_only(counts, expect, command):
    """True for a check that only reads or builds the code, such as a compiler or a linter."""
    return counts is None and not expect and bool(BUILD_ONLY.search(" ".join(command)[:4000]))


def judge(code, text, expect, timed_out, rewritten, command=(), compared=False):
    """Verdict and the reasons for it. With `compared` the same command failed before, so its exit code alone says something."""
    text, line = clean(text), shell_line(command) if command else None
    words = (line or " ".join(command))[:4000]
    notes, counts, missing = [], count(text), [e for e in expect if e not in text]
    own = bool(TEST_FILE.search(words))
    if counts is None and (own or RUNS_TESTS.search(words)):
        plain = PACKAGE.sub("", text)
        counts = count(plain)
        text, counts = (plain, counts) if counts else (text, own_count(text))
    alone = [name for name in NODE_FILE.findall(text) if NODE_TEST.search(name[-300:])] if counts else []
    if alone:
        counts["passed"] = max(counts["passed"] - len(alone), 0)
        counts = counts if any(counts.values()) else None
    if timed_out:
        return "FAILED", ["it was stopped because it took too long. If it waits for input or watches files, run it once only, for example with --ci"], counts
    if missing:
        notes.append("the output does not contain: " + "; ".join(clip(mask(m), 80) for m in missing))
    if code and line and re.search(r"\|\s*(?:head|grep|sed|awk|less|more)\b", line) and (
            code in (141, -13, 120) or "BrokenPipeError" in text or "EPIPE" in text or os.name == "nt" and "OSError: [Errno 22] Invalid argument" in text):
        return "UNCLEAR", ["the program was cut off by the pipe. Leave the pipe out: the output is shortened here anyway, and --expect TEXT looks for a text"], counts
    ran = counts["passed"] + counts["flaky"] if counts else 0
    if code and not ran and not (counts and counts["failed"]) and (NO_TEST.search(text) or code == 5 and counts):
        return "UNCLEAR", ["no test was run" + (f", {counts['skipped']} were skipped" if counts and counts["skipped"] else "") + f" (exit code {code})"], counts
    if code:
        return "FAILED", [f"exit code {code}" + (", and the rest of the line was not run" if line and re.search(r"[;\n]\s*\S", line) else "")] + notes, counts
    said = next((m.group(1) for x in reversed(text.splitlines()[-3:]) for m in [SAID_EXIT.match(x)] if m), "0") if line and "$?" in line else "0"
    if int(said):
        return "FAILED", [f"the line printed exit code {said}, although it ended with 0"] + notes, counts
    if counts and counts["failed"]:
        return "FAILED", [f"the output reports {counts['failed']} failed, although the exit code is 0"] + notes, counts
    if missing:
        return "FAILED", notes, counts
    if line and HIDES.search(line):
        return "UNCLEAR", ["the line hides a failure (|| true and the like), so exit code 0 says nothing. Run the check alone"], counts
    if counts is not None and not ran or counts is None and NOTHING.search(text):
        return "UNCLEAR", ["no test was run" + (f", {counts['skipped']} were skipped" if counts and counts["skipped"] else "")], counts
    if REUSED.search(text) and not RAN_NOW.search(text):
        return "UNCLEAR", ["the result came from a cache, so nothing was run now. Run it again without the cache"], counts
    if counts is None and not expect and DATABASE.search(words) and REFUSED.search(text):  # psql goes on after an error and ends with 0
        return "FAILED", ["the database reported an error, although the exit code is 0: " + clip(mask(REFUSED.search(text).group().strip()), 120)], counts
    if counts is None and not expect and re.search(r"\b(?:curl|wget|https?|iwr|irm|invoke-\w+)\b", words, re.I) and re.search(r"\A\s*\{[^\n]{0,400}\"(?:status|statusCode|code)\"\s*:\s*\"?5\d\d\b", text):
        return "FAILED", ["the server answered with an error, although the exit code is 0: " + clip(mask(text.strip()), 120)], counts
    answers = re.findall(r"^HTTP/[\d.]+ \d{3}.*$", text, re.M) if counts is None and not expect else []
    if answers and re.match(r"HTTP/[\d.]+ 5", answers[-1]):  # An earlier one may have been a try that was repeated
        return "FAILED", ["the server answered with an error, although the exit code is 0: " + clip(answers[-1], 80)], counts
    if WRITES_ANEW.search(words) and not expect:
        return "UNCLEAR", ["the run wrote its expected results anew, so it compares them with themselves. Look at the difference, then run it without that option"], counts
    if rewritten:
        return "UNCLEAR", ["the command itself changed files: " + ", ".join(rewritten[:5]) + ". Check that it did not write the expected results it then compares with"], counts
    if counts and counts["skipped"]:
        notes.append(f"{counts['skipped']} skipped, so those are not proven")
    if counts and counts["flaky"]:
        notes.append(f"{counts['flaky']} passed only after a retry")
    if counts and alone:
        notes.append("no test in " + ", ".join(clip(name, 80) for name in alone[:3]) + (f" and {len(alone) - 3} more files" if len(alone) > 3 else ""))
    if REUSED.search(text):
        notes.append("a part of it came from a cache, because nothing in that part has changed")
    bad = next((x for x in text.splitlines() if BAD.match(x) and not NO_ERROR.search(x)), None) if counts is None else None
    if counts is None and not expect and not compared and (alone or own and (bad or not GOOD.search(text)) or not text.strip() and TEST_PROGRAM.search(words)):
        return "UNCLEAR", ["nothing shows that a test ran" + (", because Node counts a file without one as passed" if alone else "")
                           + (", and the output says: " + clip(mask(bad), 120) if bad else "") + ". Use the test program, or for checks without one name with --expect a text that only a good run prints"], counts
    if counts is None and not text.strip():
        notes.append("no output: only the exit code speaks for it")
    elif counts is None:
        bad = next((x for x in text.splitlines() if re.match(r"\s*(error|fatal|traceback|failed)\b", x, re.I) and not NO_ERROR.search(x)), None)
        if bad:
            notes.append("exit code 0, but the output says: " + clip(mask(clean(bad)), 120))
    if counts is None and PREVIEW.search(words):
        lost = next((x.strip() for x in text.splitlines() if TAKEN.search(x)), "")
        if lost and not expect:
            return "UNCLEAR", ["this change takes something away: " + clip(mask(lost), 120) + ". Read every such line, and ask before it is applied"], counts
        notes.append("this shows what would change, not that it was done")
    if form_only(counts, expect, command):
        notes.append("this shows that the code can be read or built, not that it does the right thing")
    elif counts is None and text.strip() and not expect and (own or RUNS_TESTS.search(words)):
        notes.append("the output names no number of tests, so look whether any ran")
    return "PASSED", notes, counts


def highlights(text, limit):
    """The lines that matter. All of them if they are few, otherwise the failures with some context, and the end."""
    lines = [x[:400] for x in mask(clean(text), True).splitlines()]  # Hidden first and cut afterwards: only its first line shows that a text is a key
    while lines and not lines[-1].strip():
        lines.pop()
    if len(lines) <= limit:
        return lines
    end = min(8, limit // 3)
    keep = set(range(len(lines) - end, len(lines)))
    for i, line in enumerate(lines):
        if len(keep) >= limit:
            break
        if ERROR_LINE.search(line) and not NO_ERROR.search(line):
            for j in range(max(i - 2, 0), min(i + 4, len(lines))):
                if len(keep) < limit:
                    keep.add(j)
    out, last = [], -1
    for i in sorted(keep):
        if i > last + 1:
            out.append(f"  ... {i - last - 1} lines left out ...")
        out.append(lines[i])
        last = i
    return out


# ---------- running ----------

def shell_line(command):
    """The text of a shell line: a single argument with spaces or shell signs, or what stands behind `bash -c`. None for a plain program call."""
    if len(command) > 2 and re.search(r"(?:^|[\\/])(?:ba)?sh(?:\.exe)?$", command[0]) and re.fullmatch(r"-\w*c", command[1]):
        return command[2]
    return command[0] if len(command) == 1 and re.search(r"[\s|&;<>()$`*?~]", command[0]) else None


def bash():
    found = shutil.which("bash")
    return found if found and "system32" not in found.lower() and "windowsapps" not in found.lower() else None


def run(command, cwd, timeout, env=None):
    """Returns (exit code, output, seconds, timed out)."""
    line, shell = shell_line(command), bash()
    if line is None:
        args = [shutil.which(command[0], path=(env or os.environ).get("PATH")) or command[0], *command[1:]]
    elif shell or os.name != "nt":
        # The first command that fails ends the line and gives the exit code, so that "tests; echo done" cannot look fine
        args = [shell or "sh", "-e", *(["-o", "pipefail"] if shell else []), *(command[1:] or ["-c", line])]
    else:
        args = line if len(command) == 1 else command
    begin, late = time.time(), False
    with tempfile.TemporaryFile() as out:
        try:
            child = subprocess.Popen(args, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                     shell=isinstance(args, str), start_new_session=os.name != "nt")
        except OSError as e:
            return 127, f"could not start {command[0]}: {e.strerror or e}", 0.0, False
        try:
            code = child.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            late, code = True, 124
        finally:
            end(child)
        size = out.seek(0, os.SEEK_END)
        out.seek(0)
        data = out.read(2_000_000)
        if size > 8_000_000:
            out.seek(size - 6_000_000)
            data += b"\n... the middle of a very long output was left out ...\n"
        data += out.read()
    text = decode(data)[0]
    return code, (text if text is not None else data.decode("utf-8", "replace")).replace("\r\n", "\n"), time.time() - begin, late


def end(child):
    """Stop a command with everything it has started. What it left running would answer the next check."""
    try:
        if os.name != "nt":
            os.killpg(child.pid, signal.SIGKILL)
        elif child.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(child.pid)], capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        child.wait(timeout=10)
    except subprocess.TimeoutExpired:
        child.kill()


def halt(*_):
    for one in SIGNALS:
        signal.signal(one, lambda *_: None)  # Some tools send it twice, and the second must not disturb the cleaning up
    raise KeyboardInterrupt


# ---------- the state of the files ----------

# Files that programs write for themselves while they run
CACHES = re.compile(r"(?:^|/)(?:__pycache__|\.\w*cache)(?:/|$)")
ON_NOTES = re.compile(r"\b(?:docs?|documents?|documentation|doctest|readme|markdown\w*|md|rst|links?|spelling|mkdocs|sphinx[\w-]*|vale|hugo|jekyll|docusaurus|vitepress|images?|pictures?|icons?|svg|png|pdf)\b")


def mark(path, quick):
    try:
        info = os.stat(path)
        if os.path.isdir(path):  # A link, or a repository inside this one, such as a submodule
            inside = os.readlink(path) if os.path.islink(path) else json.dumps(state(Path(path), path), sort_keys=True)
            return hashlib.sha256(inside.encode("utf-8", "replace")).hexdigest()[:24]
        if quick or info.st_size > 20_000_000:
            return f"{info.st_size}:{info.st_mtime_ns}"
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()[:24] + "x" * (os.name != "nt" and bool(info.st_mode & 0o100))
    except OSError:
        return "gone"


def is_note(path):
    """A note or a picture. A .txt file is more often data, such as requirements.txt."""
    return kind_of(path) == "docs" and not path.lower().endswith(".txt")


def matters(path, row):
    """Can a change of this file turn the result? That of a note or a picture only if the command or the claim speaks of it, or of such files."""
    said = f"{row.get('claim')} {row.get('command')}".lower()
    return not is_note(path) or path.lower().rsplit("/", 1)[-1] in said or bool(ON_NOTES.search(re.sub(r"[^\s*]+\.\w+", " ", said)))


def dirty(top):
    out, parts = [], (git("status", "--porcelain=v1", "-z", "--untracked-files=all", cwd=top) or "").split("\0")
    i = 0
    while i < len(parts):
        if len(parts[i]) > 3 and not (parts[i][:2] == "??" and CACHES.search(parts[i][3:])):
            out.append(parts[i][3:])
            if parts[i][0] in "RC":
                i += 1
                if i < len(parts) and parts[i]:
                    out.append(parts[i])
        i += 1
    return sorted(set(out))


def state(top, folder):
    """What the files look like now, small enough to keep."""
    if top:
        names = dirty(top)
        return {"head": (git("rev-parse", "--verify", "--quiet", "HEAD", cwd=top) or "").strip(),
                "files": {slash(n): mark(top / n, len(names) > BIG) for n in names[:20_000]}}
    files = {}
    for base, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for n in names:
            files[slash(os.path.relpath(os.path.join(base, n), folder))] = mark(os.path.join(base, n), True)
            if len(files) > 20_000:
                return {"head": "", "files": files}
    return {"head": "", "files": files}


def differences(old, now, top):
    """Files whose content is no longer what it was in the state `old`."""
    out = set()
    for name in set(old["files"]) | set(now["files"]):
        before, after = old["files"].get(name), now["files"].get(name)
        if before is not None and after is not None:
            if before != after:
                out.add(name)
        elif not top:
            out.add(name)
        elif before is not None:  # Changed then, clean now: committed as it was, or put back
            if mark(top / name, ":" in before) != before:
                out.add(name)
        else:
            out.add(name)  # Clean then, changed now
    if top and old["head"] != now["head"]:
        listed = git("diff", "--name-only", "-z", old["head"] or "4b825dc642cb6eb9a060e54bf8d69288fbee4904", now["head"] or "HEAD", cwd=top)
        if listed is None:
            return sorted(out | {"(the earlier commit is gone)"})
        out |= {n for n in listed.split("\0") if n and n not in old["files"]}
    return sorted(out)


# ---------- keeping results ----------

def place(folder):
    text = slash(Path(folder).resolve())
    return HOME / (re.sub(r"[^A-Za-z0-9._-]+", "-", Path(text).name)[:40] + "-" + hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:10])


def records(where):
    out = []
    try:
        for line in (where / "log.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and isinstance(row.get("state"), dict) and isinstance(row["state"].get("files"), dict) and row.get("verdict"):
                out.append(row)
    except (OSError, ValueError):
        pass
    return out


def keep(where, row, text):
    """Save the result. A fault here is reported and never hides the result itself."""
    text, lock = mask(clean(text))[-4_000_000:], where / "lock"
    try:
        where.mkdir(parents=True, exist_ok=True)
        for _ in range(500):  # Checks that end at the same time wait for each other, but not for a lock that a crash has left behind
            try:
                lock.touch(exist_ok=False)
                break
            except FileExistsError:
                time.sleep(0.02)
        try:
            rows = records(where)
            row["id"] = "P" + str(max([int(r["id"][1:]) for r in rows if re.fullmatch(r"P\d+", str(r.get("id")))] or [0]) + 1)
            (where / (row["id"] + ".txt")).write_text(text, encoding="utf-8", errors="replace")
            for old in rows[:-KEEP + 1]:
                try:
                    (where / (str(old.get("id")) + ".txt")).unlink()
                except OSError:
                    pass
            fresh = where / "log.tmp"
            fresh.write_text("".join(json.dumps(r) + "\n" for r in rows[-KEEP + 1:] + [row]), encoding="utf-8")
            os.replace(fresh, where / "log.jsonl")
        finally:
            lock.unlink(missing_ok=True)
        return row["id"], where / (row["id"] + ".txt")
    except OSError as e:
        print(f"(The result could not be saved: {e.strerror or e})")
        return None, None


def told(counts):
    return ", ".join(f"{counts[k]} {k}" for k in ("passed", "failed", "skipped", "flaky") if counts[k]) if counts else ""


def report(verdict, notes, counts, seconds, text, lines, file, label="", indent=""):
    say = lambda line: print(indent + line)
    say(f"{label}{verdict}" + (f": {told(counts)}" if told(counts) else "") + f" ({seconds:.1f} s)")
    for n in notes:
        say("- " + n)
    limit = min(lines, 6) if verdict.startswith("PASSED") else lines
    shown, cut = highlights(text, limit), len(clean(text).rstrip().splitlines()) > limit
    if shown:
        say("Output (the lines that matter):" if cut else "Output:")
        for line in shown:
            say("  " + line)
    if file and cut:
        say(f"All of it: {file}")


def join(command):
    return command[0] if len(command) == 1 else " ".join(shlex.quote(c) for c in command)


# ---------- commands ----------

def cmd_run(a, command):
    here = Path.cwd()
    top = root(here)
    before = state(top, here)
    env = {**os.environ, "CI": "true"} if a.ci else None
    code, text, seconds, late = run(command, here, a.timeout, env)
    after = state(top, here)
    changed = [f for f in differences(before, after, top) if re.search(r"\.snap$|__snapshots__|golden|expected|baseline|approved", f, re.I)]
    verdict, notes, counts = judge(code, text, a.expect, late, changed, command)
    row = {"time": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "claim": clip(mask(a.claim), 160) if a.claim else "",
           "command": clip(mask(join(command)), 400), "folder": slash(os.path.relpath(here, top)) if top else ".", "code": code, "verdict": verdict,
           "counts": counts, "notes": notes, "seconds": round(seconds, 1), "state": after, "form": form_only(counts, a.expect, command)}
    name, file = keep(place(top or here), row, text)
    report(verdict + (", build only" if verdict == "PASSED" and row["form"] else ""), notes, counts, seconds, text, a.lines, file, f"{name} " if name else "")
    return {"PASSED": 0, "FAILED": 1}.get(verdict, 3)


def unpack(repo, commit, target, index):
    """Write a version of a repository into a folder, with the submodules that are here. The repository itself stays as it is."""
    if git("read-tree", commit, cwd=repo, extra=index) is None or \
            git("checkout-index", "-a", "-f", "-q", "--prefix=" + slash(target) + "/", cwd=repo, extra=index, timeout=600) is None:
        return False
    for row in (git("ls-files", "-s", "-z", cwd=repo, extra=index) or "").split("\0"):
        name = row.split("\t", 1)[-1]
        if row.startswith("160000 ") and (repo / name / ".git").exists() and not unpack(repo / name, row.split()[1], target / name, index):
            bring(repo, target, [name])  # Its older version was never fetched. The present one is nearer to the truth than none
    return True


def bring(top, copy, names):
    """Put files, links and folders into the copy as they are in the project now. What is gone there goes here too."""
    for name in sorted(names, key=lambda n: os.path.lexists(top / n)):  # First what is gone: where a folder was, a file can be now
        source, target = top / name, copy / name
        for place in [*(copy / p for p in reversed(Path(name).parents)), target]:
            if place.is_symlink() or place.is_file():
                place.unlink()  # Never write through an old link, because it can lead out of the copy
        if target.is_dir():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir() and not source.is_symlink():
            shutil.copytree(source, target, symlinks=True, ignore=shutil.ignore_patterns(".git"), copy_function=shutil.copy)
        elif os.path.lexists(source):
            shutil.copy(source, target, follow_symlinks=False)  # Not with its old time, or a compiler would think that it knows the file


def link(source, target, folder):
    """A link to a file or folder. False if this computer does not allow it."""
    try:
        os.symlink(source, target, target_is_directory=folder)
        return True
    except (OSError, NotImplementedError):
        pass
    try:
        import _winapi  # Links between folders that need no special rights on Windows
        _winapi.CreateJunction(str(source), str(target))
        return True
    except (ImportError, AttributeError, OSError):
        return False


def lend(source, target, top, copy, made, deep=True):
    """Gives the copy a folder of its own whose entries lead to the real ones. One link to the whole folder would be
    dangerous: `npm ci` first empties the folder, and through such a link it would empty the real one."""
    try:
        target.mkdir()
        entries = sorted(source.iterdir())
    except OSError:
        return
    for entry in entries[:20_000]:
        if entry.name.startswith((".cache", ".vite", ".tmp", ".package-lock")):  # Programs write here
            continue
        place, real, folder = target / entry.name, Path(os.path.realpath(entry)), entry.is_dir()
        own = real != entry and top in (real, *real.parents)  # Leads to a package of this project, and the copy has its own version of that
        if deep and folder and not own and (entry.name.startswith("@") or entry.name == ".bin" or source.name == "vendor"):
            lend(entry, place, top, copy, made, False)
        elif deep and folder and not own and entry.name[0] == "." and entry.name not in (".pnpm", ".store", ".bun", ".deno"):
            shutil.copytree(entry, place, symlinks=True)  # Here they write too, as `prisma generate` does, but the packages need what is in there
        elif (own or folder or entry.is_file() and entry.stat().st_size > 10_000_000) and link(copy / real.relative_to(top) if own else entry, place, folder):
            made.append(place)
        elif entry.is_file():  # A file of its own, because PHP looks for the project from the real place of its files
            try:
                shutil.copy2(entry, place)
            except OSError:
                pass


def borrow(top, copy, made, installs):
    """Installed packages are not in git, so the copy gets those of the project. Returns its Python environments, for which `equip` cares."""
    homes = {}
    for folder, dirs, _ in os.walk(top):
        depth = len(Path(folder).relative_to(top).parts)
        for d in dirs:
            source = Path(folder) / d
            target = copy / source.relative_to(top)
            if target.exists() or os.path.realpath(target.parent) != str(target.parent):
                continue
            if (source / "pyvenv.cfg").is_file():
                homes[source] = target
            elif d in ("node_modules", ".venv", "venv", "vendor") and not source.is_symlink() and not installs:
                lend(source, target, top, copy, made)
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and Path(folder) / d not in homes and depth < 5]
    return homes


def mover(places):
    """A function that puts new folders in the place of old ones in a text, whichever way its slashes lean. The longest path that fits counts."""
    places = sorted(places, key=lambda p: -len(slash(p[0])))
    pattern = re.compile("|".join("(" + re.escape(slash(old)).replace("/", r"[\\/]{1,2}") + r")(?![\w.-])" for old, _ in places))
    return lambda text: pattern.sub(lambda m: slash(places[m.lastindex - 1][1]), text)


def outfit(source, target, moved):
    """A Python environment for the copy. It reads the packages of the real one, and what is installed into it stays in it.
    Links to the real folders would be dangerous: `pip install` and `uv sync`, which often hide in a Makefile, write through them."""
    def bring_text(file, place):
        data = file.read_bytes()
        shutil.copy(file, place)
        for code in ("utf-8", locale.getpreferredencoding(False)) if b"\0" not in data else ():  # Before 3.13 Python on Windows reads a .pth file in the code page of the computer
            text = data.decode(code, "surrogateescape")
            if moved(text) != text:
                place.write_bytes(moved(text).encode(code, "surrogateescape"))
                return True
    target.mkdir(parents=True)
    for entry in source.iterdir():
        place = target / entry.name
        if entry.is_symlink() and entry.name != "bin":
            os.symlink(os.readlink(entry), place)  # lib64
        elif entry.name in ("bin", "Scripts"):  # Each program there names the Python that it starts, and that must be the one of the copy
            place.mkdir()
            for tool in entry.iterdir():
                if tool.is_symlink():
                    os.symlink(os.readlink(tool), place / tool.name)
                elif tool.is_file():
                    bring_text(tool, place / tool.name)
        elif entry.is_file():
            shutil.copy(entry, place)
        elif entry.name.lower() != "lib":
            shutil.copytree(entry, place, symlinks=True)
    for site in [*source.glob("lib/python*/site-packages"), *source.glob("Lib/site-packages")]:
        place = target / site.relative_to(source)
        place.mkdir(parents=True, exist_ok=True)
        for file in [*site.glob("*.pth"), *site.glob("__editable__*.py")]:  # From `pip install -e` or uv: the folder of a package that is read where it is
            if not bring_text(file, place / file.name):
                (place / file.name).unlink()  # Read in its own place, see below
        (place / "zz-packages-of-the-project.pth").write_text(f"{site}\nimport site; site.addsitedir({ascii(str(site))})\n", encoding="utf-8")  # In ASCII, because Python 3.9 on Windows reads this file in the code page of the computer


def equip(command, here, top, copy, homes):
    """Give the copy Python environments of its own. `homes` holds those of the project, {the real one: its place in the copy}.
    Returns the variables for a command in the copy, and the function that turns paths of the project into those of the copy."""
    active = os.environ.get("VIRTUAL_ENV", "")
    if not active and not homes and re.search(r"\bpoetry\b", " ".join(command)[:4000]):  # It keeps them below the home folder, and would make a new one there for the copy
        active = (run(["poetry", "env", "info", "--path"], here, 60)[1].strip().splitlines() or [""])[-1]
    if active and Path(active) not in homes and os.path.isfile(os.path.join(active, "pyvenv.cfg")):
        homes[Path(active)] = copy.parent / "env"
    moved = mover([(top, copy), *homes.items()])
    for source, target in homes.items():
        if not target.exists():
            outfit(source, target, moved)
    env = {**os.environ, "VIRTUAL_ENV": active, "POETRY_VIRTUALENVS_IN_PROJECT": "true"}
    for name in ("PATH", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "PYTHONPATH", "NODE_PATH"):  # Where the copy has no such folder, the real one is better than none
        env[name] = os.pathsep.join(new if os.path.exists(new) else old for old in env.get(name, "").split(os.pathsep) for new in [moved(old)])
        if not env[name]:
            del env[name]
    return env, moved


def python_path(copy, where):
    """Folders of the copy that Python must read before the installed packages, among which can be the project itself."""
    places = dict.fromkeys([where, where / "src", copy, copy / "src"])
    known = {p.stem for p in Path(os.__file__).parent.glob("*")} - {"test"}  # With a src/types.py in front of its own modules, Python does not even start
    return [str(p) for p in places if p.is_dir() and not known & {f.stem for f in p.glob("*") if f.suffix == ".py" or (f / "__init__.py").is_file()}]


def take_back(links):
    """Links are removed first, so that clearing the copy can never reach the real folders."""
    for path in links:
        try:
            os.unlink(path)
        except OSError:
            try:
                os.rmdir(path)  # This is how a junction goes, and it leaves the folder behind it alone
            except OSError:
                pass


def lacking(top, copy, text):
    """What the project has and the copy does not, first what the output names."""
    names = [row[3:].rstrip("/") for row in (git("status", "--porcelain", "-z", "--ignored", cwd=top) or "").split("\0") if row[:2] in ("!!", "??")]
    names = [n for n in names if not (copy / n).exists() and not CACHES.search(n)]
    return ["a git repository"] * ("not a git repository" in text) + sorted(names, key=lambda n: Path(n).stem not in text)


def trial(command, cwd, a, expect, env=None):
    """Run and judge a command. Returns (verdict, notes, counts, seconds, output, exit code)."""
    code, text, seconds, late = run(command, cwd, a.timeout, env)
    return (*judge(code, text, expect, late, [], command, True), seconds, text, code)


def cmd_both(a, command):
    here = Path.cwd().resolve()
    top = root(here)
    if not top:
        sys.exit("This needs a git repository, because the version without the change comes from git.")
    top = top.resolve()
    base, why = a.base, "as you asked"
    if not base:
        if dirty(top):
            base, why = "HEAD", "the last commit, because the change is not committed yet"
        else:
            branch, _ = find_base(top)
            base = (git("merge-base", branch, "HEAD", cwd=top) or "").strip() if branch else "HEAD~1"
            why = f"where this work left {branch}" if branch else "the commit before the last one"
    commit = (git("rev-parse", "--verify", "--quiet", str(base) + "^{commit}", cwd=top) or "").strip()
    if not commit:
        sys.exit(f"The version without the change was not found: {base}")
    files = [f for f in changed_files(top, commit) or [] if not (f["untracked"] and CACHES.search(f["path"]))]
    named = [slash(os.path.relpath((here / t).resolve(), top)) for t in a.tests]
    bad = [n for n in named if n.split("/")[0] in (".", "..", ".git") or not (top / n).exists()]
    if bad:
        sys.exit("--tests takes files and folders of this repository, not " + ", ".join(bad))
    inside = lambda path, names: any(path == n or path.startswith(n + "/") for n in names)
    tests = [f["path"] for f in files if f["status"] != "D" and (inside(f["path"], named) if named else kind_of(f["path"]) == "test")]
    tests += [n for n in named if not any(inside(t, [n]) for t in tests)]  # Also what git ignores
    others = [f["path"] for f in files if f["path"] not in tests and kind_of(f["path"]) != "test" and not is_note(f["path"])]
    if not tests:
        sys.exit("No changed test file was found. Name the test files with --tests PATH.")
    if not others:
        sys.exit("Only tests changed since " + commit[:8] + ", so there is no change to take away. Use --base COMMIT for an earlier version.")
    links, installs, again, fits, lacks = [], INSTALLS.search(" ".join(command)[:4000]), None, True, []
    temp = tempfile.TemporaryDirectory(prefix="beast-before-")
    copy = Path(temp.name).resolve() / "copy"
    try:
        copy.mkdir()
        if not unpack(top, commit, copy, {"GIT_INDEX_FILE": str(copy.parent / "index")}):
            sys.exit("The version without the change could not be written to a temporary folder.")
        bring(top, copy, tests)
        where = copy / here.relative_to(top)
        if not where.is_dir():
            sys.exit("This folder did not exist before the change. Start from the top folder of the repository.")
        homes = borrow(top, copy, links, installs)
        env, moved = equip(command, here, top, copy, homes)
        if not homes and PIP.search(" ".join(command)[:4000]):
            sys.exit("This would put the old version into the Python that other projects use too, because this one has no environment of its own. Leave the installation out.")
        # uv and pnpm install before they run something, and through the links that would change the project's own packages
        env.update({"PWD": str(where), "PYTHONDONTWRITEBYTECODE": "1", "UV_NO_SYNC": "1", "pnpm_config_verify_deps_before_run": "false"})
        env["PYTHONPATH"] = os.pathsep.join(python_path(copy, where) + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
        there = [moved(c) for c in command]  # A path to the project in the command would lead both halves to the same files
        first = trial(there, where, a, [], env)
        if first[0] == "FAILED":  # Because of the change, or because the copy lacks something? With the change in it, the check must pass there too
            large = [f["path"] for f in files if f["untracked"] and f["path"] not in tests and (top / f["path"]).lstat().st_size > 50_000_000]
            bring(top, copy, [n for f in files for n in (f["old"], f["path"]) if n and n not in large])
            homes.update(borrow(top, copy, links, installs))
            equip([], here, top, copy, homes)
            again = trial(there, where, a, a.expect, env)
            fits = again[0] == "PASSED" or again[0] == "UNCLEAR" and "cache" in again[1][0]  # What did not change can come from a cache now
            lacks = large + lacking(top, copy, again[4])
    except OSError as e:
        sys.exit(f"The temporary copy could not be made: {e}")
    finally:
        take_back(links)
        try:
            temp.cleanup()
        except OSError as e:
            print(f"(The temporary copy could not be removed: {slash(temp.name)}, {e.strerror or e})")
    second = trial(command, here, a, a.expect)
    if second[0] != "PASSED" and not (again and again[0] == "PASSED" and second[0] == "UNCLEAR" and "cache" in second[1][0]):  # The same files have just shown it in the copy
        verdict, notes, fits = second[0], ["the check does not pass with the change" if second[0] == "FAILED" else "with the change " + second[1][0]], True
    elif first[0] != "FAILED":
        verdict = "UNCLEAR"
        notes = [("the check gives no failure without the change either" if first[0] == "PASSED" else "without the change " + first[1][0]) + ", so it does not show that the change matters"
                 + (". It may load an installed copy of the project instead of the folder it runs in" if first[0] == "PASSED" else "")]
    elif not fits:
        verdict, notes = "UNCLEAR", ["in the temporary copy the check does not pass with the change either, so the copy is the reason and nothing is shown"]
        if lacks:
            notes.append(f"it lacks {', '.join(lacks[:5])}{f' and {len(lacks) - 5} more' if len(lacks) > 5 else ''}. "
                         "Let the command make what the check needs, or add --tests NAME for it and for each test file")
    elif first[2] is None and (first[5] in (126, 127) or NOT_STARTED.search(first[4][-20_000:])):
        verdict, notes = "UNCLEAR", ["without the change the command could not even start, so this says nothing about the change. Use a command that works in both versions"]
    else:
        verdict, notes = "PASSED", ["the test fails without the change and passes with it"]
        if NEW_CODE.search(first[4]):
            notes.append("without the change it fails because something is missing. That fits new code. For a bug fix it should fail on the wrong result")
    row = {"time": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "claim": clip(mask(a.claim), 160) if a.claim else "the test catches the fault",
           "command": "both: " + clip(mask(join(command)), 390), "folder": slash(os.path.relpath(here, top)), "code": second[5], "verdict": verdict,
           "counts": second[2], "notes": notes, "seconds": round(sum(t[3] for t in (first, again, second) if t), 1), "state": state(top, here)}
    parts = ("WITHOUT THE CHANGE", first), ("WITH THE CHANGE, IN THE SAME COPY", again), ("WITH THE CHANGE", second)
    name, _ = keep(place(top), row, "\n".join(f"{title}\n{part[4]}" for title, part in parts if part))
    print(f"Without the change ({commit[:8]}, {why}), with the changed tests ({', '.join(tests[:4])}{' and more' if len(tests) > 4 else ''}):")
    report(*first[:5], a.lines if fits else 0, None, indent="  ")
    if installs:
        print("  - the command installs packages, so the copy got no node_modules and no vendor folder")
    if not fits:
        print("With the change, in the same temporary copy:")
        report(*again[:5], a.lines, None, indent="  ")
    print("With the change:")
    report(*second[:5], a.lines, None, indent="  ")
    print(f"{name + ' ' if name else ''}{verdict}: {'. '.join(notes)}")
    return {"PASSED": 0, "FAILED": 1}.get(verdict, 3)


def cmd_status(a, _):
    here = Path.cwd()
    top = root(here)
    rows, latest = records(place(top or here)), {}
    for r in rows:
        key = (r.get("claim"), r.get("command"), r.get("folder"))
        latest.pop(key, None)
        latest[key] = r
    if not latest:
        print("Nothing has been proven here yet.")
        return 3
    now, shown, holds = state(top, here), list(latest.values())[-a.last:], 0
    for r in shown:
        changed = differences(r["state"], now, top)
        weighty = [c for c in changed if matters(c, r)]
        if r["verdict"] == "PASSED" and weighty:
            word = "OUT OF DATE: changed since then: " + ", ".join(weighty[:6]) + (f" and {len(weighty) - 6} more" if len(weighty) > 6 else "")
        elif r["verdict"] == "PASSED":
            word = "HOLDS" + (", build only" if r.get("form") else "") + (" (only notes or pictures changed since)" if changed else "")
        else:
            word = r["verdict"] + ": " + "; ".join(map(str, r.get("notes") or []))
        holds += word.startswith("HOLDS")
        print(clean(f"{r.get('id')} {word}\n   {(r.get('claim') + ': ') if r.get('claim') else ''}{r.get('command')}  [{told(r.get('counts')) or 'exit ' + str(r.get('code'))}, {str(r.get('time'))[:16].replace('T', ' ')}]"))
    if holds:
        print(f"Not looked at: {'files that git ignores, such as .env' if top else 'folders such as bin, build and node_modules'}.")
    return 0 if holds == len(shown) else 1


def main():
    setup()
    argv = sys.argv[1:]
    command = argv[argv.index("--") + 1:] if "--" in argv else []
    argv = argv[:argv.index("--")] if "--" in argv else argv
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="what", required=True)
    for name in ("run", "both"):
        s = sub.add_parser(name)
        s.add_argument("--claim", default="", help="what this shows, in a few words")
        s.add_argument("--expect", action="append", default=[], help="text that the output must contain")
        s.add_argument("--timeout", type=float, default=900, help="seconds")
        s.add_argument("--lines", type=int, default=30, help="how many lines of output to show")
        if name == "run":
            s.add_argument("--ci", action="store_true", help="set CI=true, for programs that would keep watching files")
        else:
            s.add_argument("--base", help="the version without the change")
            s.add_argument("--tests", action="append", default=[], help="a test file or folder that belongs to the change, or something else that the tests need")
    s = sub.add_parser("status")
    s.add_argument("--last", type=int, default=12)
    a = p.parse_args(argv)
    if a.what != "status" and not command:
        p.error("put the command after --, for example: run --claim \"tests pass\" -- npm test")
    for one in SIGNALS:
        if signal.getsignal(one) != signal.SIG_IGN:  # nohup and the like want it to go on
            signal.signal(one, halt)
    try:
        return {"run": cmd_run, "both": cmd_both, "status": cmd_status}[a.what](a, command)
    except KeyboardInterrupt:
        print("Stopped from outside, before there was a result.")
        return 3


if __name__ == "__main__":
    start(main)
