@echo off
REM ============================================================
REM  AI Lead Scoring Engine - one-click dashboard launcher
REM  Starts the Flask server (auto-seeds sample data if empty)
REM  and opens the dashboard in your browser.
REM ============================================================
setlocal
cd /d "%~dp0"

REM Use the project's virtual environment when there is one, else Python on PATH.
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
where "%PY%" >nul 2>nul
if errorlevel 1 if not exist "%PY%" (
  where py >nul 2>nul
  if errorlevel 1 (
    echo Python was not found. Install Python 3.10 or newer from https://www.python.org/downloads/ and try again.
    pause
    exit /b 1
  )
  set "PY=py"
)

echo Starting AI Lead Scoring dashboard...
start "Lead Scoring Dashboard" "%PY%" main.py dashboard

REM give the server a moment to bind port 5000, then open the browser
timeout /t 5 /nobreak >nul
start "" "http://localhost:5000/"

echo.
echo Dashboard running at http://localhost:5000/
echo    Login:  admin  /  changeme
echo Close the "Lead Scoring Dashboard" window to stop the server.
echo.
pause
