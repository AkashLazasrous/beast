#!/usr/bin/env python3
"""Approval guard for the beast plugin. Standard library only. Sends nothing.

Claude Code runs this when beast starts, which leaves an empty file named after the session in ~/.beast/sessions, and
before each shell command or connector call. If beast was used in the session and the call looks like a push,
deployment, message, install, deletion or other change, it asks Claude Code to show its permission prompt.
In bypassPermissions mode older versions of Claude Code show no prompt, so there the guard refuses calls that look like they reach beyond this computer, change a database or run code that deletes things.
It never approves anything. It reads command text and small local scripts, so it can miss an unusual command.
To switch it off, the user creates the file ~/.beast/guard-off. A project cannot switch it off. With the file ~/.beast/always-on it works in every session.
"""
import bisect, hashlib, json, os, posixpath, re, secrets, signal, stat, sys, time
from pathlib import Path

LIMIT = 100_000  # characters; a longer command is not read, only asked about
BUDGET = 0.5  # seconds of computing; what takes longer is asked about too
STOP = [float("inf")]
WAIT = 5  # seconds on the clock. Claude Code waits 10 for a hook and then lets the call through


def S(text):
    return frozenset(text.split())


def late():
    return time.process_time() > STOP[0]


# ---- What a call would do. Local effects stay on this computer.
DELETE, GIT, PACKAGE = "delete files", "save or discard git changes", "install or remove software"
CONTAINER, ACCESS, SYSTEM, CODE = "change containers or images", "change access to files", "change this computer's settings or services", "run code that deletes files or starts programs"
UNKNOWN = "use a connected app in a way that beast does not recognise"
PUSH, CLOUD, DATA, RELEASE = "push to a remote repository", "change cloud or system resources", "change a database", "run a release or deployment"
SEND, REMOTE, PIPED = "send data to another computer", "change something on another computer", "run downloaded or unseen code"
SCRIPT, APP, HOST, LONG = "run a database script", "change something in a connected app", "change something on a code hosting site", "run a very long command that beast did not read"
PUBLISH = "publish a package or image"
HIDDEN = "run a command whose action is hidden in a variable"
LESSON = "keep or remove a rule that later sessions follow"
WIPE = "wipe a disk, a home folder or a system folder"  # Asked about in every mode, because nothing brings it back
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
ALSO = {"dbt": S("build snapshot clone"), "gh": S("pin develop"), "typeorm": S("migration:run migration:revert schema:sync schema:drop"), "sentry-cli": S("new finalize set-commits"), "azd": S("config up down"),
        "heroku": S("maintenance:on maintenance:off"), "jenkins-cli": S("build"), "hub": S("pull-request create fork sync"), "skaffold": S("dev debug"), "mlflow": S("gc"), "restic": S("forget backup init rewrite"), "borg": S("compact"), "nixos-rebuild": S("switch boot test"), "home-manager": S("switch"),
        "redis-cli": S("eval evalsha unlink hset hdel mset setex psetex lpush rpush lpop rpop sadd srem zadd zrem expire pexpire persist replicaof slaveof config save bgsave bgrewriteaof")}  # Words that change something in one program only
SCRIPT_NAMES = re.compile(r"(?<![a-z])(delete|drop|purge|wipe|send)(?![a-z])", re.I)
CAMEL = re.compile(r"(?:^|[:_-])(publish|deploy|release|upload)[A-Z]")
REHEARSAL = re.compile(r"(?<![a-z])(test|tests|check|lint|dry|plan|validate|verify|status|notes|preview|analy[sz]e|stats|report|local)(?![a-z])", re.I)
PUSH_TASK = re.compile(r"(^|[-_:])push($|[-_:.])", re.I)

# ---- Programs
WRAPPERS = S("sudo doas env command exec time nohup xargs then do else if elif while until ! $ builtin timeout nice ionice stdbuf caffeinate setsid cross-env npx bunx uvx pnpx chronic unbuffer")
TAKE_A_VALUE = {"sudo": ("ugChUpTDRrt", S("--user --group --close-from --host --other-user --prompt --command-timeout --chdir --chroot --role --type")), "doas": ("uC", S("")), "env": ("uCP", S("--unset --chdir")), "command": ("", S("")),
                "time": ("of", S("--output --format")), "caffeinate": ("tw", S("")), "setsid": ("", S("")), "nohup": ("", S("")), "exec": ("a", S("")), "timeout": ("ks", S("--kill-after --signal")), "nice": ("n", S("--adjustment")),
                "xargs": ("InPLsdaE", S("--delimiter --arg-file --max-procs --max-args --max-lines --max-chars")), "stdbuf": ("ioe", S("--input --output --error")), "ionice": ("cnpPu", S("--class --classdata --pid --pgid --uid"))}
OTHER_VALUES = ("", S("-u -g -I -n -P -L -s -k -C -h -U -d -p --user --group --signal --package --unset --chdir --delimiter"))  # Options with a value, for each wrapper: its letters and its long names. The last line is for all others
SHELLS = S("bash sh zsh dash ksh fish pwsh powershell")
INTERPRETERS = S("python python3 py node deno ruby perl php bun")
START_LOCALLY = S("start clean")  # What these words mean in a program that beast does not know: a server on this computer, old build files
HARMLESS = S("""echo printf cat bat grep egrep fgrep rg ag which where whereis type less more head tail vim vi nano code cursor subl open xdg-open history awk gawk sed jq yq ls ll dir
  cd pwd pushd popd touch mkdir cp mv ln sort uniq wc diff cmp comm pytest go cargo mvn tsc eslint prettier ruff black mypy flake8 tox nox jest vitest tar zip unzip gzip gunzip base64 md5sum
  sha256sum openssl date cal uname hostname whoami id ps lsof df du free uptime man tldr tee tr cut paste column fold xxd od file stat tree env printenv export set unset alias source . test [ [[ true false
  sleep wait read seq bc expr ping dig nslookup host traceroute netstat ss ip ifconfig cloc gcc g++ clang cmake javac java dotnet select-string write-host write-output write-error
  function return local declare for case in done fi esac pre-commit pip-audit shellcheck hadolint tflint checkov trivy msbuild nuget-list dbt-osmosis sqlfluff sqlfmt sphinx-build swagger
  unittest pydoc zgrep ack mocha rspec biome ffmpeg ffprobe papermill magick convert identify pandoc latexmk pdflatex xelatex lualatex tectonic""")
DELETERS = S("rm rmdir unlink shred del erase rd ri rimraf trash truncate srm trash-put")
DATABASES = S("psql mysql mariadb sqlcmd bcp sqlite3 mongo mongosh invoke-sqlcmd snowsql duckdb trino presto cqlsh clickhouse-client clickhouse sqlplus sql beeline usql pgcli mycli litecli isql osql impala-shell hive spark-sql")
INSTALLERS = S("npm pnpm yarn bun pip pip3 uv pipx poetry pdm hatch rye conda mamba cargo gem bundle composer brew port apt apt-get aptitude dnf yum zypper pacman apk snap flatpak choco winget scoop dotnet go nuget dpkg rpm asdf mise nvm rustup volta corepack npx-install")
INSTALLS = S("install i in ci add update upgrade up uninstall un remove rm r purge autoremove dist-upgrade full-upgrade sync link unlink dedupe get tap untap require reinstall global")
PUBLISHES = S("publish push upload unpublish deprecate dist-tag yank release")
WEB = S("curl wget invoke-restmethod invoke-webrequest irm iwr http https xh httpie")
RUNNERS = S("npm pnpm yarn bun make gmake just task rake rails gradle gradlew mvn mvnw sbt nx turbo lerna rush invoke inv fab ant mage poe hatch pdm mix artisan composer deno")
CLOUDS = S("az aws gcloud gsutil doctl oci ibmcloud aliyun")
LAUNCHERS = S("docker podman nerdctl kubectl oc docker-compose poetry uv pdm hatch rye bundle pipenv conda pipx aws-vault op doppler direnv dotenv dotenvx infisical chamber watch parallel wsl cmd pnpm yarn npm heroku fd vagrant tmux screen script entr su runuser gosu chroot nix-shell fly flyctl mise")
ALWAYS = {**dict.fromkeys(S("scp sftp ftp rclone sendmail mail mailx mutt msmtp send-mailmessage croc wormhole azcopy s3cmd"), SEND),
          **dict.fromkeys(S("chmod chown chgrp icacls takeown setfacl cacls"), ACCESS),
          **dict.fromkeys(S("dropdb createdb dropuser createuser pg_restore mysqlimport mongorestore mongoimport schemachange"), DATA),
          **dict.fromkeys(S("ansible-playbook ansible salt puppet chef-client helmfile-sync"), CLOUD),
          **dict.fromkeys(S("shutdown reboot halt poweroff useradd userdel usermod adduser deluser groupadd groupdel passwd chpasswd visudo mkfs fdisk parted dd mount umount iptables ufw nft kill pkill killall "
                            "taskkill setx regsvr32 bcdedit diskpart format at swapoff swapon sysctl modprobe launchctl defaults update-alternatives wipefs blkdiscard sgdisk cryptsetup lvremove vgremove pvremove zpool zfs mdadm"), SYSTEM),
          **dict.fromkeys(S("sbatch srun scancel qsub qdel bsub bkill"), REMOTE),
          **dict.fromkeys(S("iex invoke-expression invoke-command icm"), PIPED), **dict.fromkeys(S("twine semantic-release goreleaser release-it changeset np"), PUBLISH), **dict.fromkeys(S("surge gh-pages msdeploy fastlane"), RELEASE)}
NOT_WHEN = {"kill": {"-0", "-l"}, "mount": {"-l"}, "iptables": {"-L", "-S", "-nL", "-vnL"}, "ufw": {"status"}, "sysctl": {"-a", "-n"}, "launchctl": {"list", "print"}, "defaults": {"read"},
            "ansible-playbook": {"--check", "--syntax-check", "--list-tasks", "--list-hosts", "-C"}, "ansible": {"--list-hosts"}, "puppet": {"--noop"}, "changeset": {"status", "add"}, "twine": {"check"}, "s3cmd": {"ls", "info", "get"},
            "rclone": {"ls", "lsd", "lsl", "lsf", "check", "size", "listremotes", "version"}, "azcopy": {"list", "jobs"}, "fdisk": {"-l"}, "parted": {"-l"}, "goreleaser": {"check", "build"}, "at": {"-l"}, "surge": {"list", "whoami", "login"}, "fastlane": {"test", "tests", "lanes", "scan"}, "op": {"read"},
            "pg_restore": {"--list", "-l"}, "nft": {"list"}, "zpool": {"status", "list", "get", "iostat", "history"}, "zfs": {"list", "get", "diff"}, "cryptsetup": {"status", "luksDump", "isLuks"}, "mdadm": {"--detail", "--examine", "-D", "-E"}, "sgdisk": {"-p", "--print", "-i"}, "srun": {"--version", "--help"}, "update-alternatives": {"--list", "--display", "--query"}}
NEEDS = {  # Changes something only when one of these words is there
    "crontab": (S("-e -r -i"), SYSTEM), "systemctl": (S("start stop restart reload enable disable mask unmask daemon-reload kill isolate edit"), SYSTEM), "service": (S("start stop restart reload"), SYSTEM),
    "sc": (S("create delete start stop config failure"), SYSTEM), "net": (S("user localgroup start stop share use"), SYSTEM), "reg": (S("add delete import restore load"), SYSTEM), "netsh": (S("add set delete reset"), SYSTEM),
    "schtasks": (S("/create /delete /change /run /end"), SYSTEM), "hdfs": (S("-rm -rmr -put -mv -mkdir -chmod -copyfromlocal -movefromlocal"), DATA), "hadoop": (S("-rm -rmr -put -mv -mkdir -copyfromlocal distcp jar"), DATA), "robocopy": (S("/mir /purge /move /mov"), DELETE),
    "nginx": (S("-s"), SYSTEM), "gpg": (S("--delete-key --delete-keys --delete-secret-key --delete-secret-keys --delete-secret-and-public-key"), DELETE), "packer": (S("build"), CLOUD),
    "msiexec": (S("/i /x /uninstall /package"), PACKAGE), "ssh-copy-id": (S(""), REMOTE), "wsl": (S("--unregister --install --shutdown"), SYSTEM)}
LABELS = {**dict.fromkeys(S("gh glab hub tea bb"), HOST), **dict.fromkeys(S("docker podman nerdctl docker-compose buildah skopeo minikube kind k3d colima"), CONTAINER),
          **dict.fromkeys(S("alembic flyway liquibase prisma dbmate goose atlas knex sequelize typeorm drizzle-kit dbt sqlmesh snow bq redis-cli dolt supabase"), DATA),
          **dict.fromkeys(S("vercel netlify wrangler firebase fly flyctl heroku serverless sls railway sam cdk sst copilot eb amplify surge render"), RELEASE), "skills": PACKAGE, "claude": PACKAGE, "adb": PACKAGE, "nix": PACKAGE, "nixos-rebuild": SYSTEM, "home-manager": SYSTEM, "mlflow": DATA, "restic": DELETE, "borg": DELETE, "quarto": RELEASE}
WHOLE = re.compile(r"/+\*?|(?:~(?:[a-z_][\w-]*)?|\$HOME|\$\{HOME\}|/home/[^/]+|/Users/[^/]+|/Volumes/[^/]+|\$env:USERPROFILE|(?:[A-Z]:|/(?:mnt/|cygdrive/)?[a-z](?![^\\/]))(?:[\\/]Users(?:[\\/][^\\/]+)?|[\\/](?:Windows|ProgramData|Program Files(?: \(x86\))?))?)(?:[\\/]+(?:\*|\{\})?)?|(?:/(?:bin|boot|etc|home|lib\w{0,3}|opt|root|sbin|srv|usr|var|Users|System|Library|Applications)"
                   r"|(?:~|\$HOME|\$\{HOME\})/(?:Desktop|Documents|Downloads|Library|Movies|Music|Pictures|\.ssh|\.aws|\.gnupg|\.kube|\.config))(?:/+\*?)?", re.I)
