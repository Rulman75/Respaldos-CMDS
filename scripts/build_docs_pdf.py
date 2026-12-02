"""Genera versiones PDF corporativas (CMDS 2026) de las guías operativas en docs/
para que cualquier persona pueda abrirlas sin herramientas Markdown ni Antigravity.
"""
from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


BASE_DIR = Path(__file__).resolve().parent.parent
LOGO_PATH = BASE_DIR / "server" / "assets" / "logo-cmds-color.png"
DOCS_DIR = BASE_DIR / "docs"


def build_corporate_pdf(output_path: Path, title: str, subtitle: str, sections: list[tuple[str, list[str]]]):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    content_w = 18.0 * cm

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=LETTER,
        rightMargin=1.8 * cm,
        leftMargin=1.8 * cm,
        topMargin=1.5 * cm,
        bottomMargin=1.6 * cm,
        title=title,
    )

    styles = getSampleStyleSheet()
    title_st = ParagraphStyle(
        "DocTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=13.5,
        leading=17,
        textColor=colors.HexColor("#002f4d"),
        spaceAfter=3,
    )
    sub_st = ParagraphStyle(
        "DocSub",
        parent=styles["Normal"],
        fontSize=9,
        leading=13,
        textColor=colors.HexColor("#4a607a"),
    )
    h2_st = ParagraphStyle(
        "DocH2",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=10.5,
        leading=14,
        textColor=colors.HexColor("#006098"),
        spaceBefore=12,
        spaceAfter=5,
    )
    body_st = ParagraphStyle(
        "DocBody",
        parent=styles["Normal"],
        fontSize=9,
        leading=13.5,
        textColor=colors.HexColor("#0f2942"),
        spaceAfter=4,
    )
    bullet_st = ParagraphStyle(
        "DocBullet",
        parent=body_st,
        leftIndent=14,
        bulletIndent=4,
        spaceAfter=3,
    )
    code_st = ParagraphStyle(
        "DocCode",
        parent=styles["Normal"],
        fontName="Courier",
        fontSize=8,
        leading=11.5,
        textColor=colors.HexColor("#002f4d"),
        wordWrap="CJK",
    )

    elements = []

    # Franja Multicolor CMDS 2026
    ribbon = Table(
        [["", "", "", ""]],
        colWidths=[content_w * 0.68, content_w * 0.1066, content_w * 0.1067, content_w * 0.1067],
        rowHeights=[0.18 * cm],
    )
    ribbon.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, 0), colors.HexColor("#006098")),
                ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#44babe")),
                ("BACKGROUND", (2, 0), (2, 0), colors.HexColor("#f7a516")),
                ("BACKGROUND", (3, 0), (3, 0), colors.HexColor("#eb567e")),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    elements.append(ribbon)
    elements.append(Spacer(1, 10))

    header_left = [
        Paragraph(escape(title), title_st),
        Paragraph(f"Corporación Municipal de Desarrollo Social de Antofagasta (CMDS) — Casa Central<br/>{escape(subtitle)}", sub_st),
    ]
    if LOGO_PATH.exists():
        with PILImage.open(LOGO_PATH) as im:
            iw, ih = im.size
        lh = 1.9 * cm
        lw = lh * (iw / ih)
        logo = Image(str(LOGO_PATH), width=lw, height=lh)
        logo.hAlign = "RIGHT"
        lcol = max(lw + 0.4 * cm, 2.7 * cm)
        ht = Table([[header_left, logo]], colWidths=[content_w - lcol, lcol])
        ht.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
        elements.append(ht)
    else:
        elements.extend(header_left)

    elements.append(Spacer(1, 8))

    for sec_title, items in sections:
        elements.append(Paragraph(escape(sec_title), h2_st))
        for item in items:
            if item.startswith("CODE:"):
                code_text = item[5:].strip()
                box = Table([[Paragraph(escape(code_text).replace("\n", "<br/>"), code_st)]], colWidths=[content_w])
                box.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#eef5fa")),
                            ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#b8d4e8")),
                            ("LEFTPADDING", (0, 0), (-1, -1), 8),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                            ("TOPPADDING", (0, 0), (-1, -1), 6),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                        ]
                    )
                )
                elements.append(box)
                elements.append(Spacer(1, 5))
            elif item.startswith("- "):
                elements.append(Paragraph(f"• {escape(item[2:])}", bullet_st))
            else:
                elements.append(Paragraph(escape(item), body_st))

    doc.build(elements)


