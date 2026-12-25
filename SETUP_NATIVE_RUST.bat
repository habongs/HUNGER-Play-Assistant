@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ========================================================================
echo   PLAY ASSISTANT — Rust + MSVC 네이티브 엔진 원클릭 설치 및 빌드
echo ========================================================================
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_tools\setup_native_rust.ps1" -InstallToolchains
echo.
pause
