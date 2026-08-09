@echo off
title Luna Memory (LanceDB)
cd /d "%~dp0"

echo.
echo  ============================================
echo   LUNA VECTOR MEMORY — start (LanceDB)
echo  ============================================
echo.
echo  Local on-disk store — no Docker / Postgres.
echo.

if not exist ".venv\Scripts\python.exe" (
    call setup_memory.bat
    if errorlevel 1 (
        pause
        exit /b 1
    )
)

REM Ensure deps present (quiet if already installed)
".venv\Scripts\python.exe" -c "import lancedb, pyarrow" 2>nul
if errorlevel 1 (
    echo Installing lancedb + pyarrow...
    ".venv\Scripts\python.exe" -m pip install "lancedb>=0.17.0" "pyarrow>=15.0.0"
    if errorlevel 1 (
        echo pip install failed.
        pause
        exit /b 1
    )
)

where ollama >nul 2>&1
if not errorlevel 1 (
    ollama list 2>nul | findstr /I "nomic-embed-text" >nul
    if errorlevel 1 (
        echo Pulling nomic-embed-text...
        ollama pull nomic-embed-text
    )
)

echo Ensuring LanceDB schema + status...
set LUNA_VECTOR_MEMORY=1
".venv\Scripts\python.exe" -c "from memory.db import ensure_schema, is_reachable, store_path; from memory.orchestrate import status_dict; ensure_schema(); print('path=', store_path()); print('schema OK, reachable=', is_reachable()); print(status_dict())"
if errorlevel 1 (
    echo Memory bootstrap failed.
    pause
    exit /b 1
)

echo.
echo  Memory store ready (LanceDB under data\lancedb by default).
echo  START_LUNA.bat already defaults LUNA_VECTOR_MEMORY=1
echo.
echo  Optional check:  .venv\Scripts\python.exe -m memory.smoke_test
echo.
echo  Full wipe from app: "Wipe all memory" button
echo  Or Python: from memory import wipe_messages; wipe_messages(None)
echo.
exit /b 0
