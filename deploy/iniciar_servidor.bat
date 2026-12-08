@echo off
title CMDS Backup Manager - Servidor Central
cd /d "%~dp0\.."
if not exist ".venv\Scripts\uvicorn.exe" (
    echo [ERROR] Primero ejecute deploy\instalar_servidor_win2016.ps1 como Administrador.
    pause
    exit /b 1
)
echo Iniciando CMDS Backup Manager en puerto 8443...
".venv\Scripts\uvicorn.exe" server.main:app --host 0.0.0.0 --port 8443 --timeout-keep-alive 60
pause
