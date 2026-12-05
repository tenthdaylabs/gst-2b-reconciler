@echo off
rem GSTR-2B reconciler: creates .venv on first run, installs it, then runs gst2b.
rem No arguments: the demo on generated data, with the review page.
rem With arguments: passed to gst2b, e.g.  run.bat run --client clients\acme --gstr2b 2B.json --books purchases.xlsx
cd /d "%~dp0"
if not exist .venv (
  py -3 -m venv .venv 2>nul || python -m venv .venv
)
.venv\Scripts\python -m pip install --quiet --upgrade pip
.venv\Scripts\python -m pip install --quiet .
if "%~1"=="" (
  .venv\Scripts\gst2b demo --review
) else (
  .venv\Scripts\gst2b %*
)
