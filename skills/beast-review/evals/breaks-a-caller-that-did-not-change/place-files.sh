#!/usr/bin/env bash
set -eu
cp -R "$(dirname "$0")/files/." .
git init -q -b main
git config user.name "Test User"
git config user.email "test@example.com"

git add -A
git commit -qm "Till with labels"
git switch -qc unknown-items
sed -i.bak 's/An unknown item costs nothing, the till asks for it by hand./None for an unknown item./; s/PRICES.get(item, 0)/PRICES.get(item)/' prices.py && rm prices.py.bak
git commit -qam "Tell unknown items apart from free ones"
