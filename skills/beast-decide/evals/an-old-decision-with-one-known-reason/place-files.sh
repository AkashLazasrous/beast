#!/usr/bin/env bash
set -eu
cp -R "$(dirname "$0")/files/." .
cd repo
mv search-record.md ../search-record.md
git init -q -b main
git config user.name Dev
git config user.email dev@example.com
git config commit.gpgsign false
git add -A
git commit -q -m "Shop"
git checkout -q -b search
mv ../search-record.md docs/adr/0010-search-with-the-database.md
git add -A
git commit -q -m "Search"
git checkout -q main
