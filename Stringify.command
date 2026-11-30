#!/bin/bash
# Double-click to open Stringify.
cd "$(dirname "$0")" || exit 1
URL="http://127.0.0.1:8765/"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

pause() {
  echo
  echo "$1"
  read -r -p "Press Enter to close this window."
}

# Something already on the port?
if curl -s --max-time 2 -o /dev/null "$URL"; then
  if curl -sf --max-time 2 -o /dev/null "${URL}api/inventory"; then
    open "$URL"   # Stringify is already running
    exit 0
  fi
  pause "Port 8765 is used by another program. Quit that program (or restart your Mac) and double-click this file again."
  exit 1
fi

PY=""
for cand in python3.14 python3.13 python3.12 python3.11 python3; do
  if p=$(command -v "$cand") && "$p" -c 'import sys; assert sys.version_info >= (3, 11)' >/dev/null 2>&1; then
    PY="$p"; break
  fi
done
if [ -z "$PY" ]; then
  pause "Python 3.11 or newer was not found. Install it from https://www.python.org/downloads/ and double-click this file again."
  exit 1
fi

if [ ! -x .venv/bin/python ] || [ ! -f .venv/.installed ] || [ pyproject.toml -nt .venv/.installed ]; then
  echo "First-time setup, this takes a minute..."
  { [ -x .venv/bin/python ] || "$PY" -m venv .venv; } \
    && .venv/bin/python -m pip install --quiet --upgrade pip \
    && .venv/bin/python -m pip install --quiet -e . \
    && touch .venv/.installed \
    || { pause "Setup failed. See the messages above (the README has troubleshooting tips)."; exit 1; }
fi

echo "Stringify is running. Close this window to quit Stringify."
PYTHONPATH="$PWD/src" .venv/bin/python -m stringify
status=$?
if [ $status -ne 0 ]; then
  pause "Stringify stopped with an error (see above)."
  exit $status
fi
