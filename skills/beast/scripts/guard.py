#!/usr/bin/env python3
"""Approval guard for the beast plugin. Standard library only. Sends nothing.

Claude Code runs this when beast starts, which leaves an empty file named after the session in ~/.beast/sessions, and
before each shell command or connector call. If beast was used in the session and the call looks like a push,
deployment, message, install, deletion or other change, it asks Claude Code to show its permission prompt.
In bypassPermissions mode Claude Code shows no prompts, so there the guard refuses calls that look like they reach beyond this computer, change a database or run code that deletes things.
It never approves anything. It reads command text and small local scripts, so it can miss an unusual command.
To switch it off, the user creates the file ~/.beast/guard-off. A project cannot switch it off.
"""
import bisect, hashlib, json, os, posixpath, re, secrets, stat, sys, time
from pathlib import Path

LIMIT = 100_000  # characters; a longer command is not read, only asked about


def S(text):
    return frozenset(text.split())


# ---- What a call would do. Local effects stay on this computer.
DELETE, GIT, PACKAGE = "delete files", "save or discard git changes", "install or remove software"
CONTAINER, ACCESS, SYSTEM, CODE = "change containers or images", "change access to files", "change this computer's settings or services", "run code that deletes files or starts programs"
UNKNOWN = "use a connected app in a way that beast does not recognise"
PUSH, CLOUD, DATA, RELEASE = "push to a remote repository", "change cloud or system resources", "change a database", "run a release or deployment"
SEND, REMOTE, PIPED = "send data to another computer", "change something on another computer", "run downloaded or unseen code"
SCRIPT, APP, HOST, LONG = "run a database script", "change something in a connected app", "change something on a code hosting site", "run a very long command that beast did not read"
PUBLISH = "publish a package or image"
HIDDEN = "run a command whose action is hidden in a variable"
LOCAL = {DELETE, GIT, PACKAGE, CONTAINER, ACCESS, SYSTEM}

# ---- Words
READ = S("get list ls show describe desc view logs status diff plan validate check verify test compile lint docs history current info "
         "search explain template preview synth can cat head tail help version whoami read query inspect events top print print1 export output "
         "outputs download fetch find lookup count summarize summary scan estimate simulate wait watch exists filter stat du whatif what fmt "
         "graph tree why outdated audit locations doctor completion explore monitor blame port-forward list-files browse select")
CHANGE = S("create delete del update set unset deploy redeploy apply start stop restart remove purge put add rm rmi mv import regenerate rotate swap "
           "invoke run-now approve publish release reset disable enable cancel up down grant revoke assign upload edit patch replace scale "
           "destroy drop write insert upsert modify rename terminate kill pause resume suspend trigger submit execute exec merge close reopen send post "
           "reply forward share invite move copy cp sync rollback promote upgrade downgrade migrate clean clear flush flushall flushdb truncate restore "
           "install uninstall unpublish yank deprecate prune push drain cordon uncordon taint untaint annotate label autoscale seed "
           "backfill provision deprovision register deregister attach detach associate disassociate allocate mk mkdirs mb rb undrop resize renew archive "
           "unarchive lock unlock transfer rerun ready comment review tag untag build-push decommission teardown bootstrap refresh repair retry unseal undo "
           "baseline stamp load refund charge pay complete respond transition trash reboot shutdown failover rebuild unpause materialize reconcile fork")
RUN_IS_CHANGE = S("databricks dbt airflow prefect dagster gh glab gcloud aws az fly flyctl heroku railway cf oc kubectl argo tkn pulumi sst spin nomad astro meltano skaffold sqlmesh snow")
RELEASES = re.compile(r"(?<![a-z])(deploy|deployment|release|publish|rollback|destroy|teardown|promote|migrate|uninstall|rollout|ship)(?![a-z])|(?<![a-z])(tf|terraform|k8s|infra)[-_:]?apply|^apply$|(?<![a-z])db[:_-](reset|drop|migrate|seed|push|setup|purge)", re.I)
ALSO = {"dbt": S("build snapshot clone"), "gh": S("pin develop"), "code": S(""),
        "redis-cli": S("eval evalsha unlink hset hdel mset setex psetex lpush rpush lpop rpop sadd srem zadd zrem expire pexpire persist replicaof slaveof config save bgsave bgrewriteaof")}  # Words that change something in one program only
SCRIPT_NAMES = re.compile(r"(?<![a-z])(delete|drop|purge|wipe|send)(?![a-z])", re.I)
CAMEL = re.compile(r"(?:^|[:_-])(publish|deploy|release|upload)[A-Z]")
REHEARSAL = re.compile(r"(?<![a-z])(test|tests|check|lint|dry|plan|validate|verify|status|notes|preview|analy[sz]e|stats|report|local)(?![a-z])", re.I)
PUSH_TASK = re.compile(r"(^|[-_:])push($|[-_:.])", re.I)

# ---- Programs
WRAPPERS = S("sudo doas env command exec time nohup xargs then do else if elif while until ! $ builtin timeout nice ionice stdbuf caffeinate setsid cross-env npx bunx uvx pnpx chronic unbuffer")
SHELLS = S("bash sh zsh dash ksh fish pwsh powershell")
INTERPRETERS = S("python python3 py node deno ruby perl php bun")
HARMLESS = S("""echo printf cat bat grep egrep fgrep rg ag which where whereis type less more head tail vim vi nano code cursor subl open xdg-open history awk gawk sed jq yq ls ll dir
  cd pwd pushd popd touch mkdir cp mv ln sort uniq wc diff cmp comm pytest go cargo mvn tsc eslint prettier ruff black mypy flake8 tox nox jest vitest tar zip unzip gzip gunzip base64 md5sum
  sha256sum openssl date cal uname hostname whoami id ps lsof df du free uptime man tldr tee tr cut paste column fold xxd od file stat tree env printenv export set unset alias source . test [ [[ true false
  sleep wait read seq bc expr ping dig nslookup host traceroute netstat ss ip ifconfig cloc gcc g++ clang cmake javac java dotnet select-string write-host write-output write-error
  function return local declare for case in done fi esac pre-commit pip-audit shellcheck hadolint tflint checkov trivy msbuild nuget-list dbt-osmosis sqlfluff sqlfmt sphinx-build swagger
  unittest pydoc zgrep ack mocha rspec biome""")
DELETERS = S("rm rmdir unlink shred del erase rd ri rimraf trash truncate srm trash-put")
DATABASES = S("psql mysql mariadb sqlcmd bcp sqlite3 mongo mongosh invoke-sqlcmd snowsql duckdb trino presto cqlsh clickhouse-client clickhouse sqlplus sql beeline usql pgcli mycli litecli isql osql impala-shell hive spark-sql")
INSTALLERS = S("npm pnpm yarn bun pip pip3 uv pipx poetry pdm hatch rye conda mamba cargo gem bundle composer brew port apt apt-get aptitude dnf yum zypper pacman apk snap flatpak choco winget scoop dotnet go nuget dpkg rpm asdf mise nvm rustup volta corepack npx-install")
INSTALLS = S("install i in ci add update upgrade up uninstall un remove rm r purge autoremove dist-upgrade full-upgrade sync link unlink dedupe get tap untap require reinstall global")
PUBLISHES = S("publish push upload unpublish deprecate dist-tag yank release")
WEB = S("curl wget invoke-restmethod invoke-webrequest irm iwr http https xh httpie")
RUNNERS = S("npm pnpm yarn bun make gmake just task rake rails gradle gradlew mvn mvnw nx turbo lerna rush invoke inv fab ant mage poe hatch pdm mix artisan composer deno")
CLOUDS = S("az aws gcloud gsutil doctl oci ibmcloud aliyun")
LAUNCHERS = S("docker podman nerdctl kubectl oc docker-compose poetry uv pdm hatch rye bundle pipenv conda pipx aws-vault op doppler direnv dotenv dotenvx infisical chamber watch parallel wsl cmd pnpm yarn npm heroku fd vagrant tmux screen script entr su runuser gosu chroot nix-shell fly flyctl")
ALWAYS = {**dict.fromkeys(S("scp sftp ftp rclone sendmail mail mailx mutt msmtp send-mailmessage croc wormhole azcopy s3cmd"), SEND),
          **dict.fromkeys(S("chmod chown chgrp icacls takeown setfacl cacls"), ACCESS),
          **dict.fromkeys(S("dropdb createdb dropuser createuser pg_restore mysqlimport mongorestore mongoimport"), DATA),
          **dict.fromkeys(S("ansible-playbook ansible salt puppet chef-client helmfile-sync"), CLOUD),
          **dict.fromkeys(S("shutdown reboot halt poweroff useradd userdel usermod adduser deluser groupadd groupdel passwd chpasswd visudo mkfs fdisk parted dd mount umount iptables ufw nft kill pkill killall "
                            "taskkill setx regsvr32 bcdedit diskpart format at swapoff swapon sysctl modprobe launchctl defaults update-alternatives"), SYSTEM),
          **dict.fromkeys(S("iex invoke-expression invoke-command icm"), PIPED), **dict.fromkeys(S("twine semantic-release goreleaser release-it changeset np"), PUBLISH), **dict.fromkeys(S("surge gh-pages msdeploy fastlane"), RELEASE)}
NOT_WHEN = {"kill": {"-0", "-l"}, "mount": {"-l"}, "iptables": {"-L", "-S", "-nL", "-vnL"}, "ufw": {"status"}, "sysctl": {"-a", "-n"}, "launchctl": {"list", "print"}, "defaults": {"read"},
            "ansible-playbook": {"--check", "--syntax-check", "--list-tasks", "--list-hosts", "-C"}, "ansible": {"--list-hosts"}, "puppet": {"--noop"}, "changeset": {"status", "add"}, "twine": {"check"}, "s3cmd": {"ls", "info", "get"},
            "rclone": {"ls", "lsd", "lsl", "lsf", "check", "size", "listremotes", "version"}, "azcopy": {"list", "jobs"}, "fdisk": {"-l"}, "parted": {"-l"}, "goreleaser": {"check", "build"}, "at": {"-l"}, "surge": {"list", "whoami", "login"}, "fastlane": {"test", "tests", "lanes", "scan"}, "op": {"read"},
            "pg_restore": {"--list", "-l"}, "nft": {"list"}, "update-alternatives": {"--list", "--display", "--query"}}
NEEDS = {  # Changes something only when one of these words is there
    "crontab": (S("-e -r -i"), SYSTEM), "systemctl": (S("start stop restart reload enable disable mask unmask daemon-reload kill isolate edit"), SYSTEM), "service": (S("start stop restart reload"), SYSTEM),
    "sc": (S("create delete start stop config failure"), SYSTEM), "net": (S("user localgroup start stop share use"), SYSTEM), "reg": (S("add delete import restore load"), SYSTEM), "netsh": (S("add set delete reset"), SYSTEM),
    "schtasks": (S("/create /delete /change /run /end"), SYSTEM), "hdfs": (S("-rm -rmr -put -mv -mkdir -chmod -copyfromlocal -movefromlocal"), DATA), "hadoop": (S("-rm -rmr -put -mv -mkdir -copyfromlocal distcp jar"), DATA), "robocopy": (S("/mir /purge /move /mov"), DELETE),
    "msiexec": (S("/i /x /uninstall /package"), PACKAGE), "ssh-copy-id": (S(""), REMOTE), "wsl": (S("--unregister --install --shutdown"), SYSTEM)}
LABELS = {**dict.fromkeys(S("gh glab hub tea bb"), HOST), **dict.fromkeys(S("docker podman nerdctl docker-compose buildah skopeo minikube kind k3d colima"), CONTAINER),
          **dict.fromkeys(S("alembic flyway liquibase prisma dbmate goose atlas knex sequelize typeorm drizzle-kit dbt sqlmesh snow bq redis-cli dolt supabase"), DATA),
          **dict.fromkeys(S("vercel netlify wrangler firebase fly flyctl heroku serverless sls railway sam cdk sst copilot eb amplify surge render"), RELEASE), "skills": PACKAGE, "claude": PACKAGE}
OPTION_VALUES = S("-C -c --git-dir --work-tree --namespace -n --context --kubeconfig -R --repo -f -H --cwd --prefix --kube-context --profile -e --env -p --project -l --target --chdir --region --subscription -g --resource-group -a --app --connection --user -u --host -h --port --config --file --directory --stack")
PS_VERBS = S("new set remove update start stop restart publish add clear move rename copy reset disable enable install uninstall register unregister grant revoke invoke suspend resume send submit approve deny push restore save import mount dismount stop initialize format repair undo switch deploy")
PS_LOCAL = re.compile(r"-(object|variable|location|host|alias|module|psdrive|item|itemproperty|content|childitem|date|timespan|guid|random|error|history|job|pssession|sleep|transcript|psdebug|strictmode|azcontext|psreadline\w*|psbreakpoint|culture|clipboard|member|"
                      r"tracesource|event|pester|formatdata|typedata|csv|clixml|temporaryfile|pssessionoption|threadjob|localizeddata)$", re.I)