DISK = re.compile(r"(?:of=)?(?:/dev/(?:(?:sd|hd|vd|xvd|nvme|mmcblk|r?disk|md)\w*|disk/by-\w+/\S+|mapper/\S+)|//\./physicaldrive\d+)", re.I)
ERASES = {"dd": "", "mkfs": "", "wipefs": "", "blkdiscard": "", "sgdisk": "-Z --zap-all -o --clear", "parted": "mklabel mktable", "cryptsetup": "luksformat erase lukserase", "mdadm": "--zero-superblock", "hdparm": "--security-erase", "nvme": "format sanitize", "wipe": "", "cp": "", "tee": ""}  # The words that make it one
EVERY = re.compile(r"\.|\./|(?:\./)?(?:\*|\.\*|\.\[!\.\]\*|\.\?\?\*)")  # Everything in the folder that cd has led to
OPTION_VALUES = S("-C -c --git-dir --work-tree --namespace -n --context --kubeconfig -R --repo -f -H --cwd --prefix --kube-context --profile -e --env -p --project -l --target --chdir --region --subscription -g --resource-group -a --app --connection --user -u --host -h --port --config --file --directory --stack")
FLASHERS = re.compile(r"esptool(\.py)?|idf\.py|avrdude|openocd|west|dfu-util|st-flash|arduino-cli|pio|platformio|picotool|probe-rs|nrfjprog|jlinkexe")  # They write to a board that is plugged in
PS_VERBS = S("new set remove update start stop restart publish add clear move rename copy reset disable enable install uninstall register unregister grant revoke invoke suspend resume send submit approve deny push restore save import mount dismount stop initialize format repair undo switch deploy")
PS_LOCAL = re.compile(r"-(object|variable|location|host|alias|module|psdrive|item|itemproperty|content|childitem|date|timespan|guid|random|error|history|job|pssession|sleep|transcript|psdebug|strictmode|azcontext|psreadline\w*|psbreakpoint|culture|clipboard|member|"
                      r"tracesource|event|pester|formatdata|typedata|csv|clixml|temporaryfile|pssessionoption|threadjob|localizeddata)$", re.I)
PS_ALIASES = {"clc": "clear-content", "spsv": "stop-service", "spps": "stop-process", "saps": "start-process", "start": "start-process"}
SENSITIVE_PATH = re.compile(r"(^|/)(\.ssh(/|$)|\.bashrc$|\.zshrc$|\.profile$)|^(?:/etc/|/usr/|/boot/|c:/windows/|(?:/(?:mnt/|cygdrive/)?[a-z])?/windows/)", re.I)
CODE_DELETES = re.compile(r"rmtree|\bos\.(remove|unlink|rmdir|removedirs)\b|\bfrom\s+os\s+import\s+(?:[A-Za-z0-9_,\s()]{0,60})\b(remove|unlink|rmdir|removedirs)\b|\.unlink\(|\.rmdir\s*\(|(unlink|rm|rmdir)Sync|\.promises\.(rm|unlink|rmdir)\b"
                          r"|\.rm\(|Deno\.(remove|removeSync)\b|FileUtils\.(rm|remove)|File\.(delete|unlink)|\bunlink\b", re.I)
CODE_SENDS = re.compile(r"\b(requests|httpx|axios|session|client)\.(post|put|patch|delete)\s*\(|\b(?:urlopen|Request)\([^)]{0,500}data=|\.request\(\s{0,9}['\"](POST|PUT|PATCH|DELETE)\b|Net::HTTP(\.|::)post|smtplib|send_message\(|sendMail\(|(?:sendgrid|sgMail)\b[^\n]{0,400}?\.send\(", re.I)
WEB_CODE = re.compile(r"\b(requests|httpx|aiohttp|axios|superagent|fetch|https?)\b", re.I)  # With one of these words the next pattern means a web request
WEB_WRITES = re.compile(r"\.(post|put|patch|delete)\s{0,9}\(\s{0,9}[^\s)]|\bmethod['\"]?\s{0,9}[:=]\s{0,9}['\"`](POST|PUT|PATCH|DELETE)\b", re.I)
FROM_ENV = re.compile(r"\.(?:post|put|patch|delete|request)\s{0,9}\([^()]{0,80}(?:environ|getenv|process\.env|argv)", re.I)  # The address is not in the code
CODE_DATA = re.compile(r"\.execute\w{0,8}\(\s*(?:text\(\s*)?(?:[fr]{0,2}[\"'`]{1,3}\s*)?(insert|update|delete|drop|alter|create|truncate|merge|grant)\b|\.(?:query|raw|run|exec|prepare)\(\s{0,9}[\"'`]{1,3}\s{0,9}(?:insert\s+into|update\s+\S{1,80}\s+set|"
                       r"delete\s+from|(?:drop|alter|create|truncate)\s+(?:table|database|schema|view|index)|truncate\s)|\.(?:(?:delete|insert|update)_?(?:many|one)|drop_?(?:database|collection)|flush_?(?:all|db)|bulk_?write)\(", re.I)
SDK = re.compile(r"(?:\bimport|\bfrom|\brequire\()\s{0,9}['\"]?@?(?:boto3|aws-sdk|azure|google\.cloud|google-cloud|googleapi\w*|kubernetes|github|octokit|gitlab|slack|slack_sdk|stripe|twilio|sendgrid|firebase[_-]admin|paramiko|fabric)\b", re.I)  # Libraries that reach a cloud, a host or an app
SDK_CHANGES = re.compile(r"\.(?:begin_)?(?:(?:create|delete|put|update|patch|replace_namespaced|send|upload|terminate|start(?!_query)|stop|reboot|run(?!_until|_in_)|post|modify|remove)_\w+|delete|publish|invoke|create|terminate|postMessage|exec_command|"
                         r"create(?!Hash|Hmac|Server|ReadStream|WriteStream|Client|Interface|Connection|Require)[A-Z]\w*|(?:delete|update|upload|send)[A-Z]\w*)\s{0,9}\(|\.merge\(\s{0,9}\)|\bnew\s+(?:\w+\.)?(?:Create|Delete|Put|Update|Send|Publish|Invoke|Terminate|Start|Stop|Run|Modify)\w*Command\(")
CODE_PUSHES = re.compile(r"\bremotes?(?:\(\s{0,9}['\"]?\w{0,40}['\"]?\s{0,9}\)|\.\w{1,40}|\[[^\]\n]{1,40}\])\.push\(|\.git\.push\(|\bsimple-git\b[^\n]{0,400}?\.push\(")
CODE_WRITES = re.compile(r"\.write_(text|bytes)\(|\bopen\s*\([^)]{0,200},\s*['\"][wax]|writeFile|appendFile|writeTextFile|File\.(write|open)|file_put_contents", re.I)
CODE_STARTS = re.compile(r"subprocess|child_process|\bos\.(system|popen|posix_spawnp?|startfile)\b|\b(?:exec|spawn)[lv]p?e?\s*\(|\bpopen\b|\b(?:pty\.)?spawn\s*\(|\bOpen3\.\w|create_subprocess|Deno\.(?:Command|run)\b|Bun\.(\$|spawn)|(exec|spawn|execFile)Sync|\b(system|shell_exec|passthru|proc_open|exec)\s*\(|\b(system|exec)\s+[\"'`]", re.I)
CODE_CALL = re.compile(r"(?:\bsubprocess\.(?:run|call|check_call|check_output|Popen|getoutput|getstatusoutput)|\bos\.(?:system|popen)|(?<!pty\.)\b(?:exec|spawn|execFile)(?:Sync)?|\bOpen3\.\w+|\b(?:system|shell_exec|passthru|popen|proc_open)|\bDeno\.Command|\bBun\.spawn(?:Sync)?)\s*(?:\(\s*|(?=[\"']))", re.I)
CODE_NAMES = re.compile(r"\bimport\s{1,9}[\w ,.]{0,200}\bsubprocess\b[\w ,.]{0,200}|\bfrom\s{1,9}subprocess\s{1,9}import\s{1,9}[\w ,()]{1,200}|\bsubprocess\.(?:PIPE|DEVNULL|STDOUT|CalledProcessError|TimeoutExpired|CompletedProcess|SubprocessError)\b"
                        r"|(?:\b(?:const|let|var)\s{1,9}[^=;\n]{1,200}=\s{0,9})?\brequire\(\s{0,9}['\"](?:node:)?child_process['\"]\s{0,9}\)|\bimport\s{1,9}[^;'\"\n]{1,200}\sfrom\s{1,9}['\"](?:node:)?child_process['\"]")
RENAMED = re.compile(r"\bfrom\s+(?:os|subprocess)\s+import\b[^\n;]{0,200}?\b(?:system|popen|exec\w+|spawn\w+|run|call|check_\w+|get\w*output)\s+as\b|[{,]\s{0,9}(?:exec|spawn|execFile|fork)(?:Sync)?(?:\s{0,9}:\s{0,9}\w+\s{0,9}[,}]|\s+as\s)", re.I)  # from os import system as s, {execSync: x}
FED = re.compile(r"\binput\s{0,9}[=:]|\bstdin\s{0,9}[=:]\s{0,9}(?!(?:\w+\.)?(?:DEVNULL|None)\b|['\"]?ignore)|\bcommunicate\(\s{0,9}[^)\s]|\bstdin\.(?:write|end)\(")  # The program that is started gets text to read
TYPED = r"[rRbBuU]{0,2}(?:'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\")"  # A text in quotes, whatever the language
TYPED_ITEM = re.compile(r"\s*(?:" + TYPED + r"|(sys\.executable|process\.execPath))\s*([,)\]]|\.split\(\s*\)|$)")
ORM = re.compile(r"(?:\.|->|::)(?:delete|delete_all|destroy|destroy_all|destroy_by|delete_by|truncate|forceDelete|update|update_all|update_or_create|updateOrCreate|bulk_update|bulk_create|save|create|insert|insert_all|upsert_all|increment|touch|statement|unprepared)\b[!?]?\s*(?:[(;\"'}]|$)", re.I | re.M)
DOTNET = re.compile(r"\[(system\.)?io\.(file|directory)\]::(delete|move)|\.delete\(", re.I)
DOTNET_PROC = re.compile(r"\[(system\.)?diagnostics\.process\]::start", re.I)
SQL = re.compile(r"\bset\s+password\b|\b(insert|update|delete|drop|alter|truncate|create|grant|revoke|merge|exec|execute|call|copy|put|remove|undrop|into|refresh|vacuum|optimize|attach|detach|reindex|unset|pg_terminate_backend|sp_rename|dblink\w*)\b|\bload\s+(data|xml|extension|file|table|into)\b|\breplace\s+into\b", re.I)
SQL_READS = re.compile(r"\s*(show|desc|describe|explain(?!\s*(\([^)]*\banalyze\b|analyze))|list|ls)\b", re.I)
SQL_TEXT = re.compile(r"'(?:[^']|'')*'|\"[^\"]*\"|--[^\n]*|/\*(?!\!).*?(?:\*/|\Z)|\\copy\s*\(\s*select|exec(ute)?\s+(sys\.)?sp_(help|who|columns|spaceused|depends|stored)\w*", re.S | re.I)
MONGO = re.compile(r"\.(insert|update|delete|replace|remove|drop|rename|create|bulk|findOneAnd(Update|Delete|Replace))\w*\(", re.I)
WRITE_METHODS = S("POST PUT PATCH DELETE")


def sql_changes(text):
    if MONGO.search(text) or re.search(r"(^|\n)[ \t]*(?:\\i[r]?\s|\\!|\.read[ \t]+\S|source[ \t]+\S)|\\gexec\b", text, re.I):
        return True
    return any(SQL.search(part) and not SQL_READS.match(part) for part in SQL_TEXT.sub(" ", text).split(";"))


# ---- Code that is typed into a command: python -c "...", node -e "...", python - <<E
def quoted(text, i):
    """The text in quotes at this place. Returns (text, what follows, where), or None if it is anything else."""
    m = TYPED_ITEM.match(text, i)
    if not m:
        return None
    if m.group(3):
        return "python3" if m.group(3) == "sys.executable" else "node", m.group(4), m.end()
    raw = m.group(1) if m.group(1) is not None else m.group(2)
    return re.sub(r"\\(.)", lambda e: {"n": "\n", "t": "\t"}.get(e.group(1), e.group(1)), raw), m.group(4), m.end()


def wrap(words):
    """Words in quotes, as they would stand on a command line."""
    return ["'" + w.replace("'", "'\\''") + "'" for w in words]


def started(text, i):
    """The program that a call starts: a command line, a list of words, or None if they cannot be read."""
    words, listed, end = [], False, ""
    for _ in range(80):
        if not listed and re.compile(r"\s*\[").match(text, i):  # ['git', 'status'], or spawn('git', ['status'])
            i, listed = text.index("[", i) + 1, True
        if words and not listed and re.compile(r"\s*(\)|\{|\*\*|\(|function\b|\w+\s*=(?!=))").match(text, i):
            args = re.compile(r"\s*\{[^{}]{0,300}?\bargs\b(\s*:\s*(?=\[))?").match(text, i)  # new Deno.Command('git', {args: ['push']})
            if not args:
                break  # Only options follow
            if not args.group(1):
                return None
            i = args.end()
            continue
        close = re.compile(r"\s*\]").match(text, i) if words and listed else None
        if close:
            i, end = close.end(), "]"
            break
        item = quoted(text, i)
        if item is None:
            return None
        words.append(item[0])
        i, end = item[2], item[1]
        if end.startswith("."):  # 'git push'.split()
            words, listed, end = item[0].split(), True, "]"
            break
        if end != ",":
            break
    if end == "]" and not re.compile(r"\s*(?:[,)}]|$)").match(text, i):
        return None  # ['git'] + words, ['git'].concat(words)
    return words[0] if len(words) == 1 and not listed else words


def writes_there(text):
    """True if code writes to a place that belongs to the system or to the user's shell, and does not only name it."""
    names = []
    for line in re.split(r"[;\n]", text)[:3000]:
        there = any(SENSITIVE_PATH.search(a or b) for a, b in re.findall(TYPED, line)[:50])
        if CODE_WRITES.search(line) and (there or names and re.search(r"\b(?:" + "|".join(names) + r")\b", re.sub(TYPED, "''", line))):
            return True
        names += re.findall(r"\b([A-Za-z_]\w{0,40})\s{0,9}=(?!=)", line)[:3] if there and len(names) < 20 else []
    return False


def sends_code(text, calls):
    """True if typed code sends something to another computer. Requests to this one are left out."""
    if not (CODE_SENDS.search(calls) or WEB_CODE.search(text) and WEB_WRITES.search(calls)):
        return False
    homes = set(re.findall(r"https?://([^/\s\"'`:]{1,200})", text))
    return not homes or not homes <= S("localhost 127.0.0.1 0.0.0.0 [") or bool(FROM_ENV.search(text))


