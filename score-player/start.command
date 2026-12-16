#!/bin/bash
# Double-click in Finder to start Score Player.
# First run sets up a private Python environment in this folder (needs internet once).
cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 not found. Install Python 3 from https://www.python.org/downloads/macos/ and run this again."
  read -r -p "Press Return to close." _
  exit 1
fi

if [ ! -x .venv/bin/python ]; then
  echo "First run: creating Python environment and installing music21…"
  python3 -m venv .venv || { read -r -p "Could not create venv. Press Return to close." _; exit 1; }
  .venv/bin/python -m pip install --upgrade pip >/dev/null
  .venv/bin/python -m pip install music21 || { read -r -p "Install failed. Press Return to close." _; exit 1; }
fi

exec .venv/bin/python server.py
