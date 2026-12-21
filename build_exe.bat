@echo off
title StallSync - build a standalone .exe
REM Optional: makes dist\StallSync\StallSync.exe so the stall laptop does not need Python.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Run install.bat first & pause & exit /b 1)
.venv\Scripts\python -m pip install pyinstaller
.venv\Scripts\pyinstaller --noconfirm --clean --name StallSync --console ^
  --add-data "web;web" ^
  --collect-data cv2 ^
  --collect-submodules uvicorn ^
  --collect-submodules pyftpdlib ^
  --hidden-import win32timezone ^
  run_stallsync.py || (echo Build failed & pause & exit /b 1)
copy /Y config.yaml dist\StallSync\
copy /Y config.example.yaml dist\StallSync\
copy /Y allow_firewall.bat dist\StallSync\
xcopy /E /I /Y templates dist\StallSync\templates >nul
if not exist dist\StallSync\hotfolder mkdir dist\StallSync\hotfolder
echo.
echo Built: dist\StallSync\StallSync.exe  (copy the whole dist\StallSync folder to the stall laptop)
pause
