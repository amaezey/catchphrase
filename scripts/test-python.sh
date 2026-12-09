#!/bin/sh
set -eu

requirements=$(uv export --locked --script recurring_text.py --no-header)
printf '%s\n' "$requirements" | uv run --with-requirements - -m unittest discover -s tests
