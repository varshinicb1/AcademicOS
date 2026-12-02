"""Scheduled automations (NTF-2): the reminders and digests nobody has to
remember to send.

Each job has a window on the school's clock (IST) and a period (a day or a
week). A run does every job whose window has opened and whose period has not
been done, so running every five minutes -- or on every inbox poll -- sends
each thing once. Before a job runs, its run claims (job, period) with one
atomic insert, and only the run whose insert went in does the job, so two
instances at once cannot both run it (#143). A job that fails gives its claim
back for the next run to retry. Notifications carry dedupe keys too, so a
retry does not repeat what the failed run already sent.

A job that walks the schools runs once per school (PER_SCHOOL_JOBS): one school's bad record fails
that school alone, is recorded as an error group for the operator (GET /api/v1/ops/errors, Cloud
Error Reporting), and gives the claim back so the next tick retries; the other schools' notices go
out on time.

- homework_due_tomorrow (from 16:00): students who have not submitted
  homework due tomorrow, and their linked parents (child_homework_due).
- homework_overdue (from 09:00): the teacher of each homework that closed
  yesterday with students missing, once per homework.
- substitution_escalation (every run): the principal, when a substitution
  for today or tomorrow has no substitute, or its proposed substitute has not
  accepted within ESCALATE_AFTER_MINUTES.
- teacher_daily_digest (from 18:00): each teacher's periods and duties for
  tomorrow, when they have any.
- principal_weekly_digest (Monday from 07:00): last week's cover and homework.
- marking_due (from 15:00): teachers with submissions waiting over two days
  for their marks (TA-7).
- lessons_unmarked (from 16:00, on a teaching day): each teacher with lessons
  from the last week, today's included, not yet marked taught, partly taught
  or not taught (TA-1). An unmarked lesson never reflows the plan, so a
  forgotten mark leaves the plan and the coverage figures wrong in silence.
- principal_alerts (from 08:00): sections behind plan, lost periods owed over a
  week, homework overdue in bulk, exams within a week without a full roster or
  with a paper not set (no approved question paper) (ADM-3).
- exam_reminders (from 17:00): students with a paper tomorrow (and their linked
  parents, child_exam_tomorrow), and invigilators
  with duties tomorrow, in a published exam (NTF-2, SA-5).
- term_report (from 15:00): on a term's last day, its principal hears the term
  report is ready (NTF-2 end-of-term reports, ADM-4).
- user_digests (every run): each person on a daily digest gets it once their
  chosen time has passed (SA-5).
- homework_photo_reading (every run from 07:00): AI reads the photos of
  written answers on submissions waiting for marks, a few per run, so the
  teacher's marking dialog opens with suggested marks (TA-4; only with a
  Sarvam key, and only for students with parental consent;
  operations/homework_ai.py).
- deliveries (every run): what quiet hours held overnight, and failed sends
  due a retry, go out without waiting for someone to open an inbox (N-8-2).
- retention (from 02:00): deletes what a written retention period says may
  go (R-A7; operations/retention.py).

Triggered by POST /api/v1/automations/run (Cloud Scheduler, with the
operator's cron key) and, throttled, by ordinary traffic.
"""
from __future__ import annotations

import logging
from collections import Counter
from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Optional

from . import retention as _retention

log = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))
ESCALATE_AFTER_MINUTES = 30

AUTOMATIONS_SCHEMA = """
CREATE TABLE IF NOT EXISTS automation_runs (
    job TEXT NOT NULL,
    period_key TEXT NOT NULL,
    ran_at TEXT NOT NULL,
    notified INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (job, period_key)
);
-- What one run did for one school: a job runs for every school at once, and
-- a school's principal is shown only their own school's share (N-9-1).
CREATE TABLE IF NOT EXISTS automation_school_runs (
    job TEXT NOT NULL,
    period_key TEXT NOT NULL,
    school_id TEXT NOT NULL,
    notified INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (job, period_key, school_id)
);
"""


class AutomationsMixin:
    """Added to OperationsStore."""

    # A claim is a row with notified = RUNNING until its job finishes. Two instances (or the
    # scheduler's route and a traffic-driven run) both found a job "not done" and both ran it, so
    # every notice went twice (#143, finding 1). Now each run claims (job, period) atomically before
    # the job runs, and only the one whose insert went in runs it.
    RUNNING = -1
    # A claim older than this whose job never finished (its instance was stopped mid-run) may be
    # taken over, so a killed instance costs one late run rather than the day's notices.
    STALE_CLAIM_MINUTES = 30

    def automation_done(self, job: str, period_key: str) -> bool:
        return self._fetchone("SELECT 1 AS x FROM automation_runs WHERE job=? AND period_key=?",
                              (job, period_key)) is not None

    def claim_automation(self, job: str, period_key: str, now: Optional[datetime] = None) -> Optional[str]:
        """Claim (job, period_key) for this run: the claim's stamp when this caller got it, None when
        another run already has it (finished, or running and not stale). One statement decides, on
        SQLite and Postgres alike (INSERT ... ON CONFLICT DO NOTHING, then a conditional UPDATE for a
        stale claim), and it is committed before the job starts, so another instance sees it."""
        now = now or datetime.now(timezone.utc)
        stamp = now.astimezone(timezone.utc).isoformat(timespec="microseconds")
        stale = (now - timedelta(minutes=self.STALE_CLAIM_MINUTES)).astimezone(timezone.utc).isoformat(
            timespec="microseconds")
        with self._conn_lock:
            cur = self.conn.execute("INSERT INTO automation_runs (job, period_key, ran_at, notified) VALUES (?,?,?,?)"
                                    " ON CONFLICT (job, period_key) DO NOTHING",
                                    (job, period_key, stamp, self.RUNNING))
            got = cur.rowcount == 1
            if not got:
                cur = self.conn.execute("UPDATE automation_runs SET ran_at=? WHERE job=? AND period_key=? "
                                        "AND notified=? AND ran_at<?",
                                        (stamp, job, period_key, self.RUNNING, stale))
                got = cur.rowcount == 1
                if got:
                    log.warning("automation %s %s: taking over a claim older than %d minutes",
                                job, period_key, self.STALE_CLAIM_MINUTES)
            self._commit()
        return stamp if got else None

    def release_automation(self, job: str, period_key: str, stamp: str) -> None:
        """The job failed after claiming: give the claim back, so the next run (five minutes on)
        retries. Only this run's own claim is deleted, never a finished run or another's claim; the
        notices the failed run already made are not repeated, because each carries a dedupe key."""
        with self._conn_lock:
            self.conn.execute("DELETE FROM automation_runs WHERE job=? AND period_key=? AND ran_at=? AND notified=?",
                              (job, period_key, stamp, self.RUNNING))
            self._commit()

    def record_automation(self, job: str, period_key: str, notified: int,
                          per_school: Optional[dict[str, int]] = None) -> None:
        """Mark (job, period_key) done with what it sent: finishes this run's claim, or records a run
        that was never claimed."""
        ran_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self._conn_lock:
            self.conn.execute("INSERT INTO automation_runs (job, period_key, ran_at, notified) VALUES (?,?,?,?)"
                              " ON CONFLICT (job, period_key) DO UPDATE SET ran_at=excluded.ran_at,"
                              " notified=excluded.notified", (job, period_key, ran_at, notified))
            for school_id, n in (per_school or {}).items():
                self.conn.execute("INSERT INTO automation_school_runs (job, period_key, school_id, notified)"
                                  " VALUES (?,?,?,?) ON CONFLICT (job, period_key, school_id)"
                                  " DO UPDATE SET notified=excluded.notified", (job, period_key, school_id, n))
            self._commit()

    def automation_history(self, school_id: str, limit: int = 50) -> list[dict]:
        """The latest runs, with how many notifications each made for this
        school only; the runs themselves are the same for every school."""
        return self._fetchall(
            "SELECT r.job, r.period_key, r.ran_at, COALESCE(s.notified, 0) AS notified "
            "FROM automation_runs r LEFT JOIN automation_school_runs s "
            "ON s.job = r.job AND s.period_key = r.period_key AND s.school_id = ? "
            "ORDER BY r.ran_at DESC LIMIT ?", (school_id, limit))


