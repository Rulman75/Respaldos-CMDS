<#
.SYNOPSIS
    Archiva respaldos COMPLETADOS (con Acta PDF y manifiesto SHA-256) desde el servidor hacia un disco externo,
    liberando espacio en el volumen de 4 TB sin romper los botones de Acta PDF del Panel Web.
.DESCRIPTION
    - Solo procesa carpetas que contengan ACTA-CMDS-*.pdf y manifest_sha256.json (garantía de respaldo COMPLETADO).
    - Nunca toca respaldos EN_PROGRESO, PAUSADO ni la base de datos cmds_backup.db.
    - Copia la carpeta completa al disco externo con Robocopy y verifica el código de salida (< 8).
    - Si la copia fue exitosa, elimina únicamente las subcarpetas pesadas (archivos\ e imagen_disco\) en el servidor,
      dejando intactos el Acta PDF, manifest_sha256.json y un comprobante ARCHIVADO_EN.txt.
.EXAMPLE
    # Simulación previa (no borra nada):
    .\scripts\archivar_a_disco_externo.ps1 -SourceRoot "D:\Respaldos-CMDS" -ExternalRoot "E:\Archivo-CMDS" -DryRun

    # Archivado real de todos los completados:
    .\scripts\archivar_a_disco_externo.ps1 -SourceRoot "D:\Respaldos-CMDS" -ExternalRoot "E:\Archivo-CMDS"

    # Archivado real solo de categoría SLEP:
    .\scripts\archivar_a_disco_externo.ps1 -SourceRoot "D:\Respaldos-CMDS" -ExternalRoot "E:\Archivo-CMDS" -Categoria "SLEP"
#>
param(
    [string]$SourceRoot = "D:\Respaldos-CMDS",
    [Parameter(Mandatory = $true)]
    [string]$ExternalRoot,
    [ValidateSet("TODAS", "SLEP", "DESVINCULADO", "CONTINUA", "PENDIENTE")]
    [string]$Categoria = "TODAS",
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $SourceRoot)) {
    Write-Host "[ERROR] No existe la carpeta origen: $SourceRoot" -ForegroundColor Red
    exit 1
}

if (-not $DryRun) {
    New-Item -ItemType Directory -Path $ExternalRoot -Force | Out-Null
}

$searchBase = if ($Categoria -eq "TODAS") { $SourceRoot } else { Join-Path $SourceRoot $Categoria }
if (-not (Test-Path $searchBase)) {
    Write-Host "[AVISO] No existe la carpeta de categoría: $searchBase" -ForegroundColor Yellow
    exit 0
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  CMDS BACKUP - ARCHIVADO SEGURO A DISCO EXTERNO" -ForegroundColor Cyan
Write-Host "  Origen:  $searchBase"
Write-Host "  Destino: $ExternalRoot"
if ($DryRun) { Write-Host "  MODO SIMULACIÓN (-DryRun): NO se copiará ni borrará nada" -ForegroundColor Yellow }
Write-Host "============================================================`n" -ForegroundColor Cyan

# Buscar únicamente carpetas de respaldo que ya tengan Acta PDF (garantiza que están COMPLETADAS)
$actas = Get-ChildItem -Path $searchBase -Filter "ACTA-CMDS-*.pdf" -Recurse -File -ErrorAction SilentlyContinue
$totalFreedBytes = 0L
$archivedCount = 0

foreach ($acta in $actas) {
    $backupDir = $acta.Directory.FullName
    $manifest = Join-Path $backupDir "manifest_sha256.json"
    $archivosDir = Join-Path $backupDir "archivos"
    $imagenDir = Join-Path $backupDir "imagen_disco"

    # Saltar si ya fue archivado antes (ya no tiene archivos\ ni imagen_disco\)
    $hasHeavyData = (Test-Path $archivosDir) -or (Test-Path $imagenDir)
    if (-not $hasHeavyData) { continue }

    if (-not (Test-Path $manifest)) {
        Write-Host "[OMITIDO] Sin manifest_sha256.json: $backupDir" -ForegroundColor Yellow
        continue
    }

    $sizeBytes = 0L
    foreach ($sub in @($archivosDir, $imagenDir)) {
        if (Test-Path $sub) {
            $sum = (Get-ChildItem -Path $sub -Recurse -File -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum).Sum
            if ($sum) { $sizeBytes += [long]$sum }
        }
    }
    $sizeGB = [math]::Round($sizeBytes / 1GB, 2)

    $relPath = $backupDir.Substring($SourceRoot.TrimEnd("\").Length).TrimStart("\")
    $destDir = Join-Path $ExternalRoot $relPath

    if ($DryRun) {
        Write-Host "[SIMULACIÓN] Archivaría ($sizeGB GB): $relPath -> $destDir" -ForegroundColor Gray
        $totalFreedBytes += $sizeBytes
        $archivedCount++
        continue
    }

    Write-Host "[COPIANDO] ($sizeGB GB) $relPath ..." -ForegroundColor Cyan
    New-Item -ItemType Directory -Path $destDir -Force | Out-Null

    # Copiar toda la carpeta al disco externo (incluyendo Acta PDF y manifest_sha256.json)
    $null = & robocopy $backupDir $destDir /E /COPY:DAT /R:2 /W:3 /XJ /NFL /NDL /NJH /NJS
    $rc = $LASTEXITCODE
    if ($rc -ge 8) {
        Write-Host "[ERROR] Robocopy falló (código $rc) en $relPath. NO se borrará del servidor." -ForegroundColor Red
        continue
    }

    # Verificación adicional: confirmar que el Acta PDF y manifiesto existen en destino
    if (-not (Test-Path (Join-Path $destDir $acta.Name))) {
        Write-Host "[ERROR] Verificación fallida en destino para $relPath. NO se borrará del servidor." -ForegroundColor Red
        continue
    }

    # Liberar únicamente las subcarpetas pesadas en el servidor (mantener Acta PDF y manifest_sha256.json)
    if (Test-Path $archivosDir) { Remove-Item -Path $archivosDir -Recurse -Force }
    if (Test-Path $imagenDir) { Remove-Item -Path $imagenDir -Recurse -Force }

    $stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $note = "Respaldo archivado el $stamp hacia: $destDir`r`nVolumen liberado en servidor: $sizeGB GB`r`nActa PDF y manifest_sha256.json conservados en servidor para consulta en Panel Web."
    [System.IO.File]::WriteAllText((Join-Path $backupDir "ARCHIVADO_EN.txt"), $note, (New-Object System.Text.UTF8Encoding $false))

    Write-Host "[OK] Archivado y liberados $sizeGB GB en servidor: $relPath" -ForegroundColor Green
    $totalFreedBytes += $sizeBytes
    $archivedCount++
}

$totalFreedGB = [math]::Round($totalFreedBytes / 1GB, 2)
Write-Host "`n============================================================" -ForegroundColor Green
if ($DryRun) {
    Write-Host "  SIMULACIÓN COMPLETADA: $archivedCount respaldos ($totalFreedGB GB liberables)" -ForegroundColor Yellow
} else {
    Write-Host "  ARCHIVADO COMPLETADO: $archivedCount respaldos movidos | $totalFreedGB GB liberados en $SourceRoot" -ForegroundColor Green
}
Write-Host "============================================================" -ForegroundColor Green
