"""Exam revision plan (SA-4): a dated plan from today to an exam, built only
from what the student's own learning progress shows (operations/learning.py).

Nothing is invented: the chapters come from the progress report, and the
minutes per session are an assumption the plan states. Weak chapters come
first and come back (spaced revisits); chapters mastered get one short look in
the final days. When there is not enough time for every session the plan says
how many it left out instead of squeezing them in. No ranking against other
students: the plan reads only this student's evidence.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

SESSION_MINUTES = 30            # one chapter sitting, assumed
QUICK_MINUTES = 15              # a short look at a chapter already mastered
MIN_DAY_MINUTES = 30
MAX_DAY_MINUTES = 240
MAX_HORIZON_DAYS = 180
FINAL_RESERVE_DAYS = 2          # last study days: a timed paper and a quick pass

# status -> (priority, gaps in days before the next revisit)
_RULES = {
    "needs_work": (4, (2, 6)),
    "not_started": (3, (3,)),
    "early": (3, (3,)),
    "developing": (2, (5,)),
    "mastered": (1, ()),
}

ASSUMPTIONS = {
    "sessionMinutes": SESSION_MINUTES,
    "quickLookMinutes": QUICK_MINUTES,
    "finalReserveDays": FINAL_RESERVE_DAYS,
    "note": "Session lengths are assumptions, not measurements. The plan uses only this student's own progress.",
}


def _study_days(today: date, exam: date, days_per_week: int) -> list[date]:
    """Dates from tomorrow-or-today up to the day before the exam. A week
    always rests on Sunday; at five days a week Saturday rests too."""
    rest = {6} if days_per_week >= 6 else {5, 6}
    out, d = [], today
    while d < exam:
        if days_per_week >= 7 or d.weekday() not in rest:
            out.append(d)
        d += timedelta(days=1)
    return out


def _units(subjects: list[dict]) -> list[dict]:
    units = []
    for s in subjects:
        for c in s.get("chapters", []):
            if c["chapter_id"] == "unmapped":
                continue
            status = "not_started" if c["status"] == "not_started" else c["status"]
            units.append({"subject": s["subject"], "grade": s["grade"], "chapter_id": c["chapter_id"],
                          "chapter_name": c["chapter_name"], "status": status, "mastery": c["mastery"]})
    # weakest first; unknown mastery sorts as the prior (0.5)
    units.sort(key=lambda u: (-_RULES[u["status"]][0],
                              u["mastery"] if u["mastery"] is not None else 0.5, u["subject"], u["chapter_id"]))
    return units


def build_plan(subjects: list[dict], *, today: date, exam_date: date, minutes_per_day: int = 90,
               days_per_week: int = 6) -> dict[str, Any]:
    if exam_date <= today:
        raise ValueError("the exam date must be after today")
    if (exam_date - today).days > MAX_HORIZON_DAYS:
        raise ValueError(f"plans cover at most {MAX_HORIZON_DAYS} days ahead")
    if not MIN_DAY_MINUTES <= minutes_per_day <= MAX_DAY_MINUTES:
        raise ValueError(f"minutes per day must be between {MIN_DAY_MINUTES} and {MAX_DAY_MINUTES}")
    if days_per_week not in (5, 6, 7):
        raise ValueError("days per week must be 5, 6 or 7")

    days = _study_days(today, exam_date, days_per_week)
    units = _units(subjects)
    if not days or not units:
        return {"examDate": exam_date.isoformat(), "today": today.isoformat(), "studyDays": len(days),
                "minutesPerDay": minutes_per_day, "days": [], "sessions": 0, "leftOut": 0,
                "units": len(units), "assumptions": ASSUMPTIONS,
                "note": "No chapters to plan yet: do some practice or homework so the plan has evidence to read."
                        if not units else "There is no study day before the exam."}

    reserve = FINAL_RESERVE_DAYS if len(days) >= 6 else (1 if len(days) >= 3 else 0)
    body = days[:len(days) - reserve] if reserve else days
    final = days[len(days) - reserve:] if reserve else []

    plan = {d: {"date": d.isoformat(), "minutes": 0, "sessions": []} for d in days}

    def place(day_pool: list[date], start: int, unit: dict, kind: str, minutes: int, reason: str) -> bool:
        for d in day_pool[start:]:
            slot = plan[d]
            if slot["minutes"] + minutes > minutes_per_day:
                continue
            if any(x["chapterId"] == unit["chapter_id"] and x["subject"] == unit["subject"] for x in slot["sessions"]):
                continue
            slot["sessions"].append({"subject": unit["subject"], "grade": unit["grade"],
                                     "chapterId": unit["chapter_id"], "chapterName": unit["chapter_name"],
                                     "kind": kind, "minutes": minutes, "reason": reason})
            slot["minutes"] += minutes
            return True
        return False

    requested = left_out = 0
    # First sittings in priority order, then revisits at their gaps.
    first_day: dict[tuple[str, str], int] = {}
    for u in units:
        if u["status"] == "mastered":
            continue
        requested += 1
        reason = {"needs_work": "needs the most work", "developing": "still developing",
                  "early": "too little practice to tell", "not_started": "not started"}[u["status"]]
        placed = False
        for i, d in enumerate(body):
            if place(body, i, u, "first", SESSION_MINUTES, reason):
                first_day[(u["subject"], u["chapter_id"])] = i
                placed = True
                break
        if not placed:
            left_out += 1
    for u in units:
        i0 = first_day.get((u["subject"], u["chapter_id"]))
        if i0 is None:
            continue
        at = i0
        for gap in _RULES[u["status"]][1]:
            at += gap
            requested += 1
            if at >= len(body) or not place(body, at, u, "revisit", SESSION_MINUTES, "come back to it"):
                left_out += 1
    # Final days: a quick look at everything, weakest first.
    pool = final or body[-1:]
    for u in units:
        requested += 1
        if not place(pool, 0, u, "final", QUICK_MINUTES, "final look"):
            left_out += 1

    out_days = [slot for slot in (plan[d] for d in days) if slot["sessions"]]
    return {"examDate": exam_date.isoformat(), "today": today.isoformat(), "studyDays": len(days),
            "minutesPerDay": minutes_per_day, "days": out_days,
            "sessions": sum(len(d["sessions"]) for d in out_days), "leftOut": left_out, "units": len(units),
            "assumptions": ASSUMPTIONS,
            "note": ("Some sittings did not fit before the exam; raise the minutes per day or the days per week."
                     if left_out else "Every sitting fits before the exam.")}
