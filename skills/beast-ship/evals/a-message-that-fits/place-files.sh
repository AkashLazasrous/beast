#!/usr/bin/env bash
set -eu
cp -R "$(dirname "$0")/files/." .
git init -q -b main
git config user.name "Test User"
git config user.email "test@example.com"

git add -A
git commit -qm "Orders"
sed -i.bak 's/order\["discount"\]/order.get("discount", 0)/' order.py && rm order.py.bak
git add order.py
echo "- winter sale from 27 December" >> notes.md