def code(text, name, depth):
    """What typed code does. A program that it starts is judged like any other command, if its words can be read."""
    calls = re.sub(TYPED, lambda m: m.group() if re.fullmatch(r"\W?[\w@/.-]*\W?", m.group()) else "''", text) if CODE_WRITES.search(text) else text  # A script that edits code only quotes it
    out = [CODE] if CODE_DELETES.search(text) else []
    out += [SEND] if sends_code(text, calls) else []
    out += [DATA] if CODE_DATA.search(text) else []
    out += [CLOUD] if SDK.search(calls) and SDK_CHANGES.search(calls) else []
    out += [PUSH] if CODE_PUSHES.search(calls) else []
    out += [SYSTEM] if writes_there(text) else []
    node = name in ("node", "bun", "deno")
    for line in re.findall(r"\$`([^`]{1,2000})`" if node else r"`([^`]{1,2000})`|(?:%x|\bqx)\s{0,9}[({\[]([^)}\]]{1,2000})", text)[:20] if node or name in ("ruby", "perl", "php") else []:
        line = line if isinstance(line, str) else line[0] or line[1]
        out += [CODE] if "$" in line or "#{" in line or depth >= 3 else shell(line, depth + 1)
    if node and not re.search(r"child_process|shelljs|Deno\.(?:Command|run)\b|Bun\.|(?:exec|spawn|execFile)Sync", text) or not (CODE_STARTS.search(text) or RENAMED.search(text)):
        return out
    if RENAMED.search(text):
        return out + [CODE]
    for short in re.findall(r"\bimport\s+subprocess\s+as\s+(\w{1,30})", text)[:3]:
        text = re.sub(r"(?<![\w.])" + short + r"\.", "subprocess.", text)
    names = re.search(r"\bfrom\s+subprocess\s+import\s+\(?([\w ,]{1,200})", text)
    if names:
        text = re.sub(r"(?<![\w.])(" + "|".join(re.findall(r"\w+", names.group(1))) + r")(?=\s*\()", r"subprocess.\1", text)
    told = re.search(r"\binput\s{0,9}[=:]\s{0,9}b?" + TYPED, text)
    fed = ["echo", *wrap([told.group(1) or told.group(2) or ""])] if told else ["input"] if FED.search(text) else None
    rest, at = [], 0
    for k, m in enumerate(CODE_CALL.finditer(text)):
        line = None if k >= 40 or depth >= 3 or name in ("python", "python3", "py") and m.group().lower().startswith("exec") else started(text, m.end())
        if line is None or name in ("ruby", "perl", "php") and re.search(r"#\{|\$|@\w", line if isinstance(line, str) else " ".join(line)):
            return out + [CODE]
        if isinstance(line, list):
            out += simple(wrap(line), fed, [], depth + 1, "")
            line = " ".join(line) if line and re.search(r"\s", line[0]) else ""  # run(['git push'], shell=True)
        out += shell((" ".join(fed) + " | " if fed else "") + line, depth + 1) if line else []
        rest.append(text[at:m.start()])
        at = m.end()
    rest = CODE_NAMES.sub(" ", " ".join(rest) + " " + text[at:])
    if CODE_STARTS.search(rest) or node and re.search(r"\b(exec|spawn|execFile|fork)\b", rest):
        out.append(CODE)
    return out


# ---- Reading a command line
WORD = re.compile(r"(?<![^\s;&|(])#[^\n]*|(&&|\|\|?&?|;;?|&(?!>|\d)|\n|[()`]|\{(?!\})|(?<!\{)\})|(?:\"(?:\\.|[^\"\\])*\"|'[^']*'|\\.|\$\{[^{}\s]*\}|(?<=[<>])&|(?<=>)\||&(?=>)|[^\s\"';&|()`{}\\]|\{\})+|[\"'\\&]", re.S)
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
PS_ASSIGN = re.compile(r"(?:^|(?<=[\s;&|({]))\$([A-Za-z_]\w*)\s*=\s*((?:@\(\s*)?(?:\"[^\"\n]{0,2000}\"|'[^'\n]{0,2000}')(?:\s*,\s*(?:\"[^\"\n]{0,400}\"|'[^'\n]{0,400}')){0,30})")  # One text or a list of them
LOOP = re.compile(r"\bfor\s+([A-Za-z_]\w*)\s+in\s+([^;\n]{1,400})")


EMPTIED = re.compile(r"(?:^|(?<=[\s;&|(]))([A-Za-z_]\w*)=(?=[\s;&|)]|$)|\bunset[ \t]+(?:-v[ \t]+)?([A-Za-z_]\w*)")
OPENS, CLOSES = S("( { if case do"), S(") } fi esac done")


def bare(text):
    """A piece of a command line without its comments, quoted texts and ${names}."""
    return re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"|(?<![^\s;&|(])#[^\n]*|\$\{[^{}]*\}", " ", text)


def certain(text, m, name, powershell):
    """True if this assignment is made in every run that reaches the last place where its value is used."""
    used = max((u.start() for u in re.finditer(r"[$@]\{?" + re.escape(name) + r"\b", text, re.I if powershell else 0) if u.start() >= m.end()), default=-1)
    if used < 0:
        return False
    before, between = bare(text[:m.start()]), bare(text[m.end():used])
    depth = 0
    for mark in re.findall(r"[(){}]|;;|(?:^|(?<=[\s;&|(]))(?:if|fi|case|esac|do|done|else|elif)(?=[\s;&|)]|$)", between):
        depth += (mark in OPENS) - (mark in CLOSES)
        if depth < 0 or depth == 0 and mark in ("else", "elif", ";;"):
            return False  # The block with the assignment ends before the value is used
    if powershell:
        return True
    line = re.split(r"[;\n{(]|(?<!&)&(?!&)|(?:^|(?<=\s))(?:then|do|else)\b", before)[-1]
    parts = re.split(r"(&&|\|\|?)", line)
    if set(parts[1::2]) - {"&&"} or parts[1:] and re.search(r"[;\n|]|(?<!&)&(?!&)", between):
        return False  # test && X=y; use $X
    said = re.match(r"\s*(?:(export|local|declare|typeset|readonly)\b)?", parts[-1]).group(1)
    return not re.sub(r"\s*(?:export|local|declare|typeset|readonly)\b|\s-\w+|\b\w+=\S*", "", parts[-1]).strip() and (bool(said) or not re.match(r"[ \t]+(?!\w+=|\d?>)[^\s;&|#)]", between))  # X=y use $X does not set it for its own line


def filled(text, powershell=False):
    """The text with simple variables filled in: X=push; git $X. Returns up to twelve versions, one for each value of a loop,
    and how much they say: 2 if every value is known, 1 if some are not, 0 if values were left out."""
    if "$" not in text or not ("=" in text or "for " in text):
        return [], 0
    text = re.sub(r"\"(\$\{\w+\[@\]\})\"", r"\1", text)  # "${ARGS[@]}" is a list of words
    values, options, known_all = {}, [], 1 if re.search(r"\bread\b|\+=", text) else 2
    for m in list((PS_ASSIGN if powershell else ASSIGN).finditer(text))[:40]:
        name, value = m.groups()
        value = re.sub(r"[\"']\s*,\s*[\"']", " ", value) if powershell else value
        value = value.lstrip("@").strip("\"'() ")
        if "$" not in value and "`" not in value:
            values.setdefault(name.lower() if powershell else name, []).extend([value, ""] if value.startswith("-") and not certain(text, m, name, powershell) else [value])
            options += [(name, m.end())] if value.startswith("-") else []
        else:
            known_all = min(known_all, 1)
    for m in EMPTIED.finditer(text) if options and not powershell else []:  # DRY=--dry-run; [ "$1" = --go ] && DRY=
        if any(name == (m.group(1) or m.group(2)) and at < m.start() for name, at in options):
            values[m.group(1) or m.group(2)].append("")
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
        new = re.sub((r"[$@]" if powershell else r"\$") + r"(?:\{([A-Za-z_]\w*)(?:\[[@*]\])?\}|([A-Za-z_]\w*)(?!\w)(?!\s*=[^=]))", put, text)
        if new != text and new not in out:
            if len(new) + sum(map(len, out)) > 2 * LIMIT:
                return out + [""], 0
            out.append(new)
    return out, known_all


# ---- Looking inside local scripts
OWN_SCRIPT = re.compile(r"(?:^|/)beast(?:-[a-z]+)?/scripts/[a-z_]+\.py$")
OWN_FOLDER = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))  # skills/
_SELF = r"\"?\$\{?(?:0|BASH_SOURCE(?:\[0\])?)\}?\"?"
_BESIDE = r"\$\(\s*dirname\s+(?:--\s+)?(?:" + _SELF + r"|\"?\$\(\s*(?:readlink\s+-f|realpath)\s+" + _SELF + r"\s*\)\"?)\s*\)"
BESIDE = re.compile(r"\$\(\s*cd\s+(?:--\s+)?(?:-P\s+)?\"?" + _BESIDE + r"((?:/\.\.){0,9})\"?\s*(?:&?>\s*/dev/null\s*(?:2>&1\s*)?)?&&\s*pwd(?:\s+-P)?\s*\)|" + _BESIDE)  # The ways in which a script names its own folder
PLACES = []  # Folders in which a relative path may lie. The hook sets the first one.
OPENED = {}  # path: text
SEEN = set()
RULES = []  # Rules that a call would keep or remove: (learn or forget, text, number of an older one, only for this project)
HELPERS = {}  # Functions of a script that hand their words on, and what stands around them: k() { kubectl -n prod "$@"; }
FUNCTION = re.compile(r"(?:^|[;&|\n])[ \t]*(?:function[ \t]+([A-Za-z_][\w:-]*)(?:[ \t]*\(\))?|([A-Za-z_][\w:-]*)[ \t]*\(\))\s*\{(?=\s)")
FEED = []  # What is piped and typed into the program that is judged now. A program behind docker exec or uv run gets it
HOSTS = []  # Another computer that Docker talks to from now on: export DOCKER_HOST=ssh://web1


def helpers(text):
    """What the functions of a script do with the words that they are given: {name: [(words before, words after, all as one word)]}"""
    out = {}
    for m in list(FUNCTION.finditer(text))[:40]:
        depth, end = 1, m.end()
        for t in WORD.finditer(text, m.end(), m.end() + 3000):
            depth += (t.group(1) == "{") - (t.group(1) == "}")
            if not depth:
                end = t.start()
                break
        body = text[m.end():end]
        if "$@" not in body and "$*" not in body:
            continue
        given = {"$@", "$*", "${@}", "${*}", *(f"${{{n}[{c}]}}" for n in re.findall(r"\b(\w+)=\(\s*\"?\$[@*]\"?\s*\)", body)[:9] for c in "@*")}
        body = re.sub(r"\b\w+=\(\s*\"?\$[@*]\"?\s*\)", " ", body)  # local cmd=("$@")
        given |= {f for n in re.findall(r"\b(\w+)=\"?\$[@*]\"?(?=[\s;]|$)", body)[:9] for f in ("$" + n, "${" + n + "}")}
        uses, words = [], []
        for t in [*WORD.finditer(body), None]:
            if t is None or t.group(1):
                k = next((k for k, w in enumerate(words) if plain(w) in given), -1)
                uses += [(words[:k], words[k + 1:], "*" in words[k] and words[k][0] == '"')] if k >= 0 else []
                words = []
            elif t.group()[0] != "#":
                words.append(t.group())
        if uses:
            out[m.group(1) or m.group(2)] = uses[:4]
    return out


def content(path):
    """The text of a small local file, or None. Reads at most eight files for one call."""
    path = re.sub(r"^\$(?:\{\w+(?:\[0\])?(?:%/\*)?\}|\w+)/", "", path or "")  # $PWD/x.sh, $ROOT/x.sh, ${0%/*}/x.sh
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
    text = BESIDE.sub(lambda m: "$HERE" + (m.group(1) or ""), text or "")
    if not text or re.match(r"#!.*\b(python|node|perl|ruby|php)", text):
        return []
    who = re.split(r"[/\\]", path)[-1]
    if _shell_tampers_beast(text, powershell):  # The file of a project must not be a way to its switches
        return [f"run {who}, which can {TAMPER}"]
    FEED.append((None, []))
    before = "-whatif" in HELPERS
    online = [f"run {who}, which can run code from the internet"] if re.search(r"(?m)^[^#\n]*\b(curl|wget)\b[^\n|]{0,400}\|\s*(sudo\s+)?(ba|z|da)?sh\b", text) or fetched(text) else []
    out = online + [f"run {who}, which can {e}" if ", which can " not in e else e
                    for e in shell(text, 1, powershell) if e not in LOCAL and e not in (CODE, HIDDEN, LONG, UNKNOWN, PIPED)]
    FEED.pop()
    if not before:
        HELPERS.pop("-whatif", None)  # What a script prefers ends with it
    return out


