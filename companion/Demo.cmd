@echo off
setlocal
set "GK10_RUNTIME=%~dp0..\research\no-adapter-20261020\ble-tools\.venv\Scripts\pythonw.exe"
if not exist "%GK10_RUNTIME%" (
  echo The existing keyboard Python runtime was not found. See README.md.
  pause
  exit /b 1
)
start "" "%GK10_RUNTIME%" "%~dp0app.py" --demo
