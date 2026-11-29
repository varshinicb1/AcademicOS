"""Subtopic sign-off (MS-13) and the examination syllabus lock (MS-9).

Sign-off is the teacher's record of what a class has been taught, per
section and subtopic: not started, in progress, partly done, done, or
deferred with a reason. A write carries a client operation id, claimed with
INSERT ... ON CONFLICT DO NOTHING before anything changes, so a retried tap
or an offline queue replayed twice changes the record once; and it may name
the version it saw, so two teachers (or two tabs) cannot overwrite each
other unseen. Regenerating a plan never touches these rows.

A syllabus lock is the scope an exam may draw on: chapters of one class's
subject, worked out from what was completed (or planned) by a cutoff day,
edited as a draft, then locked. A locked scope never changes: unlocking
needs a reason, keeps the old version, and starts a new draft version.
Papers from a lock use only its chapters (paper_template_routes), and a
chapter is in the paper scope only when every subtopic of it is in scope:
a half-taught chapter is listed as such, never silently widened to the
whole chapter.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

PROGRESS_SCHEMA = """
CREATE TABLE IF NOT EXISTS subtopic_progress (
  school_id        TEXT NOT NULL,
  academic_year_id TEXT NOT NULL,
  section_id       TEXT NOT NULL,
  subtopic_id      TEXT NOT NULL,
  book_id          TEXT NOT NULL,
  status           TEXT NOT NULL,
  periods_used     INTEGER NOT NULL DEFAULT 0,
  taught_on        TEXT,
  reason           TEXT,
  version          INTEGER NOT NULL,
  updated_by       TEXT NOT NULL,
  updated_at       TEXT NOT NULL,
  PRIMARY KEY (section_id, subtopic_id)
);
CREATE INDEX IF NOT EXISTS idx_sp_book ON subtopic_progress(book_id, section_id);
CREATE TABLE IF NOT EXISTS subtopic_progress_ops (
  op_id       TEXT PRIMARY KEY,
  school_id   TEXT NOT NULL,
  section_id  TEXT NOT NULL,
  subtopic_id TEXT NOT NULL,
  created_by  TEXT NOT NULL,
  created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS syllabus_locks (
  id               TEXT PRIMARY KEY,
  lineage_id       TEXT NOT NULL,
  version          INTEGER NOT NULL,
  school_id        TEXT NOT NULL,
  academic_year_id TEXT NOT NULL,
  label            TEXT NOT NULL,
  grade            INTEGER NOT NULL,
  subject_id       TEXT NOT NULL,
  book_id          TEXT NOT NULL,
  section_id       TEXT,
  exam_id          TEXT,
  cutoff_date      TEXT NOT NULL,
  basis            TEXT NOT NULL,
  chapter_ids_json TEXT NOT NULL,
  status           TEXT NOT NULL,
  sha256           TEXT,
  created_by       TEXT NOT NULL,
  created_at       TEXT NOT NULL,
  locked_by        TEXT,
  locked_at        TEXT,
  unlocked_by      TEXT,
  unlocked_at      TEXT,
  unlock_reason    TEXT,
  UNIQUE (lineage_id, version)
);
CREATE INDEX IF NOT EXISTS idx_locks_class ON syllabus_locks(school_id, academic_year_id, grade, subject_id);
"""

NOT_STARTED, IN_PROGRESS, PARTIAL, COMPLETED, DEFERRED = (
    "not_started", "in_progress", "partial", "completed", "deferred")
PROGRESS_STATUSES = (NOT_STARTED, IN_PROGRESS, PARTIAL, COMPLETED, DEFERRED)
DRAFT, LOCKED, SUPERSEDED = "draft", "locked", "superseded"
BASES = ("completed", "planned")


class ProgressConflict(ValueError):
    """The record changed after the version the caller saw."""


class LockError(ValueError):
    """A lock action the lock's state does not allow; the message is for the user."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class SubtopicProgress:
    section_id: str
    subtopic_id: str
    book_id: str
    status: str = NOT_STARTED
    periods_used: int = 0
    taught_on: Optional[str] = None
    reason: Optional[str] = None
    version: int = 0
    updated_by: Optional[str] = None
    updated_at: Optional[str] = None


@dataclass
class SyllabusLock:
    id: str
    lineage_id: str
    version: int
    school_id: str
    academic_year_id: str
    label: str
    grade: int
    subject_id: str
    book_id: str
    section_id: Optional[str]
    exam_id: Optional[str]
    cutoff_date: str
    basis: str
    chapter_ids: list[str]
    status: str
    sha256: Optional[str]
    created_by: str
    created_at: str
    locked_by: Optional[str] = None
    locked_at: Optional[str] = None
    unlocked_by: Optional[str] = None
    unlocked_at: Optional[str] = None
    unlock_reason: Optional[str] = None


def scope_hash(chapter_ids: list[str]) -> str:
    return hashlib.sha256(json.dumps(sorted(chapter_ids)).encode()).hexdigest()


@dataclass
class ChapterState:
    chapter_id: str
    name: str
    subtopics: int
    completed: int
    planned_by_cutoff: int = 0
    started: int = 0          # subtopics begun (in progress, partly done or done) in every section

    @property
    def done(self) -> bool:
        return self.subtopics > 0 and self.completed == self.subtopics


class SyllabusProgressMixin:
    """Added to CurriculumStore."""

    # ---------------- sign-off ----------------

    def subtopic_progress(self, section_id: str, book_id: Optional[str] = None) -> dict[str, SubtopicProgress]:
        sql, params = "SELECT * FROM subtopic_progress WHERE section_id=?", (section_id,)
        if book_id:
            sql, params = sql + " AND book_id=?", params + (book_id,)
        return {r["subtopic_id"]: SubtopicProgress(
            section_id=r["section_id"], subtopic_id=r["subtopic_id"], book_id=r["book_id"], status=r["status"],
            periods_used=int(r["periods_used"]), taught_on=r["taught_on"], reason=r["reason"],
            version=int(r["version"]), updated_by=r["updated_by"], updated_at=r["updated_at"])
            for r in self._fetchall(sql, params)}

    def set_subtopic_progress(self, *, school_id: str, academic_year_id: str, section_id: str, subtopic_id: str,
                              book_id: str, status: str, periods_used: int, taught_on: Optional[str],
                              reason: Optional[str], op_id: str, expected_version: Optional[int],
                              updated_by: str) -> tuple[SubtopicProgress, Optional[SubtopicProgress], bool]:
        """(the record now, the record before or None, applied). `applied`
        is False for a replayed op id: nothing changed and the record is
        returned as it stands."""
        if status not in PROGRESS_STATUSES:
            raise ValueError(f"status must be one of {', '.join(PROGRESS_STATUSES)}")
        if status == DEFERRED and not (reason or "").strip():
            raise ValueError("say why the subtopic is deferred")
        now = _now()
        with self._conn_lock:
            claimed = self.conn.execute(
                "INSERT INTO subtopic_progress_ops (op_id, school_id, section_id, subtopic_id, created_by, created_at) "
                "VALUES (?,?,?,?,?,?) ON CONFLICT (op_id) DO NOTHING",
                (op_id, school_id, section_id, subtopic_id, updated_by, now)).rowcount == 1
            before = self.subtopic_progress(section_id).get(subtopic_id)
            if not claimed:
                return before or SubtopicProgress(section_id, subtopic_id, book_id), before, False
            current = before.version if before else 0
            if expected_version is not None and expected_version != current:
                self.conn.execute("DELETE FROM subtopic_progress_ops WHERE op_id=?", (op_id,))
                self._commit()
                raise ProgressConflict(
                    "this subtopic was updated by someone else after you opened it; reload to see the change")
            if before is None:
                ok = self.conn.execute(
                    "INSERT INTO subtopic_progress (school_id, academic_year_id, section_id, subtopic_id, book_id, "
                    "status, periods_used, taught_on, reason, version, updated_by, updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,1,?,?) ON CONFLICT (section_id, subtopic_id) DO NOTHING",
                    (school_id, academic_year_id, section_id, subtopic_id, book_id, status, periods_used, taught_on,
                     reason, updated_by, now)).rowcount == 1
            else:
                ok = self.conn.execute(
                    "UPDATE subtopic_progress SET status=?, periods_used=?, taught_on=?, reason=?, version=version+1, "
                    "updated_by=?, updated_at=? WHERE section_id=? AND subtopic_id=? AND version=?",
                    (status, periods_used, taught_on, reason, updated_by, now, section_id, subtopic_id,
                     current)).rowcount == 1
            if not ok:
                self.conn.execute("DELETE FROM subtopic_progress_ops WHERE op_id=?", (op_id,))
                self._commit()
                raise ProgressConflict("this subtopic changed while you saved; reload and try again")
            self._commit()
            return self.subtopic_progress(section_id)[subtopic_id], before, True

    def completed_subtopic_ids(self, section_id: str, book_id: str) -> set[str]:
        """Subtopics the class has finished: signed off as done, or (with no
        sign-off) every one of its dated lessons marked completed."""
        progress = self.subtopic_progress(section_id, book_id)
        done = {sid for sid, p in progress.items() if p.status == COMPLETED}
        lessons: dict[str, list[str]] = {}
        for l in self.scheduled_lessons_for_book_all_years(book_id, section_id):
            lessons.setdefault(l.subtopic_id, []).append(l.status)
        for sid, statuses in lessons.items():
            if sid not in progress and statuses and all(s == "completed" for s in statuses):
                done.add(sid)
        return done

    def scheduled_lessons_for_book_all_years(self, book_id: str, section_id: str) -> list:
        from .models import ScheduledLesson
        return [ScheduledLesson(**dict(r)) for r in self._fetchall(
            "SELECT * FROM scheduled_lessons WHERE book_id=? AND section_id=? ORDER BY date", (book_id, section_id))]

    def book_chapters(self, book_id: str) -> list[tuple[object, list[object]]]:
        """[(chapter, [its subtopics in order])] in delivery order."""
        out = []
        for unit in self.units_for_book(book_id):
            for chapter in self.chapters_for_unit(unit.id):
                subs = [s for t in self.topics_for_chapter(chapter.id) for s in self.subtopics_for_topic(t.id)]
                out.append((chapter, subs))
        return out

    def chapter_states(self, book_id: str, section_ids: list[str], *, cutoff: Optional[str] = None,
                       academic_year_id: Optional[str] = None) -> list[ChapterState]:
        """Per chapter: subtopics, those completed in EVERY one of
        `section_ids` (a class-wide exam needs every section to have done
        it), and those every section's dated plan finishes by `cutoff`."""
        done_by = [self.completed_subtopic_ids(s, book_id) for s in section_ids]
        begun = (IN_PROGRESS, PARTIAL, COMPLETED)
        started_by = [done | {sid for sid, p in self.subtopic_progress(s, book_id).items() if p.status in begun}
                      for s, done in zip(section_ids, done_by)]
        planned_by: list[set[str]] = []
        if cutoff and academic_year_id:
            for s in section_ids:
                last: dict[str, str] = {}
                for l in self.scheduled_lessons_for_book(academic_year_id, book_id, s):
                    if l.status != "skipped":
                        last[l.subtopic_id] = max(last.get(l.subtopic_id, ""), l.date)
                planned_by.append({sid for sid, d in last.items() if d <= cutoff})
        out = []
        for chapter, subs in self.book_chapters(book_id):
            ids = {s.id for s in subs}
            completed = set.intersection(*(d & ids for d in done_by)) if done_by else set()
            planned = set.intersection(*(p & ids for p in planned_by)) if planned_by else set()
            started = set.intersection(*(d & ids for d in started_by)) if started_by else set()
            out.append(ChapterState(chapter.id, chapter.name, len(ids), len(completed), len(planned | completed),
                                    started=len(started)))
        return out

    # ---------------- locks ----------------

    def _lock_from_row(self, r: dict) -> SyllabusLock:
        d = dict(r)
        d["chapter_ids"] = json.loads(d.pop("chapter_ids_json"))
        return SyllabusLock(**d)

    def get_syllabus_lock(self, lock_id: str) -> Optional[SyllabusLock]:
        r = self._fetchone("SELECT * FROM syllabus_locks WHERE id=?", (lock_id,))
        return self._lock_from_row(r) if r else None

    def syllabus_locks(self, school_id: str, academic_year_id: str, *, grade: Optional[int] = None,
                       subject_id: Optional[str] = None, status: Optional[str] = None) -> list[SyllabusLock]:
        sql = "SELECT * FROM syllabus_locks WHERE school_id=? AND academic_year_id=?"
        params: tuple = (school_id, academic_year_id)
        for col, val in (("grade", grade), ("subject_id", subject_id), ("status", status)):
            if val is not None:
                sql += f" AND {col}=?"
                params += (val,)
        return [self._lock_from_row(r) for r in self._fetchall(sql + " ORDER BY cutoff_date, label, version", params)]

    def create_syllabus_lock(self, *, school_id: str, academic_year_id: str, label: str, grade: int,
                             subject_id: str, book_id: str, section_id: Optional[str], exam_id: Optional[str],
                             cutoff_date: str, basis: str, chapter_ids: list[str], created_by: str,
                             lineage_id: Optional[str] = None, version: int = 1) -> SyllabusLock:
        from .store import new_id
        if basis not in BASES:
            raise ValueError(f"basis must be one of {', '.join(BASES)}")
        lid = new_id("lock")
        with self._conn_lock:
            self._exec(
                "INSERT INTO syllabus_locks (id, lineage_id, version, school_id, academic_year_id, label, grade, "
                "subject_id, book_id, section_id, exam_id, cutoff_date, basis, chapter_ids_json, status, created_by, "
                "created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (lid, lineage_id or lid, version, school_id, academic_year_id, label, grade, subject_id, book_id,
                 section_id, exam_id, cutoff_date, basis, json.dumps(chapter_ids), DRAFT, created_by, _now()))
            self._commit()
        return self.get_syllabus_lock(lid)

    def edit_syllabus_lock(self, lock_id: str, chapter_ids: list[str]) -> SyllabusLock:
        with self._conn_lock:
            n = self.conn.execute("UPDATE syllabus_locks SET chapter_ids_json=? WHERE id=? AND status=?",
                                  (json.dumps(chapter_ids), lock_id, DRAFT)).rowcount
            self._commit()
        if n != 1:
            raise LockError("only a draft scope can be edited; unlock it first to make a new version")
        return self.get_syllabus_lock(lock_id)

    def lock_syllabus(self, lock_id: str, *, locked_by: str) -> SyllabusLock:
        lock = self.get_syllabus_lock(lock_id)
        if lock is None:
            raise LockError("no such syllabus scope")
        if not lock.chapter_ids:
            raise LockError("the scope has no chapters; add the chapters the exam covers first")
        with self._conn_lock:
            n = self.conn.execute(
                "UPDATE syllabus_locks SET status=?, sha256=?, locked_by=?, locked_at=? WHERE id=? AND status=?",
                (LOCKED, scope_hash(lock.chapter_ids), locked_by, _now(), lock_id, DRAFT)).rowcount
            self._commit()
        if n != 1:
            raise LockError("this scope is not a draft: it is already locked or was replaced")
        return self.get_syllabus_lock(lock_id)

    def unlock_syllabus(self, lock_id: str, *, unlocked_by: str, reason: str) -> SyllabusLock:
        """Supersedes the locked version (kept, with who unlocked it and why)
        and returns a new draft version with the same scope to edit."""
        if not reason.strip():
            raise LockError("say why the locked syllabus is being reopened")
        lock = self.get_syllabus_lock(lock_id)
        if lock is None:
            raise LockError("no such syllabus scope")
        with self._conn_lock:
            n = self.conn.execute(
                "UPDATE syllabus_locks SET status=?, unlocked_by=?, unlocked_at=?, unlock_reason=? "
                "WHERE id=? AND status=?", (SUPERSEDED, unlocked_by, _now(), reason.strip(), lock_id, LOCKED)).rowcount
            self._commit()
        if n != 1:
            raise LockError("only a locked scope can be reopened")
        return self.create_syllabus_lock(
            school_id=lock.school_id, academic_year_id=lock.academic_year_id, label=lock.label, grade=lock.grade,
            subject_id=lock.subject_id, book_id=lock.book_id, section_id=lock.section_id, exam_id=lock.exam_id,
            cutoff_date=lock.cutoff_date, basis=lock.basis, chapter_ids=lock.chapter_ids, created_by=unlocked_by,
            lineage_id=lock.lineage_id, version=lock.version + 1)

    def lock_versions(self, lineage_id: str) -> list[SyllabusLock]:
        return [self._lock_from_row(r) for r in self._fetchall(
            "SELECT * FROM syllabus_locks WHERE lineage_id=? ORDER BY version", (lineage_id,))]


def bank_chapter_slug(chapter) -> Optional[str]:
    """The question bank's id for a school chapter: the syllabus slug the
    curriculum seed stored in its canonical_id (`{book}:chapter:{slug}`,
    store.chapter_for_syllabus_slug). None for a chapter not seeded from the
    syllabus, which the bank cannot match."""
    cid = getattr(chapter, "canonical_id", "") or ""
    return cid.split(":chapter:", 1)[1] if ":chapter:" in cid else None
