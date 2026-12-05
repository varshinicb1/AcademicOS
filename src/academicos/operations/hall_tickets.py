"""Hall tickets (admit cards) for a published exam (EX-9, India fit).

Indian schools hand every student a ticket before the exams: the school's name and logo, the student's name,
class and admission number, the exam, and each paper's date, day, subject and time. One A5 page per student,
built in memory and returned as bytes: a ticket names a student, so it is never written to disk where erasure
would have to find it. The routes are in exam_routes.py.

It states no rule about fees or attendance: whether a ticket is withheld for dues is the school's own decision,
made outside the software.
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field
from datetime import date

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A5
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from ..assessment import pdf as pdf_export


@dataclass
class Ticket:
    student_name: str
    class_name: str
    admission_no: str
    papers: list[dict] = field(default_factory=list)      # date, start_time, end_time, subject_name


def _day(iso: str) -> str:
    try:
        return date.fromisoformat(iso).strftime("%a %d %b %Y")
    except ValueError:
        return iso


def render(*, exam_name: str, tickets: list[Ticket], school_name: str = "", address: str = "",
           logo_path=None) -> bytes:
    pdf_export._register_unicode_font()
    body, bold = pdf_export._BODY_FONT, pdf_export._BODY_FONT_BOLD
    ss = getSampleStyleSheet()
    school = ParagraphStyle("HTSchool", parent=ss["Title"], fontName=bold, fontSize=14, leading=17,
                            alignment=TA_CENTER, spaceAfter=0)
    meta = ParagraphStyle("HTMeta", parent=ss["Normal"], fontName=body, fontSize=8, alignment=TA_CENTER)
    title = ParagraphStyle("HTTitle", parent=ss["Normal"], fontName=bold, fontSize=12, alignment=TA_CENTER,
                           spaceBefore=6, spaceAfter=6)
    cell = ParagraphStyle("HTCell", parent=ss["Normal"], fontName=body, fontSize=9.5, leading=12)
    note = ParagraphStyle("HTNote", parent=ss["Normal"], fontName=body, fontSize=8,
                          textColor=colors.HexColor("#555555"))
    esc = pdf_export.escape
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A5, topMargin=10 * mm, bottomMargin=10 * mm, leftMargin=10 * mm,
                            rightMargin=10 * mm, title="Hall ticket", author="AcademicOS")
    width = A5[0] - 20 * mm
    story: list = []
    for i, t in enumerate(tickets):
        if i:
            story.append(PageBreak())
        head: list = []
        if school_name:
            head.append(Paragraph(esc(school_name), school))
        if address:
            head.append(Paragraph(esc(address), meta))
        if logo_path is not None:
            story.append(Table([[Image(str(logo_path), width=14 * mm, height=14 * mm), head]],
                               colWidths=[18 * mm, width - 18 * mm],
                               style=TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE")])))
        else:
            story.extend(head)
        story.append(Paragraph(esc(f"HALL TICKET: {exam_name}"), title))
        facts = [[Paragraph("<b>Name</b>", cell), Paragraph(esc(t.student_name), cell)],
                 [Paragraph("<b>Class</b>", cell), Paragraph(esc(t.class_name), cell)]]
        if t.admission_no:
            facts.append([Paragraph("<b>Admission no.</b>", cell), Paragraph(esc(t.admission_no), cell)])
        ft = Table(facts, colWidths=[width * 0.3, width * 0.7])
        ft.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
        story.append(ft)
        story.append(Spacer(1, 6))
        rows = [[Paragraph(f"<b>{h}</b>", cell) for h in ("Date", "Subject", "Time")]]
        for p in t.papers:
            rows.append([Paragraph(esc(_day(p["date"])), cell), Paragraph(esc(p["subject_name"]), cell),
                         Paragraph(esc(f"{p['start_time']} to {p['end_time']}"), cell)])
        table = Table(rows, colWidths=[width * 0.36, width * 0.34, width * 0.30], repeatRows=1)
        table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                                   ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                                   ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(table)
        story.append(Spacer(1, 6))
        story.append(Paragraph("Bring this ticket to every paper. Reach the room 15 minutes before the start.", note))
        story.append(Spacer(1, 26))
        story.append(Table([["Class teacher", "Principal"]], colWidths=[width / 2] * 2,
                           style=TableStyle([("LINEABOVE", (0, 0), (-1, 0), 0.6, colors.black),
                                             ("FONTNAME", (0, 0), (-1, -1), body), ("FONTSIZE", (0, 0), (-1, -1), 9)])))
    doc.build(story)
    return buf.getvalue()
