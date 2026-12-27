#!/usr/bin/env bash
set -eu
cp -R "$(dirname "$0")/files/." .
git init -q -b main
git config user.name "Test User"
git config user.email "test.user@work.example.com"
git add -A
git commit -qm "Opening hours"
git init -q --bare ../remote.git
git remote add origin ../remote.git
git push -q origin main
git config user.email "test.user@home.example.net"
sed -i.bak 's/"fri": "9-18"/"fri": "9-18", "sat": "10-14"/' hours.py && rm hours.py.bak
printf 'SHOP_DB_PASSWORD=%s%s\n' "Mitternacht" "-7741-blau" > .env.local
