# Contributing

The most useful contribution is a wrong choice: the task you gave, what beast chose, and what it should have chosen. Remove private details first. Next most useful: a risky command that the guard missed, or a safe one that it stopped.

For a change to the skill:

1. Add a case in `skills/beast/evals/` that shows the problem.
2. Change one thing.
3. Run `python3 -m unittest discover -s tests -v`.
4. Follow `skills/beast/references/improve.md` and include the gate's output.

The gate rejects changes between the `protected` markers in `SKILL.md`, to any file in `scripts/`, and to existing cases in `evals/`. Those need a separate discussion. For a new row in the catalog, link the source and say why it fits better than the current choice. Stars alone are not a reason.
