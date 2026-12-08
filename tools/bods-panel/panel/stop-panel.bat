@echo off
setlocal
rem Stop the Strata Control helper (models are stopped separately, on the page)
if exist "G:\qwen\panel\helper.pid" (
  set /p PID=<"G:\qwen\panel\helper.pid"
  taskkill /PID %PID% /F >nul 2>nul
  del "G:\qwen\panel\helper.pid" >nul 2>nul
)
powershell -NoProfile -Command "Get-Process pythonw -ErrorAction SilentlyContinue | Stop-Process -Force" >nul 2>nul
endlocal