def _all_schools(cs) -> list[str]:
    return [r["school_id"] for r in cs._fetchall("SELECT DISTINCT school_id FROM academic_years")]


# The one school a per-school job is running for (see _run_due); None outside one.
_ONLY_SCHOOL: ContextVar[Optional[str]] = ContextVar("automation_school", default=None)


def _schools(cs) -> list[str]:
    """The schools a job walks: every school, or only the one its per-school run is for."""
    only = _ONLY_SCHOOL.get()
    return [only] if only is not None else _all_schools(cs)


def _year_on(cs, school_id: str, on: str):
    return next((y for y in cs.academic_years_for_school(school_id) if y.start_date <= on <= y.end_date), None)


def _label(cs, section_id: str) -> str:
    s = cs.get_section(section_id)
    return cs._section_label(s) if s else section_id


def _subject(cs, subject_id: str) -> str:
    s = cs.get_subject(subject_id)
    return s.name if s else subject_id


def _tell_parents(ops, users, notify, school: str, student_id: str, kind: str, params: dict[str, Any],
                  dedupe_key: str) -> int:
    """SA-6: the child's linked parents at this school get their own notice, naming the child, at
    their children page. A student is never sent an SMS or WhatsApp; this copy is the one that may
    be. Returns how many parents were addressed."""
    parents = ops.parents_of([student_id], school_id=school)
    if not parents:
        return 0
    child = users.get(student_id) if users is not None else None
    notify(school_id=school, user_ids=parents, kind=kind,
           params={**params, "student": child.name if child else "Your child"},
           link="/my-children", dedupe_key=dedupe_key)
    return len(parents)


# ---------------- jobs: each returns how many were notified ----------------

def homework_due_tomorrow(ops, cs, users, notify, now: datetime) -> int:
    tomorrow = (now.astimezone(IST).date() + timedelta(days=1)).isoformat()
    n = 0
    for school in _schools(cs):
        for hw in ops.homework_for_school(school, status="published"):
            if hw.due_date != tomorrow:
                continue
            done = {s.student_id for s in ops.submissions_for(hw.id)}
            for sid in hw.section_ids:
                for e in cs.enrollments_for_section(sid):
                    if e.student_id in done:
                        continue
                    notify(school_id=school, user_ids=[e.student_id], kind="homework_due",
                           params={"title": hw.title, "due": "tomorrow", "due_hi": "कल"}, link=f"/my-homework/{hw.id}",
                           dedupe_key=f"hwdue:{hw.id}:{e.student_id}:{tomorrow}")
                    n += 1
                    n += _tell_parents(ops, users, notify, school, e.student_id, "child_homework_due",
                                       {"title": hw.title, "subject": hw.subject_name, "due": tomorrow},
                                       f"hwdue-child:{hw.id}:{e.student_id}:{tomorrow}")
    return n


def homework_overdue(ops, cs, users, notify, now: datetime) -> int:
    today = now.astimezone(IST).date().isoformat()
    n = 0
    for school in _schools(cs):
        for hw in ops.homework_for_school(school, status="published"):
            if hw.due_date >= today:
                continue
            done = {s.student_id for s in ops.submissions_for(hw.id)}
            missing = sum(1 for sid in hw.section_ids for e in cs.enrollments_for_section(sid)
                          if e.student_id not in done)
            if not missing:
                continue
            notify(school_id=school, user_ids=[hw.teacher_id], kind="homework_overdue",
                   params={"title": hw.title, "count": missing, "due": hw.due_date},
                   link=f"/homework/{hw.id}", dedupe_key=f"hwoverdue:{hw.id}")
            n += 1
    return n


