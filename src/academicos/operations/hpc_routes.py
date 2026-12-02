"""HTTP routes for the Holistic Progress Card (HPC-1; the mechanism and its limits are in hpc.py).

  GET  /api/v1/hpc/framework                          the school's competencies, by stage (staff)
  PUT  /api/v1/hpc/framework/{stage}                  replace a stage's list (principal; audited)
  GET  /api/v1/hpc/sections/{section_id}              a class's sheet: competencies x students (class teacher, reports)
  PUT  /api/v1/hpc/sections/{section_id}/entries      teacher or peer-view levels for the class (consent; audited)
  PUT  /api/v1/hpc/students/{student_id}/mine         the student's own (self) or the family's (parent) view
  GET  /api/v1/hpc/students/{student_id}              the card: every viewpoint side by side
"""
from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import ConfigDict, Field
from pydantic.alias_generators import to_camel

from ..assessment.auth_routes import get_current_user, require_principal, require_staff
from ..assessment.users import User
from ..curriculum import routes as cr
from ..curriculum.schemas import Camel
from . import hpc
from .report_cards import _context, _log_read, _section_students, _store, _term

router = APIRouter(prefix="/api/v1/hpc")

NO_FRAMEWORK = ("This school has not loaded the competencies for this stage. Copy them from the official "
                "Holistic Progress Card document for the stage into Settings; AcademicOS ships none of its own.")


