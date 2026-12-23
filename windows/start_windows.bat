@echo off
setlocal
cd /d "%~dp0\.."

if not exist ".venv\Scripts\python.exe" (
    echo [ERR] Virtual environment not found. Run windows\install_windows.bat first.
    exit /b 1
)

rem Keep explicit ports shareable. Otherwise launch a fresh Brain, even if
rem an older MiniSkydive session is still listening on the default port.
set "OWNER_FLAG="
if defined PORT_BRAIN goto port_ready
for /f %%P in ('.venv\Scripts\python.exe -c "import socket; s=socket.socket(); s.bind(('127.0.0.1',0)); print(s.getsockname()[1] if socket.socket().connect_ex(('127.0.0.1',8790)) == 0 else 8790)"') do set "PORT_BRAIN=%%P"
if not defined PORT_BRAIN exit /b 1
set "OWNER_FLAG=--owns-backend"
:port_ready
if not defined MINISKYDIVE_AUTO_ROUTE set "MINISKYDIVE_AUTO_ROUTE=1"
if not defined MINISKYDIVE_START_MUTED set "MINISKYDIVE_START_MUTED=1"
echo ==^> Starting MiniSkydive Brain on http://127.0.0.1:%PORT_BRAIN% ...
start "MiniSkydive-Brain" /min ".venv\Scripts\python.exe" -m skydive_agent.cli serve --config config.toml --target windows --live --port %PORT_BRAIN%

timeout /t 2 /nobreak >nul
echo ==^> Launching MiniSkydive Windows Floating Companion...
".venv\Scripts\python.exe" windows\miniskydive_win.py --url ws://127.0.0.1:%PORT_BRAIN%/v1/session %OWNER_FLAG%
