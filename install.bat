@echo off
title StallSync - install
cd /d "%~dp0"
echo.
echo  Installing StallSync (needs internet once, for the downloads)...
echo.
set PY=
where py >nul 2>nul && set PY=py -3
if "%PY%"=="" where python >nul 2>nul && set PY=python
if "%PY%"=="" (
  echo  Python is not installed. Install Python 3.11 or newer from https://www.python.org/downloads/
  echo  and tick "Add python.exe to PATH" during setup. Then run install.bat again.
  pause
  exit /b 1
)
%PY% -m venv .venv || (echo Could not create the virtual environment & pause & exit /b 1)
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install -r requirements.txt || (echo Install failed - see the messages above & pause & exit /b 1)
echo.
echo  Done. Next: right-click allow_firewall.bat and choose "Run as administrator" (one time),
echo  then double-click start.bat
echo.
pause
