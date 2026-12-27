@echo off
setlocal
cd /d "%~dp0\.."

echo ==^> MiniSkydive Windows 10/11 Installer
where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python 3.11+ not found in PATH. Install Python 3.11 or 3.12 from python.org ^(check "Add Python to PATH"^).
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [..] Creating virtual environment .venv...
    python -m venv .venv
    if errorlevel 1 goto failed
)

echo [..] Installing MiniSkydive brain + local SenseVoice ASR + Windows companion dependencies...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -e . mss
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip install --no-deps silero-vad
if errorlevel 1 goto failed

echo [OK] Installation complete! Run windows\start_windows.bat to launch MiniSkydive.
exit /b 0

:failed
echo [ERR] Installation failed. Check the error above before launching MiniSkydive.
pause
exit /b 1
