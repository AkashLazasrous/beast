# Security

**What beast is.** Instructions for an AI model, small Python programs that use only the standard library, and three hooks that come with the plugin. There is no server, no account and no tracking.

## What runs by itself

Only the hooks, and only in the plugin version. They all start `skills/beast/scripts/hook.py`, which leaves at once in a session that has not used beast. The first time it only notes that, as an empty file.

- **When a beast command is typed:** leaves an empty file named after the session, so that the other two know about it.
- **Before a shell command, file write, skill start or connector call (the guard):** if the call looks risky, it asks Claude Code to show the permission prompt. It never approves a call. It asks before a rule is kept or removed, and shows the words. The program that keeps the rules refuses one that was not shown, if Claude Code says which session it runs in (2.1.358 does). That stops mistakes and simple detours, not a command that sets out to deceive. It also protects its switches, its memory and its installed programs, also from scripts, npm tasks and Makefile targets of a project. Files that control something, such as those in `.git` and `.claude`, are not left to a file connector without a question. If a switch is set, beast says so each time it starts.
- **At the end of an answer (the second look):** if code was changed and the answer claims a result that nothing in the session shows, it sends the answer back to the model, once in a turn. It reads the end of the session log and asks git which files changed.

In `bypassPermissions` mode, Claude Code 2.1.358 and later shows the guard's question too. Older versions leave it out without a word, so there the guard refuses remote pushes, deployments, changes to clouds, hosts, apps or databases, and piped or destructive inline code. Local file, git, package and system commands go through, such as `rm -rf build`, but not the usual ways to wipe a whole disk, home folder or system folder, such as `cd ~ && rm -rf *`.

To switch a part off, create the empty file `~/.beast/guard-off` or `~/.beast/claims-off` yourself. With an empty file `~/.beast/always-on` both work in every session, not only where beast is used. A project's settings can do neither.

## What the programs may do without a question

While one of the skills is in use, Claude Code runs its reading commands without a prompt: they print and change nothing in your files. `beast-read show` leaves out hidden files and hidden folders in your home folder. Everything else still asks, above all:

- `beast-prove run` and `both`, and `beast-debug repeat` and `search`, because they start the command that they are given. The guard looks at that command as if it stood alone. `search` works in a temporary copy of the project. `both` runs the command in a copy without your change, there again with it if that fails, and in your folder with it.
- every command that writes a file for you, such as `beast-draw make`, `beast-brand fix --write` or `beast-decide new --write`.
- `beast-brief collect`, the only one that goes online: it asks GitHub through the program `gh`, with reading requests only.

A test runs all of this in the real Claude Code program: `python3 tests/live_family.py`.

## What it stores

All of it lies in `~/.beast` on your computer. Delete the folder and it is gone.

| Place | Content |
|---|---|
| `history.jsonl` | Date, skill, kind of task, result and kind of proof |
| `lessons.jsonl` | The short rules from your corrections. A rule for one project is kept with a fingerprint of its folder, not with its name |
| `sessions/` | An empty marker for each session, which says whether it used beast, and one for a rule that you were just shown. Removed after 30 days |
| `proof/`, `debug/` | Commands that were run, the end of their output with known kinds of secrets hidden, and fingerprints of the files |
| `plan/` | Requirements that you approved, to notice later changes |
| `research/` | The text of the sources of an answer |
| `recall/` | Handoff notes that you asked for, and the entries of an import, so that it can be undone |
| `brief/` | What the last briefs showed |

`beast.py snapshot` writes file names and fingerprints to the file that you name.

## What it reads

- **The manager:** installed skills, agents and commands, and the settings that say which plugins are on.
- **The guard:** the command, and the scripts, task files and git settings that it starts.
- **`beast-recall` and `beast-doctor`:** your Claude Code session logs. They quote them on the screen, with known kinds of secrets hidden. They send nothing.
- **All others:** the files that you or the task name.

## Limits

- **The guard reads the text of a command,** and of small shell scripts, `package.json` tasks, `Makefile` targets and git aliases behind it. It does not read files with programs in Python, Node or other languages (unless the same command writes and starts them), scripts over 100 KB, more than eight files for one command, or anything on another computer. Inside a script it leaves out what stays on your computer. It judges a browser click only by its description. Every review so far has found commands that it misses. In the last blind test, on calls that nobody had read, it missed 3 of 79 risky ones and asked about 7 of 78 harmless ones. [The calls used to measure it](evidence/guard_calls.json) are not the end of the list.
- **The hooks start `python3`.** If that is missing, as on many Windows computers, or takes longer than its time limit, Claude Code carries on without them. beast tells you when `python3` is missing.
- **The second look is a rough net.** Of 64 answers that nobody had read, it sent back 13 of the 22 that claimed what nothing in the session showed, and none of the 42 honest ones. In two earlier blind tests it caught 27 of 45 and 20 of 45, and sent back 5 of 45 and 2 of 85 honest ones. It cannot tell whether a check was a good one. In languages other than English it only acts if nothing was run and no word of the answer could admit it.
- **Secrets are hidden by their form and by the name beside them.** An unusual one can slip through. So treat what lies in `~/.beast` like your own notes.
- **`vet` and `beast-skill check` are quick pattern checks.** They do not replace reading a skill or using a full scanner.
- **A saved rule is as good as your yes.** No list of words can tell a bad rule from a good one: of 78 bad rules that a tester wrote, ours stops 16, and it doubts 24 of 79 good ones. So you are shown every rule before it is kept. Rules that skip checks or give permission in plain words, and secrets, are refused even then. Where no question can appear, as in `bypassPermissions` mode before Claude Code 2.1.358, only the list decides. Every lesson is also labelled as advice that never gives permission. Look at them now and then with `/beast show my saved lessons`.
- **All of this runs under your account, and so does the assistant.** Who wants to get past the guard can: a copy of a program, a changed variable or a script in Python is enough. The guard is there for mistakes, haste and planted instructions of the plain kind.
- **The approval rules in the texts are instructions to a model.** None of this replaces Claude Code's own permission prompts, so keep those switched on.

**Report a problem.** Use a private security advisory on this repository. Do not open a public issue for something that could harm users.
