---
name: beast-lean
description: Finds the smallest change that still does the whole job, or cuts code down without losing checks, error handling or security. Use before new code is written, or when code should be simpler or shorter. Not a reason to leave out part of a request.
argument-hint: "<what to build or simplify>"
disable-model-invocation: true
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/lean.py" *)
---

# Lean

Less code, the same result, nothing lost. Small is meant for the code alone: every part of the request gets done, now.

`S` stands for `python3 "${CLAUDE_SKILL_DIR}/scripts/lean.py"` (`py` on Windows). If that path was not filled in, use this file's folder. If scripts cannot run, search the project and compare the diff by eye.

**Before you write**

1. List every place that the change must reach: callers, tests, settings, documents.
2. `S find WORDS`: is it already here? Then look in the standard library and the platform, then in packages that are installed. A new package needs a reason.
3. Write the plainest code that does it, in the style around it. Of two ways take the one that has nothing to remember: no store, state or class if the data can simply be passed on. No option, layer or file for a case that nobody asked for.
4. For a fault, search all callers and repair the shared place once.

A shortcut with a known limit gets a comment: `shortcut: what it cannot do, when to come back`. `S later` lists these and each TODO, FIXME and HACK with their age, first those that do not say when to come back.

**When you cut**

1. Have a check that passes before you start.
2. Take away one thing at a time and run the check after each: code without a user (search tests, settings and text too), wrappers with one user, copies (`S copies` lists equal passages), options that nobody sets.
3. Green tests do not prove that code is superfluous. Ask what it was for.

**Always keep** checks of outside input, error handling, limits, clean-up, security, accessibility, and messages that people rely on. A function that reads a value does not prove it right, so try one wrong value. Never skip bad data in silence: stop, or say how many were left out.

**Then `S measure`.** It shows what was added, new packages, names used once or never, code that was already there, and checks that disappeared. It knows a check by its words, so a limit such as `min(n, 99)` can slip through. A check that disappeared needs a reason, or it comes back. The other numbers are questions: the shortest version can be the broken one.

Then read your own change once more and take out each line that it does not need. Leave one short test for new logic that could go wrong.

**Report** in at most 80 words what changed, the lines added and removed with tests counted apart, and what was left out on purpose or not checked. Make no claim about savings. Leave this skill, its script and its steps out: the user wants the result.