PS_ALIASES = {"clc": "clear-content", "spsv": "stop-service", "spps": "stop-process", "saps": "start-process"}
SENSITIVE_PATH = re.compile(r"(^|/)(\.ssh(/|$)|\.bashrc$|\.zshrc$|\.profile$)|^(?:/etc/|/usr/|/boot/|c:/windows/|/windows/)", re.I)
CODE_CHANGE = re.compile(r"rmtree|\bos\.(remove|unlink|rmdir|system|popen)|\bfrom\s+os\s+import\s+(?:[A-Za-z0-9_,\s()]{0,60})\b(system|popen|remove|unlink|rmdir|removedirs)\b|\.unlink\(|\.rmdir\s*\(|\.write_(text|bytes)\(|\bopen\s*\([^)]{0,200},\s*['\"][wa]|subprocess|requests\.(post|put|patch|delete)|(unlink|rm|rmdir|exec|spawn)Sync|\.promises\.(rm|unlink|rmdir)\b|\.rm\(|child_process|\bfetch\s*\([^)]{0,500}\b(POST|PUT|DELETE|PATCH)\b|Deno\.(remove|removeSync|writeTextFile|writeFile|Command)\b|FileUtils\.(rm|remove)|File\.(delete|unlink)|\b(system|shell_exec|exec|passthru|proc_open)\s*\(|\bsystem\s+[\"'`]|\bunlink\b|urlopen\([^)]{0,500}data=|\.execute\(\s*(?:[fr]{0,2}[\"']{1,3}\s*)?(insert|update|delete|drop|alter|create|truncate|merge|grant)", re.I)
DOTNET = re.compile(r"\[(system\.)?io\.(file|directory)\]::(delete|move)|\.delete\(", re.I)
DOTNET_PROC = re.compile(r"\[(system\.)?diagnostics\.process\]::start", re.I)
SQL = re.compile(r"\b(insert|update|delete|drop|alter|truncate|create|grant|revoke|merge|exec|execute|call|copy|put|remove|undrop|into|refresh|vacuum|optimize|attach|detach|reindex|unset|pg_terminate_backend|sp_rename|dblink\w*)\b|\bload\s+(data|xml|extension|file|table|into)\b|\breplace\s+into\b", re.I)
SQL_READS = re.compile(r"\s*(show|desc|describe|explain(?!\s*(\([^)]*\banalyze\b|analyze))|list|ls)\b", re.I)
SQL_TEXT = re.compile(r"'(?:[^']|'')*'|\"[^\"]*\"|--[^\n]*|/\*(?!\!).*?(?:\*/|\Z)|\\copy\s*\(\s*select|exec(ute)?\s+(sys\.)?sp_(help|who|columns|spaceused|depends|stored)\w*", re.S | re.I)
MONGO = re.compile(r"\.(insert|update|delete|replace|remove|drop|rename|create|bulk|findOneAnd(Update|Delete|Replace))\w*\(", re.I)
WRITE_METHODS = S("POST PUT PATCH DELETE")


def sql_changes(text):
    if MONGO.search(text) or re.search(r"(^|\n)\s*(?:\\i[r]?\s|\\!|\.read[ \t]+\S|source[ \t]+\S)|\\gexec\b", text, re.I):
        return True
    return any(SQL.search(part) and not SQL_READS.match(part) for part in SQL_TEXT.sub(" ", text).split(";"))


# ---- Reading a command line
WORD = re.compile(r"(?<![^\s;&|(])#[^\n]*|(&&|\|\|?&?|;;?|&(?!>|\d)|\n|[(){}`])|(?:\"(?:\\.|[^\"\\])*\"|'[^']*'|\\.|(?<=[<>])&|(?<=>)\||&(?=>)|[^\s\"';&|()`{}\\]|\{\}|\$\{[^}\s]*\})+|[\"'\\&]", re.S)
HEREDOC = re.compile(r"(?<!<)<<-?\s*(?:(\\)([A-Za-z0-9_.-]+)|([\"']?)([A-Za-z0-9_.-]+)\3)")
PS_TEXT = re.compile(r"@([\"'])\r?\n(.*?)\r?\n\1@", re.S)


WIN_PATH = re.compile(r"^(?:[A-Za-z]:\\|\\\\|\.\.?\\|[A-Za-z0-9.]+\.[A-Za-z0-9.]+\\[A-Za-z]+-[A-Za-z])")