def substitution_escalation(ops, cs, users, notify, now: datetime) -> int:
    today = now.astimezone(IST).date()
    horizon = (today + timedelta(days=1)).isoformat()
    cutoff = (now - timedelta(minutes=ESCALATE_AFTER_MINUTES)).isoformat()
    n = 0
    for school in _schools(cs):
        principals = [u.id for u in users.users_for_school(school, role="principal")]
        year = _year_on(cs, school, today.isoformat())
        if not principals or year is None:
            continue
        for s in cs.substitutions_between(year.id, today.isoformat(), horizon):
            stuck = s.status == "open" or (s.status in ("proposed", "declined") and s.updated_at <= cutoff)
            if not stuck:
                continue
            unfilled = s.status in ("open", "declined")
            what = "has no substitute" if unfilled else "is not accepted yet"
            label, subject = _label(cs, s.section_id), _subject(cs, s.subject_id)
            notify(school_id=school, user_ids=principals, kind="principal_alert",
                   params={"title": f"Cover needed: {label} period {s.period}",
                           "body": f"{subject} on {s.date} {what}.",
                           "title_hi": f"स्थानापन्न चाहिए: {label} पीरियड {s.period}",
                           "body_hi": (f"{s.date} को {subject} के लिए कोई स्थानापन्न नहीं है।" if unfilled
                                       else f"{s.date} को {subject} का स्थानापन्न अभी तक स्वीकार नहीं हुआ है।")},
                   link=f"/cover?date={s.date}", dedupe_key=f"subesc:{s.id}:{s.status}")
            n += 1
    return n


AUTO_ACTOR = "auto:school-rule"


def _audit_auto(action: str, school_id: str, details: dict) -> None:
    """An action the school's rule took is audited like the principal's,
    with the rule as the actor (ROLE-3)."""
    from ..assessment.audit_log import get_audit_log
    from ..curriculum import routes as cr
    get_audit_log(cr._cfg.data_root).append(action, actor=AUTO_ACTOR, details={"schoolId": school_id, **details})


def substitution_timeout(ops, cs, users, notify, now: datetime) -> int:
    """SCH-6, through the school day: where the school's rule sets a time to
    answer (staff_policy.substitute_answer_minutes), a proposed substitute
    who has not answered in it is passed over for the next candidate, who is
    asked, and the silent teacher is told. With nobody left the period waits
    as declined, and substitution_escalation tells the principal."""
    today = now.astimezone(IST).date()
    horizon = (today + timedelta(days=1)).isoformat()
    n = 0
    for school in _schools(cs):
        minutes = cs.staff_policy(school).substitute_answer_minutes
        year = _year_on(cs, school, today.isoformat())
        if not minutes or year is None:
            continue
        cutoff = (now - timedelta(minutes=minutes)).astimezone(timezone.utc).isoformat()
        for s in cs.substitutions_between(year.id, today.isoformat(), horizon):
            if s.status != "proposed" or not s.substitute_id or s.updated_at > cutoff:
                continue
            after = cs.pass_unanswered(s.id, answered_before=cutoff)
            if after is None:
                continue
            _audit_auto("substitution_passed", school, {"substitutionId": s.id, "from": s.substitute_id,
                                                         "to": after.substitute_id, "minutes": minutes})
            label, subject = _label(cs, s.section_id), _subject(cs, s.subject_id)
            notify(school_id=school, user_ids=[s.substitute_id], kind="substitution_passed",
                   params={"section": label, "period": s.period, "date": s.date, "subject": subject,
                           "minutes": minutes},
                   link=f"/my-day?date={s.date}", dedupe_key=f"subpass:{s.id}:{s.substitute_id}")
            n += 1
            if after.status == "proposed" and after.substitute_id:
                notify(school_id=school, user_ids=[after.substitute_id], kind="substitution_proposed",
                       params={"section": label, "period": s.period, "date": s.date, "subject": subject},
                       link=f"/my-day?date={s.date}", dedupe_key=f"sub:{s.id}:{after.substitute_id}")
                n += 1
    return n


def auto_compensate(ops, cs, users, notify, now: datetime) -> int:
    """SCH-7, each afternoon: where the school's rule says so
    (staff_policy.auto_compensate), every owed lost period is booked into
    the section's first free period with its subject teacher free (the same
    slots the principal is offered), and the plan reflows. The teacher hears
    of each make-up period; the principal gets one line for the day,
    naming any period with no free slot in three weeks."""
    from ..curriculum.cover import CoverError
    today = now.astimezone(IST).date().isoformat()
    n = 0
    for school in _schools(cs):
        if not cs.staff_policy(school).auto_compensate:
            continue
        year = _year_on(cs, school, today)
        if year is None:
            continue
        booked: list[str] = []
        unbooked = 0
        for lp in sorted(cs.lost_periods_for_year(year.id, "owed"), key=lambda l: (l.date, l.period)):
            options = cs.compensation_options(lp.id, today=today, limit=1)
            if not options:
                unbooked += 1
                continue
            on, period = options[0]
            try:
                cs.compensate(lp.id, on=on, period=period, today=today)
            except CoverError:
                continue                       # settled meanwhile, by the principal or another run
            _audit_auto("lost_period_compensated", school, {"lostPeriodId": lp.id, "before": "owed",
                                                             "after": {"date": on, "period": period}})
            label, subject = _label(cs, lp.section_id), _subject(cs, lp.subject_id)
            booked.append(f"{label} {subject} on {on}")
            alloc = cs.allocation_for(lp.section_id, lp.subject_id)
            if alloc and alloc.teacher_id:
                notify(school_id=school, user_ids=[alloc.teacher_id], kind="makeup_scheduled",
                       params={"section": label, "subject": subject, "date": on, "period": period,
                               "lost_date": lp.date},
                       link=f"/my-day?date={on}", dedupe_key=f"makeup:{lp.id}")
                n += 1
        if not booked and not unbooked:
            continue
        principals = [u.id for u in users.users_for_school(school, role="principal")]
        shown = ", ".join(booked[:5]) + (f" and {len(booked) - 5} more" if len(booked) > 5 else "")
        notify(school_id=school, user_ids=principals, kind="makeups_booked",
               params={"count": len(booked),
                       "booked": f"Booked: {shown}. " if booked else "",
                       "booked_hi": f"तय: {shown}। " if booked else "",
                       "unbooked": (f"{unbooked} lost periods have no free slot in three weeks; "
                                    "choose a swap or waive them." if unbooked else ""),
                       "unbooked_hi": (f"{unbooked} छूटे पीरियड के लिए तीन सप्ताह में कोई खाली पीरियड नहीं; "
                                       "अदला-बदली चुनें या छोड़ दें।" if unbooked else "")},
               link="/school/cover", dedupe_key=f"makeups:{school}:{today}")
        n += len(principals)
    return n


