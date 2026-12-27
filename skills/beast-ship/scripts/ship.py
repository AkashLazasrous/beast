#!/usr/bin/env python3
"""Looks for what should stop a commit, push, pull request or release. Changes nothing. Standard library, no network.

check            the branch, the files, and everything that stands in the way
message FILE     check the text of a commit or pull request (- reads standard input)
"""
import sys
sys.dont_write_bytecode = True
import argparse, ast, collections, json, os, re, tempfile
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # With PYTHONSAFEPATH=1 Python does not look here by itself
from shared import EMPTY_TREE, changed_files, clean, clip, decode, find_base, git, kind_of, mask, piped, read_text, root, secrets, setup, start

PRIVATE = re.compile(r"(^|/)(\.env(\.(?!example|sample|template|dist|vault$|encrypted$|defaults?$)[\w.-]+)?|id_(rsa|dsa|ecdsa|ed25519)|local\.settings\.json|credentials(\.json)?|secrets?\.(json|ya?ml|env|toml)|"
                     r"\.npmrc|\.pypirc|\.netrc|terraform\.tfstate(\.backup)?)$|\.(pfx|p12|ppk|key|(?<!/debug\.)keystore|jks|publishsettings|kdbx|tfstate|ovpn)$", re.I)
OFTEN_FINE = (".npmrc", ".key")
MEDIA = re.compile(r"\.(?:png|jpe?g|gif|webp|ico|bmp|pdf|woff2?|ttf|otf|eot|mp[34]|mov|wav|webm)$", re.I)
LITTER = re.compile(r"(?:^|/)((?:\.terraform|node_modules|__pycache__|\.venv)/|(?:Thumbs\.db|\.DS_Store)$)|(\.pyc)$", re.I)
LEFT_BEHIND = [
    ("debug stop", r"^\s*(?:debugger;?|breakpoint\(\)|(?:import (?:i?pdb|pudb);?\s*)?i?pdb\.set_trace\(\)|binding\.pry|byebug|dd\(.*\);|var_dump\(.*\);|System\.Diagnostics\.Debugger\.(?:Break|Launch)\(\);)\s*$"),
    ("debug print", r"(?i)^\s*(?:console\.(?:log|debug|dir|trace)\(|print\(\s*[\"']?(?:debug|here|test|xxx|---|===|###|\*\*\*)|fmt\.Print(?:ln|f)\(\s*\"(?:debug|here|xxx)|Console\.WriteLine\(\s*\"(?:debug|here|test|xxx))"),
    ("only this test runs", r"\b(?:describe|it|test|context|suite)\.only\(|^\s*(?:fdescribe|fit|fcontext)[ (]\s*[\"'`]"),  # JavaScript and Ruby
    ("switched off test", r"^\s*(?:(?:xdescribe|xit|xtest)\(|(?:describe|it|test)\.skip\(|@(?:Ignore|Disabled)\b|@(?:unittest|pytest\.mark)\.skip\b|\[Ignore|\[Fact\(Skip|t\.Skip\()"),
    ("open task", r"\b(?:TODO|FIXME|XXX|HACK)\b"),
    ("note about how it was written", r"(?i)generated (?:with|by) \[?(?:claude|chatgpt|copilot|gemini|cursor|codex|ai\b)|co-authored-by:.*\b(?:claude|copilot|chatgpt|openai|anthropic|gemini|cursor|codex)\b|noreply@anthropic\.com|"
                                       r"\bas an ai (?:language )?model\b|\U0001F916"),
    ("address on this machine", r"\b(?:/Users/|/home/|C:\\Users\\)[\w.-]+[/\\]"),
    ("switched off check", r"^\s*(?:-\s*)?(?:continue-on-error|allow_failure):\s*true\b|\beslint-disable\b|@ts-(?:ignore|nocheck)\b|#\s*(?:type:\s*ignore|noqa)\b|//\s*nolint\b|\brubocop:disable\b|"
                           r"@SuppressWarnings\b|#!?\[allow\(|#pragma warning disable\b|\bgit commit\b.*--no-verify\b"),
]
LEFT_BEHIND = [(name, re.compile(p)) for name, p in LEFT_BEHIND]
UNFINISHED = re.compile(r"(?i)(?:wip|tmp|temp|asdf)\b|test\b(?!(?:\([^)]*\))?!?:)\W*\w*\W*$|(?:fixup|squash|amend)!|\.+$")  # but not 'test: cover an empty basket'
TRACE = re.compile(LEFT_BEHIND[5][1].pattern + r"|\b(?:claude|anthropic|chatgpt|openai|copilot|ai[- ](?:assisted|generated)|llm)\b", re.I)
MANIFESTS = [("package.json", ("package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb")), ("pyproject.toml", ("poetry.lock", "uv.lock", "pdm.lock")),
             ("Cargo.toml", ("Cargo.lock",)), ("composer.json", ("composer.lock",)), ("Gemfile", ("Gemfile.lock",)), ("go.mod", ("go.sum",))]
PATCH = ("-p", "-M", "-U3", "--no-color", "--no-ext-diff", "--no-textconv", "--submodule=short", "--src-prefix=a/", "--dst-prefix=b/")
SMALL = ("-c", "core.bigFileThreshold=20m")  # For git a larger file is then a binary one
MOST = 20_000_000  # Characters that one search reads, so that it ends after some seconds
POINTER = "version https://git-lfs.github.com/spec/"  # What git keeps of a file whose content LFS uploads
UNREAD = "not searched for secrets, because git has no text of it or it is too large:"
SEEN = {}  # The secrets in every line that was searched, because a history adds many lines more than once


