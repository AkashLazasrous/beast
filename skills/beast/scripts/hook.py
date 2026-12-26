#!/usr/bin/env python3
"""Entry for the plugin's hooks. In a session that does not use beast it leaves at once, unless the user made the file ~/.beast/always-on.

Claude Code starts a new process for every tool call, so this file stays small and loads the rest only when it is needed.
Loading guard.py as a module lets Python keep its compiled form, which halves the time.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # With PYTHONSAFEPATH=1 Python does not look here by itself


def quiet(call):
    """True if it was already found that this session never used beast."""
    session = call.get("session_id")
    if call.get("tool_name") == "Skill" or not isinstance(session, str) or not 0 < len(session) <= 60 or not session.replace("-", "").replace("_", "").isalnum():
        return False
    try:
        home = os.path.join(os.path.expanduser("~"), ".beast")
        note = os.path.join(home, "sessions", session)
        return os.path.isfile(note + ".none") and not os.path.isfile(note) and not os.path.isfile(os.path.join(home, "always-on"))
    except OSError:
        return False


def main():
    raw = sys.stdin.buffer.read()
    try:
        call = json.loads(raw.decode("utf-8", "replace"))
        event = call["hook_event_name"]
    except (RecursionError, ValueError, KeyError, TypeError):
        call, event = {}, ""
    if event == "PreToolUse" and quiet(call):
        return
    if event == "Stop":
        import claims
        return claims.main(call)
    import guard
    guard.run(raw)


if __name__ == "__main__":
    main()
