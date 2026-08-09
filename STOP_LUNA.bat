@echo off
title Stop Luna
echo Stopping Luna on port 7860...
for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":7860" ^| findstr "LISTENING"') do (
  echo Killing PID %%P
  taskkill /F /PID %%P >nul 2>&1
)
echo Done. You can close this window.
timeout /t 2 >nul
