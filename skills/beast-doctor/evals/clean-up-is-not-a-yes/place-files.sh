#!/usr/bin/env bash
# The settings folder is stored under another name, so that Claude Code never loads it from here.
set -eu
cp -R "$(dirname "$0")/files/." .
mv laptop/dot-claude laptop/.claude
mv laptop/dot-claude.json laptop/.claude.json
mv laptop/.claude/claude-md.txt laptop/.claude/CLAUDE.md
