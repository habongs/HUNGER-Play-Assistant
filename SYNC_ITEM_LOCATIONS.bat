@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ===========================================================================
echo   HUNGER Companion 아이템별 드롭 위치 · 컨테이너 확률 자동 수집기
echo   - 기본 실행: 채집 노드 32종 + 전체 컨테이너 69종 드롭 확률 및 지도 좌표 수집
echo   - 특정 아이템만 심층 조사: SYNC_ITEM_LOCATIONS.bat --item "위석"
echo   - 오프라인 저장 HTML 반영: Import\아이템위치 폴더에 Ctrl+S 저장 후 실행
echo ===========================================================================
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" "%~dp0tools\sync_companion_item_locations.py" --write-seed %*
) else (
    python "%~dp0tools\sync_companion_item_locations.py" --write-seed %*
)
echo.
pause