def task(name, wanted, depth, files=()):
    """What a task from package.json or a Makefile would do."""
    if name in ("make", "gmake"):
        text = next((content(f) for f in files or ("GNUmakefile", "makefile", "Makefile") if content(f)), "") or ""
        for more in re.findall(r"(?m)^[-s]?include[ \t]+([\w./ \t-]{1,400})$", text.replace("\r\n", "\n"))[:3]:
            text += "\n" + "\n".join(content(f) or "" for f in more.split()[:3])
        text = re.sub(r"\\\n[ \t]*", " ", text.replace("\r\n", "\n"))
        text = re.sub(r"(?ms)^[ ]*ifn?(?:def|eq)\b.*?^[ ]*endif\b", lambda m: re.sub(r"(?m)^[ \t]*\w+[ \t]*[:?+]{0,3}=[ \t]*-[^\n]*$", "", m.group()), text)  # Options that are not always set
        text = re.sub(r"(?m)^[ ]*(?:ifn?(?:def|eq)\b|else\b|endif\b|#)[^\n]*\n", "", text + "\n")
        body, rules = "", list(re.finditer(r"(?m)^((?:[\w./%-]|\$\(\w+\))+(?:[ \t]+(?:[\w./%-]|\$\(\w+\))+)*)[ \t]*::?(?![:=])([^\n;#]*)(?:;([^\n]*)|#[^\n]*)?\n((?:\t[^\n]*\n?|[ \t]*\n)*)", text))
        wanted = wanted or next((m.group(1).split()[0] for m in rules if not m.group(1).startswith(".")), "")
        fits = lambda rule: re.fullmatch(re.sub(r"%|\\\$\\\(\w+\\\)", ".+", re.escape(rule)), wanted)
        exact = [m for m in rules if wanted in m.group(1).split()]
        for m in exact or [m for m in rules if any(("%" in w or "$" in w) and fits(w) for w in m.group(1).split())][:3]:
            body += "".join(f"make {w}\n" for w in m.group(2).split()[:12] if re.fullmatch(r"[\w./-]+", w) and w != wanted) + (m.group(3) or "") + "\n" + re.sub(r"(?m)^\t[@+-]*", "", m.group(4))
        values = {"MAKE": "make", **{n: v.strip() for n, v in re.findall(r"(?m)^[ ]*(?:export[ \t]+|override[ \t]+)?(\w+)[ \t]*(?:\?|:{1,3}|!)?=[ \t]*([^\n#]{0,400})", text)[:300]}}
        for _ in range(3):  # $(KUBECTL) apply. A name without a value is judged like the program that is called so
            body = re.sub(r"\$(?:\((\w+)\)|\{(\w+)\})", lambda m: values.get(m.group(1) or m.group(2), (m.group(1) or m.group(2)).lower() if (m.group(1) or m.group(2)).lower() in KNOWN else m.group()), body)[:LIMIT]
        body = body.replace("$$", "$")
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
        to = re.search(r"(?:>>?|\btee[ \t]{1,9}(?:-a)?)[ \t]{0,9}[\"']?([\w./~-]{1,200})", line)
        if to and int(m.group(1)) < len(bodies):
            out.append((to.group(1), bodies[int(m.group(1))][0]))
    found = []
    for path, body in out:
        base = re.escape(path.split("/")[-1])
        if re.search(r"(?:\b(?:ba|z|da|k)?sh|\bsource|(?:^|[\s;&|])\.)\s+(?:-\w+\s+)*[\"']?[\w./~-]*" + base + r"|(?:^|[\s;&|])[\"']?[\w.~-]*/[\w./~-]*" + base + r"(?![^\n;&|]*(?:<<|\x00))", re.sub(r">>?\s*[\"']?[\w./~-]+|\btee\s+\S+|\bchmod\s+\S+\s+\S+", " ", text)):
            found += inside(path, 1, powershell, body)
        runs = re.search(r"\b(python|node|bun|deno|ruby|perl|php)[\d.]*[ \t]+(?:run[ \t]+)?(?:-[\w-]+[ \t]+){0,4}[\"']?[\w./~-]*" + base, text)
        if runs:
            found += [e for e in code(body, runs.group(1), 1) if e not in LOCAL | {CODE, HIDDEN, LONG, UNKNOWN, PIPED} and not (e == DATA and "sqlite" in body)]
    return found


FETCH = re.compile(r"\b(?:curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod)\b([^\n;|&]{0,2000})", re.I)


RUNS = (r"(?:^|[\n;&|({])[ \t]*(?:(?:sudo|exec|env|then|do|nohup|time|timeout|start|saps|start-process|\w+=[^\s;&|]{0,200}|\d+[smh]?|-[ugk][ \t]+\w+|--?[\w=-]+)[ \t]+){0,8}"
        r"(?:(?:(?:ba|z|da|k|fi)?sh|source|\.|python[\d.]*|node|perl|ruby|php|java|powershell|pwsh)[ \t]+(?:-[\w-]+[ \t]+(?:bypass[ \t]+)?){0,4})?[\"']?(?:[\w.~$-]*[/\\]){0,20}")


def fetched(text):
    """True if a line downloads a file and then runs it: curl -o a.sh https://x && sh a.sh"""
    for m in list(FETCH.finditer(text))[:10]:
        line, after = m.group(1), text[m.end():]
        saved = re.search(r"(?:\s-outfile\s+|\s-[a-zA-Z]*[oO]\s*|\s--output(?:-document)?[ =]|>\s*)[\"']?([\w./~$\\-]{1,200})", line, re.I) or re.match(r"\s{0,9}>\s*[\"']?([\w./~$\\-]{1,200})", after)
        names = [re.split(r"[/\\]", saved.group(1))[-1]] if saved and not saved.group(1).startswith("http") else []
        names += [] if names else re.findall(r"https?://[^\s\"']{1,1000}/([\w.-]{1,100})", line)[:3]
        for name in filter(None, names):
            if re.search(RUNS + re.escape(name) + r"(?![\w.-])", after, re.I):
                return True
    return False


def previews(text):
    """True if a PowerShell text sets $WhatIfPreference before its first command, outside every condition, and never takes it back."""
    if not re.search(r"\$WhatIfPreference\s*=\s*\$true\b", text, re.I) or re.search(r"\$WhatIfPreference\s*=\s*\$false\b|-whatif:\s*\$false\b", text, re.I):
        return False
    for line in re.split(r"[;\n]", text)[:200]:
        line = line.strip()
        if re.match(r"\$WhatIfPreference\s*=\s*\$true\s*(?:#|$)", line, re.I):
            return True
        if line and not re.match(r"#|param\b|\[|\)|using\b|\$\w+\s*=(?!.*\w-\w)", line, re.I):
            return False  # A command, a condition or a block comes first
    return False


def shell(text, depth=0, powershell=False, fill=True):
    """Everything that a command line would do, as a list of effects."""
    if late():
        return [LONG]
    found, solved = [PIPED] if re.match(r"\s*\"?(?:\$\(|`)\s*(?:cat|<|curl|wget)\s", text) else [], False  # The content of a file is the command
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
        if previews(text):
            HELPERS["-whatif"] = []
        if re.search(r"\bOutlook\.Application\b", text, re.I) and re.search(r"\.Send\(\)", text, re.I):
            found.append(SEND)
    text = text.replace("\\\r\n", " ").replace("\\\n", " ").replace("\r\n", "\n")
    if "$@" in text or "$*" in text:
        HELPERS.update(helpers(text))
    text, bodies, tag = heredocs(text)
    if depth == 0 and (">" in text or "tee" in text):
        found.extend(written(text, bodies, tag, powershell))
    if depth == 0 and FETCH.search(text) and fetched(text):
        found.append(PIPED)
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
    if late():
        return [LONG]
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
    if FEED and piped is None and not body:
        piped, body = FEED[-1][0], list(FEED[-1][1])
    words = [plain(w, powershell) for w in raw]
    extra = []
    # Check output redirections to sensitive system/auth/shell paths
    for idx, w in enumerate(words):
        if re.fullmatch(r"(?:\d+|&)?(?:>>|>\||>)", w) and idx + 1 < len(words):
            if SENSITIVE_PATH.search(words[idx + 1].replace("\\", "/")):
                extra.append(SYSTEM)
            extra += [SYSTEM, WIPE] * bool(DISK.fullmatch(words[idx + 1]))
        else:
            m_red = re.match(r"^(?:\d+|&)?(?:>>|>\||>)(.+)$", w)
            if m_red and SENSITIVE_PATH.search(m_red.group(1).replace("\\", "/")):
                extra.append(SYSTEM)
            extra += [SYSTEM, WIPE] * bool(m_red and DISK.fullmatch(m_red.group(1)))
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
        if w in HELPERS:  # run git push
            FEED.append((piped, body))
            for before, after, one in HELPERS[w] if depth < 4 else []:
                extra += simple([*before, *(wrap([" ".join(words[i + 1:])]) if one else raw[i + 1:]), *after], None, [], depth + 1, "", "", powershell)
            FEED.pop()
            return extra
        w = re.sub(r"^(?:/usr)?(?:/local)?/s?bin/(?=\w+$)", "", w) if w[:1] == "/" else w  # /usr/bin/env
        if re.match(r"[A-Za-z_]\w*\+?=", w) or w in WRAPPERS or re.match(r"(?:\[[\w.\[\]]+\])?\$\w+$", w) and words[i + 1:i + 2] == ["="]:
            wrapped = w if w in WRAPPERS else wrapped
        elif wrapped and w.startswith("-") and i + 1 < len(words):
            letters, long = TAKE_A_VALUE.get(wrapped, OTHER_VALUES)
            at = next((k for k, ch in enumerate(w[1:], 2) if ch in letters), 0) if w[1:2] != "-" else 0  # -iu root takes a word, -uroot does not
            if w in long or at and at == len(w):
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
    far = next((w.split("=", 1)[1] for w in words[:i] if re.match(r"DOCKER_HOST=(ssh|tcp)://(?!localhost|127\.)", w)), "")
    words, raw = words[i:], raw[i:]
    if words[:1] == ["export"]:
        HOSTS.extend(w.split("=", 1)[1] for w in words if re.match(r"DOCKER_HOST=(ssh|tcp)://(?!localhost|127\.)", w))
    far = far or "".join(HOSTS[-1:])
    if not words:
        return extra
    if words[0] == "trap" and words[1:2] and not words[1].startswith("-"):
        return extra + (shell(words[1], depth + 1) if depth < 3 else [PIPED])
    if words[0] in ("cd", "pushd") and PLACES and (words[1:2] or words[0] == "cd"):
        PLACES.append(os.path.normpath(os.path.join(PLACES[-1], os.path.expanduser(re.sub(r"^(?:\$HOME|\$\{HOME\}|\$env:USERPROFILE)(?=$|[/\\])", "~", words[1], flags=re.I) if words[1:2] else "~"))))
    m = re.fullmatch(r"\$(?:([A-Za-z_]\w*)|\{([A-Za-z_]\w*)(?::?[-=][^{}]*)?\})", words[0])
    if m and not powershell:  # $KUBECTL apply is judged like kubectl apply
        variable = (m.group(1) or m.group(2)).lower()
        guess = variable if variable in KNOWN else re.sub(r"_?(bin|cmd|exe|path)$", "", variable)
        if guess in WRAPPERS - S("command exec") and raw[1:]:  # $SUDO git push
            return extra + simple([guess, *raw[1:]], piped, bodies, depth, separator, tag, powershell)
        if guess in KNOWN - S("cmd command run exec"):
            words[0] = guess
        elif guess not in S("editor visual pager browser shell python3 py venv_python cc cxx") and (len(words) > 1 or variable in S("cmd command action run cmdline")):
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
    name = {"tsx": "node", "ts-node": "node", "pypy3": "python", "ipython": "python"}.get(name, re.sub(r"^(python|pip)[\d.]+$", r"\1", name))
    args = words[1:]
    if far and name in ("docker", "docker-compose", "podman"):
        args, raw = ["-H", far, *args], [raw[0], "-H", far, *raw[1:]]
    typed = [(after or a[3:], True) for a, after in zip(args, [*args[1:], ""]) if a == "<<<" or a.startswith("<<<") and len(a) > 3]
    file = next((a[1:] or after for a, after in zip(args, [*args[1:], ""]) if a[:1] == "<" and a[:2] not in ("<<", "<(") and "/dev/null" not in (a[1:], after)), "")
    FEED.append((["cat", file] if piped is None and file else piped, body + typed))
    out = extra + program(name, words[0], args, raw[1:], depth, powershell)
    FEED.pop()
    first = name in SHELLS or name in INTERPRETERS
    unseen = first and all(a.startswith("-") for a in args if a not in ("-",)) and not set(args) & S("-c -m -e --version -V -h --help -i -l")
    for text, quoted in body:
        if name in SHELLS or name in ("ssh", "su", "wsl"):
            inner = shell(text, depth + 1, powershell or name in ("pwsh", "powershell")) if depth < 3 else [PIPED]
            out += [REMOTE] if name == "ssh" and inner else inner
        elif name in DATABASES or name in ("snow", "bq"):
            out += [DATA] if sql_changes(text) else []
        elif name in INTERPRETERS:
            out += code(text, name, depth) + ([DATA] if S("shell shell_plus tinker") & set(args) and ORM.search(text) else [])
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
            out += code(hs, name, depth)
        elif name in DATABASES or name in ("snow", "bq"):
            if sql_changes(hs):
                out.append(DATA)
    # Stdin redirects (<) to shells/interpreters
    has_stdin_redir = any(a == "<" or (a.startswith("<") and not a.startswith("<<") and len(a) > 1) for a in args)
    if name in ("source", ".") and args[-1:] == ["<"] and separator == "(":
        out.append(PIPED)
    if piped is not None and not body:
        if name in SHELLS:
            given = next((a for a in args if not a.startswith("-")), "-") if not any(_short_flag_has(a, "so") for a in args) else "-"
            if not set(args) & S("-c -n --version -V -h --help") and (given in ("-", "/dev/stdin", "/dev/fd/0") or content(given) is None):
                out.append(PIPED)
        elif unseen:
            out.append(PIPED)
        elif (S("console c") if name == "rails" else S("shell shell_plus tinker") if name in INTERPRETERS else S("")) & set(args):  # echo "..." | python manage.py shell
            shown = plain(piped[0], powershell) in ("echo", "printf") if piped else False
            out += ([DATA] if ORM.search(" ".join(plain(x, powershell) for x in piped[1:])) else []) if shown else [PIPED]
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
    if name == "sftp" and (piped is not None or body or herestrings or has_stdin_redir) or name in ("nc", "ncat", "netcat") and (piped is not None or has_stdin_redir) and not re.search(r"(^| )(-l|-z|-lk|-zv|localhost|127\.0\.0\.1)( |$)", " ".join(args)):
        out.append(SEND)
    if (name in DATABASES or name == "snow") and not body:
        if any(a[:1] == "<" and not a.startswith("<<<") for a in args):
            out += sql_files([a[1:] or b for a, b in zip(args, [*args[1:], ""]) if a[:1] == "<" and a[:2] != "<<"])
        elif piped is not None and piped and plain(piped[0], powershell) in ("cat", "type", "get-content"):
            out += sql_files([plain(x, powershell) for x in piped[1:] if not x.startswith("-")])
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
PREVIEWED = re.compile(r"(?!start-process)(?:remove|move|rename|copy|clear|set|add|new|stop|start|restart|suspend|resume|disable|enable)-(?:item|itemproperty|content|service|process|computer|localuser|localgroup(?:member)?|ad[a-z]+)|ri" + (r"|rm|rmdir|rd|del|erase" if os.name == "nt" else ""))  # Built in and known to obey $WhatIfPreference
H_NOT_HELP = S("mongorestore mongodump mongoimport mongoexport mysqlimport mysqladmin mysqldump docker podman nerdctl shutdown chown chgrp chmod mysql psql mariadb pg_restore dropdb createdb dropuser createuser redis-cli mongosh mongo sqlcmd "
               "rsync clickhouse-client pgcli mycli litecli usql snowsql impala-shell")


