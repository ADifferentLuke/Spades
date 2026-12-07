#!/bin/bash
# Double-click this file in Finder to start the call agent and open it in your browser.
# Leave the Terminal window it opens running while you use the page; close it to stop.
cd "$(dirname "$0")" || exit 1

# Keep a private Python environment in .venv with the one library we use: keyring, which
# stores your API keys encrypted in the OS's credential store. If it can't be installed,
# the app still runs and saves keys in a .env file instead (and tries again next launch).
if ! .venv/bin/python -c "import keyring" 2>/dev/null; then
  echo "Setting up (first run only, takes a few seconds)..."
  [ -x .venv/bin/python ] || python3 -m venv .venv
  if .venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt; then
    echo "Done."
  else
    echo "Couldn't install keyring; keys will be saved in .env for now."
  fi
fi

PY=.venv/bin/python
[ -x "$PY" ] || PY=python3
"$PY" webui.py
