@echo off
setlocal
cd /d "%~dp0\.."

if not exist ".venv\Scripts\python.exe" (
    echo [ERR] Virtual environment not found. Run windows\install_windows.bat first.
    pause
    exit /b 1
)

if not defined MINISKYDIVE_AUTO_ROUTE set "MINISKYDIVE_AUTO_ROUTE=1"
if not defined MINISKYDIVE_START_MUTED set "MINISKYDIVE_START_MUTED=1"
".venv\Scripts\python.exe" -m skydive_agent.windows_start
if errorlevel 1 (
    echo [ERR] Kiem tra loi o tren. Neu thieu thu vien, chay windows\install_windows.bat.
    pause
    exit /b 1
)