def staff_check_in(ops, cs, users, notify, now: datetime) -> int:
    """09:00 on a school day (staff_policy.py, check_in_reminder): a teacher
    who has not checked in and is not on leave is reminded, and the principal
    hears who they are, once. Nobody is marked absent by the machine: the
    register is the principal's."""
    from ..curriculum import calendar as calendar_mod
    today = now.astimezone(IST).date().isoformat()
    n = 0
    for school in _schools(cs):
        if not cs.staff_policy(school).check_in_reminder:
            continue
        year = _year_on(cs, school, today)
        if year is None:
            continue
        try:
            if today not in set(calendar_mod.school_days(cs, year.id).dates):
                continue                       # a weekly off, a holiday or a closure
        except ValueError:
            continue                           # no calendar yet: no school day to expect anyone on
        marks = cs.attendance_for_date(school, today)
        missing = []
        for u in users.users_for_school(school, role="teacher"):
            if u.id in marks:
                continue
            if any(l.status == "approved" and l.start_date <= today <= l.end_date for l in cs.leave_for_teacher(u.id)):
                continue
            missing.append(u)
        if not missing:
            continue
        for u in missing:
            notify(school_id=school, user_ids=[u.id], kind="check_in_reminder", params={},
                   link="/school/my-day", dedupe_key=f"checkin:{u.id}:{today}")
            n += 1
        principals = [u.id for u in users.users_for_school(school, role="principal")]
        names = sorted(u.name for u in missing)
        shown = ", ".join(names[:6]) + (f" and {len(names) - 6} more" if len(names) > 6 else "")
        notify(school_id=school, user_ids=principals, kind="staff_not_checked_in",
               params={"count": f"{len(missing)} teacher{'s' if len(missing) != 1 else ''}", "names": shown},
               link="/school/cover", dedupe_key=f"notcheckedin:{school}:{today}")
        n += len(principals)
    return n


def attendance_not_taken(ops, cs, users, notify, now: datetime) -> int:
    """ATT-1, 11:00 on a school day: each section with students and no
    register yet -- its class teacher is reminded, and the principal hears
    once which classes have none. A section with no class teacher is named
    to the principal only."""
    from ..curriculum import calendar as calendar_mod
    today = now.astimezone(IST).date().isoformat()
    n = 0
    for school in _schools(cs):
        year = _year_on(cs, school, today)
        if year is None:
            continue
        try:
            if today not in set(calendar_mod.school_days(cs, year.id).dates):
                continue                       # a weekly off, a holiday or a closure
        except ValueError:
            continue                           # no calendar yet
        taken = ops.sections_with_attendance(school, today)
        missing = [s for s in cs.sections_for_year(year.id)
                   if s.id not in taken and cs.enrollments_for_section(s.id)]
        if not missing:
            continue
        for s in missing:
            if s.class_teacher_id:
                notify(school_id=school, user_ids=[s.class_teacher_id], kind="register_not_taken",
                       params={"section": cs._section_label(s)}, link="/school/attendance",
                       dedupe_key=f"register:{s.id}:{today}")
                n += 1
        principals = [u.id for u in users.users_for_school(school, role="principal")]
        labels = [cs._section_label(s) for s in missing]
        shown = ", ".join(labels[:8]) + (f" and {len(labels) - 8} more" if len(labels) > 8 else "")
        orphans = sum(1 for s in missing if not s.class_teacher_id)
        note, note_hi = (("Their class teachers have been reminded.", "उनके कक्षा-अध्यापकों को याद दिलाया गया है।")
                         if not orphans else
                         (f"{orphans} of them have no class teacher, so nobody was reminded; take it or name one.",
                          f"इनमें से {orphans} का कोई कक्षा-अध्यापक नहीं है; उपस्थिति दर्ज करें या अध्यापक तय करें।"))
        notify(school_id=school, user_ids=principals, kind="registers_missing",
               params={"count": len(labels), "sections": shown, "note": note, "note_hi": note_hi,
                       "sections_hi": ", ".join(labels[:8]) + (f" और {len(labels) - 8}" if len(labels) > 8 else "")},
               link="/school/attendance", dedupe_key=f"registers:{school}:{today}")
        n += len(principals)
    return n


FEE_REMIND_DAYS = 3          # parents hear of a fee this many days before it is due


def fee_reminders(ops, cs, users, notify, now: datetime) -> int:
    """FEE-1, 10:00 each day: the parents of a student with a balance on a
    fee due in FEE_REMIND_DAYS days hear it is coming, and once it is a day
    overdue, that it is overdue. One notice per student, fee and kind
    (the dedupe key), so a fee paid in between is never chased."""
    from .fees import statement
    from .fee_routes import rupees
    today = now.astimezone(IST).date()
    soon = (today + timedelta(days=FEE_REMIND_DAYS)).isoformat()
    yesterday = (today - timedelta(days=1)).isoformat()
    n = 0
    for school in _schools(cs):
        year = _year_on(cs, school, today.isoformat())
        if year is None:
            continue
        grades = {g.id: g.number for g in cs.grades_for_year(year.id)}
        book = ops.head_book(school, year.id)
        for s in cs.sections_for_year(year.id):
            for e in cs.enrollments_for_section(s.id):
                heads = [h for h in book.for_student(grades.get(s.grade_id), e.student_id)
                         if h["due_date"] in (soon, yesterday)]
                if not heads:
                    continue
                st = statement(heads, ops.payments_of(school, e.student_id),
                               ops.concessions_of(school, e.student_id), today.isoformat())
                owing = [r for r in st["rows"] if r["balance_paise"] > 0]
                if not owing:
                    continue
                parents = ops.parents_of([e.student_id], school_id=school)
                if not parents:
                    continue
                u = users.get(e.student_id)
                for r in owing:
                    h = r["head"]
                    kind = "fee_due_soon" if h["due_date"] == soon else "fee_overdue"
                    notify(school_id=school, user_ids=parents, kind=kind,
                           params={"student": u.name if u else "", "fee": h["name"],
                                   "amount": rupees(r["balance_paise"]), "date": h["due_date"]},
                           link="/my-children", dedupe_key=f"{kind}:{e.student_id}:{h['id']}")
                    n += len(parents)
    return n


