@echo off
rem Planner agent (HW PRO 12): local start. ASCII only, CRLF.
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] Python venv not found: .venv\Scripts\python.exe
  echo Create it once: py -3.12 -m venv .venv
  if /i not "%1"=="nopause" pause
  exit /b 1
)
if not exist ".env" (
  echo [ERROR] .env not found. Copy .env.example to .env and add OPENROUTER_API_KEY.
  if /i not "%1"=="nopause" pause
  exit /b 1
)

set "PORT=8004"
for /f "usebackq tokens=1,* delims==" %%a in (`findstr /b /c:"PORT=" ".env"`) do set "PORT=%%b"

if not defined HTTPS_PROXY (
  netstat -ano | findstr /R /C:"127.0.0.1:10809 .*LISTENING" >nul 2>&1
  if not errorlevel 1 (
    set "HTTPS_PROXY=http://127.0.0.1:10809"
    set "HTTP_PROXY=http://127.0.0.1:10809"
    echo [i] Local proxy 127.0.0.1:10809 is listening: HTTPS_PROXY set for this window.
  ) else (
    echo [!] No local proxy on 127.0.0.1:10809. OpenRouter may be unreachable from this PC.
    echo     Start your proxy client ^(xray/Happ^) if the model check fails.
  )
)

netstat -an | findstr "LISTENING" | findstr ":%PORT% " >nul
if not errorlevel 1 (
  echo [!] Port %PORT% is already in use - opening http://127.0.0.1:%PORT%/
  start "" "http://127.0.0.1:%PORT%/"
  if /i not "%1"=="nopause" pause
  exit /b 0
)

echo Starting server: http://127.0.0.1:%PORT%/
echo Press Ctrl+C in this window to stop the server.
if /i not "%1"=="nobrowser" (
  start "" /b ".venv\Scripts\python.exe" -c "import time,webbrowser;time.sleep(3);webbrowser.open('http://127.0.0.1:%PORT%/')"
)
".venv\Scripts\python.exe" server.py
echo.
echo Server stopped.
if /i not "%1"=="nopause" pause
