"""HTTP routes for verifiable school documents (DOC-1; the model and its limits are in documents.py).

  POST /api/v1/documents                   issue a bonafide or an attested report card (principal; audited)
  GET  /api/v1/documents                   the school's issued documents (principal)
  GET  /api/v1/documents/{id}/pdf          the printable document with its code and QR (principal)
  POST /api/v1/documents/{id}/revoke       withdraw one, with a reason (principal; audited)
  GET  /api/v1/verify/{code}               PUBLIC: is this code a document the school issued, and is it still valid
"""
from __future__ import annotations

import io
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import ConfigDict, Field
from pydantic.alias_generators import to_camel

from ..api.rate_limit import RateLimiter, get_client_ip
from ..assessment.auth_routes import require_principal
from ..assessment.users import User
from ..curriculum import routes as cr
from ..curriculum.schemas import Camel
from . import documents as docs

router = APIRouter(prefix="/api/v1")
verify_limiter = RateLimiter(max_requests=30, window_seconds=60.0, name="verify_document")

TITLES = {"bonafide": "Bonafide certificate", "report_card": "Report card (attested copy)"}


def _store():
    from .routes import _cfg, store
    if _cfg is None:
        raise HTTPException(503, "documents are not initialised")
    return store()


def _audit(action: str, actor: User, details: dict) -> None:
    from ..assessment.audit_log import get_audit_log
    get_audit_log(cr._cfg.data_root).append(action, actor=actor.id,
                                            details={"schoolId": actor.school_id, **details})


class DocumentOut(Camel):
    id: str
    kind: str
    title: str
    number: int
    student_id: str
    code: str
    issued_at: str
    issued_by: str
    status: Literal["valid", "revoked"]
    revoked_at: Optional[str] = None
    revoke_reason: Optional[str] = None
    facts_sha256: str
    wording_version: str
    pushed_to: str


def _out(r: dict) -> DocumentOut:
    return DocumentOut(id=r["id"], kind=r["kind"], title=TITLES[r["kind"]], number=r["number"],
                       student_id=r["student_id"], code=r["code"], issued_at=r["issued_at"], issued_by=r["issued_by"],
                       status="revoked" if r["revoked_at"] else "valid", revoked_at=r["revoked_at"],
                       revoke_reason=r["revoke_reason"], facts_sha256=r["facts_sha256"],
                       wording_version=r["wording_version"], pushed_to=r["pushed_to"])


