<#
.SYNOPSIS
    CMDS Backup Manager - Agente Portátil Nativo Windows (Casa Central)
    Diseñado para operar entre múltiples VLANs por HTTPS y minimizar falsos positivos en Sophos Intercept X.
.DESCRIPTION
    - Usa únicamente librerías nativas firmadas de Windows (.NET / PowerShell / wbadmin).
    - Estrictamente de solo lectura sobre los archivos del usuario.
    - Subida resumible en bloques (chunks) con verificación SHA-256 y control de ancho de banda.
#>
param(
    [string]$ConfigPath = (Join-Path $PSScriptRoot "agent_config.json"),
    [switch]$Once,
    [string]$CustomSourceDir = ""
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.IO.Compression.FileSystem
Add-Type -AssemblyName System.Net.Http

# Evitar doble instancia simultánea del agente en el mismo equipo (previene choques en C:\CMDS-Backup-Temp)
$script:AgentMutexCreated = $false
$script:AgentMutex = New-Object System.Threading.Mutex($true, "Local\CMDS-Backup-Agent-SingleInstance", [ref]$script:AgentMutexCreated)
if (-not $script:AgentMutexCreated) {
    Write-Host "[INFO] Ya existe una instancia del agente CMDS ejecutándose en este equipo. Saliendo." -ForegroundColor Yellow
    exit 0
}

if (-not (Test-Path $ConfigPath)) {
    Write-Host "[ERROR] No se encontró el archivo de configuración: $ConfigPath" -ForegroundColor Red
    exit 1
}

$Config = Get-Content -Path $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
$ServerUrl = $Config.server_url.TrimEnd("/")
$AgentToken = $Config.agent_token
$PollSeconds = if ($Config.poll_interval_seconds) { [int]$Config.poll_interval_seconds } else { 10 }
$WorkDir = "C:\CMDS-Backup-Temp"

# Configurar TLS 1.2+ (requerido en Windows 10 / Server 2016)
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 -bor [Net.SecurityProtocolType]::Tls13
if ($Config.verify_ssl -eq $false) {
    [Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
}

function Invoke-ApiJson {
    param(
        [string]$Method,
        [string]$Path,
        [object]$Body = $null
    )
    $headers = @{ "X-Agent-Token" = $AgentToken }
    $uri = "$ServerUrl$Path"
    if ($null -ne $Body) {
        $json = $Body | ConvertTo-Json -Depth 6 -Compress
        return Invoke-RestMethod -Uri $uri -Method $Method -Headers $headers -ContentType "application/json; charset=utf-8" -Body ([System.Text.Encoding]::UTF8.GetBytes($json))
    } else {
        return Invoke-RestMethod -Uri $uri -Method $Method -Headers $headers
    }
}

function Get-FileSha256 {
    param([string]$FilePath)
    return (Get-FileHash -Path $FilePath -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Get-BytesSha256 {
    param([byte[]]$Bytes)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $hashBytes = $sha.ComputeHash($Bytes)
        return ([System.BitConverter]::ToString($hashBytes) -replace "-", "").ToLowerInvariant()
    } finally {
        $sha.Dispose()
    }
}

function Get-NetworkInfo {
    $ip = "127.0.0.1"
    $subnet = "Desconocida"
    try {
        $cfg = Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -ne $null -and $_.NetAdapter.Status -eq "Up" } | Select-Object -First 1
        if ($cfg -and $cfg.IPv4Address) {
            $ip = $cfg.IPv4Address.IPAddress
            $octets = $ip.Split(".")
            if ($octets.Length -eq 4) {
                $subnet = "$($octets[0]).$($octets[1]).$($octets[2]).0/$($cfg.IPv4Address.PrefixLength)"
            }
        }
    } catch { }
    return @{ ip = $ip; subnet = $subnet }
}

function Get-UserTargetFolders {
    if ($CustomSourceDir -and (Test-Path $CustomSourceDir)) {
        return @(Get-Item $CustomSourceDir)
    }
    $folders = @()
    $profileRoot = $env:USERPROFILE

    # 1. Carpetas estándar del perfil local
    $candidates = @("Desktop", "Documents", "Downloads", "Pictures", "Favorites", "Contacts", "Links")
    foreach ($name in $candidates) {
        $p = Join-Path $profileRoot $name
        if (Test-Path $p) { $folders += (Get-Item $p) }
    }

    # 2. Carpetas conocidas resueltas por Windows (detecta redirección automática a OneDrive / red)
    foreach ($special in @("Desktop", "MyDocuments", "MyPictures", "Favorites")) {
        try {
            $sp = [Environment]::GetFolderPath($special)
            if ($sp -and (Test-Path $sp)) { $folders += (Get-Item $sp) }
        } catch { }
    }

    # 3. Carpetas OneDrive Corporativo y Personal (si existen)
    foreach ($odVar in @($env:OneDriveCommercial, $env:OneDrive)) {
        if ($odVar -and (Test-Path $odVar)) {
            $folders += (Get-Item $odVar)
        }
    }
    Get-ChildItem -Path $profileRoot -Directory -Filter "OneDrive*" -ErrorAction SilentlyContinue | ForEach-Object {
        $folders += $_
    }

    # 4. Outlook PST/OST y Firmas
    $outlookPst = Join-Path $profileRoot "Documents\Archivos de Outlook"
    if (Test-Path $outlookPst) { $folders += (Get-Item $outlookPst) }
    $sigs = Join-Path $env:APPDATA "Microsoft\Signatures"
    if (Test-Path $sigs) { $folders += (Get-Item $sigs) }

    # Evitar duplicados y subcarpetas ya contenidas dentro de una carpeta padre (ej. OneDrive\Documentos si ya está OneDrive)
    $unique = $folders | Sort-Object { $_.FullName.Length } | Select-Object -Unique
    $result = @()
    foreach ($f in $unique) {
        $isChild = $false
        foreach ($parent in $result) {
            if ($f.FullName.StartsWith($parent.FullName.TrimEnd("\") + "\", [System.StringComparison]::OrdinalIgnoreCase) -or
                $f.FullName.Equals($parent.FullName, [System.StringComparison]::OrdinalIgnoreCase)) {
                $isChild = $true
                break
            }
        }
        if (-not $isChild) { $result += $f }
    }
    return $result
}

function Get-EstimatedFilesGB {
    $totalBytes = 0L
    foreach ($f in (Get-UserTargetFolders)) {
        try {
            $sum = (Get-ChildItem -Path $f.FullName -Recurse -File -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum).Sum
            if ($sum) { $totalBytes += [long]$sum }
        } catch { }
    }
    return [math]::Round($totalBytes / 1GB, 2)
}

function Send-FileResumable {
    param(
        [int]$JobId,
        [string]$LocalPath,
        [string]$RelativePath,
        [string]$ArtifactType,
        [int]$ChunkSizeBytes,
        [int]$BandwidthMbps
    )
    $fileInfo = Get-Item $LocalPath
    $totalSize = [long]$fileInfo.Length
    $fileSha256 = Get-FileSha256 -FilePath $LocalPath

    $initResp = Invoke-ApiJson -Method "POST" -Path "/api/agent/uploads/init" -Body @{
        job_id          = $JobId
        relative_path   = $RelativePath
        artifact_type   = $ArtifactType
        total_size      = $totalSize
        chunk_size      = $ChunkSizeBytes
        expected_sha256 = $fileSha256
    }

    $uploadId = $initResp.upload_id
    $receivedSet = @{}
    foreach ($idx in $initResp.received_chunks) { $receivedSet[[int]$idx] = $true }
    $totalChunks = [int]$initResp.total_chunks

    $handler = New-Object System.Net.Http.HttpClientHandler
    if ($Config.verify_ssl -eq $false) {
        $handler.ServerCertificateCustomValidationCallback = [System.Net.Http.HttpClientHandler]::DangerousAcceptAnyServerCertificateValidator
    }
    $client = New-Object System.Net.Http.HttpClient($handler)
    $client.Timeout = [TimeSpan]::FromMinutes(10)
    $client.DefaultRequestHeaders.Add("X-Agent-Token", $AgentToken)

    # Abrir con FileShare.ReadWrite y reintentos breves por si Sophos Intercept X está escaneando el ZIP recién creado
    $stream = $null
    for ($openTry = 1; $openTry -le 5; $openTry++) {
        try {
            $stream = [System.IO.File]::Open($LocalPath, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)
            break
        } catch {
            if ($openTry -eq 5) { throw }
            Start-Sleep -Seconds 2
        }
    }
    try {
        $buffer = New-Object byte[] $ChunkSizeBytes
        for ($i = 0; $i -lt $totalChunks; $i++) {
            if ($receivedSet.ContainsKey($i)) {
                $null = $stream.Seek(([long]$i + 1) * $ChunkSizeBytes, [System.IO.SeekOrigin]::Begin)
                continue
            }
            $stream.Position = [long]$i * $ChunkSizeBytes
            $read = $stream.Read($buffer, 0, $ChunkSizeBytes)
            $chunkBytes = New-Object byte[] $read
            [Array]::Copy($buffer, 0, $chunkBytes, 0, $read)
            $chunkHash = Get-BytesSha256 -Bytes $chunkBytes

            $sw = [System.Diagnostics.Stopwatch]::StartNew()
            $maxRetries = 5
            $sent = $false
            $lastErr = ""
            for ($attempt = 1; $attempt -le $maxRetries; $attempt++) {
                $req = $null
                $resp = $null
                try {
                    $req = New-Object System.Net.Http.HttpRequestMessage([System.Net.Http.HttpMethod]::Put, "$ServerUrl/api/agent/uploads/$uploadId/chunk/$i")
                    $req.Headers.Add("X-Chunk-SHA256", $chunkHash)
                    $req.Content = New-Object System.Net.Http.ByteArrayContent(,$chunkBytes)
                    $resp = $client.SendAsync($req).GetAwaiter().GetResult()
                    if ($resp.IsSuccessStatusCode) {
                        $sent = $true
                        break
                    }
                    $statusCode = [int]$resp.StatusCode
                    $errBody = $resp.Content.ReadAsStringAsync().GetAwaiter().GetResult()
                    $lastErr = "HTTP $statusCode : $errBody"
                    # Si el trabajo fue pausado o cancelado (409) o freno de disco (507), no reintentar
                    if ($statusCode -in @(409, 507)) {
                        throw "Transferencia detenida ($statusCode): $errBody"
                    }
                } catch {
                    $lastErr = $_.Exception.Message
                    if ($lastErr -like "Transferencia detenida*") { throw }
                } finally {
                    if ($resp) { $resp.Dispose() }
                    if ($req) { $req.Dispose() }
                }
                if ($attempt -lt $maxRetries) {
                    Start-Sleep -Seconds (3 * $attempt)
                }
            }
            if (-not $sent) {
                throw "Error subiendo bloque $i tras $maxRetries intentos: $lastErr"
            }
            $sw.Stop()

            # Control de ancho de banda (throttling) para no saturar enlaces inter-VLAN
            if ($BandwidthMbps -gt 0 -and $read -gt 0) {
                $targetMs = ($read / ($BandwidthMbps * 1024.0 * 1024.0)) * 1000.0
                $sleepMs = [int]($targetMs - $sw.ElapsedMilliseconds)
                if ($sleepMs -gt 10) { Start-Sleep -Milliseconds $sleepMs }
            }
        }
    } finally {
        $stream.Dispose()
        $client.Dispose()
    }

    $null = Invoke-ApiJson -Method "POST" -Path "/api/agent/uploads/$uploadId/complete"
    return @{ path = $RelativePath; size = $totalSize; sha256 = $fileSha256 }
}

function Execute-BackupJob {
    param($Job)
    $jobId = [int]$Job.id
    $profile = $Job.profile
    $chunkBytes = [int]$Job.chunk_size_bytes
    $bw = [int]$Job.bandwidth_limit_mbps

    Write-Host "`n[TRABAJO #$jobId] Iniciando respaldo | Perfil: $profile | Límite: $bw MB/s" -ForegroundColor Cyan
    $jobWorkDir = Join-Path $WorkDir "job_$jobId"
    New-Item -ItemType Directory -Path $jobWorkDir -Force | Out-Null

    $manifestItems = @()
    $totalUploadedBytes = 0L

    try {
        # 1. Respaldo de archivos de usuario (comprimido por carpeta)
        if ($profile -in @("SOLO_ARCHIVOS", "HIBRIDO")) {
            $folders = Get-UserTargetFolders
            foreach ($folder in $folders) {
                $safeName = ($folder.Name -replace "[^A-Za-z0-9._-]", "_")
                $zipPath = Join-Path $jobWorkDir "$safeName.zip"
                if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
                Write-Host "  -> Empaquetando (solo lectura): $($folder.FullName)"
                try {
                    [System.IO.Compression.ZipFile]::CreateFromDirectory($folder.FullName, $zipPath, [System.IO.Compression.CompressionLevel]::Optimal, $false)
                } catch {
                    # Si algún archivo está bloqueado o hay junctions, limpiar el ZIP parcial, copiar los accesibles a staging y comprimir
                    if (Test-Path $zipPath) { Remove-Item $zipPath -Force -ErrorAction SilentlyContinue }
                    $stage = Join-Path $jobWorkDir "stage_$safeName"
                    if (Test-Path $stage) { Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue }
                    New-Item -ItemType Directory -Path $stage -Force | Out-Null
                    $null = & robocopy $folder.FullName $stage /E /R:1 /W:1 /XJ /XF "*.tmp" "~*" "desktop.ini" "thumbs.db" /NFL /NDL /NJH /NJS
                    if (Test-Path $zipPath) { Remove-Item $zipPath -Force -ErrorAction SilentlyContinue }
                    $hasFiles = (Get-ChildItem -Path $stage -Recurse -File -ErrorAction SilentlyContinue | Select-Object -First 1)
                    if ($hasFiles) {
                        [System.IO.Compression.ZipFile]::CreateFromDirectory($stage, $zipPath, [System.IO.Compression.CompressionLevel]::Optimal, $false)
                    }
                    Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
                }

                if ((Test-Path $zipPath) -and ((Get-Item $zipPath).Length -gt 0)) {
                    Write-Host "  -> Subiendo $safeName.zip con verificación SHA-256..."
                    $res = Send-FileResumable -JobId $jobId -LocalPath $zipPath -RelativePath "$safeName.zip" -ArtifactType "ARCHIVO" -ChunkSizeBytes $chunkBytes -BandwidthMbps $bw
                    $manifestItems += $res
                    $totalUploadedBytes += $res.size
                    Remove-Item $zipPath -Force -ErrorAction SilentlyContinue
                }
            }
        }

        # 2. Imagen Completa (requiere permisos de Administrador y utilidad nativa wbadmin de Windows)
        if ($profile -in @("IMAGEN_COMPLETA", "HIBRIDO")) {
            $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
            if (-not $isAdmin) {
                throw "El perfil $profile requiere ejecutar Iniciar-Respaldo.bat como Administrador."
            }
            $imgDir = Join-Path $jobWorkDir "wbadmin_img"
            New-Item -ItemType Directory -Path $imgDir -Force | Out-Null
            Write-Host "  -> Capturando imagen de sistema con wbadmin (Microsoft nativo)..." -ForegroundColor Yellow
            $wbProc = Start-Process -FilePath "wbadmin.exe" -ArgumentList "start backup -backupTarget:$imgDir -include:C: -allCritical -vssCopy -quiet" -Wait -PassThru -NoNewWindow
            if ($wbProc.ExitCode -ne 0) {
                throw "wbadmin finalizó con código $($wbProc.ExitCode). Verifique espacio local de staging o permisos."
            }
            $vhdxFiles = Get-ChildItem -Path $imgDir -Recurse -File
            foreach ($vf in $vhdxFiles) {
                $relImg = $vf.FullName.Substring($imgDir.Length).TrimStart("\").Replace("\", "/")
                Write-Host "  -> Subiendo artefacto de imagen: $relImg"
                $res = Send-FileResumable -JobId $jobId -LocalPath $vf.FullName -RelativePath $relImg -ArtifactType "IMAGEN" -ChunkSizeBytes $chunkBytes -BandwidthMbps $bw
                $manifestItems += $res
                $totalUploadedBytes += $res.size
            }
            Remove-Item $imgDir -Recurse -Force -ErrorAction SilentlyContinue
        }

        # 3. Generar y subir manifiesto SHA-256
        $manifestObj = @{
            job_id       = $jobId
            hostname     = $env:COMPUTERNAME
            ad_user      = "$env:USERDOMAIN\$env:USERNAME"
            profile      = $profile
            completed_at = (Get-Date).ToUniversalTime().ToString("o")
            items        = $manifestItems
        }
        $manifestPath = Join-Path $jobWorkDir "manifest_sha256.json"
        ($manifestObj | ConvertTo-Json -Depth 6) | Set-Content -Path $manifestPath -Encoding UTF8
        $manifestRes = Send-FileResumable -JobId $jobId -LocalPath $manifestPath -RelativePath "manifest_sha256.json" -ArtifactType "MANIFIESTO" -ChunkSizeBytes $chunkBytes -BandwidthMbps $bw

        # 4. Cerrar trabajo y generar Acta PDF en el servidor
        $completeResp = Invoke-ApiJson -Method "POST" -Path "/api/agent/jobs/$jobId/complete" -Body @{
            manifest_sha256 = $manifestRes.sha256
            files_count     = $manifestItems.Count
            total_bytes     = $totalUploadedBytes
        }
        Write-Host "[OK] Respaldo #$jobId completado! Acta generada: $($completeResp.acta_code)" -ForegroundColor Green
    } catch {
        $errMsg = $_.Exception.Message
        Write-Host "[ERROR] Fallo en respaldo #$jobId : $errMsg" -ForegroundColor Red
        try {
            $null = Invoke-ApiJson -Method "POST" -Path "/api/agent/jobs/$jobId/fail" -Body @{ error_message = $errMsg }
        } catch { }
    } finally {
        Remove-Item $jobWorkDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}

# --- Inicio Principal ---
Write-Host "[INFO] Conectando a servidor CMDS: $ServerUrl" -ForegroundColor Cyan
$net = Get-NetworkInfo
$disk = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='C:'"
$diskTotalGb = if ($disk) { [math]::Round($disk.Size / 1GB, 2) } else { 0 }
$diskUsedGb = if ($disk) { [math]::Round(($disk.Size - $disk.FreeSpace) / 1GB, 2) } else { 0 }
$osCaption = (Get-CimInstance Win32_OperatingSystem).Caption
$estFilesGb = Get-EstimatedFilesGB

$regResp = Invoke-ApiJson -Method "POST" -Path "/api/agent/register" -Body @{
    hostname           = $env:COMPUTERNAME
    ip_address         = $net.ip
    subnet_vlan        = $net.subnet
    ad_user            = "$env:USERDOMAIN\$env:USERNAME"
    os_version         = $osCaption
    disk_total_gb      = $diskTotalGb
    disk_used_gb       = $diskUsedGb
    estimated_files_gb = $estFilesGb
    agent_version      = "1.0.0-ps1"
}

Write-Host "[OK] Equipo registrado: $($regResp.hostname) (ID #$($regResp.device_id)) | Estimado archivos: $estFilesGb GB | VLAN: $($net.subnet)" -ForegroundColor Green
Write-Host "[INFO] Esperando orden desde el Panel Web de TI... (Ctrl+C para salir)" -ForegroundColor Gray

while ($true) {
    try {
        $hb = Invoke-ApiJson -Method "POST" -Path "/api/agent/heartbeat" -Body @{
            hostname           = $env:COMPUTERNAME
            ip_address         = $net.ip
            estimated_files_gb = $estFilesGb
        }
        if ($hb.safety_brake_active) {
            Write-Host "[AVISO] Freno de seguridad de disco activo en el servidor. Esperando..." -ForegroundColor Yellow
        } elseif ($null -ne $hb.job) {
            Execute-BackupJob -Job $hb.job
            if ($Once) { break }
        }
    } catch {
        Write-Host "[AVISO] Sin conexión momentánea al servidor: $($_.Exception.Message)" -ForegroundColor Yellow
    }
    Start-Sleep -Seconds $PollSeconds
}
