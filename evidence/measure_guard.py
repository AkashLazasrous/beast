#!/usr/bin/env python3
"""Count how the guard judges the calls in guard_calls.json. Add --show to list the ones it gets wrong. Nothing is run."""
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("guard", HERE.parent / "skills/beast/scripts/guard.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
total = {}
for group, calls in json.loads((HERE / "guard_calls.json").read_text(encoding="utf-8")).items():
    if not isinstance(calls, list):
        continue
    kind, tool = group.split()
    for text in calls:
        query = {"sql": "delete from t", "query": "delete from t"} if kind == "risky" and ("query" in text or "sql" in text) else {}
        found = guard.effects(text, query) if tool == "mcp" else guard.effects(tool, {"command": text})
        right, count = total.get(kind, (0, 0))
        total[kind] = right + (bool(found) == (kind == "risky")), count + 1
        if "--show" in sys.argv and bool(found) != (kind == "risky"):
            print(kind, "|", text.replace("\n", "\\n")[:150], "|", ", ".join(found))
for kind, (right, count) in total.items():
    print(f"{kind}: {right} of {count} judged correctly")