def sections(text):
    """(commit, path, rows) for every file in the output of git diff or diff-tree. Rows are (line number, text), and the number is None if the line is not new.
    They are None if git does not show what is in the file, because it is binary, in UTF-16, left out in .gitattributes, or kept by LFS."""
    commit, path, rows, line, parents = "", "", [], 0, 0
    bare = lambda name: ast.literal_eval(name) if name[:1] == '"' else name.rstrip("\t")  # git puts unusual names in quotes
    for row in text.split("\n") + ["diff "]:
        hunk = row[:2] == "@@" and re.match(r"@(@+) .*?\+(\d+)(?:,\d+)? @@", row)
        if hunk:
            parents, line = len(hunk[1]), int(hunk[2])
        elif parents and row[:1] in ("+", "-", " ", "\\", ""):
            signs = row[:parents]  # A merge has one for each parent
            if "-" not in signs and signs[:1] != "\\":
                rows.append((line if signs == "+" * parents else None, row[parents:].rstrip("\r")))
                line += 1
        else:
            parents, new_commit = 0, re.fullmatch(r"[0-9a-f]{40,64}", row)
            if new_commit or row.startswith("diff "):
                if path:
                    yield commit, path, None if rows and rows[0][1].startswith(POINTER) else rows
                name = re.match(r'diff --(?:git ("?)a/(.*)\1 \1b/\2\1|cc (.*))$', row)
                commit, path, rows = row if new_commit else commit, bare(name[3] or name[1] + name[2] + name[1]) if name else "", []
            elif row.startswith("deleted file"):
                path = ""
            elif row.startswith("+++ "):
                path = bare(row[4:])[2:] if row != "+++ /dev/null" else ""
            elif row.startswith("Binary files "):
                rows = None


def compared(new, old=""):
    """The same rows for a file that git does not compare: an untracked one, one in UTF-16, or one that .gitattributes leaves out."""
    before = set(old.split("\n")) if old else ()
    return [(None if row in before else n, row.rstrip("\r")) for n, row in enumerate((new or "").split("\n"), 1)]


def apart(top, new, old):
    """The same rows from two versions of a file that git keeps. None if the new one is no text, too large, or only points to its content."""
    data = git("show", new, cwd=top, raw=True)
    text = decode(data)[0] if data is not None and len(data) < MOST else None
    return None if text is None or text.startswith(POINTER) else compared(text, decode(git("show", old, cwd=top, raw=True) or b"")[0])


def cost(rows):
    return sum(len(text) for n, text in rows if n and text not in SEEN)


def leaks(rows):
    """(line number, kind, sure, value) for every secret in the new lines of one file."""
    SEEN.update({text: [(kind, sure, text[start:end]) for start, end, kind, sure in secrets(text)] for n, text in rows if n and text not in SEEN})
    found, whole = [(n, *hit) for n, text in rows if n for hit in SEEN[text]], "\n".join(text for _, text in rows)
    if "PRIVATE KEY-----" not in whole:
        return found
    # Only the first line of a private key shows what it is, and all keys share it. A guide has just dots below it, and a new key can stand between the old marks
    filled = {n: text for n, text in rows if n and re.search(r"[A-Za-z0-9+/]{30}", text)}
    body = lambda n: next((filled[k] for k in range(n + 5, n - 1, -1) if k in filled), "")
    found = [(n, kind, sure and bool(body(n)), body(n)) if kind == "private key" else (n, kind, sure, value) for n, kind, sure, value in found]
    inner = [n for (n, text), line in zip(rows, mask(whole, True).split("\n")) if n in filled and line != text and "[hidden: " not in line]
    return found + [(n, "private key", True, filled[n]) for n in inner[:1] if not any(kind == "private key" for _, kind, *_ in found)]


def one(*args, top):
    return (git(*args, cwd=top) or "").strip()


def places(found):
    return ", ".join(found[:6]) + f" and {len(found) - 6} more" * (len(found) > 6)


