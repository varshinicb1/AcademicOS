"""HTTP routes for the DPDP request register, the breach clock and the data
inventory (COMP-1; see privacy.py). Every route is scoped by the signed-in
user's school; every write is audited with ids and dates, never a name."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field

from ..assessment.auth_routes import require_principal, require_staff
from ..assessment.paper_timing import school_today
from ..assessment.schemas import Camel
from ..assessment.users import User
from ..curriculum.schemas import CamelRequest
from . import privacy
from .privacy_inventory import INVENTORY, NEVER

router = APIRouter(prefix="/api/v1/privacy")


def _store():
    from .routes import _cfg, store
    if _cfg is None:
        raise HTTPException(503, "the privacy register is not initialised")
    return store()


def _audit(action: str, actor: User, details: dict) -> None:
    from .routes import _cfg
    from ..assessment.audit_log import get_audit_log
    get_audit_log(_cfg.data_root).append(action, actor=actor.id, details={"schoolId": actor.school_id, **details})


def _clean_note(value: str) -> str:
    return " ".join(value.split())[: privacy.NOTE_MAX]


# ---- the inventory ----
class InventoryItem(Camel):
    id: str
    data: str
    whose: str
    purpose: str
    stored_in: str
    processors: list[str]
    retention: str
    retention_set: bool
    erased_on_request: bool
    children: bool


class InventoryResponse(Camel):
    items: list[InventoryItem]
    never: list[str]
    retention_unset: int


@router.get("/inventory", response_model=InventoryResponse)
def inventory(current: User = Depends(require_staff)) -> InventoryResponse:
    items = [InventoryItem(id=c.id, data=c.data, whose=c.whose, purpose=c.purpose, stored_in=c.stored_in,
                           processors=list(c.processors), retention=c.retention, retention_set=c.retention_set,
                           erased_on_request=c.erased_on_request, children=c.children) for c in INVENTORY]
    return InventoryResponse(items=items, never=list(NEVER),
                             retention_unset=sum(1 for c in INVENTORY if not c.retention_set))


# ---- requests ----
class PrivacyRequestOut(Camel):
    id: str
    kind: str
    subject_user_id: Optional[str] = None
    requester_role: str
    received_on: str
    due_on: str
    note: str
    status: Literal["open", "overdue", "closed"]
    days_left: Optional[int] = None
    outcome: Optional[str] = None
    outcome_note: Optional[str] = None
    closed_on: Optional[str] = None


class PrivacyRequestsResponse(Camel):
    today: str
    requests: list[PrivacyRequestOut]
    open: int
    overdue: int


def _request_out(row: dict, today: str) -> PrivacyRequestOut:
    closed = row["closed_on"] is not None
    left = None if closed else (date.fromisoformat(row["due_on"]) - date.fromisoformat(today)).days
    status = "closed" if closed else ("overdue" if left is not None and left < 0 else "open")
    return PrivacyRequestOut(
        id=row["id"], kind=row["kind"], subject_user_id=row["subject_user_id"], requester_role=row["requester_role"],
        received_on=row["received_on"], due_on=row["due_on"], note=row["note"], status=status, days_left=left,
        outcome=row["outcome"], outcome_note=row["outcome_note"], closed_on=row["closed_on"])


def _list_requests(school_id: str) -> PrivacyRequestsResponse:
    today = school_today()
    out = [_request_out(r, today) for r in _store().privacy_requests(school_id)]
    return PrivacyRequestsResponse(today=today, requests=out, open=sum(1 for r in out if r.status == "open"),
                                   overdue=sum(1 for r in out if r.status == "overdue"))


class NewRequest(CamelRequest):
    kind: Literal["access", "correction", "erasure", "grievance", "nomination"]
    requester_role: Literal["parent", "guardian", "student", "school"]
    received_on: Optional[str] = None
    subject_user_id: Optional[str] = Field(default=None, max_length=80)
    note: str = Field(default="", max_length=privacy.NOTE_MAX)


@router.get("/requests", response_model=PrivacyRequestsResponse)
def list_requests(principal: User = Depends(require_principal)) -> PrivacyRequestsResponse:
    return _list_requests(principal.school_id)


@router.post("/requests", response_model=PrivacyRequestOut, status_code=201)
def add_request(req: NewRequest, principal: User = Depends(require_principal)) -> PrivacyRequestOut:
    """Record a request on the day it ARRIVED. The due date counts from that day, so a request taken
    on paper last week is entered with last week's date, not today's."""
    today = school_today()
    received = req.received_on or today
    try:
        day = date.fromisoformat(received)
    except ValueError:
        raise HTTPException(422, "receivedOn must be a date like 2026-12-02") from None
    if day > date.fromisoformat(today):
        raise HTTPException(422, "a request cannot have arrived in the future; use the day it arrived")
    if req.subject_user_id:
        from ..curriculum import routes as cr
        subject = cr._require_users().get(req.subject_user_id)
        if subject is None or subject.school_id != principal.school_id:
            raise HTTPException(404, "that person is not in your school")
    row = _store().add_privacy_request(
        school_id=principal.school_id, kind=req.kind, subject_user_id=req.subject_user_id,
        requester_role=req.requester_role, received_on=received, note=_clean_note(req.note), by=principal.id)
    _audit("privacy_request_recorded", principal,
           {"requestId": row["id"], "kind": req.kind, "receivedOn": received, "dueOn": row["due_on"],
            "subject": req.subject_user_id})
    return _request_out(row, today)


class ResolveRequest(CamelRequest):
    outcome: Literal["done", "partly_done", "refused"]
    outcome_note: str = Field(min_length=3, max_length=privacy.NOTE_MAX)


@router.post("/requests/{request_id}/resolve", response_model=PrivacyRequestOut)
def resolve_request(request_id: str, req: ResolveRequest,
                    principal: User = Depends(require_principal)) -> PrivacyRequestOut:
    """Close a request with what was done. A refusal or a partial answer needs its reason in the note.
    The first answer stands: closing a closed request is a 409."""
    store, today = _store(), school_today()
    row = store.privacy_request(principal.school_id, request_id)
    if row is None:
        raise HTTPException(404, "no such request in your school")
    if not store.close_privacy_request(school_id=principal.school_id, request_id=request_id, outcome=req.outcome,
                                       outcome_note=_clean_note(req.outcome_note), closed_on=today,
                                       by=principal.id):
        raise HTTPException(409, "that request is already closed; its first answer stands")
    row = store.privacy_request(principal.school_id, request_id)
    _audit("privacy_request_closed", principal,
           {"requestId": request_id, "kind": row["kind"], "outcome": req.outcome, "closedOn": today,
            "late": today > row["due_on"]})
    return _request_out(row, today)


# ---- breaches ----
class StepOut(Camel):
    step: str
    due_at: Optional[str] = None
    done_at: Optional[str] = None
    not_needed: bool = False
    reason: str = ""
    late: bool = False


class BreachOut(Camel):
    id: str
    kind: str
    aware_at: str
    occurred_at: Optional[str] = None
    students_affected: Optional[int] = None
    summary: str
    cert_in_due_at: str
    board_report_due_at: str
    steps: list[StepOut]
    status: Literal["open", "overdue", "closed"]
    closed_at: Optional[str] = None


def _breach_out(row: dict, now: datetime) -> BreachOut:
    done = {s["step"]: s for s in _store().breach_steps(row["id"])}
    steps, overdue = [], False
    for name in privacy.BREACH_STEPS:
        due, rec = privacy.step_due(name, row["aware_at"]), done.get(name)
        late = False
        if due:
            late = (privacy.parse_instant(rec["done_at"]) if rec else now) > privacy.parse_instant(due)
        overdue = overdue or (late and rec is None)
        steps.append(StepOut(step=name, due_at=due, done_at=rec["done_at"] if rec else None,
                             not_needed=bool(rec["not_needed"]) if rec else False,
                             reason=rec["reason"] if rec else "", late=late))
    d = privacy.breach_deadlines(row["aware_at"])
    status = "closed" if row["closed_at"] else ("overdue" if overdue else "open")
    return BreachOut(id=row["id"], kind=row["kind"], aware_at=row["aware_at"], occurred_at=row["occurred_at"],
                     students_affected=row["students_affected"], summary=row["summary"],
                     cert_in_due_at=d["certInDueAt"], board_report_due_at=d["boardReportDueAt"], steps=steps,
                     status=status, closed_at=row["closed_at"])


class NewBreach(CamelRequest):
    kind: Literal["data_breach", "data_leak", "unauthorised_access", "identity_theft", "phishing", "other"]
    aware_at: Optional[str] = None
    occurred_at: Optional[str] = None
    students_affected: Optional[int] = Field(default=None, ge=0, le=10_000_000)
    summary: str = Field(default="", max_length=privacy.NOTE_MAX)


def _instant(value: Optional[str], what: str, now: datetime) -> Optional[str]:
    if not value:
        return None
    try:
        t = privacy.parse_instant(value)
    except ValueError:
        raise HTTPException(422, f"{what} must be a date and time like 2026-12-02T09:30:00+05:30") from None
    if t > now:
        raise HTTPException(422, f"{what} cannot be in the future")
    return t.isoformat(timespec="seconds")


@router.get("/breaches", response_model=list[BreachOut])
def list_breaches(principal: User = Depends(require_principal)) -> list[BreachOut]:
    now = datetime.now(timezone.utc)
    return [_breach_out(r, now) for r in _store().breaches(principal.school_id)]


@router.post("/breaches", response_model=BreachOut, status_code=201)
def add_breach(req: NewBreach, principal: User = Depends(require_principal)) -> BreachOut:
    """Start the clock. `awareAt` is when the school first knew, and defaults to now: the 6-hour CERT-In
    period runs from awareness, not from the end of the investigation. Write no student's name in the
    summary; a count goes in studentsAffected."""
    now = datetime.now(timezone.utc)
    aware = _instant(req.aware_at, "awareAt", now) or now.isoformat(timespec="seconds")
    row = _store().add_breach(school_id=principal.school_id, kind=req.kind, aware_at=aware,
                              occurred_at=_instant(req.occurred_at, "occurredAt", now),
                              students_affected=req.students_affected, summary=_clean_note(req.summary),
                              by=principal.id)
    _audit("breach_recorded", principal, {"breachId": row["id"], "kind": req.kind, "awareAt": aware,
                                          "studentsAffected": req.students_affected})
    return _breach_out(row, now)


class BreachStepRequest(CamelRequest):
    step: Literal["cert_in_reported", "board_intimated", "board_report_filed", "school_informed",
                  "guardians_informed"]
    not_needed: bool = False
    reason: str = Field(default="", max_length=privacy.NOTE_MAX)
    done_at: Optional[str] = None


@router.post("/breaches/{breach_id}/steps", response_model=BreachOut)
def record_step(breach_id: str, req: BreachStepRequest,
                principal: User = Depends(require_principal)) -> BreachOut:
    """Record that a notice went out, when. A step marked 'not needed' needs a reason. The first record of a
    step stands (409 after), so the time a notice went out cannot be rewritten. Close the incident with
    POST .../close once every step is recorded."""
    now = datetime.now(timezone.utc)
    row = _store().breach(principal.school_id, breach_id)
    if row is None:
        raise HTTPException(404, "no such incident in your school")
    if row["closed_at"]:
        raise HTTPException(409, "that incident is closed")
    if req.not_needed and len(req.reason.strip()) < 3:
        raise HTTPException(422, "say why this step is not needed")
    done_at = _instant(req.done_at, "doneAt", now) or now.isoformat(timespec="seconds")
    if not _store().record_breach_step(breach_id=breach_id, step=req.step, by=principal.id,
                                       not_needed=req.not_needed, reason=_clean_note(req.reason), done_at=done_at):
        raise HTTPException(409, "that step is already recorded; its first record stands")
    _audit("breach_step_recorded", principal, {"breachId": breach_id, "step": req.step, "doneAt": done_at,
                                               "notNeeded": req.not_needed})
    return _breach_out(row, now)


@router.post("/breaches/{breach_id}/close", response_model=BreachOut)
def close_breach(breach_id: str, principal: User = Depends(require_principal)) -> BreachOut:
    """Close an incident once every step is recorded (sent, or marked not needed with a reason)."""
    now, store = datetime.now(timezone.utc), _store()
    row = store.breach(principal.school_id, breach_id)
    if row is None:
        raise HTTPException(404, "no such incident in your school")
    missing = [s for s in privacy.BREACH_STEPS if s not in {x["step"] for x in store.breach_steps(breach_id)}]
    if missing:
        raise HTTPException(409, "record these steps first, or mark them not needed with a reason: " + ", ".join(missing))
    if not store.close_breach(school_id=principal.school_id, breach_id=breach_id, by=principal.id):
        raise HTTPException(409, "that incident is already closed")
    _audit("breach_closed", principal, {"breachId": breach_id})
    return _breach_out(store.breach(principal.school_id, breach_id), now)
