@echo off
title Price Fetcher Agent
cd /d "%~dp0"
set PYTHONPATH=src
echo Starting Price Fetcher Agent...
echo Your browser will open with the red and yellow UI.
echo Keep this window open while you use it. Close it to stop.
echo.
python -m price_agent ui
if errorlevel 1 (
  echo.
  echo Something went wrong. Is Python installed and on PATH?
  echo Install Python 3.11 or newer from python.org, tick
  echo "Add python.exe to PATH", then double-click this file again.
  pause
)
