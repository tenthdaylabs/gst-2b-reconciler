#!/usr/bin/env sh
# GSTR-2B reconciler: creates .venv on first run, installs it, then runs gst2b.
# No arguments: the demo on generated data, with the review page.
# With arguments: passed to gst2b, e.g.  ./run.sh run --client clients/acme --gstr2b 2B.json --books purchases.xlsx
set -e
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
if [ ! -d .venv ]; then
  "$PY" -m venv .venv
fi
.venv/bin/python -m pip install --quiet --upgrade pip
.venv/bin/python -m pip install --quiet .
if [ "$#" -eq 0 ]; then
  exec .venv/bin/gst2b demo --review
fi
exec .venv/bin/gst2b "$@"
