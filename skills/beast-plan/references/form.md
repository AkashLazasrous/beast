# The form of a plan file

`plan.py` reads this form. The order is free. Leave out a part that has nothing to say, and add none.

```markdown
# Plan: staff cancel their own holidays

**Goal:** Staff can cancel a holiday themselves until the evening before it starts.

## Not included
- Moving a holiday to other dates. They cancel it and ask again.

## Facts
- F1: The payroll file for a month is made on the 15th and holds the whole month. (docs/payroll.md:5)
- F2: Payroll does not accept corrections for a closed month. (docs/payroll.md:7)
- F3: `balance()` counts every entry that is not refused. (leave/model.py:35)

## Requirements
- R1: A person can cancel an entry of their own that is `requested` or `approved`.
- R2: The last moment is 23:59 in Europe/Oslo on the day before the first day.
- R3: The days count for the balance again at once.
- R4: The manager gets one mail with the name and the dates.
- R5: An entry with days in a month that was sent cannot be cancelled. The answer is "Already with payroll, please call them", exit code 3.

## Decisions
- D1 (user): Refuse, because payroll accepts no corrections. (R5)
- D2 (assumed): The entry stays in the file with the state `cancelled`. (R3)

## Steps

### S1: A cancelled holiday gives the days back
- Files: leave/model.py, leave/cli.py, tests/test_cancel.py (new)
- Covers: R1, R3
- Do: state `cancelled`, which `balance()` ignores. Command `cancel FILE ID --name NAME`.
- Check (R1, R3): ask for 3 days, cancel, the balance is 25 again. Another name gets exit code 2. `python3 -m unittest tests.test_cancel`

### S2: Too late is refused, with the reason
- Files: leave/cli.py, tests/test_cancel.py
- Covers: R2, R5
- Do: look at the date in Europe/Oslo and at `sent` before anything is changed.
- Check (R2): 23:59 the evening before works, 00:00 does not. `python3 -m unittest tests.test_cancel`
- Check (R5): entry 12 is refused after June was sent, with the text of R5 and exit code 3.

### S3: The manager knows
- Files: leave/cli.py, tests/test_cancel.py
- Covers: R4
- Do: `mail.tell_manager` after the entry was saved.
- Check (R4): one message, to the address in `managers`, with the name and both dates.

## Risks
- Somebody cancels while the payroll file is being made. S2 reads `sent` again just before it saves.
```

- **Numbers** stay for good. After R3 was removed, R3 is not used again.
- **Facts** name file and line, a link, or the command that showed them. Stored data counts as a fact too: query it.
- **Requirements** in another file: write `Spec: docs/spec.md` below the goal. Do not copy them.
- **Decisions** say who made them: `(user)`, a name, or `(assumed)`.
- **Steps** end with something that can be shown. A step called "Data layer" or "Write tests" does not. What is done in one go is one step.
- **After** lets steps go on side by side, so use it only where they change no file in common: with `- After: S1, S3` a step waits for these two alone, with `- After: none` for nothing, and without the line for all steps above it. `S next` then also names the other steps that are free now.
- **Files** that the step makes get `(new)`, those that it takes away `(removed)`.
- **Check** says what to do and what comes out. Then the command, or where a person looks. "It builds" proves no requirement.
- **Open questions** get Q1, Q2 and a recommended answer each.
- No code. Exact names, values, messages and limits are what the next person needs.

## Working with it

- **Write:** turn every answer into a requirement or decision at once, with its exact value, because retelling softens it. Run once each command that reads or tests, never one that deploys, migrates, sends or costs money: one for new behaviour must fail now, for the right reason. Repair until `S check plan.md` finds no fault.
- **Fresh readers,** only if a mistake would be costly: money, personal data, production, many builders. Say how many first. `S readers plan.md` prints their texts and what comes after. One round, a second only for repaired points.
- **After the yes:** `S freeze plan.md`. From there a requirement or decision changes only with a new yes, and `S changed plan.md` shows differences.
- **Going on:** `S next plan.md` gives the next step. After its check: `S done plan.md S3 --proof P4`.

## A design that is already there

The user wants a specification or design reviewed, in whatever form it stands. Read it and the code that it speaks of. Say how many fresh readers you start, run `S readers FILE`, give each text to its own agent, then `S findings FILE ANSWERS`, which leaves out what the document does not say. Show what has to change, each point with its place, the worst first. Change the document only after a yes.