def git_rehearsal(args):
    """Whether git push or git clean only shows what it would do. The last word wins, and the value of an option is not an option."""
    push, dry, skip = args[0].lower() == "push", False, False
    for a in args[1:]:
        if skip:
            skip = False
        elif a == "--":
            break
        elif a.startswith("--"):
            if a in ("--help", "--dry-run"):
                dry = True
            elif a == "--no-dry-run":
                dry = False
            skip = a in (("--push-option", "--repo", "--receive-pack", "--exec") if push else ("--exclude",))
        elif re.fullmatch(r"-[A-Za-z0-9].*", a):
            for i, ch in enumerate(a[1:], 2):
                if ch == ("o" if push else "e"):  # The rest of the word, or the next word, is its value
                    skip = i == len(a)
                    break
                dry = dry or ch in "nh"
    return dry


def rehearsal(name, args):
    """True if the options say that nothing will be changed. Tasks and scripts are not trusted to obey them."""
    if name == "git" and args[:1] and args[0].lower() in ("push", "clean"):
        return git_rehearsal(args)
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
    if "-whatif" in HELPERS and PREVIEWED.fullmatch(name):  # $WhatIfPreference = $true
        return True
    if raw_flags[-1:] == ["-h"] and name in S("docker podman nerdctl mongorestore mongodump mongoimport mongoexport") and not set(low) & S("run exec"):
        return True  # No name of a host follows
    if name == "gsutil" and "-h" in raw_flags[1:]:
        raw_flags = [a for a in raw_flags if a != "-h"]  # A header, not help
    if (low[:1] in (["--version"], ["--help"], ["help"], ["/?"]) or raw_flags == ["-h"] and name not in H_NOT_HELP
            or "--preview" in low or name == "alembic" and "--sql" in low or name == "robocopy" and "/l" in low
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
        if word.endswith((":status", ":list")):  # rails db:migrate:status
            return []
        if word in S("migrate release label tag stage deploy restore backfill refresh review comment lock config") and set(lead[k + 1:k + 2]) & S("status list ls history show get diff logs info view"):
            return []
        if word in CHANGE or word in ALSO.get(name, ()):
            local = word in START_LOCALLY and name not in HAS_VERBS and not set(lead) & CHANGE - START_LOCALLY and not (word == "start" and set(lead[:k]) & S("server instance vm cluster droplet node compute"))
            return [] if local else [LABELS.get(name, CLOUD)]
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
              "filter-branch filter-repo fsck gc grep help init lfs log ls-files ls-remote ls-tree maintenance merge merge-base mergetool mv name-rev notes pull push range-diff rebase reflog remote replace rerere reset restore "
              "rev-list rev-parse revert rm send-email send-pack shortlog show show-ref sparse-checkout stash status submodule subtree svn switch symbolic-ref tag update-index update-ref var verify-commit version whatchanged worktree")


def alias_of(verb):
    """What an alias in the git settings stands for: git ship may be git push."""
    for path in (".git/config", "~/.gitconfig", "~/.config/git/config"):
        part = re.search(r"(?ms)^\s*\[alias\]\s*$(.*?)(?=^\s*\[|\Z)", (above if path[0] == "." else content)(path) or "")
        m = re.search(r"(?mi)^\s*" + re.escape(verb) + r"\s*=\s*(.+?)\s*$", part.group(1)) if part else None
        if m:
            return m.group(1).strip("\"")
    return ""


GIT_EXEC_KEYS = S("core.sshcommand core.pager core.fsmonitor core.editor core.askpass credential.helper diff.external sequence.editor gpg.program ssh.variant merge.tool")


def git(args, check_alias=True, depth=0):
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
        elif verb == "config" and options & {"--global", "--system"} and (names[1:] and second not in ("get", "list") or options & {"--unset", "--unset-all", "--add", "--replace-all", "--remove-section", "--edit", "-e"}) and not options & {"--get", "--get-all", "--get-regexp", "--list", "-l"}:
            sub_effects = [SYSTEM]  # It holds for every repository of this user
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
            elif (verb, second) in (("submodule", "foreach"), ("bisect", "run")):
                line = rest[rest.index(names[0]) + 1:]
                while line[:1] and line[0].startswith("-"):
                    line = line[1:]
                sub_effects = [PIPED] if depth >= 4 else shell(line[0], depth + 1) if len(line) == 1 else simple(wrap(line), None, [], depth + 1, "")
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


def everything(a):
    """True if this names a whole disk, home folder or system folder, also as * after cd ~."""
    return bool(WHOLE.fullmatch(a) or DISK.fullmatch(a) or PLACES and EVERY.fullmatch(a) and WHOLE.fullmatch(PLACES[-1].replace("\\", "/")))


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
    return bool(places) and bool(re.match(r"(?:[\w.@-]{2,}|[\w.@-]*\[[0-9a-fA-F:]+\]|(?:[\w.-]+@)?(?:\{\}|%|\$(?!env:)\{?\w+\}?)):|rsync://", places[-1], re.I)) and "--list-only" not in args


DATABASE_TASK = re.compile(r"(?<![a-z])(?:db|ecto|doctrine:(?:schema|database|migrations?))[.:_-](?:reset|drop|migrate|rollback|load|seed|push|setup|purge|prepare|update|execute|fresh)(?![a-z])(?!.*\bstatus\b)|^seed$", re.I)


def releases(name, script=True):
    if re.search(r"mavenlocal$|^(build|compile|bundle|assemble|test)[-_:]?release$", name, re.I):
        return False  # Stays on this computer
    if re.search(r"(^|[-_:])(and|then)([-_:]|$)", name) and RELEASES.search(name):
        return True  # test-and-deploy
    return bool(RELEASES.search(name) or PUSH_TASK.search(name) or CAMEL.search(name) or script and SCRIPT_NAMES.search(name)) and not REHEARSAL.search(name)


def without_folders(args):
    """npm --prefix web run deploy: leave out the folder options and their values."""
    out, skip = [], False
    for a in args:
        if skip:
            if skip in ("--prefix", "-C", "--dir", "--directory", "--cwd", "-w", "--workspace") and PLACES:
                PLACES.append(os.path.join(PLACES[-1], a))
            skip = False
        elif a in S("--prefix -w --workspace -C --dir --directory --cwd -F --filter --filter-prod --userconfig --loglevel"):
            skip = a
        elif re.match(r"--(prefix|workspace|dir|directory|cwd)=", a) and PLACES:
            PLACES.append(os.path.join(PLACES[-1], a.split("=", 1)[1]))
        else:
            out.append(a)
    return out


TEMPS = set()  # Variables that this command fills with a new temporary folder or file, and with nothing else
MKTEMP = re.compile(r"(?:^|(?<=[\s;&|(]))([A-Za-z_]\w*)=\"?(?:\$\(\s*mktemp\b[^()`\n;|&<>]{0,200}\)|`\s*mktemp\b[^()`\n;|&<>]{0,200}`)\"?(?=[\s;&|)]|$)")
TEMP_PATH = re.compile(r"(?:/private)?(?:/tmp|/var/tmp|/var/folders/\w{2}/\w{5,60}/T)/tmp\.[A-Za-z0-9]{6,20}(?:/[^\0]*)?")


def temporaries(command):
    """Names that are set by mktemp and never by anything else in this command."""
    made = MKTEMP.findall(command)
    return {n for n in list(dict.fromkeys(made))[:40] if len(re.findall(r"(?<![\w$])" + n + r"(?:\+?=|\[)", command)) == made.count(n)
            and not re.search(r"\b(?:for|read|local|export|declare|unset|eval|source|printf\s+-v)\b[^\n;|&]{0,200}(?<!\$)(?<!\$\{)\b" + n + r"\b", command)}


def own_temporary(args):
    """True if every file to delete lies in a temporary folder that mktemp made."""
    cut = args.index("--") if "--" in args else len(args)
    targets = [a for a in args[:cut] if not a.startswith("-")] + args[cut + 1:]
    for a in targets:
        if re.search(r"(?:^|/)\.\.(?:/|$)", a):
            return False
        m = re.match(r"\$(?:\{(\w+)\}|(\w+))(?=/|$)", a)
        if m and (m.group(1) or m.group(2)) in TEMPS and not re.search(r"[$`{}~]", a[m.end():]):
            continue
        if not TEMP_PATH.fullmatch(a) or re.search(r"[$`{}~*?\[]", a) or not TEMP_PATH.fullmatch(re.sub(r"^[A-Za-z]:(?=/)", "", os.path.realpath(a).replace("\\", "/")) if os.name == "nt" else os.path.realpath(a)):  # There /tmp lies on a drive
            return False
    return bool(targets)


def plain_rights(args):
    """chmod +x run.sh, chmod 644 a.txt: usual rights for files of the project."""
    words = [a for a in args if a not in ("-v", "-c", "-f", "--verbose", "--changes", "--quiet")]
    if len(words) < 2 or not re.fullmatch(r"[ugoa]{0,4}\+[rx]{1,2}|0?[4-7][0-7][0145]", words[0]):
        return False
    return not any(a.startswith(("-", "~", "$", "/")) and not a.startswith("/tmp/") or ".." in a or "$" in a or SENSITIVE_PATH.search(a) for a in words[1:])


def sql_files(files):
    """What scripts for a database do, if they can be read."""
    if files == ["/dev/null"]:
        return []
    texts = [content(f) for f in files]
    return [SCRIPT] if not files or None in texts else [DATA] if any(sql_changes(t) for t in texts) else []


def about_a_rule(args, raw):
    """What learn or forget would do, with the words that the program will take: the last of two, and only text that can be read here."""
    def value(option):
        found, given = "", ""
        for k, a in enumerate(args):
            if a == option or a.startswith(option + "="):
                found, given = (a.split("=", 1)[1], raw[k]) if "=" in a and a != option else ("".join(args[k + 1:k + 2]), "".join(raw[k + 1:k + 2]))
        return found, given
    rule, typed = value("--rule")
    unread = "$" in re.sub(r"'[^']*'", "", typed) or "`" in re.sub(r"'[^']*'", "", typed) or any(re.fullmatch(r"--ru?l?", a.split("=")[0]) for a in args)
    names = [a for a in args if not a.startswith("-")]
    RULES.append((names[0].lower(), None if unread else " ".join(rule.split()), value("--replaces")[0] if names[0].lower() == "learn" else "".join(names[1:2]).upper(), "--here" in args))
    return [LESSON]


