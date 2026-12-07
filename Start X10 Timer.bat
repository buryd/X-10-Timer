@echo off
cd /d "%~dp0"
set "PYTHONPATH=%~dp0vendor;%PYTHONPATH%"

where py >nul 2>&1
if %errorlevel%==0 (
  py -3 -m x10timer
  if errorlevel 1 pause
  exit /b
)

where python >nul 2>&1
if %errorlevel%==0 (
  python -m x10timer
  if errorlevel 1 pause
  exit /b
)

echo Install Python 3 from https://www.python.org/downloads/
echo On the first screen, check "Add python.exe to PATH".
echo Then double-click this file again.
pause
