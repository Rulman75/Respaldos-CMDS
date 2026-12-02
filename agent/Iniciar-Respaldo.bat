@echo off
title CMDS Backup - Agente Portatil Casa Central
color 1F
echo ============================================================
echo   CMDS - AGENTE PORTATIL DE RESPALDO (CASA CENTRAL)
echo   Compatible con Sophos Intercept X (Solo Lectura / HTTPS)
echo ============================================================
echo.
echo Iniciando agente... (Para imagen completa ejecute como Administrador)
echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0CMDS-Agente.ps1"
echo.
pause
