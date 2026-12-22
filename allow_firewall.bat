@echo off
title Dear Moments - allow phones and cameras through Windows Firewall
REM Run as administrator (right-click > Run as administrator). Only needed once per laptop.
net session >nul 2>&1 || (echo Please right-click this file and choose "Run as administrator". & pause & exit /b 1)
netsh advfirewall firewall delete rule name="StallSync" >nul 2>&1
netsh advfirewall firewall delete rule name="Dear Moments" >nul 2>&1
netsh advfirewall firewall add rule name="Dear Moments" dir=in action=allow protocol=TCP localport=8080,8443 profile=any
netsh advfirewall firewall add rule name="Dear Moments" dir=in action=allow protocol=TCP localport=2121 profile=any
netsh advfirewall firewall add rule name="Dear Moments" dir=in action=allow protocol=TCP localport=60000-60050 profile=any
echo.
echo Done: ports 8080 and 8443 (phones/dashboard/live camera), 2121 and 60000-60050 (camera FTP) are open.
echo If you changed the ports in config.yaml, edit this file to match.
pause
