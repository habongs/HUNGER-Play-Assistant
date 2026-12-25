@echo off
cd /d "%~dp0"
if exist "%~dp0dist\PlayAssistant.exe" (
    start "" "%~dp0dist\PlayAssistant.exe" %*
    exit /b 0
)
if exist "%~dp0build\bin\PlayAssistant.exe" (
    start "" "%~dp0build\bin\PlayAssistant.exe" %*
    exit /b 0
)
echo [BUILD] dist\PlayAssistant.exe not found yet. Building standalone native EXE...
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" "%~dp0build_tools\build_native_exe.py"
) else (
    py -3 "%~dp0build_tools\build_native_exe.py"
)
if exist "%~dp0dist\PlayAssistant.exe" (
    start "" "%~dp0dist\PlayAssistant.exe" %*
    exit /b 0
)
pause
