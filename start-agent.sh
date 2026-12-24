#!/bin/sh
# Price Fetcher Agent — start (Mac / Linux). Double-click or run in terminal.
cd "$(dirname "$0")" || exit 1
if [ -x ".venv/bin/python" ]; then
  PYTHONPATH=src exec .venv/bin/python -m price_agent ui "$@"
elif command -v python3 >/dev/null 2>&1; then
  PYTHONPATH=src exec python3 -m price_agent ui "$@"
else
  echo "Python was not found. Run ./install.sh first — it checks"
  echo "everything and tells you exactly what to install."
  exit 1
fi
