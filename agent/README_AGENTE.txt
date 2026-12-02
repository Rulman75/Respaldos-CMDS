========================================================
CMDS BACKUP MANAGER - AGENTE PORTATIL (CASA CENTRAL)
========================================================

INSTRUCCIONES DE USO EN TERRENO (SIN GPO):

1. Copie esta carpeta completa al equipo o ejecutela desde un pendrive.
2. Haga doble clic en "Iniciar-Respaldo.bat" (o clic derecho ->
   "Ejecutar como administrador" si el equipo lleva IMAGEN COMPLETA).
3. El equipo se registrara automaticamente en el Panel Web de TI.
4. Desde el Panel Web, clasifique el equipo (SLEP / DESVINCULADO /
   CONTINUA) y presione "Respaldar".
5. Al terminar, el servidor emitira automaticamente el Acta PDF con
   huella criptografica SHA-256.

NOTA SOPHOS INTERCEPT X:
Este agente usa PowerShell y librerias nativas firmadas de Windows
(sin PyInstaller) y opera en modo solo lectura sobre los archivos del
usuario para evitar bloqueos de Sophos Intercept X / CryptoGuard.
