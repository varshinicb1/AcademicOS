"""A monthly progress message to each child's parents (PAR-1).

On the first days of a month every parent whose child answered questions in
the month just ended (homework, tests, practice, the AI tutor's practice
sets all land in learning evidence) gets one short message: how many
questions, the average share right, the subject going best and the chapter to
revise next. It goes through the ordinary notification path, so a parent's
own settings decide the channel: in the app, and by SMS or WhatsApp only when
the parent consented and the provider is configured (operations/messaging.py,
which skips and records "not configured" otherwise).

Rules: **off unless `ACOS_PARENT_MONTHLY_SUMMARY=1`**; one message per child
per month (dedupe key); a child with no marked work that month gets none (an
empty report reads as an accusation); nothing is compared with other
children; the text states counts and shares, never a rank or a prediction.
"""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from statistics import mean
from typing import Any, Optional
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
SEND_ON_DAYS = (1, 2, 3)     # a missed day is made up on the next; the dedupe key stops repeats
MIN_FOR_STRONGEST = 3        # answers needed before a subject is called strongest


def enabled() -> bool:
    return os.environ.get("ACOS_PARENT_MONTHLY_SUMMARY", "").strip() in ("1", "true", "yes")


def previous_month(today: date) -> tuple[str, date, date]:
    """("2026-11", first day, last day) of the month before `today`."""
    last = today.replace(day=1) - timedelta(days=1)
    return last.strftime("%Y-%m"), last.replace(day=1), last


def _ist_date(ts: str) -> date:
    d = datetime.fromisoformat(ts)
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(IST).date()


def summarize(rows: list[dict], revise_next: list[dict], first: date, last: date) -> Optional[dict[str, Any]]:
    """The month's facts for one child, or None when no work was marked."""
    inside = [r for r in rows if first <= _ist_date(r["occurred_at"]) <= last]
    if not inside:
        return None
    by_subject: dict[str, list[float]] = {}
    for r in inside:
        by_subject.setdefault(r["subject"], []).append(float(r["outcome"]))
    strongest = None
    ranked = [(mean(v), s) for s, v in by_subject.items() if len(v) >= MIN_FOR_STRONGEST]
    if ranked:
        strongest = max(ranked, key=lambda x: (x[0], x[1]))[1]
    revise = revise_next[0] if revise_next else None
    return {"count": len(inside), "pct": int(100 * mean(float(r["outcome"]) for r in inside) + 0.5),
            "subjects": sorted(by_subject), "strongest": strongest,
            "revise": f"{revise['chapter_name']} ({revise['subject']})" if revise else None}


def words(s: dict[str, Any], language: str) -> str:
    """The message body in English or Hindi, from facts only."""
    if language == "hi":
        out = f"{s['count']} प्रश्न हल किए, औसतन {s['pct']}% सही।"
        if s["strongest"]:
            out += f" सबसे अच्छा विषय: {s['strongest']}।"
        if s["revise"]:
            out += f" अगला दोहराव: {s['revise']}।"
        return out
    out = f"{s['count']} questions answered, {s['pct']}% right on average."
    if s["strongest"]:
        out += f" Going best: {s['strongest']}."
    if s["revise"]:
        out += f" Revise next: {s['revise']}."
    return out


def parent_monthly_summary(ops, cs, users, notify, now: datetime) -> int:
    """The job (automations.JOBS). Returns how many parents were addressed."""
    from . import automations as au
    today = now.astimezone(IST).date()
    if not enabled() or today.day not in SEND_ON_DAYS:
        return 0
    month, first, last = previous_month(today)
    n = 0
    for school in au._schools(cs):
        for year in cs.academic_years_for_school(school):
            for grade in cs.grades_for_year(year.id):
                for section in cs.sections_for_grade(grade.id):
                    for e in cs.enrollments_for_section(section.id):
                        facts = summarize(ops.learning_evidence(e.student_id),
                                          ops.learning_progress(e.student_id)["revise_next"], first, last)
                        if facts is None:
                            continue
                        n += au._tell_parents(
                            ops, users, notify, school, e.student_id, "child_monthly_summary",
                            {"month": month, "detail": words(facts, "en"), "detail_hi": words(facts, "hi")},
                            f"monthly:{e.student_id}:{month}")
    return n
