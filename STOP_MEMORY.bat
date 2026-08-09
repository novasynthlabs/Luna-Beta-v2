@echo off
title Luna Memory — stop
cd /d "%~dp0"

echo.
echo  LanceDB is an on-disk store (data\lancedb) — there is no container to stop.
echo  Luna reads/writes it while the app is running.
echo.
echo  To wipe vector memory completely:
echo    .venv\Scripts\python.exe -c "from memory import wipe_messages; print(wipe_messages(None))"
echo  Or use the "Wipe all memory" button in the UI.
echo.
echo  Optional legacy cleanup (old Postgres era only):
where docker >nul 2>&1
if not errorlevel 1 (
    docker ps -a --filter "name=luna-memory-db" --format "{{.Names}}" 2>nul | findstr /I "luna-memory-db" >nul
    if not errorlevel 1 (
        echo  Found leftover container luna-memory-db — stopping/removing...
        docker rm -f luna-memory-db >nul 2>&1
        echo  Removed luna-memory-db container.
    )
    docker volume ls -q 2>nul | findstr /I "pgvector" >nul
    if not errorlevel 1 (
        echo  Tip: remove old volumes with: docker volume ls
        echo        then: docker volume rm ^<name^>
    )
) else (
    echo  (Docker not installed — nothing else to clean.)
)
echo.
exit /b 0
