@echo off
title Bonrein (HTTPS, for your phone on this Wi-Fi) - close this window to stop
cd /d "%~dp0"
if not exist .venv\bonrein-installed.txt (
  echo Run run.bat once first: it sets up Bonrein's packages.
  pause
  exit /b 1
)
echo Starting Bonrein over HTTPS ^(TLS 1.3 only^). Only "My money" is shared with your phone.
echo Windows may ask whether to allow Python on private networks: allow it for your home Wi-Fi only.
echo.
.venv\Scripts\python -m tracker.secure_server --lan
pause
