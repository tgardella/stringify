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

# Newest modification time of the app's code (seconds since 1970).
code_mtime() {
  find src -type f \( -name '*.py' -o -name '*.js' -o -name '*.css' -o -name '*.html' \) -print0 \
    | xargs -0 stat -f %m | sort -n | tail -1
}

# Stop the Stringify server listening on our port (only if it really is Stringify).
stop_running() {
  for pid in $(lsof -ti tcp:8765 -sTCP:LISTEN 2>/dev/null); do
    if ps -p "$pid" -o command= | grep -q -- "-m stringify"; then
      kill "$pid" 2>/dev/null
    fi
  done
  for _ in $(seq 1 50); do   # wait up to 10 s for the port to free up
    curl -s --max-time 1 -o /dev/null "$URL" || return 0
    sleep 0.2
  done
  return 1
}

# Something already on the port?
if curl -s --max-time 2 -o /dev/null "$URL"; then
  if ! curl -sf --max-time 2 -o /dev/null "${URL}api/inventory"; then
    pause "Port 8765 is used by another program. Quit that program (or restart your Mac) and double-click this file again."
    exit 1
  fi
  # Stringify is already running. Is it older than the code in this folder?
  status_json=$(curl -sf --max-time 2 "${URL}api/status" || echo '{}')
  started=$(printf '%s' "$status_json" | sed -n 's/.*"started": *\([0-9.]*\).*/\1/p' | cut -d. -f1)
  busy=$(printf '%s' "$status_json" | grep -q '"busy": *true' && echo yes || echo no)
  started=${started:-0}
  if [ "$(code_mtime)" -le "$started" ]; then
    open "$URL"   # up to date: just show it
    exit 0
  fi
  echo "An older copy of Stringify is still running. Restarting it so you get the latest version."
  if [ "$busy" = yes ] || [ "$started" -eq 0 ]; then
    echo
    echo "It may be generating a plan right now. Restarting will cancel that."
    read -r -p "Type r and press Enter to restart now, or just press Enter to keep using the old copy: " ans
    if [ "$ans" != r ] && [ "$ans" != R ]; then
      open "$URL"
      exit 0
    fi
  fi
  stop_running || { pause "Couldn't stop the old copy. Restart your Mac, then double-click this file again."; exit 1; }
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
