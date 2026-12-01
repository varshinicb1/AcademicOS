"""The onboarding wizard's API and the upload harness (ONB-1, ONB-2).

  GET    /admin/onboarding                      the steps, a school's answers, its readiness
  PUT    /admin/onboarding/sections/{key}       save one step's answers (versioned)
  POST   /admin/onboarding/setup                make the year, classes, terms and bell from the answers
  POST   /admin/onboarding/items/{key}/skip     set aside a non-required item for now
  POST   /admin/onboarding/launch               record go-live, only when nothing required is missing
  GET    /admin/onboarding/kinds                what can be uploaded, its columns and help
  GET    /admin/onboarding/templates/{kind}     a template, CSV or Excel with a how-to sheet
  POST   /admin/onboarding/uploads              send a file: checked, kept, planned (idempotent)
  GET    /admin/onboarding/uploads[/{id}]       what has been sent and where each stands
  POST   /admin/onboarding/uploads/{id}/preview the plan, row by row; writes nothing
  POST   /admin/onboarding/uploads/{id}/apply   do it, all-or-nothing or the rows that are fine
  GET    /admin/onboarding/uploads/{id}/errors.csv  the rows to fix, with the reason, ready to re-upload
  GET    /admin/onboarding/uploads/{id}/file    a stored document
  DELETE /admin/onboarding/uploads/{id}         remove a file and its record

The principal's own school only (the school comes from the session). The spreadsheets
use the planners of operations/import_routes.py, so what a row does is decided in one place;
this module adds what a first-time school needs around them: files that may be hostile or
mangled (upload_harness.py), a plan the school can read, an apply that survives a bad row and a
dropped connection and can be run again, and a list of what is still missing.
"""
from __future__ import annotations

import base64
import binascii
import csv
import hashlib
import io
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response
from pydantic import ConfigDict, Field
from pydantic.alias_generators import to_camel

from ..assessment.auth_routes import require_principal
from ..assessment.users import User
from ..curriculum import routes as cr
from ..curriculum.schemas import Camel
from . import onboarding as ob
from . import upload_harness as uh
from . import erp_imports as erp
from .import_routes import (ALIASES, COLUMNS, EXAMPLES, PLANNERS, REQUIRED, TITLES, MAX_ROWS, _cell, _norm, _Row, make_ctx)
from .routes import store

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/admin/onboarding")

STALE_APPLY = timedelta(minutes=10)           # an apply that has not moved for this long crashed
KEEP_UNAPPLIED = timedelta(days=14)           # a waiting spreadsheet is deleted after this
MAX_PREVIEW_ROWS = 300
SHEET_KINDS = ("sections", "subjects", "teachers", "allocations", "students", "parents", "holidays", "rooms",
               "fee_heads", "fee_master", "fee_dues", "staff", "payroll")
WHAT = {
    "sections": "One row per class and section. Do this first if your classes are not the same everywhere.",
    "subjects": "The subjects each class has. CBSE schools get theirs automatically; add the rest here.",
    "teachers": "One row per teacher or staff member. Each gets an invite by email; nobody is created until they accept.",
    "allocations": "Which teacher teaches which subject to which section, and periods per week. Needs classes, "
                   "subjects and teachers first.",
    "students": "One row per student with their class and section. Needs the sections first.",
    "parents": "One row per parent and child. Needs the students first.",
    "holidays": "Dates the school is closed. A range (date to end_date) is one row.",
    "rooms": "Classrooms, labs and halls, so the timetable can avoid clashes.",
    "fee_heads": "Each fee, for one class or for every class (leave grade empty), with its amount in rupees and due date.",
}
WHAT.update(erp.DESCRIPTIONS)
NEEDS = {"allocations": ["sections", "subjects", "teachers"], "students": ["sections"], "parents": ["students"],
         "fee_master": ["sections"], "fee_dues": ["students", "fee_master"], "payroll": ["staff"]}


