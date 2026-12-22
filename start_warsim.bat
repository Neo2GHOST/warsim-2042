@echo off
rem Starts WARSIM 2042. The first start prepares everything the game needs; later starts take a few seconds.
rem Usage: start_warsim.bat [port]
setlocal EnableExtensions
title WARSIM 2042
cd /d "%~dp0"
set "PORT=%~1"
if not defined PORT set "PORT=8765"
set "PYTHONPATH=%CD%\backend"
set "PYTHONUTF8=1"
set "VPY=%CD%\.venv\Scripts\python.exe"

curl.exe -s -f -m 3 "http://127.0.0.1:%PORT%/api/info" 2>nul | findstr /c:"fiction_notice" >nul
if not errorlevel 1 (
  echo WARSIM is already running, opening it in the browser.
  start "" "http://127.0.0.1:%PORT%/"
  exit /b 0
)

if exist "%VPY%" "%VPY%" -c "" >nul 2>nul || goto venv
if exist "%VPY%" goto packages

:venv
set "PY="
for %%P in ("py -3" "python" "python3") do if not defined PY (
  %%~P -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul && set "PY=%%~P"
)
if not defined PY (
  echo.
  echo Python 3.12 or newer was not found.
  echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH", then start this file again.
  goto failed
)
echo [1/3] Creating the Python environment...
%PY% -m venv --clear .venv || goto failed

:packages
fc /b "backend\pyproject.toml" ".venv\installed.toml" >nul 2>nul && goto parts
echo [2/3] Installing Python packages, this takes a minute or two...
"%VPY%" -m pip install --disable-pip-version-check -q -e backend || goto failed
copy /y "backend\pyproject.toml" ".venv\installed.toml" >nul

:parts
"%VPY%" tools\prepare_game.py || goto failed

echo.
echo WARSIM runs at http://127.0.0.1:%PORT%/  Close this window to stop it.
echo.
"%VPY%" -m warsim.cli serve --open --port %PORT% || goto failed
exit /b 0

:failed
echo.
echo WARSIM could not start. The reason is written above.
echo If port %PORT% is taken by another program, use a different one: start_warsim.bat 8800
pause
exit /b 1
