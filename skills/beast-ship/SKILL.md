---
name: beast-ship
description: Gets a change ready to commit, push, open as a pull request or release, and does each step only after a yes. Finds secrets, leftovers, the wrong account and versions that disagree. Use when finished work is to go out. Not for writing the code.
argument-hint: "[commit, push, pull request or release, and where to]"
disable-model-invocation: true
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/ship.py" *)
---

# Ship

Get the work out without a surprise. No step leaves the working folder without the user's yes.

`S` stands for `python3 "${CLAUDE_SKILL_DIR}/scripts/ship.py"` (`py` on Windows). If that path was not filled in, use this file's folder. If scripts cannot run, look through the full diff and the list of files by eye.

1. **`git fetch`, then `S check`** (`--base BRANCH` for another target, `--remote NAME` for another server). Read the files under RULES: they decide the name of the branch, the wording and the template. Solve the STOP items. For each LOOK item decide with the user or say why it is fine. A key that was committed once has to be replaced at its service: deleting the line is not enough.
2. **Prove it.** Run the checks that the script names, best with `python3 "${CLAUDE_SKILL_DIR}/../beast-prove/scripts/prove.py" run -- COMMAND` if that file exists. Zero tests are no pass. After a repair start again at 1.
3. **Choose the files by name**, never everything at once. Leave out what does not belong to this change and list it.
4. **Write the text** from the real diff, in the style of the repository: first line what changed, up to 72 characters, then the reason if it is not obvious. A pull request follows the project's template and says in at most 200 words what changes for its readers, what they must do, how it was tested, what a revert would not undo, and what is open. Test it with `S message FILE` (`--pr` for a pull request). Add no line about a tool or author unless the user wants one. If somebody asks how it was made, tell the truth.
5. **Get the yes.** Commit, push, pull request, merge, tag, release and deployment are separate steps. A request that names step and target is the yes for that step: "push my branch" covers a normal push, also after placing the work on top of what others pushed there, if nothing conflicts and `git range-diff` shows no loss. "Ship it" is only a yes to getting ready. Otherwise show branch, remote address, files, full text and commands, and wait. Do that too if the user's or project's rules want to see the text first, or if you found something that changes the matter.
6. **Then** do that step alone (a deployment by `${CLAUDE_SKILL_DIR}/references/deploy.md`) and look where it arrived: `git show --stat`, the branch on the server, the checks there.

Only if the user asks for exactly this, after you named the risk: a forced push, `--no-verify`, changing pushed commits, a merge while checks are red, running or missing, an automatic merge. If a hook, rule or server refuses, show its message and stop.

Raise only the project's own version number, everywhere it stands, and create no version file.

**Report** in at most 120 words, apart from a text to paste: what is out, with its commit, what you left out and why, what waits for a yes, what was not tested. Leave this skill and its steps out.
