@echo off
title Bonrein - close this window to stop the app
cd /d "%~dp0"
curl -s -o nul -m 5 http://127.0.0.1:8000/api/ai/status && (start "" http://localhost:8000 & exit /b)
if not exist data mkdir data
if exist .venv\bonrein-installed.txt goto ready

rem ---- first run on this computer: make the private Python environment and install the packages (once, a few minutes)
where py >nul 2>&1
if errorlevel 1 (
  echo Bonrein needs Python 3.12. Install it from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^),
  echo then double-click run.bat again.
  pause
  exit /b 1
)
echo First run: setting up Bonrein's packages. This happens once and takes a few minutes.
if not exist .venv\Scripts\python.exe (py -3.12 -m venv .venv 2>nul || py -m venv .venv)
if not exist .venv\Scripts\python.exe (
  echo Could not create the Python environment in this folder. Check that Python 3.12 is installed.
  pause
  exit /b 1
)
.venv\Scripts\python -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo Some packages did not install. Check the internet connection and run run.bat again.
  echo ^(Nothing is lost: the next run continues where this one stopped.^)
  pause
  exit /b 1
)
echo %date% %time% > .venv\bonrein-installed.txt

:ready
echo Starting Bonrein. Your browser will open when it is ready (about 15 seconds).
echo Keep this window open. Close it to stop the app.
rem wait in the background until the server answers, then open the browser
start "" /b cmd /q /c "for /l %%i in (1,1,60) do (curl -s -o nul -m 3 http://127.0.0.1:8000/api/ai/status && (start "" http://localhost:8000 & exit) || ping -n 3 127.0.0.1 >nul)"
set fails=0
:run
echo [%date% %time%] starting >> data\run_log.txt
.venv\Scripts\python -m uvicorn app:app --app-dir src --port 8000 --no-access-log > data\server_log.txt 2>&1
echo [%date% %time%] stopped, exit code %errorlevel% >> data\run_log.txt
copy /y data\server_log.txt data\server_log_last_crash.txt >nul
set /a fails+=1
if %fails% geq 3 (
  echo The app stopped 3 times in a row. The last lines of its log:
  powershell -NoProfile -Command "Get-Content data\server_log.txt -Tail 15"
  echo Full log: data\server_log_last_crash.txt
  pause
  set fails=0
)
echo The app stopped. Restarting in 5 seconds...
ping -n 6 127.0.0.1 >nul
goto run
