"""Small helpers used by several beast scripts. Standard library only, no network.

The original is tools/shared.py. Skills that need it carry an identical copy in their scripts folder, so that each skill works
on its own. Change the original, then run: python3 tools/sync.py
"""
import contextlib
import os
import re
import subprocess
import sys
import time
from pathlib import Path

VERSION = 1
SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache",
             "dist", "build", "target", "bin", "obj", ".next", ".nuxt", ".terraform", ".gradle", ".idea", ".vs", "coverage", "vendor"}
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u00ad\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\U000e0000-\U000e007f]")
ANSI = re.compile(r"\x1b(?:\][^\x07\x1b]*(?:\x07|\x1b\\)|\[[0-9;?]*[ -/]*[@-~]|[@-Z\\-_])")


def setup():
    """Read and print UTF-8 everywhere, also on a Windows console or through a pipe."""
    for stream, encoding in ((sys.stdin, "utf-8-sig"), (sys.stdout, "utf-8"), (sys.stderr, "utf-8")):
        try:
            stream.reconfigure(encoding=encoding, errors="replace")
        except (AttributeError, ValueError):
            pass


def piped():
    """The text that comes through a pipe. PowerShell and cmd hand a file on as it is, so it is read like one."""
    data = getattr(sys.stdin, "buffer", None)
    return sys.stdin.read() if data is None else (decode(data.read())[0] or "").replace("\r\n", "\n").replace("\r", "\n")


def closed(fault):
    """True if the reader of the output is gone. Windows calls that an invalid argument, as it calls much else, so one more line has to tell."""
    if isinstance(fault, BrokenPipeError):
        return True
    if os.name == "nt" and fault.errno == 22 and fault.filename is None:
        try:
            os.write(sys.stdout.fileno(), b"\n")
        except OSError:
            return True
    return False


def start(main):
    """Run a program and end with its code. A reader that stops early, as `head` does, is no fault of the program."""
    try:
        try:
            code = main()
        except SystemExit as stop:
            code = stop.code
        sys.stdout.flush()
    except OSError as fault:
        if not closed(fault):
            raise
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        code = 3  # Nobody has read the result
    sys.exit(code)


def clean(text):
    """Remove terminal codes and invisible characters, which could hide text from the person who reads the output."""
    return CONTROL.sub("", ANSI.sub("", str(text)))


def clip(text, size):
    """One line of at most `size` characters. What is cut has its secrets hidden first, because half of one would not be recognised later."""
    text = " ".join(str(text).split())
    if len(text) > size:
        text = mask(text[:size + 5000])
    return text if len(text) <= size else text[:max(size - 3, 1)].rstrip() + "..."


def slash(path):
    return str(path).replace("\\", "/")


# ---------- files ----------

