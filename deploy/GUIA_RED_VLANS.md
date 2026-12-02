# Guía de Red Multi-VLAN y Planificación de Capacidad (5 TB / 250 Equipos)

## 1. Regla de Firewall Inter-VLAN

Gracias a la arquitectura **Push sobre HTTP/HTTPS**, solo se requiere **una única regla** en el Firewall o Core Switch:

- **Origen:** Todas las VLANs de estaciones de trabajo de Casa Central (ej. `VLAN 10, 20, 30, ...`).
- **Destino:** IP fija del servidor **Windows Server 2016 Standard** (en VLAN de Servidores).
- **Puerto / Protocolo:** `TCP 8443` (o `TCP 443` si colocan IIS/Nginx con certificado TLS delante).
- **Dirección:** Solo saliente desde las VLANs de usuarios hacia el servidor central.
- **NO abrir SMB (puerto 445)** entre VLANs de usuarios y el servidor de respaldos.

## 2. Gestión del Espacio de 5 TB (250 equipos, ~100 completos)

| Perfil | Cantidad Estimada | Peso Promedio Comprimido | Estimación Total |
| :--- | :---: | :---: | :---: |
| `SOLO_ARCHIVOS` (SLEP / Continúa) | ~150 equipos | 10 – 25 GB | ~1.5 – 3.5 TB |
| `IMAGEN_COMPLETA` (Críticos / Desvinculados) | ~100 equipos | 35 – 70 GB | ~3.5 – 7.0 TB |

### Estrategia Operativa Recomendada
1. **Concurrencia controlada:** Mantener `Máximo de Equipos Simultáneos = 6` y `Ancho de Banda = 10 MB/s` en horario laboral (subir a `25–50 MB/s` después de las 18:00).
2. **Freno de seguridad activo (200 GB):** El servidor pausará automáticamente cualquier respaldo si el disco de 5 TB baja de `200 GB` libres, evitando caídas del Windows Server 2016.
3. **Ejecución por lotes y archivado:**
   - **Lote 1 (Desvinculados / Críticos):** Respaldar, emitir **Actas PDF**, verificar `SHA-256`, y copiar las carpetas completadas de `D:\Respaldos-CMDS\DESVINCULADO\` a un disco externo/NAS de archivo en frío para liberar espacio.
   - **Lote 2 (Traspaso SLEP):** Respaldar perfiles y emitir Actas PDF de entrega.
   - **Lote 3 (Continuidad CMDS):** Respaldo preventivo de equipos que permanecen en CMDS.
