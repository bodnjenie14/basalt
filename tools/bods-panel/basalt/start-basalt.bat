@echo off
rem Start Basalt with the Qwen3.8-Flash-Next NVFP4 pack on 127.0.0.1:8080
cd /d "G:\qwen\basalt\app\basalt-v0.7.1-windows-x64"
bin\basalt.exe serve --config "G:\qwen\basalt\basalt_config.json"