def decode(data):
    """Bytes to text. Returns (text, encoding), or (None, "binary")."""
    if data[:3] == b"\xef\xbb\xbf":
        return data.decode("utf-8-sig", "replace"), "utf-8-sig"
    if data[:4] in (b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff"):
        return data.decode("utf-32", "replace"), "utf-32"
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace"), "utf-16"
    head = data[:4096]
    if b"\x00" in head:
        # UTF-16 without a mark: every second byte of plain text is zero
        for name, part in (("utf-16-le", head[1::2]), ("utf-16-be", head[0::2])):
            if len(part) > 8 and part.count(0) > len(part) * 0.7:
                text = data.decode(name, "replace")
                if sum(c.isprintable() or c in "\r\n\t" for c in text[:2000]) > min(len(text), 2000) * 0.95:
                    return text, name
        return None, "binary"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace"), "cp1252"


def read_text(path, limit=20_000_000):
    """Text of a file, or None if it is binary, too large or cannot be read."""
    try:
        path = Path(path)
        if not path.is_file() or path.stat().st_size > limit:
            return None
        return decode(path.read_bytes())[0]
    except OSError:
        return None


def patient(action):
    """Do something with a file, and try again for a second if Windows refuses it. It does so while another program holds the file, or is just deleting it."""
    for left in reversed(range(50 if os.name == "nt" else 1)):
        try:
            return action()
        except PermissionError:
            if not left:
                raise
            time.sleep(.02)


@contextlib.contextmanager
def turn(lock, needed=True):
    """Programs that change the same file at the same moment wait for each other, but not for a lock that a crash has left behind.
    Where no lock can be made, this stops with the reason, or goes on without one if it is not `needed`."""
    for _ in range(500):
        try:
            patient(lambda: lock.touch(exist_ok=False))
            break
        except FileExistsError:
            time.sleep(.02)
        except OSError:
            if needed:
                raise
            break
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            patient(lock.unlink)


# ---------- git ----------

def git(*args, cwd=None, timeout=60, check=False, data=None, raw=False, extra=None):
    """Output of a git command, or None if it failed. Never runs programs that a repository's own settings name."""
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "GIT_PAGER": "cat", "LC_ALL": "C", "LANGUAGE": "C", **(extra or {})}
    for name in ("GIT_EXTERNAL_DIFF", "GIT_DIFF_OPTS"):
        env.pop(name, None)
    safe = ["-c", "core.quotepath=off", "-c", "color.ui=false", "-c", "color.diff=false", "-c", "color.grep=false", "-c", "color.status=false", "-c", "diff.relative=false", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=" + os.devnull,
            "-c", "diff.noprefix=false", "-c", "diff.mnemonicPrefix=false", "-c", "log.showSignature=false"]
    try:
        done = subprocess.run(["git", *safe, *map(str, args)], cwd=str(cwd) if cwd else None, env=env, input=data,
                              stdin=None if data is not None else subprocess.DEVNULL, capture_output=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError, ValueError):
        if check:
            raise SystemExit("git could not be started, or took too long.")
        return None
    if done.returncode:
        if check:
            raise SystemExit("git said: " + clip(clean(done.stderr.decode("utf-8", "replace")), 300))
        return None
    return done.stdout if raw else done.stdout.decode("utf-8", "replace")


def root(start=None):
    """Top folder of the repository, or None outside one."""
    top = git("rev-parse", "--show-toplevel", cwd=start or os.getcwd())
    return Path(top.strip()) if top and top.strip() else None


EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
MAIN_NAMES = ("main", "master", "develop", "dev", "trunk")


def find_base(top):
    """The branch this work will go into. Returns (reference or None, the reason in words)."""
    branch = (git("symbolic-ref", "--quiet", "--short", "HEAD", cwd=top) or "").strip()
    exists = lambda ref: git("rev-parse", "--verify", "--quiet", ref + "^{commit}", cwd=top) is not None
    candidates = []
    default = (git("symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD", cwd=top) or "").strip()
    # A branch is never its own base. Some servers name the branch that was pushed first as the default
    if default and (default.split("/", 1)[-1] != branch or branch in MAIN_NAMES):
        candidates.append(default)
    upstream = (git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}", cwd=top) or "").strip()
    if upstream and (upstream.split("/", 1)[-1] != branch or branch in MAIN_NAMES):
        candidates.append(upstream)
    for name in MAIN_NAMES:
        candidates += ["refs/remotes/origin/" + name] + (["refs/heads/" + name] if name != branch else [])
    best = None
    for ref in dict.fromkeys(candidates):
        if not exists(ref):
            continue
        count = git("rev-list", "--count", ref + "..HEAD", cwd=top)
        if count is None or git("merge-base", ref, "HEAD", cwd=top) is None:
            continue
        if best is None or int(count) < best[0]:
            best = (int(count), re.sub(r"^refs/(remotes|heads)/", "", ref))
    if best is None:
        return None, "there is no main branch to compare with"
    return best[1], f"the closest main branch, this work is {best[0]} commit{'' if best[0] == 1 else 's'} ahead of it"


