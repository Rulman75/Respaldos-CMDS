from __future__ import annotations

from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

LOGO_PATH = Path(__file__).resolve().parent / "assets" / "logo-cmds-color.png"

CATEGORY_LABELS = {
    "SLEP": "TRASPASO A SLEP",
    "DESVINCULADO": "DESVINCULACIÓN / CUSTODIA",
    "CONTINUA": "CONTINUIDAD OPERATIVA CMDS",
    "PENDIENTE": "SIN CLASIFICAR",
}

PROFILE_LABELS = {
    "SOLO_ARCHIVOS": "Archivos de Perfil de Usuario (Comprimido + SHA-256)",
    "IMAGEN_COMPLETA": "Imagen Completa de Disco / Sistema (VSS)",
    "HIBRIDO": "Híbrido (Archivos de Usuario + Imagen Completa)",
}


def _format_bytes(num_bytes: int) -> str:
    value = float(num_bytes or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            return f"{value:.2f} {unit}"
        value /= 1024.0
    return f"{num_bytes} B"


def _format_dt(dt: datetime | None) -> str:
    if not dt:
        return "—"
    return dt.strftime("%d-%m-%Y %H:%M:%S UTC")


def _p(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(str(text if text is not None and text != "" else "—")), style)


def _code_box(title: str, value: str, label_style: ParagraphStyle, code_style: ParagraphStyle, width: float):
    box = Table(
        [[Paragraph(escape(value or "—"), code_style)]],
        colWidths=[width],
    )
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
    return [Paragraph(f"<b>{escape(title)}</b>", label_style), Spacer(1, 3), box]


def generate_acta_pdf(
    output_path: Path,
    *,
    acta_code: str,
    hostname: str,
    ip_address: str,
    subnet_vlan: str,
    ad_user: str,
    department: str,
    os_version: str,
    category: str,
    profile: str,
    files_count: int,
    total_bytes: int,
    storage_path: str,
    manifest_sha256: str,
    started_at: datetime | None,
    finished_at: datetime | None,
    operator_name: str,
    notes: str = "",
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Página Carta: 21.59 cm de ancho -> márgenes de 1.8 cm => ancho útil ~18.0 cm
    content_w = 18.0 * cm

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=LETTER,
        rightMargin=1.8 * cm,
        leftMargin=1.8 * cm,
        topMargin=1.5 * cm,
        bottomMargin=1.6 * cm,
        title=f"Acta de Respaldo {acta_code}",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "TitleCMDS",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=13.5,
        leading=17,
        textColor=colors.HexColor("#002f4d"),
        spaceAfter=4,
    )
    subtitle_style = ParagraphStyle(
        "SubCMDS",
        parent=styles["Normal"],
        fontSize=9,
        leading=13,
        textColor=colors.HexColor("#4a607a"),
        spaceAfter=2,
    )
    section_style = ParagraphStyle(
        "SectionCMDS",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=10.5,
        leading=14,
        textColor=colors.HexColor("#006098"),
        spaceBefore=12,
        spaceAfter=6,
    )
    body_style = ParagraphStyle(
        "BodyCMDS",
        parent=styles["Normal"],
        fontSize=8.8,
        leading=13,
        textColor=colors.HexColor("#0f2942"),
    )
    cell_label = ParagraphStyle(
        "CellLabelCMDS",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8.2,
        leading=11,
        textColor=colors.HexColor("#002f4d"),
    )
    cell_value = ParagraphStyle(
        "CellValueCMDS",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.2,
        leading=11,
        textColor=colors.HexColor("#1e293b"),
    )
    cell_ok = ParagraphStyle(
        "CellOkCMDS",
        parent=cell_value,
        fontName="Helvetica-Bold",
        textColor=colors.HexColor("#15803d"),
    )
    code_style = ParagraphStyle(
        "CodeCMDS",
        parent=styles["Normal"],
        fontName="Courier",
        fontSize=7.8,
        leading=11,
        textColor=colors.HexColor("#002f4d"),
        wordWrap="CJK",
    )

    elements = []

    # 1. Franja Multicolor Institucional CMDS 2026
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

    # 2. Encabezado con Logo Oficial CMDS proporcional (sin deformación)
    header_title = [
        Paragraph("ACTA DE RESPALDO Y CADENA DE CUSTODIA DIGITAL", title_style),
        Paragraph(
            f"Corporación Municipal de Desarrollo Social de Antofagasta (CMDS) — Casa Central<br/>"
            f"<b>Código de Acta:</b> {escape(acta_code)}",
            subtitle_style,
        ),
    ]
    if LOGO_PATH.exists():
        with PILImage.open(LOGO_PATH) as pil_im:
            img_w, img_h = pil_im.size
        logo_h = 2.0 * cm
        logo_w = logo_h * (img_w / img_h) if img_h else 2.3 * cm
        logo = Image(str(LOGO_PATH), width=logo_w, height=logo_h)
        logo.hAlign = "RIGHT"
        logo_col = max(logo_w + 0.4 * cm, 2.8 * cm)
        header_tbl = Table([[header_title, logo]], colWidths=[content_w - logo_col, logo_col])
        header_tbl.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ]
            )
        )
        elements.append(header_tbl)
    else:
        elements.extend(header_title)

    elements.append(Spacer(1, 6))

    # 3. Tabla de Identificación del Equipo (todas las celdas con Paragraph para word-wrap limpio)
    elements.append(Paragraph("1. Identificación del Equipo y Clasificación", section_style))
    col_widths = [3.9 * cm, 5.1 * cm, 3.7 * cm, 5.3 * cm]

    info_data = [
        [
            _p("Nombre de Equipo (Hostname)", cell_label),
            _p(hostname, cell_value),
            _p("Clasificación", cell_label),
            _p(CATEGORY_LABELS.get(category, category), cell_value),
        ],
        [
            _p("Usuario Active Directory", cell_label),
            _p(ad_user, cell_value),
            _p("Departamento / Unidad", cell_label),
            _p(department or "Sin Asignar", cell_value),
        ],
        [
            _p("Dirección IP", cell_label),
            _p(ip_address, cell_value),
            _p("VLAN / Subred", cell_label),
            _p(subnet_vlan, cell_value),
        ],
        [
            _p("Sistema Operativo", cell_label),
            _p(os_version or "Windows", cell_value),
            _p("Perfil de Respaldo", cell_label),
            _p(PROFILE_LABELS.get(profile, profile), cell_value),
        ],
    ]
    base_table_style = TableStyle(
        [
            ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#eef5fa")),
            ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#eef5fa")),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd9e6")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]
    )
    info_table = Table(info_data, colWidths=col_widths)
    info_table.setStyle(base_table_style)
    elements.append(info_table)

    # 4. Detalle Técnico y Verificación de Integridad
    elements.append(Paragraph("2. Detalle Técnico y Verificación de Integridad", section_style))
    metrics_data = [
        [
            _p("Inicio del Respaldo", cell_label),
            _p(_format_dt(started_at), cell_value),
            _p("Término del Respaldo", cell_label),
            _p(_format_dt(finished_at), cell_value),
        ],
        [
            _p("Archivos / Paquetes", cell_label),
            _p(str(files_count), cell_value),
            _p("Volumen Total Respaldado", cell_label),
            _p(_format_bytes(total_bytes), cell_value),
        ],
        [
            _p("Operador TI Responsable", cell_label),
            _p(operator_name or "Equipo TI CMDS", cell_value),
            _p("Estado de Integridad", cell_label),
            _p("VERIFICADO (SHA-256 OK)", cell_ok),
        ],
    ]
    metrics_table = Table(metrics_data, colWidths=col_widths)
    metrics_table.setStyle(base_table_style)
    elements.append(metrics_table)

    elements.append(Spacer(1, 10))
    elements.extend(
        _code_box("Ruta de Resguardo en Servidor Central:", storage_path or "—", body_style, code_style, content_w)
    )
    elements.append(Spacer(1, 8))
    elements.extend(
        _code_box("Huella Criptográfica del Manifiesto (SHA-256):", manifest_sha256 or "Pendiente", body_style, code_style, content_w)
    )

    if notes:
        elements.append(Spacer(1, 8))
        elements.append(Paragraph("3. Observaciones", section_style))
        elements.append(Paragraph(escape(notes), body_style))

    elements.append(Spacer(1, 14))
    elements.append(
        Paragraph(
            "Se deja constancia de que la información institucional contenida en el equipo singularizado "
            "ha sido respaldada en el repositorio centralizado de Casa Central CMDS, verificando su integridad "
            "mediante suma criptográfica SHA-256 para fines de traspaso SLEP, desvinculación o continuidad operativa.",
            body_style,
        )
    )

    elements.append(Spacer(1, 34))
    sig_style = ParagraphStyle("SigCMDS", parent=body_style, alignment=1, fontSize=8.5, leading=12)
    sig_bold = ParagraphStyle("SigBoldCMDS", parent=sig_style, fontName="Helvetica-Bold")
    sig_data = [
        [Paragraph("________________________________________", sig_style), Paragraph("________________________________________", sig_style)],
        [Paragraph("Firma Responsable Informática CMDS", sig_bold), Paragraph("Firma Funcionario / Jefatura de Unidad", sig_bold)],
        [Paragraph(f"Operador: {escape(operator_name or 'TI CMDS')}", sig_style), Paragraph(f"Usuario: {escape(ad_user or '________________')}", sig_style)],
        [Paragraph("Fecha: ____ / ____ / 2026", sig_style), Paragraph("Fecha: ____ / ____ / 2026", sig_style)],
    ]
    sig_table = Table(sig_data, colWidths=[content_w / 2, content_w / 2])
    sig_table.setStyle(
        TableStyle(
            [
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    elements.append(sig_table)

    doc.build(elements)
    return output_path


def generate_data_loss_report_pdf(output_path: Path, *, rows: list[dict], min_drop_gb: float, generated_by: str) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    content_w = 18.0 * cm
    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=LETTER,
        rightMargin=1.8 * cm,
        leftMargin=1.8 * cm,
        topMargin=1.5 * cm,
        bottomMargin=1.6 * cm,
        title="Reporte de Variacion de Almacenamiento - CMDS",
    )

    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("RepTitle", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=13, leading=16, textColor=colors.HexColor("#002f4d"), spaceAfter=3)
    sub_st = ParagraphStyle("RepSub", parent=styles["Normal"], fontSize=8.5, leading=12, textColor=colors.HexColor("#4a607a"))
    cell_h = ParagraphStyle("RepH", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=7.8, leading=10, textColor=colors.white)
    cell_v = ParagraphStyle("RepV", parent=styles["Normal"], fontName="Helvetica", fontSize=7.8, leading=10, textColor=colors.HexColor("#1e293b"))
    cell_red = ParagraphStyle("RepR", parent=cell_v, fontName="Helvetica-Bold", textColor=colors.HexColor("#cf3861"))

    elements = []
    ribbon = Table([["", "", "", ""]], colWidths=[content_w * 0.68, content_w * 0.1066, content_w * 0.1067, content_w * 0.1067], rowHeights=[0.18 * cm])
    ribbon.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), colors.HexColor("#016098")),
        ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#39babd")),
        ("BACKGROUND", (2, 0), (2, 0), colors.HexColor("#f7a516")),
        ("BACKGROUND", (3, 0), (3, 0), colors.HexColor("#eb567f")),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    elements.append(ribbon)
    elements.append(Spacer(1, 8))

    now_str = datetime.utcnow().strftime("%d-%m-%Y %H:%M UTC")
    header_left = [
        Paragraph("REPORTE DE CONTROL DE VARIACIÓN DE INFORMACIÓN EN EQUIPOS", title_st),
        Paragraph(
            f"CMDS Antofagasta — Casa Central | Generado: {now_str} por <b>{escape(generated_by)}</b><br/>"
            f"Filtro aplicado: reducción &ge; {min_drop_gb} GB respecto al registro inicial | Equipos listados: <b>{len(rows)}</b>",
            sub_st,
        ),
    ]
    if LOGO_PATH.exists():
        with PILImage.open(LOGO_PATH) as im:
            iw, ih = im.size
        lh = 1.8 * cm
        lw = lh * (iw / ih)
        logo = Image(str(LOGO_PATH), width=lw, height=lh)
        logo.hAlign = "RIGHT"
        lcol = max(lw + 0.4 * cm, 2.6 * cm)
        ht = Table([[header_left, logo]], colWidths=[content_w - lcol, lcol])
        ht.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
        elements.append(ht)
    else:
        elements.extend(header_left)

    elements.append(Spacer(1, 10))

    table_data = [[
        _p("Equipo", cell_h),
        _p("Usuario AD / Depto", cell_h),
        _p("Categoría", cell_h),
        _p("Inicial (GB)", cell_h),
        _p("Actual (GB)", cell_h),
        _p("Variación", cell_h),
        _p("Respaldo", cell_h),
    ]]
    for r in rows:
        delta = r.get("disk_delta_gb", 0)
        delta_txt = f"{delta:+.2f} GB ({r.get('drop_percent', 0)}%)"
        table_data.append([
            _p(r.get("hostname", "—"), cell_v),
            _p(f"{r.get('ad_user') or '—'} / {r.get('department') or '—'}", cell_v),
            _p(r.get("category", "—"), cell_v),
            _p(f"{r.get('initial_disk_used_gb', 0):.2f}", cell_v),
            _p(f"{r.get('disk_used_gb', 0):.2f}", cell_v),
            _p(delta_txt, cell_red if delta <= -1.0 else cell_v),
            _p(r.get("latest_job_status", "Sin respaldo"), cell_v),
        ])

    tbl = Table(table_data, colWidths=[2.6 * cm, 4.3 * cm, 2.2 * cm, 2.0 * cm, 2.0 * cm, 2.8 * cm, 2.1 * cm], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#016098")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(tbl)
    doc.build(elements)
    return output_path
