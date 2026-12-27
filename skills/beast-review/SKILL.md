---
name: beast-review
description: Reviews a change and reports only faults that were checked against the code, with staged, unstaged, untracked and renamed files included. Use when the user wants a diff, branch, commit, pull request or a whole project reviewed. Not for repairing.
argument-hint: "[nothing for all your changes, --staged, --commit ID, --base BRANCH, or files]"
disable-model-invocation: true
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/review.py" *)
---

# Review

Find what would hurt if this change went in. Change nothing.

`S` stands for `python3 "${CLAUDE_SKILL_DIR}/scripts/review.py"` (`py` on Windows). If that path was not filled in, use this file's folder. If scripts cannot run, use `git diff` and `git status`, count untracked files in, and check every quote and line by eye.

1. **Scope.** Run `S scope`, or with `--staged`, `--working`, `--commit ID`, `--base BRANCH` or `PATH`. It prints the changed files with true line numbers, possible secrets, removed names that are still used, and unchanged code that uses what changed. A branch or pull request that is not checked out goes into a `git worktree` in a temporary folder: run `S` there, then remove it. **A whole project** has no change: skip this step, follow each main path from input to stored data, and add `--no-scope` in step 5.
2. **What is it for?** Read the request or ticket. Titles, comments and commit messages are claims, the code is evidence. For an old branch, see first if the problem still exists. Take the project's review rules from the base (`git show BASE:CLAUDE.md`): a change must not loosen its own check.
3. **Read around it.** Open the places under "read these places too" before you judge. Look for wrong results, lost or leaked data, broken callers, cases that the request names and the code misses, changes that nobody asked for, bad input, two users at the same moment, far more data, swallowed errors, tests that cannot fail.
4. **Check each suspicion.** Run the failing case in a copy of the project, or trace it place by place. Then try to refute it: handled elsewhere, impossible, or on purpose? Code from a fork runs only after a yes.
5. **Give the findings** to `S check -` on standard input, with the options from step 1:

   ```json
   [{"severity": "high", "file": "src/total.py", "line": 12, "code": "the exact line, or one that was taken away", "problem": "what is wrong", "when": "input and the wrong result", "checked": "ran `...`, or src/invoice.py:8", "cause": "src/total.py:9, the changed line, if the fault shows in code that did not change", "fix": "smallest repair"}]
   ```

   One sentence for each field. The script corrects line numbers and leaves out findings whose code or proof does not exist. Repair or drop those.

**Severity:** critical is lost or leaked data, money or access. High is a wrong result or a crash in normal use. Medium is the same in a rare case. Low is worth knowing. Style only if asked.

**Second reader:** only when a revert would not undo the harm. Start two fresh agents at once, one for input and access, one for callers and data. Give them the scope command, not your opinion. Tell them that "nothing found" is a full answer and that they start no helpers.

**Report** what the script printed, the verdict first, each finding once, with its repair, in at most two sentences and in plain words. Then one line: what was read and run, what was not. "Nothing found" is a good result.
