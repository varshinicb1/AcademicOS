# The school's 2027-28 calendar (grades 1-8): what the import did with it

The school sent its calendar on 1 December as two PDFs: a month-by-month calendar with a list of dates beside
each month (A), and a one-sheet planner with a column per month (B). A also carries the school's own table of
working and teaching days per month and its exam and PTM dates. **Nothing from either file is in this
repository or in any school's data**: they were read once, locally, against a throwaway school, to test the
import. The tests use made-up entries drawn by the tests themselves.

## What was done to read it

- **A PDF is now accepted by the import** (the `pdf` field of `calendar-import/read`, and a "Choose a PDF or
  Excel file" button on the review screen). A list that gives only the day of the month ("13-20 P.A-1 Exam")
  is read together with the month heading of its grid and written out in full, then goes through the same
  reader and the same review as pasted text (`curriculum/calendar_pdf.py`). A PDF with no text (a scan) says so
  and asks for the text or the original file; a scan is read with OCR when the server has the engine (see the ledger).
- **Four reader fixes the real file showed** (`curriculum/calendar_ingest.py`):
  1. "2nd Saturday" / "4th Saturday" lines (24 of them) are the alternate-Saturday off. They are shown but
     unticked, with a note to set the calendar's rule instead.
  2. "New Academic Session Begins" and "School Reopens" are markers, not closed days: shown, unticked, with a
     note to add the summer vacation as its own entry if the school was shut before the reopening date.
  3. "P.A-1" (with a dot) is a periodic assessment, a paper, listed but never added; "P.A-1 PTM" is a
     meeting (an event), and "S.A-1" with a dot is a summative exam.
  4. Festival names with no "holiday" word (Maha Shivaratri, Ramzan, Ugadi, Bakrid, Bonalu, Vratham, Jayanti
     days, May Day, New Year, and so on) were all guessed as "holiday, check it"; they are now recognised.

## What imported cleanly

Measured with a local script against calendar A (year 15 Mar 2027 to 14 Mar 2028, Sunday off, 2nd and 4th
Saturday off, grades 1-8): 76 dated entries read; 46 ticked and ready, 25 shown unticked (the Saturday offs,
the two markers, four periodic papers), and 6 flagged "falls outside the academic year" (dates in early March
2027 before the session starts, and in March 2028 after it ends). Every date matched the school's own exam and
PTM table. Calendar B, read by cell, agrees with A on every dated entry; the only differences are exam days
that B does not print on Sundays and Saturday offs inside an exam range.

## Counts against the school's own table (A, page 3)

Applying the 47 entries (the 46 plus one summer vacation entry added by hand) and asking the calendar for each
month:

| Month | School working / teaching | System working / teaching | |
|-------|---------------------------|---------------------------|---|
| Mar 2027 | 12 / 12 | 12 / 12 | match |
| Apr | 20 / 20 | 20 / 20 | match |
| May | (blank) | 0 / 0 | the vacation |
| Jun | 15 / 15 | 15 / 15 | match, once the vacation is added |
| Jul | 25 / 24 | 25 / 25 | teaching differs (OQ-12) |
| Aug | 20 / 20 | 20 / 20 | match |
| Sep | 20 / 12 | 21 / 14 | working differs by one day (OQ-14); teaching differs by two |
| Oct | 15 / 14 | 15 / 15 | teaching differs (OQ-12) |
| Nov | 24 / 24 | 24 / 24 | match |
| Dec | 24 / 21 | 24 / 24 | teaching differs (OQ-12) |
| Jan 2028 | 19 / 19 | 19 / 19 | match |
| Feb | 22 / 15 | 22 / 16 | teaching differs (OQ-12) |

Working days match in ten of eleven months. Before the Republic Day fix below, January did not, which is why
the check was worth doing: the PDF reader had cut the last line of a month's list when it sat level with the
next month's heading (fixed, with a test).

## What needed a manual fix, or a decision

- **The summer vacation is not an entry in the calendar.** Add one entry by hand (OQ-13).
- **PTM and Annual Day**: the school's table does not count them as teaching days; the system keeps an event
  as a teaching day (OQ-12). Not changed in code: it is the school's rule to state.
- **September** (OQ-14) and the **alternate-Saturday rule** and the grades this covers (OQ-15).
- The six outside-the-year dates are unticked by hand; the calendar's academic year decides.
- The file ends with "The New Academic Session begins on 15-03-2028" and a March 2028 block with its own
  exam and PTM dates: those belong to the next year's calendar.

## Left undone

Applying these dates to a real school (the principal does that from the review screen); OCR on a real scan (only a drawn test scan has been read)
calendars; a calendar for grades 9-10; the 2026-27 year.