class _Req(Camel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class CompetencyOut(Camel):
    id: str
    area: str
    competency: str


class FrameworkResponse(Camel):
    stages: dict[str, list[CompetencyOut]]
    levels: list[str]
    perspectives: list[str]


def _framework(school_id: str, stage: Optional[str] = None) -> list[dict]:
    return _store().hpc_competencies(school_id, stage)


@router.get("/framework", response_model=FrameworkResponse)
def get_framework(current: User = Depends(require_staff)) -> FrameworkResponse:
    out: dict[str, list[CompetencyOut]] = {s: [] for s in hpc.STAGES}
    for r in _framework(current.school_id):
        out[r["stage"]].append(CompetencyOut(id=r["id"], area=r["area"], competency=r["competency"]))
    return FrameworkResponse(stages=out, levels=list(hpc.LEVELS), perspectives=list(hpc.PERSPECTIVES))


class CompetencyIn(_Req):
    area: str = Field(min_length=1, max_length=hpc.AREA_MAX)
    competency: str = Field(min_length=3, max_length=hpc.COMPETENCY_MAX)


class FrameworkRequest(_Req):
    competencies: list[CompetencyIn] = Field(max_length=hpc.MAX_PER_STAGE)


@router.put("/framework/{stage}", response_model=FrameworkResponse)
def put_framework(stage: Literal["foundational", "preparatory", "middle", "secondary"], req: FrameworkRequest,
                  principal: User = Depends(require_principal)) -> FrameworkResponse:
    """Replace a stage's competencies with the list from the official document. A competency left as it
    was keeps the entries written about it; one removed takes its entries with it, so the audit says
    how many were dropped."""
    items = [(" ".join(c.area.split()), " ".join(c.competency.split())) for c in req.competencies]
    if len(set(items)) != len(items):
        raise HTTPException(422, "a competency is listed twice under the same area")
    before = {r["id"] for r in _framework(principal.school_id, stage)}
    _store().replace_hpc_framework(school_id=principal.school_id, stage=stage, items=items, by=principal.id)
    after = {r["id"] for r in _framework(principal.school_id, stage)}
    from ..assessment.audit_log import get_audit_log
    get_audit_log(cr._cfg.data_root).append(
        "hpc_framework_saved", actor=principal.id,
        details={"schoolId": principal.school_id, "stage": stage, "count": len(items),
                 "removed": len(before - after)})
    return get_framework(principal)


# ---------------------------------------------------------------- the card

class ViewpointEntry(Camel):
    level: str
    note: str = ""


class CardRow(Camel):
    competency_id: str
    area: str
    competency: str
    views: dict[str, ViewpointEntry]


class HpcCard(Camel):
    student_id: str
    student_name: str
    section: str
    term_id: str
    term_name: str
    year_label: str
    stage: str
    rows: list[CardRow]
    reflections: dict[str, str]
    framework_loaded: bool
    note: str


def _card(ctx, current: User) -> HpcCard:
    stage = hpc.stage_for_grade(ctx.grade)
    comps = _framework(current.school_id, stage)
    entries = _store().hpc_entries_for(ctx.term.id, [ctx.student.id])
    by: dict[str, dict[str, ViewpointEntry]] = {}
    for e in entries:
        by.setdefault(e["competency_id"], {})[e["perspective"]] = ViewpointEntry(level=e["level"], note=e["note"])
    refl = {r["perspective"]: r["body"] for r in _store().hpc_reflection_notes_for(ctx.term.id, [ctx.student.id])}
    return HpcCard(
        student_id=ctx.student.id, student_name=ctx.student.name, section=cr._require()._section_label(ctx.section),
        term_id=ctx.term.id, term_name=ctx.term.name, year_label=ctx.year.label if ctx.year else "", stage=stage,
        rows=[CardRow(competency_id=c["id"], area=c["area"], competency=c["competency"], views=by.get(c["id"], {}))
              for c in comps],
        reflections=refl, framework_loaded=bool(comps),
        note="" if comps else NO_FRAMEWORK)


@router.get("/students/{student_id}", response_model=HpcCard)
def get_card(student_id: str, term_id: Optional[str] = Query(default=None, alias="termId"),
             current: User = Depends(get_current_user)) -> HpcCard:
    """One student's card for a term. Same readers as the report card: the student, a linked parent, the
    principal or a teacher given `reports`, and the section's class teacher. A read by anyone but the student is
    logged as a read of student data."""
    ctx = _context(student_id, current, term_id)
    card = _card(ctx, current)
    _log_read(current, "hpc_card", [student_id], termId=ctx.term.id)
    return card


# ---------------------------------------------------------------- the class sheet

class SheetStudent(Camel):
    student_id: str
    name: str
    entries: dict[str, ViewpointEntry]       # competency id -> the teacher's entry
    peer: dict[str, ViewpointEntry]
    teacher_reflection: str = ""


class SheetResponse(Camel):
    section: str
    term_id: str
    term_name: str
    stage: str
    competencies: list[CompetencyOut]
    students: list[SheetStudent]
    framework_loaded: bool
    note: str


def _stage_of_section(section) -> str:
    g = cr._require().get_grade(section.grade_id)
    return hpc.stage_for_grade(g.number if g else 0)


def _sheet(section_id: str, current: User, term_id: Optional[str]) -> SheetResponse:
    students = _section_students(section_id, current)
    section = cr._require().get_section(section_id)
    term = _term(term_id, current.school_id)
    stage = _stage_of_section(section)
    comps = _framework(current.school_id, stage)
    ids = [s.id for s in students]
    ent = _store().hpc_entries_for(term.id, ids)
    refl = {(r["student_id"], r["perspective"]): r["body"] for r in _store().hpc_reflection_notes_for(term.id, ids)}
    rows = []
    for s in students:
        mine = {"teacher": {}, "peer": {}}
        for e in ent:
            if e["student_id"] == s.id and e["perspective"] in mine:
                mine[e["perspective"]][e["competency_id"]] = ViewpointEntry(level=e["level"], note=e["note"])
        rows.append(SheetStudent(student_id=s.id, name=s.name, entries=mine["teacher"], peer=mine["peer"],
                                 teacher_reflection=refl.get((s.id, "teacher"), "")))
    return SheetResponse(section=cr._require()._section_label(section), term_id=term.id, term_name=term.name,
                         stage=stage, competencies=[CompetencyOut(id=c["id"], area=c["area"],
                                                                  competency=c["competency"]) for c in comps],
                         students=rows, framework_loaded=bool(comps), note="" if comps else NO_FRAMEWORK)


@router.get("/sections/{section_id}", response_model=SheetResponse)
def section_sheet(section_id: str, term_id: Optional[str] = Query(default=None, alias="termId"),
                  current: User = Depends(get_current_user)) -> SheetResponse:
    out = _sheet(section_id, current, term_id)
    _log_read(current, "hpc_sheet", [s.student_id for s in out.students], sectionId=section_id, termId=out.term_id)
    return out


class EntryIn(_Req):
    student_id: str
    competency_id: str
    # Empty removes the entry.
    level: Literal["", "beginner", "progressing", "proficient"]
    note: str = Field(default="", max_length=hpc.TEXT_MAX)


class ReflectionIn(_Req):
    student_id: str
    text: str = Field(default="", max_length=hpc.TEXT_MAX)


class EntriesRequest(_Req):
    perspective: Literal["teacher", "peer"] = "teacher"
    entries: list[EntryIn] = Field(default_factory=list, max_length=2000)
    teacher_reflections: list[ReflectionIn] = Field(default_factory=list, max_length=200)


@router.put("/sections/{section_id}/entries", response_model=SheetResponse)
def save_entries(section_id: str, req: EntriesRequest,
                 term_id: Optional[str] = Query(default=None, alias="termId"),
                 current: User = Depends(get_current_user)) -> SheetResponse:
    """Save the class's levels. The whole batch is refused if a student is not in the section, a competency
    is not in this stage's list, or a student written about has no parental consent on record."""
    from ..assessment.audit_log import get_audit_log
    from ..assessment.authz import require_consent_for_all
    from ..assessment.consent import get_consent_store
    students = {u.id for u in _section_students(section_id, current)}
    term = _term(term_id, current.school_id)
    comps = {c["id"] for c in _framework(current.school_id, _stage_of_section(cr._require().get_section(section_id)))}
    for e in req.entries:
        if e.student_id not in students:
            raise HTTPException(422, "an entry is for a student of this section; reload the sheet and try again")
        if e.competency_id not in comps:
            raise HTTPException(422, "a competency is not in this stage's list; reload the sheet and try again")
    for r in req.teacher_reflections:
        if r.student_id not in students:
            raise HTTPException(422, "a reflection is for a student of this section; reload the sheet and try again")
    written = sorted({e.student_id for e in req.entries if e.level} | {r.student_id for r in req.teacher_reflections if r.text.strip()})
    if written:
        require_consent_for_all(get_consent_store(cr._cfg.data_root), current.school_id, written)
    _store().save_hpc_entries(
        school_id=current.school_id, term_id=term.id, perspective=req.perspective, by=current.id,
        entries=[(e.student_id, e.competency_id, e.level, " ".join(e.note.split())) for e in req.entries])
    for r in req.teacher_reflections:
        _store().save_hpc_reflection(school_id=current.school_id, term_id=term.id, student_id=r.student_id,
                                     perspective="teacher", text=" ".join(r.text.split()), by=current.id)
    get_audit_log(cr._cfg.data_root).append(
        "hpc_entries_saved", actor=current.id,
        details={"schoolId": current.school_id, "sectionId": section_id, "termId": term.id,
                 "perspective": req.perspective, "entries": len(req.entries), "students": written})
    return _sheet(section_id, current, term.id)


# ---------------------------------------------------------------- the student's and the family's own view

class MineRequest(_Req):
    entries: list[EntryIn] = Field(default_factory=list, max_length=400)
    reflection: Optional[str] = Field(default=None, max_length=hpc.TEXT_MAX)


@router.put("/students/{student_id}/mine", response_model=HpcCard)
def save_mine(student_id: str, req: MineRequest, term_id: Optional[str] = Query(default=None, alias="termId"),
              current: User = Depends(get_current_user)) -> HpcCard:
    """A student writes their own view ('self'), or a linked parent writes the family's ('parent'). Staff do
    not write these for them. Consent for the student must be on record."""
    from ..assessment.audit_log import get_audit_log
    from ..assessment.authz import require_consent_for_all
    from ..assessment.consent import get_consent_store
    if current.role == "student" and current.id == student_id:
        perspective = "self"
    elif current.role == "parent":
        perspective = "parent"
    else:
        raise HTTPException(403, "only the student, or a linked parent, writes this part of the card")
    ctx = _context(student_id, current, term_id)  # also checks the parent is this child's guardian
    comps = {c["id"] for c in _framework(current.school_id, hpc.stage_for_grade(ctx.grade))}
    for e in req.entries:
        if e.student_id != student_id:
            raise HTTPException(422, "these entries are about another student")
        if e.competency_id not in comps:
            raise HTTPException(422, "a competency is not in this stage's list; reload the card and try again")
    require_consent_for_all(get_consent_store(cr._cfg.data_root), current.school_id, [student_id])
    _store().save_hpc_entries(
        school_id=current.school_id, term_id=ctx.term.id, perspective=perspective, by=current.id,
        entries=[(student_id, e.competency_id, e.level, " ".join(e.note.split())) for e in req.entries])
    if req.reflection is not None:
        _store().save_hpc_reflection(school_id=current.school_id, term_id=ctx.term.id, student_id=student_id,
                                     perspective=perspective, text=" ".join(req.reflection.split()), by=current.id)
    get_audit_log(cr._cfg.data_root).append(
        "hpc_own_view_saved", actor=current.id,
        details={"schoolId": current.school_id, "studentId": student_id, "termId": ctx.term.id,
                 "perspective": perspective, "entries": len(req.entries), "reflection": req.reflection is not None})
    return _card(ctx, current)