class _Req(Camel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class IssueRequest(_Req):
    kind: Literal["bonafide", "report_card"]
    student_id: str
    term_id: Optional[str] = None


def _facts(kind: str, student: User, principal: User, term_id: Optional[str]) -> dict:
    cs = cr._require()
    school = cs.get_school_profile(principal.school_id)
    enrollment = cs.enrollment_for_student(student.id)
    section = cs.get_section(enrollment.section_id) if enrollment and enrollment.section_id else None
    if section is None:
        raise HTTPException(409, "the student is not enrolled in a class; enrol them first")
    from .routes import store
    prof = store().student_profile(principal.school_id, student.id) or {}
    base = {"school": school.name if school else "", "studentName": student.name,
            "class": cs._section_label(section), "admissionNo": prof.get("admission_no", "")}
    if kind == "bonafide":
        grade = cs.get_grade(section.grade_id)
        year = cs.get_academic_year(grade.academic_year_id) if grade else None
        return {**base, "session": year.label if year else "", "fatherName": prof.get("father_name", ""),
                "statement": "is a bonafide student of this school"}
    from ..assessment.authz import require_consent_for_all
    from ..assessment.consent import get_consent_store
    from .report_cards import _context, _lines, _response
    require_consent_for_all(get_consent_store(cr._cfg.data_root), principal.school_id, [student.id])
    ctx = _context(student.id, principal, term_id)
    card = _response(ctx, _lines(ctx))
    return {**base, "term": card.term_name, "session": card.year_label, "overall": {
        "obtained": card.obtained, "maximum": card.maximum, "percent": card.percent, "band": card.band},
        "subjects": [{"subject": s.subject, "obtained": s.obtained, "maximum": s.maximum, "percent": s.percent,
                      "band": s.band} for s in card.subjects], "remark": card.remark or ""}


@router.post("/documents", response_model=DocumentOut, status_code=201)
def issue(req: IssueRequest, principal: User = Depends(require_principal)) -> DocumentOut:
    student = cr._require_users().get(req.student_id)
    if student is None or student.role != "student" or student.school_id != principal.school_id:
        raise HTTPException(404, "no student of your school with that id")
    facts = _facts(req.kind, student, principal, req.term_id)
    row = _store().issue_document(school_id=principal.school_id, kind=req.kind, student_id=student.id,
                                  facts=facts, by=principal.id)
    _audit("document_issued", principal, {"documentId": row["id"], "kind": req.kind, "number": row["number"],
                                          "studentId": student.id, "sha256": row["facts_sha256"]})
    return _out(row)


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(student_id: Optional[str] = None, principal: User = Depends(require_principal)) -> list[DocumentOut]:
    return [_out(r) for r in _store().documents(principal.school_id, student_id)]


def render_pdf(row: dict, school_id: str) -> bytes:
    import json
    from reportlab.graphics import renderPDF
    from reportlab.graphics.barcode import qr
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from ..assessment import pdf as pdf_export
    pdf_export._register_unicode_font()
    body, bold = pdf_export._BODY_FONT, pdf_export._BODY_FONT_BOLD
    ss = getSampleStyleSheet()
    head = ParagraphStyle("DH", parent=ss["Title"], fontName=bold, fontSize=16)
    mid = ParagraphStyle("DM", parent=ss["Normal"], fontName=body, fontSize=10, alignment=1)
    title = ParagraphStyle("DT", parent=ss["Normal"], fontName=bold, fontSize=13, alignment=1, spaceBefore=10,
                           spaceAfter=10)
    text = ParagraphStyle("DB", parent=ss["Normal"], fontName=body, fontSize=11, leading=17)
    small = ParagraphStyle("DS", parent=ss["Normal"], fontName=body, fontSize=8, leading=10)
    facts = json.loads(row["facts_json"])
    esc = pdf_export.escape
    story = [Paragraph(esc(facts.get("school", "")), head), Paragraph(esc(TITLES[row["kind"]]), title),
             Paragraph(esc(f"No. {row['number']}   Date: {row['issued_at'][:10]}"), mid), Spacer(1, 12)]
    if row["kind"] == "bonafide":
        who = esc(facts["studentName"])
        father = f", son/daughter of {esc(facts['fatherName'])}" if facts.get("fatherName") else ""
        adm = f" (admission number {esc(facts['admissionNo'])})" if facts.get("admissionNo") else ""
        story.append(Paragraph(f"This is to certify that <b>{who}</b>{father}{adm} {esc(facts['statement'])}, "
                               f"studying in class <b>{esc(facts['class'])}</b> in the session "
                               f"<b>{esc(facts['session'])}</b>.", text))
    else:
        o = facts["overall"]
        rows = [["Subject", "Marks", "%", "Grade"]] + [
            [s["subject"], f"{s['obtained']:g}/{s['maximum']}", "" if s["percent"] is None else f"{s['percent']:g}",
             s["band"] or "-"] for s in facts["subjects"]] + [
            ["Overall", f"{o['obtained']:g}/{o['maximum']}", "" if o["percent"] is None else f"{o['percent']:g}",
             o["band"] or "-"]]
        story.append(Paragraph(f"{esc(facts['studentName'])}, class {esc(facts['class'])}, {esc(facts['term'])}, "
                               f"{esc(facts['session'])}", text))
        story.append(Spacer(1, 6))
        t = Table(rows, hAlign="LEFT")
        t.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), body), ("GRID", (0, 0), (-1, -1), 0.4, "#888888")]))
        story.append(t)
        if facts.get("remark"):
            story += [Spacer(1, 8), Paragraph(esc("Remark: " + facts["remark"]), text)]
    story += [Spacer(1, 30), Paragraph("Principal", text), Spacer(1, 18)]
    code_text = f"Verification code: {row['code']}"
    widget = qr.QrCodeWidget(row["code"])
    b = widget.getBounds()
    size = 28 * mm
    d = Drawing(size, size, transform=[size / (b[2] - b[0]), 0, 0, size / (b[3] - b[1]), 0, 0])
    d.add(widget)
    story.append(Table([[d, Paragraph(esc(code_text) + "<br/>To check this document, enter the code on the "
                                      "school's verification page. A revoked document shows as revoked there.",
                                      small)]], colWidths=[size + 6, 120 * mm]))
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, topMargin=20 * mm, leftMargin=20 * mm, rightMargin=20 * mm,
                      title=TITLES[row["kind"]], author="AcademicOS").build(story)
    return buf.getvalue()


