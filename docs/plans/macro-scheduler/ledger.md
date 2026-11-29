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
| MS-1 | AI-assisted calendar extraction with review | P1 | to do | backend | | | | | the calendar file (OQ-11) |
| MS-19 | Textbook registry fields; Altura books | P1 | to do | data | | | | | OQ-9 |
| — | Staging environment and deploy | P0 | blocked | infra | [infrastructure.md](infrastructure.md) | | | | owner: new Google Cloud project, then the GitHub variables |
| — | End-to-end demo script (20 steps) | P0 | written | QA | [demo.md](demo.md) | | this PR | | the screens in #191 for steps 11-20 |