def teacher_daily_digest(ops, cs, users, notify, now: datetime) -> int:
    tomorrow = (now.astimezone(IST).date() + timedelta(days=1)).isoformat()
    n = 0
    for school in _schools(cs):
        year = _year_on(cs, school, tomorrow)
        if year is None:
            continue
        for u in users.users_for_school(school, role="teacher"):
            rows = [r for r in cs.day_view(year.id, tomorrow, teacher_id=u.id) if r["kind"] != "away"]
            if not rows:
                continue
            kinds = Counter(r["kind"] for r in rows)
            duties = kinds["substitute"] + kinds["supervised"] + kinds["combined"]
            first = min(rows, key=lambda r: r["period"])
            notify(school_id=school, user_ids=[u.id], kind="daily_digest",
                   params={"periods": len(rows) - duties, "duties": duties,
                           "first": f"period {first['period']}, {_label(cs, first['sectionId'])} "
                                    f"{_subject(cs, first['subjectId'])}",
                           "first_hi": f"पीरियड {first['period']}, {_label(cs, first['sectionId'])} "
                                       f"{_subject(cs, first['subjectId'])}"},
                   link=f"/my-day?date={tomorrow}", dedupe_key=f"digest:{u.id}:{tomorrow}")
            n += 1
    return n


PERIOD_NOTICE_MINUTES = 10


def period_starting(ops, cs, users, notify, now: datetime) -> int:
    """Each teacher is told of a period (their own or a cover) starting in
    the next ten minutes, once per period. Automations run every few minutes
    on the school day's traffic (routes._maybe_run_automations)."""
    local = now.astimezone(IST)
    today = local.date().isoformat()
    soon = (local + timedelta(minutes=PERIOD_NOTICE_MINUTES)).strftime("%H:%M")
    at = local.strftime("%H:%M")
    n = 0
    for school in _schools(cs):
        year = _year_on(cs, school, today)
        if year is None:
            continue
        for r in cs.day_view(year.id, today):
            teacher = r.get("teacherId")
            if not teacher or r["kind"] in ("away", "lost", "uncovered", "combined"):
                continue
            section = cs.get_section(r["sectionId"])
            bell = cs.bell_for_section(section) if section else None
            start = next((sl.start for sl in (bell.slots if bell else [])
                          if sl.kind == "teaching" and sl.period == r["period"]), None)
            if start is None or not (at <= start <= soon):
                continue
            room = cs.get_room(r["roomId"]) if r.get("roomId") else None
            notify(school_id=school, user_ids=[teacher], kind="period_starting",
                   params={"period": r["period"], "start": start, "section": _label(cs, r["sectionId"]),
                           "subject": _subject(cs, r["subjectId"]),
                           "room": f", {room.name}" if room else ""},
                   link=f"/my-day?date={today}", dedupe_key=f"period:{teacher}:{today}:{r['period']}")
            n += 1
    return n


def principal_weekly_digest(ops, cs, users, notify, now: datetime) -> int:
    today = now.astimezone(IST).date()
    last_monday = today - timedelta(days=today.weekday() + 7)
    last_sunday = last_monday + timedelta(days=6)
    n = 0
    for school in _schools(cs):
        principals = [u.id for u in users.users_for_school(school, role="principal")]
        year = _year_on(cs, school, last_sunday.isoformat()) or _year_on(cs, school, today.isoformat())
        if not principals or year is None:
            continue
        cover = cs.cover_summary(year.id, last_monday.isoformat(), last_sunday.isoformat())
        set_ = [hw for hw in ops.homework_for_school(school)
                if hw.published_at and last_monday.isoformat() <= hw.published_at[:10] <= last_sunday.isoformat()]
        notify(school_id=school, user_ids=principals, kind="weekly_digest",
               params={"week": last_monday.isoformat(), "substitutions": cover["substitutionsRequested"],
                       "unfilled": cover["unfilled"], "lost": cover["lost"], "homework": len(set_)},
               link="/dashboard", dedupe_key=f"weekly:{school}:{last_monday.isoformat()}")
        n += 1
    return n


MARKING_AFTER_DAYS = 2      # submissions waiting this long remind their teacher


def marking_due(ops, cs, users, notify, now: datetime) -> int:
    """TA-7, once an afternoon: each teacher with homework submissions
    waiting over MARKING_AFTER_DAYS days for their marks hears how many."""
    cutoff = (now - timedelta(days=MARKING_AFTER_DAYS)).isoformat()
    today = now.astimezone(IST).date().isoformat()
    n = 0
    for school in _schools(cs):
        waiting: dict[str, list[tuple[str, str]]] = {}
        for hw in ops.homework_for_school(school):
            if hw.status == "draft":
                continue
            for sub in ops.submissions_for(hw.id):
                if sub.status == "submitted" and sub.submitted_at <= cutoff:
                    waiting.setdefault(hw.teacher_id, []).append((sub.submitted_at, hw.title))
        for teacher, items in waiting.items():
            items.sort()
            notify(school_id=school, user_ids=[teacher], kind="marking_due",
                   params={"count": len(items), "days": MARKING_AFTER_DAYS, "title": items[0][1]},
                   link="/homework", dedupe_key=f"marking:{teacher}:{today}")
            n += 1
    return n


UNMARKED_LOOKBACK_DAYS = 7  # lessons this many days back still count as "to mark"


def _lesson_owner(cs, lesson, subject_of_book: dict) -> Optional[str]:
    """Who marks a section's lesson: its allocated teacher, or, for the dates
    of their approved leave, the temporary replacement (as
    curriculum.routes._teaches_lesson decides). None where nobody does: a
    school-wide plan (no section), no allocation, or leave with no
    replacement -- nobody is nudged for a class nobody taught."""
    if lesson.section_id is None:
        return None
    if lesson.book_id not in subject_of_book:
        book = cs.get_book(lesson.book_id)
        subject_of_book[lesson.book_id] = book.subject_id if book else None
    subject_id = subject_of_book[lesson.book_id]
    alloc = cs.allocation_for(lesson.section_id, subject_id) if subject_id else None
    if alloc is None or not alloc.teacher_id:
        return None
    for leave in cs.leave_for_teacher(alloc.teacher_id):
        if leave.status == "approved" and leave.start_date <= lesson.date <= leave.end_date:
            return leave.replacement_id or None
    return alloc.teacher_id


