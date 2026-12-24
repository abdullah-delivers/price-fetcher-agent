#!/bin/sh
# Price Fetcher Agent UI - double-click / run from terminal.
cd "$(dirname "$0")" || exit 1
PYTHONPATH=src exec python3 -m price_agent ui "$@"
