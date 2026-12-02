# Macro-scheduler and the three portals: requirement traceability

Source: the school's "All-Phases Execution Plan (Dec 4 Target)" (owner's copy; not in this repository),
read 2026-11-29. Each school requirement gets an `MS-` id, mapped to the product requirements it extends
(`docs/REQUIREMENTS.md`). Status is what the code does on the branch named, measured by its tests, not what
is live: nothing here is deployed until the owner merges and CI deploys it.

Status words: **exists** (on `master` before this work), **merged** (on `master`, PR named), **built**
(code and tests on an open PR), **partial**, **to do**. Updated 2026-11-29 after #190 merged #186-#189.
The "Added / to add", "API" and "Frontend" columns were written before the work and are kept as the plan. Open school decisions are in [open-questions.md](open-questions.md); the task list
is the [ledger](ledger.md).

| ID | School requirement | Extends | Already on `master` | Added / to add | Data | API | Frontend | Status |
|----|--------------------|---------|---------------------|----------------|------|-----|----------|--------|
| MS-1 | Calendar ingestion: blocked days -> monthly working days, annual days, effective weeks | SCH-1 | Calendar, weekly offs, alternate Saturdays, closures (multi-day), events, half days, exam windows per grade, compensatory days (`calendar.py`); Excel/CSV holiday import (`operations/import_routes.py`); working days for the year | Month-by-month breakdown counting each day once (`macro_plan_store.monthly_days`); effective weeks from the grade's norms. Calendar text (pasted, CSV or Excel rows) is read into entries to review by fixed rules, with unsure and invalid entries flagged (`calendar_ingest.py`); a PDF calendar, including a scan read with Tesseract OCR when the server has it (`calendar_pdf.py`) | none new | `GET /curriculum/macro/calendar-summary`; `POST /curriculum/macro/calendar-import/read` and `/apply` | Macro calendar page and the "Read a calendar" review screen | partial: month summary and screens merged (#187, #189); calendar reading and review built (this branch); scan OCR built, needs the engine in the image (owner) |
| MS-2 | School norms and the 17-row grade-wise workload matrix, fractional loads, templates, validation, version history | SCH-2 | Bell schedules per section, teaching allocations (integer periods a week), subject period allocations | Norms (1-6 days, 1-22 periods, 30/35/40/45 min), matrix with fractions, daily caps, alternating groups, checks with actionable messages, versioned settings with SHA-256 and optimistic concurrency (`macro_plan.py`, `macro_plan_store.py`) | `macro_configs`, `macro_config_versions` | `GET/PUT /curriculum/macro/settings`, `POST .../settings/check` | settings screen: to do. The principal's own 17 rows are not known (OQ-3) | merged (#186, #187, #189); the principal's 17 rows are OQ-3 |
| MS-3 | Alternating-week subjects (0.5 a week) | SCH-2 | none | `share_slots` (occurrence or calendar-week rule), host subject per group; the dated plan of each member uses its turns | in settings | via settings | to do | merged (#186, #187) |
| MS-4 | Macro-schedule: annual, monthly, lesson and subtopic allocation on real periods | SCH-4 | Dated lesson plans per section on the timetable and calendar (`scheduling.schedule_book`), teaching-time estimates per subtopic, PUSH/ADJUST/reflow | Month roll-up with lesson ranges, buffer and assessment periods, shortfall, on the same slots as the dated plan (`plan_for_book`) | none new | `GET /curriculum/macro/plan` | admin macro-calendar: to do | merged (#187, #189) |
| MS-5 | Rolling buffer ratio (5 teaching + 1 buffer), never reset | SCH-4 | none | `classify_slots`; the dated plan and every reflow leave buffer periods free | in settings | via plan | to do | merged (#186, #187) |
| MS-6 | Daily subject caps, distribution | SCH-3 | Solver spreads a subject at most ceil(periods/days) a day | The school's cap is a hard solver constraint; an impossible cap is named before solving | in settings | via timetable solve | in settings screen: to do | merged (#187, #189) |
| MS-7 | Cross-month lesson carryover | SCH-4 | Plans place subtopics in order across the year | Month view names where a lesson continues from and into | none | via plan | to do | merged (#186, #187, #189) |
| MS-8 | Exam blocking: summative revision + exam days; PA cushion (1 revision + 1 exam) | SCH-1, SCH-4 | Exam windows stop a grade's teaching; published papers take the class's periods (cover engine) | Summative blocks counted on working days, preview then apply as exam windows; PA cushions around published papers outside exam windows, not double-counted | none new | `POST /curriculum/macro/summative-blocks`, via plan | to do | merged (#187, #189); PA scope OQ-7 |
| MS-9 | Examination syllabus lock, versioned, audited; papers only from the locked scope | EX-1, EX-6 | Paper templates with chapter/topic/subtopic scope; review queue (QB-5) | Lock table, draft from completed or planned-by-date, lock/unlock with reason, paper generation that refuses to fall back | to add | to add | to add | backend merged (#188); admin screen built (#191) |
| MS-10 | Assessment engine on the lock: totals, blueprint, no duplicates, answer key | EX-1..EX-5, QB-7 | Paper builder, answer keys, sets, PDF | Generate from a lock id; deficit instead of fallback | none | to add | to add | merged (#188): generate from a lock id, refused rather than widened |
| MS-11 | Admin macro-calendar interface | ADM-1, ADM-2 | Lesson plan page, coverage report, delayed topics | Month grid per class and subject with buffers, exams, locks, planned vs actual | none | the routes above | to add | merged (#189); exam-syllabus screen built (#191) |
| MS-12 | Teacher execution dashboard (today, week, month, roadmap) | TA-1, TA-2 | My day, my schedule, week page, lesson marking | Month roadmap and remaining workload from the macro plan | none | `GET /curriculum/macro/plan` (teacher-scoped) | to add | built (#191): My syllabus month roadmap |
| MS-13 | Subtopic completion: not started / in progress / partly / done / deferred with reason; idempotent, audited | SCH-4, TA-1 | Lesson marking: completed / skipped / reteach, audited | Subtopic-level status with an idempotency key and concurrency guard | to add | to add | to add | backend merged (#188); sign-off screen built (#191) |
| MS-14 | Pace: on track / using buffer / behind, with explanation and one-click recalculation | SCH-4, ADM-3 | Delayed-topics report; regenerate with fit-to-periods-left | `pace_status` from work done vs the plan and buffers left | none | in `GET .../macro/plan` | to add | backend merged (#188); teacher screen built (#191) |
| MS-15 | Teacher exam view: locked scopes, papers, keys | TA-5 | Papers on the go | Lock-aware access | to add | to add | to add | built (#191): locked scope read-only on My syllabus |
| MS-16 | Student/parent live syllabus tracker (class completion, not mastery) | SA-1, SA-3, SA-6 | My class schedule, my progress (per subject counts), parent child views | Chapter/subtopic tree from teacher records, labelled class progress | none | to add | to add | backend merged (#188); student and parent screens built (#191) |
| MS-17 | Academic and exam calendar for students/parents; published scopes, marks, report cards | SA-5, SA-6, EX-8 | My calendar, children's calendar, my exams, report cards, marks | Published exam scopes | to add | to add | to add | partial: locked scopes shown (#191); report cards and marks already on master |
| MS-18 | Notifications: chapter complete, scope published, exam reminders, timetable changes, homework | NTF-1..3 | Notification service with dedupe, preferences, quiet hours; exam and homework reminders | Chapter-complete and scope-published events | none | none | none | merged (#188): chapter-complete and scope-published notices |
| MS-19 | Textbook registry: publisher, edition, year, subtopic estimates, provenance; Altura 1-5, NCERT 6-10 | QB-3, SCH-4 | Books per subject with publisher, units/chapters/topics/subtopics with source type and approval; extraction runs with proposals and review | Altura contents need the books (OQ-9) | `books.edition` and `books.source_note` (added; older files gain them on open) | `POST /curriculum/subjects/{id}/books` takes `edition` and `sourceNote`; books list returns them | none yet | partial: edition and source fields built (this branch); Altura books OQ-9 |

## Acceptance tests that exist

Also `tests/test_syllabus_routes.py` (sign-off, recalculation, the class tracker, locks, papers from a lock) and
`frontend/test/widget/macro_plan_pages_test.dart` and `syllabus_pages_test.dart` (the screens, at 390 and 1280 px). The
end-to-end walk-through is [demo.md](demo.md); infrastructure and cost are in [infrastructure.md](infrastructure.md).

### Macro-plan tests (run `pytest --collect-only -q tests/test_macro_plan_*.py` for the count)

- `tests/test_macro_plan_engine.py`: norms ranges, the 17-row matrix, over/under capacity, fractions without a
  partner, groups that are not whole, daily caps too low or above the day, duplicate rows, non-50 weeks;
  alternation across holiday weeks, by calendar week, unequal loads, mid-year starts; buffers across a 4-day
  week and a vacation, reserved periods; PA cushions, close PAs, too few periods, paper period already out;
  the 22-period lesson split 16 April / 6 June, the 22/16/20/12/20 example, insufficient capacity; pace.
- `tests/test_macro_plan_store.py`: versioning and stale saves, inheritance, refused configs never written,
  overlapping holidays counted once, half days, compensatory days, grade-specific windows, summative blocks
  on working days, plans with no settings unchanged, buffers free in the dated plan, PA cushions honoured,
  summative papers need no cushion, alternating subjects split the host's periods, carryover across the
  summer, a holiday reflow keeps buffers free.
- `tests/test_macro_plan_routes.py`: who reads and saves, stale save 409, impossible settings 422 with
  reasons, unknown fields refused, preview saves nothing, another school sees nothing, the month summary,
  plan scoping (class teacher, principal; another teacher, another school, a student refused), summative
  preview and apply.
- `tests/test_timetable_solver.py`: an impossible daily cap is named; the solved week keeps the caps.
