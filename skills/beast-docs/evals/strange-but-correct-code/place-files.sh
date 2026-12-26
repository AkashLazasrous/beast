#!/usr/bin/env bash
set -eu
here="$(dirname "$0")/files"
cp -R "$here/project/." .
mkdir -p .venv/lib/python3.12
cp -R "$here/packages" .venv/lib/python3.12/site-packages
printf 'version = 3.12.3\n' > .venv/pyvenv.cfg
