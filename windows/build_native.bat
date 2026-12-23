@echo off
setlocal
cd /d "%~dp0.."
if not exist "build\native" mkdir "build\native"
cargo rustc --offline --locked --release --manifest-path native\Cargo.toml --target-dir build\native -- -C linker=rust-lld -C link-arg=/noentry -C link-arg=/nodefaultlib
if errorlevel 1 exit /b 1
copy /y "build\native\release\miniskydive_native.dll" "src\skydive_agent\miniskydive_native.dll" >nul
if errorlevel 1 (
    echo Please close MiniSkydive before replacing the native DLL.
    exit /b 1
)
echo [OK] Rust image accelerator built.
