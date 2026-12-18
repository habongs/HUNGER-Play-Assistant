@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ========================================================================
echo   PLAY ASSISTANT — 역공학 방지 보안 배포 설치기 (Hardened Setup EXE) 빌더
echo   [Cython x64 .pyd 네이티브 컴파일 + 256-bit 암호화 볼트 + 웹 난독화]
echo ========================================================================
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" build_tools\build_installer.py --hardened %*
) else if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" (
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" build_tools\build_installer.py --hardened %*
) else if exist "%LOCALAPPDATA%\Programs\DevTools\Python312\python.exe" (
    "%LOCALAPPDATA%\Programs\DevTools\Python312\python.exe" build_tools\build_installer.py --hardened %*
) else (
    python build_tools\build_installer.py --hardened %*
)
if errorlevel 1 (
    echo.
    echo [오류] 보안 배포 설치 파일 빌드에 실패했습니다.
    echo Cython / MSVC C++ Build Tools 미설치 시 아래 명령을 최초 1회 실행하세요:
    echo   powershell -ExecutionPolicy Bypass -File build_tools\setup_hardened_env.ps1 -InstallMsvc
    pause
    exit /b 1
)
echo.
echo [완료] dist\PlayAssistant_Setup_Hardened.exe 보안 배포 파일 생성이 완료되었습니다!
pause
