# Mandate status: "Autonomous Engineering & Production Delivery Mandate" against `master`

Audited 2026-12-01 against `master` at `075c6ca` (merge of #205). Read-only: no application code changed,
no real school or student data used, nothing signed in to on the live site. Method: read the source, run the
tests named below on a Python 3.12 venv, read the workflows and docs. Where a claim rests on a document
and not on code or a run, it says so.

## How to read the statuses

- **Done**: the code is on `master`, a test that passes proves it, and no known piece of the requirement is
  missing. It does **not** mean deployed or checked in the running app (AGENTS.md 4.2 and the mandate's §18
  ask for that); nothing here was checked live (see "Not verified" below).
- **Partial**: some of it is built and tested; the gap is named.
- **Not built**: nothing in the repository does it.
- **Blocked**: waiting on the school or the owner; the blocker is named.

## Result

26 requirement groups: **8 Done, 18 Partial, 0 not built or blocked as a whole group.** Weighted (Done = 1,
Partial = 0.5): **about 65%**. Counting only "Done": **31%**. Several Partial rows are Partial because one
piece is blocked on the school (the principal's 17-subject allocations, the Altura books) or the owner
(staging, budget alert, the OCR engine in the image).

The 20-step demo: **10 steps pass in the automated test, 6 pass in part, 4 are not in it** (one of those,
step 15, is stubbed). Detail below.

Verified runs (this session, `PYTHONPATH=src python -m pytest ... -q -p no:cacheprovider -p no:warnings`):

- `tests/test_macro_end_to_end.py tests/test_macro_security.py tests/test_syllabus_routes.py
  tests/test_macro_plan_engine.py tests/test_macro_plan_store.py tests/test_macro_plan_routes.py
  tests/test_calendar_import.py tests/test_calendar_pdf.py tests/test_smoke_live.py`: **179 passed, 1
  skipped** (the skip is the OCR scan test, which needs the Tesseract program).
- `pytest --collect-only -q`: 5879 tests collected. The full suite and the Flutter gates were **not** run
  in this session, so no full-suite pass count is claimed.

## Docs and ledgers that already exist

| Mandate asks for | What exists | Verdict |
|---|---|---|
| Requirement traceability matrix (§3) | `docs/plans/macro-scheduler/traceability.md` (MS-1..MS-19, status per row) | exists; this page re-checks it against the code |
| Requirements register of unresolved school decisions (§16) | `docs/plans/macro-scheduler/open-questions.md` (OQ-1..OQ-15, each with a labelled provisional default) | exists |
| Implementation ledger (§17) | `docs/plans/macro-scheduler/ledger.md` (req, task, priority, status, files, tests, PR, deployed, blocker) | exists; its "Deployed" column says "no" for nearly every row |
| 20-step demo script | `docs/plans/macro-scheduler/demo.md` | exists |
| Operational runbook (§14) | `docs/incident-response-runbook.md` (incident roles, CERT-In clock, restore-drill procedure), `docs/monitoring.md` (alerts), `docs/deploy-by-hand.md` | exists; its restore-drill log reads "Not yet run" |
| Cost model (§5) | `docs/plans/macro-scheduler/scale-and-cost.md`, `infrastructure.md` | partly; see the cost row |
| Staging and budget plan | `docs/plans/macro-scheduler/staging-and-budget.md` | a plan only; nothing built |
| One page of requirement-by-requirement status | none until this page | this page |

## Phase 1: admin portal and macro-scheduler

| Req | Status | What the code does | Gap | Evidence |
|---|---|---|---|---|
| 6.1 Calendar ingestion | Partial | Text, CSV/Excel rows and month-grid PDFs are read by fixed rules (no AI) into entries to review, then applied all-or-nothing with an audit row; overlapping holidays count once; month summary gives calendar, blocked, working and teaching days and effective weeks from the actual calendar, not 220/44 | Scanned PDFs: reader exists but production has no `tesseract` (Dockerfile has none; draft PR #200 unmerged). The school's 2027-28 calendar covers grades 1-8 only; 9-10 and 2026-27 are missing; summer-vacation dates unknown (OQ-11..15) | `curriculum/calendar_ingest.py`, `calendar_pdf.py`, `macro_plan_store.monthly_days`; `test_calendar_import.py`, `test_calendar_pdf.py`, `test_macro_plan_store.py::test_monthly_days_count_each_day_once_with_overlapping_holidays` |
| 6.2 School norms | Partial | Norms (1-6 days, 1-22 periods, 30/35/40/45 min), 17-row matrix with fractions, daily caps, alternating groups, impossible configs refused with reasons, versioned saves with stale-save 409, preview (`/settings/check`), per-grade inheritance | The principal's actual 17 subjects and grade-wise allocations were never provided (OQ-3), so there is no one-click school template with real values; the e2e test saves a 4-row config, the 17-row case is an engine test only | `macro_plan.py`, `macro_plan_store.py`; `test_macro_plan_engine.py::test_a_17_row_matrix_that_fills_the_week_has_no_issue`, `test_macro_plan_routes.py::test_impossible_settings_are_refused_with_reasons`, `::test_a_stale_save_is_refused_and_nothing_is_lost` |
| 6.3 Alternating weeks | Done (rule provisional) | `share_slots`, by period held or by calendar week, holiday weeks, mid-year start, unequal loads, none lost or doubled | The school's real rule is OQ-5; default is labelled provisional | `test_macro_plan_engine.py` (five alternation tests), `test_macro_plan_store.py::test_alternating_subjects_split_the_shared_period_without_losing_one` |
| 6.4 Macro-scheduler | Done | Annual and monthly plan from the same slots as the dated timetable plan (one capacity model), buffer and PA periods kept free, carryover, shortfall named, reflow after changes | Proven on synthetic schools only; capacity deficit is a field in the plan, its screen is widget-tested only | `macro_plan_store.plan_for_book`, `scheduling.py`; `test_macro_plan_store.py`, `test_macro_plan_routes.py::test_the_plan_is_the_class_teachers_and_the_principals_only`, `test_macro_plan_engine.py::test_insufficient_capacity_names_what_does_not_fit` |
| 6.5 Rolling buffer | Done | `classify_slots` counts teaching periods across weeks, vacations and 4-day weeks without reset; reserved periods do not advance it | The planned/available/consumed/recovered/unrecoverable split is partly surfaced (buffers left, pace); no separate "unrecoverable delay" figure was found | `test_macro_plan_engine.py::test_the_buffer_counter_runs_across_a_four_day_week_and_a_vacation`, `::test_reserved_periods_do_not_advance_the_buffer_counter` |
| 6.6 Daily caps | Done | Caps are hard constraints in the OR-Tools solver; an impossible cap is named with what to raise it to | none found | `timetable_solver.py`; `test_macro_plan_engine.py::test_a_daily_cap_too_low_for_the_weekly_load_says_what_to_raise_it_to`, `test_timetable_solver.py` |
| 6.7 Cross-month carryover | Done | A lesson continues across months and the summer; month view says where it continues | none found | `test_macro_plan_engine.py::test_a_22_period_lesson_splits_16_in_april_and_6_in_june`, `test_macro_plan_store.py::test_months_carry_a_lesson_across_the_summer_vacation` |
| 6.8 Exam blocking and cushions | Done (rules provisional) | Summative revision+exam days counted on working days, preview then apply; PA = 1 revision + 1 exam period from the subject's own periods, never double-counted | PA scope and summative dates are OQ-7/OQ-8, provisional | `test_macro_plan_engine.py` (PA tests), `test_macro_plan_store.py::test_summative_blocks_count_working_days_not_calendar_days`, `::test_a_pa_written_in_the_subjects_own_period_is_not_counted_twice` |
| 6.9 Exam syllabus lock | Partial | Draft, edit, lock, unlock (reason, new version), SHA-256 on lock, immutable once locked, notice on publish; a lock takes only fully completed chapters and lists half-taught ones | Approver role (principal/HOD) is OQ-10; "availability check does not take the lock yet" (per #188 notes, not re-verified); blueprint and marking-scheme verification inside the lock flow not found | `syllabus_progress.py`, `syllabus_routes.py` (`/locks`); `test_syllabus_routes.py::test_locked_is_immutable_and_unlocking_makes_a_new_version`, `::test_a_lock_takes_only_fully_completed_chapters_and_lists_the_half_taught` |
| 6.10 Assessment engine on the lock | Partial | `syllabusLockId` on paper generation sets the scope and turns off borrowing from outside it; a lock the bank cannot match is refused (409), not narrowed | The tests of "draws only on its chapters" and "outside its lock is refused" **stub the paper planner**; no test generates a real paper and answer key from a lock. The existing paper/answer-key engine has its own tests (`test_assessment_answer_key.py`, `test_paper_verify.py`) | `paper_template_routes.py` (lines 421-430); `test_syllabus_routes.py::test_a_paper_from_a_lock_draws_only_on_its_chapters` (stubbed), `::test_a_lock_the_bank_cannot_match_is_refused_not_narrowed` |
| 6.11 Admin macro-calendar UI | Partial | Planning settings, macro calendar, calendar-import review and exam-syllabus pages exist with 390 px and 1280 px screenshots in the project files | Checked by widget tests and screenshots only; not driven against a running backend in this audit; no real-school look at readability for principals | `frontend/lib/presentation/workspace/planning_settings_page.dart`, `macro_calendar_page.dart`, `exam_syllabus_page.dart`; `frontend/test/widget/macro_plan_pages_test.dart`, `syllabus_pages_test.dart` (not run here) |

## Phase 2: teacher portal

| Req | Status | What the code does | Gap | Evidence |
|---|---|---|---|---|
| 6.12 Teacher dashboard | Partial | Existing My day, week and schedule pages; new month roadmap, pace notice and locked scopes on My syllabus; plan route scoped to the class teacher and principal | No test run of the screen against the live backend; "upcoming lessons" and "remaining workload" come from the plan route | `my_syllabus_page.dart`, `macro_month_card.dart`; `test_macro_plan_routes.py::test_the_plan_is_the_class_teachers_and_the_principals_only` |
| 6.13 Subtopic sign-off | Partial | Five statuses, deferred needs a reason, `opId` idempotency, version check, periods used, taught-on date, audit, a double tap changes once, work kept across recalculation | **Offline sync is not built**: sign-offs are not queued; the retry on the same `opId` works only when the server is reachable (`scale-and-cost.md` says so). Concurrent-request test is two taps in one process, not a load test | `syllabus_progress.py`, `syllabus_routes.py` (`PUT /progress`); `test_syllabus_routes.py::test_sign_off_is_idempotent_versioned_and_audited`, `test_macro_security.py::test_two_taps_at_once_change_a_subtopic_once` |
| 6.14 Pace tracking | Done | On track / using buffer / behind, computed from work done vs plan and buffers left before the next locked exam, with sentence explanations; one-click recalculation keeps signed-off work | Recommended corrective actions are the notice text and the Recalculate button; nothing richer | `macro_plan.pace_status`; `test_macro_plan_engine.py` (pace tests), `test_syllabus_routes.py::test_signed_off_work_is_kept_and_recalculation_plans_the_rest` |
| 6.15 Teacher assessment interface | Partial | Locked scope read-only on My syllabus; paper, export and answer-key routes are staff-only in `route_policy.py`; papers can be generated from a lock | See 6.10 (real paper from a lock untested); the upcoming-exams and draft-review parts come from the older exam pages, not re-audited here | `api/route_policy.py` lines 145-146, 160; `paper_template_routes.py` |

## Phase 3: student and parent portal

| Req | Status | What the code does | Gap | Evidence |
|---|---|---|---|---|
| 6.16 Live syllabus tracker | Done | Class tracker shows chapter and subtopic completion from teacher records, labelled class progress, not mastery; a student never gets a draft scope or another section; a parent sees only their child | none found | `syllabus_routes.py` (`/class-tracker`); `test_syllabus_routes.py::test_students_and_parents_see_their_class_and_only_locked_scopes`, `test_macro_security.py::test_a_student_never_receives_a_draft_scope_or_another_section` |
| 6.17 Calendar, exams, marks, notices | Partial | Locked scopes shown; calendar, my exams, report cards and marks existed before this work (per traceability) | Not re-audited here; published exam timetable and unreleased-paper confidentiality for students rest on the older tests, not run in this session | `traceability.md` MS-17 |
| 6.18 Notifications | Partial | In-app baseline with dedupe key, quiet hours (21:00-07:00 IST default), chapter-complete and scope-published notices (once), exam reminder and homework-due automations | Push/WhatsApp/SMS are provider-gated (MSG91 OTP template pending, per memory); no timetable-change or school-announcement notice found by grep | `operations/notifications.py`, `operations/automations.py`; `test_notifications.py::test_a_repeated_dedupe_key_notifies_once`, `test_syllabus_routes.py::test_a_finished_chapter_tells_the_class_and_parents_once` |

## Cross-cutting sections

| Req | Status | What is there | Gap |
|---|---|---|---|
| 7 Textbooks | Partial | Book registry with board, publisher, `edition`, `source_note`, chapters/topics/subtopics, source type, approval, teaching-time estimates, extraction runs; NCERT 6-10 contents; OCR decomposition code | **Altura classes 1-5 blocked** on the contents pages (OQ-9); registry has no explicit academic-year, page-reference or review-status column set verified; nothing was invented |
| 8 Multi-tenancy and integrity | Partial | `school_id` from the signed-in user on every query; cross-school tests for plan, locks, calendar; route policy row for every route; audit log; version checks and `opId` idempotency; WAL and busy timeout rules; `docs/compliance.md` states it makes no legal-compliance claim | **Restore drill never run** (log says "Not yet run"); the two SQLite stores keep Cloud Run at one instance (R-A1 not done); parent-child and privilege-escalation tests exist but were not re-run in full; DPDP review is the owner's |
| 9 UI/UX | Partial | Screenshots at 390 and 1280 px for each new screen in the project files; design-token test; Hindi strings | No real Android device or slow-network test; no low-end phone performance measurement; accessibility not audited |
| 11 Mandatory tests | Partial | See the table below | See below |
| 12 End-to-end demo | Partial | See the 20-step table | Not against a deployed backend or the Flutter UI |
| 13 CI/CD | Partial | `deploy-gcp.yml`: backend tests with a real Postgres service, Flutter analyze and test, Cloud Build image, Cloud Run deploy via Workload Identity (no key), `/health` must report the deployed commit, web deploy; `uv.lock` pins Python deps | Tests run **only on push to `master`**: no `pull_request` trigger, so a PR is not gated before merge. No staging environment or deploy. No secret-scanning, dependency-audit or container-scan step. `scripts/smoke_live.py` exists but no workflow runs it. Rollback is "redeploy a revision by hand"; no tested procedure. Workflow edits are the owner's |
| 14 Observability | Partial | Structured logs, error tracking with the build commit (`api/error_tracking.py`), `docs/monitoring.md` alert policies (uptime, 5xx, latency, new error groups), runbook | The alert policies are instructions, not shown to be created in the new GCP project; no metric or alert for AI provider usage or AI cost (no token accounting found in `llm/`); no alert on failed background jobs, schedule generation or notification delivery |
| Cost model | Partial | 1 school about 90-110 USD/month and 10 schools 100-150 USD/month, labelled estimated (list prices, not billed); measured latency at 10 and 100 schools | 100 and 1000 schools not estimated; the 1000-school probe not finished; prices not read from the actual billing account; budget alert not created (owner); AI-token and notification assumptions absent |

### Section 11: mandatory test scenarios

| Scenario | Status | Where |
|---|---|---|
| Four/five/six-day weeks, overlapping holidays, half days, compensatory days | Done | `test_macro_plan_engine.py`, `test_macro_plan_store.py`, `test_calendar_days.py` |
| Mid-year start and year boundaries, fractional loads, buffer continuity, daily caps, conflicting workloads, carryover, vacation, insufficient capacity | Done | `test_macro_plan_engine.py`, `test_macro_plan_store.py` |
| Different bell schedules | Partial | per-section bell schedules existed before; no macro-specific test found |
| Teacher absence, substitutes, regeneration | Done | `test_cover_routes.py` (leave to substitution, closure owes periods), `test_macro_end_to_end.py` (holiday regenerates) |
| PA cushions, summative blocking, plan vs actual, lock immutability, insufficient bank, total marks, answer-key verification | Partial | cushions, blocking, immutability, refusal tested; a real paper from a lock is not (stubbed); marks/answer key tested on the older engine |
| Unreleased exam confidentiality | Partial | answer-key and file routes are staff-only by policy; student paper visibility is covered by older tests not run here |
| Role login, assigned-class filtering, subtopic completion, duplicates, concurrent taps, buffers, recalculation, student/parent sync, notification dedupe | Done | `test_syllabus_routes.py`, `test_macro_security.py`, `test_macro_end_to_end.py` |
| Offline update sync | **Not built** | writes are not queued |
| Cross-school, unauthorised teacher, student-key access, parent access, escalation, malformed input | Done for the new routes | `test_macro_security.py`; older routes by `test_security_review_2026_10.py` |
| File upload validation, rate limiting | Partial | ClamAV sidecar and upload harness (PRs #204/#205, prod uploads paused until the sidecar runs); `test_rate_limit.py` |
| Public-repository secret scanning | **Not built** | no scanner in CI or tests |
| Cold starts, concurrent load, DB connection exhaustion, failed background jobs and retries | **Not built / not measured** | `scale-and-cost.md` says concurrency and cold starts are untested |
| Backup restoration | Not run | `scripts/restore_drill.sh` exists; runbook log empty |
| Deployment rollback, migration compatibility | Partial | by-hand records exist in `deploy-by-hand.md`; no automated test |

## Section 12: the 20-step demo, as run

`tests/test_macro_end_to_end.py::test_the_demo_from_settings_to_a_holiday_that_changes_nothing_published`
**passes** (in the 179 above). It runs against the real FastAPI app and stores through an in-process client,
on a synthetic school, with sign-ins made by fixtures. It does not drive the Flutter screens and it does not
touch a deployed service. Its own docstring says it covers steps 5-20.

| # | Step | Result | Why |
|---|---|---|---|
| 1 | Principal signs in | Not in the test | the principal is a fixture token; auth has its own tests |
| 2 | Calendar upload | Not in the test | `test_calendar_import.py` and `test_calendar_pdf.py` pass separately |
| 3 | Monthly working days | **Pass** | `calendar-summary`: 12 months, teaching days above zero |
| 4 | Configure norms | **Pass** | settings saved (200) |
| 5 | Apply the 17-subject template | Partial | saves a 4-row config; no real template exists (OQ-3) |
| 6 | Validate capacity | Partial | the save succeeds; the refusal of impossible configs is in separate tests |
| 7 | Generate annual schedule | **Pass** | plan: teaching + buffer = periods, buffers above zero |
| 8 | April-June monthly schedules | Partial | first month and first lesson asserted, not April to June |
| 9 | Teacher signs in | Partial | fixture token |
| 10 | Teacher views assigned class | **Pass** | progress read as the class teacher |
| 11 | Complete subtopics | **Pass** | chapter 1 finished in both sections; 3 subtopics complete |
| 12 | Progress recalculated | **Pass** | counts and chapter status asserted |
| 13 | Buffer usage updated | Partial | pace status checked only to be one of three values; no change in buffer asserted |
| 14 | Publish exam syllabus lock | **Pass** | locked, 64-char hash, only the finished chapter |
| 15 | Paper and answer key from the lock | Not in the test | the paper planner is stubbed in `test_syllabus_routes.py`; nothing generates a real paper from a lock |
| 16 | Student sees synced progress | **Pass** | |
| 17 | Parent sees authorised info | **Pass** | only their child; locked scope visible |
| 18 | Principal sees coverage, capacity, delay alerts | Not in the test | no assertion on a principal's overview |
| 19 | Holiday or teacher absence | Partial | a holiday (closure) only; absence is covered by `test_cover_routes.py`, not in the chain |
| 20 | Recalculate keeping work and the lock | **Pass** | nothing planned on the holiday, signed-off work kept, lock hash unchanged, no second notice |

Tally: **10 pass, 6 partial, 4 not in the test (1, 2, 15, 18).**

## Top gaps, in order of effect

1. **No PR gate.** CI runs only after merge to `master`, which deploys; a broken PR is found after it ships.
   (Owner: `.github/workflows/`.)
2. **Nothing is shown live.** The ledger's Deployed column is "no" for most rows; the cloud container cannot
   reach the Cloud Run URL, so `/health` was not checked in this audit.
3. **Step 15 is untested for real**: no test builds a paper and answer key from a lock.
4. **Offline sign-off sync is not built**, and the mandate lists it.
5. **School data is missing**: the 17-subject allocations (OQ-3), Altura contents (OQ-9), grades 9-10 and
   2026-27 calendars (OQ-11), and answers to OQ-1, 2, 5, 7, 8, 10. These cap how "Done" 6.2, 6.8, 6.9 and 7
   can be.
6. **No staging, no secret scan, no dependency audit, no AI-cost metering, no restore drill, no concurrency
   or cold-start test.** Staging, the budget alert and the OCR engine in the image are owner decisions.
7. **Cost model** stops at 10 schools, and no price was read from the billing account.

## Not verified in this audit

- The deployed service, `/health` commit, and the web console (container network blocks them).
- The full backend suite and the Flutter analyze and test gates.
- Any behaviour in the running Flutter app.
- Claims in older docs for requirements outside the macro-scheduler work (6.17, parts of 6.15, section 8
  beyond the new routes) are carried from `traceability.md`, not re-checked.
- The mandate's tooling and authentication steps (§4) are session setup, not repository state, and are not
  graded here.
