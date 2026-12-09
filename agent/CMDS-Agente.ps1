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
New-Item -ItemType Directory -Path $WorkDir -Force | Out-Null
$LogFile = Join-Path $WorkDir "agente.log"

function Write-AgentLog {
    param([string]$Message, [string]$Level = "INFO")
    $line = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] [$Level] $Message"
    try { Add-Content -Path $LogFile -Value $line -Encoding UTF8 -ErrorAction SilentlyContinue } catch { }
    $color = switch ($Level) { "ERROR" { "Red" } "WARN" { "Yellow" } "OK" { "Green" } default { "Cyan" } }
    Write-Host $line -ForegroundColor $color
}

# Configurar TLS 1.2+ (requerido en Windows 10 / Server 2016)
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 -bor [Net.SecurityProtocolType]::Tls13
if ($Config.verify_ssl -eq $false) {
    [Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
}

function Invoke-ApiJson {
    param(
        [string]$Method,
        [string]$Path,
        [object]$Body = $null,
        [int]$MaxRetries = 6
    )
    $uri = "$ServerUrl$Path"
    $lastErr = ""
    for ($attempt = 1; $attempt -le $MaxRetries; $attempt++) {
        $handler = $null
        $client = $null
        $req = $null
        $resp = $null
        try {
            # Usar HttpClient fresco con ConnectionClose=$true evita el bug de HttpWebRequest/Invoke-RestMethod
            # ("Una conexión que se esperaba que se mantuviera activa fue cerrada por el servidor") en PowerShell 5.1.
            $handler = New-Object System.Net.Http.HttpClientHandler
            if ($Config.verify_ssl -eq $false) {
                $handler.ServerCertificateCustomValidationCallback = [System.Net.Http.HttpClientHandler]::DangerousAcceptAnyServerCertificateValidator
            }
            $client = New-Object System.Net.Http.HttpClient($handler)
            $client.Timeout = [TimeSpan]::FromMinutes(10)
            $client.DefaultRequestHeaders.Add("X-Agent-Token", $AgentToken)
            $client.DefaultRequestHeaders.ConnectionClose = $true

            $httpMethod = New-Object System.Net.Http.HttpMethod($Method.ToUpperInvariant())
            $req = New-Object System.Net.Http.HttpRequestMessage($httpMethod, $uri)
            if ($null -ne $Body) {
                $json = $Body | ConvertTo-Json -Depth 6 -Compress
                $req.Content = New-Object System.Net.Http.StringContent($json, [System.Text.Encoding]::UTF8, "application/json")
            }

            $resp = $client.SendAsync($req).GetAwaiter().GetResult()
            $respText = $resp.Content.ReadAsStringAsync().GetAwaiter().GetResult()
            $statusCode = [int]$resp.StatusCode
            if ($resp.IsSuccessStatusCode) {
                if ([string]::IsNullOrWhiteSpace($respText)) { return $null }
                return ($respText | ConvertFrom-Json)
            }
            $lastErr = "HTTP $statusCode : $respText"
            if ($statusCode -in @(400, 401, 403, 404, 409, 422, 507)) {
                throw "Transferencia detenida ($statusCode): $respText"
            }
        } catch {
            $lastErr = $_.Exception.Message
            if ($lastErr -like "Transferencia detenida*") { throw }
        } finally {
            if ($resp) { $resp.Dispose() }
            if ($req) { $req.Dispose() }
            if ($client) { $client.Dispose() }
            if ($handler) { $handler.Dispose() }
        }
        if ($attempt -lt $MaxRetries) {
            Start-Sleep -Seconds (3 * $attempt)
        }
    }
    throw "Error de comunicación en $Method $Path tras $MaxRetries intentos: $lastErr"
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

    # 3. Solo OneDrive Corporativo (excluye OneDrive Personal para evitar respaldar datos privados)
    if ($env:OneDriveCommercial -and (Test-Path $env:OneDriveCommercial)) {
        $folders += (Get-Item $env:OneDriveCommercial)
    }
    Get-ChildItem -Path $profileRoot -Directory -Filter "OneDrive - *" -ErrorAction SilentlyContinue | ForEach-Object {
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
    $client.DefaultRequestHeaders.ConnectionClose = $true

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

function Backup-FolderInVolumes {
    param(
        [int]$JobId,
        [System.IO.DirectoryInfo]$Folder,
        [string]$JobWorkDir,
        [int]$ChunkBytes,
        [int]$BandwidthMbps,
        [long]$MaxVolumeBytes = 1073741824, # 1 GB por paquete para no llenar el disco C: del cliente
        [int]$MaxFilesPerVolume = 5000
    )
    $safeName = ($Folder.Name -replace "[^A-Za-z0-9._-]", "_")
    $rootLen = $Folder.FullName.TrimEnd("\").Length + 1
    $excludedDirs = @("\node_modules\", "\.venv\", "\venv\", "\.git\", "\__pycache__\", "\AppData\Local\Temp\")

    Write-AgentLog "Escaneando y respaldando en volúmenes de 1 GB: $($Folder.FullName)"
    $partNum = 1
    $currentBytes = 0L
    $currentCount = 0
    $skippedCount = 0
    $items = @()
    $totalUploaded = 0L

    $zipPath = Join-Path $JobWorkDir ("{0}_part{1:D3}.zip" -f $safeName, $partNum)
    if (Test-Path $zipPath) { Remove-Item $zipPath -Force -ErrorAction SilentlyContinue }
    $zip = [System.IO.Compression.ZipFile]::Open($zipPath, [System.IO.Compression.ZipArchiveMode]::Create)

    $flushVolume = {
        if ($zip) { $zip.Dispose(); $zip = $null }
        if ($currentCount -gt 0 -and (Test-Path $zipPath) -and ((Get-Item $zipPath).Length -gt 0)) {
            $relName = Split-Path $zipPath -Leaf
            Write-AgentLog "Subiendo $relName ($currentCount archivos)..."
            $res = Send-FileResumable -JobId $JobId -LocalPath $zipPath -RelativePath $relName -ArtifactType "ARCHIVO" -ChunkSizeBytes $ChunkBytes -BandwidthMbps $BandwidthMbps
            $items += $res
            $totalUploaded += $res.size
        }
        if (Test-Path $zipPath) { Remove-Item $zipPath -Force -ErrorAction SilentlyContinue }
    }

    try {
        Get-ChildItem -Path $Folder.FullName -Recurse -File -ErrorAction SilentlyContinue | ForEach-Object {
            $file = $_
            $full = $file.FullName

            # Omitir archivos "Solo en la nube" (OneDrive Files On-Demand: Offline / RecallOnDataAccess / RecallOnOpen)
            # Evita disparar descargas desde Internet y notificaciones de Windows al usuario.
            if (([int]$file.Attributes -band 0x00441000) -ne 0) {
                $skippedCount++
                return
            }

            # Excluir temporales y directorios de dependencias pesadas
            if ($file.Name -like "*.tmp" -or $file.Name -like "~$*" -or $file.Name -eq "desktop.ini" -or $file.Name -eq "thumbs.db") {
                return
            }
            foreach ($ex in $excludedDirs) {
                if ($full.IndexOf($ex, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) { return }
            }

            try {
                $entryName = $full.Substring($rootLen).Replace("\", "/")
                $openPath = if ($full.Length -ge 248 -and -not $full.StartsWith("\\?\")) { "\\?\$full" } else { $full }
                # Abrir en solo lectura compartida para tolerar archivos abiertos y rutas > 260 caracteres
                $fs = [System.IO.File]::Open($openPath, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)
                try {
                    $entry = $zip.CreateEntry($entryName, [System.IO.Compression.CompressionLevel]::Fastest)
                    $es = $entry.Open()
                    try {
                        $fs.CopyTo($es)
                    } finally {
                        $es.Dispose()
                    }
                } finally {
                    $fs.Dispose()
                }
                $currentBytes += $file.Length
                $currentCount++
            } catch {
                $skippedCount++
            }

            if ($currentBytes -ge $MaxVolumeBytes -or $currentCount -ge $MaxFilesPerVolume) {
                . $flushVolume
                $partNum++
                $currentBytes = 0L
                $currentCount = 0
                $zipPath = Join-Path $JobWorkDir ("{0}_part{1:D3}.zip" -f $safeName, $partNum)
                if (Test-Path $zipPath) { Remove-Item $zipPath -Force -ErrorAction SilentlyContinue }
                $zip = [System.IO.Compression.ZipFile]::Open($zipPath, [System.IO.Compression.ZipArchiveMode]::Create)
            }
        }

        . $flushVolume
    } finally {
        if ($zip) { $zip.Dispose() }
        if (Test-Path $zipPath) { Remove-Item $zipPath -Force -ErrorAction SilentlyContinue }
    }

    if ($skippedCount -gt 0) {
        Write-AgentLog "Carpeta $safeName completada ($skippedCount archivos omitidos por bloqueo/permisos)." "WARN"
    }
    return @{ items = $items; bytes = $totalUploaded }
}

function Execute-BackupJob {
    param($Job)
    $jobId = [int]$Job.id
    $profile = $Job.profile
    $chunkBytes = [int]$Job.chunk_size_bytes
    $bw = [int]$Job.bandwidth_limit_mbps

    Write-AgentLog "[TRABAJO #$jobId] Iniciando respaldo | Perfil: $profile | Límite: $bw MB/s"
    $jobWorkDir = Join-Path $WorkDir "job_$jobId"
    New-Item -ItemType Directory -Path $jobWorkDir -Force | Out-Null

    $manifestItems = @()
    $totalUploadedBytes = 0L

    try {
        # 1. Respaldo de archivos de usuario en volúmenes de máximo 1 GB (nunca llena disco C: ni falla en carpetas de 240+ GB)
        if ($profile -in @("SOLO_ARCHIVOS", "HIBRIDO")) {
            $folders = Get-UserTargetFolders
            foreach ($folder in $folders) {
                $r = Backup-FolderInVolumes -JobId $jobId -Folder $folder -JobWorkDir $jobWorkDir -ChunkBytes $chunkBytes -BandwidthMbps $bw
                $manifestItems += $r.items
                $totalUploadedBytes += $r.bytes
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
        Write-AgentLog "[OK] Respaldo #$jobId completado! Acta generada: $($completeResp.acta_code)" "OK"
        Disable-AgentAutoStart
    } catch {
        $errMsg = $_.Exception.Message
        if ($errMsg -like "Transferencia detenida (409)*" -or $errMsg -like "Transferencia detenida (507)*") {
            Write-AgentLog "Respaldo #$jobId pausado/detenido desde el servidor: $errMsg" "WARN"
        } else {
            Write-AgentLog "[ERROR] Fallo en respaldo #$jobId : $errMsg" "ERROR"
            try {
                $null = Invoke-ApiJson -Method "POST" -Path "/api/agent/jobs/$jobId/fail" -Body @{ error_message = $errMsg }
            } catch { }
        }
    } finally {
        Remove-Item $jobWorkDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}

# --- Inicio Principal ---
Write-AgentLog "Conectando a servidor CMDS: $ServerUrl"
$net = Get-NetworkInfo
$disk = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='C:'"
$diskTotalGb = if ($disk) { [math]::Round($disk.Size / 1GB, 2) } else { 0 }
$diskUsedGb = if ($disk) { [math]::Round(($disk.Size - $disk.FreeSpace) / 1GB, 2) } else { 0 }
$osCaption = (Get-CimInstance Win32_OperatingSystem).Caption
# Registro inmediato (sin bloquear 2+ min escaneando 300.000+ archivos antes de aparecer en el Panel Web)
$estFilesGb = [math]::Round($diskUsedGb * 0.4, 2)

$regResp = Invoke-ApiJson -Method "POST" -Path "/api/agent/register" -Body @{
    hostname           = $env:COMPUTERNAME
    ip_address         = $net.ip
    subnet_vlan        = $net.subnet
    ad_user            = "$env:USERDOMAIN\$env:USERNAME"
    os_version         = $osCaption
    disk_total_gb      = $diskTotalGb
    disk_used_gb       = $diskUsedGb
    estimated_files_gb = $estFilesGb
    agent_version      = "1.1.0-ps1"
}

Write-AgentLog "Equipo registrado: $($regResp.hostname) (ID #$($regResp.device_id)) | Disco usado: $diskUsedGb GB | VLAN: $($net.subnet)" "OK"
Write-AgentLog "Esperando orden desde el Panel Web de TI..."

$MyScriptPath = $MyInvocation.MyCommand.Path
$MyScriptSha = if ($MyScriptPath -and (Test-Path $MyScriptPath)) { Get-FileSha256 -FilePath $MyScriptPath } else { "" }

$AutoStartRegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$AutoStartName = "CMDSBackupAgent"

function Enable-AgentAutoStart {
    if (-not $MyScriptPath -or ($MyScriptPath -notlike "C:\CMDS-Backup-Temp\*")) { return }
    try {
        $cmd = "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$MyScriptPath`" -ConfigPath `"$ConfigPath`""
        Set-ItemProperty -Path $AutoStartRegPath -Name $AutoStartName -Value $cmd -ErrorAction SilentlyContinue
        Write-AgentLog "Auto-arranque temporal activado para reconectar tras reinicios." "INFO"
    } catch { }
}

function Disable-AgentAutoStart {
    try {
        Remove-ItemProperty -Path $AutoStartRegPath -Name $AutoStartName -ErrorAction SilentlyContinue
        Write-AgentLog "Auto-arranque temporal eliminado tras completar el respaldo." "INFO"
    } catch { }
}

Enable-AgentAutoStart

function Try-SelfUpdate {
    param([string]$ExpectedSha)
    if (-not $ExpectedSha -or -not $MyScriptPath -or $ExpectedSha.ToLowerInvariant() -eq $MyScriptSha) { return }
    try {
        Write-AgentLog "Nueva versión del agente detectada en el servidor ($($ExpectedSha.Substring(0,10))). Actualizando..." "INFO"
        $tmpScript = "$MyScriptPath.new"
        $headers = @{ "X-Agent-Token" = $AgentToken }
        Invoke-WebRequest -Uri "$ServerUrl/api/agent/script" -Headers $headers -OutFile $tmpScript -UseBasicParsing
        $newSha = Get-FileSha256 -FilePath $tmpScript
        if ($newSha -ne $ExpectedSha.ToLowerInvariant()) {
            Remove-Item $tmpScript -Force -ErrorAction SilentlyContinue
            Write-AgentLog "Hash SHA-256 de actualización no coincide. Se omite actualización." "WARN"
            return
        }
        Move-Item -Path $tmpScript -Destination $MyScriptPath -Force
        Write-AgentLog "Agente actualizado correctamente. Reiniciando en segundo plano..." "OK"
        try { $script:AgentMutex.ReleaseMutex() } catch { }
        try { $script:AgentMutex.Dispose() } catch { }
        Start-Process powershell.exe -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$MyScriptPath`" -ConfigPath `"$ConfigPath`"" -WindowStyle Hidden
        exit 0
    } catch {
        Write-AgentLog "No se pudo auto-actualizar el agente: $($_.Exception.Message)" "WARN"
    }
}

$hbCounter = 0
while ($true) {
    try {
        # Re-medir disco usado cada ~5 minutos (30 ciclos de 10s) para detectar borrado periódico de información
        if ($hbCounter -gt 0 -and ($hbCounter % 30) -eq 0) {
            try {
                $dNow = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='C:'"
                if ($dNow) {
                    $diskUsedGb = [math]::Round(($dNow.Size - $dNow.FreeSpace) / 1GB, 2)
                    $estFilesGb = [math]::Round($diskUsedGb * 0.4, 2)
                }
            } catch { }
        }
        $hbCounter++

        $hb = Invoke-ApiJson -Method "POST" -Path "/api/agent/heartbeat" -Body @{
            hostname           = $env:COMPUTERNAME
            ip_address         = $net.ip
            estimated_files_gb = $estFilesGb
            disk_used_gb       = $diskUsedGb
        }
        # Auto-actualizar siempre ANTES de arrancar un trabajo (así aplica correcciones antes de subir)
        if ($hb.latest_agent_sha256) {
            Try-SelfUpdate -ExpectedSha $hb.latest_agent_sha256
        }
        if ($hb.safety_brake_active) {
            Write-AgentLog "Freno de seguridad de disco activo en el servidor. Esperando..." "WARN"
        } elseif ($null -ne $hb.job) {
            Execute-BackupJob -Job $hb.job
            if ($Once) { break }
        }
    } catch {
        Write-AgentLog "Sin conexión momentánea al servidor: $($_.Exception.Message)" "WARN"
    }
    Start-Sleep -Seconds $PollSeconds
}