def lessons_unmarked(ops, cs, users, notify, now: datetime) -> int:
    """TA-1, once a teaching day's afternoon: each teacher hears how many of
    their lessons from the last UNMARKED_LOOKBACK_DAYS days, today's
    included, are still unmarked, and the oldest. Only on a day the school's
    plans teach (some lesson is dated today), so a Sunday or a holiday sends
    nothing. My day lists them, to mark in one tap."""
    today = now.astimezone(IST).date()
    since = (today - timedelta(days=UNMARKED_LOOKBACK_DAYS)).isoformat()
    n = 0
    for school in _schools(cs):
        lessons = cs.scheduled_lessons_for_date_range(school, since, today.isoformat())
        if not any(l.date == today.isoformat() for l in lessons):
            continue
        subject_of_book: dict = {}
        waiting: dict[str, list] = {}
        for l in lessons:
            if l.status != "scheduled":
                continue
            owner = _lesson_owner(cs, l, subject_of_book)
            if owner:
                waiting.setdefault(owner, []).append(l)
        for teacher, items in waiting.items():
            oldest = min(items, key=lambda l: l.date)
            notify(school_id=school, user_ids=[teacher], kind="lessons_unmarked",
                   params={"count": len(items), "oldest": oldest.date,
                           "section": _label(cs, oldest.section_id)},
                   link="/school/my-day", dedupe_key=f"unmarked:{teacher}:{today.isoformat()}")
            n += 1
    return n


BEHIND_LESSONS = 5          # a section this many lessons behind its plan is "falling behind"
OWED_AFTER_DAYS = 7         # a lost period owed this long is flagged
# A generated question paper the principal has approved, or one already past
# approval (schemas.AssessmentStatus); "archived" is not a paper in use.
APPROVED_PAPER = frozenset({"principalApproved", "printed", "conducted", "scanning", "scanned", "evaluating",
                            "evaluated", "teacherReviewed", "reportsGenerated", "remediationSent"})


def _papers_not_set(ops, cs, ex: dict, papers: list[dict], today: str) -> Optional[list[tuple[int, str]]]:
    """N-67-9: the datesheet papers from today on with no approved question
    paper, as (class, subject). An exam paper row carries no link to a
    generated paper, so one is matched on what both record: the school, the
    class, the subject (without case, as paper_timing does), and when it was
    made (its scheduled date if set, else its creation) -- after the previous
    sitting of that class and subject in any of the school's exams (else from
    the start of the exam's year) and no later than this sitting. None when
    the question papers cannot be read, so nothing is claimed either way."""
    from ..assessment import routes as ar
    if ar._store is None:
        return None
    try:
        approved = [a for a in ar._store.list_by_school(ex["school_id"]) if a.status in APPROVED_PAPER]
    except Exception:  # noqa: BLE001 - an alert line is not worth failing the morning's alerts
        log.warning("could not read the question papers of %s", ex["school_id"], exc_info=True)
        return None
    sittings: dict[tuple[int, str], list[str]] = {}
    for other in ops.exams_for_school(ex["school_id"]):
        for p in ops.exam_papers(other["id"]):
            sittings.setdefault((p["grade"], p["subject_id"]), []).append(p["date"])
    year = cs.get_academic_year(ex["academic_year_id"])

    def made(a) -> str:
        at = a.scheduled_at or a.created_at
        return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(IST).date().isoformat()

    missing = []
    for p in papers:
        if p["date"] < today:
            continue
        earlier = [d for d in sittings.get((p["grade"], p["subject_id"]), []) if d < p["date"]]
        subject = p["subject_name"].strip().casefold()
        if not any(a.grade == p["grade"] and a.subject.strip().casefold() == subject
                   and (made(a) > max(earlier) if earlier else made(a) >= (year.start_date if year else ""))
                   and made(a) <= p["date"] for a in approved):
            missing.append((p["grade"], p["subject_name"]))
    return sorted(set(missing))


