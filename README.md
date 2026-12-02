# CMDS Backup Manager — Casa Central

Sistema centralizado de respaldo multi-VLAN diseñado para la transición de equipos computacionales de **Casa Central CMDS** (**Traspaso SLEP**, **Desvinculaciones** y **Continuidad**).

## Características Principales

- **Operación Multi-VLAN Segura (Push HTTPS):** Los equipos cliente nunca acceden por SMB al servidor de almacenamiento. Solo se requiere habilitar **1 puerto TCP (`8443` o `443`)** desde las VLANs de usuarios hacia el servidor central.
- **Despliegue sin GPO (Agente Portátil):** Desde el Panel Web se descarga un `.zip` ya preconfigurado (`CMDS-Agente-Portatil.zip`) listo para ejecutar desde un pendrive o carpeta local.
- **Compatible con Sophos Intercept X:** Agente principal escrito en PowerShell + .NET nativo firmado por Microsoft (sin PyInstaller), de solo lectura sobre archivos del usuario, con guía de exclusiones preventivas en [`deploy/SOPHOS_INTERCEPT_X.md`](deploy/SOPHOS_INTERCEPT_X.md).
- **Respaldo Híbrido con Integridad Criptográfica:**
  - `SOLO_ARCHIVOS`: Escritorio, Documentos, Descargas, Imágenes, Favoritos, correos `.pst` y firmas Outlook (comprimido por carpeta).
  - `IMAGEN_COMPLETA`: Captura de sistema vía `wbadmin` nativo de Windows.
  - `HIBRIDO`: Ambos perfiles en secuencia.
  - Subida por **bloques (chunks) resumibles** con verificación **SHA-256** bloque a bloque y archivo completo.
- **Actas de Respaldo y Cadena de Custodia (PDF):** Generación automática de Acta PDF institucional con código único, metadatos del equipo, clasificación (`SLEP` / `DESVINCULADO` / `CONTINUA`), huella `SHA-256` y bloques de firma.
- **Protección para Windows Server 2016 (5 TB):** Estimador previo de espacio por equipo, control de concurrencia, limitador de ancho de banda y **freno automático de seguridad** cuando el espacio libre baja de 200 GB.

## Inicio Rápido (Desarrollo / Piloto Local)

1. **Instalar dependencias del servidor:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\pip.exe install -r server\requirements.txt
   ```
2. **Compilar el Panel Web (ya incluido en `web/dist`):**
   ```powershell
   cd web
   npm install
   npm run build
   ```
3. **Iniciar el Servidor Central:**
   ```powershell
   .\.venv\Scripts\uvicorn.exe server.main:app --host 0.0.0.0 --port 8443
   ```
4. **Abrir el Panel Web:** `http://localhost:8443`
   - Usuario inicial: `admin`
   - Contraseña inicial: `CMDS2026!`

## Despliegue en Windows Server 2016 Standard

Ejecutar en PowerShell como Administrador:
```powershell
.\deploy\instalar_servidor_win2016.ps1 -StorageRoot "D:\Respaldos-CMDS" -Port 8443
```

## Pruebas Automatizadas

```powershell
.\.venv\Scripts\pytest.exe -v
```
