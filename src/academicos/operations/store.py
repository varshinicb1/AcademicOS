"""The operations store: one SQLite file (WAL, 60 s busy timeout, one
serialized connection), restored from and snapshotted to the blob store like
CurriculumStore. Feature mixins add their tables and methods."""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Optional

from ..storage import pg_sqlite
from ..storage.snapshot_sync import SnapshotSync
from .attendance import ATTENDANCE_SCHEMA, AttendanceMixin
from .automations import AUTOMATIONS_SCHEMA, AutomationsMixin
from .exams import EXAMS_SCHEMA, ExamsMixin
from .fees import FEES_ADDED_COLUMNS, FEES_SCHEMA, FeesMixin
from .forget import ForgetMixin
from .grants import GRANTS_SCHEMA, GrantsMixin
from .calendar_feed import FEEDS_SCHEMA, FeedsMixin
from .guardians import GUARDIANS_SCHEMA, GuardiansMixin
from .homework_photos import PHOTOS_SCHEMA, PhotosMixin
from .homework_ai import AI_SCHEMA, HomeworkAIMixin
from .pilot_agreement import PILOT_SCHEMA, PilotMixin
from .documents import DOCUMENTS_SCHEMA, DocumentsMixin
from .upi import UPI_SCHEMA, UpiMixin
from .hpc import HPC_SCHEMA, HpcMixin
from .privacy import PRIVACY_SCHEMA, PrivacyMixin
from .practice import PRACTICE_SCHEMA, PracticeMixin
from .tutor import TUTOR_SCHEMA, TutorMixin
from .ai_usage import AI_USAGE_SCHEMA, AiUsageMixin
from .progress import PROGRESS_SCHEMA, ProgressMixin
from .sign_in_codes import CODES_SCHEMA, CodesMixin
from .homework import HOMEWORK_SCHEMA, HomeworkMixin
from .learning import LEARNING_SCHEMA, LearningMixin
from .messages import MESSAGES_SCHEMA, MessagesMixin
from .notifications import NOTIFICATIONS_SCHEMA, NotificationsMixin
from .onboarding import ONBOARDING_SCHEMA, OnboardingMixin
from .payroll import PAYROLL_SCHEMA, PayrollMixin
from .phone_otp import PHONE_OTP_SCHEMA, PhoneOtpMixin
from .student_profile import STUDENT_PROFILE_SCHEMA, StudentProfileMixin
from .owners import OWNERS_SCHEMA, OwnersMixin
from .paper_marks import MARKS_SCHEMA, MarksMixin
from .paper_reviews import REVIEWS_SCHEMA, ReviewsMixin
from .question_reviews import QUESTION_REVIEWS_SCHEMA, QuestionReviewsMixin
from .report_coscholastic import COSCHOLASTIC_SCHEMA, CoscholasticMixin
from .notices import NOTICES_SCHEMA, NoticesMixin
from .admissions import ADMISSIONS_SCHEMA, AdmissionsMixin
from .report_remarks import REMARKS_SCHEMA, RemarksMixin


