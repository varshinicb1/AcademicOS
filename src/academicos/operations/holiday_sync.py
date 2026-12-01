"""One-click national holidays (ONB-6).

  POST /admin/holidays/national   add the fixed-date national holidays that fall in the school's year

Only holidays whose date never moves are added: Republic Day (26 January), Independence Day (15 August),
Gandhi Jayanti (2 October) and Christmas (25 December). Festivals that follow the lunar calendar (Diwali,
Eid, Holi and the rest) and each state's own list change every year and are announced late, so no date is
guessed here: the school gives them in the Holidays upload or the calendar import, which is where a
school reads them off its board's or its state's published list. The answer says so.

It adds through the same planner as the Holidays upload, so a day already on the calendar is left alone,
lessons on a new holiday move as they do for any declared holiday, and pressing it again adds nothing.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import Field

from ..assessment.auth_routes import require_admin
from ..assessment.users import User
from ..curriculum.schemas import Camel
from .import_routes import _plan_holidays, make_ctx

router = APIRouter(prefix="/api/v1/admin")

FIXED = ((1, 26, "Republic Day"), (8, 15, "Independence Day"), (10, 2, "Gandhi Jayanti"), (12, 25, "Christmas"))


class HolidaySyncOut(Camel):
    added: list[str]
    already_there: list[str]
    not_done: list[str]
    note: str


@router.post("/holidays/national", response_model=HolidaySyncOut)
def sync_national(academic_year_id: Optional[str] = Query(default=None, alias="academicYearId"),
                  principal: User = Depends(require_admin("calendar"))) -> HolidaySyncOut:
    ctx = make_ctx(principal, academic_year_id)
    start = date.fromisoformat(ctx.year.start_date)
    end = date.fromisoformat(ctx.year.end_date)
    added: list[str] = []
    there: list[str] = []
    failed: list[str] = []
    line = 0
    for y in sorted({start.year, end.year}):
        for month, day, name in FIXED:
            d = date(y, month, day)
            if not start <= d <= end:
                continue
            line += 1
            row = _plan_holidays(ctx, line, {"date": d.isoformat(), "name": name, "kind": "public"})
            label = f"{name} ({d.isoformat()})"
            if row.status == "skip":
                there.append(label)
            elif row.status == "ok" and row.apply is not None:
                try:
                    row.apply()
                    added.append(label)
                except (ValueError, KeyError) as e:
                    failed.append(f"{label}: {e}")
            else:
                failed.append(f"{label}: {row.message}")
    return HolidaySyncOut(
        added=added, already_there=there, not_done=failed,
        note="Only holidays whose date never moves are added. Diwali, Eid, Holi and your state's own holidays "
             "change every year: add them with the Holidays upload or the calendar import.")
