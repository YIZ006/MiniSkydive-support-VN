@echo off
setlocal
cd /d "%~dp0.."
set "PYTHONPATH=%CD%\src"
".venv\Scripts\python.exe" -m skydive_agent.windows_calibration
if errorlevel 1 pause
