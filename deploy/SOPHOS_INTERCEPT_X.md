# Guía de Compatibilidad: Sophos Intercept X

Este aplicativo fue diseñado específicamente para **evitar falsos positivos y bloqueos de Sophos Intercept X** (Deep Learning, CryptoGuard y Exploit Mitigation).

## ¿Por qué el diseño actual evita bloqueos de Sophos?

1. **Sin empaquetadores sospechosos (No PyInstaller `--onefile`):**
   - El agente portátil principal (`CMDS-Agente.ps1`) corre sobre **PowerShell y .NET Framework firmados nativamente por Microsoft**, sin extraer DLLs sin firma en `%TEMP%`.
2. **Estrictamente de solo lectura sobre los datos del usuario:**
   - Sophos **CryptoGuard** detecta ransomware cuando un proceso modifica/renombra/cifra archivos del usuario o ejecuta `vssadmin delete shadows`.
   - Nuestro agente **nunca modifica, renombra ni elimina archivos del usuario**, y nunca elimina copias de sombra. Solo lee archivos y empaqueta temporalmente en `C:\CMDS-Backup-Temp\`.
3. **Imagen completa con herramienta oficial de Microsoft:**
   - Para el perfil `IMAGEN_COMPLETA`, el agente invoca únicamente `wbadmin.exe` (binario nativo firmado por Microsoft Windows).

---

## Exclusiones Preventivas Recomendadas en Sophos Central

Aunque el agente suele operar sin incidencias, en entornos con políticas estrictas de **Sophos Intercept X / AMSI / Tamper Protection**, recomendamos crear una exclusión temporal en **Sophos Central → Global Settings → Global Exclusions** (o en una política de Threat Protection aplicada durante la campaña de respaldos):

| Tipo de Exclusión | Valor a Configurar | Propósito |
| :--- | :--- | :--- |
| **File or folder (Windows)** | `C:\CMDS-Backup-Temp\` | Evita que Sophos escanee cada archivo `.zip` o `.vhdx` temporal mientras se comprime, evitando alertas de I/O intensivo y acelerando el respaldo 2x–3x. |
| **File or folder (Windows)** | `*CMDS-Agente-Portatil\CMDS-Agente.ps1` | Permite la ejecución del agente desde cualquier pendrive o carpeta de descargas. |
| **Website / IP (si usan Web Control)** | IP del Servidor Windows Server 2016 (puerto `8443` / `443`) | Permite el tráfico HTTPS sostenido de chunks de 8 MB sin inspección SSL/TLS que corte subidas largas. |

### Opción Avanzada: Firmar `CMDS-Agente.ps1` con Certificado Interno (CA Corporativa)
Si en CMDS tienen una Entidad Certificadora (AD CS), pueden firmar el script con un certificado de *Code Signing* interno para máxima confianza en Sophos y PowerShell:

```powershell
$cert = Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert | Select-Object -First 1
Set-AuthenticodeSignature -FilePath ".\agent\CMDS-Agente.ps1" -Certificate $cert
```

> **Recomendación de piloto:** Prueben primero el agente portátil en **2 equipos con Sophos Intercept X activo** (1 perfil `SOLO_ARCHIVOS` y 1 perfil `IMAGEN_COMPLETA`) antes de iniciar la campaña masiva de 250 equipos.