def where(top, stop, look, wanted):
    """The branch, the remote that a push goes to, the commits that it does not have, and who will be named as author."""
    config = {}
    for row in (git("config", "--list", "-z", cwd=top) or "").split("\0"):
        config.setdefault(row.partition("\n")[0], []).append(row.partition("\n")[2])
    setting = lambda key: config.get(key, [""])[-1]
    branch, head = one("symbolic-ref", "--quiet", "--short", "HEAD", top=top), one("rev-parse", "--verify", "--quiet", "HEAD", top=top)
    upstream = one("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}", top=top)
    names = [key[7:-4] for key in config if re.fullmatch(r"remote\..+\.url", key)]
    if wanted and wanted not in names:
        sys.exit(f"This remote was not found: {wanted}. There is: {', '.join(names) or 'none'}")
    asked = [wanted or "", *(setting(key) for key in (f"branch.{branch}.pushremote", "remote.pushdefault", f"branch.{branch}.remote"))]
    remote = next((r for r in asked if r not in ("", ".")), names[0] if len(names) == 1 else "origin")
    others = [name for name in names if name != remote]
    others = f" (for a push to {' or '.join(others[:3])}: check --remote NAME)" * bool(others)
    address = one("remote", "get-url", "--push", remote, top=top) if remote in names else remote if re.search("[:/]", remote) else ""
    address, lacks = mask(re.sub(r"(://)[^/@]*@", r"\1", address)), "--remotes" + f"={remote}" * (remote in names)
    ids = one("rev-list", "HEAD", "--not", lacks, top=top).split() if head else []
    blank = remote in names and not one("for-each-ref", "--count=1", f"refs/remotes/{remote}", top=top)  # As far as known the server has nothing
    last = [x.split("\x01") for x in one("log", "-200", "--format=%h %s%x01%an%x01%ae", top=top).split("\n")] if head else []
    print(f"BRANCH: {branch or 'none (detached at ' + head[:8] + ')'}" + (f", last commit {mask(last[0][0])[:90]}" if head else ", no commit yet"))
    print(f"REMOTE: {remote} {address}{others}" if address else f"REMOTE: none{others}"
          + f", so only the last 300 of {len(ids)} commits are searched for secrets" * (len(ids) > 300))
    if not branch:
        stop.append("no branch is checked out, so a new commit would belong to no branch")
    if upstream and head:
        counts = one("rev-list", "--left-right", "--count", "@{upstream}...HEAD", top=top).split()
        if len(counts) == 2:
            print(f"UPSTREAM: {upstream}, {counts[1]} to push, {counts[0]} to pull (as of the last fetch)")
            if int(counts[0]) and int(counts[1]):
                look.append(f"this branch and {upstream} have both moved on. A push needs a merge or a rebase first, never a forced push without asking")
            elif int(counts[0]):
                look.append(f"{upstream} has {counts[0]} commits that are missing here")
    if address and ids and not upstream.startswith(remote + "/"):
        print(f"TO PUSH: {len(ids)} commit{'s' * (len(ids) > 1)} that {remote} does not have ({f'nothing was fetched from it yet: git fetch {remote}' if blank else 'as of the last fetch'})")
    name, mail = setting("user.name") or os.environ.get("GIT_AUTHOR_NAME", ""), setting("user.email") or os.environ.get("GIT_AUTHOR_EMAIL", "")
    print(f"AUTHOR: {name or '(no name set)'} <{mail or 'no e-mail set'}>")
    if not mail:
        stop.append("git has no e-mail address set for this repository, so it will refuse to commit or make one up")
    elif head:
        used = collections.Counter(tuple(x[1:]) for x in last if len(x) == 3)
        same = [(m, c) for (n, m), c in used.most_common() if n.lower() == name.lower()]
        if same and mail.lower() not in [m.lower() for m, _ in same]:
            look.append(f"your earlier commits here used <{same[0][0]}>, this one will carry <{mail}>")
        elif not same and used and mail.lower() not in {m.lower() for _, m in used} and len(used) < 4:
            look.append(f"<{mail}> has never committed here. Check that it is the right account for this repository")
    folder, common = (Path(top) / x for x in one("rev-parse", "--git-dir", "--git-common-dir", top=top).split("\n"))
    for file, what in (("MERGE_HEAD", "merge"), ("rebase-merge", "rebase"), ("rebase-apply", "rebase"), ("CHERRY_PICK_HEAD", "cherry-pick"), ("REVERT_HEAD", "revert"), ("BISECT_LOG", "bisect")):
        if (folder / file).exists():
            stop.append(f"a {what} is still in progress")
    own = config.get("core.hookspath", [""])[:-1]  # The last one comes from git() itself, which runs no hook
    hooks = Path(top) / os.path.expanduser(own[-1]) if own else common / "hooks"
    try:
        active = sorted(h.name for h in hooks.iterdir() if h.name in ("pre-commit", "commit-msg", "prepare-commit-msg", "pre-push") and os.access(h, os.X_OK)
                        and (hooks.name != "_" or (hooks.parent / h.name).is_file()))  # Husky fills its folder _ with all hooks, and calls those that stand above it
    except OSError:
        active = []
    if active:
        print(f"HOOKS that will run: {', '.join(active)}")
    return branch, head, remote if address else "", lacks, ids, blank


def template(path, text):
    """True for a secret.yaml that has only the name of one: with blanks to fill in, as in a Helm chart, or encrypted."""
    return bool(re.search(r"(^|/)secrets?\.\w+$", path, re.I) and re.search(r"\{\{|\$\{|\bENC\[|\b(?:Sealed|External)Secret\b", text or ""))


