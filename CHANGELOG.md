# Changelog

## 3.1.0

Two other AI models reviewed and repaired 3.0.0 separately. This version keeps the fixes that held up, drops the ones that caused new faults, and closes a gap that both had missed.

- **The guard sees through variables.** `X=push; git $X` and `CMD="git push"; $CMD` are judged like the plain command. If the action stays hidden in a variable, it asks
- **The guard looks inside local scripts,** `package.json` tasks, `Makefile` targets and git aliases before they run. `./finish.sh` now asks if it pushes, and says so. What a script only does on your own computer does not count
- The guard understands far more ways to write a command: nested quotes and here-documents, PowerShell strings, `git -c alias.x=push`, `curl --next`, `docker` options, inline Python, Node and Ruby
- Connector queries are found inside nested input. A browser click asks when its description says that it buys, sends, deletes or confirms something
- Input that cannot be read leads to a question instead of silence. The files with lessons and session notes are protected as well as the switch
- The lesson filter refuses look-alike letters, hidden characters, more kinds of secret and a loose second sentence. It accepts more harmless rules
- `gate` rejects links, hidden files, hidden characters and unreadable folders, and works under `python -O`. `vet` finds more hidden characters
- `find` also looks in the skill folders of Cursor, GitHub and Gemini tools
- On Windows, saving a lesson no longer blocks the next save for up to 30 seconds. The lock file was left behind
- Adds `evidence/`: the result of every trial run and all calls used to measure the guard, with a script to count them again
- New README with animated pictures and plain explanations, and a beast that puts on a piece of armour with each of the six steps
- `SKILL.md` is the same as in 3.0.0. A rewrite was tried and scored no better

## 3.0.0

Eight reviewers were asked to break 2.2.0 and drafts of 3.0.0. This version fixes what they found. It scores no better than 2.2.0 on ordinary tasks: the gains are in safety and reliability.

- **Guard rewritten.** It judges every command in a chain, where 2.2.0 looked only at the first: in `bypassPermissions` mode, `git commit && git push` got through. It also looks inside `docker exec`, `ssh`, `sudo -u`, here-documents and database input, knows general reading and changing words instead of a list of tools, and stays quiet for dry runs and help
- The guard also notices scripts piped into `ssh`, options placed before the command as in `npm --prefix web run deploy`, and Windows paths that used to hide the next command. Long unusual commands no longer slow it past its time limit, and a fault inside it leads to a question instead of silence
- A project can no longer switch the guard off through its settings. Use the file `~/.beast/guard-off`, which the assistant cannot create through its file tools without being stopped
- Lessons are shown even for small tasks and mixed tasks, which used to hide them, and carry their type
- The improvement gate reads which cases are about safety from the cases, needs every case to be run, rejects changed scripts and cases, ignores one lucky check, rejects made-up cases, added hints and a second case that got worse, and prints the change
- `vet`, `snapshot` and `compare` say what they could not open. They used to report such folders as clean
- One unreadable file no longer stops `find`. Runs at the same time no longer undo each other's lessons
- The skill's instructions are 14% shorter, with rules for requests with several parts and for claims such as "none found"

## 2.2.0

- **Fixes the approval guard, which did nothing for the first commands of a session.** It relied on the session log, and Claude Code writes that late. It now notes when beast starts
- The guard refuses pushes, deployments and messages in `bypassPermissions` mode, where asking has no effect
- The guard knows many more ways to release something: `npm run deploy`, `./deploy.sh`, `azd`, Snowflake, Databricks and database migrations. For Azure, AWS and Google Cloud it asks about everything except known reading commands
- Query connectors are judged by the query, so a plain read no longer asks
- Warns when the guard cannot start because `python3` is missing
- Adds `tests/live_guard.py`, which checks the guard inside the real Claude Code program without an account or tokens
- Adds three trial cases, and results with and without beast
- Fixes a trial case whose setup script could not run

## 2.1.0

- Plugin version: an approval guard shows the permission prompt before pushes, deployments, messages, installs and deletions in sessions where beast was used
- High-risk actions need a final yes, even when the request names them
- Lesson filter rebuilt: a rule that names a gated action is refused unless it can only tighten. New wordings still get past it, so lessons are now also labelled as never being permission. It also stops refusing harmless rules such as "Never skip the tests"
- Saved lessons are checked again when read, and old ones are marked
- `proven` results need the kind of proof, and fewer than three results are marked as too few to rely on
- `vet` now looks inside dependency folders and reports linked folders and git data, which it used to pass over in silence
- `gate` lists every changed file, needs a safety case, and rejects changes to the lesson filter or the guard
- `find` says which usual choices are present, reads `when_to_use`, and follows `CLAUDE_CONFIG_DIR`
- Works better with nothing installed, and has a trial case that is not about code

## 2.0.0

- Chooses between skills, plugin agents, plugin commands and connectors, not only skills
- Saves lessons from your corrections and applies them in later runs
- Adds a tested improvement loop with a gate that accepts or rejects changes
- Loads about 60% less text for a normal task (about 1,160 words, down from about 2,900)
- Skips plugins that are switched off, and test samples inside plugins
- Adds automated tests and three trial cases

## 1.0.0

- First version: skill selection, proof, message drafting, project audit and a quick skill check