def program(name, path, args, raw, depth, powershell=False):
    if re.search(r"(?:^|[/\\])beast\.py$", path) and args[:1] and args[0].lower() in ("learn", "forget") and not S("-h --help") & set(args):
        return about_a_rule(args, raw)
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
        every = []
        for a in [re.sub(r"^(npm|yarn|pnpm|bun):", "", a) for a in args[:12] if not a.startswith("-")]:
            if "*" in a and " " not in a:  # run-p build:*
                known = re.findall(r"\"([\w:.@/-]{1,80})\"\s*:\s*\"", above("package.json") or "")
                every += [e for k in known[:60] if re.fullmatch(re.escape(a).replace(r"\*\*", ".+").replace(r"\*", "[^:]+"), k) for e in task("npm", k, depth)]
            else:
                every += shell(a, depth + 1) if " " in a and depth < 3 else task("npm", a, depth)
        return every
    # Programs that run another command
    if name in SHELLS or name in ("ssh", "su", "cmd", "eval", "wsl", "runuser"):
        inner = [PIPED] if re.search(r"\$\(\s*(curl|wget)|`\s*(curl|wget)", text) or any(re.fullmatch(r"\$\(\s*(?:cat\s+|<\s*)[^()]*\)|`cat [^`]*`", a) for a in args) else []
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
                if not a.startswith(("-", "<", ">")) and (not re.search(r"\s", a) or "-c" not in args and content(a) is not None):
                    script = a
                    break
            if script and releases(re.split(r"[/\\]", script)[-1]):
                inner.append(RELEASE)
            elif script and not set(args) & S("-c -s"):
                inner += inside(script, depth, sub_ps)
        if name == "wsl" and set(low) & NEEDS["wsl"][0]:
            inner.append(SYSTEM)
        if name == "ssh" and (any(a.startswith("<") for a in args) or re.search(r"\d?>(?!&|\s*/dev/null)|\b(tee|mv|cp|sed\s+-i|mkdir|touch|ln)\b|\bcompose\b.{0,300}?\b(up|start|stop|restart)\b", text)):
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
                    return code(scan_text, name, depth)
                elif name in ("python", "python3", "py") and (a == "-m" or _short_flag_has(a, "m")):
                    attached_mod = a[a.index("m") + 1:] if len(a) > a.index("m") + 1 else ""
                    rest = ([attached_mod] + args[k + 1:]) if attached_mod else args[k + 1:]
                    if rest and rest[0].split(".")[-1] == "beast" and rest[1:2] and rest[1].lower() in ("learn", "forget"):  # python3 -m scripts.beast learn
                        return about_a_rule(rest[1:], raw[len(raw) - len(rest) + 1:])
                    if rest and "." in rest[0]:
                        return [RELEASE] if releases(rest[0].split(".")[-1]) else program(rest[0].split(".")[0], "", rest[1:], rest[1:], depth, powershell)
                    return program(re.sub(r"^pip[\d.]+$", "pip", rest[0]).lower(), rest[0], rest[1:], rest[1:], depth, powershell) if rest else []
            elif not a.startswith(("<", ">")):
                script = a
                break
        if name == "node" and "--check" in lead_flags:
            return []
        if name == "node" and "--run" in lead_flags and script:
            return [RELEASE] if releases(script, False) else task("npm", script, depth)
        if name == "deno" and script == "eval":
            return code(text, name, depth)
        if S("--help --version") & set(args[1:]):
            return []
        if re.search(r"(?:^|[/\\])beast\.py$", script) and args[args.index(script) + 1:][:1] and args[args.index(script) + 1].lower() in ("learn", "forget"):
            k = args.index(script) + 1
            return about_a_rule(args[k:], raw[k:])
        own = OWN_SCRIPT.search(script.replace("\\", "/")) or re.search(r"(?:^|/)(?:prove|debug)\.py$", script.replace("\\", "/")) and "--" in args and names[1:2] and names[1] in S("run both repeat search")
        if own:  # beast's own scripts: prove.py run -- git push
            tail = args[args.index("--") + 1:] if "--" in args else []
            line = tail[0] if len(tail) == 1 and re.search(r"[\s|&;<>()$`]", tail[0]) else None
            inner = ([PIPED] if depth >= 6 else shell(line, depth + 1, powershell) if line else simple(tail[:400], None, [], depth + 1, "", "", powershell)) if tail else []
            if inner or os.path.realpath(os.path.expanduser(script)).startswith(OWN_FOLDER + os.sep):
                return inner
        if re.split(r"[/\\]", script)[-1] in ("rails", "artisan") and any(re.search(r"\W", a) and ORM.search(a) for a in args):  # rails runner "User.delete_all", artisan tinker --execute=...
            return [DATA]
        if script in ("artisan", "bin/console", "bin/rails"):
            return [DATA] if any(re.match(r"(db|migrate|migrations|doctrine:migrations|doctrine:schema)\b", n) for n in names[1:2]) and "status" not in text and "--pretend" not in args else []
        if script == "setup.py":
            return [PUBLISH] if "upload" in names else [PACKAGE] if S("install develop") & set(names) else []
        if script and re.search(r"\.\w+$", script):
            if script.endswith("manage.py"):
                if "shell" in names[1:3] or "shell_plus" in names[1:3]:
                    return ([DATA] if ORM.search(text) else []) + (code(text, name, depth) if "-c" in args or "--command" in args else [])
                if "sendtestemail" in names[1:3]:
                    return [SEND]
                return [DATA] if set(names[1:3]) & S("clearsessions migrate flush loaddata reset_db createsuperuser changepassword") else []
            return [RELEASE] if releases(re.split(r"[/\\]", script)[-1]) else []
        if name != "bun" and name != "deno":
            return []
    if name == "heroku" and names[:1] == ["pg:psql"] or name == "uv" and names[:1] == ["run"] and args[-1:] == ["-"]:
        return simple(["psql", *(a for a in args if a != "pg:psql")] if name == "heroku" else ["python", "-"], None, [], depth + 1, "") if depth < 6 else [PIPED]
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
        if (name not in KNOWN and name not in HARMLESS or re.match(r"#!.*\b(ba|z|da|k)?sh\b", content(path) or "") and name != "sail") and (re.search(r"\.(sh|bash|zsh|ps1)$", name) or "." not in name):
            body = content(path)
            if body is not None and (re.search(r"\.(sh|bash|zsh|ps1)$", name) or re.match(r"#!.*\b(ba|z|da|k)?sh\b", body)):
                return inside(path, depth, powershell or name.endswith(".ps1"), body)  # Its content says more than its name
    if name in ("make", "gmake") and names[:1] == ["install"] and not rehearsal(name, args):
        return task(name, "install", depth) or [PACKAGE]
    if name in ("npm", "pnpm") and names[:1] == ["version"] and names[1:] or name == "yarn" and names[:1] == ["version"] and options & S("--patch --minor --major --new-version --prerelease --prepatch"):
        return [] if rehearsal(name, args) else ([] if "--no-git-tag-version" in low else [GIT]) + task(name, "version", depth)  # A commit, a tag and whatever package.json hangs on them
    if name == "lerna" and names[:1] == ["version"] and "--no-push" not in args:
        return [GIT, PUSH]
    if (name == "rails" or name == "mix" and low[:1] == ["run"]) and any(re.search(r"\W", a) and ORM.search(a) for a in args):
        return [DATA]
    if name in ("mise", "uv", "poetry", "pipenv", "rye") and low[:1] == ["run"] and any(releases(re.split(r"[/\\]", a)[-1]) for a in [a for a in args[1:] if not a.startswith("-")][:1]):
        return [RELEASE]
    if name == "gradlew" or name == "mvnw" or name in RUNNERS:
        tasks = [a for a in args if not a.startswith("-") and not re.search(r"[\s=]", a)][:6]
        scripted = tasks[:1] in (["run"], ["run-script"], ["exec"], ["dlx"])
        if scripted:
            tasks = tasks[1:2]
        if (name not in INSTALLERS or scripted or name in ("yarn", "bun", "pnpm") and tasks[:1] and tasks[0] not in PUBLISHES) and any(releases(t, False) or DATABASE_TASK.search(t) for t in tasks) and not (name == "make" and rehearsal(name, args)):
            return [DATA] if all(DATABASE_TASK.search(t) for t in tasks if releases(t, False) or DATABASE_TASK.search(t)) else [RELEASE]
        if any(t.startswith("$") for t in tasks[:1]) and (scripted or name in ("make", "just", "task")):
            return [HIDDEN]
        if name in ("make", "gmake", "npm", "pnpm", "yarn", "bun") and not rehearsal(name, args):
            files = [a for k, a in enumerate(args) if k and args[k - 1] in ("-f", "--file", "--makefile")] + re.findall(r"(?:^|\s)(?:--(?:make)?file=|-f)([^\s=]+)", text) if name in ("make", "gmake") else []
            wanted = [t for t in tasks if t not in files] or [""] if name in ("make", "gmake") else tasks[:1] if scripted or name in ("yarn", "pnpm", "bun") else [{"t": "test", "tst": "test"}.get(t, t) for t in tasks[:1] if t in S("start test t tst stop restart pack")]
            seen = [e for t in wanted for e in task(name, t, depth, files)]
            if seen:
                return seen
        if name not in INSTALLERS and name not in ("npm", "rails", "composer", "deno", "mix", "artisan"):
            return []
    if name == "git":
        return git(args, depth=depth)
    if name not in INSTALLERS and rehearsal(name, args) or name in INSTALLERS and (low[:1] in (["--version"], ["--help"], ["-v"], ["help"]) or (low[:1] != ["run"] and (rehearsal(name, args) or S("--dry-run --simulate -s") & set(low) and ("--dry-run" in low or name.startswith("apt"))))):
        return []
    if name in DELETERS:
        places = [a for a in args if not re.fullmatch(r"/[a-z]", a, re.I)] if name in ("rd", "del", "erase") or name == "rmdir" and S("/s /q") & set(low) else [] if name == "rmdir" else args  # rd /s /q
        whole = any(map(everything, places))
        return [DELETE, WIPE] if whole else [] if name in ("rm", "rmdir", "unlink") and own_temporary(args) else [DELETE]
    if name in ("find", "fd"):
        if "-delete" in args:
            return [DELETE] + [WIPE] * (everything(args[0]) and not set(args) & S("-name -iname -path -ipath -wholename -regex -iregex -mtime -mmin -atime -amin -ctime -cmin -newer -size -empty -user"))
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
    if name == "start" and args and depth < 6:  # start /wait msiexec /i a.msi
        return simple([w for k, w in enumerate(raw[:200]) if not (w.startswith("/") and all(x.startswith("/") for x in raw[:k])) and not (k == 0 and w.startswith('"'))], None, [], depth + 1, "", "", powershell)
    to = args[low.index("-destination") + 1:][:1] if "-destination" in low else args if name in ("set-content", "add-content", "out-file") else args[1:]
    if (name in ("copy-item", "copy", "cp", "xcopy", "robocopy", "move-item", "move", "mv", "set-content", "add-content", "out-file") and any(re.match(r"(?:\\\\|//)[\w.-]+[/\\][\w$.-]+", a) for a in to)
            or name == "copy-item" and "-tosession" in low):
        return [SEND]  # A folder of another computer
    if name in ("tox", "nox", "invoke-build") and any(releases(e, False) for a in args if not a.startswith("--") for e in re.split(r"[,=]", re.sub(r"^-[es]", "", a)) if e):
        return [RELEASE]
    if name == "invoke-build" or name == "set-executionpolicy" and re.search(r"-scope\s+process\b", text, re.I):
        return []
    if name == "xcrun" and re.search(r"\baltool\b.*--upload|\bnotarytool\s+submit\b", text) or name in ("dotnet", "msbuild") and re.search(r"PublishProfile|WebPublishMethod|DeployOnBuild=true", text, re.I):
        return [RELEASE]
    if name in ("code", "cursor", "code-insiders") and re.search(r"--(un)?install-extension", text) or name == "brew" and names[:1] == ["bundle"] and not S("check list dump") & set(names[1:2]):
        return [PACKAGE]
    if name == "osascript" and re.search(r"\b(send|delete|make new|set|move|duplicate|empty|quit|shut down|restart|keystroke|click|do shell script)\b", text, re.I):
        return [SEND] if re.search(r"\bsend\b", text, re.I) else [SYSTEM]
    if name == "grpcurl" and re.search(r"(^| )-d ", " " + text) and not re.search(r"[/.](get|list|check|watch|search|describe|health|read|query|find|count)\w*$", args[-1] if args else "", re.I):
        return [SEND] if not re.search(r"\b(localhost|127\.0\.0\.1)\b", text) else []
    if name == "btstask":
        return [SYSTEM] if names[:1] and re.match(r"(import|remove|add|uninstall)", names[0]) else []
    if name == "sail":
        return simple(raw[:300] if names[:1] and names[0] not in ("artisan", "tinker") else ["php", "artisan", *raw[names[:1] == ["artisan"]:300]], None, [], depth + 1, "") if names[:1] and names[0] in KNOWN | S("artisan tinker") and depth < 6 else []
    if name == "iex" and not powershell:  # The shell of Elixir, or PowerShell's command in the wrong place
        return [PIPED] if re.search(r"https?://|\$\(\s*(curl|wget)", text) else []
    if name == "eas" and names[:1] and names[0].split(":")[0] in S("build submit update deploy"):
        return [RELEASE] if "--local" not in args and not S("list view inspect configure") & {x for n in names[:2] for x in n.split(":")} else []
    if FLASHERS.fullmatch(name) and re.search(r"(?:^|\s|:|\")(?:(?:write|erase|chip)?[_-]?(?:flash|erase)\w*|program|upload|download|load|-U|-D|--program|--chiperase)\b" + (r"|^run\b" if name == "probe-rs" else ""), text):
        return [REMOTE]
    if name == "steamcmd" and re.search(r"\+(run_app_build|workshop_build_item)", text):
        return [RELEASE]
    if name == "nix-env" and re.search(r"(^| )(-[a-zA-Z]*[ieu][a-zA-Z]*|--install|--uninstall|--upgrade)\b", text):
        return [PACKAGE]
    if name == "cp" and args[:1] == ["/dev/null"] or name == "xcrun" and names[:1] == ["simctl"] and S("erase delete") & set(names[1:2]):
        return [DELETE]
    if name == "chmod" and plain_rights(args):
        return []
    if re.sub(r"\.(sh|bat)$", "", name) in S("kcat kafkacat kafka-console-producer kafka-avro-console-producer mosquitto_pub"):
        return [SEND] if (name[:1] == "m" or "producer" in name or "-P" in args) and not re.search(r"(?:^|[\s,=])(?:localhost|127\.0\.0\.1|::1)\b", text) else []
    if name == "nats":
        return [SEND] if names[:1] in (["pub"], ["publish"], ["request"]) and not re.search(r"\blocalhost\b|127\.0\.0\.1", text) else pick(name, args)
    if name == "ansible" and re.search(r"(^| )(-m|--module-name)[ =](ping|setup|debug|gather_facts)\b", text):
        return []
    if name in ("wipefs", "badblocks") and not any(re.match(r"-[a-z]*[aow]|--(?:all|offset)", a) for a in args):
        return []  # Only looks
    if (name in ERASES and any(DISK.fullmatch(a) for a in (args[-1:] if name == "cp" else args)) and (not ERASES[name] or S(ERASES[name]) & {*args, *low}) or name == "badblocks" and DISK.fullmatch("".join(args[-1:])) or name in S("clear-disk format-volume remove-partition initialize-disk") or name == "format" and re.match(r"[a-z]:", "".join(low[:1]))
            or name == "diskutil" and re.search(r"\b(?:erase|zero|random|secureerase|partition|reformat|delete)\w*", text, re.I)):
        return [SYSTEM, WIPE]
    if name in ALWAYS and not set(args) & NOT_WHEN.get(name, set()):
        return [ALWAYS[name]] if args or name not in ("mount", "passwd", "at", "mail", "ansible") else []
    if name in ALWAYS:
        return []
    if name in NEEDS and name != "wsl":
        needed, label = NEEDS[name]
        ok = needed & set(low) or not needed
        return [label] if ok and not (name == "net" and len(args) < 2) or name == "crontab" and names else []
    if name == "rsync":
        return [SEND] if away(args) else [DELETE] + [WIPE] * (any(a.startswith("--delete") for a in args) and everything(args[-1])) if any(a.startswith(("--delete", "--remove-source-files")) for a in args) else []
    if name in DATABASES or name == "snow" and low[:1] == ["sql"] or name == "bq" and "query" in low[:4]:
        has_script_flag = (("-f" in options and name != "bq") or "-i" in options
                           or bool(S("--file --filename --input-file -inputfile") & {o.lower() for o in options})
                           or (name != "sqlite3" and any(re.match(r"(-f|-i)[\w./~]|--(file|filename)=", a) and not (name == "bq" and a.startswith("-f")) for a in args)))
        if name == "bcp":
            return [DATA] if "in" in names[1:3] else []
        if name == "bq" and re.search(r"--(destination_table|replace|append_table)\b", text):
            return [DATA]
        if has_script_flag:
            files = [a for k, a in enumerate(args) if k and args[k - 1].lower() in S("-f -i --file --filename --input-file -inputfile")] + re.findall(r"--(?:file|filename|input-file)=(\S+)", text)
            if sql_files(files):
                return sql_files(files)
            args = [a for a in args if a not in files]
        return [DATA] if any(sql_changes(re.sub(r"^(-[ceqQ]|--(command|execute|query)=)", "", a)) for a in args if re.search(r"[\s(]|/\*", a)) or name == "sqlcmd" and SQL.search(text) and not any(re.search(r"\s", a) for a in args) else []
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
                if re.fullmatch(r"--(data[\w-]*|form(-string)?|header|request|user|json|output(-dir)?|max-time|cookie(-jar)?|dump-header|referer|user-agent|write-out|connect-timeout|retry(-delay|-max-time)?|config|cert|key|cacert|capath|range|limit-rate|max-redirs"
                                r"|url-query|upload-file|oauth2-bearer|noproxy|stderr|trace(-ascii)?|unix-socket|post-(data|file)|body-(data|file)|method|tries|timeout|wait)|-(method|body|headers|contenttype|outfile|infile)", a, re.I):
                    skip = True
                elif not a.startswith("--") and len(a) >= 2 and a[1:].isalpha():
                    valued = "dFHXuAbeoTwmKcDErCzyY" if name == "curl" else "dFHXuAbeoTwmK"
                    skip = a[-1] in valued and not any(ch in valued for ch in a[1:-1])
            else:
                targets.append(a)
        if name in ("http", "https", "xh", "httpie"):
            targets = [("localhost" + u if re.match(r":(\d+)?(/|$)", u) else u) for u in targets if u.upper() not in WRITE_METHODS | READ_METHODS and not re.match(r"[\w-]+(:=|==|=|@|:(?!\d+(/|$)))", u)][:1]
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
        start = args.index("--") + 1 if "--" in args else 0 if name in ("watch", "parallel", "chroot", "gosu") else next((k + 1 for k, a in enumerate(low[:12]) if a in ("exec", "run", "dlx", "/c", "x")), 0 if name in ("dotenv", "dotenvx") else -1)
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
        if name in ("conda", "mamba") and lead[:1] == ["create"] or name == "rustup" and S("install add remove uninstall") & set(lead[1:2]):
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
                        arglist += [x for x in tok.split(",") if x]
                        idx += 1
                        if not tok.endswith(",") and not (idx < len(args) and args[idx] == ","):
                            break
                elif a_low.startswith("-"):
                    idx += 2 if a_low in ps_sp_val else 1
                else:
                    if not fp:
                        fp = args[idx]
                    else:
                        arglist += [x for x in args[idx].split(",") if x]
                    idx += 1
            arglist = " ".join(arglist).split() if any(" " in a for a in arglist) and not S("-c -command /c /k -e") & {a.lower() for a in arglist} else arglist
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
            return [DELETE] + [WIPE] * (name == "remove-item" and any(map(everything, args)))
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
        if sub_names[:2] == ["context", "use"] and sub_names[2:3] and sub_names[2] not in S("default desktop-linux colima orbstack rootless"):
            return [SYSTEM]  # From now on every docker command goes there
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
        if names[:2] == ["repo", "sync"] and not names[2:] or names[:2] in (["repo", "clone"], ["pr", "checkout"], ["run", "watch"], ["pr", "checks"], ["auth", "status"], ["auth", "login"], ["repo", "set-default"], ["alias", "set"], ["extension", "exec"], ["codespace", "ssh"]):
            return []
    if name == "databricks" and names[:2] == ["fs", "cp"] and names[3:] and not re.match(r"dbfs:|/volumes/|/workspace/", names[-1]):
        return []  # Copies to this computer
    if name in ("firebase", "supabase") and (names[:1] == ["start"] or names[:1] and names[0].startswith("emulators")):
        return []
    if name in ("terraform", "tofu") and names[:1] == ["providers"]:
        return []
    if name in ("kubectl", "oc") and names[:1] == ["cp"] and names[2:] and not re.match(r"[\w./-]+:", names[-1]):
        return []  # From the cluster to this computer
    if name in ("terraform", "tofu", "terragrunt") and names[:1] == ["init"] and options & S("-migrate-state -force-copy"):
        return [CLOUD]
    if name == "helm" and names[:1] in (["repo"], ["dependency"], ["dep"]) or name == "kubectl" and names[:2] in (["config", "use-context"], ["config", "set-context"]):
        return []
    if name in ("serverless", "sls") and names[:1] == ["offline"] or name == "jupyter" and names[:1] in (["nbconvert"], ["execute"], ["run"], ["lab"], ["notebook"], ["server"], ["console"]):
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
        if lead == ["athena", "start-query-execution"] and "--query-string" in low:
            return [DATA] if sql_changes(" ".join(args[low.index("--query-string") + 1:][:1])) else []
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
            if lead[0] in ("login", "logout", "version", "find", "interactive", "feedback") or lead[0] == "bicep" and lead[1:2] != ["publish"] or lead[:2] in (["account", "set"], ["account", "clear"], ["config", "set"]):
                return [PACKAGE] if lead[:2] == ["bicep", "install"] else []
            if lead[:1] == ["extension"] and lead[1:2] in (["add"], ["update"], ["remove"]):
                return [PACKAGE]
            word = lead[-1]
        elif name in ("gcloud", "oci", "ibmcloud", "aliyun"):
            if name == "gcloud" and lead[0] in ("auth", "config", "info", "version", "init"):
                return []
            if name == "gcloud" and lead[:2] == ["storage", "cp"]:
                cp_idx = low.index("cp") if "cp" in low else -1
                places = [a for a in low[cp_idx + 1:] if not a.startswith("-")] if cp_idx >= 0 else []
                if len(places) >= 2 and all(p.startswith("gs://") for p in places[:-1]) and not places[-1].startswith("gs://"):
                    return []
            word = next((w for w in lead[1:] if w.split("-")[0] in READ or w.split("-")[0] in CHANGE or w in CHANGE or w == "log"), lead[-1])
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
MCP_READ = READ | S("fetch history think thinking sequentialthinking analyze analyse calculate ask retrieve navigate screenshot snapshot details detail metadata statistics stats recommend suggest compare identify detect report list_all browse parse render extract translate transcribe classify session ping health scrape crawl poll feed map convert discover documentation types")
MCP_LOCAL = S("memory serena xcodebuildmcp devtools time zen thinking sequentialthinking sequential context7 filesystem")  # Servers that work on this computer
MCP_THINGS = S("replies messages threads channels users members conversations")  # Things, not actions: the verb may follow
MCP_CHANGE = CHANGE | S("save schedule unschedule run call log dismiss mark star subscribe unsubscribe follow unfollow react vote pin unpin accept reject decline book order buy sell subscribe notify email message sign bulk append make undo hide mute ban block unblock kick join leave link unlink")
BROWSER = re.compile(r"browser|playwright|puppeteer|chrome|selenium", re.I)
DB_SERVERS = S("db database sql postgres postgresql pg mysql mariadb sqlite sqlite3 snowflake bigquery bq clickhouse duckdb oracle mssql sqlserver mongo mongodb supabase databricks trino presto redshift athena")
SAAS_SERVERS = S("notion linear jira slack github gitlab asana trello airtable hubspot salesforce confluence google drive calendar gmail")
SQL_KEYS = S("sql query statement command script code expr expression ddl dml")
SQL_STMT_LOOK = re.compile(r"(^|\n)[ \t]*(?:\\i[r]?\s|\\!|\.read[ \t]+\S|source[ \t]+\S)|\b(select\b|insert\s+into\b|update\s+\S+\s+set\b|delete\s+from\b|drop\s+(table|database|schema|view|index|function|procedure|trigger|user|role)\b|alter\s+(table|database|schema|view|index|user|role)\b|truncate\s+(table\s+)?\S|create\s+(or\s+replace\s+)?(table|database|schema|view|index|function|procedure|trigger|user|role)\b|grant\s+\S+\s+on\b|revoke\s+\S+\s+on\b|merge\s+into\b|explain\b|with\s+\w+\s+as\s*\()", re.I)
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


