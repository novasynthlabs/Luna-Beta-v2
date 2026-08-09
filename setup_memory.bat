@echo off
title Luna Memory Setup
cd /d "%~dp0"

echo.
echo  ============================================
echo   LUNA VECTOR MEMORY — setup (LanceDB)
echo  ============================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo Creating venv + base deps...
    call setup.bat
    if errorlevel 1 (
        echo Base setup failed.
        exit /b 1
    )
)

echo Installing memory Python deps (lancedb + pyarrow)...
".venv\Scripts\python.exe" -m pip install "lancedb>=0.17.0" "pyarrow>=15.0.0"
if errorlevel 1 (
    echo pip install failed.
    exit /b 1
)

where ollama >nul 2>&1
if not errorlevel 1 (
    echo Pulling embedding model nomic-embed-text...
    ollama pull nomic-embed-text
) else (
    echo [!] ollama not on PATH — pull nomic-embed-text manually after installing Ollama.
)

echo Ensuring LanceDB table exists...
set LUNA_VECTOR_MEMORY=1
".venv\Scripts\python.exe" -c "from memory.db import ensure_schema, is_reachable, store_path; from memory.orchestrate import status_dict; ensure_schema(); print('path=', store_path()); print('reachable=', is_reachable()); print(status_dict())"
if errorlevel 1 (
    echo LanceDB bootstrap failed.
    exit /b 1
)

echo.
echo  Setup complete. Next: START_MEMORY.bat  (optional check) then START_LUNA.bat
echo  No Docker required.
echo.
exit /b 0
