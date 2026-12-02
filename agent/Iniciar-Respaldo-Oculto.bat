@echo off
title CMDS Backup - Lanzador en Segundo Plano
set "LOCAL_DIR=C:\CMDS-Backup-Temp\agent"
if not exist "%LOCAL_DIR%" mkdir "%LOCAL_DIR%"
copy /Y "%~dp0CMDS-Agente.ps1" "%LOCAL_DIR%\" >nul
copy /Y "%~dp0agent_config.json" "%LOCAL_DIR%\" >nul

powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Start-Process powershell.exe -ArgumentList '-NoProfile -ExecutionPolicy Bypass -File \"%LOCAL_DIR%\CMDS-Agente.ps1\" -ConfigPath \"%LOCAL_DIR%\agent_config.json\"' -WindowStyle Hidden"

echo ============================================================
echo   CMDS BACKUP - AGENTE INICIADO EN SEGUNDO PLANO (OCULTO)
echo ============================================================
echo.
echo   Ya puede retirar el pendrive y cerrar esta ventana.
echo   El respaldo se controla desde el Panel Web de TI.
echo.
timeout /t 4 >nul
