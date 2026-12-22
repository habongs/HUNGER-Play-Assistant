@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ========================================================================
echo   HUNGER MetaForge 저부하 데이터 수집 & 빌드 공통점 고신뢰 합의 분석기
echo   (24시간 로컬 캐시 · 3.5초+ 서버 보호 간격 · 개인 DB 완전 격리)
echo ========================================================================
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" tools\metaforge_sync.py %*
) else if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" (
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" tools\metaforge_sync.py %*
) else if exist "%LOCALAPPDATA%\Programs\DevTools\Python312\python.exe" (
    "%LOCALAPPDATA%\Programs\DevTools\Python312\python.exe" tools\metaforge_sync.py %*
) else (
    python tools\metaforge_sync.py %*
)
pause
