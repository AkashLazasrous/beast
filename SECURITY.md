# Security

**What beast can do.** It is a set of instructions plus two Python scripts. Both use only the standard library and make no network calls.

- `beast.py` runs only when the assistant calls it.
- `guard.py` works in the plugin version only. Claude Code runs it when beast starts and before each shell command, file write or edit, skill start and connector call. For file writes and edits it checks the path to protect `~/.beast/guard-off`, `lessons.jsonl`, `sessions/`, and `history.jsonl`. If beast was used in the session and the call looks risky, it asks Claude Code to show the permission prompt. It never approves a call and sends nothing.
- In `bypassPermissions` mode Claude Code shows no prompts. There the guard lets local file, git, package, container, access and system commands through (such as `rm -rf build`), while refusing remote pushes, deployments, cloud, host, app or database changes, and piped or destructive inline code.
- To switch the guard off, create the empty file `~/.beast/guard-off` yourself. A project's settings cannot switch it off.

**What it stores** in `~/.beast` on your computer:

- `history.jsonl`: date, skill name, task type, result and kind of proof
- `lessons.jsonl`: the short rules saved from your corrections
- `sessions/`: an empty session marker file named after each session in which beast was used. Empty session marker files older than 30 days are removed the next time beast starts

`snapshot` writes file names, fingerprints, symlink targets, git ref and staged state, and unreadable folder paths to the file you name with `--out`.

**What it reads.** `find`: installed skills, agents, commands, and the Claude Code settings that say which plugins are on. `guard.py`: the command or call, the scripts, task files and git settings named under the limits below, and the session log if it needs to know whether beast was used. `usage`: session logs, printing names and counts only. `snapshot` and `compare`: files in the folder you name (skipping `.git`, `node_modules`, `__pycache__`, `.venv` and `venv`), recording file names, fingerprints, symlink targets, git ref and staged state, and unreadable folder paths. `vet`: the folder you name.

**Limits of the guard.** It reads the text of a command, and the text of small shell scripts, `package.json` tasks, `Makefile` targets and git aliases that the command starts. It does not read programs in Python, Node or other languages, scripts over 100 KB, more than eight files for one command, or anything on another computer. Inside a script it leaves out what stays on your computer, such as deleting or committing files, installs, and commands whose action is in a variable. It judges a browser click only by its description, and that often says nothing. It misses unusual commands: every review so far has found some, and [the calls used to measure it](evidence/guard_calls.json) are not the end of the list. It starts `python3`. If that is missing, as on many Windows computers, or takes over 10 seconds, Claude Code carries on without the guard. beast tells you when `python3` is missing.

**Other limits.** `vet` is a quick pattern check and no replacement for reading a skill or using a full scanner. The filter on saved lessons knows common wordings only: it refused all 40 bad rules of one reviewer after it was adjusted to them, but only 3 of 16 in new words. So every lesson is also labelled as advice that never gives permission. Look at them now and then with `/beast show my saved lessons`. The approval rules in the skill are instructions to an AI model. None of this replaces your assistant's own permission prompts, so keep those switched on.

**Report a problem.** Use a private security advisory on this repository. Do not open a public issue for something that could harm users.