def changed_files(top, start, cached=False, end=None, untracked=True):
    """Every file that differs between the commit `start` and the working tree (or the index, or the commit `end`)."""
    where = [start] + ([end] if end else []) if not cached else ["--cached", start]
    raw = git("diff", "--no-ext-diff", "--no-textconv", "-M", "--raw", "-z", "--abbrev=40", *where, "--", cwd=top)
    counts = git("diff", "--no-ext-diff", "--no-textconv", "-M", "--numstat", "-z", *where, "--", cwd=top)
    if raw is None or counts is None:
        return None
    files, parts = {}, raw.split("\0")
    i = 0
    while i < len(parts) and parts[i].startswith(":"):
        status = parts[i].split()[4][0]
        if status in "RC":
            old, new = parts[i + 1], parts[i + 2]
            i += 3
        else:
            old, new = None, parts[i + 1]
            i += 2
        files[new] = {"path": new, "old": old if status == "R" else None, "status": status, "added": 0, "removed": 0, "binary": False,
                      "untracked": False}
    parts, i = counts.split("\0"), 0
    while i < len(parts) and parts[i].count("\t") >= 2:
        plus, minus, path = parts[i].split("\t", 2)
        if not path:
            path = parts[i + 2]
            i += 2
        i += 1
        if path in files:
            files[path]["binary"] = plus == "-"
            files[path]["added"], files[path]["removed"] = (0, 0) if plus == "-" else (int(plus), int(minus))
    if untracked and not cached and not end:
        for path in (git("ls-files", "--others", "--exclude-standard", "-z", cwd=top) or "").split("\0"):
            if not path or path.endswith("/"):
                continue  # A folder here is another repository
            text = read_text(Path(top) / path)
            files[path] = {"path": path, "old": None, "status": "A", "added": len((text or "").split("\n")) - (text or "\n").endswith("\n"), "removed": 0,
                           "binary": text is None, "untracked": True}
    return [files[k] for k in sorted(files)]


GENERATED = re.compile(
    r"(^|/)(package-lock\.json|npm-shrinkwrap\.json|yarn\.lock|pnpm-lock\.yaml|bun\.lockb?|poetry\.lock|uv\.lock|pdm\.lock|Pipfile\.lock|Cargo\.lock|go\.sum|"
    r"composer\.lock|Gemfile\.lock|packages\.lock\.json|project\.assets\.json|\.terraform\.lock\.hcl|flake\.lock)$|\.min\.(js|css)$|\.map$|\.snap$|"
    r"\.(g|designer|generated)\.(cs|vb|ts|dart)$|_pb2(_grpc)?\.pyi?$|\.pb\.(go|cc|h)$|(^|/)(__snapshots__|node_modules|vendor|dist)/", re.I)
TEST_FILE = re.compile(r"(^|/)(tests?|__tests__|specs?|e2e|testing|testdata|fixtures)(/|$)|(^|/)(test_[^/]*|conftest)\.py$|[^/]*(_test|_spec|\.test|\.spec|\.cy|\.e2e)\.\w+$|"
                       r"(Tests?|Specs?|IT)\.(cs|java|kt|scala|swift|vb|fs|php)$|\.(feature|bats)$")
DOCS = re.compile(r"\.(md|mdx|markdown|rst|adoc|txt|png|jpe?g|gif|svg|webp|pdf|docx)(\.(tmpl|tpl|template|j2|jinja2?|erb))?$|(^|/)(LICENSE|NOTICE|AUTHORS|CODEOWNERS|CHANGELOG)[^/]*$", re.I)


def kind_of(path):
    """code, test, generated or docs. Used to weigh a change, never to hide it."""
    path = slash(path)
    return "generated" if GENERATED.search(path) else "test" if TEST_FILE.search(path) else "docs" if DOCS.search(path) else "code"


# ---------- names in code ----------

WORDS_NOT_NAMES = set("if for while switch catch return function constructor using lock foreach when else do try new await typeof sizeof elif except with print "
                      "get set main init test tests setup self this value values name names data item items index result error errors config options type types key keys id "
                      "string number true false null none default import export from class public private static async void int bool list dict map".split())
