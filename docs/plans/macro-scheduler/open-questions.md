# Macro-scheduler: open school decisions

Nothing below is decided in code. Each has a provisional default that the settings screen and the
`provisional` field of `GET /curriculum/macro/settings` label until the school confirms it. Update a row
with the answer, who gave it and the date; then remove the value from `PROVISIONAL_DEFAULTS` handling for
that school by saving its own settings.

| ID | Question for the principal | Why it matters | Provisional default | Status |
|----|----------------------------|----------------|---------------------|--------|
| OQ-1 | Do Grade 1 English's 180 periods include buffer and exam periods, or are they teaching only? | Decides whether 180 is the capacity the buffers come out of, or the teaching need | Treated as an example only; capacity comes from the timetable and calendar | open |
| OQ-2 | Is the 22/16/20/12/20 lesson split one term or the whole year's syllabus? | Sets the lesson estimates for Grade 1 English | Not loaded; used only as a test fixture | open |
| OQ-3 | The exact grade-wise periods for all 17 subjects and activities, with names | The one-click template and every class's matrix | No allocation invented; the settings screen starts from the school's own entries | open, needed before the demo |
| OQ-4 | Does the 50-period week (and its days x periods shape) apply to every grade? | Grade-specific norms | Each grade inherits the school default until it has its own | open |
| OQ-5 | Alternating subjects (FL/RA, GK/ME): do they alternate by period actually held (a holiday delays the turn) or by calendar week (week A / week B, a holiday week loses the turn)? Which subject starts, from which date? | Which subject a period belongs to | By period held; the first listed subject starts on the first shared period | open |
| OQ-6 | The buffer rule: 5 teaching + 1 buffer for every subject and grade? Counted per subject? | Buffer placement | 5 + 1 per subject, counted over that subject's own periods for the year | open |
| OQ-7 | PA cushion scope: 1 revision + 1 exam period per subject per PA, taken from that subject's own periods? For every PA? | PA reservations | Yes, for every published paper that falls outside a summative exam window | open |
| OQ-8 | Summative exams: dates, and 6 revision + 6 exam days for every grade? Are revision days working days only? | Exam windows | 6 + 6 working days, applied only when the principal presses Apply | open |
| OQ-9 | Altura textbook editions for classes 1-5 (titles, edition year, contents) | Book registry, lesson estimates | No Altura content invented; books need to be provided | open |
| OQ-10 | Who approves an exam syllabus lock (principal, HOD, class teacher), and may it be unlocked after papers are printed? | Lock workflow | Principal or an exams admin locks; unlocking needs a reason and makes a new version | open |
| OQ-11 | The finalized academic calendar file (2026-27 or 2027-28?) | Every working-day count | None loaded | received 1 Dec: the 2027-28 calendar for grades 1-8, as two PDFs. Read and checked (see [calendar-2027-28-findings.md](calendar-2027-28-findings.md)); not loaded into any school. Grades 9-10 and the 2026-27 year are still open |
| OQ-12 | Do a parent-teacher meeting day and the Annual Day count as teaching days? | The school's own working-days table takes them out of "teaching" (July, October, December, February); the calendar keeps an event as a teaching day | Events stay teaching days; the difference is shown in the findings page | open |
| OQ-13 | What are the summer vacation's first and last day? The calendar gives only "School reopens 10 June" and a blank May | Without it the system counts May and early June as working days | The reviewer adds it as one entry by hand | open |
| OQ-14 | September 2027 has 21 working days when the listed holidays and the weekly offs are applied, but the school's table says 20 and counts 8 summative exam days where the dates give 7. Which day is the extra off? | Working and teaching counts for September | The listed dates are used as printed | open |
| OQ-15 | Is the alternate-Saturday off the 2nd and 4th Saturday for every grade (the lists show both every month)? Is there a calendar for grades 9 and 10? | The weekly-off rule and which grades this calendar covers | `2nd,4th`, set on the calendar, not as 24 dated entries; grades 1-8 only | open |
