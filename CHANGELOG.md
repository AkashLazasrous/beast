# Changelog

## 4.0.1

- **New header.** The beast stands in a ruined city. With each of the six steps one crack in its hide fills with gold and its medal turns one notch, then it roars. The plugin icon and the picture for shared links show the same beast. If your system asks for less motion, the header stands still
- **The update instructions were incomplete.** `claude plugin update beast@beast` alone says that you have the latest version, although there is a newer one. `claude plugin marketplace update beast` has to run first. In the Claude app, open Plugins and choose **Check for updates** in the menu of the marketplace
- Skills, guard and hooks are the same as in 4.0.0

## 4.0.0

beast now brings a family of twenty skills of its own: plan, build, debug, review, lean, prove, ship, docs, humanize, focus, draw, brand, decide, read, research, recall, brief, coach, skill and doctor. All were written from scratch, after reading 466 reported problems of well-known skills. [docs/why.md](docs/why.md) lists the 106 that shaped them.

- **Eighteen of them have a program that checks the model's work.** Standard library only, no network, tested on Python 3.9 and 3.13
- **They cost nothing until they are used.** Claude Code does not load them into a normal session. `/beast` picks them when a task needs one, or you type `/beast:beast-review` yourself
- **A second look at claims.** If code was changed and the answer says that it works although nothing was run, it goes back once. A new hook does this, only in sessions that used beast. Switch it off with the file `~/.beast/claims-off`
- **The guard** looks through beast's own runners, so `prove run -- git push` is judged like `git push`. It also follows variables and other files in a `Makefile`, scripts beside a script, hooks of `npm version`, SQL files, commands that inline Python, Node, Ruby or PHP starts, and a download that is run in a second step. In `bypassPermissions` mode it asks instead of refusing where Claude Code shows such questions (2.1.358 and later). The usual commands that wipe a disk, a home folder or a system folder get a question in every mode
- **Fewer questions:** reading commands of the skill in use run without a prompt. Everything that writes, starts a program or goes online still asks. The guard no longer asks at `npm start`, requests to your own computer, `chmod +x` and small scripts that only edit a file
- `/beast` puts its own family first when it searches, after your project's own skills. `B use NAME` loads one with your lessons
- `vet` shows text that a skill hides from its reader: comments, tiny or white text, invisible letters, text far to the right. It is also 4 to 7 times faster
- `gate` can judge changes to the family skills and rejects changed settings at the top of `SKILL.md`
- `beast-focus` also comes as an output style
- Releases have `beast.skill` with the whole family in one file, and single `.skill` files
- **Compared entry by entry with twenty known skills and collections.** [docs/compare.md](docs/compare.md) says what beast does of each and when to keep the original, `evidence/compare.csv` has every entry. What was missing and worth having came in: a long interview for unclear plans, a review of a whole project, documents against code, copies and postponed work in a project, steps that several people can take side by side, limits for tests that a change lowered, old Excel files, Outlook messages, e-books and news feeds, drawings of the kinds Gantt, quadrant, funnel and Venn, brand colours as CSS variables, the versions and official pages of packages that are not installed, and all sessions of the last days
- With an empty file `~/.beast/always-on` the guard and the second look work in every session
- **beast asks before it keeps a rule from your corrections, and shows the exact words.** Before, a list of words decided. It let bad rules through and refused good ones. If two rules disagree, the newer one counts. `--replaces` puts a new one in the place of an old one, `--here` keeps it for one project only, its worktrees included. There it comes before a general one
- **Attacked twice before the release.** Helpers with the source code found 47 faults in the first finished 4.0.0, and 56 more when they attacked the repairs. A last helper, who only had to check the result, broke three sentences of this list, and then the repairs once more. All are closed, each with a test, or the sentence now says less. [What was tried, kept and rejected](docs/experiments.md) has its own page
  - The guard: a script, npm task or `Makefile` of a project can no longer switch it off unseen. It watches the first command of a forked session. It sees through `sudo -n`, `xargs -I{} git -C {}`, input that is piped into `docker exec`, a `--dry-run` that is only set sometimes, functions that hand their words on, `/usr/bin/env`, and other names of whole disks and home folders. It says at every start if it is switched off, and asks less often about reading through connectors
  - The second look: compares the number and kind of proofs with the claim. It knows a run that was only started in the background, a named test that was skipped, a database error behind exit code 0, compared times that nobody measured, and a build server that nobody looked at. It works in worktrees and with `always-on` alone
  - `beast-read` marks crossed-out prices in mails and shows the texts of video feeds. `beast-draw` no longer takes 1.125 million for 1125 million, and says so if a step of a funnel only grows because of how a number was read. `beast-docs` looks nothing up for a package from a private server. `beast-ship` reports a limit for tests that was taken out. `beast-recall` names what an import leaves out, and is about five times faster on a long list. `beast-decide` writes heads that other programs can read
  - `vet` names hooks of every kind, commands that run when a skill loads, and each file that it could not check. `find` works for skills in any script
- **Tried on Windows before the release,** with Windows builds of Python 3.9 and 3.13, because all of this was written on Linux. What came out is repaired: a program could end without a word after an error of the system, `beast-brief` did not know `GMT` in the date of a mail, `beast-recall` stopped at a date after the year 3000, `beast-draw` was silent about a file name that Windows refuses, `beast-prove` took a program that `head` cut off for a failure, the guard asked about a folder that `mktemp` had made, and `beast-doctor` cut off the name of a setting that holds a secret if the project lies deep
- **Works with older versions of Python,** also with the one that macOS brings along. Before the middle of 2025 Python needed very long for a small web page with thousands of tags that never end, and `beast-read` with it. Newer versions left out the last words of a page that breaks off inside a tag. Both are repaired, and `beast-ship` now sees version numbers in the code on a Mac too
- **Repeated many times before the release,** on Linux, macOS and Windows, because some faults show only once in dozens of runs. When many checks ended at the same moment, Windows could refuse to save one of the results. `beast-prove`, `beast-recall` and `beast-plan` now share one lock that waits for it. And in the second look a number in the name of a folder, such as `ticket-120`, passed for a measured time
- **Compared side by side with fifteen well-known skills** on new tasks, with judges who did not know which answer was whose: 8.5 against 7.8 of 10 on average, put first 23 times against 6. The marks and the limits of this test are in [docs/compare.md](docs/compare.md#side-by-side)
- Measured blind against Claude alone, with every run in `evidence/family_runs.csv`. The gain is small, see the README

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
