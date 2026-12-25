@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ====================================================================
echo   HUNGER Companion 도감 외형(스킨) 재료 자동 동기화 도구
echo   - 온라인 자동 수집 또는 Import\companion_html 저장 HTML 자동 인식
echo ====================================================================
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" "%~dp0tools\sync_companion_cosmetics.py" %*
) else (
    python "%~dp0tools\sync_companion_cosmetics.py" %*
)
echo.
pause
