@echo off
setlocal
rem Strata Control panel: always-on model switcher at http://127.0.0.1:8099/
rem It does NOT start a model (no RAM used) - pick one on the page when needed.
set "PY=C:\Users\bodwo\AppData\Local\Strata\terminal\current\python\pythonw.exe"
set "SRV=G:\qwen\panel\server.py"

powershell -NoProfile -Command "try{Invoke-WebRequest 'http://127.0.0.1:8099/api/ping' -UseBasicParsing -TimeoutSec 5 ^| Out-Null}catch{exit 1}" >nul 2>nul
if errorlevel 1 start "" /b "%PY%" "%SRV%"
timeout /t 1 >nul
start "" "http://127.0.0.1:8099/"
endlocal
