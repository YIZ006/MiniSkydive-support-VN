@echo off
setlocal
cd /d "%~dp0"
if exist "..\windows\miniskydive_win.py" cd ..
if not exist ".venv\Scripts\python.exe" (
    echo Run windows\install_windows.bat first.
    exit /b 1
)
set "PY=.venv\Scripts\python.exe"
set "PYTHONPATH=%CD%\src;%PYTHONPATH%"
"%PY%" -c "import PyInstaller,mss" >nul 2>&1
if errorlevel 1 (
    where uv >nul 2>&1
    if errorlevel 1 (
        "%PY%" -m pip install pyinstaller mss
    ) else (
        uv pip install --python "%PY%" pyinstaller mss
    )
    if errorlevel 1 exit /b 1
)
"%PY%" -c "import tkinter; tkinter.Tcl()"
if errorlevel 1 (
    echo [ERR] Tcl/Tk is unavailable. Check the Python installation and build permissions.
    exit /b 1
)
if not defined MINISKYDIVE_BUILD_DIR set "MINISKYDIVE_BUILD_DIR=%CD%\dist\build\windows"
if not defined MINISKYDIVE_DIST_DIR set "MINISKYDIVE_DIST_DIR=%CD%\dist"
if not exist "%MINISKYDIVE_BUILD_DIR%" mkdir "%MINISKYDIVE_BUILD_DIR%"
"%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /platform:x64 /codepage:65001 /out:"%MINISKYDIVE_BUILD_DIR%\UpdateMini.exe" "windows\UpdateMini.cs"
if errorlevel 1 exit /b 1
if not exist "assets\MiniSkydive.ico" exit /b 1
if not exist "assets\MiniSkydive.png" exit /b 1
"%PY%" windows\exe_version.py "%MINISKYDIVE_BUILD_DIR%\version.txt"
if errorlevel 1 exit /b 1
set ICON_ARG=--version-file="%MINISKYDIVE_BUILD_DIR%\version.txt" --icon="%CD%\assets\MiniSkydive.ico" --add-data="%CD%\assets\MiniSkydive.ico;assets" --add-data="%CD%\assets\MiniSkydive.png;assets"
if not exist ".venv\Lib\site-packages\silero_vad\data\silero_vad.onnx" (
    echo Install silero-vad with --no-deps before building.
    exit /b 1
)
set VAD_ARG=--add-data="%CD%\.venv\Lib\site-packages\silero_vad\data\silero_vad.onnx;models"
set "NATIVE_ARG="
if exist "src\skydive_agent\miniskydive_native.dll" set NATIVE_ARG=--add-binary="%CD%\src\skydive_agent\miniskydive_native.dll;skydive_agent"
if exist "src\skydive_agent\mini_desktop.dll" set NATIVE_ARG=%NATIVE_ARG% --add-binary="%CD%\src\skydive_agent\mini_desktop.dll;skydive_agent"
if exist "src\skydive_agent\mini_fishing.dll" set NATIVE_ARG=%NATIVE_ARG% --add-binary="%CD%\src\skydive_agent\mini_fishing.dll;skydive_agent"
"%PY%" -m PyInstaller --noconfirm --noconsole --onefile --name MiniSkydive --add-data="%MINISKYDIVE_BUILD_DIR%\UpdateMini.exe;." %ICON_ARG% %VAD_ARG% %NATIVE_ARG% ^
 --paths "%CD%\src" --collect-submodules uvicorn --collect-submodules websockets --collect-binaries sherpa_onnx ^
 --hidden-import _cffi_backend --exclude-module pytest --exclude-module torch --exclude-module matplotlib ^
 --distpath "%MINISKYDIVE_DIST_DIR%" --workpath "%MINISKYDIVE_BUILD_DIR%\obj" --specpath "%MINISKYDIVE_BUILD_DIR%" ^
 "%CD%\windows\miniskydive_win.py"
if errorlevel 1 exit /b 1
"%PY%" windows\verify_exe.py "%MINISKYDIVE_DIST_DIR%\MiniSkydive.exe"
if errorlevel 1 exit /b 1
echo [OK] %MINISKYDIVE_DIST_DIR%\MiniSkydive.exe
