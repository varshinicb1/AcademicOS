# Macro-scheduler implementation ledger

The running task list for the school's Dec 4 delivery. Update a row in the PR that changes it. "Built"
means code and tests on the branch; it is live only after the owner merges and CI deploys it.

| Req | Task | Priority | Status | Workstream | Files | Tests | PR | Deployed | Blocker |
|-----|------|----------|--------|------------|-------|-------|----|----------|---------|
| MS-2..MS-8 | Pure engine: norms, matrix, fractions, alternation, buffers, PA cushions, carryover, pace | P0 | built | backend | `curriculum/macro_plan.py` | `test_macro_plan_engine.py` | A (`claude/project-thread-wz3mqj`) | no | none |
| MS-1..MS-8 | Versioned settings, month summary, plan, buffers/PA kept free in dated plans and reflows, solver caps, routes | P0 | built | backend | `curriculum/macro_plan_store.py`, `macro_plan_routes.py`, `scheduling.py`, `timetable_solver.py` | `test_macro_plan_store.py`, `test_macro_plan_routes.py`, `test_timetable_solver.py` | B (`...-macro-routes`) | no | none |
| MS-9, MS-10 | Exam syllabus lock and papers from the lock | P0 | to do | backend | | | | | OQ-10 for the approver |
| MS-13 | Subtopic completion with idempotency | P0 | to do | backend | | | | | none |
| MS-14 | Pace in teacher and admin views; one-click recalculation | P0 | partial | backend + app | | | | | none |
| MS-11 | Admin settings and macro-calendar screens | P0 | to do | frontend | | | | | OQ-3 for the template values |
| MS-12, MS-15 | Teacher roadmap, sign-off, exam view | P0 | to do | frontend | | | | | none |
| MS-16, MS-17 | Student/parent syllabus tracker and exam scope | P0 | to do | backend + frontend | | | | | none |
| MS-18 | Chapter-complete and scope-published notifications | P1 | to do | backend | | | | | none |
| MS-1 | AI-assisted calendar extraction with review | P1 | to do | backend | | | | | the calendar file (OQ-11) |
| MS-19 | Textbook registry fields; Altura books | P1 | to do | data | | | | | OQ-9 |
| — | Staging environment and deploy | P0 | blocked | infra | | | | | owner: Google Cloud billing and sign-in |
| — | End-to-end demo script (20 steps) | P0 | to do | QA | | | | | the items above |
