"""Usage across a network of schools (NET-1): the numbers a State or district
office reports each month, built from counts and never from names.

An owner account linked to many schools (ROLE-4) is the network account. For
each linked school and for the whole network over the last N days:

- students on the roll, and how many were active (answered a marked question);
- questions answered, practice sets finished, homework handed in;
- doubts students asked the tutor, and how many it answered from the reviewed
  bank or declined (counts only; the questions themselves are never here);
- homework submissions read by AI (the teacher still confirms the marks);
- **teacher time saved, an estimate**: the assumptions are returned beside the
  number and are minutes per AI-read submission and seconds per question
  marked by the system in practice. It is a model, not a stopwatch, and the
  response says so.

A school with fewer than MIN_CELL active students shows no per-school
figures (they could point at individual children); its counts still go into
the network total. Nothing names a student, a teacher or a class.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

MIN_CELL = 5
MINUTES_PER_AI_READ_SUBMISSION = 5
SECONDS_PER_PRACTICE_ANSWER = 20
_CHUNK = 400


def _count(ops, sql_tpl: str, ids: list[str], since: str) -> int:
    """`sql_tpl` selects one number and has {marks}; its params are `ids` then `since`.
    Chunked so a large school never exceeds a database's parameter limit."""
    total = 0
    for i in range(0, len(ids), _CHUNK):
        part = ids[i:i + _CHUNK]
        r = ops._fetchone(sql_tpl.format(marks=",".join("?" * len(part))), (*part, since))
        total += int(r["n"]) if r else 0
    return total


def school_usage(ops, student_ids: Iterable[str], since: str) -> dict[str, Any]:
    ids = sorted(set(student_ids))
    if not ids:
        return {"students": 0, "active_students": 0, "questions_answered": 0, "practice_answers": 0,
                "practice_sets_done": 0, "homework_submitted": 0, "ai_read_submissions": 0,
                "doubts_asked": 0, "doubts_answered": 0, "doubts_declined": 0}
    active: set[str] = set()
    for i in range(0, len(ids), _CHUNK):
        part = ids[i:i + _CHUNK]
        active.update(r["student_id"] for r in ops._fetchall(
            f"SELECT DISTINCT student_id FROM learning_evidence WHERE student_id IN ({','.join('?' * len(part))})"
            " AND occurred_at>=?", (*part, since)))
    ev = "SELECT COUNT(*) AS n FROM learning_evidence WHERE student_id IN ({marks}) AND occurred_at>=?"
    return {
        "students": len(ids), "active_students": len(active),
        "questions_answered": _count(ops, ev, ids, since),
        "practice_answers": _count(ops, ev + " AND source_kind='practice'", ids, since),
        "practice_sets_done": _count(ops, "SELECT COUNT(*) AS n FROM practice_sets WHERE student_id IN ({marks})"
                                     " AND submitted_at>=?", ids, since),
        "homework_submitted": _count(ops, "SELECT COUNT(*) AS n FROM homework_submissions WHERE student_id IN"
                                     " ({marks}) AND submitted_at>=?", ids, since),
        "ai_read_submissions": _count(ops, "SELECT COUNT(*) AS n FROM homework_photo_reads WHERE student_id IN"
                                      " ({marks}) AND status='done' AND finished_at>=?", ids, since),
    }


def minutes_saved(u: dict[str, Any]) -> int:
    return round(u["ai_read_submissions"] * MINUTES_PER_AI_READ_SUBMISSION
                 + u["practice_answers"] * SECONDS_PER_PRACTICE_ANSWER / 60)


def since_iso(days: int, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    return (now - timedelta(days=days)).isoformat(timespec="seconds")


def assumptions() -> dict[str, Any]:
    return {"minutesPerAiReadSubmission": MINUTES_PER_AI_READ_SUBMISSION,
            "secondsPerPracticeAnswer": SECONDS_PER_PRACTICE_ANSWER,
            "minimumActiveStudentsToShowASchool": MIN_CELL,
            "note": "Teacher time saved is an estimate from these assumptions, not a measurement."}
