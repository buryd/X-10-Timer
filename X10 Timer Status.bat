@echo off
cd /d "%~dp0"
set "PYTHONPATH=%~dp0vendor;%PYTHONPATH%"

where pyw >nul 2>&1
if %errorlevel%==0 (
  start "" pyw -3 -m x10timer.remoteboard
  exit /b
)

where pythonw >nul 2>&1
if %errorlevel%==0 (
  start "" pythonw -m x10timer.remoteboard
  exit /b
)

echo Install Python 3 from https://www.python.org/downloads/
echo On the first screen, check "Add python.exe to PATH".
echo Then double-click this file again.
pause
