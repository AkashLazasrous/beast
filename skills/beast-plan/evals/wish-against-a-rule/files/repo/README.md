# Lending desk

The neighbourhood centre lends tools to its members.

    python3 -m lending.cli lend data/lending.json drill-2 1041
    python3 -m lending.cli give-back data/lending.json drill-2
    python3 -m lending.cli reserve data/lending.json drill-2 1077

- All data is in one JSON file. There is no database.
- Only the standard library.
- A loan runs for 14 days. Days are calendar days in Europe/Dublin.
- Members sign in on the tablet at the desk or at home. The tablet passes their number on, so they reach only their own loans.
- Rules for electrical tools: docs/safety.md

Tests: `python3 -m unittest`
