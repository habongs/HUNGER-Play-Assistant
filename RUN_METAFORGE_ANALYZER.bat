@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ========================================================================
echo   HUNGER MetaForge 저부하 수집(DB·숙련·퀘스트·지도) & 로컬 DB 최신화
echo   (24시간 로컬 캐시 · 3.5초+ 서버 보호 간격 · 개인화 테이블 100%% 보존)
echo ========================================================================
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" tools\metaforge_sync.py --sync-app-db %*
) else if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" (
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" tools\metaforge_sync.py --sync-app-db %*
) else if exist "%LOCALAPPDATA%\Programs\DevTools\Python312\python.exe" (
    "%LOCALAPPDATA%\Programs\DevTools\Python312\python.exe" tools\metaforge_sync.py --sync-app-db %*
) else (
    python tools\metaforge_sync.py --sync-app-db %*
)
pause
