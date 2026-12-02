"""The Holistic Progress Card (HPC-1, 2026-12-02): a narrative, observation-based card beside marks.

NCERT's PARAKH describes the Holistic Progress Card as a report that records a child's progress across
competencies from several viewpoints (the teacher, the child, a peer, the family), not only marks. States are
starting to use a digital one (Gujarat, from 2026-27). This module is the card's mechanism. It deliberately
ships NO competency list and no official wording: the competencies, their areas and their descriptors are
the official document's for each stage, and AGENTS.md section 7 says nothing is invented. A school (or the
owner) loads the list for its stage from the official document through `PUT /api/v1/hpc/framework/{stage}`;
until then the card says it has no framework.

Pieces:
- stage: the NEP 5+3+3+4 stage a class is in (`stage_for_grade`).
- competency: a statement under an area (a subject or a domain), for one stage, in the school's order.
- entry: one viewpoint's level on one competency for one child in one term, with an optional note. The
  three levels (`beginner`, `progressing`, `proficient`) are AcademicOS's neutral scale; a school maps its
  own wording onto them. The first of a viewpoint's entries is not locked: it is the latest the author saved.
- reflection: a viewpoint's own words for the term (the child about themselves, the family, the teacher).

Viewpoints: `teacher` and `peer` are written by staff (a peer's view is the teacher recording what the child's
classmates said, never a child rating a named classmate); `self` by the student; `parent` by a linked guardian.
Nothing here ranks or compares children.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

STAGES = ("foundational", "preparatory", "middle", "secondary")
LEVELS = ("beginner", "progressing", "proficient")
PERSPECTIVES = ("teacher", "peer", "self", "parent")
TEXT_MAX = 600
AREA_MAX = 80
COMPETENCY_MAX = 300
MAX_PER_STAGE = 400


def stage_for_grade(grade: int) -> str:
    """Pre-primary (below Class 1) to Class 2: foundational; 3-5: preparatory; 6-8: middle; 9 and up:
    secondary (the NEP 5+3+3+4 structure)."""
    if grade <= 2:
        return "foundational"
    if grade <= 5:
        return "preparatory"
    if grade <= 8:
        return "middle"
    return "secondary"


HPC_SCHEMA = """
CREATE TABLE IF NOT EXISTS hpc_competencies (
    id TEXT PRIMARY KEY,
    school_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    area TEXT NOT NULL,
    competency TEXT NOT NULL,
    position INTEGER NOT NULL,
    updated_by TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_hpc_competencies ON hpc_competencies(school_id, stage, position);
CREATE TABLE IF NOT EXISTS hpc_entries (
    school_id TEXT NOT NULL,
    term_id TEXT NOT NULL,
    student_id TEXT NOT NULL,
    competency_id TEXT NOT NULL,
    perspective TEXT NOT NULL,
    level TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    written_by TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (term_id, student_id, competency_id, perspective)
);
CREATE TABLE IF NOT EXISTS hpc_reflection_notes (
    school_id TEXT NOT NULL,
    term_id TEXT NOT NULL,
    student_id TEXT NOT NULL,
    perspective TEXT NOT NULL,
    body TEXT NOT NULL,
    written_by TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (term_id, student_id, perspective)
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class HpcMixin:
    """Added to OperationsStore."""

    def hpc_competencies(self, school_id: str, stage: Optional[str] = None) -> list[dict]:
        if stage:
            return self._fetchall("SELECT * FROM hpc_competencies WHERE school_id=? AND stage=? ORDER BY position",
                                  (school_id, stage))
        return self._fetchall("SELECT * FROM hpc_competencies WHERE school_id=? ORDER BY stage, position",
                              (school_id,))

    def replace_hpc_framework(self, *, school_id: str, stage: str, items: list[tuple[str, str]], by: str) -> None:
        """Replace a stage's list. A competency that stays (same area and text) keeps its id, so the
        entries already written about it are not orphaned by re-saving the list; one removed takes its
        entries with it."""
        now = _now()
        with self._conn_lock:
            old = {(r["area"], r["competency"]): r["id"] for r in self.conn.execute(
                "SELECT id, area, competency FROM hpc_competencies WHERE school_id=? AND stage=?",
                (school_id, stage)).fetchall()}
            keep = set()
            for pos, (area, text) in enumerate(items):
                cid = old.get((area, text)) or f"hpc_{uuid.uuid4().hex[:12]}"
                keep.add(cid)
                if (area, text) in old:
                    self.conn.execute("UPDATE hpc_competencies SET position=?, updated_by=?, updated_at=? WHERE id=?",
                                      (pos, by, now, cid))
                else:
                    self.conn.execute(
                        "INSERT INTO hpc_competencies (id, school_id, stage, area, competency, position, updated_by,"
                        " updated_at) VALUES (?,?,?,?,?,?,?,?)", (cid, school_id, stage, area, text, pos, by, now))
            for cid in set(old.values()) - keep:
                self.conn.execute("DELETE FROM hpc_entries WHERE school_id=? AND competency_id=?", (school_id, cid))
                self.conn.execute("DELETE FROM hpc_competencies WHERE id=?", (cid,))
        self._commit()

    def save_hpc_entries(self, *, school_id: str, term_id: str, perspective: str, by: str,
                         entries: list[tuple[str, str, str, str]]) -> None:
        """entries: (student_id, competency_id, level, note). An empty level removes the entry. One
        transaction: a batch lands whole or not at all."""
        now = _now()
        with self._conn_lock:
            for sid, cid, level, note in entries:
                if level:
                    self.conn.execute(
                        "INSERT INTO hpc_entries (school_id, term_id, student_id, competency_id, perspective, level,"
                        " note, written_by, updated_at) VALUES (?,?,?,?,?,?,?,?,?)"
                        " ON CONFLICT (term_id, student_id, competency_id, perspective) DO UPDATE SET"
                        " level=excluded.level, note=excluded.note, written_by=excluded.written_by,"
                        " updated_at=excluded.updated_at",
                        (school_id, term_id, sid, cid, perspective, level, note, by, now))
                else:
                    self.conn.execute(
                        "DELETE FROM hpc_entries WHERE term_id=? AND student_id=? AND competency_id=? AND perspective=?",
                        (term_id, sid, cid, perspective))
        self._commit()

    def hpc_entries_for(self, term_id: str, student_ids: list[str]) -> list[dict]:
        if not student_ids:
            return []
        marks = ",".join("?" * len(student_ids))
        return self._fetchall(f"SELECT * FROM hpc_entries WHERE term_id=? AND student_id IN ({marks})",
                              (term_id, *student_ids))

    def save_hpc_reflection(self, *, school_id: str, term_id: str, student_id: str, perspective: str, text: str,
                            by: str) -> None:
        with self._conn_lock:
            if text:
                self.conn.execute(
                    "INSERT INTO hpc_reflection_notes (school_id, term_id, student_id, perspective, body, written_by,"
                    " updated_at) VALUES (?,?,?,?,?,?,?) ON CONFLICT (term_id, student_id, perspective) DO UPDATE SET"
                    " body=excluded.body, written_by=excluded.written_by, updated_at=excluded.updated_at",
                    (school_id, term_id, student_id, perspective, text, by, _now()))
            else:
                self.conn.execute("DELETE FROM hpc_reflection_notes WHERE term_id=? AND student_id=? AND perspective=?",
                                  (term_id, student_id, perspective))
        self._commit()

    def hpc_reflection_notes_for(self, term_id: str, student_ids: list[str]) -> list[dict]:
        if not student_ids:
            return []
        marks = ",".join("?" * len(student_ids))
        return self._fetchall(f"SELECT * FROM hpc_reflection_notes WHERE term_id=? AND student_id IN ({marks})",
                              (term_id, *student_ids))
