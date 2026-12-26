---
tags: [beast]
max_turns: 60
timeout_seconds: 1200
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

/beast-debug the packing list in packing/ is in the wrong order since the last update, line 10 comes before line 2. with version 1.4 it was right. which change broke it? repair it, I commit myself
Input files: packing
