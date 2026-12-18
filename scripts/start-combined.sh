#!/usr/bin/env bash
# Start LearnLive and AuraScan as one publicly reachable application.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PYTHON="${PYTHON:-python3}"
AURASCAN_PORT="${AURASCAN_PORT:-8000}"
PORT="${PORT:-3000}"

if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then
  echo "Node.js and npm are required." >&2
  exit 1
fi
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  echo "Python 3.9 or newer is required (set PYTHON to its executable)." >&2
  exit 1
fi

if [ ! -d node_modules ]; then
  echo "Installing the LearnLive frontend dependencies..."
  npm install --no-audit --no-fund
fi

if [ ! -x .venv/bin/python ]; then
  echo "Creating the AuraScan Python environment..."
  "$PYTHON" -m venv .venv
fi

if ! .venv/bin/python -c 'import fastapi, uvicorn, cv2, numpy, multipart, openpyxl, fpdf, cryptography' >/dev/null 2>&1; then
  echo "Installing AuraScan Python dependencies (first run only)..."
  .venv/bin/python -m pip install --disable-pip-version-check -r aurascan/requirements.txt
fi

if [ "${SKIP_BUILD:-0}" != "1" ]; then
  echo "Building the combined LearnLive frontend..."
  npm run build:combined
fi

export AURASCAN_DATA="${AURASCAN_DATA:-$ROOT/aurascan/data}"
export AURASCAN_NO_BROWSER=1
export AURASCAN_BEHIND_PROXY=1
export AURASCAN_INTERNAL_URL="${AURASCAN_INTERNAL_URL:-http://127.0.0.1:${AURASCAN_PORT}}"
# Python starts before server.mjs loads .env. Pass only the optional school storage
# root across; never print or forward other values from the local environment file.
if [ -z "${SCHOOL_HUB_AURASCAN_ROOT:-}" ] && [ -f "$ROOT/.env" ]; then
  SCHOOL_HUB_AURASCAN_ROOT="$(
    cd "$ROOT" && node --input-type=module -e \
      "import {loadEnvFile} from './env.mjs'; loadEnvFile('.env'); process.stdout.write(process.env.SCHOOL_HUB_AURASCAN_ROOT || '')"
  )"
  export SCHOOL_HUB_AURASCAN_ROOT
fi
# AURASCAN_URL and AURASCAN_BROWSER_URL may be supplied in the shell or .env.
# With neither set, the integration uses same-origin browser scans.
mkdir -p "$AURASCAN_DATA"

echo "Starting AuraScan on the internal port ${AURASCAN_PORT}..."
(
  cd "$ROOT/aurascan"
  exec "$ROOT/.venv/bin/python" -m app.serve \
    --host "${AURASCAN_BIND_HOST:-127.0.0.1}" \
    --port "$AURASCAN_PORT" \
    --no-browser \
    --proxy
) &
AURA_PID=$!

cleanup() {
  kill "$AURA_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

# Wait for AuraScan rather than starting the public proxy into a dead process.
READY=0
for _ in $(seq 1 90); do
  if ! kill -0 "$AURA_PID" 2>/dev/null; then
    wait "$AURA_PID" || true
    echo "AuraScan exited during startup." >&2
    exit 1
  fi
  if "$ROOT/.venv/bin/python" - <<PY >/dev/null 2>&1
import urllib.request
urllib.request.urlopen('http://127.0.0.1:${AURASCAN_PORT}/api/public/branding', timeout=1).read(1)
PY
  then
    READY=1
    break
  fi
  sleep 1
done
if [ "$READY" != "1" ]; then
  echo "AuraScan did not become ready within 90 seconds." >&2
  exit 1
fi

echo "Combined app: http://localhost:${PORT}/ (AuraScan) and /learnlive/ (LearnLive)"
echo "AuraScan data: $AURASCAN_DATA"
export PORT
export AURASCAN_INTERNAL_URL
exec node server.mjs
