#!/usr/bin/env sh
# GSTR-2B reconciler: makes .venv on first run, installs the tool, then opens the app in your browser.
# With arguments they go to gst2b instead, e.g.  ./run.sh run --client clients/acme --gstr2b 2B.json --books purchases.xlsx
set -e
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
if [ ! -d .venv ]; then
  echo "First start: setting up (a minute or two)..."
  "$PY" -m venv .venv
  .venv/bin/python -m pip install --quiet --upgrade pip
  .venv/bin/python -m pip install --quiet .
fi
if [ "$#" -eq 0 ]; then
  exec .venv/bin/gst2b app
fi
exec .venv/bin/gst2b "$@"
