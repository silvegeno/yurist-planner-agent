@echo off
rem Planner agent (HW PRO 12): unit tests. ASCII only, CRLF.
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] Python venv not found: .venv\Scripts\python.exe
  echo Create it once: py -3.12 -m venv .venv
  if /i not "%1"=="nopause" pause
  exit /b 1
)

set "PYTHONPATH=."
set "PLANNER_SKIP_DOTENV=1"
echo Running unit tests: no network, no .env, model is mocked.
echo.
".venv\Scripts\python.exe" -m unittest discover -s tests -v
echo.
if errorlevel 1 (echo RESULT: TESTS FAILED) else (echo RESULT: TESTS OK)
if /i not "%1"=="nopause" pause
