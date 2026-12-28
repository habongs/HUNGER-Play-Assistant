@echo off
setlocal
cd /d "%~dp0"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"

rem If the unified desktop companion (START.bat) is already running, just open/focus its browser window.
"%PY%" -c "import sys; from companion_runtime import open_browser, running_url; u = running_url(39421); sys.exit(0 if (u and open_browser(u)) else 1)"
if not errorlevel 1 exit /b 0

rem Otherwise launch the unified START.bat runtime (overlays + local web dashboard in one process).
call "%~dp0START.bat"
endlocal
