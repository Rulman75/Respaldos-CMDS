<#
.SYNOPSIS
    Instalador para Windows Server 2016 Standard - CMDS Backup Manager (Casa Central)
.DESCRIPTION
    1. Crea el entorno virtual Python e instala dependencias.
    2. Configura la ruta de almacenamiento (ej. D:\Respaldos-CMDS en el disco de 5 TB).
    3. Abre el puerto TCP 8443 en el Firewall local de Windows Server.
    4. Registra una Tarea Programada para arrancar el servidor automáticamente al iniciar Windows.
#>
param(
    [string]$StorageRoot = "D:\Respaldos-CMDS",
    [int]$Port = 8443,
    [string]$ServerIP = "",
    [double]$MinFreeDiskGB = 200
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

Write-Host "=== Instalando CMDS Backup Manager en Windows Server 2016 ===" -ForegroundColor Cyan
Write-Host "Directorio del aplicativo: $RepoRoot"
Write-Host "Repositorio de respaldos:  $StorageRoot"

if (-not $ServerIP) {
    $ipObj = Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.InterfaceAlias -notlike "*Loopback*" -and $_.IPAddress -notlike "169.254.*" } | Select-Object -First 1
    $ServerIP = if ($ipObj) { $ipObj.IPAddress } else { "localhost" }
}

New-Item -ItemType Directory -Path $StorageRoot -Force | Out-Null

# 1. Crear virtualenv e instalar dependencias
$venvPath = Join-Path $RepoRoot ".venv"
if (-not (Test-Path $venvPath)) {
    python -m venv $venvPath
}
& (Join-Path $venvPath "Scripts\pip.exe") install -r (Join-Path $RepoRoot "server\requirements.txt")

# 2. Escribir server_config.json si no existe
$cfgPath = Join-Path $RepoRoot "server_config.json"
if (-not (Test-Path $cfgPath)) {
    $cfgObj = @{
        host                   = "0.0.0.0"
        port                   = $Port
        public_url             = "http://${ServerIP}:${Port}"
        storage_root           = $StorageRoot
        db_path                = (Join-Path $StorageRoot "cmds_backup.db")
        min_free_disk_gb       = $MinFreeDiskGB
        max_concurrent_jobs    = 6
        default_bandwidth_mbps = 10
        chunk_size_mb          = 8
    }
    $jsonText = $cfgObj | ConvertTo-Json -Depth 4
    [System.IO.File]::WriteAllText($cfgPath, $jsonText, (New-Object System.Text.UTF8Encoding $false))
    Write-Host "[OK] Archivo server_config.json creado (UTF-8 sin BOM)." -ForegroundColor Green
}

# 3. Regla de Firewall local de Windows Server
$ruleName = "CMDS-Backup-Manager-TCP-$Port"
if (-not (Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow | Out-Null
    Write-Host "[OK] Regla de firewall local creada para puerto TCP $Port." -ForegroundColor Green
}

# 4. Registrar servicio automático vía Tarea Programada (SYSTEM)
$taskName = "CMDS-Backup-Manager-Server"
$uvicornExe = Join-Path $venvPath "Scripts\uvicorn.exe"
$action = New-ScheduledTaskAction -Execute $uvicornExe -Argument "server.main:app --host 0.0.0.0 --port $Port --timeout-keep-alive 60" -WorkingDirectory $RepoRoot
$trigger = New-ScheduledTaskTrigger -AtStartup
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName $taskName

Start-Sleep -Seconds 3
$listening = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($listening) {
    Write-Host "`n[LISTO] Servidor escuchando en: http://${ServerIP}:${Port}" -ForegroundColor Green
    Write-Host "Usuario inicial: admin | Contraseña inicial: CMDS2026! (cámbiela o cree usuarios en Configuración)" -ForegroundColor Yellow
} else {
    Write-Host "`n[AVISO] La tarea se registró pero el puerto $Port aún no responde." -ForegroundColor Red
    Write-Host "Ejecute deploy\iniciar_servidor.bat manualmente para ver el detalle del error." -ForegroundColor Yellow
}
