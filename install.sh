#!/bin/sh
# Price Fetcher Agent — easy installer (Mac / Linux).
# Usage:  ./install.sh          interactive, launches the app at the end
#         ./install.sh --yes    non-interactive, do not launch (for tests)
set -eu
cd "$(dirname "$0")"
YES=0
[ "${1:-}" = "--yes" ] && YES=1

echo "==============================================="
echo " Price Fetcher Agent — installer"
echo "==============================================="

echo "[1/5] Checking Python 3.11+ ..."
PY=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1 && \
     "$cand" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,11) else 1)' 2>/dev/null; then
    PY="$cand"; break
  fi
done
if [ -z "$PY" ]; then
  echo "  Python 3.11 or newer was not found."
  echo "  Install it from https://www.python.org/downloads/ then run ./install.sh again."
  echo "  (Mac with Homebrew:  brew install python@3.12 )"
  exit 1
fi
echo "  Found: $($PY --version)"

echo "[2/5] Creating private environment (.venv) ..."
if [ ! -x ".venv/bin/python" ]; then
  "$PY" -m venv .venv
fi
echo "  OK — .venv ready. (The app is stdlib-only: nothing to download.)"

echo "[3/5] Checking the app runs ..."
PYTHONPATH=src .venv/bin/python -c \
  "from price_agent.catalog import CATALOG; print(f'  OK — {len(CATALOG)} components loaded')"

echo "[4/5] Preparing your settings file (.env) ..."
if [ -f ".env" ]; then
  echo "  Existing .env kept — your keys are untouched."
else
  cp .env.example .env
  echo "  Created .env — add free keys later in the app's setup card (optional)."
fi

echo "[5/5] Done!"
echo "  Start any time with:  ./start-agent.sh"
echo "  First run: the setup card lets you paste free OpenRouter/Exa"
echo "  keys (optional — sweep/import/fast answers work without)."
if [ "$YES" = "0" ]; then
  echo "  Launching Price Fetcher Agent in your browser..."
  exec ./start-agent.sh
fi
