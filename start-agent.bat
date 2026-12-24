@echo off
setlocal EnableExtensions
title Price Fetcher Agent
cd /d "%~dp0"
set "PYTHONPATH=src"
echo Starting Price Fetcher Agent...
echo Your browser will open with the red and yellow UI.
echo Keep this window open while you use it. Close it to stop.
echo.
if exist ".venv\Scripts\python.exe" goto :run_venv
py -3 -c "import sys; raise SystemExit(0 if sys.version_info>=(3,11) else 1)" >nul 2>nul && goto :run_py
python -c "import sys; raise SystemExit(0 if sys.version_info>=(3,11) else 1)" >nul 2>nul && goto :run_python
echo Python 3.11+ was not found.
echo Double-click install.bat in this folder first - it sets
echo everything up and tells you exactly what to install.
pause
exit /b 1
:run_venv
".venv\Scripts\python.exe" -m price_agent ui %*
goto :done
:run_py
py -3 -m price_agent ui %*
goto :done
:run_python
python -m price_agent ui %*
:done
if errorlevel 1 (
  echo.
  echo Something went wrong. Try double-clicking install.bat
  echo in this folder, then start again.
  pause
)
endlocal
