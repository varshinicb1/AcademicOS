"""Co-scholastic grades on the report card (EX-8, India fit).

CBSE and most state boards print, beside the marks, a grade A-E for areas that are not examined:
work education, art education, health and physical education, and discipline. One grade per
student per term per area, saved by the class teacher. The areas are fixed here (a school's own
list is a later change); a grade is never stored for an area not in AREAS, and an empty grade
removes the row. Writes are upserts on the primary key, safe with two instances (AGENTS.md 5.5).
"""
from __future__ import annotations

from datetime import datetime, timezone

AREAS = ("Work education", "Art education", "Health and physical education", "Discipline")
GRADES = ("A", "B", "C", "D", "E")

COSCHOLASTIC_SCHEMA = """
CREATE TABLE IF NOT EXISTS report_card_coscholastic (
    term_id TEXT NOT NULL,
    student_id TEXT NOT NULL,
    area TEXT NOT NULL,
    school_id TEXT NOT NULL,
    grade TEXT NOT NULL,
    written_by TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (term_id, student_id, area)
);
"""


class CoscholasticMixin:
    """Added to OperationsStore."""

    def coscholastic_for(self, term_id: str, student_ids: list[str]) -> dict[str, dict[str, str]]:
        """{student_id: {area: grade}} for the students that have any."""
        if not student_ids:
            return {}
        marks = ",".join("?" * len(student_ids))
        out: dict[str, dict[str, str]] = {}
        for r in self._fetchall(
                f"SELECT student_id, area, grade FROM report_card_coscholastic WHERE term_id=?"
                f" AND student_id IN ({marks})", (term_id, *student_ids)):
            out.setdefault(r["student_id"], {})[r["area"]] = r["grade"]
        return out

    def save_coscholastic(self, *, school_id: str, term_id: str, grades: dict[str, dict[str, str]],
                          written_by: str) -> None:
        """Set each student's grades; an empty grade removes that area. One transaction."""
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._conn_lock:
            for student_id, by_area in grades.items():
                for area, grade in by_area.items():
                    if area not in AREAS or (grade and grade not in GRADES):
                        raise ValueError(f"not a co-scholastic area or grade: {area!r} {grade!r}")
                    if grade:
                        self.conn.execute(
                            "INSERT INTO report_card_coscholastic (term_id, student_id, area, school_id, grade,"
                            " written_by, updated_at) VALUES (?,?,?,?,?,?,?) ON CONFLICT (term_id, student_id, area)"
                            " DO UPDATE SET grade=excluded.grade, written_by=excluded.written_by,"
                            " updated_at=excluded.updated_at",
                            (term_id, student_id, area, school_id, grade, written_by, now))
                    else:
                        self.conn.execute(
                            "DELETE FROM report_card_coscholastic WHERE term_id=? AND student_id=? AND area=?",
                            (term_id, student_id, area))
            self._commit()
