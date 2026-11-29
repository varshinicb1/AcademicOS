# Macro-scheduler and portals: the 20-step end-to-end demo

The script for UAT (Dec 5-15) and the owner's walk-through. Run it on a **local backend with a fresh data
root and a made-up school** (AGENTS.md 2.2): never sign in on the live site, and never use real school or
student data.

```bash
export ACOS_DATA_ROOT=$(mktemp -d) ACOS_PRINCIPAL_BOOTSTRAP_KEY=local-demo-only
python -m academicos.cli serve --port 8010
cd frontend && flutter run -d chrome --dart-define=ACADEMICOS_API=http://localhost:8010/api/v1
```

Each step names the screen, the route behind it, and what to check. "Provisional" values are the defaults
in [open-questions.md](open-questions.md): the demo uses them, labelled, until the school answers.

## Phase 1: the principal sets up the year (MS-1..MS-8)

1. **Register the school.** Sign up as the principal with the local bootstrap key. Accept the pilot
   agreement. *Check:* the workspace opens.
2. **Year, classes and sections.** Setup: create the academic year, then classes 1-10 with sections
   (for example 9-A and 9-B). *Check:* the sections are listed.
3. **Calendar.** Setup, Calendar: set the weekly off, add a holiday that spans several days, and add a
   half day. Optionally import the holiday sheet (Excel/CSV). *Check:* the holiday counts once.
4. **Books.** Pick the edition for each subject (NCERT 6-10). *Check:* the chapter list is the book's
   printed contents.
5. **Planning settings** (`/school/planning-settings`, `PUT /curriculum/macro/settings`):
   - set the week (days, periods, minutes);
   - enter the subject table with one 0.5 pair in an alternating group and a daily limit;
   - press **Check**. *Check:* an over-full week is named with a reason, and nothing is saved.
6. **Save the settings.** *Check:*
   - every unconfirmed policy shows "Provisional - not yet confirmed by the school";
   - a second browser tab saving an older copy gets the reload prompt (409);
   - the version history lists both versions.
7. **Teachers and timetable.** Invite two teachers, give them their classes, and solve the timetable.
   *Check:* no day has more of a subject than its daily limit.
8. **Macro calendar** (`/school/macro-calendar`, `GET /curriculum/macro/calendar-summary`). *Check:*
   - each month shows calendar days, offs, holidays, exam days and teaching days;
   - the year's teaching weeks are shown.
9. **A class's year plan** (`GET /curriculum/macro/plan`). Choose 9-A Science. *Check:*
   - each month card has teaching, buffer and assessment periods;
   - a lesson that crosses a month says where it continues;
   - about one period in six is buffer.
10. **Summative exam days** (`POST /curriculum/macro/summative-blocks`). Preview, confirm, apply.
    *Check:* the plan moves its lessons out of the new exam days and keeps the buffers.

## Phase 2: the teacher teaches and signs off (MS-12..MS-15)

11. **My syllabus** (`/school/my-syllabus`, `GET /curriculum/syllabus/progress`). Sign in as the 9-A
    Science teacher. *Check:* the page opens on their own class and subject, with the pace notice and the
    month roadmap.
12. **Sign off subtopics** (`PUT /curriculum/syllabus/progress`):
    - mark one Done, one In progress and one Partly done;
    - try Deferred without a reason, which is refused, then with one;
    - switch the network off and press Try again. *Check:* the retry sends the same `opId` and nothing is
      recorded twice.
13. **A finished chapter.** Mark the rest of chapter 1 Done. *Check:* the chapter shows Done, and students
    and parents of 9-A get one "chapter completed" notice.
14. **Pace and recalculation** (`POST /curriculum/syllabus/recalculate`). *Check:*
    - when behind, the notice says how many periods behind and how many buffers are left;
    - **Recalculate my plan** re-plans from today and keeps what is signed off.

## Exams: the syllabus lock (MS-9, MS-10)

15. **Draft a scope** (`/school/exam-syllabus`, `POST /curriculum/syllabus/locks`). As the principal,
    create "Unit test 2 - Science" for class 9 with a cutoff date and the basis "completed". *Check:*
    - only chapters completed in every section are ticked;
    - partly taught chapters are listed as a warning.
16. **Lock it** (`POST .../locks/{id}/lock`). *Check:*
    - the scope is read-only and has a version and a checksum;
    - students and parents get one "exam syllabus published" notice.
17. **A paper from the lock** (`POST /papers/generate-from-template` with `syllabusLockId`). *Check:*
    - the paper uses only the locked chapters;
    - asking for questions outside the scope is refused, not quietly widened.
18. **Reopen with a reason** (`POST .../locks/{id}/unlock`). *Check:*
    - no reason is refused;
    - with a reason, a new draft version appears and the old one is kept as superseded.

## Phase 3: students and parents (MS-16, MS-17)

19. **Student** (`/school/my-syllabus-progress`, `GET /curriculum/syllabus/class-tracker`). *Check:*
    - it is labelled class completion, not mastery;
    - it shows each subject's percent and chapter statuses;
    - only the locked scope is shown, never a draft.
20. **Parent** (My children, Syllabus tab). *Check:*
    - the parent sees the same for their own child only;
    - another family's child gives an error;
    - the inbox has the chapter and exam-scope notices from steps 13 and 16.

## What the demo does not show yet

- AI or PDF extraction of the calendar (MS-1): the calendar is entered or imported from a sheet.
- The principal's real 17-subject allocations (OQ-3) and the finalised calendar (OQ-11).
- Altura books for classes 1-5 (OQ-9).
