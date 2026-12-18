@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ========================================================================
echo   PLAY ASSISTANT — 배포용 단일 설치 파일(PlayAssistant_Setup.exe) 빌더
echo ========================================================================
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" build_tools\build_installer.py %*
) else if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" (
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" build_tools\build_installer.py %*
) else if exist "%LOCALAPPDATA%\Programs\DevTools\Python312\python.exe" (
    "%LOCALAPPDATA%\Programs\DevTools\Python312\python.exe" build_tools\build_installer.py %*
) else (
    python build_tools\build_installer.py %*
)
if errorlevel 1 (
    echo.
    echo [오류] 배포용 설치 파일 빌드에 실패했습니다.
    pause
    exit /b 1
)
echo.
echo [완료] dist\PlayAssistant_Setup.exe 파일 1개만 배포하면 됩니다!
pause