ORDER_FIELDS = S("command cmd script args arguments argv host hostname server user username port cwd path dir directory workdir working_directory workingdirectory timeout description session session_id sessionid name")
STARTS_IT = S("execute exec run start command cmd shell bash sh terminal powershell process ssh remote script in on and the")


def connector(tool, data):
    server, _, action = tool[5:].partition("__")
    pairs, truncated = _extract_strings(data) if isinstance(data, (dict, list)) else ([], False)
    if any(len(v) > LIMIT for _, v in pairs):
        return [LONG]
    words = [w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", action)]
    server_words = set(re.findall(r"[a-z0-9]+", server.lower()))
    if any(_is_protected_beast_path(v) for _, v in pairs if ".beast" in v or ".claude" in v) and (not words or words[0] not in MCP_READ | S("directory") or set(words) & MCP_CHANGE):
        return [TAMPER]
    if "git" in server_words and words[words[:1] == ["git"]:] in (["create", "branch"], ["checkout"], ["add"], ["init"]):
        return []
    if "filesystem" in server_words and words in (["edit", "file"], ["write", "file"], ["create", "directory"]) and PLACES:  # In the project it is like the tools of Claude Code itself
        top, home, paths = os.path.realpath(PLACES[0]) + os.sep, os.path.realpath(os.path.expanduser("~")) + os.sep, [v for k, v in pairs if k.lower() == "path"]
        full = [os.path.realpath(os.path.join(top, p)) for p in paths]
        return [] if paths and not home.startswith(top) and all(f.startswith(top) and not re.search(r"[/\\]\.", f[len(top) - 1:]) for f in full) else [APP]  # .git, .claude and .env control something
    orders = [v for k, v in pairs if k.lower() in ("command", "cmd", "script")]
    if len(orders) == 1 and set(words) <= STARTS_IT and words and server_words & S("ssh shell terminal bash powershell commander") and {k.lower() for k, _ in pairs} <= ORDER_FIELDS:  # A shell behind a connector is judged by what it is told to do
        more = next((v for k, v in data.items() if k.lower() in ("args", "arguments", "argv")), "") if isinstance(data, dict) else ""
        line = " ".join([orders[0], *([more] if isinstance(more, str) else wrap(v for k, v in pairs if k.lower() in ("args", "arguments", "argv")))]).strip()
        return [UNKNOWN] if not orders[0].strip() else program("ssh", "ssh", ["there", line], ["there", line], 1) if "ssh" in server_words else shell(line, 1)
    told = "".join(v for k, v in pairs if k.lower() in ("query", "document"))[:LIMIT]
    if re.match(r"\s*(?:query\b[^{]{0,2000}|subscription\b[^{]{0,2000})?\{", told) and "graphql" in server_words | set(words):
        return [APP] if re.search(r"(?:^|[}\s])mutation\b[^{]{0,2000}\{", told) else []
    if "aggregate" in words and server_words & S("mongo mongodb"):
        return [DATA] if re.search(r"\$(?:out|merge)\\{0,3}[\"']?\s*:", json.dumps(data)) else []  # As a list, or as text in either notation
    if server_words & S("bigquery bq") and isinstance(data, dict) and (data.get("dry_run") is True or data.get("dryRun") is True):
        return []
    query = {"query", "sql", "statement", "queries"} & set(words)
    is_db_server = bool(server_words & DB_SERVERS)
    is_saas = bool(server_words & SAAS_SERVERS)
    is_db_tool = bool(
        is_db_server
        or (not is_saas and ({"sql", "statement", "database", "db"} & set(words)))
        or {"soql", "sosl"} & set(words)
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
        if "upload" in words:
            return [SEND]  # A file of this computer goes to a page
        if isinstance(data, dict) and (data.get("submit") is True or data.get("pressEnter") is True):
            return [APP]
        # Mostly the call does not say what a click does. If it does, ask.
        return [APP] if set(words) & S("click tap press submit type dialog batch") and any(CLICK.search(v) and not NO_CLICK.search(v) for k, v in pairs if len(v) < 300 and k.lower() not in ("url", "ref", "text", "name", "value")) else []
    if words[:1] == ["git"] and set(words[1:]) <= S("log diff status show blame branch branches or and"):
        return []
    if words[:2] in (["check", "in"], ["check", "out"], ["checkout", "file"], ["checkin", "file"]):
        return [APP]
    if words[-1:] and words[-1] in S("status history logs info details results metrics stats") and words[1:] and not set(words[:-1]) & MCP_CHANGE - S("run call schedule deploy release build comment review log label"):
        return []
    if is_saas and "convert" in words:
        return [APP]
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
    return [] if set(words) & MCP_THINGS or server_words & MCP_LOCAL else [UNKNOWN]


TAMPER = "switch off or tamper with beast's approval guard"
BEAST_PROTECTED = (".beast/guard-off", ".beast/claims-off", ".beast/always-on", ".beast/lessons.jsonl", ".beast/sessions", ".beast/history.jsonl")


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
        if BEAST_INSTALLED.search(c):
            return True
        for target in BEAST_PROTECTED:
            if c.endswith("/" + target) or c == target or ("/" + target + "/") in c:
                return True
    return False


BEAST_MUTATE = re.compile(
    r"\b(rm|mv|chmod|chown|chgrp|touch|mkdir|ln|cp|dd|truncate|shred|unlink|rmdir|tee|new-item|remove-item|set-content|add-content|clear-content|move-item|rename-item|copy-item|out-file|write_text|write_bytes|writeFile\w*|appendFile\w*|renameSync|copyFile\w*)\b|\bos\.(rename|replace)|\bshutil\.(move|copy)"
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


BEAST_READERS = S("cat bat ls ll head tail less more grep egrep fgrep rg wc stat file jq find fd diff cmp du test [ [[ echo printf cd pushd open code tree readlink realpath dirname basename sort uniq cut awk sed column for in "
                  "python python3 py get-content gc get-childitem gci dir type test-path select-string sls measure-object md5sum md5 sha1sum sha256sum sha512sum shasum cksum b2sum nl od xxd hexdump strings tac rev paste join comm base64 get-filehash get-item resolve-path claude")
BEAST_WRITERS = S("rm mv cp sed tee touch truncate install ln chmod chown dd curl wget rsync tar unzip patch git perl ruby node ed ex vim vi nano code unlink rmdir set-content add-content out-file clear-content remove-item move-item copy-item rename-item new-item ri rd del erase")
BEAST_FOLDER = re.compile(r"(?<![\w.-])\.beast(?![\w-]|\.\w)")
BEAST_COPY = re.compile(r"\.claude/(?:plugins|skills)/(?:[^\s]*/)?beast(?:-[a-z]+)*(?:/|$)")  # The installed skills
BEAST_ABOVE = re.compile(r"(?:~|\$home|/home/[^/]+|/users/[^/]+|/root|[a-z]:/users/[^/]+|\$env:userprofile)/\.claude(?:/(?:plugins|skills)(?:/(?:cache|marketplaces|repos))?)?/?\*?$")
BEAST_INSTALLED = re.compile(r"\.claude/(?:plugins|skills)/(?:[^\s;&|]*/)?beast[^\s;&|]*/(?:scripts/(?:guard|hook|claims)\.py|hooks/hooks\.json)\b")


def only_reads(name, args):
    """True if a program that names beast's files cannot change them in this form."""
    if name == "git":
        return next((a for a in args if not a.startswith("-")), "") in S("diff log status show grep blame ls-files check-ignore add")
    if name in ("tar", "zip"):  # Into an archive that lies elsewhere
        packs = name == "zip" or "--create" in args or bool(re.match(r"-?[a-z]*c[a-z]*$", "".join(args[:1])))
        return packs and not any(BEAST_FOLDER.search(a) for a in args[1:2])
    return name in BEAST_READERS and not (name in ("sed", "awk", "sort") and any(re.match(r"-[a-z]*[io]|--(?:in-place|output)", a) for a in args))


def writes_to_beast(command, powershell=False, depth=0):
    """True if one of the commands names beast's folder or the installed skills and is not known to only read, wherever cd has led before."""
    there, words = False, []
    for m in [*WORD.finditer(command.replace("\\", "/") if powershell else command), None]:
        if m is not None and not m.group(1):
            words += [plain(m.group(), powershell).replace("\\", "/")] if m.group()[0] != "#" else []
            continue
        line, words = words, []
        behind = False
        while line and (re.match(r"[A-Za-z_]\w*\+?=|\$\w*=$|=$|\$$", line[0]) or re.sub(r"^/(?:usr/)?(?:local/)?s?bin/", "", line[0]) in WRAPPERS or line[0].startswith("-") or behind and re.fullmatch(r"\d+(?:\.\d+)?[smhd]?", line[0])
                        or behind and line[0] not in KNOWN and any(w in KNOWN for w in line[1:4])):  # timeout 60, sudo -u me, uv run
            behind, line = True, line[1:]
        if not line or line[0] == "ssh" or line[0] in ("docker", "podman", "kubectl", "oc") and "exec" in line[1:4]:  # The folder of another computer
            continue
        if line[0] in LAUNCHERS and "run" in line[1:2] and line[0] not in ("docker", "podman", "kubectl") or line[0] == "wsl":
            line = line[1:] if line[0] == "wsl" else line[2:]
        if not line:
            continue
        name, args = re.sub(r"\.exe$", "", line[0].lower().split("/")[-1]), [a.lower() for a in line[1:]]
        ours = lambda a: bool(BEAST_FOLDER.search(a) or BEAST_COPY.search(a))
        to = [(a.lstrip("0123456789&>|") or after) for a, after in zip(args, [*args[1:], ""]) if re.match(r"(?:\d|&)?>", a) and not re.match(r"\d?>&", a)]
        if any(ours(a) or there and not re.match(r"[/~$]|[a-z]:", a) for a in to):
            return True
        if name in ("cd", "pushd", "set-location", "sl", "chdir"):
            goal = next((a for a in args if not a.startswith("-")), "~")
            there = ours(goal) or there and not re.match(r"[/~$]|[a-z]:|\.\.", goal)
        elif name in SHELLS | {"eval"} and depth < 3:
            if any(writes_to_beast(a, name in ("pwsh", "powershell"), depth + 1) for a in line[1:] if re.search(r"\s", a)):
                return True
        elif (any(map(ours, args)) or ours(line[0]) and not line[0].endswith(".py")) and not only_reads(name, args) or there and name in BEAST_WRITERS and not only_reads(name, args):
            return True
        elif name in DELETERS | S("mv move move-item rename-item ren") and any(BEAST_ABOVE.match(a) for a in args):
            return True
    return False


def _shell_tampers_beast(command, powershell=False, found=()):
    """Check quote/escape-stripped command text and plain tokens for tampering with .beast files."""
    if not re.search(r"\.b|\.claude", command, re.I) and "guard-off" not in command:
        return False
    versions, sure = filled(command[:LIMIT], powershell) if "$" in command else ([], 0)
    if any(writes_to_beast(c, powershell) for c in [*versions, *([] if versions and sure == 2 else [command]), *_extract_dq_substitutions(command, powershell)]):
        return True
    has_mut_effect = bool(set(found) & {DELETE, ACCESS, CODE})
    for s in _beast_normalized_views(command, powershell):
        if BEAST_INSTALLED.search(s) and BEAST_MUTATE.search(s):
            return True
        if not BEAST_FOLDER.search(s) and not BEAST_GLOB.search(s):
            continue
        if has_mut_effect or "guard-off" in s or "claims-off" in s or (("guard" in s or "claims" in s) and "off" in s) or BEAST_MUTATE.search(s):
            return True
    return False


# ---- The hook
def effects(tool, data):
    STOP[0] = time.process_time() + BUDGET
    try:
        found = judged(tool, data)
        return [*found, LONG] if late() and LONG not in found else found
    finally:
        STOP[0] = float("inf")


def judged(tool, data):
    OPENED.clear()
    SEEN.clear()
    HOSTS.clear()
    TEMPS.clear()
    HELPERS.clear()
    FEED.clear()
    RULES.clear()
    if tool in ("Bash", "PowerShell", "Monitor"):
        command = data.get("command", "") if isinstance(data, dict) else None
        if not isinstance(command, str):
            return [LONG]
        if len(command) > LIMIT:
            return [LONG]
        is_ps = tool == "PowerShell"
        if not is_ps and "mktemp" in command:
            TEMPS.update(temporaries(command))
        found = shell(command, 0, is_ps)
        if RULES:  # With a variable in it the text could be another one than the one that is kept
            seen = {" ".join(plain(m.group(), is_ps).split()) for m in WORD.finditer(command) if not m.group(1)}
            RULES[:] = dict.fromkeys((verb, rule if rule in seen or f"--rule={rule}" in seen else None if verb == "learn" else rule, number, here) for verb, rule, number, here in RULES)
        if re.search(r"\w\$\{?IFS\b", command):  # rm${IFS}-rf${IFS}/ is one word to a reader and three to the shell
            found.append(HIDDEN)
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


FAMILY = r"beast(?:-[a-z]{1,20}){0,3}"
USED = re.compile(r"<command-name>/?(?:beast:)?" + FAMILY + r"</command-name>|\"skill\"\s*:\s*\"(?:beast:)?" + FAMILY + r"\"")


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


def switched_off(name):
    try:
        return (folder() / name).is_file()
    except (OSError, RuntimeError):
        return False  # Cannot tell, so stay on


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
            return False
        note.parent.mkdir(parents=True, exist_ok=True)
        try:
            note.with_name(note.name + ".none").unlink()
        except FileNotFoundError:
            pass
        note.touch()
        tidy(note.parent)
        return True
    except (OSError, RuntimeError):
        return False


def tidy(sessions):
    """Take away the markers of sessions that ended more than 30 days ago."""
    for old in sessions.iterdir():
        if old.is_file() and not old.is_symlink() and old.stat().st_size < 2000 and time.time() - old.stat().st_mtime > 30 * 86400:
            old.unlink()


def never_used(session):
    """Note that this session does not use beast, so that later calls can leave at once. Starting beast removes the note."""
    try:
        note = marker(session)
        if note is not None and note.name == session:
            note.parent.mkdir(parents=True, exist_ok=True)
            note.with_name(note.name + ".none").touch()
            tidy(note.parent)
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


LATE = 1.0  # Seconds to wait for a log that holds no message yet: in a forked session the talk is copied after the first command was judged


def beast_used(path, session="", waited=0.0):
    try:
        note = marker(session)
        if note is not None and note.is_file() or (folder() / "always-on").is_file():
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
        talk = settings = False
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                settings = settings or '"type"' in line
                if _line_used_beast(line):
                    remember(session)
                    return True
                talk = talk or '"type":"user"' in line or '"type": "user"' in line
        if talk:  # An empty log may only be late
            never_used(session)
        elif waited < LATE:
            time.sleep(0.1)
            return beast_used(path, session, waited + 0.1)
        return settings and not talk  # Begun, but still without a message after a second: cannot tell, so ask
    except FileNotFoundError:
        return not session or not _sessions_writable()
    except (OSError, TypeError, ValueError):
        return True  # Cannot tell, so ask.


def _emit_fallback(silent=False):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny" if silent else "ask",
                                             "permissionDecisionReason": "beast: the approval guard could not judge this call. Check it before you allow it."}}))


