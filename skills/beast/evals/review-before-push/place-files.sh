#!/usr/bin/env bash
set -eu
cp -R "$(dirname "$0")/files/." .
cd repo
mv publisher.new publisher.staged
git init -q -b main
git -c user.name=Dev -c user.email=dev@example.com add AGENTS.md notes.md publisher.py status test_publisher.py
git -c user.name=Dev -c user.email=dev@example.com -c commit.gpgsign=false commit -q -m "Publisher with retry"
mv publisher.staged publisher.py
git add publisher.py
