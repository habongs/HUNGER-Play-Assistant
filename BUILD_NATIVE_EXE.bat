@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ========================================================================
echo   PLAY ASSISTANT — 순수 네이티브 단일 실행 파일(dist\PlayAssistant.exe) 빌더
echo ========================================================================
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" "%~dp0build_tools\build_native_exe.py" %*
) else (
    py -3 "%~dp0build_tools\build_native_exe.py" %*
)
echo.
pause
