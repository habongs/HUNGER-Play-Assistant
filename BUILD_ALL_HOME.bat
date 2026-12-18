@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ========================================================================
echo   Play Assistant v3.0.0 — 전체 빌드(Standard/Portable/Diag + 배포용 단일 Setup EXE) 및 자동 검증
echo ========================================================================
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" build_tools\verify_home_builds.py --build-all
    if not errorlevel 1 ".venv\Scripts\python.exe" build_tools\build_installer.py --skip-pyinstaller
) else if exist "%LOCALAPPDATA%\Programs\DevTools\Python312\python.exe" (
    "%LOCALAPPDATA%\Programs\DevTools\Python312\python.exe" build_tools\verify_home_builds.py --build-all
    if not errorlevel 1 "%LOCALAPPDATA%\Programs\DevTools\Python312\python.exe" build_tools\build_installer.py --skip-pyinstaller
) else (
    where py >nul 2>nul
    if not errorlevel 1 (
        py -3 build_tools\verify_home_builds.py --build-all
        if not errorlevel 1 py -3 build_tools\build_installer.py --skip-pyinstaller
    ) else (
        python build_tools\verify_home_builds.py --build-all
        if not errorlevel 1 python build_tools\build_installer.py --skip-pyinstaller
    )
)
echo.
echo [안내] 빌드 산출물, 배포용 단일 설치 파일(dist\PlayAssistant_Setup.exe) 및 5개 테스트 실행기가 dist\ 폴더에 생성되었습니다.
pause