KEYWORDS = set("if for while switch catch return function constructor using lock foreach when else do try new await typeof sizeof elif except with print".split())
DEFINES = [
    (r"\.pyi?$", [r"^\s*(?:async\s+)?def\s+(\w+)", r"^\s*class\s+(\w+)", r"^([A-Z][A-Z0-9_]{2,})\s*(?::[^=]+)?="]),
    (r"\.(?:[cm]?[jt]sx?|vue|svelte)$", [r"\bfunction\s*\*?\s+(\w+)", r"\b(?:class|interface|enum)\s+(\w+)", r"^\s*(?:export\s+)?type\s+(\w+)", r"^\s*(?:module\.)?exports\.(\w+)\s*=(?!=)",
                                         r"^\s*(?:export\s+)?(?:const|let|var)\s+(\w+)\s*(?::[^=]+)?=", r"^\s+(?:(?:public|private|protected|static|async|get|set)\s+)*(\w+)\s*\([^)]*\)\s*(?::[^{]+)?\{\s*$"]),
    (r"\.(?:cs|java|kt|scala|swift)$", [r"\b(?:class|interface|enum|record|struct|object|protocol)\s+(\w+)",
                                        r"^\s*(?:(?:public|private|protected|internal|static|async|virtual|override|sealed|partial|abstract|final|open|suspend|readonly|const)\s+)+[\w<>\[\],.?]*\s*\b(\w+)\s*(?:\(|\{|=)",
                                        r"\bfun\s+(\w+)", r"\bfunc\s+(\w+)"]),
    (r"\.go$", [r"^func\s+(?:\([^)]*\)\s*)?(\w+)", r"^type\s+(\w+)", r"^(?:var|const)\s+(\w+)"]),
    (r"\.rs$", [r"\bfn\s+(\w+)", r"\b(?:struct|enum|trait|const|static)\s+(\w+)"]),
    (r"\.(?:rb|php)$", [r"\b(?:def\s+(?:self\.)?|function\s+)(\w+)", r"^\s*(?:class|module|interface|trait)\s+(\w+)"]),
    (r"\.(?:c|cc|cpp|h|hpp)$", [r"^[\w:<>*&\s]+?\b(\w+)\s*\([^;]*$", r"\b(?:struct|class|enum)\s+(\w+)", r"^#define\s+(\w+)"]),
    (r"\.(?:ps1|psm1)$", [r"^\s*function\s+([\w-]+)"]),
    (r"\.bicep$", [r"^(?:param|var|output|resource|module)\s+(\w+)"]),
    (r"\.tf(?:vars)?$", [r"^(?:variable|output|module)\s+\"(\w+)\"", r"^resource\s+\"\w+\"\s+\"(\w+)\""]),
    (r"\.sql$", [r"(?i)\bcreate\s+(?:or\s+\w+\s+)?(?:table|view|procedure|proc|function|index)\s+(?:if\s+not\s+exists\s+)?[\[\"`]?(?:\w+[\]\"`]?\.[\[\"`]?)?(\w+)"]),
    (r"\.(?:json|ya?ml|env|ini|toml|properties|config)$|(?:^|/)\.env[^/]*$", [r"^\s*\"([\w.:-]{4,60})\"\s*:", r"^\s*-?\s*([A-Za-z][\w.-]{3,60})\s*[:=]", r"\bkey=\"([\w.:-]{4,60})\""]),
]


def names_in(path, line, everyday=False):
    """Functions, classes, constants and settings that this line of code defines. Names such as `config` or `export` only if asked for."""
    for ending, patterns in DEFINES:
        if re.search(ending, path, re.I):
            for p in patterns:
                m = re.search(p, line)
                if m and len(m.group(1)) > 2 and m.group(1).lower() not in (KEYWORDS if everyday and ending != DEFINES[-1][0] else WORDS_NOT_NAMES):
                    yield m.group(1)
            return


# ---------- secrets ----------

