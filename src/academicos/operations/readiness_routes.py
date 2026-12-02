"""UDISE+ and APAAR readiness: a review screen's data and one prep sheet (UDISE-1; see readiness.py).

  GET /api/v1/readiness          per class and per student: what is missing, what is ready
  GET /api/v1/readiness/export   the prep sheet (CSV or Excel), logged because it carries names and phones
"""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from ..assessment.auth_routes import require_principal
from ..assessment.users import User
from ..curriculum import routes as cr
from ..curriculum.grade_labels import grade_label
from ..curriculum.schemas import Camel
from . import readiness
from .fees_report import _year_on
from .routes import store

router = APIRouter(prefix="/api/v1/readiness")


class IssueOut(Camel):
    code: str
    severity: Literal["error", "warning"]
    text: str


class StudentOut(Camel):
    student_id: str
    name: str
    section: str
    issues: list[IssueOut]
    ready: bool
    apaar_done: bool


class ClassOut(Camel):
    section: str
    students: int
    ready: int
    apaar_done: int


class ReadinessOut(Camel):
    as_of: str
    year_label: str
    total: int
    ready: int
    apaar_done: int
    classes: list[ClassOut]
    students: list[StudentOut]
    issue_counts: dict[str, int]
    what_this_is_not: str


NOT = ("This checks the school's own records against what a UDISE+ census and an APAAR form ask for. It "
       "submits nothing: no public connection to either system exists for school software. Aadhaar numbers "
       "are never stored here.")


def _collect(school_id: str, today: str):
    cs, users, ops = cr._require(), cr._require_users(), store()
    year = _year_on(cs, school_id, today)
    if year is None:
        raise HTTPException(404, "no academic year covers today; set up this year's classes first")
    grades = {g.id: g.number for g in cs.grades_for_year(year.id)}
    profiles = {p["student_id"]: p for p in ops.student_profiles(school_id)}
    students = []
    for s in cs.sections_for_year(year.id):
        label = f"{grade_label(grades.get(s.grade_id, 0))}-{s.name}"
        for e in cs.enrollments_for_section(s.id):
            u = users.get(e.student_id)
            if u is None or u.school_id != school_id:
                continue
            students.append({"student_id": e.student_id, "name": u.name, "grade": grades.get(s.grade_id),
                             "section": label, "profile": profiles.get(e.student_id)})
    return year, students


@router.get("", response_model=ReadinessOut)
def get_readiness(principal: User = Depends(require_principal)) -> ReadinessOut:
    today = cr._school_today().isoformat()
    year, students = _collect(principal.school_id, today)
    r = readiness.assess_school(students, today=today)
    return ReadinessOut(
        as_of=today, year_label=year.label, total=r["total"], ready=r["ready"], apaar_done=r["apaar_done"],
        classes=[ClassOut(section=c["section"], students=c["students"], ready=c["ready"], apaar_done=c["apaar_done"])
                 for c in r["classes"]],
        students=[StudentOut(student_id=x["student_id"], name=x["name"], section=x["section"], ready=x["ready"],
                             apaar_done=x["apaar_done"],
                             issues=[IssueOut(code=c, severity=readiness.ISSUES[c][0], text=readiness.ISSUES[c][1])
                                     for c in x["issues"]])
                  for x in r["students"] if x["issues"]],
        issue_counts=r["issue_counts"], what_this_is_not=NOT)


@router.get("/export")
def export_sheet(format: Literal["csv", "xlsx"] = Query(default="csv"),
                 principal: User = Depends(require_principal)) -> Response:
    """One row per active enrolled student with the fields a census and an APAAR form ask for, and what is
    left to fix. Names, birth dates and parent phones leave the screen, so the read is audited."""
    from .import_routes import _csv
    today = cr._school_today().isoformat()
    _, students = _collect(principal.school_id, today)
    r = readiness.assess_school(students, today=today)
    by_id = {s["student_id"]: s for s in students}
    rows = []
    for x in r["students"]:
        p = by_id[x["student_id"]]["profile"] or {}
        rows.append([p.get("admission_no", ""), x["name"], x["section"], p.get("gender", ""), p.get("dob", ""),
                     p.get("father_name", ""), p.get("mother_name", ""), p.get("parent_phone", ""),
                     p.get("apaar_id", ""), p.get("apaar_status", "not_started"), "yes" if x["ready"] else "no",
                     "; ".join(readiness.ISSUES[c][1] for c in x["issues"] if readiness.ISSUES[c][0] == "error")])
    from ..assessment.audit_log import get_audit_log, record_pii_read
    audit = get_audit_log(cr._cfg.data_root)
    audit.append("readiness_sheet_exported", actor=principal.id,
                 details={"schoolId": principal.school_id, "rows": len(rows), "format": format})
    if rows:
        record_pii_read(audit, actor=principal.id, what="readiness_sheet", student_ids=[x["student_id"] for x in r["students"]])
    return _csv(readiness.SHEET_COLUMNS, rows, f"udise-apaar-prep-{today}.csv", format)