def main():
    build_corporate_pdf(
        DOCS_DIR / "Guia_Despliegue_Windows_Server_2016.pdf",
        "GUÍA DE DESPLIEGUE EN WINDOWS SERVER 2016 STANDARD",
        "CMDS Backup Manager — Instalación, Puesta en Marcha y Operación",
        [
            (
                "1. Requisitos Previos en el Windows Server 2016",
                [
                    "- Python 3.11 o superior instalado (marcar 'Add Python to PATH' durante la instalación). No se requiere Node.js ni Docker porque el Panel Web ya viene compilado en web/dist/.",
                    "- Volumen de almacenamiento con los 5 TB disponibles (ejemplo: D:\\Respaldos-CMDS).",
                    "- Permisos de Administrador local en el Windows Server 2016 para abrir el puerto TCP 8443 y registrar el servicio automático.",
                ],
            ),
            (
                "2. Paso a Paso de Instalación",
                [
                    "1) Copiar la carpeta Respaldos-CMDS al servidor (ejemplo: C:\\Apps\\Respaldos-CMDS) o clonarla desde GitHub.",
                    "2) Abrir PowerShell como Administrador dentro de C:\\Apps\\Respaldos-CMDS.",
                    "3) Ejecutar el instalador automático indicando la ruta del disco de 5 TB:",
                    "CODE: .\\deploy\\instalar_servidor_win2016.ps1 -StorageRoot \"D:\\Respaldos-CMDS\" -Port 8443 -MinFreeDiskGB 200",
                    "Este script crea el entorno virtual, instala dependencias, genera server_config.json, abre el puerto TCP 8443 en el Firewall de Windows y registra la tarea automática 'CMDS-Backup-Manager-Server' bajo la cuenta SYSTEM.",
                ],
            ),
            (
                "3. Primer Acceso y Operación Diaria (Sin GPO)",
                [
                    "- Abrir en cualquier navegador de la red TI: http://<IP-DEL-SERVIDOR>:8443",
                    "- Credenciales iniciales: usuario 'admin' / contraseña 'CMDS2026!'.",
                    "- Crear usuarios locales para el equipo de TI en la pestaña 'Configuración y Usuarios'.",
                    "- Presionar 'Descargar Agente Portátil (.zip)' en la esquina superior derecha. El archivo ya incluye agent_config.json con la IP y el token del servidor.",
                    "- Copiar la carpeta descomprimida a un pendrive o al PC cliente y ejecutar 'Iniciar-Respaldo.bat' (como Administrador si el equipo lleva Imagen Completa).",
                    "- Clasificar el equipo en el Panel Web (SLEP / DESVINCULADO / CONTINUA), presionar 'Respaldar' y descargar el Acta PDF verificada con SHA-256 al finalizar.",
                ],
            ),
        ],
    )

    build_corporate_pdf(
        DOCS_DIR / "Guia_Sophos_Intercept_X.pdf",
        "GUÍA DE COMPATIBILIDAD CON SOPHOS INTERCEPT X",
        "CMDS Backup Manager — Prevención de Falsos Positivos y Exclusiones",
        [
            (
                "1. Diseño Seguro para Sophos Intercept X",
                [
                    "- Sin PyInstaller: el agente portátil principal (CMDS-Agente.ps1) corre sobre PowerShell y librerías .NET nativas firmadas por Microsoft, evitando los falsos positivos de Sophos Deep Learning.",
                    "- Solo lectura sobre archivos del usuario: el agente nunca cifra, renombra ni elimina archivos del usuario ni ejecuta 'vssadmin delete shadows', evitando alertas de Sophos CryptoGuard.",
                    "- Imagen completa oficial: utiliza exclusivamente wbadmin.exe (herramienta nativa de Microsoft Windows).",
                ],
            ),
            (
                "2. Exclusiones Preventivas Recomendadas en Sophos Central",
                [
                    "En Sophos Central -> Global Settings -> Global Exclusions (o en una política temporal durante la campaña de 250 equipos):",
                    "- File or folder (Windows): C:\\CMDS-Backup-Temp\\  (evita escaneo redundante mientras se comprimen ZIP/VHDX temporales y acelera 2x-3x el respaldo).",
                    "- File or folder (Windows): *CMDS-Agente-Portatil\\CMDS-Agente.ps1",
                    "- Website / IP (si utilizan Web Control): IP del Windows Server 2016 (puerto 8443 o 443) para evitar cortes en subidas largas.",
                ],
            ),
            (
                "3. Piloto Obligatorio",
                [
                    "Antes de iniciar los 250 equipos, ejecutar el agente portátil en 2 equipos piloto con Sophos Intercept X activo (1 perfil SOLO_ARCHIVOS y 1 perfil IMAGEN_COMPLETA) y verificar en Sophos Central que no existan eventos bloqueados.",
                ],
            ),
        ],
    )

    build_corporate_pdf(
        DOCS_DIR / "Guia_Red_MultiVLAN_y_Capacidad_5TB.pdf",
        "GUÍA DE RED MULTI-VLAN Y PLANIFICACIÓN DE CAPACIDAD (5 TB)",
        "CMDS Backup Manager — 250 Equipos Casa Central (~100 Completos)",
        [
            (
                "1. Regla Única de Firewall Inter-VLAN",
                [
                    "- Origen: Todas las VLANs de estaciones de trabajo de Casa Central.",
                    "- Destino: IP fija del Windows Server 2016 Standard (VLAN de Servidores).",
                    "- Puerto / Protocolo: TCP 8443 (o TCP 443 si se antepone HTTPS con certificado).",
                    "- Seguridad: NO abrir SMB (puerto 445) desde las VLANs de usuarios hacia el servidor de respaldos.",
                ],
            ),
            (
                "2. Gestión Segura de los 5 TB para 250 Equipos",
                [
                    "- 150 equipos en perfil SOLO_ARCHIVOS (SLEP / Continúa): ~1.5 a 3.5 TB comprimidos.",
                    "- 100 equipos en perfil IMAGEN_COMPLETA (Desvinculados / Críticos): ~3.5 a 7.0 TB comprimidos.",
                    "- El servidor incluye un Freno de Seguridad Automático (200 GB mínimos libres) que pausa la cola antes de llenar el disco.",
                    "- Recomendación operativa: trabajar en 3 lotes (1: Desvinculados/Críticos -> emitir Actas PDF y archivar carpeta DESVINCULADO a disco externo/NAS en frío; 2: Traspaso SLEP; 3: Continuidad CMDS).",
                    "- Concurrencia sugerida: 6 equipos simultáneos a 10 MB/s en horario laboral, y hasta 25-50 MB/s en horario nocturno.",
                ],
            ),
        ],
    )
    print("PDFs generados correctamente en:", DOCS_DIR)


if __name__ == "__main__":
    main()
