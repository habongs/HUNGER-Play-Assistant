@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" app.py
) else if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" (
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" app.py
) else (
    where py >nul 2>nul
    if not errorlevel 1 (
    py -3 app.py
    ) else (
        python app.py
    )
)
if errorlevel 1 pause
