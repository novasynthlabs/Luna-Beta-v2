@echo off
title Luna Setup
cd /d "%~dp0"

where python >nul 2>&1
if errorlevel 1 (
    echo Python not found. Install Python and check "Add to PATH".
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" python -m venv .venv

".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt

echo.
echo Done.
echo Official avatar: static\models\Luna.vrm  (locked default)
echo Then run START_LUNA.bat
pause
