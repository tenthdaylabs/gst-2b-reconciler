@echo off
rem GSTR-2B reconciler: makes .venv on first run, installs the tool, then opens the app in your browser.
rem With arguments they go to gst2b instead, e.g.  run.bat run --client clients\acme --gstr2b 2B.json --books purchases.xlsx
cd /d "%~dp0"
if not exist .venv\Scripts\gst2b.exe (
  echo First start: setting up, this takes a minute or two...
  if not exist .venv ( py -3 -m venv .venv 2>nul || python -m venv .venv )
  if not exist .venv\Scripts\python.exe (
    echo Python 3.10 or newer is needed. Get it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
    pause
    exit /b 1
  )
  .venv\Scripts\python -m pip install --quiet --upgrade pip
  .venv\Scripts\python -m pip install --quiet .
)
if "%~1"=="" (
  .venv\Scripts\gst2b app
) else (
  .venv\Scripts\gst2b %*
)
if errorlevel 1 pause