class OperationsStore(NotificationsMixin, HomeworkMixin, LearningMixin, GuardiansMixin, AutomationsMixin,
                      ReviewsMixin, MarksMixin, ExamsMixin, GrantsMixin,
                      FeedsMixin, PhotosMixin, PracticeMixin, CodesMixin, QuestionReviewsMixin, OwnersMixin,
                      ProgressMixin, PilotMixin, PrivacyMixin, HpcMixin, DocumentsMixin, UpiMixin, AttendanceMixin, MessagesMixin, FeesMixin, PayrollMixin, RemarksMixin, CoscholasticMixin, NoticesMixin, AdmissionsMixin, HomeworkAIMixin, TutorMixin, AiUsageMixin, ForgetMixin, OnboardingMixin, StudentProfileMixin, PhoneOtpMixin):
    _SNAPSHOT_KEY = "operations.sqlite"
    _SNAPSHOT_DEBOUNCE_SECONDS = 20.0

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self._conn_lock = threading.RLock()
        if pg_sqlite.enabled():
            # R-A1: see CurriculumStore.__init__.
            self._snapshots = pg_sqlite.NoSnapshots()
            self.conn = pg_sqlite.connect("operations", db_path)
        else:
            pg_sqlite.refuse_if_moved("operations-snapshots")
            self._snapshots = SnapshotSync("operations-snapshots", self._SNAPSHOT_KEY, db_path, self._conn_lock,
                                           debounce_seconds=self._SNAPSHOT_DEBOUNCE_SECONDS,
                                           on_reload=self._bring_up_to_date, allow_empty_boot=True)
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self.conn = sqlite3.connect(str(db_path), check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
        self._exec("PRAGMA journal_mode=WAL")
        self._exec("PRAGMA busy_timeout=60000")
        self._bring_up_to_date()
        self._snapshots.commit_derived(self.conn)

    # Columns added after a table first shipped. CREATE TABLE IF NOT EXISTS leaves an old file as it was,
    # so each is added once, and a file that has it already says "duplicate column" and is left alone.
    ADDED_COLUMNS = (
        ("pending_enrollments", "profile_json", "TEXT NOT NULL DEFAULT ''"),
        *FEES_ADDED_COLUMNS,
        ("student_profiles", "apaar_id", "TEXT NOT NULL DEFAULT ''"),
        ("student_profiles", "apaar_status", "TEXT NOT NULL DEFAULT 'not_started'"),
    )

    def _bring_up_to_date(self) -> None:
        with self._conn_lock:
            self.conn.executescript(self.schema())
            for table, column, ddl in self.ADDED_COLUMNS:
                try:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
                except sqlite3.OperationalError as e:
                    # SQLite says "duplicate column name"; Postgres (through pg_sqlite) says
                    # 'column "x" of relation "y" already exists'. Both mean the column is there.
                    msg = str(e).lower()
                    if "duplicate column" not in msg and "already exists" not in msg:
                        raise

    @classmethod
    def schema(cls) -> str:
        return (NOTIFICATIONS_SCHEMA + HOMEWORK_SCHEMA + LEARNING_SCHEMA + GUARDIANS_SCHEMA + AUTOMATIONS_SCHEMA
                + REVIEWS_SCHEMA + MARKS_SCHEMA + EXAMS_SCHEMA + GRANTS_SCHEMA
                + FEEDS_SCHEMA + PHOTOS_SCHEMA + PRACTICE_SCHEMA
                + CODES_SCHEMA + QUESTION_REVIEWS_SCHEMA + OWNERS_SCHEMA + PROGRESS_SCHEMA + PILOT_SCHEMA
                + ATTENDANCE_SCHEMA + MESSAGES_SCHEMA + FEES_SCHEMA + REMARKS_SCHEMA + COSCHOLASTIC_SCHEMA + NOTICES_SCHEMA + ADMISSIONS_SCHEMA + AI_SCHEMA
                + ONBOARDING_SCHEMA + STUDENT_PROFILE_SCHEMA + PHONE_OTP_SCHEMA + PAYROLL_SCHEMA + PRIVACY_SCHEMA + HPC_SCHEMA + DOCUMENTS_SCHEMA + UPI_SCHEMA + TUTOR_SCHEMA + AI_USAGE_SCHEMA)

    def _exec(self, sql: str, params: tuple = ()) -> None:
        with self._conn_lock:
            self.conn.execute(sql, params)

    def _fetchone(self, sql: str, params: tuple = ()) -> Optional[dict]:
        with self._conn_lock:
            r = self.conn.execute(sql, params).fetchone()
            return dict(r) if r is not None else None

    def _fetchall(self, sql: str, params: tuple = ()) -> list[dict]:
        with self._conn_lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def _commit(self) -> None:
        self._snapshots.commit(self.conn)

    def flush_snapshot(self) -> bool:
        """Upload the snapshot now rather than after the debounce; True when
        the blob store holds every commit (see CurriculumStore.flush_snapshot)."""
        return self._snapshots.flush(raise_on_conflict=True)

    def close(self) -> None:
        self._snapshots.close()
        self.conn.close()


_INSTANCES: dict[str, OperationsStore] = {}
_LOCK = threading.Lock()


def get_operations_store(data_root: Path) -> OperationsStore:
    key = str(Path(data_root) / "operations" / "operations.sqlite")
    with _LOCK:
        store = _INSTANCES.get(key)
        if store is None:
            store = OperationsStore(Path(key))
            store._snapshots.save_empty_boot(store.conn)
            _INSTANCES[key] = store
        return store