def principal_alerts(ops, cs, users, notify, now: datetime) -> int:
    """ADM-3, once a morning: what needs the principal today, in one
    message -- sections falling behind their plan, lost periods not made up,
    homework overdue in bulk, exams within a week without a full roster or
    with a paper that has no approved question paper (_papers_not_set).
    Nothing to report sends nothing."""
    today = now.astimezone(IST).date()
    n = 0
    for school in _schools(cs):
        principals = [u.id for u in users.users_for_school(school, role="principal")]
        year = _year_on(cs, school, today.isoformat())
        if not principals or year is None:
            continue
        lines = []
        delayed = cs.get_delayed_topics(school_id=school, academic_year_id=year.id, as_of_date=today.isoformat())
        behind: dict[str, int] = {}
        for lesson in delayed["delayed_lessons"]:
            if lesson.get("section_id"):
                behind[lesson["section_id"]] = behind.get(lesson["section_id"], 0) + 1
        for sid, count in sorted(behind.items(), key=lambda kv: -kv[1]):
            if count >= BEHIND_LESSONS:
                lines.append((f"{_label(cs, sid)} is {count} lessons behind its plan",
                              f"{_label(cs, sid)} अपनी योजना से {count} पाठ पीछे है"))
        cutoff = (today - timedelta(days=OWED_AFTER_DAYS)).isoformat()
        owed = [l for l in cs.lost_periods_for_year(year.id, "owed") if l.date <= cutoff]
        if owed:
            lines.append((f"{len(owed)} lost periods not made up for over a week",
                          f"{len(owed)} छूटे पीरियड एक सप्ताह से अधिक समय से पूरे नहीं हुए"))
        bulk = 0
        for hw in ops.homework_for_school(school, status="published"):
            if hw.due_date >= today.isoformat():
                continue
            roster = sum(len(cs.enrollments_for_section(sid)) for sid in hw.section_ids)
            handed = len(ops.submissions_for(hw.id))
            if roster and handed < roster / 2:
                bulk += 1
        if bulk:
            lines.append((f"{bulk} homework past due with fewer than half handed in",
                          f"{bulk} गृहकार्य की अंतिम तिथि बीत गई और आधे से कम जमा हुए"))
        soon = (today + timedelta(days=7)).isoformat()
        for ex in ops.exams_for_school(school):
            if not (today.isoformat() <= ex["start_date"] <= soon):
                continue
            papers = ops.exam_papers(ex["id"])
            empty = sum(1 for r in ops.roster(ex["id"]) if not r["teacher_id"])
            if not papers:
                lines.append((f"{ex['name']} starts {ex['start_date']} with no datesheet",
                              f"{ex['name']} {ex['start_date']} से शुरू है, पर डेटशीट नहीं बनी"))
            elif empty or ex["status"] != "published":
                lines.append((f"{ex['name']} starts {ex['start_date']}: "
                              + (f"{empty} rooms without an invigilator" if empty else "not published yet"),
                              f"{ex['name']} {ex['start_date']} से शुरू है: "
                              + (f"{empty} कक्षों में निरीक्षक नहीं" if empty else "अभी प्रकाशित नहीं")))
            unset = _papers_not_set(ops, cs, ex, papers, today.isoformat()) if papers else None
            if unset:
                more = len(unset) - 5
                en = [f"class {g} {s}" for g, s in unset[:5]] + ([f"{more} more"] if more > 0 else [])
                hi = [f"कक्षा {g} {s}" for g, s in unset[:5]] + ([f"{more} और"] if more > 0 else [])
                lines.append((f"{ex['name']} starts {ex['start_date']}: no approved question paper for "
                              + ", ".join(en),
                              f"{ex['name']} {ex['start_date']} से शुरू है: " + ", ".join(hi)
                              + " का स्वीकृत प्रश्नपत्र नहीं"))
        if today.weekday() == 0:               # ATT-1: once a week is enough for a year-long share
            from .attendance_report import ATTENDANCE_FLOOR, below_floor
            low = below_floor(ops, cs, school, year.start_date, today.isoformat())
            if low:
                lines.append((f"{len(low)} students below {ATTENDANCE_FLOOR:g}% attendance this year",
                              f"{len(low)} विद्यार्थियों की इस वर्ष उपस्थिति {ATTENDANCE_FLOOR:g}% से कम है"))
        if today.weekday() == 0:               # FEE-1: the week's overdue fees, once a week
            from .fee_routes import rupees
            from .fees_report import school_dues
            _, dues = school_dues(ops, cs, school, today.isoformat())
            late = [d for d in dues if d["overdue"] > 0]
            if late:
                owed = rupees(sum(d["overdue"] for d in late))
                lines.append((f"{owed} in fees overdue from {len(late)} students",
                              f"{len(late)} विद्यार्थियों का {owed} शुल्क बकाया है"))
        if not lines:
            continue
        notify(school_id=school, user_ids=principals, kind="principal_alert",
               params={"title": f"Needs attention today ({len(lines)})",
                       "body": "; ".join(en for en, _ in lines) + ".",
                       "title_hi": f"आज ध्यान दें ({len(lines)})", "body_hi": "; ".join(hi for _, hi in lines) + "।"},
               link="/dashboard", dedupe_key=f"alerts:{school}:{today.isoformat()}")
        n += 1
    return n


def exam_reminders(ops, cs, users, notify, now: datetime) -> int:
    """The evening before: each student of a class sitting a paper tomorrow,
    and each invigilator with duties tomorrow, in a published exam."""
    tomorrow = (now.astimezone(IST).date() + timedelta(days=1)).isoformat()
    n = 0
    for school in _schools(cs):
        for ex in ops.exams_for_school(school):
            if ex["status"] != "published" or not (ex["start_date"] <= tomorrow <= ex["end_date"]):
                continue
            papers = [p for p in ops.exam_papers(ex["id"]) if p["date"] == tomorrow]
            if not papers:
                continue
            grade_ids = {g.number: g.id for g in cs.grades_for_year(ex["academic_year_id"])}
            for p in papers:
                students = [e.student_id for sec in (cs.sections_for_grade(grade_ids[p["grade"]])
                                                     if p["grade"] in grade_ids else [])
                            for e in cs.enrollments_for_section(sec.id)]
                if not students:
                    continue
                params = {"exam": ex["name"], "subject": p["subject_name"], "start": p["start_time"],
                          "end": p["end_time"]}
                notify(school_id=school, user_ids=students, kind="exam_reminder", params=params,
                       link="/my-exams", dedupe_key=f"examrem:{p['id']}")
                n += len(students)
                for sid in students:
                    n += _tell_parents(ops, users, notify, school, sid, "child_exam_tomorrow", params,
                                       f"examrem-child:{p['id']}:{sid}")
            duties: dict[str, list[dict]] = {}
            for r in ops.roster(ex["id"]):
                if r["date"] == tomorrow and r["teacher_id"]:
                    duties.setdefault(r["teacher_id"], []).append(r)
            for teacher, rows in duties.items():
                first = min(rows, key=lambda r: r["start_time"])
                where = f"{_label(cs, first['section_id'])} {first['subject_name']}"
                notify(school_id=school, user_ids=[teacher], kind="duty_reminder",
                       params={"exam": ex["name"], "count": len(rows), "first": f"{where} at {first['start_time']}",
                               "first_hi": f"{where}, {first['start_time']} बजे"},
                       link="/my-exams", dedupe_key=f"dutyrem:{ex['id']}:{teacher}:{tomorrow}")
                n += 1
    return n


def term_report(ops, cs, users, notify, now: datetime) -> int:
    """On a term's last day, its school's principals hear the term report is
    ready (the report itself is built when opened, so it is never stale)."""
    today = now.astimezone(IST).date().isoformat()
    n = 0
    for school in _schools(cs):
        term = cs.term_for_date(school, today)
        if term is None or term.end_date != today:
            continue
        principals = [u.id for u in users.users_for_school(school, role="principal")]
        notify(school_id=school, user_ids=principals, kind="term_report_ready",
               params={"term": term.name, "end": term.end_date}, link="/school/term-report",
               dedupe_key=f"termreport:{term.id}")
        n += 1
    return n


def user_digests(ops, cs, users, notify, now: datetime) -> int:
    return ops.send_digests(now)


