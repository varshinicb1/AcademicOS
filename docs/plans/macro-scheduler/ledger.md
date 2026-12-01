# Macro-scheduler implementation ledger

The running task list for the school's Dec 4 delivery. Update a row in the PR that changes it. "Merged"
means on `master` (code and tests); it is live only once CI deploys it and `/health` reports the commit.

| Req | Task | Priority | Status | Workstream | Files | Tests | PR | Deployed | Blocker |
|-----|------|----------|--------|------------|-------|-------|----|----------|---------|
| MS-2..MS-8 | Pure engine: norms, matrix, fractions, alternation, buffers, PA cushions, carryover, pace | P0 | merged | backend | `curriculum/macro_plan.py` | `test_macro_plan_engine.py` | #186 (via #190) | no | new GCP project |
| MS-1..MS-8 | Versioned settings, month summary, plan, buffers/PA kept free in dated plans and reflows, solver caps, routes | P0 | merged | backend | `curriculum/macro_plan_store.py`, `macro_plan_routes.py`, `scheduling.py`, `timetable_solver.py` | `test_macro_plan_store.py`, `test_macro_plan_routes.py`, `test_timetable_solver.py` | #187 (via #190) | no | new GCP project |
| MS-9, MS-10 | Exam syllabus lock and papers from the lock | P0 | merged | backend | `curriculum/syllabus_progress.py`, `syllabus_routes.py`, `assessment/paper_template_routes.py` | `test_syllabus_routes.py` | #188 (via #190) | no | OQ-10 for the approver |
| MS-13 | Subtopic completion with idempotency | P0 | merged | backend | `curriculum/syllabus_progress.py`, `syllabus_routes.py` | `test_syllabus_routes.py` | #188 (via #190) | no | none |
| MS-14 | Pace in teacher and admin views; one-click recalculation | P0 | merged (backend); built (teacher screen) | backend + app | `syllabus_routes.py`, `my_syllabus_page.dart` | `test_syllabus_routes.py`, `syllabus_pages_test.dart` | #188, #191 | no | none |
| MS-11 | Admin settings and macro-calendar screens | P0 | merged | frontend | `planning_settings_page.dart`, `macro_calendar_page.dart` | `macro_plan_pages_test.dart` | #189 (via #190) | no | OQ-3 for the template values |
| MS-9, MS-11 | Exam syllabus admin screen (draft, lock, reopen) | P0 | built | frontend | `exam_syllabus_page.dart` | `syllabus_pages_test.dart` | #191 | no | none |
| MS-12, MS-15 | Teacher roadmap, sign-off, exam view | P0 | built | frontend | `my_syllabus_page.dart`, `macro_month_card.dart` | `syllabus_pages_test.dart` | #191 | no | none |
| MS-16, MS-17 | Student/parent syllabus tracker and exam scope | P0 | built | backend + frontend | `syllabus_routes.py` (`/class-tracker`), `class_syllabus_view.dart`, `family_page.dart` | `test_syllabus_routes.py`, `syllabus_pages_test.dart` | #188, #191 | no | none |
| MS-18 | Chapter-complete and scope-published notifications | P1 | merged | backend | `operations/notifications.py`, `syllabus_routes.py` | `test_syllabus_routes.py` | #188 (via #190) | no | none |
| MS-1 | Read a calendar from text into entries to review, then apply the reviewed ones (fixed rules, no AI) | P1 | built | backend + app | `curriculum/calendar_ingest.py`, `macro_plan_routes.py`, `calendar_import_page.dart` | `test_calendar_import.py`, `calendar_import_page_test.dart` | this branch | no | none |
| MS-1 | Read a month-grid calendar PDF (and an Excel sheet from the screen) into the same review; year chosen on the review screen; reader fixes from the school's real 2027-28 calendar | P0 | built | backend + app | `curriculum/calendar_pdf.py`, `calendar_ingest.py`, `macro_plan_routes.py`, `calendar_import_page.dart` | `test_calendar_pdf.py`, `test_calendar_import.py`, `calendar_import_page_test.dart` | this branch | no | OQ-12..OQ-15 in [open-questions.md](open-questions.md); see [calendar-2027-28-findings.md](calendar-2027-28-findings.md) |
| MS-1 | OCR of a scanned calendar PDF (Tesseract; every entry from a scan is marked "check it") | P2 | built, not live | backend | `calendar_pdf.py` (`read_pdf`, `_ocr_pdf`), `macro_plan_routes.py` | `test_calendar_pdf.py` | this PR | no | owner: the image has no `tesseract` program or `ocr` extra, so production answers "no OCR, paste the text" until `Dockerfile` installs `tesseract-ocr` and `.[ocr]`; a real scan to test against (the test scan is drawn from a synthetic PDF) |
| MS-19 | Book edition and source note | P1 | built | backend | `curriculum/models.py`, `store.py`, `routes.py` | `test_curriculum_book_selection.py` | this branch | no | none |
| MS-19 | Altura books for classes 1-5 | P1 | blocked | data | | | | | OQ-9: the contents pages |
| — | First deploy to the new Google project | P0 | done | infra | [infrastructure.md](infrastructure.md) | | run 46325661100 | backend and web console, commit 017d4f0 | owner: remove FRESH_INSTALL |
| — | Staging environment, budget alert, smoke test | P0 | plan written | infra | [staging-and-budget.md](staging-and-budget.md) | | | no | owner decision (`deploy/`, workflows, billing) |
| — | Security, malformed-input and concurrency checks on the macro, calendar and syllabus routes | P0 | built | QA | `tests/test_macro_security.py` | same | this branch | no | none |
| — | The demo as one end-to-end test | P0 | built | QA | `tests/test_macro_end_to_end.py` | same | #193 | no | none |
| — | End-to-end demo script (20 steps) | P0 | written | QA | [demo.md](demo.md) | | this PR | | the screens in #191 for steps 11-20 |
