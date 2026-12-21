#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PYTHON_BIN="${PYTHON_BIN:-python3}"

echo "Fantasy Optimizer local verification"
echo "Project: $ROOT_DIR"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "ERROR: $PYTHON_BIN was not found. Install Python 3.9 or newer."
  exit 1
fi

"$PYTHON_BIN" -c '
import sys
if sys.version_info < (3, 9):
    raise SystemExit("ERROR: Python 3.9 or newer is required")
print(f"Python: {sys.version.split()[0]}")
'

if ! "$PYTHON_BIN" -c 'import numpy, scipy, pytest' >/dev/null 2>&1; then
  echo "ERROR: Test dependencies are missing."
  echo "Run: python3 -m pip install -e \".[dev]\""
  exit 1
fi

"$PYTHON_BIN" -c '
import fantasy_optimizer
from fantasy_optimizer.webapp import API_ROUTES

required = {
    "/api/draft/recommend",
    "/api/leagues/connect",
    "/api/trade/analyze",
    "/api/trade/balance",
    "/api/trade/suggest",
}
missing = sorted(required - set(API_ROUTES))
if missing:
    raise SystemExit("ERROR: Missing API routes: " + ", ".join(missing))
print(f"Package import: OK ({len(API_ROUTES)} dashboard APIs)")
'

echo "Running automated tests..."
"$PYTHON_BIN" -m pytest

if command -v node >/dev/null 2>&1; then
  node --check fantasy_optimizer/static/app.js
  echo "Dashboard JavaScript: OK"
else
  echo "Dashboard JavaScript: SKIPPED (Node.js is not installed; browser use is unaffected)"
fi

if command -v curl >/dev/null 2>&1 && \
  curl -fsS --max-time 2 http://127.0.0.1:8765/ >/dev/null 2>&1; then
  PAGE="$(curl -fsS --max-time 2 http://127.0.0.1:8765/)"
  if [[ "$PAGE" == *"Balance this trade"* ]] && \
     [[ "$PAGE" == *"Find best realistic trades"* ]]; then
    echo "Running dashboard: OK (http://127.0.0.1:8765)"
  else
    echo "ERROR: A dashboard is running, but its trade controls are outdated."
    echo "Stop it with Ctrl-C, then run: fantasy-gui"
    exit 1
  fi
else
  echo "Running dashboard: NOT CHECKED (start it separately with: fantasy-gui)"
fi

echo
echo "PASS: Local code, APIs, automated tests, and available smoke checks are ready."