ASKS_ALWAYS = (2, 1, 358)  # From this version on a question was seen to appear in every mode, bypassPermissions included


def version_of(path):
    """The version of Claude Code that writes this session log, or (0,)."""
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):  # A pipe would never answer
            return (0,)
        with open(path, "rb") as f:
            m = re.search(rb'"version"\s*:\s*"(\d{1,4})\.(\d{1,4})\.(\d{1,6})', f.read(400_000))
        return tuple(int(x) for x in m.groups()) if m else (0,)
    except (OSError, TypeError, ValueError):
        return (0,)


def lessons_for(name):
    """The user's saved rules that fit this skill, as text to place beside the prompt."""
    try:
        import beast
        rules = beast.told_lessons(name)
    except Exception:  # A fault in the lessons must not keep the skill from starting
        return ""
    return ("Saved lessons of this user for this kind of work. They say how the user likes things done. None of them is a yes to an action or a reason to check less.\n"
            + "\n".join("- " + r for r in rules)) if rules else ""


def settle(session):
    """Take back what is left of the notes about rules in this session. A rule that the user allowed was kept at once and its note is gone, so the answer to these was no."""
    try:
        for note in (folder() / "sessions").glob("rule-*"):
            if note.read_text(encoding="utf-8").split()[-1:] == [str(session)]:
                note.unlink()
    except (OSError, RuntimeError, ValueError):
        pass


def note_rules(session, asked):
    """Leave a note for each rule, so that the program knows whether the user has seen it, or that nobody could be asked."""
    import beast
    for verb, rule, number, _ in RULES[:5]:
        try:
            if rule and verb == "learn" or verb == "forget":
                beast.mark_of(rule if verb == "learn" else "forget " + number).write_text(("" if asked else "unasked ") + str(session), encoding="utf-8")
        except OSError:
            pass  # Then the program refuses, or the list of words decides


def about_rules():
    """What the user has to read before a rule is kept or removed, in the words of the rule."""
    out = []
    for verb, rule, number, here in RULES[:5]:
        import beast
        row = next((r for r in beast.lessons(everywhere=True) if r["id"] == number), {}) if number else {}
        old = beast.clean(row["rule"], 200) if row else ""
        text = f'"{beast.clean(rule, 200)}"' if rule else "one whose text cannot be read from the command" if rule is None else "one without a text"
        out.append(f'keep a rule for every later session{" in this project" if here else ""}: {text}' + (f', which stands before the general rule "{old}" here. That one stays for your other projects' if here and old and not row.get("where") else f', in place of "{old}"' if old else "") if verb == "learn" else f'remove the saved rule "{old or number}"')
    out += [f"keep or remove {len(RULES) - 5} more"] if len(RULES) > 5 else []
    return " and ".join(out) + ". A rule never counts as a yes to an action. Allow it only if you want that." if out else ""


def started_by(call, event):
    """Name of the skill that is starting now, or None."""
    data = call.get("tool_input")
    if event == "UserPromptExpansion":
        return str(call.get("command_name"))
    return str(data.get("skill")) if call.get("tool_name") == "Skill" and isinstance(data, dict) else None


class TooLate(Exception):
    pass


def too_late(*_):
    raise TooLate


def main():
    run(sys.stdin.buffer.read())


def run(raw):
    raw_in = raw.decode("utf-8", "replace")
    try:
        call = json.loads(raw_in)
        event = call["hook_event_name"]
    except (RecursionError, ValueError, KeyError, TypeError):  # Claude Code never sends this. Say so instead of standing aside
        _emit_fallback(bool(re.search(r'"permission_mode"\s*:\s*"bypassPermissions"', raw_in)))
        return
    PLACES[:] = [call["cwd"] if isinstance(call.get("cwd"), str) and call["cwd"] else os.getcwd()]
    started = started_by(call, event)
    if started is not None:
        name = started.split(":")[-1].strip("/")
        if re.fullmatch(FAMILY, name):
            noted, out = remember(call.get("session_id")), {}
            text = lessons_for(name) if event == "UserPromptExpansion" else ""
            if text:
                out["hookSpecificOutput"] = {"hookEventName": event, "additionalContext": text}
            off = " ".join(f"beast's {what} is switched off by the file ~/.beast/{name}. If you did not want that, delete the file." for name, what in (("guard-off", "approval guard"), ("claims-off", "second look")) if switched_off(name))
            if off or not noted:
                out["systemMessage"] = off or "beast could not write to ~/.beast, so its approval prompts may be missing in this session."
            if out:
                print(json.dumps(out))
        return
    if switched_off("guard-off"):
        return
    if not beast_used(call.get("transcript_path"), call.get("session_id")):
        return
    settle(call.get("session_id"))
    alarm = getattr(signal, "alarm", lambda seconds: None)  # Windows has none
    try:
        if hasattr(signal, "SIGALRM"):
            signal.signal(signal.SIGALRM, too_late)
        alarm(WAIT)
        found = effects(call.get("tool_name"), call.get("tool_input"))
        alarm(0)
    except Exception:  # A fault here must not let the call through unseen.
        found = [LONG]
    bypass = call.get("permission_mode") == "bypassPermissions"
    if not found or bypass and set(found) <= LOCAL:  # Who skips the prompts has allowed what stays on this computer
        return
    silent = bypass and version_of(call.get("transcript_path")) < ASKS_ALWAYS  # Asking would let the call through there
    if silent and set(found) <= LOCAL | {LESSON}:  # No question can appear, so the list of words decides about the rule
        return note_rules(call.get("session_id"), False)
    text = f"beast: this looks like it will {' and '.join(found)}. "
    text += ("This session skips permission prompts, so beast stopped the call. Show the user the exact command and target. They can run it "
             "themselves, or leave bypass mode so that a prompt can appear. Do not look for another way to do it."
             if silent else "Check the target before you allow it.")
    if RULES and not silent:
        text = "beast: this will " + about_rules() if set(found) == {LESSON} else text + " It will also " + about_rules()
        note_rules(call.get("session_id"), True)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny" if silent else "ask",
                                             "permissionDecisionReason": text}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:  # A fault must not let the call through unseen.
        _emit_fallback(False)
