@echo off
setlocal EnableExtensions
title Price Fetcher Agent - Installer
cd /d "%~dp0"
echo ===============================================
echo  Price Fetcher Agent - installer
echo ===============================================
echo.

echo [1/6] Checking Python 3.11+ ...
set "PYCMD="
py -3.12 -c "import sys" >nul 2>nul && set "PYCMD=py -3.12"
if not defined PYCMD py -3.11 -c "import sys" >nul 2>nul && set "PYCMD=py -3.11"
if not defined PYCMD py -3 -c "import sys; raise SystemExit(0 if sys.version_info>=(3,11) else 1)" >nul 2>nul && set "PYCMD=py -3"
if not defined PYCMD python -c "import sys; raise SystemExit(0 if sys.version_info>=(3,11) else 1)" >nul 2>nul && set "PYCMD=python"
if defined PYCMD goto :have_python

echo   Python 3.11 or newer was not found on this PC.
where winget >nul 2>nul
if errorlevel 1 goto :no_winget
set /p "ANSWER=  Install Python 3.12 now with winget? [Y/N] "
if /i not "%ANSWER%"=="Y" goto :no_python
echo   Installing Python 3.12 (Windows may ask for permission)...
winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
if errorlevel 1 goto :winget_failed
py -3.12 -c "import sys" >nul 2>nul && set "PYCMD=py -3.12"
if not defined PYCMD goto :restart_needed
goto :have_python

:no_winget
echo   winget is not available either.
goto :no_python
:winget_failed
echo   winget could not install Python.
goto :no_python
:restart_needed
echo   Python installed. Close this window, open a NEW one and
echo   double-click install.bat again so Windows sees the new Python.
pause
exit /b 1
:no_python
echo.
echo   Please install Python 3.12 from https://www.python.org/downloads/
echo   IMPORTANT: tick "Add python.exe to PATH" on the first screen,
echo   then double-click install.bat again.
pause
exit /b 1

:have_python
for /f "delims=" %%V in ('%PYCMD% --version 2^>^&1') do echo   Found: %%V
echo.
echo [2/6] Creating private environment (.venv) ...
if exist ".venv\Scripts\python.exe" goto :venv_ok
%PYCMD% -m venv .venv
if errorlevel 1 goto :venv_failed
:venv_ok
echo   OK - .venv ready. The app is stdlib-only: nothing to download.
goto :check_app
:venv_failed
echo   Could not create .venv. Delete the .venv folder if it exists
echo   and run install.bat again. If it still fails, reinstall Python
echo   from python.org with the "Add python.exe to PATH" box ticked.
pause
exit /b 1

:check_app
echo.
echo [3/6] Checking the app runs ...
set "PYTHONPATH=src"
".venv\Scripts\python.exe" -c "from price_agent.catalog import CATALOG; print('  OK -', len(CATALOG), 'components loaded')"
if errorlevel 1 goto :app_failed
goto :env_step
:app_failed
echo   The app files look incomplete. Re-extract the zip fully
echo   (right-click zip, Extract All) and run install.bat again.
pause
exit /b 1

:env_step
echo.
echo [4/6] Preparing your settings file (.env) ...
if exist ".env" goto :env_keep
copy /y ".env.example" ".env" >nul
echo   Created .env - add free keys later in the app setup card (optional).
goto :shortcut_step
:env_keep
echo   Existing .env kept - your keys are untouched.

:shortcut_step
echo.
echo [5/6] Creating Desktop shortcut ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Price Fetcher Agent.lnk'); $s.TargetPath='%~dp0start-agent.bat'; $s.WorkingDirectory='%~dp0'; $s.Description='Price Fetcher Agent'; $s.Save()" >nul 2>nul
if errorlevel 1 echo   Shortcut skipped (not a problem - use start-agent.bat).
if not errorlevel 1 echo   OK - "Price Fetcher Agent" is on your Desktop.

echo.
echo [6/6] Done! Launching Price Fetcher Agent...
echo   Your browser will open. First run shows a setup card where you
echo   can paste free OpenRouter/Exa keys - optional, the app works
echo   without them. Keep this window open while using the app.
echo.
call "%~dp0start-agent.bat"
endlocal
