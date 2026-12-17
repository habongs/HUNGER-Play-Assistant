@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ========================================================================
echo   Play Assistant v2.2.0 — 집 게이밍 PC 전체 빌드(Standard/Portable/Diag · Zero-OpenCV 경량 엔진) 및 자동 검증
echo ========================================================================
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" build_tools\verify_home_builds.py --build-all
) else (
    where py >nul 2>nul
    if not errorlevel 1 (
        py -3 build_tools\verify_home_builds.py --build-all
    ) else (
        python build_tools\verify_home_builds.py --build-all
    )
)
echo.
echo [안내] 빌드 산출물 및 5개 시나리오 테스트 실행기가 dist\ 폴더에 생성되었습니다.
pause
