@echo off
setlocal
rem Strata Control helper autostart.
rem Starts the hidden Python helper only if the API is not already answering.
rem Never opens a browser. Safe to run repeatedly.
set "PY=C:\Users\bodwo\AppData\Local\Strata\terminal\current\python\pythonw.exe"
set "SRV=G:\qwen\panel\server.py"

powershell -NoProfile -ExecutionPolicy Bypass -Command "try{$r=Invoke-WebRequest -Uri 'http://127.0.0.1:8099/api/ping' -UseBasicParsing -TimeoutSec 5; if($r.StatusCode -eq 200){exit 0}else{exit 1}}catch{exit 1}" >nul 2>nul
if errorlevel 1 start "" /b "%PY%" "%SRV%"
rem The MCP daemon is part of the always-on stack. mcpctl.py boots it quietly
rem and writes G:\qwen\logs\mcp-boot.log; fall back to the batch if absent.
if exist "G:\qwen\mcp\mcpctl.py" (
  "%PY%" "G:\qwen\mcp\mcpctl.py" boot >nul 2>nul
) else (
  call "G:\qwen\mcp\start-agentd.bat" >nul 2>nul
)
endlocal
