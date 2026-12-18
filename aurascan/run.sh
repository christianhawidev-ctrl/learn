#!/usr/bin/env bash
# AuraScan for macOS, Linux and Raspberry Pi
#   ./run.sh                    start on http://localhost:8000
#   ./run.sh --https            also https://<ip>:8443 so phone and tablet cameras work
#   ./run.sh 9000               use another port (same as --port 9000)
#   ./run.sh --help             all options
set -e
cd "$(dirname "$0")"

# old style "./run.sh 8000" still works
if [[ "$1" =~ ^[0-9]+$ ]]; then set -- --port "$@"; fi

PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo ""
  echo "  Python 3.9 or newer is needed."
  echo "  macOS:   download it from https://www.python.org/downloads/  (or: brew install python)"
  echo "  Ubuntu / Debian / Raspberry Pi:  sudo apt install python3 python3-venv python3-pip"
  echo "  Fedora:  sudo dnf install python3"
  exit 1
fi

# Use the system Python if everything is already installed; otherwise make a private environment (.venv)
if [ "$AURASCAN_VENV" = "1" ] || [ -x .venv/bin/python ] || ! "$PY" -c 'import fastapi, uvicorn, cv2, numpy, multipart, openpyxl, fpdf, cryptography' 2>/dev/null; then
  if [ ! -x .venv/bin/python ]; then
    echo "  First start: setting up AuraScan (takes a few minutes, only once) ..."
    "$PY" -m venv .venv || { echo "  Could not create a virtual environment. On Debian/Ubuntu/Pi run: sudo apt install python3-venv"; exit 1; }
  fi
  PY=.venv/bin/python
  if ! "$PY" -c 'import fastapi, uvicorn, cv2, numpy, multipart, openpyxl, fpdf, cryptography' 2>/dev/null; then
    "$PY" -m pip install -q --upgrade pip
    "$PY" -m pip install -q -r requirements.txt
  fi
fi

exec "$PY" -m app.serve "$@"
