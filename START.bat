@echo off
cd /d "%~dp0"
if exist "%~dp0.venv\Scripts\pythonw.exe" (
    if exist "%~dp0launcher.py" (
        start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0launcher.py" %*
        exit /b 0
    )
)
if exist "dist\PlayAssistant\PlayAssistant.exe" (
    set "_PA_READY=0"
    if exist "dist\PlayAssistant\_internal\games\hunger\game_spec.json" set "_PA_READY=1"
    if exist "dist\PlayAssistant\_internal\assets.vault" set "_PA_READY=1"
    if "%_PA_READY%"=="1" (
        if exist "VERSION" (
            if exist "dist\PlayAssistant\VERSION.txt" (
                fc /b "VERSION" "dist\PlayAssistant\VERSION.txt" >nul 2>nul
                if not errorlevel 1 (
                    start "" "dist\PlayAssistant\PlayAssistant.exe" %*
                    exit /b 0
                )
            )
        ) else (
            start "" "dist\PlayAssistant\PlayAssistant.exe" %*
            exit /b 0
        )
    )
)
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" launcher.py %*
    exit /b 0
)
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" launcher.py %*
    exit /b 0
)
if exist "%LOCALAPPDATA%\Programs\Python\Python313\pythonw.exe" (
    start "" "%LOCALAPPDATA%\Programs\Python\Python313\pythonw.exe" launcher.py %*
    exit /b 0
)
if exist "%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe" (
    start "" "%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe" launcher.py %*
    exit /b 0
)
if exist "%LOCALAPPDATA%\Programs\DevTools\Python312\pythonw.exe" (
    start "" "%LOCALAPPDATA%\Programs\DevTools\Python312\pythonw.exe" launcher.py %*
    exit /b 0
)
if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" (
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" launcher.py %*
) else if exist "%LOCALAPPDATA%\Programs\DevTools\Python312\python.exe" (
    "%LOCALAPPDATA%\Programs\DevTools\Python312\python.exe" launcher.py %*
) else (
    where py >nul 2>nul
    if not errorlevel 1 (
        py -3 launcher.py %*
    ) else (
        python launcher.py %*
    )
)
if errorlevel 1 pause
