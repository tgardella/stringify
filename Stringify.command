#!/bin/bash
# Double-click to open Stringify.
cd "$(dirname "$0")" || exit 1
URL="http://127.0.0.1:8765/"

fail() {
  echo
  echo "$1"
  read -r -p "Press Enter to close this window."
  exit 1
}

# Already running? Just open the browser.
if curl -s -o /dev/null "$URL"; then
  open "$URL"
  exit 0
fi

PY=$(command -v python3) || fail "Python 3 was not found. Install it from https://www.python.org/downloads/ and double-click this file again."

if [ ! -x .venv/bin/python ] || [ ! -f .venv/.installed ] || [ pyproject.toml -nt .venv/.installed ]; then
  echo "First-time setup, this takes a minute..."
  { [ -x .venv/bin/python ] || "$PY" -m venv .venv; } \
    && .venv/bin/pip install --quiet --upgrade pip \
    && .venv/bin/pip install --quiet -e . \
    && touch .venv/.installed \
    || fail "Setup failed. See the messages above (the README has troubleshooting tips)."
fi

echo "Stringify is running. Close this window to quit Stringify."
PYTHONPATH="$PWD/src" exec .venv/bin/python -m stringify
