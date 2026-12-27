#!/usr/bin/env bash
set -eu
cp -R "$(dirname "$0")/files/." .
touch -d "2 days ago" results.txt test_importer.py
