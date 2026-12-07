@echo off
rem Stop Basalt server + its engine
taskkill /IM basalt.exe /F >nul 2>nul
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*serve.server*' -and $_.Name -match '^python' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }" >nul 2>nul
