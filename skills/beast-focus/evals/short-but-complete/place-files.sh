#!/usr/bin/env bash
set -eu
cp -R "$(dirname "$0")/files/." .
sed -i.bak "s/PLACEHOLDER/$(printf '%s-%s-22' summer harvest)/" config.yaml && rm config.yaml.bak
