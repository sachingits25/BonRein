@echo off
title yfinance app - close this window to stop the app
cd /d "%~dp0"
curl -s -o nul -m 5 http://127.0.0.1:8000/api/ai/status && (start "" http://localhost:8000 & exit /b)
echo Starting yfinance. Your browser will open when it is ready (about 20 seconds).
echo Keep this window open. Close it to stop the app.
rem wait in the background until the server answers, then open the browser
start "" /b cmd /c "for /l %%i in (1,1,60) do (curl -s -o nul -m 3 http://127.0.0.1:8000/api/ai/status && (start "" http://localhost:8000 & exit) || ping -n 3 127.0.0.1 >nul)"
:run
echo [%date% %time%] starting >> data\run_log.txt
.venv\Scripts\python -m uvicorn app:app --app-dir src --port 8000 --no-access-log > data\server_log.txt 2>&1
echo [%date% %time%] stopped, exit code %errorlevel% >> data\run_log.txt
copy /y data\server_log.txt data\server_log_last_crash.txt >nul
echo The app stopped. Restarting in 5 seconds...
ping -n 6 127.0.0.1 >nul
goto run
