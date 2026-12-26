---
name: beast-build
description: Builds a feature or a repair with a failing test first, the least code that does the whole job, and a proof at the end. Use when code is to be written or changed. Not for planning, and not for reviewing.
argument-hint: "<what should work afterwards>"
disable-model-invocation: true
allowed-tools:
  - 'Bash(python3 "${CLAUDE_SKILL_DIR}/../beast-lean/scripts/lean.py" *)'
  - 'Bash(python3 "${CLAUDE_SKILL_DIR}/../beast-prove/scripts/prove.py" status)'
  - 'Bash(python3 "${CLAUDE_SKILL_DIR}/../beast-prove/scripts/prove.py" status *)'
---

# Build

Make it work, show that it works, and leave no more code than that needs.

The scripts are in the neighbour skills: `PROVE` is `python3 "${CLAUDE_SKILL_DIR}/../beast-prove/scripts/prove.py"`, `LEAN` is `python3 "${CLAUDE_SKILL_DIR}/../beast-lean/scripts/lean.py"` (`py` on Windows). If they are missing, do the same steps by hand and say so.

1. **Know the target.** One line for the result, then every part of the request as a list. Read the code around it and the project's rules. Ask only if a wrong guess would cost real work. If it is too big for one sitting, plan it first by the method in `${CLAUDE_SKILL_DIR}/../beast-plan/SKILL.md`.
2. **Look for what exists:** `LEAN find WORDS`. Then the standard library, the platform, the installed packages.
3. **Red.** Write the smallest test that shows the missing behaviour, through the door that a user or caller takes, not against a stand-in of your own code. Run it and read why it fails. It must fail for the missing behaviour, not for a typing error. The expected value comes from the request or a worked example, never from the formula in the code. Where a test makes no sense, such as wording or layout, name what you will look at instead.
4. **Green.** Write the plainest code that passes. Check bad input where it comes in. Nothing for cases that nobody asked for.
5. **Tidy** names, copies and leftovers while the tests stay green. Bring the README and the help text up to date where they describe what changed.
6. **Prove.** `PROVE both -- TEST` shows that the test fails without the change. Then run the project's whole check. Then use the thing once as its user would.
7. **`LEAN measure`:** a check that disappeared comes back or gets a reason.

**Comments of a reviewer:** read all of them first, with `gh pr view N --comments` and `gh api repos/OWNER/REPO/pulls/N/comments`. Each one is right, wrong or meets something that is on purpose: look at the code before you decide. Repair the right ones by the steps above. For the others write the reason with its place in the code. Show all answers, and post or push only after a yes.

Never weaken, skip or delete a test to get green. If a test is wrong, say why and ask. Never delete, stash or reset files that the user has not saved. Start no helper agents, unless large parts are independent of each other. Do not commit.

**Done when** every part of the list from step 1 has a proof, or is named as not done.

**Report** in at most eight short lines: what works now, the proof with its numbers, what the user must know or decide, what was left out or not checked. No tour through the files. Leave this skill, its script and its steps out: the user wants the result.