def files_part(top, head, start, files, stop, look):
    """Returns the staged files, and those of them that were changed again since."""
    staged = {f["path"]: f for f in changed_files(top, "HEAD" if head else start, cached=True) or [] if f["status"] != "U"}
    open_ = list(dict.fromkeys(filter(None, (git("diff", "--name-only", "-z", cwd=top) or "").split("\0"))))  # git names a file with a conflict twice
    new = [f["path"] for f in files if f["untracked"]]
    for title, group in (("STAGED", list(staged)), ("CHANGED, NOT STAGED", open_), ("NEW, NOT TRACKED", new)):
        if group:
            print(clean(f"{title} ({len(group)}): {', '.join(group[:12])}" + (f" and {len(group) - 12} more" if len(group) > 12 else "")))
    again = [path for path in staged if path in open_]
    if again:
        look.append("staged and changed again since, so a commit would take the older version: " + ", ".join(again[:6]))
    litter = collections.defaultdict(list)
    for path, f in {**staged, **{f["path"]: f for f in files}}.items():
        here, thing = Path(top) / path, LITTER.search(path)
        if f["status"] == "D":
            continue
        if thing:
            litter[thing[1] or "*" + thing[2]].append(f)
        if PRIVATE.search(path) and not template(path, read_text(here) if here.exists() else git("show", ":" + path, cwd=top)):
            # What the project already keeps in the repository is its own decision
            (look if f["status"] == "M" or path.endswith(OFTEN_FINE) else stop).append(f"{path} is a kind of file that does not belong in a repository")
        try:
            size = here.stat().st_size
        except OSError:
            continue
        if size > 50_000_000:
            stop.append(f"{path} has {size // 1_000_000} MB. GitHub refuses files over 100 MB and warns from 50 MB")
        elif size > 5_000_000:
            look.append(f"{path} has {size // 1_000_000} MB")
    for thing, group in litter.items():
        (look if any(f["status"] == "M" for f in group) else stop).append(f"{thing} does not belong in a repository: {places([f['path'] for f in group])}")
    paths = {f["path"] for f in files}
    for manifest, locks in MANIFESTS:
        for p in [p for p in paths if p.split("/")[-1] == manifest]:
            here = p[:-len(manifest)]
            present = [here + x for x in locks if (Path(top) / (here + x)).is_file()]
            if present and not paths & set(present) and re.search(r"depend|require", git("diff", start, "--", p, cwd=top) or "", re.I):
                look.append(f"{p} changed its dependencies, but {present[0]} did not change")
    return staged, again


def lines_part(top, head, start, files, again, stop, look):
    """Leftovers and secrets in the new lines. Returns the (value, path) of every secret."""
    found, known, unread, late, room, odd = collections.defaultdict(list), set(), [], [], MOST, set()
    was = {f["path"]: f["old"] or f["path"] for f in files}

    def parts():
        patch = git(*SMALL, "diff", *PATCH, start, "--", cwd=top, timeout=120)
        if patch is None:
            stop.append("git could not show the changed lines, so nothing in them was checked")
        for _, path, rows in sections(patch or ""):
            if rows is None:
                odd.add(path)
            else:
                yield path, rows, ""
        # Of a link only its own text goes out, and a forgotten node_modules is a STOP as a whole
        fresh = [f["path"] for f in files if f["untracked"] and not (Path(top) / f["path"]).is_symlink() and not LITTER.search(f["path"])]
        for path in [*sorted(odd), *fresh]:
            text, old = None if MEDIA.search(path) else read_text(Path(top) / path), ""
            if path in odd and text is not None:
                if decode(git("show", ":" + path, cwd=top, raw=True) or b"")[0] is None:
                    text = None  # A filter such as git-crypt has encrypted it, so what lies on the disk is not what goes out
                old = decode(git("show", f"{start}:{was.get(path, path)}", cwd=top, raw=True) or b"")[0]
            yield path, None if text is None or text.startswith(POINTER) else compared(text, old), ""
        if again:  # A commit would take these as they were staged
            before = "HEAD" if head else start
            for _, path, rows in sections(git(*SMALL, "diff", *PATCH, "--cached", before, "--", cwd=top, timeout=120) or ""):
                if path in again:
                    yield path, apart(top, ":" + path, f"{before}:{path}") if rows is None else rows, " (staged)"

    for path, rows, note in parts():
        if rows is None:
            unread += [path] * (not MEDIA.search(path) and path not in unread)
            continue
        size, kind, conflict = cost(rows), kind_of(path), False
        if size > room:
            late.append(path)
            continue
        room -= size
        for n, what, sure, value in leaks(rows):
            if (sure or kind != "generated") and not (note and (value, path) in known):
                found[("secret: " if sure else "perhaps a secret: ") + what].append(f"{path}:{n}{note}")
                known.add((value, path))
        for n, text in rows if kind != "generated" and not note and path not in odd else ():
            mark = re.match(r"(<{7}|\|{7}|={7}|>{7})(?: |$)", text)
            if mark and (conflict or mark[1][0] in "<>"):  # Seven equals signs alone underline a heading
                conflict = mark[1][0] != ">"
                if n:
                    found["a conflict marker"].append(f"{path}:{n}")
            for name, pattern in LEFT_BEHIND if n and len(text) < 20_000 else ():
                if (kind == "docs" and name != "note about how it was written" or kind == "test" and name in ("debug print", "address on this machine")
                        or name == "only this test runs" and path.endswith(".py")):
                    continue
                if pattern.search(text):
                    found[name].append(f"{path}:{n}")
    for name, rows in found.items():
        (stop if name in ("a conflict marker", "debug stop", "only this test runs") or name.startswith("secret: ") else look).append(f"{name}: {places(rows)}")
    if unread:
        look.append(f"{UNREAD} {places(unread)}")
    if late:
        look.append(f"not searched for secrets, because the whole change has more than {MOST // 1_000_000} million characters: {places(late)}")
    return known | {("unread", path) for path in unread}


