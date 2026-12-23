@echo off
setlocal
cd /d "%~dp0\.."
if not exist ".venv\Scripts\python.exe" (
    echo Run windows\install_windows.bat first.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -B windows\agnes_trial.py %*
if errorlevel 1 (
    echo Agnes trial ended with an error. Your default setup has not changed.
    pause
    exit /b 1
)