class _Req(Camel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


def _audit(action: str, principal: User, details: dict[str, Any]) -> None:
    from ..curriculum.school_model_routes import _audit as audit
    audit(action, principal, details)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


# ------------------------------------------------------------------ the overview

class FieldOut(Camel):
    key: str
    label: str
    type: str
    required: bool
    choices: list[dict[str, str]]
    default: Any = None
    help: str
    pattern_hint: str
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    max_length: int
    show_if: Optional[list[str]] = None


class ItemOut(Camel):
    key: str
    section: str
    title: str
    level: str
    done: bool
    skipped: bool
    detail: str
    owner: str
    fix: str


class UploadOut(Camel):
    id: str
    kind: str
    filename: str
    size: int
    content_type: str
    status: str
    scanned: str
    notes: list[str]
    counts: dict[str, Any]
    applied_total: int
    last_run: dict[str, Any]
    file_present: bool
    created_at: str
    updated_at: str
    duplicate: bool = False


class SectionOut(Camel):
    key: str
    title: str
    title_hi: str
    intro: str
    fields: list[FieldOut]
    answers: dict[str, Any]
    version: int
    uploads: list[str]
    action: Optional[str] = None
    link: Optional[str] = None
    status: str                        # done | todo | info
    items: list[ItemOut]


class OverviewOut(Camel):
    sections: list[SectionOut]
    items: list[ItemOut]
    percent: int
    ready_to_launch: bool
    blockers: list[str]
    next: Optional[str] = None
    launched_at: Optional[str] = None
    uploads: list[UploadOut]


def _upload_out(u: dict, duplicate: bool = False) -> UploadOut:
    return UploadOut(id=u["id"], kind=u["kind"], filename=u["filename"], size=u["size"],
                     content_type=u["content_type"], status=u["status"], scanned=u["scanned"], notes=u["notes"],
                     counts=u["counts"], applied_total=u["applied_total"], last_run=u["last_run"],
                     file_present=u["file_present"], created_at=u["created_at"], updated_at=u["updated_at"],
                     duplicate=duplicate)


def _item_out(i: ob.Item) -> ItemOut:
    return ItemOut(key=i.key, section=i.section, title=i.title, level=i.level, done=i.done, skipped=i.skipped,
                   detail=i.detail, owner=i.owner, fix=i.fix)


def _field_out(f: ob.Field_) -> FieldOut:
    return FieldOut(key=f.key, label=f.label, type=f.type, required=f.required,
                    choices=[{"value": v, "label": label} for v, label in f.choices], default=f.default,
                    help=f.help, pattern_hint=f.pattern_hint, minimum=f.minimum, maximum=f.maximum,
                    max_length=f.max_length, show_if=list(f.show_if) if f.show_if else None)


def _items(principal: User) -> list[ob.Item]:
    from . import messaging
    from ..config import llm_key_configured
    cs, users, ops = cr._require(), cr._require_users(), store()
    return ob.readiness(school_id=principal.school_id, cs=cs, users=users, ops=ops,
                        sms_configured=messaging._configured("sms") is None,
                        ai_configured=llm_key_configured())


@router.get("", response_model=OverviewOut)
def overview(principal: User = Depends(require_principal)) -> OverviewOut:
    """Every step, the school's saved answers, and the checklist computed from its data."""
    ops = store()
    _sweep_expired(ops, principal.school_id)
    answers = ops.onboarding_answers(principal.school_id)
    items = _items(principal)
    summary = ob.summarise(items)
    sections = []
    for s in ob.SECTIONS:
        mine = [i for i in items if i.section == s.key]
        wanted = [i for i in mine if i.level != ob.OPTIONAL and i.owner == "school"]
        status = ("info" if not wanted else "done" if all(i.done or i.skipped for i in wanted) else "todo")
        a = answers.get(s.key, {})
        sections.append(SectionOut(
            key=s.key, title=s.title, title_hi=s.title_hi, intro=s.intro, fields=[_field_out(f) for f in s.fields],
            answers=a.get("data", {}), version=a.get("version", 0), uploads=list(s.uploads), action=s.action,
            link=s.link, status=status, items=[_item_out(i) for i in mine]))
    return OverviewOut(sections=sections, items=[_item_out(i) for i in items], percent=summary["percent"],
                       ready_to_launch=summary["readyToLaunch"], blockers=summary["blockers"], next=summary["next"],
                       launched_at=answers.get("launch", {}).get("data", {}).get("launchedAt"),
                       uploads=[_upload_out(u) for u in ops.onboarding_uploads_for(principal.school_id)])


# ------------------------------------------------------------------ answers

class SaveAnswersRequest(_Req):
    answers: dict[str, Any] = Field(default_factory=dict)
    base_version: int = Field(default=0, ge=0)


class SaveAnswersResponse(Camel):
    version: int
    answers: dict[str, Any]


@router.put("/sections/{section}", response_model=SaveAnswersResponse)
def save_section(section: str, req: SaveAnswersRequest,
                 principal: User = Depends(require_principal)) -> SaveAnswersResponse:
    """Check and keep one step's answers. A wrong answer is a 422 naming each field; a step someone else
    saved since `baseVersion` is a 409, so two people never silently overwrite each other."""
    if section not in ob.SECTION_BY_KEY or not ob.SECTION_BY_KEY[section].fields:
        raise HTTPException(404, f"no step {section!r} takes answers")
    try:
        clean = ob.validate_answers(section, req.answers)
    except ob.AnswersRefused as e:
        raise HTTPException(422, {"message": "some answers need another look", "fields": e.errors})
    ops = store()
    if ops.onboarding_answers(principal.school_id).get(section, {}).get("version", 0) != req.base_version:
        raise HTTPException(409, "someone else saved this step a moment ago; reload it to see their answers, "
                                 "then make your change again")
    if section == "school":
        _keep_profile(principal, clean)
    try:
        version = ops.save_onboarding_answers(principal.school_id, section, clean, base_version=req.base_version,
                                              user_id=principal.id)
    except ValueError as e:
        if str(e) == "conflict":
            raise HTTPException(409, "someone else saved this step a moment ago; reload it to see their answers, "
                                     "then make your change again")
        raise HTTPException(422, str(e))
    _audit("onboarding_section_saved", principal, {"section": section, "fields": sorted(clean)})
    return SaveAnswersResponse(version=version, answers=clean)


def _keep_profile(principal: User, school: dict[str, Any]) -> None:
    """The name, address and board line are the school's profile, which every printed paper reads."""
    try:
        cr._require().set_school_profile(principal.school_id, name=school["name"], address=ob.address_line(school),
                                         affiliation=ob.affiliation_line(school), updated_by=principal.id)
    except ValueError as e:
        raise HTTPException(422, {"message": "some answers need another look", "fields": {"name": str(e)}})


# ------------------------------------------------------------------ set up the structure

class SetupResponse(Camel):
    created: list[str]
    already_existed: list[str]
    skipped: list[str]


@router.post("/setup", response_model=SetupResponse)
def setup_structure(principal: User = Depends(require_principal)) -> SetupResponse:
    """Make the academic year, terms, classes, sections, calendar and bell from the saved answers. Safe to
    press again: it adds only what is missing."""
    from ..curriculum import school_setup as ss
    answers = store().onboarding_answers(principal.school_id)
    if "structure" not in answers:
        raise HTTPException(409, "answer the questions in this step and save them first")
    try:
        result = ss.set_up_school(cr._require(), school_id=principal.school_id, today=cr._school_today(),
                                  **ob.setup_arguments(answers["structure"]["data"],
                                                       answers.get("school", {}).get("data", {}), cr._school_today()))
    except ValueError as e:
        raise HTTPException(422, str(e))
    if result.created:
        _audit("school_set_up", principal, {"academicYearId": result.academic_year_id, "created": result.created,
                                            "skipped": result.skipped, "via": "onboarding"})
    return SetupResponse(created=result.created, already_existed=result.already_existed, skipped=result.skipped)


# ------------------------------------------------------------------ skip, launch

class SkipRequest(_Req):
    skipped: bool = True


@router.post("/items/{key}/skip", response_model=ItemOut)
def skip_item(key: str, req: SkipRequest, principal: User = Depends(require_principal)) -> ItemOut:
    """Set an optional or recommended item aside, or bring it back. A required item cannot be skipped."""
    item = next((i for i in _items(principal) if i.key == key), None)
    if item is None:
        raise HTTPException(404, f"there is no checklist item {key!r}")
    if item.level == ob.REQUIRED:
        raise HTTPException(422, "this one is required; it cannot be set aside")
    ops = store()
    for _ in range(3):
        cur = ops.onboarding_answers(principal.school_id).get("_skipped", {})
        items = set(cur.get("data", {}).get("items", []))
        items = items | {key} if req.skipped else items - {key}
        try:
            ops.save_onboarding_answers(principal.school_id, "_skipped", {"items": sorted(items)},
                                        base_version=cur.get("version", 0), user_id=principal.id)
            break
        except ValueError:
            continue
    item.skipped = req.skipped and not item.done
    return _item_out(item)


class LaunchResponse(Camel):
    launched_at: str


@router.post("/launch", response_model=LaunchResponse)
def launch(principal: User = Depends(require_principal)) -> LaunchResponse:
    """Record that the school is live. Refused while anything required is missing; pressing it again keeps the
    first time."""
    ops = store()
    cur = ops.onboarding_answers(principal.school_id).get("launch", {})
    if cur.get("data", {}).get("launchedAt"):
        return LaunchResponse(launched_at=cur["data"]["launchedAt"])
    summary = ob.summarise(_items(principal))
    if not summary["readyToLaunch"]:
        raise HTTPException(409, {"message": "some required steps are not finished", "blockers": summary["blockers"]})
    at = _iso(_now())
    try:
        ops.save_onboarding_answers(principal.school_id, "launch", {"launchedAt": at}, base_version=cur.get("version", 0),
                                    user_id=principal.id)
    except ValueError:
        again = ops.onboarding_answers(principal.school_id).get("launch", {}).get("data", {})
        return LaunchResponse(launched_at=again.get("launchedAt", at))
    _audit("onboarding_launch", principal, {"launchedAt": at})
    return LaunchResponse(launched_at=at)


# ------------------------------------------------------------------ what can be uploaded

class KindOut(Camel):
    key: str
    title: str
    help: str
    kind: str                           # sheet | document | image
    columns: list[str]
    required_columns: list[str]
    example: list[str]
    accepts: list[str]
    max_bytes: int
    needs: list[str]


def _kind_out(key: str) -> KindOut:
    if key in COLUMNS and key in SHEET_KINDS:
        return KindOut(key=key, title=TITLES[key], help=WHAT[key], kind="sheet", columns=COLUMNS[key],
                       required_columns=sorted(REQUIRED[key]), example=EXAMPLES[key], accepts=["csv", "xlsx"],
                       max_bytes=uh.MAX_SHEET_BYTES, needs=NEEDS.get(key, []))
    if key == "logo":
        return KindOut(key="logo", title="School logo", help="PNG or JPEG, at most 1 MB, on a white or transparent "
                       "background. Set the school's name first.", kind="image", columns=[], required_columns=[],
                       example=[], accepts=["png", "jpeg"], max_bytes=1024 * 1024, needs=[])
    d = ob.DOCUMENTS.get(key)
    if d is None:
        raise HTTPException(404, f"nothing can be uploaded as {key!r}")
    return KindOut(key=d.key, title=d.title, help=d.help, kind="document", columns=[], required_columns=[],
                   example=[], accepts=list(d.families), max_bytes=uh.MAX_DOC_BYTES, needs=[])


@router.get("/kinds", response_model=list[KindOut])
def kinds(principal: User = Depends(require_principal)) -> list[KindOut]:
    return [_kind_out(k) for k in (*SHEET_KINDS, "logo", *ob.DOCUMENTS)]


@router.get("/templates/{kind}", response_class=PlainTextResponse)
def template(kind: str, format: Literal["csv", "xlsx"] = "xlsx",
             principal: User = Depends(require_principal)) -> Response:
    """The header and one example row. The Excel version has a second sheet saying what each column means. The
    example row is not imported if it is left in."""
    if kind not in SHEET_KINDS:
        raise HTTPException(404, f"no template for {kind!r}; one of {', '.join(SHEET_KINDS)}")
    header, example = COLUMNS[kind], EXAMPLES[kind]
    if format == "xlsx":
        from .xlsx import workbook
        how = [["Column", "Needed?", "Also accepted as a column name"]] + [
            [c, "yes" if c in REQUIRED[kind] else "no", ", ".join(ALIASES.get(kind, {}).get(c, ()))] for c in header]
        how += [[], ["What this is for", WHAT[kind]], ["Before you start", "Delete the example row. Keep the header row. "
                "Dates are YYYY-MM-DD. Save as .xlsx or CSV."]]
        return Response(workbook([(kind, [header, example]), ("How to fill this", how)]),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{kind}-template.xlsx"'})
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerow([_cell(v) for v in example])
    return PlainTextResponse(buf.getvalue(), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{kind}-template.csv"'})


# ------------------------------------------------------------------ the files

def _root(school_id: str) -> Path:
    return Path(cr._cfg.data_root) / "onboarding-uploads" / re.sub(r"[^A-Za-z0-9_.-]", "_", school_id)


def _blobs():
    from ..storage.blobs import durable_blob_store
    return durable_blob_store("onboarding-uploads")


def _keep_file(school_id: str, upload_id: str, data: bytes, content_type: str) -> Optional[str]:
    """On this container's disk and, when the durable store is on, in it too. Returns the blob key."""
    root = _root(school_id)
    root.mkdir(parents=True, exist_ok=True)
    (root / upload_id).write_bytes(data)
    blobs = _blobs()
    if not blobs.enabled:
        return None
    key = f"{re.sub(r'[^A-Za-z0-9_.-]', '_', school_id)}/{upload_id}"
    try:
        blobs.upload(key, data, content_type)
        return key
    except Exception:  # noqa: BLE001 - kept on disk; counted, not hidden
        from ..storage.blobs import record_upload_failure
        record_upload_failure("onboarding-uploads")
        log.warning("onboarding file %s kept on container disk only", upload_id, exc_info=True)
        return None


def _read_file(school_id: str, up: dict) -> bytes:
    path = _root(school_id) / up["id"]
    if path.exists():
        return path.read_bytes()
    if up["blob_key"]:
        try:
            return _blobs().download(up["blob_key"])
        except Exception:  # noqa: BLE001
            log.warning("onboarding file %s is not in the blob store", up["id"], exc_info=True)
    raise HTTPException(410, "this file is no longer kept (it was applied, or it waited too long); upload it again")


def _drop_file(school_id: str, up: dict) -> None:
    (_root(school_id) / up["id"]).unlink(missing_ok=True)
    if up.get("blob_key"):
        try:
            _blobs().delete(up["blob_key"])
        except Exception:  # noqa: BLE001 - a leftover blob is swept with the bucket's lifecycle; the record is gone
            log.warning("could not delete onboarding blob %s", up["blob_key"], exc_info=True)


def _sweep_expired(ops, school_id: str) -> None:
    cutoff = _iso(_now() - KEEP_UNAPPLIED)
    for u in ops.onboarding_uploads_for(school_id):
        if u["kind"] in SHEET_KINDS and u["file_present"] and u["status"] != "applying" and u["updated_at"] < cutoff:
            _drop_file(school_id, u)
            ops.update_onboarding_upload(u["id"], file_present=0, status="expired")


# ------------------------------------------------------------------ planning a spreadsheet

class Parsed:
    def __init__(self) -> None:
        self.rows: list[tuple[int, dict[str, str]]] = []
        self.examples: list[int] = []
        self.renamed: list[str] = []
        self.ignored: list[str] = []
        self.notes: list[str] = []
        self.problems: list[str] = []
        self.header: list[str] = []


def _parse(kind: str, data: bytes, family: str) -> Parsed:
    out = Parsed()
    try:
        raw, out.notes = uh.table_rows(data, family)
    except uh.UploadRefused as e:
        out.problems.append(str(e))
        return out
    first = next((i for i, r in enumerate(raw) if any(r)), None)
    if first is None:
        out.problems.append("the file has no rows; the first row must be the column names")
        return out
    refused = erp.refuse_credentials([_norm(c) for c in raw[first]])
    if refused:
        out.problems.append(refused)
        return out
    header, out.renamed, out.ignored = uh.map_header(raw[first], COLUMNS[kind], ALIASES.get(kind, {}))
    out.header = [h for h in header if h in COLUMNS[kind]]
    missing = REQUIRED[kind] - set(header)
    if missing:
        out.problems.append(f"the first row is missing {', '.join(sorted(missing))}. Expected columns: "
                            f"{', '.join(COLUMNS[kind])}. Download the template and copy your rows into it")
        return out
    example = dict(zip(COLUMNS[kind], EXAMPLES[kind]))
    for i, cells in enumerate(raw[first + 1:], start=first + 2):
        if not any(cells):
            continue
        row = {h: (cells[j] if j < len(cells) else "") for j, h in enumerate(header) if h in COLUMNS[kind]}
        if {k: row.get(k, "") for k in COLUMNS[kind]} == {k: str(v) for k, v in example.items()}:
            out.examples.append(i)
            continue
        out.rows.append((i, row))
        if len(out.rows) > MAX_ROWS:
            out.problems.append(f"at most {MAX_ROWS} rows per file; split it by class and upload each part")
            return out
    if not out.rows and not out.examples:
        out.problems.append("the file has column names but no rows")
    return out


def _plan(principal: User, up: dict) -> tuple[Parsed, list[_Row]]:
    data = _read_file(principal.school_id, up)
    kind = up["kind"]
    parsed = _parse(kind, data, "xlsx" if up["content_type"].endswith("sheet") else "csv")
    if parsed.problems:
        return parsed, []
    ctx = make_ctx(principal, up["academic_year_id"])
    plan = [PLANNERS[kind](ctx, line, row) for line, row in parsed.rows]
    plan += [_Row(i, "skip", "this is the template's example row; it was left out") for i in parsed.examples]
    plan.sort(key=lambda p: p.line)
    return parsed, plan


def _counts(plan: list[_Row]) -> dict[str, int]:
    return {s: sum(1 for p in plan if p.status == s) for s in ("ok", "skip", "error")}


def _status_for(parsed: Parsed, plan: list[_Row]) -> str:
    c = _counts(plan)
    return "has_errors" if parsed.problems or c["error"] else "ready" if c["ok"] else "nothing_new"


# ------------------------------------------------------------------ sending a file

class UploadRequest(_Req):
    kind: str = Field(min_length=1, max_length=40)
    filename: str = Field(min_length=1, max_length=255)
    content_base64: str = Field(max_length=(uh.MAX_DOC_BYTES * 4) // 3 + 1024)
    academic_year_id: Optional[str] = None


class RowOut(Camel):
    row: int
    status: str
    message: str
    cells: dict[str, str] = Field(default_factory=dict)


class PreviewOut(Camel):
    upload: UploadOut
    columns: list[str]
    renamed: list[str]
    ignored: list[str]
    notes: list[str]
    problems: list[str]
    counts: dict[str, int]
    rows: list[RowOut]
    truncated: bool
    can_apply: bool
    can_apply_valid_rows: bool


def _own(upload_id: str, principal: User) -> dict:
    up = store().onboarding_upload(upload_id, principal.school_id)
    if up is None:
        raise HTTPException(404, "that upload does not exist (it may have been removed)")
    return up


def _refuse(e: uh.UploadRefused) -> HTTPException:
    return HTTPException(422, {"message": str(e), "code": e.code})


@router.post("/uploads", response_model=PreviewOut)
def send_file(req: UploadRequest, principal: User = Depends(require_principal)) -> PreviewOut:
    """Check, keep and plan a file. The same file sent again for the same purpose is the same upload, with
    whatever has happened to it since. Nothing in the school's data changes until Apply."""
    kind = req.kind
    sheet = kind in SHEET_KINDS
    meta = _kind_out(kind)                            # 404 for a kind that does not exist
    try:
        data = base64.b64decode(req.content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(422, {"message": "the file did not arrive whole; choose it again", "code": "base64"})
    allowed = tuple(meta.accepts)
    if kind == "logo" and len(data) > meta.max_bytes:
        raise HTTPException(422, {"message": "a logo may be at most 1 MB; export it smaller", "code": "too_large"})
    try:
        detected = uh.detect(data, req.filename, allowed)
        report = uh.check_safe(data, detected)
    except uh.UploadRefused as e:
        _audit("onboarding_upload_refused", principal, {"kind": kind, "code": e.code, "bytes": len(data)})
        raise _refuse(e)
    ops = store()
    year_id = None
    if sheet:
        year_id = make_ctx(principal, req.academic_year_id).year.id
    elif kind == "logo" and cr._require().get_school_profile(principal.school_id) is None:
        raise HTTPException(409, {"message": "save the school's name first; the logo prints beside it", "code": "no_name"})
    digest = hashlib.sha256(data).hexdigest()
    try:
        up, made = ops.claim_onboarding_upload(
            school_id=principal.school_id, kind=kind, filename=uh.clean_filename(req.filename), sha256=digest,
            size=len(data), content_type=detected.content_type, scanned=report.scanned, notes=report.warnings,
            created_by=principal.id, academic_year_id=year_id)
    except ValueError as e:
        raise HTTPException(409, str(e))
    if made:
        key = _keep_file(principal.school_id, up["id"], data, detected.content_type)
        ops.update_onboarding_upload(up["id"], blob_key=key)
        up = ops.onboarding_upload(up["id"], principal.school_id)
        _audit("onboarding_upload", principal, {"kind": kind, "bytes": len(data), "sha256": digest[:16],
                                                "scanned": report.scanned})
    if not sheet:
        return _store_document(principal, up, made, data, detected)
    if not up["file_present"]:
        return _preview_gone(up, made)
    return _preview(principal, up, duplicate=not made)


def _store_document(principal: User, up: dict, made: bool, data: bytes, detected: uh.Detected) -> PreviewOut:
    ops = store()
    if made and up["kind"] == "logo":
        from ..curriculum.school_profile import save_logo
        cs = cr._require()
        profile = cs.get_school_profile(principal.school_id)
        key = save_logo(cr._cfg.data_root, profile, detected.content_type, data)
        cs.set_school_logo(principal.school_id, logo_type=detected.content_type, blob_key=key, updated_by=principal.id)
        _audit("school_logo_set", principal, {"contentType": detected.content_type, "bytes": len(data),
                                              "durable": key is not None, "via": "onboarding"})
    if up["status"] in ("received", "stored"):
        ops.update_onboarding_upload(up["id"], status="stored")
        up = ops.onboarding_upload(up["id"], principal.school_id)
    return PreviewOut(upload=_upload_out(up, duplicate=not made), columns=[], renamed=[], ignored=[], notes=up["notes"],
                      problems=[], counts={}, rows=[], truncated=False, can_apply=False, can_apply_valid_rows=False)


def _preview_gone(up: dict, made: bool) -> PreviewOut:
    why = {"applied": "this exact file was already imported; to run it again, remove it from the list and "
                      "upload it again",
           "expired": "this file waited more than 14 days and was deleted; upload it again"}.get(
        up["status"], "this file is no longer kept; upload it again")
    return PreviewOut(upload=_upload_out(up, duplicate=not made), columns=[], renamed=[], ignored=[], notes=[],
                      problems=[why], counts=up["counts"], rows=[], truncated=False, can_apply=False,
                      can_apply_valid_rows=False)


def _preview(principal: User, up: dict, *, duplicate: bool = False) -> PreviewOut:
    ops = store()
    parsed, plan = _plan(principal, up)
    counts = _counts(plan)
    status = _status_for(parsed, plan)
    if up["status"] not in ("applying", "partly_applied") or parsed.problems:
        ops.update_onboarding_upload(up["id"], status=status, counts=counts)
    elif up["status"] == "partly_applied":
        ops.update_onboarding_upload(up["id"], counts=counts)
    up = ops.onboarding_upload(up["id"], principal.school_id)
    cells = dict(parsed.rows)
    shown = [p for p in plan if p.status == "error"] + [p for p in plan if p.status != "error"]
    shown = sorted(shown[:MAX_PREVIEW_ROWS], key=lambda p: p.line)
    return PreviewOut(
        upload=_upload_out(up, duplicate=duplicate), columns=parsed.header, renamed=parsed.renamed,
        ignored=parsed.ignored, notes=up["notes"] + parsed.notes, problems=parsed.problems, counts=counts,
        rows=[RowOut(row=p.line, status=p.status, message=p.message, cells=cells.get(p.line, {})) for p in shown],
        truncated=len(plan) > MAX_PREVIEW_ROWS, can_apply=bool(counts["ok"] and not counts["error"] and not parsed.problems),
        can_apply_valid_rows=bool(counts["ok"] and counts["error"] and not parsed.problems))


@router.get("/uploads", response_model=list[UploadOut])
def list_uploads(principal: User = Depends(require_principal)) -> list[UploadOut]:
    ops = store()
    _sweep_expired(ops, principal.school_id)
    return [_upload_out(u) for u in ops.onboarding_uploads_for(principal.school_id)]


@router.get("/uploads/{upload_id}", response_model=UploadOut)
def get_upload(upload_id: str, principal: User = Depends(require_principal)) -> UploadOut:
    """Where an upload stands; poll this while a long apply runs."""
    return _upload_out(_own(upload_id, principal))


@router.post("/uploads/{upload_id}/preview", response_model=PreviewOut)
def preview_upload(upload_id: str, principal: User = Depends(require_principal)) -> PreviewOut:
    """The plan again, against the school's data as it is now (it may have changed since the file was sent)."""
    up = _own(upload_id, principal)
    if up["kind"] not in SHEET_KINDS:
        raise HTTPException(422, "this is a document, not a spreadsheet; there is nothing to preview")
    if not up["file_present"]:
        return _preview_gone(up, True)
    return _preview(principal, up)


# ------------------------------------------------------------------ apply

class ApplyRequest(_Req):
    mode: Literal["all_or_nothing", "valid_rows"] = "all_or_nothing"


class FailedRow(Camel):
    row: int
    message: str


class InviteOut(Camel):
    row: int
    name: str
    email: str          # for a PIN login this is the sign-in name
    code: str           # the invite code, or the one-time PIN
    kind: str = "invite"  # "invite" or "pin"


class ApplyOut(Camel):
    upload: UploadOut
    applied: int
    failed: list[FailedRow]
    left_with_errors: int
    invites: list[InviteOut]
    finished: bool


@router.post("/uploads/{upload_id}/apply", response_model=ApplyOut)
def apply_upload(upload_id: str, req: ApplyRequest, principal: User = Depends(require_principal)) -> ApplyOut:
    """Apply the plan. `all_or_nothing` (the default) refuses while any row has an error; `valid_rows` applies
    the rows that are fine and leaves the rest for you to fix and upload again. A row that fails while
    applying is reported and the others carry on. Run it again after a dropped connection: rows that were
    done show as already there, so nothing is done twice."""
    ops = store()
    up = _own(upload_id, principal)
    if up["kind"] not in SHEET_KINDS:
        raise HTTPException(422, "a document is kept as it is; there is nothing to apply")
    if not up["file_present"]:
        raise HTTPException(410, "this file is no longer kept; upload it again")
    if not ops.claim_onboarding_apply(upload_id, principal.school_id, stale_before=_iso(_now() - STALE_APPLY)):
        raise HTTPException(409, "this file is being applied right now; wait for it to finish")
    try:
        parsed, plan = _plan(principal, up)
        counts = _counts(plan)
        if parsed.problems:
            raise HTTPException(422, {"message": parsed.problems[0], "rows": []})
        if counts["error"] and req.mode == "all_or_nothing":
            raise HTTPException(422, {"message": f"{counts['error']} row(s) have errors, so nothing was imported. "
                                                 "Fix them, or choose to import only the rows that are fine.",
                                      "rows": [{"row": p.line, "status": "error", "message": p.message}
                                               for p in plan if p.status == "error"]})
        cells, done, failed, invites, stopped = dict(parsed.rows), 0, [], [], False
        for p in plan:
            if p.apply is None or p.status != "ok":
                continue
            try:
                code = p.apply()
            except (ValueError, KeyError, HTTPException) as e:
                msg = e.detail if isinstance(e, HTTPException) and isinstance(e.detail, str) else str(e)
                failed.append(FailedRow(row=p.line, message=f"could not be applied: {msg}"))
                continue
            except Exception:  # noqa: BLE001 - something unexpected: stop, keep what is done, say so
                log.exception("onboarding apply stopped at row %s of %s", p.line, upload_id)
                failed.append(FailedRow(row=p.line, message="stopped here because of an unexpected problem on the "
                                                            "server; upload the file again to carry on"))
                stopped = True
                break
            done += 1
            if isinstance(code, str):
                row = cells.get(p.line, {})
                if code.startswith("pin:"):          # a PIN is shown here once and kept nowhere in clear
                    _, login, pin = code.split(":", 2)
                    invites.append(InviteOut(row=p.line, name=row.get("name", ""), email=login, code=pin, kind="pin"))
                else:
                    invites.append(InviteOut(row=p.line, name=row.get("name", ""), email=row.get("email", ""),
                                             code=code))
        after_parsed, after_plan = _plan(principal, up)
        left = _counts(after_plan)
        finished = not stopped and not failed and not left["error"] and not left["ok"]
        ops.update_onboarding_upload(
            upload_id, status="applied" if finished else "partly_applied", counts=left,
            applied_total=up["applied_total"] + done,
            last_run={"at": _iso(_now()), "applied": done, "failed": len(failed), "mode": req.mode})
        if finished:
            _drop_file(principal.school_id, up)
            ops.update_onboarding_upload(upload_id, file_present=0, blob_key=None)
        _audit("onboarding_apply", principal, {"kind": up["kind"], "uploadId": upload_id, "applied": done,
                                               "failed": len(failed), "mode": req.mode, "leftWithErrors": left["error"]})
    except BaseException:
        if ops.onboarding_upload(upload_id, principal.school_id)["status"] == "applying":
            ops.update_onboarding_upload(upload_id, status=up["status"] if up["status"] != "applying" else "ready")
        raise
    return ApplyOut(upload=_upload_out(ops.onboarding_upload(upload_id, principal.school_id)), applied=done,
                    failed=failed, left_with_errors=left["error"], invites=invites, finished=finished)


# ------------------------------------------------------------------ the rows to fix, and housekeeping

@router.get("/uploads/{upload_id}/errors.csv", response_class=PlainTextResponse)
def errors_file(upload_id: str, principal: User = Depends(require_principal)) -> Response:
    """The rows that have a problem, in the template's columns plus a `problem` column saying what to fix.
    Fix the rows, delete the `problem` column, and upload it: the rows that were fine are already done."""
    up = _own(upload_id, principal)
    if up["kind"] not in SHEET_KINDS:
        raise HTTPException(422, "only a spreadsheet has rows to fix")
    if not up["file_present"]:
        raise HTTPException(410, "this file is no longer kept; there are no rows to give back")
    parsed, plan = _plan(principal, up)
    cols = COLUMNS[up["kind"]]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([*cols, "problem"])
    if parsed.problems:
        w.writerow([*[""] * len(cols), parsed.problems[0]])
    cells = dict(parsed.rows)
    for p in plan:
        if p.status == "error":
            w.writerow([*[_cell(cells.get(p.line, {}).get(c, "")) for c in cols], _cell(p.message)])
    return PlainTextResponse(buf.getvalue(), media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="{up["kind"]}-rows-to-fix.csv"', "X-Content-Type-Options": "nosniff"})


@router.get("/uploads/{upload_id}/file")
def stored_document(upload_id: str, principal: User = Depends(require_principal)) -> Response:
    up = _own(upload_id, principal)
    if up["kind"] in SHEET_KINDS:
        raise HTTPException(422, "a spreadsheet is not kept to download; use the rows-to-fix file")
    return Response(_read_file(principal.school_id, up), media_type=up["content_type"], headers={
        "Content-Disposition": f'attachment; filename="{uh.clean_filename(up["filename"])}"',
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


@router.delete("/uploads/{upload_id}")
def remove_upload(upload_id: str, principal: User = Depends(require_principal)) -> dict:
    """Remove a file and its record. What an apply already did stays; this does not undo it."""
    ops = store()
    up = _own(upload_id, principal)
    if up["status"] == "applying":
        raise HTTPException(409, "this file is being applied right now; wait for it to finish")
    _drop_file(principal.school_id, up)
    if up["kind"] == "logo":
        from ..curriculum.school_profile import remove_logo
        remove_logo(cr._cfg.data_root, principal.school_id)
        cr._require().set_school_logo(principal.school_id, logo_type=None, blob_key=None, updated_by=principal.id)
    ops.delete_onboarding_upload(upload_id, principal.school_id)
    _audit("onboarding_upload_removed", principal, {"kind": up["kind"], "uploadId": upload_id})
    return {"removed": True}
