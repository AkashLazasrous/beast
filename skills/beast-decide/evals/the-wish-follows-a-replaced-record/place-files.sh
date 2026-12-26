#!/usr/bin/env bash
set -eu
cp -R "$(dirname "$0")/files/." .
cd repo
git init -q -b main
git add -A
git -c user.name=Dev -c user.email=dev@example.com -c commit.gpgsign=false commit -q -m "Shop"
