@echo off
setlocal
cd /d "%~dp0"
set "PORT=4173"
set "URL=http://127.0.0.1:%PORT%"

echo [Play Assistant] Starting local 127.0.0.1 companion server on %URL% ...
if exist ".venv\Scripts\python.exe" (
    start "HUNGER Local API" /min ".venv\Scripts\python.exe" local_api.py --port %PORT%
) else (
    start "HUNGER Local API" /min python local_api.py --port %PORT%
)

timeout /t 1 /nobreak >nul

rem Prefer borderless Edge/Chrome --app mode for clean dual-monitor companion look.
if exist "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" (
    start "" "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" --app=%URL%
) else if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" (
    start "" "%ProgramFiles%\Google\Chrome\Application\chrome.exe" --app=%URL%
) else (
    start "" "%URL%"
)
endlocal
