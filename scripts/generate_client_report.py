#!/usr/bin/env python3
"""Generate an aggregate-only customer PDF from the sanitized SMTP2GO audit."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

TIMEZONE = ZoneInfo("America/Argentina/Mendoza")
NAVY = colors.HexColor("#18324B")
BLUE = colors.HexColor("#236B8E")
PALE = colors.HexColor("#EEF3F6")
MUTED = colors.HexColor("#617181")
GREEN = colors.HexColor("#24734D")
AMBER = colors.HexColor("#9A5B13")
RED = colors.HexColor("#A43D3D")
ISSUE_EVENTS = {"soft-bounced", "hard-bounced", "rejected", "spam"}
METRIC_LABELS = (
    ("processed", "Mensajes procesados"),
    ("delivered", "Entregas aceptadas por servidor destino"),
    ("soft-bounced", "Rebotes temporales"),
    ("hard-bounced", "Rebotes permanentes"),
    ("rejected", "Rechazos"),
    ("spam", "Eventos de spam"),
)


def summarize_events(events: list[dict]) -> dict[str, int | str]:
    counts = Counter(str(event.get("event", "unknown")) for event in events)
    issue_count = sum(counts[name] for name in ISSUE_EVENTS)
    if not events:
        status = "SIN ACTIVIDAD REGISTRADA"
    elif issue_count:
        status = "REQUIERE REVISIÓN"
    elif counts["delivered"] == 0:
        status = "SIN ENTREGAS ACEPTADAS REGISTRADAS"
    else:
        status = "SIN INCIDENCIAS REGISTRADAS"
    result: dict[str, int | str] = {"total_events": len(events), "status": status}
    result.update({name: counts[name] for name, _ in METRIC_LABELS})
    return result


def local_period(window: dict) -> tuple[str, str]:
    start = datetime.fromisoformat(window["start_utc"]).astimezone(TIMEZONE)
    end = datetime.fromisoformat(window["end_utc"]).astimezone(TIMEZONE)
    fmt = "%d/%m/%Y %H:%M"
    return start.strftime(fmt), end.strftime(fmt)


def generate_pdf(output: Path, window: dict, metrics: dict) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    start, end = local_period(window)
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="Brand", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=10, leading=13, textColor=BLUE, alignment=TA_CENTER,
    ))
    styles.add(ParagraphStyle(
        name="ReportTitle", parent=styles["Title"], fontName="Helvetica-Bold",
        fontSize=21, leading=25, textColor=NAVY, alignment=TA_CENTER, spaceAfter=5,
    ))
    styles.add(ParagraphStyle(
        name="Subtitle", parent=styles["Normal"], fontSize=9, leading=13,
        textColor=MUTED, alignment=TA_CENTER,
    ))
    styles.add(ParagraphStyle(
        name="Section", parent=styles["Heading2"], fontSize=12, leading=15,
        textColor=NAVY, spaceBefore=12, spaceAfter=6,
    ))
    styles.add(ParagraphStyle(
        name="BodySmall", parent=styles["BodyText"], fontSize=8.5,
        leading=12, textColor=MUTED,
    ))
    styles.add(ParagraphStyle(
        name="Status", parent=styles["Normal"], fontName="Helvetica-Bold",
        fontSize=10, leading=14, textColor=GREEN, alignment=TA_CENTER,
    ))
    doc = SimpleDocTemplate(
        str(output), pagesize=A4, rightMargin=19 * mm, leftMargin=19 * mm,
        topMargin=18 * mm, bottomMargin=18 * mm,
        title="Informe de actividad del correo - Grupo Comunicarte",
        author="Grupo Comunicarte",
        subject="Resumen ejecutivo agregado de actividad SMTP2GO",
    )
    story = [
        Paragraph("GRUPO COMUNICARTE", styles["Brand"]),
        Spacer(1, 5 * mm),
        Paragraph("Informe de actividad del correo", styles["ReportTitle"]),
        Paragraph("RESUMEN EJECUTIVO DEL SERVICIO", styles["Subtitle"]),
        Spacer(1, 7 * mm),
    ]
    period = Table([
        ["PERÍODO ANALIZADO", "HORA LOCAL (MENDOZA)"],
        [f"Desde: {start}", f"Hasta: {end}"],
    ], colWidths=[85 * mm, 85 * mm])
    period.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PALE),
        ("TEXTCOLOR", (0, 0), (-1, 0), MUTED),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("TEXTCOLOR", (0, 1), (-1, 1), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D8E1E7")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.extend([period, Paragraph("Indicadores del período", styles["Section"])])
    rows = [["INDICADOR", "CANTIDAD"]]
    rows.extend([[label, str(metrics[key])] for key, label in METRIC_LABELS])
    rows.append(["Total de eventos registrados", str(metrics["total_events"])])
    table = Table(rows, colWidths=[139 * mm, 31 * mm], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (1, 1), (1, -1), "Helvetica-Bold"),
        ("TEXTCOLOR", (0, 1), (-1, -1), NAVY),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PALE]),
        ("LINEBELOW", (0, -1), (-1, -1), 0.7, colors.HexColor("#D8E1E7")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.extend([table, Paragraph("Estado del período", styles["Section"])])
    status = str(metrics["status"])
    status_color = RED if status == "REQUIERE REVISIÓN" else (
        AMBER if status in {"SIN ACTIVIDAD REGISTRADA", "SIN ENTREGAS ACEPTADAS REGISTRADAS"} else GREEN
    )
    status_style = ParagraphStyle("DynamicStatus", parent=styles["Status"], textColor=status_color)
    status_box = Table([[Paragraph(status, status_style)]], colWidths=[170 * mm])
    status_box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PALE),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#D8E1E7")),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]))
    story.append(status_box)
    if status == "SIN ACTIVIDAD REGISTRADA":
        conclusion = (
            "No se recibieron eventos de actividad para la ventana consultada. "
            "La ausencia de eventos no permite concluir que el servicio haya "
            "estado disponible ni que no se hayan producido incidencias."
        )
    elif status == "SIN ENTREGAS ACEPTADAS REGISTRADAS":
        conclusion = (
            "Se registró actividad, pero no se obtuvo ningún evento de entrega "
            "aceptada en la ventana consultada. Este resultado no permite "
            "confirmar entregas exitosas; se recomienda revisar la actividad "
            "antes de informar un estado favorable."
        )
    elif status == "REQUIERE REVISIÓN":
        conclusion = (
            "Se registraron uno o más eventos de rebote, rechazo o spam. "
            "Se recomienda revisar el diagnóstico técnico antes de extraer "
            "conclusiones sobre los mensajes afectados."
        )
    else:
        conclusion = (
            "En la ventana auditada no se registraron rebotes, rechazos ni "
            "eventos de spam. Los eventos de entrega registrados indican que "
            "el servidor destinatario aceptó esos mensajes."
        )
    story.extend([
        Paragraph("Conclusión", styles["Section"]),
        Paragraph(conclusion, styles["BodyText"]),
        Paragraph("Alcance y aclaraciones", styles["Section"]),
        Paragraph(
            "Este documento resume exclusivamente los eventos que SMTP2GO "
            "devolvió para el período indicado. “Entrega aceptada” significa "
            "que el servidor destinatario aceptó el mensaje; no confirma su "
            "ubicación en la bandeja de entrada ni que haya sido leído. "
            "Los mensajes procesados y las entregas aceptadas son métricas "
            "distintas y no deben sumarse como mensajes únicos.",
            styles["BodySmall"],
        ),
        Spacer(1, 5 * mm),
        Paragraph(
            "Informe automatizado de seguimiento. No contiene direcciones de "
            "correo, destinatarios, asuntos ni identificadores de mensajes.",
            styles["BodySmall"],
        ),
    ])

    def footer(canvas, document):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor("#D8E1E7"))
        canvas.line(19 * mm, 13 * mm, A4[0] - 19 * mm, 13 * mm)
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(19 * mm, 8 * mm, "GRUPO COMUNICARTE · INFORME DE ACTIVIDAD")
        canvas.drawRightString(A4[0] - 19 * mm, 8 * mm, f"Página {document.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--window", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    events = json.loads(args.input.read_text(encoding="utf-8"))
    window = json.loads(args.window.read_text(encoding="utf-8"))
    if not isinstance(events, list) or not isinstance(window, dict):
        parser.error("Input activity and audit window files have an invalid format.")
    metrics = summarize_events(events)
    generate_pdf(args.output, window, metrics)
    print(f"Client report generated: {args.output}")
    print(f"Status: {metrics['status']}; events: {metrics['total_events']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