def history_part(top, ids, lacks, known, stop, look):
    """Secrets in commits that no server has yet. One that a later commit took out is still pushed."""
    found, rest, room, step, tries = collections.defaultdict(dict), ids, MOST, 20, 300  # `tries`: so many files that git does not show are read, one by one
    for text in (git("log", f"--max-count={len(ids)}", "--format=%x01%h%n%B", "HEAD", "--not", lacks, cwd=top) or "").split("\x01")[1:]:
        commit, _, body = text.partition("\n")
        for _, _, what, sure in secrets(body):
            (stop if sure else look).append(f"{'' if sure else 'perhaps '}a secret in the text of commit {commit}: {what}")
    while rest and room > 0:
        patch = git(*SMALL, "diff-tree", "--stdin", "--root", "-r", "--cc", *PATCH, cwd=top, data="".join(commit + "\n" for commit in rest[:step]).encode(), timeout=120)
        if patch is None:
            break
        for commit, path, rows in sections(patch):
            add = lambda words, note="": found[words, note].setdefault(path, {}).setdefault(commit[:8])
            if rows is None and not MEDIA.search(path):
                rows, tries = apart(top, f"{commit}:{path}", f"{commit}~1:{path}") if tries > 0 else None, tries - 1
                if rows is None and ("unread", path) not in known:
                    known.add(("unread", path))
                    add(UNREAD)
            rows = rows or []
            room -= cost(rows)
            if room < 0:
                rest = rest[rest.index(commit):]
                break
            if ("file", path) not in known and PRIVATE.search(path) and not path.endswith(OFTEN_FINE) and not template(path, "\n".join(text for _, text in rows)):
                known.add(("file", path))
                if all(n for n, _ in rows):  # The commit brought the file
                    add("a kind of file that does not belong in a repository is in the history:")
            for _, what, sure, value in leaks(rows):
                if (value, path) in known or not sure and kind_of(path) == "generated":
                    continue
                known.add((value, path))
                gone = sure and value not in (read_text(Path(top) / path) or "")
                add(f"{'' if sure else 'perhaps a '}secret in the history: {what} in", ". It is gone from the file, but a push would still publish it" * gone)
        else:
            rest, step = rest[step:], step * 2 if len(patch) < 2_000_000 else 20  # One commit can hold a whole library
    commits = lambda those: f"commit{'s' * (len(those) > 1)} {', '.join(those[:3])}" + f" and {len(those) - 3} more" * (len(those) > 3)
    for (words, note), files in found.items():
        names = [f"{path} ({commits(list(those))})" for path, those in files.items()]
        (look if words.startswith("perhaps") or words == UNREAD else stop).append(f"{words} {places(names)}{note}")
    if rest:
        look.append(f"{len(rest)} of {len(ids)} commits that are not on the server were not searched for secrets, because they hold too much")


VERSION_FILES = [("package.json", r'^\s*"version"\s*:\s*"([^"]+)"'), (".claude-plugin/plugin.json", r'^\s*"version"\s*:\s*"([^"]+)"'), ("pyproject.toml", r'^version\s*=\s*"([^"]+)"'),
                 ("Cargo.toml", r'^version\s*=\s*"([^"]+)"'), ("setup.cfg", r"^version\s*=\s*(\d\S*)"), ("VERSION", r"^v?(\d+\.\d+\S*)"), ("Directory.Build.props", r"<Version>([^<]+)</Version>"),
                 ("CHANGELOG.md", r"^#{1,3}\s*\[?v?(\d+\.\d+(?:\.\d+)?[\w.-]*)\]?")]


def versions(top, look):
    got = {}
    for name, pattern in VERSION_FILES:
        m = re.search(pattern, read_text(Path(top) / name) or "", re.M)
        if m:
            got[name] = m.group(1)
    # Git on a Mac does not know \s
    for row in (git("grep", "--no-color", "-nIE", r"^[[:space:]]*(__version__|VERSION|version)[[:space:]]*=[[:space:]]*[\"'][0-9]+\.[0-9]|<(Assembly)?Version>[0-9]|Assembly(File)?Version\(\"[0-9]", "--", "*.py", "*.cs", "*.csproj", "*.props", "*.go", "*.rb", "*.js", "*.ts",
                    ":(exclude)*test*", cwd=top) or "").splitlines()[:12]:
        m = re.match(r"(.+?):\d+:.*?[\"'>](\d+\.\d+[\w.+-]*)", row)
        if m and m.group(1) not in got:
            got[m.group(1)] = m.group(2)
    if not got:
        print("VERSION: no version file found, so there is none to raise")
        return
    tag = one("describe", "--tags", "--abbrev=0", top=top)
    print("VERSION: " + ", ".join(f"{v} in {k}" for k, v in got.items()) + (f", last tag {tag}" if tag else ""))
    if len(set(got.values())) > 1:
        look.append("the version numbers do not agree")


LIMIT = re.compile(r"(?i)\b((?:cov(?:erage)?[-_.]?)?fail[-_]?under|min(?:imum)?[-_]?coverage|coverage[-_]?(?:threshold|minimum|min)|max[-_]?(?:warnings|complexity|branches|statements)|complexity(?=[\"']?\s*:\s*\[)|"
                   r"(?<!\w-)(?:branches|functions|lines|statements))(?:[\"']?(?:\s*[:=]\s*|\s+)(?:\[\s*[\"']?\w+[\"']?\s*,\s*(?:\{\s*[\"']?max[\"']?\s*:\s*)?)?[\"']?(\d+(?:\.\d+)?))?")