_B = r"(?<![A-Za-z0-9_])"
STRONG = [
    ("private key", r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----(?:[\s\S]{0,8000}?-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----|"
                    r"(?:(?:\s|\\[nr]){0,10}[A-Za-z0-9+/=]{16,}){0,200})"),  # The last line can be missing, for example in a log that was cut off
    ("AWS key", _B + r"(?:AKIA|ASIA|ABIA|ACCA)[0-9A-Z]{16}(?![0-9A-Za-z])"),
    ("GitHub token", _B + r"(?:gh[pousr]_[A-Za-z0-9]{36,255}|github_pat_[A-Za-z0-9_]{40,255})"),
    ("GitLab token", _B + r"gl(?:pat|dt|rt|cbt|ptt|ft|imt|agent|oas|soat)-[A-Za-z0-9_-]{20,}"),
    ("Slack token", _B + r"xox[abeoprs]-[A-Za-z0-9-]{10,}|" + _B + r"xapp-\d-[A-Za-z0-9-]{10,}"),
    ("Slack webhook", r"hooks\.slack\.com/(?:services|workflows)/[A-Za-z0-9/_-]{20,}"),
    ("Teams webhook", r"(?<![a-z0-9-])[a-z0-9-]{1,63}\.webhook\.office\.com/webhookb2/[A-Za-z0-9@/_-]{30,}"),
    ("Google key", _B + r"AIza[0-9A-Za-z_-]{35}(?![0-9A-Za-z_-])|" + _B + r"ya29\.[0-9A-Za-z_-]{20,}"),
    ("AI service key", _B + r"sk-(?:ant-|proj-|svcacct-|or-)[A-Za-z0-9_-]{24,}|" + _B + r"sk-(?=[A-Za-z]*\d)[A-Za-z0-9]{28,}(?![A-Za-z0-9-])"),
    ("Stripe key", _B + r"(?:sk|rk)_(?:live|test)_[0-9A-Za-z]{16,}|" + _B + r"whsec_[0-9A-Za-z+/=]{24,}"),
    ("npm token", _B + r"npm_[A-Za-z0-9]{36}(?![A-Za-z0-9])"),
    ("PyPI token", _B + r"pypi-AgE[A-Za-z0-9_-]{40,}"),
    ("SendGrid key", _B + r"SG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}"),
    ("Azure key", r"(?i)(?:AccountKey|SharedAccessKey|SharedSecret)\s*=\s*[A-Za-z0-9+/]{40,}={0,2}"),
    ("Azure signature", r"(?i)[?&;]sig=[A-Za-z0-9%/+_-]{32,}(?:%3D|=)*"),
    ("Entra client secret", _B + r"[A-Za-z0-9_~.-]{3}\dQ~[A-Za-z0-9_~.-]{31,34}(?![A-Za-z0-9_~.-])"),
    ("signed token", _B + r"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    ("password in an address", r"[a-z][a-z0-9+.-]{1,20}://(?P<user>[^\s:/@\"'<>]{0,80}):(?P<value>[^\s/@\"'<>]{3,200})@(?P<host>[\w.-]{0,80})"),
]
NAMED = re.compile(
    r"(?i)(?<![A-Za-z0-9_.-])[A-Za-z0-9_.-]{0,60}?(?P<name>pass(?:word|wd|phrase)|(?<![A-Za-z0-9])pass(?![A-Za-z0-9])|pwd|secret|token|api[_-]?key|access[_-]?key|account[_-]?key|"
    r"private[_-]?key|subscription[_-]?key|client[_-]?secret|auth[_-]?token|credentials?)(?:[_.-]?(?:value|key|prod|production|live))?(?:[\"']?[^\S\n]*(?:=>|[:=])[^\S\n]*|[\"']\s+value\s*=\s*)"
    r"(?:(?P<quote>[\"'`]?)(?P<value>[^\s\"'`,;<>()\[\]{}]{8,200})(?P=quote)|[\"'](?P<short>(?=[^\s\"']{0,6}\d)[^\s\"'`,;<>()\[\]{}]{5,7})(?=[\"']))")
TOLD = re.compile(r"(?i)\b(?:password|passcode|passphrase|token|secret|api key|pin)(?:\s+(?:for|of|on|to|in|at)(?:\s[\w.-]{1,40}){1,3})?\s+(?:is|was)\s{0,9}:?\s{0,9}[\"'`]?"
                  r"(?P<value>(?=[^\s\"'`]{0,60}(?:\d|(?-i:[A-Z])[^\s\"'`]{0,60}[-_!@#$%^&*+]))(?=[^\s\"'`]{0,60}[A-Za-z])[^\s\"'`,;]{8,200})")
# Command lines: --admin-password VALUE, curl -u NAME:VALUE, mysql -pVALUE, https://x/api?code=VALUE
_V = r"(?P<quote>[\"']?)(?P<value>[^\s\"'`|;&<>]{%s,200})(?P=quote)"
TYPED = [re.compile(p) for p in (
    r"(?i)(?:(?:^|(?<=[\s\"'`=(\[]))--?[\w-]{0,40}(?:password|passwd|passphrase|secret|token|api-?key|access-?key|account-?key|secret-string|storepass|keypass)|\baws_secret_access_key)[ \t]+(?!-)" + _V % 6,
    r"(?i)\bsecrets?\s+(?:set|put|create)\b[^\n|;&]{0,300}?\s--(?:value|body)[ =]" + _V % 6,
    r"\b(?:az|docker|podman|oc|cf|helm registry|nerdctl) login\b[^\n|;&]{0,300}?\s-p\s+" + _V % 4, r"\bsshpass\s+-p\s*" + _V % 3, r"\b(?:sqlcmd|bcp|osql)\b[^\n|;&]{0,300}?\s-P\s*" + _V % 4,
    r"\bredis-cli\b[^\n|;&]{0,300}?\s(?:-a|--pass)\s+" + _V % 4, r"\b(?:mysql|mariadb|mysqldump|mysqladmin)\b[^\n|;&]{0,300}?\s-p" + _V % 4, r"\b(?:curl|wget|http|https|xh|svn|ab)\b[^\n|;]{0,500}?\s(?:-u|--user|-a|--auth)[ =]?[\"']?[^\s:\"'|;]{1,80}:" + _V.replace(r"(?P<quote>[\"']?)", "").replace("(?P=quote)", "") % 3,
    r"(?i)[?&](?:code|key|subscription-key)=(?P<value>(?-i:(?=[^&\s]{0,200}[0-9])(?=[^&\s]{0,200}[a-z])(?=[^&\s]{0,200}[A-Z]))[A-Za-z0-9/+=_%-]{20,200}|[0-9a-f]{32,64})")]  # A key mixes all kinds of letters, ?key=summer-shoes-2026 does not
BEARER = re.compile(r"\b(?:[Bb]earer|[Bb]asic|BEARER|BASIC)\s+(?P<value>(?=[A-Za-z._~+/-]{0,300}(?:[0-9=]|[a-z][A-Z]{2}))[A-Za-z0-9._~+/=-]{16,})")  # "basic responsibilities" and "Basic UserRegistrationForm" are none
HARMLESS = re.compile(
    r"(?i)^(?:\$|%|@|&|\*+$|x+$|\.+$|-+$|_+$|#|process\.env|os\.environ|os\.getenv|env\.|environ|secrets?\.|vars?\.|var\.|self\.|this\.|config\.|settings\.|"
    r"options?\.|params?\.|args?\.|req(?:uest)?\.|local\.|data\.|module\.|input\.|null$|none$|undefined$|true$|false$|string$|str$|required$|optional$)|"
    r"^test[_-]?(?:password|secret|token|key)?\d{0,4}$|^(?:pass(?:word|wd|phrase)?|pwd|secret|token|p4ssw0rd|passw0rd)\d{0,4}$|https?://|^/|^\w+\.\w+\(")
STAND_IN = re.compile(r"(?i)example|sample|dummy|placeholder|change.?me|change.?this|your[_-]?|redacted|hidden|masked|not.?a.?real|fake|to.?be.?set")
FILLER = re.compile(r"(?i)api|key|token|secret|pass(?:word|wd|phrase)?|value|here|goes|test|abc|xyz|(?<!\d)0?1234*5*6*7*8*9*0*|[\W_]")
EXAMPLE_HOST = re.compile(r"(?i)(?:^|\.)(?:example(?:\.(?:com|org|net))?|test|invalid)$")  # Names that are reserved for examples
LOCAL_HOST = re.compile(r"(?i)^(?:localhost|127\.0\.0\.1|0\.0\.0\.0|host\.docker\.internal|db|database|postgres|mysql|mariadb|redis|mongo|rabbitmq|minio)$")
DEFAULTS = set("postgres password root admin guest secret test user mysql redis mongo minioadmin rabbitmq dev".split())
_STRONG = [(kind, re.compile(pattern)) for kind, pattern in STRONG]
# Parts of keys that everybody may read: the sample of jwt.io, those of the Azure emulators, and a row such as ghp_xxxxxxxxxx, which no service gives out by chance
PUBLIC = re.compile(r"\.eyJzdWIiOiIxMjM0NTY3ODkwIi|Eby8vdM02xNOcqFlqUwJPLlmEt|C2y6yDjf5/R\+ob0N8A7Cgv30V")
MADE_UP = re.compile(r"(.)\1{9}|(?i:abcdefgh|123456789?0?abcdef)")
DEFINED = re.compile(r"(?i)\bdefine\(\s{0,9}[\"'][\w.-]{0,60}(?:pass(?:word|wd|phrase)?|pwd|secret|token|key|salt)[\"']\s{0,9},\s{0,9}"  # In PHP
                     r"(?P<quote>[\"'])(?P<value>[^\"'\n]{8,200})(?P=quote)")
KEY_END = re.compile(r"-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")
KEY_REST = re.compile(r"(?<![A-Za-z0-9+/=])(?:[A-Za-z0-9+/=]{16,}(?:\s|\\[nr]){1,10})+\Z")


def harmless(value):
    """True for a reference, a type or a stand-in such as "your-key-here". "Sample-9xK2-Vault" is a password that only sounds like one."""
    if HARMLESS.search(value):
        return True
    if not STAND_IN.search(value):
        return False
    rest = FILLER.sub("", STAND_IN.sub("", value))
    return len(rest) < 7 or not re.search(r"\d", rest) or not re.search(r"[A-Za-z]", rest)


def secrets(text):
    """List of (start, end, kind, sure). `sure` is False when only the name beside the value looks secret."""
    found = []
    for kind, pattern in _STRONG:
        for m in pattern.finditer(text):
            start, end = m.span("value") if "value" in pattern.groupindex and m.group("value") else m.span()
            value = text[start:end]
            if kind == "password in an address" and (harmless(value) or EXAMPLE_HOST.search(m.group("host")) or
                                                     LOCAL_HOST.search(m.group("host")) and (value == m.group("user") or value.lower() in DEFAULTS)):
                continue
            if "EXAMPLE" in value or "example" in value and kind != "private key" or PUBLIC.search(value):
                continue  # Keys from the documentation of a service
            if kind not in ("private key", "password in an address") and MADE_UP.search(value):
                continue
            if kind == "signed token" and re.fullmatch(r"sig|signature|(.)\1*|[xX.*_-]+", value.rsplit(".", 1)[-1]):
                continue  # Made up for a test
            found.append((start, end, kind, True))
    for pattern, kind in ((NAMED, "value of a secret setting"), (DEFINED, "value of a secret setting"), (BEARER, "sign-in token"), (TOLD, "secret in a sentence"),
                          *((p, "secret in a command line") for p in TYPED)):
        for m in pattern.finditer(text):
            part = "short" if pattern is NAMED and m.group("value") is None else "value"
            value = m.group(part)
            if harmless(value) or PUBLIC.search(value) or len(set(value)) < 5 or pattern is TYPED[0] and re.fullmatch(r"[a-z]+(?:[-_./:][a-z]+)*|[A-Z_]+", value):
                continue
            if pattern is DEFINED and not (re.search(r"\d", value) and re.search(r"[A-Za-z]", value)):
                continue
            if pattern is NAMED:
                if m.group("name").lower() == "pass" and not (re.search(r"\d", value) and re.search(r"[A-Za-z]", value)):
                    continue  # PASS: 12345678 tests
                if not m.group("quote") and re.fullmatch(r"[A-Za-z_][A-Za-z_.]*", value):
                    continue  # A plain word without quotes is a variable or a type, not a value
                if not m.group("name").lower().startswith("p") and re.fullmatch(r"[a-z]+(?:[-_./:][a-z]+)+", value):
                    continue  # orders-api-secret is the name of a secret, not a secret
            found.append((*m.span(part), kind, False))
    for m in KEY_END.finditer(text):  # The first line can be missing too, for example at the top of a log that was cut off
        rest = KEY_REST.search(text[max(m.start() - 8000, 0):m.start()]) if re.search(r"[A-Za-z0-9+/=]{16}(?:\s|\\[nr]){1,10}\Z", text[max(m.start() - 40, 0):m.start()]) else None
        if rest:
            found.append((m.start() - len(rest.group()), m.end(), "private key", True))
    out, last = [], -1
    for item in sorted(found, key=lambda f: (f[0], -f[1])):
        if item[0] >= last:
            out.append(item)
            last = item[1]
    return out


def mask(text, keep_lines=False):
    """The text with every secret replaced by its kind. With `keep_lines` it still has as many lines as before.

    Give it the whole text and cut that into lines afterwards. A private key goes over many lines, and only its first one shows what it is.
    """
    out, at = [], 0
    for start, end, kind, _ in secrets(text):
        out += [text[at:start], f"[hidden: {kind}]", "\n" * text.count("\n", start, end) if keep_lines else ""]
        at = end
    return "".join(out) + text[at:]
