#!/bin/sh
# Forced command for the GitHub Action's SSH key (see server/README.md).
# Writes the four CSVs from the database and sends them as a gzipped tar on stdout; logs go to stderr.
set -eu
cd "$(dirname "$0")/../.."
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
FLASK_APP=server.app .venv/bin/flask export --out "$out" >&2
tar -C "$out" -czf - official_data_uk.csv official_data_en.csv volunteer_data_uk.csv volunteer_data_en.csv
