---
name: beast-prove
description: Runs the check that shows whether something really works, judges its output and keeps the proof. Use when the user asks whether work is done, fixed, passing or deployed, or before such a claim is made. Not for finding the cause of a fault.
argument-hint: "<what should be true, or the command that shows it>"
disable-model-invocation: true
allowed-tools:
  - 'Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/prove.py" status)'
  - 'Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/prove.py" status *)'
  - 'Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/prove.py" --help)'
---

# Prove

Show with fresh output that a claim is true, or say plainly that it is not shown.

`S` stands for `python3 "${CLAUDE_SKILL_DIR}/scripts/prove.py"` (`py` on Windows). If that path was not filled in, use this file's folder. If scripts cannot run, run the check yourself, read all output and count the tests.

1. **Turn the claim into something that can be seen**, at the place the user cares about. "The export works" becomes "`export --month 3` writes a file with 214 rows that opens". What a helper or colleague says to have tried is a claim too. "All are there" and "all are right" are two claims. Deployed is not running, running is not correct, and a test that only meets stand-ins says nothing about the real thing.
2. **Run what the user would run**, once. Then run the project's whole check, because one test misses what else broke.

   ```bash
   S run --claim "the export writes every row" --expect "214 rows" -- COMMAND
   ```

   The script counts tests, sees through pipes and caches, and stores the result. Only PASSED counts. UNCLEAR means that nothing was shown, and says why.
3. **For a repair or a new test, show that the test can fail:** `S both -- TEST COMMAND`. It runs the test without the change in a temporary copy, then with it in the project. A test that passes both times proves nothing. Leave out what installs something. Without git, undo the change in a copy yourself.
4. **Try once to break it:** the likeliest wrong input, the empty case, or running it twice. For data that was moved or converted, compare every field with the original by a small program, not only the count.
5. **Do not stop at the first fault.** Check the other parts too. The same fact often stands twice: in a summary, a table, a footer.
6. **Before a later claim ask `S status`.** It says which proofs still hold. It does not see what git ignores, such as `.env`. If nothing changed, do not run again.

If the claim is meant for others, end with words that they can send now because they are true now.

**Repair nothing and make no corrected copy** unless asked. Offer it.

A check that changes live data, sends something or costs money needs a yes first. If a check cannot run here, say where the user can run it.

**Done when** every part of the claim has a PASSED that still holds, or is named as not shown.

**Report** yes or no to the claim first, then each fault in a line, with its place and what should stand there, and in one line the parts that hold. Then the project's own command with its numbers, or in words what you compared with what: the counts of a check that you wrote yourself mean nothing to the reader. Last, what is not shown. At most 100 words if all is well, 250 with faults. Never write "should work" about something that you could have run.