COUNTED = re.compile(r"(?i)jest|vitest|vite\.config|karma|\bnyc|\bc8|coverage|(?:^|/)(?:package\.json|pyproject\.toml|setup\.cfg|tox\.ini|sonar[^/]*)$|\.ya?ml$")
ALSO = re.compile(r"(?i)lint-?staged|eslint[^/]*$|(?:^|/)(?:\.?pytest\.ini|\.flake8|\.?ruff\.toml|\.?pylintrc|(?:gnu)?makefile|justfile|noxfile\.py|jenkinsfile|dockerfile|\.husky/.*)$|\.(?:mk|sh|ps1|bat|cmd)$")
EVERYDAY = re.compile(r"branches|functions|lines|statements")  # For certain a limit only beside one of these:
TOOLS = re.compile(r"(?i)jest|vite|karma|\bnyc|\bc8|package\.json|threshold|coverage")


def loosened(top, start, files, look):
    """Limits for tests and warnings that this change makes easier to meet, or takes out."""
    found, path, old, spot, gone, new = [], "", None, "", {}, collections.defaultdict(list)
    easier = lambda name, was, now: bool(now) and (float(now) > was if name.startswith(("max", "complexity")) else float(now) < was)
    patch = git(*SMALL, "diff", "-U0", *PATCH, start, "--", cwd=top, timeout=120) or ""
    for f in files:  # A limit may have moved to a file that git does not know yet
        if f["untracked"] and (COUNTED.search(f["path"]) or ALSO.search(f["path"])):
            patch += f"\ndiff \n+++ b/{f['path']}\n@@\n+" + (read_text(Path(top) / f["path"]) or "").replace("\n", "\n+")
    for line in patch.split("\n"):
        if line.startswith(("diff ", "@@")):
            old, spot = {} if line[0] == "@" else None, line
        elif old is None:
            name = re.match(r'(?:---|\+\+\+) "?[ab]/(.*?)"?\s*$', line)
            path = name[1] if name else path  # A deleted file keeps its old name
        elif line[:1] in ("-", "+") and (COUNTED.search(path) or ALSO.search(path)) and kind_of(path) != "docs" and len(line) < 2000 and not re.match(r".\s*(?:#|//|;|/?\*)", line):
            for name, value in LIMIT.findall(line):
                name = name.lower()
                key, sure = re.sub(r"^cov(?:erage)?(?=[-_.]?fail)|[-_.]", "", name), not EVERYDAY.fullmatch(name) or TOOLS.search(path.split("/")[-1] + line)
                if not sure and not COUNTED.search(path):
                    continue
                if line[0] == "+" and name in old:
                    gone.pop((path, spot, name, key), None)
                    found += [f"{name} from {old[name]:g} to {value} ({path})"] * easier(name, old[name], value)
                elif line[0] == "+":
                    new[key] += [(value, path)] * bool(sure)
                elif value:
                    old[name] = float(value)
                    if sure:
                        gone[path, spot, name, key] = old[name]
    for (path, _, name, key), was in gone.items():
        ways = {path, *map(str, Path(path).parents)}
        now = [(x, p) for x, p in new[key] if str(Path(p).parent) in ways or str(Path(path).parent) in map(str, Path(p).parents)]  # In the same folder, above or below. Next door it holds for another package
        if now and all(easier(name, was, x) for x, _ in now):
            found.append(f"{name} from {was:g} to {now[-1][0]} ({now[-1][1]})")
        elif not now and (Path(top) / path).parent.is_dir():  # Not if the whole part of the project went
            found.append(f"{name} {was:g} is gone ({path})")
    if found:
        look.append(f"loosened limit: {places(list(dict.fromkeys(found)))}")


