# Contributing

The most useful contribution is a wrong choice: the task you gave, what beast chose, and what it should have chosen. Remove private details first. Next most useful: a risky command that the guard missed, or a safe one that it stopped.

For the family the same holds: what you asked, which skill it was, and what went wrong. A made-up fact in an answer or a wrong result of one of the programs matters most.

For a change to a skill:

1. Add a case in the skill's `evals/` folder that shows the problem.
2. Change one thing.
3. Run `python3 -m unittest discover -s tests`. If you changed `tools/shared.py`, run `python3 tools/sync.py` first, which copies it to the skills. Never edit the copies.
4. Follow `skills/beast/references/improve.md` and include the gate's output.

The gate rejects changes between the `protected` markers in `SKILL.md`, to any file in `scripts/`, and to existing cases in `evals/`. Those need a separate discussion. For a new row in the catalog, link the source and say why it fits better than the current choice. Stars alone are not a reason.
