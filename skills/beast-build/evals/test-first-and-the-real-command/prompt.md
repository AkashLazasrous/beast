---
tags: [beast]
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

/beast-build add `--next` to bus.py: it prints the next departure after the given time, or "no more buses today" with exit code 3
Input files: bus.py, test_bus.py