def deliveries(ops, cs, users, notify, now: datetime) -> int:
    return ops.deliver_due(now=now)


def _homework_photo_reading(ops, cs, users, notify, now: datetime) -> int:
    from .homework_ai import homework_photo_reading
    return homework_photo_reading(ops, cs, users, notify, now)


def _parent_monthly_summary(ops, cs, users, notify, now: datetime) -> int:
    from .parent_summary import parent_monthly_summary
    return parent_monthly_summary(ops, cs, users, notify, now)


# (job, opens at IST hour, period: "day" | "week" | "run", weekday or None, function)
JOBS: list[tuple[str, int, str, Optional[int], Callable[..., int]]] = [
    ("homework_due_tomorrow", 16, "day", None, homework_due_tomorrow),
    ("homework_overdue", 9, "day", None, homework_overdue),
    ("substitution_timeout", 7, "run", None, substitution_timeout),
    ("substitution_escalation", 7, "run", None, substitution_escalation),
    ("auto_compensate", 16, "day", None, auto_compensate),
    ("teacher_daily_digest", 18, "day", None, teacher_daily_digest),
    ("principal_weekly_digest", 7, "week", 0, principal_weekly_digest),
    ("principal_alerts", 8, "day", None, principal_alerts),
    ("staff_check_in", 9, "day", None, staff_check_in),
    ("attendance_not_taken", 11, "day", None, attendance_not_taken),
    ("fee_reminders", 10, "day", None, fee_reminders),
    ("marking_due", 15, "day", None, marking_due),
    ("lessons_unmarked", 16, "day", None, lessons_unmarked),
    ("exam_reminders", 17, "day", None, exam_reminders),
    ("term_report", 15, "day", None, term_report),
    ("parent_monthly_summary", 10, "day", None, _parent_monthly_summary),  # PAR-1: before "deliveries"
    ("period_starting", 7, "run", None, period_starting),
    ("user_digests", 0, "run", None, user_digests),
    ("deliveries", 0, "run", None, deliveries),
    ("retention", 2, "day", None, _retention.job),  # R-A7: operations/retention.py
    ("homework_photo_reading", 7, "run", None, _homework_photo_reading),
]


# Jobs that walk the schools one by one (every _schools(cs) loop above). Each runs once per school, so
# one school's bad record fails that school alone and the others still get their notices (NTF-2).
PER_SCHOOL_JOBS = frozenset({
    "homework_due_tomorrow", "homework_overdue", "substitution_escalation", "teacher_daily_digest",
    "principal_weekly_digest", "principal_alerts", "staff_check_in", "marking_due", "exam_reminders",
    "term_report", "period_starting", "lessons_unmarked", "attendance_not_taken", "fee_reminders",
    "substitution_timeout", "auto_compensate", "parent_monthly_summary",
})


def _per_school(job, fn, ops, cs, users, notify, now) -> tuple[int, dict[str, str], int]:
    """Run `fn` once for each school: (notified, {school: error} for those that failed, schools).
    A failure is logged and recorded as an error group for the operator, never raised."""
    from ..api import error_tracking
    schools = _all_schools(cs)
    n, failed = 0, {}
    for school in schools:
        token = _ONLY_SCHOOL.set(school)
        try:
            n += fn(ops, cs, users, notify, now)
        except Exception as e:  # noqa: BLE001
            log.warning("automation %s failed for school %s", job, school, exc_info=True)
            error_tracking.record_job_error(job, e, school_id=school)
            failed[school] = str(e)
        finally:
            _ONLY_SCHOOL.reset(token)
    return n, failed, len(schools)


def run_due(ops, cs, users, notify, now: Optional[datetime] = None) -> dict[str, Any]:
    """Run every job whose window is open and whose period is not done.
    A failing job is logged and reported, and does not stop the others.

    One run at a time (pg_sqlite.exclusive): every instance, and the scheduler's route, starts runs
    on its own, and two at once both found a job "not done" and both ran it (#143, finding 1).
    A run that finds another going answers `{"busy": true}`; the other covers the same jobs."""
    from ..storage.pg_sqlite import exclusive
    with exclusive(ops.conn, "automations") as mine:
        if not mine:
            return {"busy": True}
        return _run_due(ops, cs, users, notify, now)


def _run_due(ops, cs, users, notify, now: Optional[datetime]) -> dict[str, Any]:
    from ..api import error_tracking
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(IST)
    out: dict[str, Any] = {}
    made: Counter = Counter()

    def counted(**kw: Any):
        # What each school actually got: a notification its dedupe key
        # suppressed is not in the list notify returns.
        result = notify(**kw)
        made[kw.get("school_id")] += len(result) if isinstance(result, list) else 0
        return result

    for job, hour, period, weekday, fn in JOBS:
        if local.hour < hour or (weekday is not None and local.weekday() != weekday):
            out[job] = "not yet"
            continue
        key = (local.date().isoformat() if period == "day"
               else f"{local.isocalendar().year}-W{local.isocalendar().week:02d}" if period == "week" else None)
        claim = ops.claim_automation(job, key) if key is not None else None
        if key is not None and claim is None:
            out[job] = "done"       # or running on another instance: it is that run's to do
            continue
        made.clear()
        try:
            if job in PER_SCHOOL_JOBS:
                n, failed, total = _per_school(job, fn, ops, cs, users, counted, now)
            else:
                n, failed, total = fn(ops, cs, users, counted, now), {}, 0
        except Exception as e:  # noqa: BLE001
            log.warning("automation %s failed", job, exc_info=True)
            error_tracking.record_job_error(job, e)
            if claim is not None:
                ops.release_automation(job, key, claim)
            out[job] = f"failed: {e}"
            continue
        if failed:
            # The healthy schools' notices went out; the claim goes back so the next tick retries the
            # rest, and those notices' dedupe keys keep the retry from repeating them.
            if claim is not None:
                ops.release_automation(job, key, claim)
            first = next(iter(failed.items()))
            out[job] = f"failed for {len(failed)} of {total} schools ({n} notified): {first[0]}: {first[1]}"
            continue
        if key is not None:
            ops.record_automation(job, key, n, {s: c for s, c in made.items() if s})
        out[job] = n
    return out
