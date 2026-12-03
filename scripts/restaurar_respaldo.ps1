<#
.SYNOPSIS
    Reconstruye el árbol de carpetas original de un respaldo CMDS (uniendo automáticamente todos los *_part001.zip, *_part002.zip, etc.)
    sin dejar carpetas separadas por parte.
.EXAMPLE
    .\scripts\restaurar_respaldo.ps1 -BackupDir "D:\Respaldos-CMDS\SLEP\Educacion\CMDS281_..." -OutputDir "E:\Restaurado\CMDS281"
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$BackupDir,
    [Parameter(Mandatory = $true)]
    [string]$OutputDir
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.IO.Compression.FileSystem

$archivosDir = Join-Path $BackupDir "archivos"
if (-not (Test-Path $archivosDir)) {
    if (Test-Path $BackupDir) {
        $archivosDir = $BackupDir
    } else {
        Write-Host "[ERROR] No se encontró la carpeta de respaldo: $BackupDir" -ForegroundColor Red
        exit 1
    }
}

New-Item -ItemType Directory -Path $OutputDir -Force | Out-Null
$zips = Get-ChildItem -Path $archivosDir -Filter "*.zip" | Sort-Object Name

if ($zips.Count -eq 0) {
    Write-Host "[AVISO] No se encontraron archivos .zip en $archivosDir" -ForegroundColor Yellow
    exit 0
}

Write-Host "Reconstruyendo $($zips.Count) paquetes en: $OutputDir" -ForegroundColor Cyan

foreach ($z in $zips) {
    # Quitar sufijo _part001 / _part002 para obtener el nombre original de la carpeta (ej. Desktop, Documents)
    $folderName = $z.BaseName -replace "_part\d+$", ""
    $targetFolder = Join-Path $OutputDir $folderName
    New-Item -ItemType Directory -Path $targetFolder -Force | Out-Null

    Write-Host "  -> Extrayendo $($z.Name) en \$folderName ..."
    $archive = [System.IO.Compression.ZipFile]::OpenRead($z.FullName)
    try {
        foreach ($entry in $archive.Entries) {
            if ([string]::IsNullOrEmpty($entry.Name)) { continue }
            $destPath = Join-Path $targetFolder ($entry.FullName -replace "/", "\")
            $destDir = Split-Path $destPath -Parent
            if (-not (Test-Path $destDir)) {
                New-Item -ItemType Directory -Path $destDir -Force | Out-Null
            }
            [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $destPath, $true)
        }
    } finally {
        $archive.Dispose()
    }
}

Write-Host "`n[OK] Carpeta reconstruida completamente y limpia en: $OutputDir" -ForegroundColor Green
