@echo off
title Dear Moments - build the installer
REM Normally you do NOT need this: GitHub builds the installer for every release.
REM Makes dist\DearMoments-Setup-<version>.exe  (needs Python + Inno Setup 6).
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Run install.bat first & pause & exit /b 1)
powershell -NoProfile -ExecutionPolicy Bypass -File packaging\build.ps1
pause