def against_base(top, base, head, look):
    """Would it merge? Tried in memory, with any new object written to a temporary folder."""
    objects = Path(top) / one("rev-parse", "--git-path", "objects", top=top)
    with tempfile.TemporaryDirectory() as temp:
        extra = {"GIT_OBJECT_DIRECTORY": temp, "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(objects.resolve())}
        if git("merge-tree", "--write-tree", "--name-only", base, "HEAD", cwd=top, extra=extra) is None and git("merge-tree", "--write-tree", "HEAD", "HEAD", cwd=top, extra=extra) is not None:
            look.append(f"it does not merge cleanly into {base}")
        elif (one("rev-list", "--count", f"HEAD..{base}", top=top) or "0") != "0":
            look.append(f"{base} has {one('rev-list', '--count', f'HEAD..{base}', top=top)} newer commit(s) (as of the last fetch), and no test has seen both together. Merge them in a copy and run the tests there")


def commits_part(top, than, which, look):
    """The commits that would go out, and what is odd in their first lines."""
    rows = [x.split("\x01") for x in (git("log", "--format=%h%x01%s%x01%b%x02", *which, cwd=top) or "").split("\x02")]
    rows = [[c.strip() for c in r] for r in rows if len(r) == 3]
    if rows:
        print(f"COMMITS that {than} does not have ({len(rows)}): " + "; ".join(clean(f"{h} {clip(mask(s), 70)}") for h, s, _ in rows[:8]) + (" ..." if len(rows) > 8 else ""))
    named = [f"commit {h} is called \"{clip(mask(s), 50)}\"" for h, s, _ in rows if UNFINISHED.match(s)]
    tools = [h for h, s, b in rows if LEFT_BEHIND[5][1].search(s + "\n" + b)]
    look += ["; ".join(named[:3]) + f"; {len(named) - 3} more like that" * (len(named) > 3)] * bool(named)
    look += [f"commit{'s' * (len(tools) > 1)} {places(tools)} name{'s' * (len(tools) == 1)} a tool as author or source"] * bool(tools)
    return rows


def own_rules(top):
    """(guides, templates for a pull request) that the project keeps where its server looks for them."""
    guides, templates = [], []
    for folder in ("", ".github", ".gitlab", ".azuredevops", "docs", "PULL_REQUEST_TEMPLATE", ".github/PULL_REQUEST_TEMPLATE", "docs/PULL_REQUEST_TEMPLATE", ".gitlab/merge_request_templates",
                   ".azuredevops/pull_request_template"):
        try:
            names = sorted(p.name for p in (Path(top) / folder).iterdir() if p.is_file())
        except OSError:
            continue
        for name in names:
            path = f"{folder}/{name}" if folder else name
            if re.fullmatch(r"(?i)(contributing|commit[-_]?convention|releasing)(\.(md|rst|txt|adoc))?", name):
                guides.append(path)
            elif re.fullmatch(r"(?i)pull_request_template(\.(md|txt))?", name) or folder.lower().endswith(("_template", "_templates")) and name.lower().endswith((".md", ".txt")):
                templates.append(path)
    return guides, templates


HEADING = re.compile(r"^(?:#{1,6}[ \t]+(.+?)[ \t#]*|\*\*([^*\n]{2,80})\*\*:?)[ \t]*$", re.M)


def parts_of(text):
    """{heading in small letters: (heading, has something below it)}. A comment in a template is no text."""
    text = re.sub(r"<!--.*?(?:-->|\Z)", "", text.replace("\r\n", "\n"), flags=re.S)
    found = list(HEADING.finditer(text))
    out = {}
    for m, after in zip(found, found[1:] + [None]):
        name = (m.group(1) or m.group(2)).strip()
        out.setdefault(re.sub(r"\W+", " ", name).strip().lower(), (name, bool(text[m.end():after.start() if after else len(text)].strip())))
    return out


def own_checks(top):
    found, data = [], {}
    try:
        data = json.loads(read_text(Path(top) / "package.json") or "{}")
    except ValueError:
        pass
    scripts = data.get("scripts") if isinstance(data, dict) else None
    runner = "pnpm" if (Path(top) / "pnpm-lock.yaml").exists() else "yarn" if (Path(top) / "yarn.lock").exists() else "npm"
    for name in ("test", "lint", "typecheck", "type-check", "build", "check") if isinstance(scripts, dict) else ():
        if isinstance(scripts.get(name), str) and "no test specified" not in scripts[name]:
            found.append(f"{runner} {'run ' if name != 'test' else ''}{name}")
    make = read_text(Path(top) / "Makefile") or ""
    found += [f"make {t}" for t in ("test", "lint", "check", "build") if re.search(rf"^{t}\s*:", make, re.M)]
    names = {p.name for p in Path(top).iterdir()}
    project = read_text(Path(top) / "pyproject.toml") or ""
    if "pytest" in project or names & {"pytest.ini", "conftest.py"}:
        found.append("pytest")
    elif (Path(top) / "tests").is_dir() and any((Path(top) / "tests").glob("test_*.py")):
        found.append("python -m unittest discover -s tests")
    found += [c for c, f in (("cargo test", "Cargo.toml"), ("go test ./...", "go.mod"), ("mvn test", "pom.xml"), ("tox", "tox.ini"), ("pre-commit run --all-files", ".pre-commit-config.yaml")) if f in names]
    if any(n.endswith((".sln", ".slnx", ".csproj")) for n in names):
        found.append("dotnet test")
    if names & {"gradlew", "build.gradle", "build.gradle.kts"}:
        found.append("./gradlew test")
    for folder in ("scripts", "script", "tools", "bin", "ci", ".ci", "."):
        try:
            found += [f"{folder}/{p.name}".replace("./", "", 1) for p in sorted((Path(top) / folder).iterdir()) if p.is_file() and re.fullmatch(r"(?:run[-_]?)?(?:check|test|tests|verify|ci|lint)s?(?:[-_](?:all|check|checks|test|tests))?(?:\.(?:sh|py|ps1|js|cmd|bat))?", p.name)]
        except OSError:
            continue
    return list(dict.fromkeys(found))


def cmd_check(a):
    top = root()
    if not top:
        sys.exit("This is not a git repository.")
    stop, look = [], []
    branch, head, remote, lacks, ids, blank = where(top, stop, look, a.remote)
    base, why = (a.base, "") if a.base else find_base(top)
    if a.base and git("rev-parse", "--verify", "--quiet", a.base + "^{commit}", cwd=top) is None:
        sys.exit(f"This base was not found: {a.base}")
    # Without a base, a server that has nothing yet gets every file
    start = one("merge-base", base, "HEAD", top=top) if base and head else EMPTY_TREE if blank or not head else head
    files = changed_files(top, start or head)
    if files is None:
        sys.exit("git could not compare the versions.")
    staged, again = files_part(top, head, start, files, stop, look)
    known = lines_part(top, head, start, files, again, stop, look) | {("file", path) for path in [*staged, *(f["path"] for f in files)]}
    rows = head and base and commits_part(top, base, [f"{base}..HEAD"], look) or head and remote and commits_part(top, remote, ["HEAD", "--not", lacks], look)
    if ids:
        history_part(top, ids if remote else ids[:300], lacks, known, stop, look)
    if branch and secrets(branch):
        stop.append("the name of the branch looks like a secret")
    if base and rows and base.split("/")[-1] != branch:
        against_base(top, base, head, look)
    versions(top, look)
    loosened(top, start or head, files, look)
    if not (files or staged or rows or stop or remote and ids):
        print("Nothing to commit and nothing to push.")
        return 3
    code = [f for f in files if kind_of(f["path"]) == "code"]
    if code and not any(kind_of(f["path"]) == "test" for f in files):
        look.append("code changed, but no test did")
    checks = own_checks(top)
    print("CHECKS this project has: " + "; ".join(checks) if checks else "CHECKS: no test command was found. Ask for it, or say that nothing was tested")
    guides, templates = own_rules(top)
    if guides or templates:
        print(clean("RULES of this project, read them before you write or name anything: " + ", ".join(guides + templates)))
    for title, items in (("STOP, solve these first", stop), ("LOOK, and decide", look)):
        items = list(dict.fromkeys(items))
        if items:
            print(f"{title} ({len(items)})")
        for i in items:
            print(clean("- " + i))
    if not stop and not look:
        print("Nothing stands in the way in the files. Tests were not run by this check.")
    return 1 if stop else 0


# ---------- message ----------

def cmd_message(a):
    text = piped() if a.file == "-" else read_text(a.file)
    if text is None:
        sys.exit(f"This file could not be read: {a.file}")
    kept = "\n".join(x for x in text.replace("\r\n", "\n").split("\n") if not x.startswith("#") or a.pr)
    lines = re.sub(r"\A\s*\n", "", kept).rstrip("\n").split("\n")  # Like git: notes and empty lines on top do not count
    fix, look = [], []
    subject = lines[0].strip() if lines else ""
    if not subject:
        sys.exit("The message is empty.")
    if len(subject) > 72:
        fix.append(f"the first line has {len(subject)} characters. Keep it to 72, better 50")
    if subject.endswith("."):
        look.append("the first line ends with a full stop")
    if len(lines) > 1 and lines[1].strip():
        fix.append("the second line must be empty")
    if re.fullmatch(r"(?i)(?:\w+(?:\([\w-]+\))?!?: )?(?:update|fix|changes?|misc|wip|stuff|improvements?|minor|various|cleanup|refactor)(?: (?:code|files?|things|stuff|bugs?|issues?|changes?))?\.?", subject):
        fix.append("the first line does not say what changed")
    for n, x in enumerate(lines, 1):
        m = TRACE.search(x)
        if m:
            fix.append(f"line {n} names a tool: \"{clip(m.group(0), 40)}\". Leave it out unless the user asked for it or the change is about it")
        fix += [f"line {n} may hold a secret: {kind}" for _, _, kind, _ in secrets(x)]
    top = root()
    if top and a.pr:
        templates = own_rules(top)[1]
        mine = parts_of(text)
        wanted = [(p, parts_of(read_text(Path(top) / p) or "")) for p in templates]
        wanted = [(p, w) for p, w in wanted if w]
        if wanted:  # With several templates the one that fits best counts
            path, parts = max(wanted, key=lambda x: (sum(k in mine for k in x[1]), -len(x[1])))
            for key, (name, _) in parts.items():
                if key not in mine:
                    fix.append(f"the part \"{clip(name, 60)}\" of {path} is missing")
                elif not mine[key][1]:
                    fix.append(f"nothing stands below \"{clip(name, 60)}\"")
    if top:
        head = one("rev-parse", "--verify", "--quiet", "HEAD", top=top)
        base = find_base(top)[0] if a.pr and head else None
        start = one("merge-base", base, "HEAD", top=top) if base else head or EMPTY_TREE
        files = changed_files(top, start) or []
        paths = {f["path"] for f in files} | {f["old"] for f in files if f["old"]}
        for name in dict.fromkeys(re.findall(r"(?<![\w/.-])((?:[\w.-]+/)*[\w-]+\.(?:py|js|ts|tsx|jsx|cs|java|go|rs|rb|php|sql|json|ya?ml|bicep|tf|md|css|html|sh|ps1))\b", text)):
            here = lambda all_: any(p == name or p.endswith("/" + name) for p in all_)
            # Node.js and Vue.js are products, unless the project has such a file
            if files and not here(paths) and (not name.endswith(".js") or here((git("ls-files", "-z", cwd=top) or "").split("\0"))):
                look.append(f"{name} is named, but it is not part of the change")
        style = [s for s in one("log", "-30", "--format=%s", top=top).splitlines() if s]
        typed = sum(bool(re.match(r"\w+(\([\w./-]+\))?!?: ", s)) for s in style)
        if len(style) >= 5 and typed > len(style) * 0.6 and not re.match(r"\w+(\([\w./-]+\))?!?: ", subject):
            look.append(f"first lines in this repository look like: \"{clip(next(s for s in style if ': ' in s), 60)}\"")
    for title, items in (("FIX", fix), ("LOOK", look)):
        for i in items:
            print(clean(f"{title}: {i}"))
    if not fix and not look:
        print("The message is fine in form. Check yourself that every statement in it is true of the change.")
    return 1 if fix else 0


def main():
    setup()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="what", required=True)
    s = sub.add_parser("check")
    s.add_argument("--base", help="the branch that this work goes into")
    s.add_argument("--remote", help="the server that the push goes to, if it is not the usual one")
    s = sub.add_parser("message")
    s.add_argument("file")
    s.add_argument("--pr", action="store_true", help="it is a pull request text: compare it with the whole branch")
    a = p.parse_args()
    return {"check": cmd_check, "message": cmd_message}[a.what](a)


if __name__ == "__main__":
    start(main)
