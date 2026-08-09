@echo off
title Luna Server — DO NOT CLOSE
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo First run — installing...
    call setup.bat
    if errorlevel 1 (
        echo Setup failed.
        pause
        exit /b 1
    )
)

echo.
echo  ============================================
echo   LUNA SERVER
echo   Browser:  http://127.0.0.1:7860
echo.
echo   KEEP THIS WINDOW OPEN
echo   Closing it stops Luna = connection error
echo  ============================================
echo.

REM Vector memory ON by default (local LanceDB; soft-fails if store/embed down).
REM Override: set LUNA_VECTOR_MEMORY=0 before launching.
if not defined LUNA_VECTOR_MEMORY set LUNA_VECTOR_MEMORY=1
if not defined LUNA_MEMORY_ALWAYS_RETRIEVE set LUNA_MEMORY_ALWAYS_RETRIEVE=1
echo   Vector memory: LUNA_VECTOR_MEMORY=%LUNA_VECTOR_MEMORY%

REM --- Ollama KV cache (VRAM) ---
REM q8_0 ≈ half the KV-cache memory of f16 with negligible quality loss.
REM These must be visible to the Ollama *server* (Windows: user env + restart).
REM Override before launch, e.g. set OLLAMA_KV_CACHE_TYPE=f16
REM Optional: put OLLAMA_KV_CACHE_TYPE / OLLAMA_FLASH_ATTENTION in a .env file
REM and load them into this session first (see .env.example).
if exist ".env" call :load_dotenv
if not defined OLLAMA_KV_CACHE_TYPE set "OLLAMA_KV_CACHE_TYPE=q8_0"
if not defined OLLAMA_FLASH_ATTENTION set "OLLAMA_FLASH_ATTENTION=1"
echo   Ollama KV cache: OLLAMA_KV_CACHE_TYPE=%OLLAMA_KV_CACHE_TYPE%
echo   Flash Attention: OLLAMA_FLASH_ATTENTION=%OLLAMA_FLASH_ATTENTION%
call :ensure_ollama_kv_env
echo.

:loop
".venv\Scripts\python.exe" -u app.py
set ERR=%ERRORLEVEL%
echo.
if "%ERR%"=="1" (
    echo  Port busy or startup failed. Waiting 5s...
    timeout /t 5 /nobreak >nul
) else (
    echo  Server stopped (code %ERR%). Restarting in 2s...
    timeout /t 2 /nobreak >nul
)
goto loop

REM ---------------------------------------------------------------------------
REM Load simple KEY=VALUE lines from .env into this session (no quotes required).
REM Lines starting with # are ignored. Does not override already-set variables.
REM ---------------------------------------------------------------------------
:load_dotenv
if not exist ".env" goto :eof
for /f "usebackq eol=# tokens=1,* delims==" %%A in (".env") do (
    if not "%%A"=="" if not "%%B"=="" if not defined %%A set "%%A=%%B"
)
goto :eof

REM ---------------------------------------------------------------------------
REM Persist OLLAMA_KV_CACHE_TYPE / OLLAMA_FLASH_ATTENTION to the Windows user
REM environment so the Ollama desktop app inherits them. If values change,
REM restart Ollama once so the server picks them up immediately.
REM ---------------------------------------------------------------------------
:ensure_ollama_kv_env
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference = 'Stop';" ^
  "$kv = $env:OLLAMA_KV_CACHE_TYPE;" ^
  "$fa = $env:OLLAMA_FLASH_ATTENTION;" ^
  "if ([string]::IsNullOrWhiteSpace($kv)) { $kv = 'q8_0' };" ^
  "if ([string]::IsNullOrWhiteSpace($fa)) { $fa = '1' };" ^
  "$ukv = [Environment]::GetEnvironmentVariable('OLLAMA_KV_CACHE_TYPE', 'User');" ^
  "$ufa = [Environment]::GetEnvironmentVariable('OLLAMA_FLASH_ATTENTION', 'User');" ^
  "$changed = $false;" ^
  "if ($ukv -ne $kv) { [Environment]::SetEnvironmentVariable('OLLAMA_KV_CACHE_TYPE', $kv, 'User'); $changed = $true };" ^
  "if ($ufa -ne $fa) { [Environment]::SetEnvironmentVariable('OLLAMA_FLASH_ATTENTION', $fa, 'User'); $changed = $true };" ^
  "if ($changed) { Write-Host '  Applied user env for Ollama (KV cache + Flash Attention).'; exit 2 };" ^
  "Write-Host '  User env already has Ollama KV / Flash Attention settings.'; exit 0"
if errorlevel 2 goto restart_ollama
goto :eof

:restart_ollama
echo   Restarting Ollama so KV settings take effect...
taskkill /F /IM "ollama app.exe" >nul 2>&1
taskkill /F /IM ollama.exe >nul 2>&1
timeout /t 2 /nobreak >nul
if exist "%LOCALAPPDATA%\Programs\Ollama\ollama app.exe" (
    start "" "%LOCALAPPDATA%\Programs\Ollama\ollama app.exe"
) else if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" (
    start "" "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" serve
) else (
    where ollama >nul 2>&1
    if not errorlevel 1 (
        start "" cmd /c "ollama serve"
    ) else (
        echo   [!] Could not find Ollama. Start it from the Start menu, then retry.
        goto :eof
    )
)
set /a _ollama_wait=0
:wait_ollama
set /a _ollama_wait+=1
powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:11434/' -TimeoutSec 2; exit 0 } catch { exit 1 }" >nul 2>&1
if not errorlevel 1 (
    echo   Ollama is ready with KV cache settings.
    goto :eof
)
if %_ollama_wait% GEQ 20 (
    echo   [!] Ollama not responding yet — open it from the tray/Start menu if needed.
    goto :eof
)
timeout /t 1 /nobreak >nul
goto wait_ollama