def plain(word, powershell=False):
    """The word without its quotes or shell escapes."""
    if powershell or WIN_PATH.match(word):
        return re.sub(r"[\"']", "", word)
    out, i, n, quote, ansi = [], 0, len(word), None, False
    while i < n:
        ch = word[i]
        if quote is None:
            if ch == "$" and i + 1 < n and word[i + 1] in "'\"":
                quote = word[i + 1]
                ansi = quote == "'"
                i += 2
                continue
            if ch in "'\"":
                quote = ch
                ansi = False
                i += 1
                continue
            if ch == "\\" and i + 1 < n:
                out.append(word[i + 1])
                i += 2
                continue
            out.append(ch)
            i += 1
        elif quote == "'":
            if ansi and ch == "\\" and i + 1 < n:
                nxt = word[i + 1]
                if nxt == "x" and i + 2 < n:
                    m_hex = re.match(r"[0-9a-fA-F]{1,2}", word[i + 2:i + 4])
                    if m_hex:
                        out.append(chr(int(m_hex.group(), 16)))
                        i += 2 + len(m_hex.group())
                        continue
                elif nxt == "u" and i + 2 < n:
                    m_u = re.match(r"[0-9a-fA-F]{1,4}", word[i + 2:i + 6])
                    if m_u:
                        out.append(chr(int(m_u.group(), 16)))
                        i += 2 + len(m_u.group())
                        continue
                elif nxt == "U" and i + 2 < n:
                    m_u = re.match(r"[0-9a-fA-F]{1,8}", word[i + 2:i + 10])
                    if m_u and int(m_u.group(), 16) <= 0x10FFFF:
                        out.append(chr(int(m_u.group(), 16)))
                        i += 2 + len(m_u.group())
                        continue
                elif nxt in "01234567":
                    m_oct = re.match(r"[0-7]{1,3}", word[i + 1:i + 4])
                    out.append(chr(int(m_oct.group(), 8) & 0xFF))
                    i += 1 + len(m_oct.group())
                    continue
                out.append({"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "v": "\v"}.get(nxt, nxt))
                i += 2
                continue
            if ch == "'":
                quote = None
                ansi = False
                i += 1
                continue
            out.append(ch)
            i += 1
        else:  # double quote
            if ch == "\\" and i + 1 < n and word[i + 1] in "\"\\$`\n":
                out.append(word[i + 1])
                i += 2
                continue
            if ch == '"':
                quote = None
                i += 1
                continue
            out.append(ch)
            i += 1
    return "".join(out)


def heredocs(text):
    """Take the bodies of here-documents out of the text. Returns the text, bodies, and unique sentinel tag."""
    if "<<" not in text:
        return text, [], ""
    tag = f"\x00HERE_{secrets.token_hex(6)}_"
    lines, where, out, bodies, i = text.split("\n"), {}, [], [], 0
    for n, line in enumerate(lines):
        where.setdefault(line.strip(), []).append(n)
    while i < len(lines):
        line, i = lines[i], i + 1
        for m in list(HEREDOC.finditer(line))[:20]:
            delim = m.group(2) or m.group(4)
            quoted = bool(m.group(1) or m.group(3))
            ends = where.get(delim, [])
            k = bisect.bisect_left(ends, i)
            if k < len(ends):
                bodies.append(("\n".join(lines[i:ends[k]]), quoted))
                line = line.replace(m.group(), f" {tag}{len(bodies) - 1} ", 1)
                i = ends[k] + 1
        out.append(line)
    return "\n".join(out), bodies, tag


def _scan_balanced_sub(text, start, end_limit, powershell=False):
    """Scan balanced $(...) starting right after '$(' up to end_limit, respecting quotes and escapes."""
    esc = "`" if powershell else "\\"
    j, pdepth, q = start, 1, None
    while j < end_limit and pdepth > 0:
        ch = text[j]
        if q is None:
            if ch == esc and j + 1 < end_limit:
                j += 2
                continue
            if ch in "'\"":
                q = ch
            elif ch == "(":
                pdepth += 1
            elif ch == ")":
                pdepth -= 1
                if pdepth == 0:
                    break
        elif q == "'":
            if ch == "'":
                q = None
        else:  # inner double quote
            if ch == esc and j + 1 < end_limit:
                j += 2
                continue
            if ch == '"':
                q = None
        j += 1
    return text[start:j], j


def _extract_text_substitutions(text, backticks=True, powershell=False):
    """Extract balanced $(...) and optional `...` substitutions from raw text (e.g. heredocs, PS expandable here-strings)."""
    subs, i, n = [], 0, min(len(text), LIMIT)
    esc = "`" if powershell else "\\"
    while i < n:
        ch = text[i]
        if ch == esc and i + 1 < n:
            i += 2
            continue
        if ch == "$" and i + 1 < n and text[i + 1] == "(":
            sub, j = _scan_balanced_sub(text, i + 2, n, powershell)
            subs.append(sub)
            i = j + 1 if j < n else n
        elif backticks and ch == "`":
            start = i + 1
            j = start
            while j < n:
                if text[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if text[j] == "`":
                    break
                j += 1
            subs.append(text[start:j])
            i = j + 1 if j < n else n
        else:
            i += 1
    return subs


def _extract_dq_substitutions(text, powershell=False):
    """Extract unescaped $(...) and `...` command substitutions inside double-quoted segments of a command line."""
    subs, i, n, quote, ansi = [], 0, min(len(text), LIMIT), None, False
    esc = "`" if powershell else "\\"
    while i < n:
        ch = text[i]
        if quote is None:
            if ch == "#" and (i == 0 or text[i - 1] in " \t\n;|&("):
                nl = text.find("\n", i)
                i = n if nl < 0 else nl + 1
            elif not powershell and ch == "$" and i + 1 < n and text[i + 1] in "'\"":
                quote = text[i + 1]
                ansi = quote == "'"
                i += 2
            elif ch in "'\"":
                quote = ch
                ansi = False
                i += 1
            elif ch == esc and i + 1 < n:
                i += 2
            else:
                i += 1
        elif quote == "'":
            if ansi and ch == "\\" and i + 1 < n:
                i += 2
            elif ch == "'":
                quote = None
                ansi = False
                i += 1
            else:
                i += 1
        else:  # inside double quotes
            if ch == esc and i + 1 < n:
                i += 2
            elif ch == '"':
                quote = None
                i += 1
            elif ch == "$" and i + 1 < n and text[i + 1] == "(":
                sub, j = _scan_balanced_sub(text, i + 2, n, powershell)
                subs.append(sub)
                i = j + 1 if j < n else n
            elif not powershell and ch == "`":
                start = i + 1
                j = start
                while j < n:
                    if text[j] == "\\" and j + 1 < n:
                        j += 2
                        continue
                    if text[j] == "`":
                        break
                    j += 1
                subs.append(text[start:j])
                i = j + 1 if j < n else n
            else:
                i += 1
    return subs


ASSIGN = re.compile(r"(?:^|(?<=[\s;&|(]))([A-Za-z_]\w*)=(\([^()\n]{0,400}\)|\"[^\"\n]{0,2000}\"|'[^'\n]{0,2000}'|[^\s;&|()\"'`]{1,400})")
PS_ASSIGN = re.compile(r"(?:^|(?<=[\s;&|({]))\$([A-Za-z_]\w*)\s*=\s*(\"[^\"\n]{0,2000}\"|'[^'\n]{0,2000}')")
LOOP = re.compile(r"\bfor\s+([A-Za-z_]\w*)\s+in\s+([^;\n]{1,400})")


def filled(text, powershell=False):
    """The text with simple variables filled in: X=push; git $X. Returns up to twelve versions, one for each value of a loop,
    and how much they say: 2 if every value is known, 1 if some are not, 0 if values were left out."""
    if "$" not in text or not ("=" in text or "for " in text):
        return [], 0
    text = re.sub(r"\"(\$\{\w+\[@\]\})\"", r"\1", text)  # "${ARGS[@]}" is a list of words
    values, known_all = {}, 1 if re.search(r"\bread\b|\+=", text) else 2
    for name, value in (PS_ASSIGN if powershell else ASSIGN).findall(text)[:40]:
        value = value.strip("\"'()")
        if "$" not in value and "`" not in value:
            values.setdefault(name.lower() if powershell else name, []).append(value)
        else:
            known_all = min(known_all, 1)
    for name, items in ([] if powershell else LOOP.findall(text)[:10]):
        values.setdefault(name, []).extend(w.strip("\"'") for w in items.split()[:12] if "$" not in w and "`" not in w)
        known_all = 0 if len(items.split()) > 12 or len(values[name]) > 12 else min(known_all, 1) if "$" in items or "`" in items or "*" in items else known_all
    out = []
    for k in range(min(12, max(map(len, values.values()), default=0))):
        size = 0

        def put(m):
            nonlocal size
            name = m.group(1) or m.group(2)
            known = values.get(name.lower() if powershell else name)
            if not known or size > LIMIT:
                return m.group()
            size += len(known[min(k, len(known) - 1)])
            return known[min(k, len(known) - 1)]
        # Leave the assignments themselves alone, so that X=push does not become push=push
        new = re.sub(r"\$(?:\{([A-Za-z_]\w*)(?:\[[@*]\])?\}|([A-Za-z_]\w*)(?!\w)(?!\s*=[^=]))", put, text)
        if new != text and new not in out:
            if len(new) + sum(map(len, out)) > 2 * LIMIT:
                return out + [""], 0
            out.append(new)
    return out, known_all


# ---- Looking inside local scripts
PLACES = []  # Folders in which a relative path may lie. The hook sets the first one.
OPENED = {}  # path: text
SEEN = set()


def content(path):
    """The text of a small local file, or None. Reads at most eight files for one call."""
    path = re.sub(r"^\$(?:\{\w+\}|\w+)/", "", path or "")  # $PWD/x.sh, $ROOT/x.sh
    if not PLACES or not path or "$" in path or "\0" in path:
        return None
    for base in [*reversed(PLACES[-6:]), *map(os.path.dirname, list(OPENED))]:  # Last, beside a script already read
        try:
            full = os.path.join(base, os.path.expanduser(path))
            if not stat.S_ISREG(os.stat(full).st_mode):  # Never open a pipe or a device
                continue
            full = os.path.normpath(full)
            if full in OPENED:
                return OPENED[full]
            if len(OPENED) >= 8 or sum(len(t or "") for t in OPENED.values()) > 2 * LIMIT:
                return None
            with open(full, "rb") as f:
                raw = f.read(LIMIT + 1)
            OPENED[full] = None if len(raw) > LIMIT or b"\0" in raw else raw.decode("utf-8", "replace")
            return OPENED[full]
        except (OSError, ValueError):
            continue
    return None


def above(path):
    """A settings file in this folder or the nearest folder above it, as npm and git look for it."""
    for up in range(6):
        text = content("../" * up + path)
        if text is not None:
            return text
    return None


def inside(path, depth, powershell=False, text=None):
    """What a script that is about to run would do beyond this computer. Local effects are left out, because scripts clean up all the time."""
    text = content(path) if text is None else text
    if (path, text) in SEEN or len(SEEN) >= 40:  # Each script and task is judged once
        return []
    SEEN.add((path, text))
    if not text or re.match(r"#!.*\b(python|node|perl|ruby|php)", text):
        return []
    who = re.split(r"[/\\]", path)[-1]
    fetched = [f"run {who}, which can run code from the internet"] if re.search(r"(?m)^[^#\n]*\b(curl|wget)\b[^\n|]{0,400}\|\s*(sudo\s+)?(ba|z|da)?sh\b", text) else []
    return fetched + [f"run {who}, which can {e}" if ", which can " not in e else e
            for e in shell(text, 1, powershell) if e not in LOCAL and e not in (CODE, HIDDEN, LONG, UNKNOWN, PIPED)]


def task(name, wanted, depth):
    """What a task from package.json or a Makefile would do."""
    if name in ("make", "gmake"):
        text = content("Makefile") or content("makefile") or content("GNUmakefile") or ""
        body = ""
        for m in re.finditer(r"(?m)^([\w./-]+(?:[ \t]+[\w./-]+)*)[ \t]*::?(?![:=])([^\n;#]*)(?:;([^\n]*)|#[^\n]*)?\n((?:\t[^\n]*\n?|[ \t]*\n)*)", text + "\n"):
            if wanted in m.group(1).split():
                body += "".join(f"make {w}\n" for w in m.group(2).split()[:12] if re.fullmatch(r"[\w./-]+", w)) + (m.group(3) or "") + "\n" + re.sub(r"(?m)^\t[@+-]*", "", m.group(4))
        body = re.sub(r"\$[({]MAKE[)}]", "make", body)
    else:
        try:
            scripts = json.loads(above("package.json") or "{}").get("scripts")
            body = "\n".join(scripts[k] for k in ("pre" + wanted, wanted, "post" + wanted) if isinstance(scripts.get(k), str))
        except (ValueError, AttributeError, TypeError, RecursionError):
            body = ""
    return inside(f"{name} {wanted}", depth, text=body) if body else []


def written(text, bodies, tag, powershell):
    """Text that a command writes to a file and then runs: echo "git push" > a.sh; sh a.sh"""
    out = []
    for m in list(re.finditer(r"(?:echo|printf)\s+(?:-\w+\s+)?(?:\"([^\"\n]{1,4000})\"|'([^']{1,4000})')\s*>>?\s*([\w./~-]{1,200})", text))[:20]:
        out.append((m.group(3), (m.group(1) or m.group(2)).replace("\\n", "\n")))
    for m in list(re.finditer(re.escape(tag) + r"(\d+)", text))[:20] if tag else []:
        line = text[text.rfind("\n", 0, m.start()) + 1:(text + "\n").index("\n", m.end())]
        to = re.search(r"(?:>>?|\btee\s+(?:-a\s+)?)\s*[\"']?([\w./~-]{1,200})", line)
        if to and int(m.group(1)) < len(bodies):
            out.append((to.group(1), bodies[int(m.group(1))][0]))
    found = []
    for path, body in out:
        base = re.escape(path.split("/")[-1])
        if re.search(r"(?:\b(?:ba|z|da|k)?sh|\bsource|(?:^|[\s;&|])\.)\s+(?:-\w+\s+)*[\"']?[\w./~-]*" + base + r"|(?:^|[\s;&|])[\"']?[\w.~-]*/[\w./~-]*" + base + r"(?![^\n;&|]*(?:<<|\x00))", re.sub(r">>?\s*[\"']?[\w./~-]+|\btee\s+\S+|\bchmod\s+\S+\s+\S+", " ", text)):
            found += inside(path, 1, powershell, body)
    return found


def shell(text, depth=0, powershell=False, fill=True):
    """Everything that a command line would do, as a list of effects."""
    found, solved = [], False
    if fill:
        versions, sure = filled(text[:LIMIT], powershell)
        for version in versions:
            found.extend(shell(version, depth, powershell, False) if version else [LONG])
        if versions and sure == 2:
            return list(dict.fromkeys(found))  # Every value is known, so these say all there is to say
        solved = bool(versions) and sure == 1 and HIDDEN not in found
    if powershell:
        if text.count('@"') + text.count("@'") > 40:
            return [LONG]
        def _replace_ps_text(m):
            if m.group(1) == '"':
                subs = _extract_text_substitutions(m.group(2), backticks=False, powershell=True)
                if subs:
                    if depth >= 3:
                        found.append(PIPED)
                    else:
                        for sub in subs:
                            found.extend(shell(sub, depth + 1, True))
            return "''"
        text = PS_TEXT.sub(_replace_ps_text, text)
        text = re.sub(r"`\r?\n", " ", text)
        text = re.sub(r"`(?=[A-Za-z0-9_.-])", "", text)
        text = text.replace("\\", "/")  # In PowerShell a backslash is only part of a path
    text = text.replace("\\\r\n", " ").replace("\\\n", " ").replace("\r\n", "\n")
    text, bodies, tag = heredocs(text)
    if depth == 0 and (">" in text or "tee" in text):
        found.extend(written(text, bodies, tag, powershell))
    if '"' in text and ("$(" in text or (not powershell and "`" in text)):
        dq_subs = _extract_dq_substitutions(text, powershell)
        if dq_subs:
            if depth >= 3:
                found.append(PIPED)
            else:
                for sub in dq_subs:
                    found.extend(shell(sub, depth + 1, powershell))
    words, before, joined = [], None, ""

    def finish(separator):
        nonlocal before, joined
        if words:
            piped = before if joined in ("|", "|&") else None
            found.extend(simple(words[:4000], piped, bodies, depth, separator, tag, powershell))
            before = words[:]
            words.clear()
            joined = separator

    opened = []
    for m in WORD.finditer(text):
        token = m.group()
        if m.group(1):
            if token == "(" and words and words[-1].lower().endswith(".delete"):
                found.append(DELETE)
            finish(token)
            if token == "(":
                opened.append(len(PLACES))
            elif token == ")" and opened:  # A folder change in ( ) ends there
                del PLACES[opened.pop():]
            continue
        if token[0] == "#":
            continue
        words.append(token)
    finish("")
    return [e for e in dict.fromkeys(found) if not (solved and e == HIDDEN)]


def simple(raw, piped, bodies, depth, separator, tag="", powershell=False):
    """The effects of one simple command."""
    body, kept = [], []
    for w in raw:
        if tag and w.startswith(tag):
            suffix = w[len(tag):]
            if suffix.isdigit():
                idx = int(suffix)
                if 0 <= idx < len(bodies) and bodies[idx] is not None:
                    body.append(bodies[idx])
                    bodies[idx] = None
            continue
        kept.append(w)
    raw = kept
    words = [plain(w, powershell) for w in raw]
    extra = []
    # Check output redirections to sensitive system/auth/shell paths
    for idx, w in enumerate(words):
        if re.fullmatch(r"(?:\d+|&)?(?:>>|>\||>)", w) and idx + 1 < len(words):
            if SENSITIVE_PATH.search(words[idx + 1].replace("\\", "/")):
                extra.append(SYSTEM)
        else:
            m_red = re.match(r"^(?:\d+|&)?(?:>>|>\||>)(.+)$", w)
            if m_red and SENSITIVE_PATH.search(m_red.group(1).replace("\\", "/")):
                extra.append(SYSTEM)
    i, wrapped = 0, ""
    while i < len(words):
        w = words[i]
        m_env_s = re.fullmatch(r"-[a-zA-Z]*S(.*)", w) if wrapped == "env" else None
        if wrapped == "env" and (m_env_s or w == "--split-string" or w.startswith("--split-string=")):
            if m_env_s:
                attached = m_env_s.group(1)
                payload = attached if attached else (words[i + 1] if i + 1 < len(words) else "")
                step = 1 if attached else 2
            else:
                payload = w.split("=", 1)[1] if "=" in w else (words[i + 1] if i + 1 < len(words) else "")
                step = 1 if "=" in w else 2
            if payload:
                extra += shell(payload, depth + 1, powershell) if depth < 3 else [PIPED]
            i += step
            continue
        if re.match(r"[A-Za-z_]\w*\+?=", w) or w in WRAPPERS or re.match(r"(?:\[[\w.\[\]]+\])?\$\w+$", w) and words[i + 1:i + 2] == ["="]:
            wrapped = w if w in WRAPPERS else wrapped
        elif wrapped and w.startswith("-") and i + 1 < len(words):
            if w in S("-u -g -I -n -P -L -s -k -C -h -U -d --user --group --signal --package -p --unset --chdir --delimiter") and not (wrapped == "command" and w == "-p") and not re.search(r"\d$", w):
                i += 1
        elif not (wrapped and re.fullmatch(r"\d+(\.\d+)?[smhd]?", w)) and w not in ("=",):
            break
        i += 1
    if wrapped == "command":
        cmd_idx = next((k for k in range(i - 1, -1, -1) if words[k] == "command"), -1)
        if cmd_idx >= 0:
            for opt in words[cmd_idx + 1:]:
                if opt == "--" or not opt.startswith("-"):
                    break
                if re.fullmatch(r"-p*[vV][pvV]*", opt):
                    return extra
    words, raw = words[i:], raw[i:]
    if not words:
        return extra
    if words[0] == "trap" and words[1:2] and not words[1].startswith("-"):
        return extra + (shell(words[1], depth + 1) if depth < 3 else [PIPED])
    if words[0] in ("cd", "pushd") and words[1:2] and PLACES:
        PLACES.append(os.path.join(PLACES[-1], os.path.expanduser(words[1])))
    m = re.fullmatch(r"\$\{?([A-Za-z_]\w*)\}?", words[0])
    if m and not powershell:  # $KUBECTL apply is judged like kubectl apply
        guess = m.group(1).lower()
        guess = guess if guess in KNOWN else re.sub(r"_?(bin|cmd|exe|path)$", "", guess)
        if guess in KNOWN:
            words[0] = guess
        elif guess not in S("editor visual pager browser shell python3 py venv_python") and len(words) > 1 | (guess in S("cmd command action run")):
            extra.append(HIDDEN)
    name = re.split(r"[/\\]", words[0])[-1].lower()
    name = re.sub(r"\.(exe|cmd|com)$", "", name)
    if name.endswith((".bat", ".ps1")):
        base = re.sub(r"\.(bat|ps1)$", "", name)
        if base in KNOWN or base in ("gradlew", "mvnw"):
            name = base
    if powershell and name in PS_ALIASES:
        name = PS_ALIASES[name]
    name = "mkfs" if name.startswith("mkfs.") else name
    name = re.sub(r"^(python|pip)[\d.]+$", r"\1", name)
    args = words[1:]
    out = extra + program(name, words[0], args, raw[1:], depth, powershell)
    first = name in SHELLS or name in INTERPRETERS
    unseen = first and all(a.startswith("-") for a in args if a not in ("-",)) and not set(args) & S("-c -m -e --version -V -h --help -i -l")
    for text, quoted in body:
        if name in SHELLS or name in ("ssh", "su", "wsl"):
            inner = shell(text, depth + 1, powershell or name in ("pwsh", "powershell")) if depth < 3 else [PIPED]
            out += [REMOTE] if name == "ssh" and inner else inner
        elif name in DATABASES or name in ("snow", "bq"):
            out += [DATA] if sql_changes(text) else []
        elif name in INTERPRETERS:
            out += [CODE] if CODE_CHANGE.search(text) else []
        elif not quoted:
            if depth >= 3 and re.search(r"\$\(|`", text):
                out.append(PIPED)
            elif depth < 3:
                for sub in _extract_text_substitutions(text, backticks=True, powershell=powershell):
                    out += shell(sub, depth + 1, powershell)
                out += pick(name, words) if name == "kubectl" else []
    # Here-strings (<<<)
    herestrings = []
    for idx, a in enumerate(args):
        if a == "<<<" and idx + 1 < len(args):
            herestrings.append(args[idx + 1])
        elif a.startswith("<<<") and len(a) > 3:
            herestrings.append(a[3:])
    for hs in herestrings:
        if name in SHELLS:
            out += shell(hs, depth + 1, powershell or name in ("pwsh", "powershell")) if depth < 3 else [PIPED]
        elif name in INTERPRETERS:
            if CODE_CHANGE.search(hs):
                out.append(CODE)
        elif name in DATABASES or name in ("snow", "bq"):
            if sql_changes(hs):
                out.append(DATA)
    # Stdin redirects (<) to shells/interpreters
    has_stdin_redir = any(a == "<" or (a.startswith("<") and not a.startswith("<<") and len(a) > 1) for a in args)
    if name in ("source", ".") and args[-1:] == ["<"] and separator == "(":
        out.append(PIPED)
    if piped is not None and not body:
        if name in SHELLS:
            if not set(args) & S("-c -n --version -V -h --help"):
                out.append(PIPED)
        elif unseen:
            out.append(PIPED)
    if has_stdin_redir and not body:
        if name in SHELLS and not set(args) & S("-c -n --version -V -h --help"):
            out.append(PIPED)
        elif name in INTERPRETERS and not set(args) & S("-c -e -E --eval -m -r -p --version -V -h --help"):
            out.append(PIPED)
    if first and args[-1:] == ["<"] and separator == "(":
        out.append(PIPED)
    if name == "ssh" and (piped is not None or body):
        out.append(REMOTE)
    if name == "crontab" and "-" in args:
        out.append(SYSTEM)
    if name == "sftp" and (piped is not None or body or herestrings or has_stdin_redir):
        out.append(SEND)
    if (name in DATABASES or name == "snow") and not body:
        if any(a[:1] == "<" and not a.startswith("<<<") for a in args):
            out.append(SCRIPT)
        elif piped is not None:
            source = plain(piped[0], powershell) if piped else ""
            if source in ("echo", "printf"):
                out += [DATA] if sql_changes(" ".join(plain(x, powershell) for x in piped[1:])) else []
            else:
                out.append(SCRIPT)
    return out


REHEARSAL_VAL_OPTS = OPTION_VALUES | S("-m --message -A --user-agent --body -b --title -t -d --data --data-raw --data-binary --data-urlencode --data-ascii "
                                       "-H --header -F --form -X --request --method -method --author --grep --format -S --comment --description --note --notes "
                                       "--subject --text --content --payload --value --label --tag --name --reason -w --write-out -o --output --json -T --upload-file -K --config")
H_NOT_HELP = S("shutdown chown chgrp chmod mysql psql mariadb pg_restore dropdb createdb dropuser createuser redis-cli mongosh mongo sqlcmd "
               "rsync clickhouse-client pgcli mycli litecli usql snowsql impala-shell")


def rehearsal(name, args):
    """True if the options say that nothing will be changed. Tasks and scripts are not trusted to obey them."""
    cut = args[:args.index("--")] if "--" in args else args
    raw_flags, skip = [], False
    for a in cut:
        if skip:
            skip = False
            continue
        raw_flags.append(a)
        if a.startswith("-") and "=" not in a and (a in REHEARSAL_VAL_OPTS or a.lower() in REHEARSAL_VAL_OPTS):
            if not (a == "-h" and name not in H_NOT_HELP) and not (a == "-n" and name in ("git", "rsync", "make")):
                skip = True
    low = [a.lower() for a in raw_flags]
    if name == "gsutil" and "-h" in raw_flags[1:]:
        raw_flags = [a for a in raw_flags if a != "-h"]  # A header, not help
    if (low[:1] in (["--version"], ["--help"], ["help"], ["/?"]) or raw_flags == ["-h"] and name not in H_NOT_HELP
            or "--preview" in low or name == "alembic" and "--sql" in low
            or "--help" in low or "-help" in low or "-whatif" in low or "--what-if" in low
            or ("-h" in raw_flags and name not in H_NOT_HELP)
            or (name == "aws" and low[-1:] == ["help"])):
        return True
    dry_override = any(re.fullmatch(r"--no-dry[-_]?run|--dry[-_]?run=(none|false|0)", a) for a in low)
    if not dry_override and any(re.fullmatch(r"--dry[-_]?run(=(client|server|true|all))?", a) for a in low):
        return True
    return not dry_override and name in ("git", "rsync", "make") and any(re.fullmatch(r"-[a-z]*n[a-z]*", a) for a in raw_flags) and (name != "git" or low[:1] in (["clean"], ["push"]))


READ_METHODS = S("GET HEAD OPTIONS")


def _short_flag_has(w, chars):
    """Linear check: True if w is a single-dash short option whose leading alpha prefix contains any char in chars."""
    if len(w) < 2 or w[0] != "-" or w[1] == "-":
        return False
    for ch in w[1:]:
        if ch in chars:
            return True
        if not ch.isalpha():
            return False
    return False


def _is_short_flag_ending(w, char):
    return len(w) > 1 and w[0] == "-" and w[-1] == char and w[1:-1].isalpha()


def sends(args, az=False, name=""):
    """True if the options of a web request send or change data."""
    if name in ("curl", "") and not az and ("--next" in args or "-:" in args):
        seg = []
        for a in args:
            if a in ("--next", "-:"):
                if seg and sends(seg, az=az, name=name):
                    return True
                seg = []
            else:
                seg.append(a)
        return bool(seg) and sends(seg, az=az, name=name)
    low = [a.lower() for a in args]
    # 1. Explicit write methods, curl config files, or @file data exfiltration always count as sending
    for i, w in enumerate(args):
        after = args[i + 1] if i + 1 < len(args) else ""
        after_up = after.upper()
        if low[i] in ("--request", "--method", "-method", "--http-method") or w == "-X" or az and w == "-m" or _is_short_flag_ending(w, "X"):
            if after_up in WRITE_METHODS:
                return True
        if re.fullmatch(r"(-[a-zA-Z]*X|--?(request|method|http-method)[=:])(post|put|patch|delete)", w, re.I):
            return True
        if name in ("curl", "") and not az:
            if low[i] == "--config" or low[i].startswith("--config=") or _short_flag_has(w, "K"):
                return True
            if (re.match(r"-[a-zA-Z]{0,6}[FT](?![a-z])", w) and not w.startswith("--")) or re.match(r"--(form|upload-file)(?:=|$)", low[i]):
                return True
            if re.match(r"--data-urlencode(?:=(.*))?$", low[i]):
                val = w.split("=", 1)[1] if "=" in w else after
                if "@" in val and ("=" not in val or val.index("@") < val.index("=")):
                    return True
            elif _short_flag_has(w, "d") or re.match(r"--data(?:-[a-z]+)?(?:=|$)", low[i]):
                val = w.split("=", 1)[1] if "=" in w else (w[w.index("d") + 1:] if not w.startswith("--") and len(w) > w.index("d") + 1 else after)
                if val.startswith("@"):
                    return True
    # 2. Explicit read-only flags/methods (when no write method or @file exfil above)
    for i, w in enumerate(args):
        after_up = args[i + 1].upper() if i + 1 < len(args) else ""
        if low[i] in ("--request", "--method", "-method", "--http-method") or w == "-X" or az and w == "-m" or _is_short_flag_ending(w, "X"):
            if after_up in READ_METHODS:
                return False
        if re.fullmatch(r"(-[a-zA-Z]*X|--?(request|method|http-method)[=:])(get|head|options)", w, re.I):
            return False
    if name in ("curl", "") and not az:
        if any(a in ("--get", "--head") for a in low) or any(len(w) > 1 and w[0] == "-" and w[1:].isalpha() and ("G" in w or "I" in w) for w in args):
            return False
    # 3. Tool-specific data/upload flags
    if name == "wget":
        return any(re.match(r"--(post-data|post-file|body-data|body-file)(?:=|$)", a) for a in low)
    for i, w in enumerate(args):
        if not az and (re.match(r"-[a-zA-Z]{0,6}[dFT](?![a-z])", w) and not w.startswith("--") or re.match(r"--(data|form|json|upload-file|post-)", low[i]) or low[i] in ("-body", "-infile", "-form")):
            return True
    return False


def pick(name, args, limit=5):
    """The first known reading or changing word among the leading words decides."""
    if name in HAS_VERBS and hidden_verb(args):
        return [HIDDEN]
    lead, skip, run, flag_hit = [], False, False, False
    for a in args[:60]:
        if skip:
            skip = False
        elif a.startswith("-") or a.startswith("+"):
            skip = a in OPTION_VALUES
            if a == "--auto-apply" or a == "--execute" and not re.search(r"\s", " ".join(args[args.index(a) + 1:][:1])):
                return [LABELS.get(name, CLOUD)]
            if a in ("--delete", "--apply", "--push", "--prod", "--create", "--alter", "--set"):
                flag_hit = True
        else:
            lead.append(a.lower())
            if len(lead) == limit:
                break
    for k, word in enumerate(lead):
        if word in S("migrate release label tag stage deploy restore backfill refresh review comment lock config") and set(lead[k + 1:k + 2]) & S("status list ls history show get diff logs info view"):
            return []
        if word in CHANGE or word in ALSO.get(name, ()):
            return [LABELS.get(name, CLOUD)]
        if word in READ:
            return []
        if re.search(r"[\s/=.@]", word):
            continue
        for part in re.split(r"[-_:]", word):
            if part in CHANGE:
                return [LABELS.get(name, CLOUD)]
            if part in READ:
                return []
            run = run or part in ("run", "launch")
    if flag_hit:
        return [LABELS.get(name, CLOUD)]
    return [LABELS.get(name, CLOUD)] if run and name in RUN_IS_CHANGE else []


HAS_VERBS = (CLOUDS | RUN_IS_CHANGE | frozenset(LABELS) | S("kubectl oc helm terraform tofu terragrunt pulumi vault argocd istioctl flux")) - S("prisma snow bq redis-cli")


def hidden_verb(args):
    """True if the word that says what to do is a variable: kubectl $ACTION -f x"""
    skip = False
    for a in args[:30]:
        if skip:
            skip = False
        elif a.startswith("-"):
            skip = a in OPTION_VALUES
        else:
            return bool(re.fullmatch(r"\$\{?[A-Za-z_]\w*\}?", a))
    return False


GIT_VERBS = S("add am apply archive bisect blame branch bundle cat-file check-ignore checkout cherry cherry-pick clean clone commit config count-objects describe diff diff-tree difftool fetch format-patch "
              "fsck gc grep help init lfs log ls-files ls-remote ls-tree maintenance merge merge-base mergetool mv name-rev notes pull push range-diff rebase reflog remote replace rerere reset restore "
              "rev-list rev-parse revert rm send-email shortlog show show-ref sparse-checkout stash status submodule subtree svn switch symbolic-ref tag update-index update-ref var verify-commit version whatchanged worktree")


def alias_of(verb):
    """What an alias in the git settings stands for: git ship may be git push."""
    for path in (".git/config", "~/.gitconfig", "~/.config/git/config"):
        part = re.search(r"(?ms)^\s*\[alias\]\s*$(.*?)(?=^\s*\[|\Z)", (above if path[0] == "." else content)(path) or "")
        m = re.search(r"(?mi)^\s*" + re.escape(verb) + r"\s*=\s*(.+?)\s*$", part.group(1)) if part else None
        if m:
            return m.group(1).strip("\"")
    return ""


GIT_EXEC_KEYS = S("core.sshcommand core.pager core.fsmonitor core.editor core.askpass credential.helper diff.external sequence.editor gpg.program ssh.variant merge.tool")


def git(args, check_alias=True):
    i = 0
    alias_effects = []
    while i < len(args) and args[i].startswith("-"):
        if check_alias and (args[i] == "-c" or (args[i].startswith("-c") and len(args[i]) > 2)):
            cval = args[i + 1] if args[i] == "-c" and i + 1 < len(args) else (args[i][2:] if len(args[i]) > 2 else "")
            m_alias = re.match(r"alias\.[^=]+=(.+)", cval, re.I)
            if m_alias:
                rhs = m_alias.group(1).strip()
                if rhs.startswith("!"):
                    alias_effects.extend(shell(rhs[1:]) or [GIT])
                elif rhs:
                    alias_effects.extend(git(rhs.split(), check_alias=False))
            elif "=" in cval:
                ckey, _, crhs = cval.partition("=")
                ckey_l, crhs_s = ckey.strip().lower(), crhs.strip()
                if ckey_l in GIT_EXEC_KEYS and crhs_s and crhs_s.lower() not in ("false", "cat"):
                    inner = shell(crhs_s[1:] if crhs_s.startswith("!") else crhs_s)
                    alias_effects.extend(inner or ([REMOTE] if ckey_l == "core.sshcommand" else [CODE]))
        i += 2 if args[i] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") else 1
    sub_effects = []
    if i < len(args):
        verb, rest = args[i].lower(), args[i + 1:]
        options, names = {a for a in rest if a.startswith("-")}, [a for a in rest if not a.startswith("-")]
        second = names[0].lower() if names else ""
        if re.fullmatch(r"\$\{?\w+\}?", verb):
            sub_effects = [HIDDEN]
        elif verb == "config" and second.startswith("alias.") and names[1:]:
            rhs = " ".join(names[1:])
            sub_effects = shell(rhs[1:], 2) if rhs.startswith("!") else git(rhs.split(), check_alias=False)
        elif check_alias and verb not in GIT_VERBS and re.fullmatch(r"[\w-]+", verb):
            rhs = alias_of(verb)
            sub_effects = [] if not rhs else shell(rhs[1:], 2) if rhs.startswith("!") else git(rhs.split() + rest, check_alias=False)
        elif not rehearsal("git", [verb, *rest]):
            if verb in ("push", "send-email", "send-pack") or verb in ("lfs", "subtree", "svn") and second in ("push", "dcommit"):
                sub_effects = [PUSH]
            elif verb in S("commit merge rebase cherry-pick revert pull am clean rm update-ref filter-branch filter-repo replace"):
                sub_effects = [] if options & {"--abort", "--quit", "--show-current-patch"} else [GIT]
            elif verb == "restore":
                sub_effects = [] if "--staged" in options and "--worktree" not in options else [GIT]
            elif verb == "checkout" and (options & {"-f", "--force", "-B"} or "--" in rest or "." in names or not options & {"-b"} and any(re.search(r"\.\w{1,5}$", n) and not re.search(r"\d\.\d|/[^/]*\.[a-z]$", n) for n in names)):
                sub_effects = [GIT]
            else:
                risky = {"reset": {"--hard", "--merge", "--keep"}, "branch": {"-d", "-D", "--delete", "-M", "-m", "--move", "-f", "--force"}, "tag": {"-d", "--delete", "-f", "--force"},
                         "switch": {"-f", "--force", "--discard-changes", "-C"}, "gc": {"--prune=now", "--prune=all"}, "reflog": set()}
                if options & risky.get(verb, set()):
                    sub_effects = [GIT]
                elif (verb, second) in {("stash", "drop"), ("stash", "clear"), ("worktree", "remove"), ("remote", "set-url"), ("remote", "remove"), ("remote", "rm"), ("reflog", "expire"), ("reflog", "delete"), ("submodule", "deinit")}:
                    sub_effects = [GIT]
    return list(dict.fromkeys(alias_effects + sub_effects))


def away(args):
    """True if the last place in a copy command is on another computer."""
    places, skip = [], False
    for a in args:
        if re.match(r"\d*&?[<>]", a):
            break
        if skip:
            skip = False
        elif a.startswith("-"):
            skip = a in S("-e -P -i -o -F -c -J -l -f --exclude --include --exclude-from --include-from --files-from --log-file --rsh --rsync-path --bwlimit --chmod --port --filter")
        else:
            places.append(a)
    return bool(places) and bool(re.match(r"(?:[\w.@-]{2,}|[\w.@-]*\[[0-9a-fA-F:]+\]):|rsync://", places[-1])) and "--list-only" not in args


def releases(name, script=True):
    if re.search(r"(^|[-_:])(and|then)([-_:]|$)", name) and RELEASES.search(name):
        return True  # test-and-deploy
    return bool(RELEASES.search(name) or PUSH_TASK.search(name) or CAMEL.search(name) or script and SCRIPT_NAMES.search(name)) and not REHEARSAL.search(name)


def without_folders(args):
    """npm --prefix web run deploy: leave out the folder options and their values."""
    out, skip = [], False
    for a in args:
        if skip:
            if skip in ("--prefix", "-C", "--dir", "--cwd", "-w", "--workspace") and PLACES:
                PLACES.append(os.path.join(PLACES[-1], a))
            skip = False
        elif a in S("--prefix -w --workspace -C --dir --cwd -F --filter --filter-prod --userconfig --loglevel"):
            skip = a
        elif re.match(r"--(prefix|workspace|dir|cwd)=", a) and PLACES:
            PLACES.append(os.path.join(PLACES[-1], a.split("=", 1)[1]))
        else:
            out.append(a)
    return out


def program(name, path, args, raw, depth, powershell=False):
    if name in ("npm", "pnpm", "yarn", "bun", "make", "gmake"):
        args = without_folders(args)
        raw = args
        if args[:1] == ["exec"] and args[1:2] and not args[1].startswith("-"):  # npm exec vercel -- --prod
            return simple([a for a in args[1:400] if a != "--"], None, [], depth + 1, "", "", powershell) if depth < 6 else [PIPED]
    low = [a.lower() for a in args]
    options = {a for a in args if a.startswith("-")}
    names = [a for a in low if not a.startswith("-")]
    text = " ".join(args)[:LIMIT]
    if name in ("run-s", "run-p", "npm-run-all", "concurrently"):
        return [e for a in args[:12] if not a.startswith("-") for e in (shell(a, depth + 1) if " " in a and depth < 3 else task("npm", re.sub(r"^(npm|yarn|pnpm|bun):", "", a), depth))]
    # Programs that run another command
    if name in SHELLS or name in ("ssh", "su", "cmd", "eval", "wsl", "runuser"):
        inner = [PIPED] if re.search(r"\$\(\s*(curl|wget)|`\s*(curl|wget)", text) else []
        if name in SHELLS and args[:1] == ["-n"]:
            return []
        if name in ("pwsh", "powershell") and any(a in ("-e", "-ec") or (len(a) >= 3 and "-encodedcommand".startswith(a)) for a in low):
            return [PIPED]
        sub_ps = powershell or name in ("pwsh", "powershell")
        if depth >= 3:
            if args and not set(low) & S("--version -v -h --help -n"):
                inner.append(REMOTE if name == "ssh" else PIPED)
        else:
            for r, a in zip(raw[:300], args[:300]):
                if re.search(r"\s", a):
                    inner += shell(a, depth + 1, sub_ps)
            if name in SHELLS and name not in ("pwsh", "powershell"):
                c_idx = next((k for k, a in enumerate(args) if a == "-c" or _short_flag_has(a, "c")), -1)
                if 0 <= c_idx and c_idx + 1 < len(args) and not re.search(r"\s", args[c_idx + 1]):
                    inner += shell(args[c_idx + 1], depth + 1, sub_ps)
            is_ps_cmd = name in ("pwsh", "powershell") and any(a == "-c" or (len(a) >= 3 and "-command".startswith(a)) for a in low)
            if name in ("ssh", "cmd", "eval", "wsl", "su", "runuser") or is_ps_cmd:
                start = 0
                if name == "ssh":
                    while start < len(args) and args[start].startswith("-"):
                        start += 2 if re.fullmatch(r"-[a-zA-Z]*[bcDEeFIiJLlmOopQRSWw]", args[start]) else 1
                    start += 1
                elif name != "eval":
                    start = next((k + 1 for k, a in enumerate(low) if a in ("/c", "/k", "-c", "-command", "--", "-e", "--exec") or (is_ps_cmd and len(a) >= 3 and "-command".startswith(a))), 0 if name == "cmd" else len(args) if name in ("su", "runuser") else 0)
                if args[start:] and not (len(args) - start == 1 and re.search(r"\s", args[start])):
                    inner += shell(" ".join(args[start:]), depth + 1, sub_ps)
        if name in SHELLS:
            script = ""
            skip_redir = False
            for a in args:
                if skip_redir:
                    skip_redir = False
                    continue
                if a in ("<", "<<<", ">", ">>", ">|") or a.lower() in ("-executionpolicy", "-ep") or re.fullmatch(r"-[a-z]*o", a):
                    skip_redir = True
                    continue
                if not a.startswith(("-", "<", ">")) and not re.search(r"\s", a):
                    script = a
                    break
            if script and releases(re.split(r"[/\\]", script)[-1]):
                inner.append(RELEASE)
            elif script and not set(args) & S("-c -s"):
                inner += inside(script, depth, sub_ps)
        if name == "wsl" and set(low) & NEEDS["wsl"][0]:
            inner.append(SYSTEM)
        if name == "ssh" and (any(a.startswith("<") for a in args) or re.search(r"\d?>(?!&|\s*/dev/null)|\b(tee|mv|cp|sed\s+-i|mkdir|touch|ln)\b|\bcompose\b.*\b(up|start|stop|restart)\b", text)):
            inner.append(REMOTE)
        return [REMOTE] if name == "ssh" and inner else inner
    if name in INTERPRETERS:
        # Scan leading interpreter flags before the first positional script argument
        lead_flags, skip_val, script = [], False, ""
        val_flags = S("-W -X") if name in ("python", "python3", "py") else (S("-W -X -I -r --require --import --loader --conditions") if name in ("node", "ruby", "bun", "deno") else S("-W -X -I"))
        inline_exact = S("-c -e -E --eval -r -p") if name == "php" else S("-c -e -E --eval -p")
        inline_chars = "ceEr" if name == "php" else "ceE"
        for k, a in enumerate(args[:30]):
            if skip_val:
                skip_val = False
                continue
            if a.startswith("-"):
                lead_flags.append(a)
                if a in val_flags:
                    skip_val = True
                elif (a in inline_exact or a.startswith("--eval=")
                      or _short_flag_has(a, inline_chars)):
                    inline_code = re.sub(r"^-(?:[a-zA-Z]*?[" + inline_chars + r"]|-eval=)", "", a)
                    scan_text = (inline_code + " " + " ".join(args[k + 1:])) if inline_code else text
                    if CODE_CHANGE.search(scan_text) or (name == "ruby" and re.search(r"`[^`]+`", scan_text)):
                        return [CODE]
                    return []
                elif name in ("python", "python3", "py") and (a == "-m" or _short_flag_has(a, "m")):
                    attached_mod = a[a.index("m") + 1:] if len(a) > a.index("m") + 1 else ""
                    rest = ([attached_mod] + args[k + 1:]) if attached_mod else args[k + 1:]
                    if rest and "." in rest[0]:
                        return [RELEASE] if releases(rest[0].split(".")[-1]) else program(rest[0].split(".")[0], "", rest[1:], rest[1:], depth, powershell)
                    return program(re.sub(r"^pip[\d.]+$", "pip", rest[0]).lower(), rest[0], rest[1:], rest[1:], depth, powershell) if rest else []
            elif not a.startswith(("<", ">")):
                script = a
                break
        if name == "deno" and script == "eval":
            return [CODE] if CODE_CHANGE.search(text) else []
        if S("--help --version") & set(args[1:]):
            return []
        if script in ("artisan", "bin/console", "bin/rails"):
            return [DATA] if any(re.match(r"(db|migrate|migrations|doctrine:migrations|doctrine:schema)\b", n) for n in names[1:2]) and "status" not in text else []
        if script == "setup.py":
            return [PUBLISH] if "upload" in names else [PACKAGE] if S("install develop") & set(names) else []
        if script and re.search(r"\.\w+$", script):
            if script.endswith("manage.py"):
                return [DATA] if set(names[1:3]) & S("migrate flush loaddata reset_db createsuperuser changepassword") else []
            return [RELEASE] if releases(re.split(r"[/\\]", script)[-1]) else []
        if name != "bun" and name != "deno":
            return []
    if path.startswith("$") and not re.search(r"[/\\]", path):
        return [DELETE] if path.lower().endswith(".delete") else []
    if name == "tee" and any(SENSITIVE_PATH.search(a.replace("\\", "/")) for a in args):
        return [SYSTEM]
    if name == "sqlpackage":
        return [DATA] if re.search(r"[:/](a|action):publish", text, re.I) else []
    if name == "func" and names[:1] == ["start"] or name == "sam" and names[:1] == ["local"]:
        return []
    if DOTNET_PROC.search(path) or DOTNET_PROC.search(text):
        return [CODE]
    if DOTNET.search(path) or DOTNET.search(text) and "::" in text:
        return [DELETE]
    if name in ("source", ".") and not args:
        return []
    if name in ("source", ".", "call") and args:
        return [RELEASE] if args[0] != "/etc/os-release" and releases(re.split(r"[/\\]", args[0])[-1]) else inside(args[0], depth, powershell)
    if re.search(r"[/\\]", path) and name not in ("git", "gradlew") or re.search(r"\.(sh|ps1|bat|py|js|ts|rb)$", name):
        if S("--help --version -h") & set(low[:2]):
            return []
        if releases(name):
            return [RELEASE]
        if name not in KNOWN and name not in HARMLESS and (re.search(r"\.(sh|bash|zsh|ps1)$", name) or "." not in name):
            body = content(path)
            if body is not None and (re.search(r"\.(sh|bash|zsh|ps1)$", name) or re.match(r"#!.*\b(ba|z|da|k)?sh\b", body)):
                return inside(path, depth, powershell or name.endswith(".ps1"), body)  # Its content says more than its name
    if name == "gradlew" or name == "mvnw" or name in RUNNERS:
        tasks = [a for a in args if not a.startswith("-") and not re.search(r"[\s=]", a)][:6]
        scripted = tasks[:1] in (["run"], ["run-script"], ["exec"], ["dlx"])
        if scripted:
            tasks = tasks[1:2]
        if (name not in INSTALLERS or scripted or name in ("yarn", "bun", "pnpm") and tasks[:1] and tasks[0] not in PUBLISHES) and any(releases(t, False) for t in tasks) and not (name == "make" and rehearsal(name, args)):
            return [RELEASE]
        if any(t.startswith("$") for t in tasks[:1]) and (scripted or name in ("make", "just", "task")):
            return [HIDDEN]
        if name in ("make", "gmake", "npm", "pnpm", "yarn", "bun") and not rehearsal(name, args):
            wanted = tasks if name in ("make", "gmake") else tasks[:1] if scripted or name in ("yarn", "pnpm", "bun") else [t for t in tasks[:1] if t in S("start test stop restart")]
            seen = [e for t in wanted for e in task(name, t, depth)]
            if seen:
                return seen
        if name not in INSTALLERS and name not in ("npm", "rails", "composer", "deno", "mix", "artisan"):
            return []
    if name == "git":
        return git(args)
    if name not in INSTALLERS and rehearsal(name, args) or name in INSTALLERS and (low[:1] in (["--version"], ["--help"], ["-v"], ["help"]) or (low[:1] != ["run"] and (rehearsal(name, args) or S("--dry-run --simulate -s") & set(low) and ("--dry-run" in low or name.startswith("apt"))))):
        return []
    if name in DELETERS:
        return [DELETE]
    if name in ("find", "fd"):
        if "-delete" in args:
            return [DELETE]
        for flag in ("-exec", "-execdir", "-ok", "-x", "-X", "--exec", "--exec-batch"):
            if flag in args:
                k = args.index(flag) + 1
                return simple(args[k:k + 200], None, [], depth + 1, "", "", powershell) if depth < 6 else [PIPED]
        return []
    if name == "scp" and args and not away(args):
        return []
    if name == "sftp" and args and not away(args) and "-b" not in options and not any(a.startswith("-b") and len(a) > 2 for a in args):
        return []
    if name == "sysctl" and "-w" not in args and "-p" not in args and "--load" not in args and not any("=" in a for a in args):
        return []
    if name == "icacls" and not any(a.startswith(("/grant", "/deny", "/remove", "/reset", "/setowner", "/inheritance", "/restore", "/setintegritylevel", "/substitute")) for a in low):
        return []
    if name in ALWAYS and not set(args) & NOT_WHEN.get(name, set()):
        return [ALWAYS[name]] if args or name not in ("mount", "passwd", "at", "mail", "ansible") else []
    if name in ALWAYS:
        return []
    if name in NEEDS and name != "wsl":
        needed, label = NEEDS[name]
        ok = needed & set(low) or not needed
        return [label] if ok and not (name == "net" and len(args) < 2) or name == "crontab" and names else []
    if name == "rsync":
        return [SEND] if away(args) else [DELETE] if any(a.startswith("--delete") for a in args) else []
    if name in DATABASES or name == "snow" and low[:1] == ["sql"] or name == "bq" and "query" in low[:4]:
        has_script_flag = (("-f" in options and name != "bq") or "-i" in options
                           or bool(S("--file --filename --input-file -inputfile") & {o.lower() for o in options})
                           or (name != "sqlite3" and any(re.match(r"(-f|-i)[\w./~]|--(file|filename)=", a) and not (name == "bq" and a.startswith("-f")) for a in args)))
        if has_script_flag:
            return [SCRIPT]
        return [DATA] if any(sql_changes(re.sub(r"^(-[ceqQ]|--(command|execute|query)=)", "", a)) for a in args if re.search(r"[\s(]|/\*", a)) or name == "sqlcmd" and SQL.search(text) and not any(re.search(r"\s", a) for a in args) else []
    if name == "bcp":
        return [DATA] if "in" in names[1:3] else []
    if name in WEB:
        if name == "curl" and any(a.lower() == "--config" or a.lower().startswith("--config=") or _short_flag_has(a, "K") for a in args):
            return [SEND]
        targets, skip, take_url = [], False, False
        for a in args:
            if take_url:
                targets.append(a)
                take_url = False
            elif skip:
                skip = False
            elif a.lower() == "--url":
                take_url = True
            elif a.lower().startswith("--url="):
                targets.append(a.split("=", 1)[1])
            elif a.startswith("-"):
                if re.fullmatch(r"--(data[\w-]*|form|header|request|user|json|output|max-time|cookie|referer|user-agent|write-out|connect-timeout|retry|config)|-(method|body|headers|contenttype|outfile|infile)", a, re.I):
                    skip = True
                elif not a.startswith("--") and len(a) >= 2 and a[1:].isalpha():
                    skip = a[-1] in "dFHXuAbeoTwmK" and not any(ch in "dFHXuAbeoTwmK" for ch in a[1:-1])
            else:
                targets.append(a)
        if targets and all(re.match(r"(https?://)?(localhost|127\.0\.0\.1|\[::1\]|0\.0\.0\.0)(:(?:\d+|\$\w+|\$\{\w+(?::-\d+)?\}))?(/|$)", u) or re.match(r"\d*&?[<>]", u) for u in targets):
            return []
        if name in ("http", "https", "xh", "httpie"):
            return [SEND] if any(a.upper() in WRITE_METHODS for a in args[:4]) or not S("get head") & set(low[:3]) and any(re.match(r"[\w-]+:?=(?!=)", a) for a in args) else []
        return [SEND] if sends(args, name=name) else []
    if name in CLOUDS:
        return cloud(name, args, low, options)
    # A command after "exec", "run" or "--" of a launcher
    if name in ("tmux", "screen") and depth < 3 and any(re.search(r"\s", a) for a in args):
        return [e for a in args if re.search(r"\s", a) for e in shell(a, depth + 1)]
    if name in LAUNCHERS and depth < 6 and not (name in ("npm", "pnpm", "yarn") and low[:1] in (["run"], ["run-script"])):
        if name in ("kubectl", "oc") and "debug" in low[:12]:
            return [REMOTE]
        if name in ("kubectl", "oc") and "exec" in low[:12] and re.split(r"[/\\]", low[-1])[-1] in SHELLS and "-c" not in args[-2:]:
            return [REMOTE]  # An open shell. Nothing that is typed there can be judged
        start = args.index("--") + 1 if "--" in args else next((k + 1 for k, a in enumerate(low[:12]) if a in ("exec", "run", "dlx", "/c", "x")), 0 if name in ("watch", "parallel", "dotenv", "dotenvx", "chroot", "gosu") else -1)
        if 0 < start < len(args) or start == 0 and args:
            launcher_val_flags = S("-e --env -v --volume -p --publish -l --label --name --network --workdir -w --entrypoint --user -u --mount --env-file --add-host --hostname -h --memory -m --cpus --platform --pull --restart --cap-add --cap-drop --device --tmpfs --ulimit --log-driver --log-opt")
            skip_val = False
            for k in range(start, len(args) if "--" not in args else start + 1):
                if k - start > 60:
                    break
                if skip_val:
                    skip_val = False
                    continue
                if args[k].startswith("-"):
                    if "=" not in args[k] and args[k] in launcher_val_flags:
                        skip_val = True
                    continue
                word = re.split(r"[/\\]", low[k])[-1]
                if word in KNOWN or "--" in args or re.search(r"\s", args[k]):
                    inner = (shell(args[k], depth + 1, powershell) if depth < 3 else [PIPED]) if re.search(r"\s", args[k]) else simple(raw[k:k + 400], None, [], depth + 1, "", "", powershell)
                    if inner:
                        return [REMOTE] if name in ("kubectl", "oc", "heroku", "fly", "flyctl") else inner
                    if "exec" in low[:12] and name in ("docker", "podman", "nerdctl", "docker-compose", "kubectl", "oc"):
                        return []
                    break
            tail = args[start:start + 400]
            if name in S("bundle poetry pipenv pdm hatch rye pipx conda uv") and tail and not tail[0].startswith("-") and not re.search(r"\s", tail[0]) and re.split(r"[/\\]", tail[0].lower())[-1] not in KNOWN:
                return simple(tail, None, [], depth + 1, "", "", powershell)
            if name in ("kubectl", "oc", "docker", "podman", "poetry", "uv", "npm", "pnpm") and "exec" in low[:12] or "run" in low[:3] and name not in RUN_IS_CHANGE:
                if name in ("docker", "podman", "nerdctl"):
                    pass
                else:
                    return []
    if name in INSTALLERS:
        lead = [n for n in low if not re.search(r"[\s/]", n)][:4]
        while lead[:1] and lead[0].startswith("-") and lead[0] not in ("-v", "--version"):
            lead = lead[2 if lead[0] in OPTION_VALUES else 1:]
        if lead[:1] in (["pip"], ["tool"], ["env"], ["global"], ["self"], ["plugin"]):
            return [PACKAGE] if INSTALLS & set(lead[1:2]) or lead[:2] == ["env", "create"] else []
        if name in ("conda", "mamba") and lead[:1] == ["create"]:
            return [PACKAGE]
        if lead[:1] and lead[0] in ("run", "run-script", "list", "ls", "search", "exec", "show", "view", "info", "why", "outdated", "audit", "test", "t", "start", "build", "check", "freeze", "config", "tree", "vet", "mod", "fmt", "doc", "clippy", "bench", "lock", "export", "env", "cache", "version", "prefix", "root", "dlx", "pack", "help", "watch", "clean", "new", "init", "create", "shell", "publish-check"):
            if lead[:2] not in (["env", "remove"], ["env", "create"], ["config", "set"], ["cache", "clean"], ["ef", "database"], ["mod", "download"]) and not (name == "dotnet" and lead[0] in ("tool", "workload")):
                return [PACKAGE] if name == "npm" and lead[:2] == ["audit", "fix"] else []
        if name == "dotnet":
            if low[:3] in (["ef", "database", "update"], ["ef", "database", "drop"]):
                return [DATA]
            if low[:2] == ["nuget", "push"]:
                return [PUBLISH]
            return [PACKAGE] if low[:1] in (["add"], ["remove"], ["workload"]) or low[:2] in (["tool", "install"], ["tool", "update"], ["tool", "uninstall"]) else []
        if lead and lead[0] in PUBLISHES or low[:2] in (["npm", "publish"], ["nuget", "push"]):
            return [PUBLISH]
        if name == "go":
            return [PACKAGE] if lead[:1] in (["install"], ["get"]) else []
        if name == "bundle" and not lead:
            return [PACKAGE]
        if name in ("yarn", "pnpm") and not names and not options & {"-v", "--version", "--help"}:
            return [PACKAGE] if name == "yarn" else []
        if name in ("conda", "mamba") and lead[:1] == ["create"] or name == "brew" and lead[:1] == ["services"] and lead[1:2] != ["list"]:
            return [PACKAGE]
        if name in ("pnpm", "bun") and lead[:1] in (["dlx"], ["x"]):
            return []
        if name == "npm" and lead[:1] and lead[0] in ("access", "token", "owner", "team", "org"):
            return [HOST] if not S("list ls get whoami") & set(lead[1:2]) else []
        if INSTALLS & set(lead[:1]) or name in ("dpkg", "rpm") and re.search(r"(^| )-(i|U|e|r|P|-install|-purge|-remove)", " " + text) or name == "pacman" and re.search(r"-[SRU](?![si])", text):
            return [PACKAGE]
        return []
    # PowerShell commands are named Verb-Noun
    m = re.fullmatch(r"([a-z]+)-([a-z]\w*)", name)
    powershell = powershell or bool(re.fullmatch(r"[A-Z][a-z]+-[A-Z]\w+", path))
    is_ps_mod = bool(re.match(r"^[A-Za-z0-9.]+\.[A-Za-z0-9.]+[/\\][a-z]+-[a-z]\w*$", path, re.I))
    if (powershell or is_ps_mod) and name in S("join-path split-path resolve-path convert-path"):
        return []
    if m and (powershell or is_ps_mod) and (m.group(1) in PS_VERBS or m.group(1) in S("get test select where out format write read sort group measure compare foreach convertto convertfrom")) and (path == path.split("/")[-1] or is_ps_mod):
        if m.group(2) in ("module", "package", "script", "psresource") and m.group(1) in S("install uninstall update publish"):
            return [PUBLISH if m.group(1) == "publish" else PACKAGE]
        if m.group(1) in PS_VERBS and m.group(2) in ("itemproperty", "item") and re.search(r"\bHK(LM|CU|CR|U):|HKEY_", text, re.I):
            return [SYSTEM]
        if name in ("set-content", "add-content", "out-file") and any(SENSITIVE_PATH.search(a.replace("\\", "/")) for a in args):
            return [SYSTEM]
        if name == "start-process":
            fp, arglist, idx = "", [], 0
            ps_sp_val = S("-workingdirectory -verb -windowstyle -credential -redirectstandarderror -redirectstandardinput -redirectstandardoutput")
            while idx < len(args):
                a_low = low[idx]
                if a_low in ("-filepath", "-file") and idx + 1 < len(args):
                    fp = args[idx + 1]
                    idx += 2
                elif a_low in ("-argumentlist", "-args"):
                    idx += 1
                    while idx < len(args):
                        tok = args[idx]
                        if tok == ",":
                            idx += 1
                            continue
                        if tok.startswith("-") and arglist and not args[idx - 1].endswith(",") and args[idx - 1] != ",":
                            break
                        cleaned = tok.rstrip(",")
                        if cleaned:
                            arglist.append(cleaned)
                        idx += 1
                        if not tok.endswith(",") and not (idx < len(args) and args[idx] == ","):
                            break
                elif a_low.startswith("-"):
                    idx += 2 if a_low in ps_sp_val else 1
                else:
                    if not fp:
                        fp = args[idx]
                    else:
                        cleaned = args[idx].rstrip(",")
                        if cleaned:
                            arglist.append(cleaned)
                    idx += 1
            if fp:
                fp_base = re.sub(r"\.(exe|cmd|bat|com|ps1)$", "", re.split(r"[/\\]", fp)[-1].lower())
                if fp_base in SHELLS or fp_base in ("cmd", "wsl") or fp_base in DELETERS or fp_base in ALWAYS:
                    sub_ps = fp_base in ("pwsh", "powershell")
                    inner = simple([fp] + arglist, None, [], depth + 1, "", "", sub_ps) if depth < 6 else [PIPED]
                    if not inner and arglist:
                        inner = shell(" ".join([fp] + arglist), depth + 1, sub_ps) if depth < 3 else [PIPED]
                    return inner or [CODE]
                if arglist:
                    inner = simple([fp] + arglist, None, [], depth + 1, "", "", powershell) if depth < 6 else [PIPED]
                    if inner:
                        return inner
            return []
        if m.group(2) in ("scriptanalyzer", "type", "restmethod", "webrequest", "expression") or name == "remove-item" and re.match(r"(env|variable|function|alias):", low[0] if low else "", re.I):
            return []
        if name == "get-help":
            return []
        if name == "invoke-dbaquery":
            return [DATA] if sql_changes(text) else []
        if name == "remove-item" or name == "clear-content" or name == "clear-recyclebin":
            return [DELETE]
        if m.group(1) not in PS_VERBS or PS_LOCAL.search(name) or m.group(1) in ("format", "import", "save", "start") and m.group(2) in ("table", "list", "wide", "hex", "custom", "csv", "process", "module", "job", "clixml", "powershelldatafile"):
            return []
        if m.group(2) in ("module", "package", "script", "psresource"):
            return [PACKAGE]
        if re.match(r"(az|aws|mg|ad|gc|sql|vm|cs|spo|pnp|exo|entra)[a-z]", m.group(2)) or m.group(1) in ("deploy", "publish", "send"):
            return [CLOUD]
        return [SYSTEM]
    if name == "vercel" and not names or name == "netlify" and "--prod" in args:
        return [RELEASE]
    if name in ("docker", "podman", "nerdctl", "buildah", "skopeo", "docker-compose"):
        # Parse leading global flags before subcommand
        remote_docker, idx = False, 0
        while idx < len(args) and args[idx].startswith("-"):
            opt = args[idx]
            if opt in ("-H", "--host", "--context", "-c") or re.match(r"^(-H|--host|--context|-c)=", opt) or (opt.startswith(("-H", "-c")) and len(opt) > 2):
                remote_docker = True
            if "=" not in opt and opt in S("-H --host --context -c -l --log-level --config --tlscacert --tlscert --tlskey"):
                idx += 2
            else:
                idx += 1
        sub_args = args[idx:]
        sub_low = [a.lower() for a in sub_args]
        sub_names = [a for a in sub_low if not a.startswith("-")]
        subcmd = sub_names[0] if sub_names else ""
        if subcmd == "container" and len(sub_names) >= 2 and sub_names[1] == "run":
            subcmd = "run"
        docker_reads = S("ps images logs inspect history search version info stats top port diff events")
        if subcmd in docker_reads:
            return []
        if remote_docker and subcmd and subcmd not in docker_reads and not (subcmd == "compose" and set(sub_names[1:2]) & S("ps logs images config version ls")):
            return [REMOTE]
        if subcmd == "run":
            if "--privileged" in sub_args or any(re.match(r"^--privileged=(true|1)$", a) for a in sub_low):
                return [SYSTEM]
            def _sensitive_mount(src):
                norm = posixpath.normpath(src)
                if norm.startswith("//"):
                    norm = "/" + norm.lstrip("/")
                return norm in ("/", "/etc", "/root", "/var/run/docker.sock", "/proc", "/sys") or norm.startswith(("/etc/", "/root/", "/proc/", "/sys/"))
            for j, a in enumerate(sub_args):
                vol = ""
                if a in ("-v", "--volume") and j + 1 < len(sub_args):
                    vol = sub_args[j + 1]
                elif a.startswith(("-v=", "--volume=")):
                    vol = a.split("=", 1)[1]
                elif a.startswith("-v") and len(a) > 2 and ":" in a[2:]:
                    vol = a[2:]
                if vol and ":" in vol and _sensitive_mount(vol.split(":", 1)[0]):
                    return [SYSTEM]
                mnt = ""
                if a == "--mount" and j + 1 < len(sub_args):
                    mnt = sub_args[j + 1]
                elif a.startswith("--mount="):
                    mnt = a[8:]
                if mnt:
                    m_src = re.search(r"(?:^|,)(?:source|src)=([^,]+)", mnt)
                    if m_src and _sensitive_mount(m_src.group(1)):
                        return [SYSTEM]
        if sub_names[:1] and set(sub_names[:4]) & {"push"}:
            return [PUBLISH]
        if sub_names[:1] in (["stack"], ["service"], ["swarm"], ["node"], ["secret"]) and not S("ls ps inspect logs services") & set(sub_names[1:2]):
            return [RELEASE]
        if sub_names[:1] in (["push"], ["image"]) and "push" in sub_names[:2] or "--push" in sub_args or sub_names[:1] == ["copy"] and name == "skopeo":
            return [PUBLISH]
        if sub_names[:1] == ["compose"] and any(n in S("up start stop restart build pull create") for n in sub_names[1:4]):
            return []
        if name == "docker-compose" and sub_names[:1] and sub_names[0] in S("up start stop restart build pull create"):
            return []
        if subcmd and subcmd in S("run build pull cp login logout tag save load start attach create exec commit export import"):
            return []
    if name in ("gh", "glab"):
        if names[:1] == ["search"]:
            return []
        if names[:2] == ["api", "graphql"]:
            return [HOST] if "mutation" in text or "--input" in args or re.search(r"=@", text) else []
        if names[:1] == ["api"]:
            return [HOST] if sends(args) or {"-f", "-F", "--field", "--raw-field", "--input"} & options and not re.search(r"(-X|--method)[ =]?GET", text, re.I) else []
        if names[:2] in (["repo", "clone"], ["pr", "checkout"], ["run", "watch"], ["pr", "checks"], ["repo", "sync"], ["auth", "status"], ["auth", "login"], ["repo", "set-default"], ["alias", "set"], ["extension", "exec"], ["codespace", "ssh"]):
            return []
    if name == "databricks" and names[:2] == ["fs", "cp"] and names[3:] and not re.match(r"dbfs:|/volumes/|/workspace/", names[-1]):
        return []  # Copies to this computer
    if name in ("firebase", "supabase") and (names[:1] == ["start"] or names[:1] and names[0].startswith("emulators")):
        return []
    if name == "helm" and names[:1] in (["repo"], ["dependency"], ["dep"]) or name == "kubectl" and names[:2] in (["config", "use-context"], ["config", "set-context"]):
        return []
    if name == "bazel" and names[:1] in (["clean"], ["test"], ["build"], ["query"], ["info"], ["version"]):
        return []
    if name in HARMLESS:
        return []
    if name in ("gh", "glab"):  # The first word is a kind of thing: gh release list
        return pick(name, names[1:] if len(names) > 1 else names)
    return pick(name, args)


AWS_OPT_VALUES = S("--profile --region --output --endpoint-url --query --color --ca-bundle --cli-connect-timeout --cli-read-timeout --cli-binary-format "
                   "--cli-input-json --cli-input-yaml --metadata --exclude --include --acl --storage-class --sse --sse-c --sse-c-key --sse-kms-key-id "
                   "--content-type --cache-control --content-disposition --content-encoding --content-language --expires --website-redirect --grants "
                   "--expected-size --page-size --source-region --bucket --key")


def cloud(name, args, low, options):
    """Cloud tools have thousands of verbs, so ask about everything except the known reading ones."""
    if hidden_verb(args):
        return [HIDDEN]
    if name == "aws":
        pos, skip = [], False
        for a in low:
            if skip:
                skip = False
                continue
            if a.startswith("-") and a != "-":
                if "=" not in a and a in AWS_OPT_VALUES:
                    skip = True
                continue
            pos.append(a)
        if not pos:
            return []
        lead = pos[:2]
        if lead[0] in ("configure", "sso"):
            return []
        word = lead[1] if len(lead) > 1 else "help"
        if lead[0] == "s3" and word in ("cp", "sync"):
            places = pos[2:4]
            if len(places) == 2 and places[0].startswith("s3://") and not places[1].startswith("s3://"):
                return [DELETE] if "--delete" in low else []
            return [SEND]
    else:
        lead = []
        if name in ("gcloud", "az", "oci"):  # Options before the service
            while low[:1] and low[0].startswith("-"):
                low = low[2:] if low[0] in S("--profile --region --output --endpoint-url --query --color --ca-bundle --cli-connect-timeout --cli-read-timeout --cli-binary-format --project --account --configuration --format --verbosity --subscription -o") else low[1:]
        for a in low:
            if a.startswith("-"):
                if lead:
                    break
                continue
            if len(lead) and lead[-1] in S("true false") or re.search(r"[\s=]", a):
                continue
            lead.append(a)
        if not lead:
            return []
        if name == "az":
            if lead[0] == "rest":
                return [CLOUD] if sends(args, True) else []
            if lead[:2] == ["devops", "invoke"]:
                return [CLOUD] if sends(args, True) else []
            if lead[0] in ("login", "logout", "version", "find", "interactive", "feedback") or lead[0] == "bicep" and lead[1:2] != ["publish"] or lead[:2] in (["account", "set"], ["account", "clear"], ["extension", "add"], ["config", "set"]):
                return []
            word = lead[-1]
        elif name in ("gcloud", "oci", "ibmcloud", "aliyun"):
            if name == "gcloud" and lead[0] in ("auth", "config", "info", "version", "init"):
                return []
            if name == "gcloud" and lead[:2] == ["storage", "cp"]:
                cp_idx = low.index("cp") if "cp" in low else -1
                places = [a for a in low[cp_idx + 1:] if not a.startswith("-")] if cp_idx >= 0 else []
                if len(places) >= 2 and all(p.startswith("gs://") for p in places[:-1]) and not places[-1].startswith("gs://"):
                    return []
            word = next((w for w in lead[1:] if w.split("-")[0] in READ or w.split("-")[0] in CHANGE or w in CHANGE), lead[-1])
        else:
            if name == "gsutil" and lead[:1] == ["cp"]:
                cp_idx = low.index("cp") if "cp" in low else -1
                places = [a for a in low[cp_idx + 1:] if not a.startswith("-")] if cp_idx >= 0 else []
                if len(places) >= 2 and all(p.startswith("gs://") for p in places[:-1]) and not places[-1].startswith("gs://"):
                    return []
            word = next((w for w in lead if w in READ or w in CHANGE), lead[-1])
    parts = word.split("-")
    if parts[0] in READ or parts[0] in S("batch head presign receive decode assume generate log login select browse decrypt") and (parts[0] != "batch" or "get" in parts) and parts[0] != "assume" and parts[:2] != ["generate", "ssh"]:
        return []
    if name in ("aws",) and (lead[0], word) in {("sts", "assume-role"), ("logs", "start-query"), ("ecr", "get-login-password"), ("athena", "get-query-results"), ("eks", "update-kubeconfig"), ("lambda", "wait")}:
        return []
    if name in ("gsutil",) and word in S("ls cat du stat hash version") or name == "az" and word in S("logs tail exists search usage url get-credentials"):
        return []
    return [CLOUD]


KNOWN = (DELETERS | DATABASES | WEB | CLOUDS | SHELLS | INTERPRETERS | RUNNERS | INSTALLERS | frozenset(ALWAYS) | frozenset(NEEDS) | frozenset(LABELS) | WRAPPERS | HARMLESS
         | S("git kubectl helm terraform tofu terragrunt pulumi ssh rsync find databricks dbt airflow vault consul redis-cli flask django-admin kubeseal argocd istioctl")) - S("docker-compose test true")

# ---- Connectors
MCP_READ = READ | S("fetch history think thinking sequentialthinking analyze analyse calculate ask retrieve navigate screenshot snapshot details detail metadata statistics stats recommend suggest compare identify detect report list_all browse parse render extract translate transcribe classify session ping health scrape crawl")
MCP_THINGS = S("replies messages threads channels users members conversations")  # Things, not actions: the verb may follow
MCP_CHANGE = CHANGE | S("save schedule unschedule run call log dismiss mark star subscribe unsubscribe follow unfollow react vote pin unpin accept reject decline book order buy sell subscribe notify email message sign bulk append make undo hide mute ban block unblock kick join leave link unlink")
BROWSER = re.compile(r"browser|playwright|puppeteer|chrome|selenium", re.I)
DB_SERVERS = S("db database sql postgres postgresql pg mysql mariadb sqlite sqlite3 snowflake bigquery bq clickhouse duckdb oracle mssql sqlserver mongo mongodb supabase databricks trino presto redshift athena")
SAAS_SERVERS = S("notion linear jira slack github gitlab asana trello airtable hubspot salesforce confluence google drive calendar gmail")
SQL_KEYS = S("sql query statement command script code expr expression ddl dml")
SQL_STMT_LOOK = re.compile(r"(^|\n)\s*(?:\\i[r]?\s|\\!|\.read[ \t]+\S|source[ \t]+\S)|\b(select\b|insert\s+into\b|update\s+\S+\s+set\b|delete\s+from\b|drop\s+(table|database|schema|view|index|function|procedure|trigger|user|role)\b|alter\s+(table|database|schema|view|index|user|role)\b|truncate\s+(table\s+)?\S|create\s+(or\s+replace\s+)?(table|database|schema|view|index|function|procedure|trigger|user|role)\b|grant\s+\S+\s+on\b|revoke\s+\S+\s+on\b|merge\s+into\b|explain\b|with\s+\w+\s+as\s*\()", re.I)
CLICK = re.compile(r"\b(create (a |the )?(pull request|issue|release)|save changes|book now|empty trash|refund|reset|revoke|discard|invite|buy|purchase|pay|checkout|place (the |your |my )?order|order now|submit|send|publish|post|delete|remove|confirm|approve|deploy|merge|transfer|subscribe|unsubscribe|accept|agree|authori[sz]e|cancel (the |your |my )?(order|subscription|plan))(e?s)?\b", re.I)
NO_CLICK = re.compile(r"\b(history|search|filters?|cookies?|tab|link|title|article|blog)\b", re.I)
META_KEYS = S("label title description name comment format database schema warehouse role connection id tag")
MCP_READ_VERBS = S("get list ls fetch read view show search find describe retrieve inspect count history status logs download")
MCP_NOUN_OBJECTS = S("message messages comment comments email emails post posts reply replies tag tags label labels review reviews log logs")


def _extract_strings(obj, key="", depth=0, out=None, state=None):
    """Recursively extract (key, string_value) pairs from nested dicts/lists, with depth and count caps."""
    top = out is None
    if top:
        out, state = [], [0, False]
    if depth > 12 or state[0] >= 500:
        state[1] = True
        return (out, state[1]) if top else out
    if isinstance(obj, str):
        state[0] += 1
        out.append((key, obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if state[0] >= 500:
                state[1] = True
                break
            _extract_strings(v, str(k), depth + 1, out, state)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            if state[0] >= 500:
                state[1] = True
                break
            _extract_strings(v, key, depth + 1, out, state)
    return (out, state[1]) if top else out


def connector(tool, data):
    server, _, action = tool[5:].partition("__")
    pairs, truncated = _extract_strings(data) if isinstance(data, (dict, list)) else ([], False)
    if any(len(v) > LIMIT for _, v in pairs):
        return [LONG]
    words = [w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", action)]
    server_words = set(re.findall(r"[a-z0-9]+", server.lower()))
    query = {"query", "sql", "statement", "queries"} & set(words)
    is_db_server = bool(server_words & DB_SERVERS)
    is_saas = bool(server_words & SAAS_SERVERS)
    is_db_tool = bool(
        is_db_server
        or (not is_saas and ({"sql", "statement", "database", "db"} & set(words)))
        or (not is_saas and query and not ({"search", "find", "grep"} & set(words)))
    )
    if is_db_tool:
        sql_vals = [v for k, v in pairs if k.lower() in SQL_KEYS]
        if is_db_server:
            check_vals = sql_vals if sql_vals else [v for k, v in pairs if k.lower() not in META_KEYS]
            if any(sql_changes(v) for v in check_vals):
                return [DATA]
        else:
            if any((SQL_STMT_LOOK.search(v) or MONGO.search(v)) and sql_changes(v) for v in sql_vals):
                return [DATA]
        if truncated:
            return [LONG]
        if query and {"run", "execute", "exec", "query"} & set(words):
            return [DATA] if not pairs and words[0] in ("execute", "exec") else []
    if BROWSER.search(server) or words[:1] == ["browser"]:
        if set(words) & S("evaluate script code javascript js") and any(re.search(r"\.(click|submit)\s*\(|method\W{1,4}(post|put|patch|delete)\b", v, re.I) for _, v in pairs):
            return [APP]
        # Mostly the call does not say what a click does. If it does, ask.
        return [APP] if set(words) & S("click tap press submit type dialog batch") and any(CLICK.search(v) and not NO_CLICK.search(v) for k, v in pairs if len(v) < 300 and k.lower() not in ("url", "ref", "text", "name", "value")) else []
    if server.lower() == "git" and words == ["git", "log"]:
        return []
    for joiner in ("and", "or"):
        if joiner in words:
            after = words[words.index(joiner) + 1:]
            if set(after) & MCP_CHANGE:
                if not (joiner == "and" and words[:1] and words[0] in MCP_READ_VERBS and set(after) <= MCP_NOUN_OBJECTS):
                    return [APP]
    if words[-1:] and words[-1] in S("get list status details logs history info search comments results") and words[0] in S("deploy run release schedule comments log label review comment build"):
        return []
    if words[-1:] in (["log"], ["logs"]) and not set(words[:-1]) & MCP_CHANGE:
        return []
    if words[:1] == ["resolve"] and S("library id url path") & set(words):
        return []
    if S("send post deploy publish approve broadcast tweet reset") & set(words[1:]) and not MCP_READ_VERBS & (set(words[:1]) | set(words[-1:])) or words[:1] in (["tweet"], ["broadcast"]):
        return [APP]
    if words[-1:] and words[-1] in S("apply restore revoke merge update delete create remove add unsubscribe subscribe"):
        if not (words[-1] == "update" and words[0] in S("get list fetch read show")):
            return [APP]
    if words[:1] == ["bulk"]:
        return [APP]
    for k, w in enumerate(words):
        if w in MCP_READ and w not in ("read",) or w == "read" and "mark" not in words:
            return [APP] if w == "list" and words[k + 1:k + 2] and words[k + 1] in S("add remove delete update") else []
        if w in MCP_CHANGE:
            return [APP]
    return [] if set(words) & MCP_THINGS else [UNKNOWN]


TAMPER = "switch off or tamper with beast's approval guard"
BEAST_PROTECTED = (".beast/guard-off", ".beast/lessons.jsonl", ".beast/sessions", ".beast/history.jsonl")


def _norm_beast_path(raw_path):
    """Normalize a path, stripping Windows trailing dots/spaces and NTFS ADS suffixes."""
    p = raw_path.replace("\\", "/").strip()
    parts = []
    for i, part in enumerate(p.split("/")):
        if i == 0 and re.fullmatch(r"[A-Za-z]:", part):
            parts.append(part)
            continue
        if ":" in part:
            part = part.split(":", 1)[0]
        part = part.rstrip(". ")
        parts.append(part)
    norm = os.path.normpath("/".join(parts)).replace("\\", "/").lower()
    return norm


def _is_protected_beast_path(raw_path):
    if not raw_path:
        return False
    candidates = [_norm_beast_path(raw_path)]
    try:
        candidates.append(_norm_beast_path(os.path.realpath(raw_path)))
    except (OSError, ValueError):
        pass
    for c in candidates:
        for target in BEAST_PROTECTED:
            if c.endswith("/" + target) or c == target or ("/" + target + "/") in c:
                return True
    return False


BEAST_MUTATE = re.compile(
    r"\b(rm|mv|chmod|chown|chgrp|touch|mkdir|ln|cp|dd|truncate|shred|unlink|rmdir|tee|new-item|remove-item|set-content|add-content|clear-content|move-item|rename-item|copy-item|out-file|write_text|write_bytes)\b"
    r"|\bopen\s*\(|\bfind\b[^\n]*-delete\b|\brsync\b[^\n]*--delete|\bsed\s+-i\b|(?:>>|>\||>(?!&\d|\s*/dev/null))",
    re.I,
)


BEAST_GLOB = re.compile(
    r"(?:^|[/\s])\.be(?:as(?:[?*]|\[[^\s/]*\])|a(?:[?*]|\[\S{1,12}\])t|[?*]\S{0,8}t|\[[^\s/]{1,12}\]\S{0,8}t)(?:/|$|\s)",
    re.I,
)


def _beast_normalized_views(command, powershell=False):
    low_cmd = command.replace("\\", "/") if powershell else command
    if powershell:
        low_cmd = re.sub(r"`\r?\n", " ", low_cmd).replace("`", "")
    stripped = re.sub(r"[\"']|\\(?=\S)", "", low_cmd).replace("\\", "/").lower()
    plain_tokens = " ".join(plain(m.group(), powershell) for m in WORD.finditer(low_cmd if powershell else command) if not m.group(1) and m.group()[:1] != "#")
    return (stripped, plain_tokens.replace("\\", "/").lower())


def _shell_tampers_beast(command, powershell=False, found=()):
    """Check quote/escape-stripped command text and plain tokens for tampering with .beast files."""
    has_mut_effect = bool(set(found) & {DELETE, ACCESS, CODE})
    for s in _beast_normalized_views(command, powershell):
        if ".beast" not in s and not BEAST_GLOB.search(s):
            continue
        if has_mut_effect or "guard-off" in s or ("guard" in s and "off" in s) or BEAST_MUTATE.search(s):
            return True
    return False


# ---- The hook
def effects(tool, data):
    OPENED.clear()
    SEEN.clear()
    if tool in ("Bash", "PowerShell", "Monitor"):
        command = data.get("command", "") if isinstance(data, dict) else None
        if not isinstance(command, str):
            return [LONG]
        if len(command) > LIMIT:
            return [LONG]
        is_ps = tool == "PowerShell"
        found = shell(command, 0, is_ps)
        if _shell_tampers_beast(command, is_ps, found):
            found.append(TAMPER)
        return list(dict.fromkeys(found))
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        path = ""
        if isinstance(data, dict):
            path = str(data.get("file_path") or data.get("notebook_path") or "")
        return [TAMPER] if _is_protected_beast_path(path) else []
    if isinstance(tool, str) and tool.startswith("mcp__"):
        return connector(tool, data)
    return []


def reason(tool, data):
    return " and ".join(effects(tool, data)) or None


USED = re.compile(r"<command-name>/?(?:beast:)?beast</command-name>|\"skill\"\s*:\s*\"(?:beast:)?beast\"")


def home_dir():
    h = os.environ.get("HOME")
    if h is not None and not h.strip():
        try:
            import pwd
            return Path(pwd.getpwuid(os.getuid()).pw_dir)
        except (ImportError, KeyError, AttributeError):
            raise RuntimeError("HOME is empty")
    p = Path.home()
    if not p.is_absolute():
        raise RuntimeError("home is not absolute")
    return p


def folder():
    return home_dir() / ".beast"


def marker(session):
    if not isinstance(session, str) or not session:
        return None
    clean = re.sub(r"[^\w-]", "", session)
    if not clean:
        return None
    if len(clean) > 60:
        clean = clean[:43] + "_" + hashlib.sha256(session.encode("utf-8")).hexdigest()[:16]
    return folder() / "sessions" / clean


def remember(session):
    """Note that beast started. The session log is written with a delay, so it cannot be relied on for the first commands."""
    try:
        note = marker(session)
        if note is None:
            return
        note.parent.mkdir(parents=True, exist_ok=True)
        note.touch()
        for old in note.parent.iterdir():
            if old.is_file() and not old.is_symlink() and old.stat().st_size == 0 and time.time() - old.stat().st_mtime > 30 * 86400:
                old.unlink()
    except (OSError, RuntimeError):
        pass


def _sessions_writable():
    try:
        p = folder() / "sessions"
        while not p.exists() and p != p.parent:
            p = p.parent
        if not p.is_dir():
            return False
        return os.access(p, os.W_OK)
    except (OSError, RuntimeError):
        return False


def _line_used_beast(line):
    if "beast" not in line:
        return False
    try:
        row = json.loads(line)
    except ValueError:
        return bool(USED.search(line))
    if not isinstance(row, dict):
        return False
    rtype = row.get("type")
    if rtype == "tool_result":
        return False
    if rtype in ("user", "assistant"):
        msg = row.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if isinstance(content, str):
            return bool(USED.search(content))
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    continue
                if USED.search(json.dumps(block)):
                    return True
            return False
        return False
    if rtype is None:
        return bool(USED.search(line))
    return False


def beast_used(path, session=""):
    try:
        note = marker(session)
        if note is not None and note.is_file():
            return True
    except (OSError, RuntimeError):
        pass
    if not isinstance(path, str) or not path:
        return True
    try:
        st = os.stat(path)
    except FileNotFoundError:  # Not written yet. The note above exists if beast was used, unless it could not be written.
        return not session or not _sessions_writable()
    except (OSError, TypeError, ValueError):
        return True  # Cannot tell, so ask.
    if not stat.S_ISREG(st.st_mode):
        return True  # Never open a FIFO, device, or directory.
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return any(_line_used_beast(line) for line in f)
    except FileNotFoundError:
        return not session or not _sessions_writable()
    except (OSError, TypeError, ValueError):
        return True  # Cannot tell, so ask.


def _emit_fallback(silent=False):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny" if silent else "ask",
                                             "permissionDecisionReason": "beast: the approval guard could not judge this call. Check it before you allow it."}}))


def main():
    raw_in = sys.stdin.buffer.read().decode("utf-8", "replace")
    try:
        call = json.loads(raw_in)
        event = call["hook_event_name"]
    except (RecursionError, ValueError, KeyError, TypeError):  # Claude Code never sends this. Say so instead of standing aside
        _emit_fallback(bool(re.search(r'"permission_mode"\s*:\s*"bypassPermissions"', raw_in)))
        return
    PLACES[:] = [call["cwd"] if isinstance(call.get("cwd"), str) and call["cwd"] else os.getcwd()]
    data = call.get("tool_input")
    started = call.get("command_name") if event == "UserPromptExpansion" else data.get("skill") if call.get("tool_name") == "Skill" and isinstance(data, dict) else None
    if started is not None:
        if str(started).split(":")[-1].strip("/") == "beast":
            remember(call.get("session_id"))
        return
    try:
        if (folder() / "guard-off").is_file():
            return
    except (OSError, RuntimeError):
        pass  # Cannot tell, so stay on.
    try:
        found = effects(call.get("tool_name"), data)
    except Exception:  # A fault here must not let the call through unseen.
        found = [LONG]
    # Claude Code shows no prompts in this mode, so asking would let the call through.
    silent = call.get("permission_mode") == "bypassPermissions"
    if silent and set(found) <= LOCAL or not found or not beast_used(call.get("transcript_path"), call.get("session_id")):
        return
    text = f"beast: this looks like it will {' and '.join(found)}. "
    text += ("This session skips permission prompts, so beast stopped the call. Show the user the exact command and target. They can run it "
             "themselves, or leave bypass mode so that a prompt can appear. Do not look for another way to do it."
             if silent else "Check the target before you allow it.")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny" if silent else "ask",
                                             "permissionDecisionReason": text}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:  # A fault must not let the call through unseen.
        _emit_fallback(False)