@router.get("/documents/{document_id}/pdf")
def document_pdf(document_id: str, principal: User = Depends(require_principal)) -> Response:
    row = _store().document(principal.school_id, document_id)
    if row is None:
        raise HTTPException(404, "no such document in your school")
    pdf = render_pdf(row, principal.school_id)
    _audit("document_downloaded", principal, {"documentId": document_id, "studentId": row["student_id"]})
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{row["kind"]}-{row["number"]}.pdf"',
                             "Cache-Control": "no-store"})


class RevokeRequest(_Req):
    reason: str = Field(min_length=3, max_length=300)


@router.post("/documents/{document_id}/revoke", response_model=DocumentOut)
def revoke(document_id: str, req: RevokeRequest, principal: User = Depends(require_principal)) -> DocumentOut:
    store = _store()
    if store.document(principal.school_id, document_id) is None:
        raise HTTPException(404, "no such document in your school")
    reason = " ".join(req.reason.split())
    if not store.revoke_document(school_id=principal.school_id, document_id=document_id, by=principal.id,
                                 reason=reason):
        raise HTTPException(409, "that document is already revoked")
    _audit("document_revoked", principal, {"documentId": document_id, "reason": reason})
    return _out(store.document(principal.school_id, document_id))


class VerifyOut(Camel):
    valid: bool
    status: Literal["valid", "revoked", "unknown"]
    kind: Optional[str] = None
    title: Optional[str] = None
    school: Optional[str] = None
    number: Optional[int] = None
    issued_on: Optional[str] = None
    student: Optional[str] = None
    revoked_on: Optional[str] = None
    note: str = ("This confirms the school issued a document with this code. It does not show the document's "
                 "contents: compare them with the paper you hold.")


@router.get("/verify/{code}", response_model=VerifyOut)
def verify(code: str, request: Request) -> VerifyOut:
    """PUBLIC. Anyone with the printed code may ask. The answer is the school, the kind, the number, the date and
    the student's short name, and whether it is revoked: no date of birth, marks or admission number. Rate
    limited per address, and an unknown code is an ordinary 'unknown', not an error that helps a guesser."""
    verify_limiter.check(f"verify:{get_client_ip(request)}")
    store = _store()
    norm = docs.normalise_code(code)
    row = store.document_by_code(norm) if norm else None
    if row is None:
        return VerifyOut(valid=False, status="unknown")
    import json
    facts = json.loads(row["facts_json"])
    revoked = bool(row["revoked_at"])
    return VerifyOut(valid=not revoked, status="revoked" if revoked else "valid", kind=row["kind"],
                     title=TITLES[row["kind"]], school=facts.get("school", ""), number=row["number"],
                     issued_on=row["issued_at"][:10], student=docs.short_name(facts.get("studentName", "")),
                     revoked_on=row["revoked_at"][:10] if revoked else None)
