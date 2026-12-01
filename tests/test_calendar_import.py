"""Reading a school's calendar into entries to review, and applying the reviewed ones (MS-1).
The reader is pure; the routes run on the cover tests' synthetic school (2026-27, Sunday off).
The sample text is made up for these tests."""
from __future__ import annotations

from datetime import date

import pytest

from test_cover_routes import BASE, w  # noqa: F401 - `w` is a fixture

from academicos.curriculum.calendar_ingest import read_calendar

MACRO = f"{BASE}/macro"
READ, APPLY = f"{MACRO}/calendar-import/read", f"{MACRO}/calendar-import/apply"
YEAR = {"year_start": "2026-04-01", "year_end": "2027-03-31"}
SUNDAY = "2026-10-25"

SAMPLE = f"""School calendar 2026-27
Mon, 15 Aug 2026 - Independence Day
2026-10-19 to 2026-10-23 Diwali break
21-26 Sep 2026 Summative Assessment 1
Half day before Diwali 18 Oct till period 4
Working Sunday {SUNDAY} (follows Monday timetable)
PA-1 06 Jul 2026
Annual Day 12 Dec
Sports day, 5th Jan
Republic Day 26/01/2027
Summer vacation 1 May to 31 May 2026
"""


def _by_label(proposals):
    return {p.label: p for p in proposals}


def test_the_reader_finds_dates_ranges_and_kinds():
    assert date.fromisoformat(SUNDAY).weekday() == 6
    got = _by_label(read_calendar(SAMPLE, **YEAR))
    assert (got["Independence Day"].date, got["Independence Day"].kind) == ("2026-08-15", "public")
    diwali = got["Diwali break"]
    assert (diwali.date, diwali.end_date, diwali.kind) == ("2026-10-19", "2026-10-23", "public")
    sa = got["Summative Assessment 1"]
    assert (sa.date, sa.end_date, sa.kind) == ("2026-09-21", "2026-09-26", "exam_window")
    assert got["Sports day"].date == "2027-01-05"                       # January falls in the year's second calendar year
    assert got["Republic Day"].date == "2027-01-26"                     # day first, as written in India
    assert (got["Summer vacation"].kind, got["Summer vacation"].end_date) == ("school", "2026-05-31")
    assert got["Annual Day"].kind == "event"
    assert "School calendar 2026-27" not in {p.source for p in read_calendar(SAMPLE, **YEAR)}   # a title has no date


def test_a_day_that_needs_a_detail_says_so_and_a_paper_is_left_out():
    got = {p.source.split()[0]: p for p in read_calendar(SAMPLE, **YEAR)}
    half = got["Half"]
    assert half.kind == "half_day" and half.last_period == 4 and not half.issues
    work = got["Working"]
    assert work.kind == "working_day" and work.timetable_weekday == 0
    pa = got["PA-1"]
    assert pa.kind == "periodic_assessment" and pa.include is False and "not a block on the calendar" in pa.notes[0]
    [no_period] = read_calendar("Half day 2 Nov 2026", **YEAR)
    assert no_period.kind == "half_day" and "lastPeriod" in no_period.issues[0] and not no_period.include


def test_a_line_that_cannot_be_read_is_flagged_not_guessed():
    bad = read_calendar("31 Feb 2026 Odd day\n3 Mar 4 Mar 5 Mar Three dates\n2026-06-05 to 2026-06-01 Backwards", **YEAR)
    assert [p.include for p in bad] == [False, False, False]
    assert "not a real date" in bad[0].issues[0]
    assert "more than two dates" in bad[1].issues[0]
    assert "before it starts" in bad[2].issues[0]
    [mystery] = read_calendar("Mystery thing 3 Mar 2027", **YEAR)
    assert mystery.kind == "holiday" and mystery.confidence == "low" and "Check it" in mystery.notes[0]
    [nameless] = read_calendar("2026-07-07", **YEAR)
    assert "no name" in nameless.issues[0]


def _read(w, text, who=None):
    return w.c.post(READ, json={"text": text}, headers=who or w.p)


def test_reading_writes_nothing_and_checks_each_entry_against_the_year(w):
    cal = w.store.get_calendar_for_year(w.year)
    before = len(w.store.holidays_for_calendar(cal.id))
    r = _read(w, SAMPLE + "Founders day 2 Feb 2030\n")
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(w.store.holidays_for_calendar(cal.id)) == before
    labels = {p["label"]: p for p in body["proposals"]}
    assert labels["Founders day"]["issues"] and "outside the academic year" in labels["Founders day"]["issues"][0]
    assert labels["Diwali break"]["include"] is True and not labels["Diwali break"]["issues"]
    assert body["ready"] + body["needAFix"] + body["leftOut"] == len(body["proposals"])
    assert body["needAFix"] >= 1 and body["leftOut"] >= 1                  # the paper, and the day out of the year


def test_an_entry_already_on_the_calendar_is_left_out_and_an_overlap_is_noted(w):
    assert w.c.post(f"{BASE}/academic-years/{w.year}/holidays",
                    json={"date": "2026-08-15", "label": "Independence Day", "kind": "public"},
                    headers=w.p).status_code == 200
    w.c.post(f"{BASE}/academic-years/{w.year}/holidays",
             json={"date": "2026-10-21", "label": "Bhai Dooj", "kind": "school"}, headers=w.p)
    got = {p["label"]: p for p in _read(w, SAMPLE).json()["proposals"]}
    assert got["Independence Day"]["include"] is False and "Already on the calendar" in got["Independence Day"]["notes"][0]
    assert any("Overlaps Bhai Dooj" in n for n in got["Diwali break"]["notes"]) and got["Diwali break"]["include"]


def _entries(*rows):
    return [{"date": d, "endDate": e, "label": label, "kind": k, **extra} for d, e, label, k, extra in rows]


def test_applying_is_all_or_nothing_and_checked_again(w):
    cal = w.store.get_calendar_for_year(w.year)
    before = len(w.store.holidays_for_calendar(cal.id))
    bad = _entries(("2026-08-15", None, "Independence Day", "public", {}),
                   ("2026-11-02", None, "Half day", "half_day", {}))            # no lastPeriod: the preview said so
    r = w.c.post(APPLY, json={"entries": bad}, headers=w.p)
    assert r.status_code == 422 and "Nothing was added" in r.json()["detail"] and "Entry 2" in r.json()["detail"]
    assert len(w.store.holidays_for_calendar(cal.id)) == before
    odd = w.c.post(APPLY, json={"entries": _entries(("2026-08-15", None, "X", "made_up", {}))}, headers=w.p)
    assert odd.status_code == 422


def test_applying_adds_the_reviewed_entries_once_and_is_audited(w):
    good = _entries(("2026-08-15", None, "Independence Day", "public", {}),
                    ("2026-10-19", "2026-10-23", "Diwali break", "public", {}),
                    ("2026-11-02", None, "Half day", "half_day", {"lastPeriod": 4}),
                    (SUNDAY, None, "Working Sunday", "working_day", {"timetableWeekday": 0}),
                    ("2026-08-15", None, "independence day", "public", {}))        # the same entry twice in one send
    r = w.c.post(APPLY, json={"entries": good}, headers=w.p)
    assert r.status_code == 200, r.text
    assert r.json()["added"] == 4 and r.json()["alreadyThere"] == 1
    cal = w.store.get_calendar_for_year(w.year)
    kinds = {(h.label, h.kind) for h in w.store.holidays_for_calendar(cal.id)}
    assert {("Independence Day", "public"), ("Diwali break", "public"), ("Half day", "half_day"),
            ("Working Sunday", "working_day")} <= kinds
    again = w.c.post(APPLY, json={"entries": good}, headers=w.p).json()
    assert again["added"] == 0 and again["alreadyThere"] == 5                    # a repeated send adds nothing
    from academicos.assessment.audit_log import get_audit_log
    from academicos.curriculum import routes as cr
    assert get_audit_log(cr._cfg.data_root).for_action("macro_calendar_imported")


def test_only_a_calendar_admin_reads_or_applies_and_only_for_their_school(w):
    entry = _entries(("2026-08-15", None, "Independence Day", "public", {}))
    assert _read(w, SAMPLE, w.t["ana"]).status_code == 403
    assert _read(w, SAMPLE, w.stu).status_code == 403
    assert w.c.post(APPLY, json={"entries": entry}, headers=w.t["ana"]).status_code == 403
    assert w.c.post(APPLY, json={"entries": entry}, headers=w.stu).status_code == 403
    assert w.c.post(f"{APPLY}?academicYearId={w.year}", json={"entries": entry}, headers=w.p2).status_code == 403
    assert w.c.post(f"{READ}?academicYearId={w.year}", json={"text": SAMPLE}, headers=w.p2).status_code == 403
    assert w.c.post(APPLY, json={"entries": entry}).status_code == 401


@pytest.mark.parametrize("body", [{}, {"text": "x", "xlsx": "eA=="}, {"xlsx": "not base64!!"}, {"text": "a", "extra": 1}])
def test_a_malformed_request_is_refused(w, body):
    assert w.c.post(READ, json=body, headers=w.p).status_code == 422


def test_a_calendar_that_lists_its_saturday_off_and_its_start_and_exam_marks_is_read_without_noise():
    """From the first real calendar a school sent (MS-1): alternate Saturdays are listed as dates, the session start
    is a marker, 'P.A-1' has a dot, a PTM is a meeting and festivals carry no 'holiday' word. Labels made up here."""
    text = "\n".join([
        "13 Mar 2027 2nd Saturday", "27 Mar 2027 4th Saturday", "22 Mar 2027 Holi (2nd Saturday)",
        "15 Mar 2027 New Academic Session Begins", "10 Jun 2027 School Reopens",
        "13-20 Jul 2027 P.A-1 Exam", "31 Jul 2027 P.A-1 PTM", "20-28 Sep 2027 S.A-1 Exam",
        "6 Mar 2027 Maha Shivaratri", "10 Mar 2027 Ramzan", "7 Apr 2027 Ugadi", "1 May 2027 May Day",
        "14 Apr 2027 Dr. B.R. Ambedkar Jayanti", "2 Aug 2027 Bonalu", "25 Dec 2027 Christmas (4th Saturday)",
    ])
    got = {p.label: p for p in read_calendar(text, year_start="2027-03-01", year_end="2028-02-29")}
    for label in ("2nd Saturday", "4th Saturday"):
        sat = got[label]
        assert not sat.include and any("alternate-Saturday" in n for n in sat.notes), label
    assert got["Holi (2nd Saturday)"].include and got["Holi (2nd Saturday)"].kind == "public"
    assert got["Christmas (4th Saturday)"].kind == "public"
    for label in ("New Academic Session Begins", "School Reopens"):
        assert (got[label].kind, got[label].include) == ("event", False), label
    assert any("summer vacation" in n for n in got["School Reopens"].notes)
    assert got["P.A-1 Exam"].kind == "periodic_assessment"                     # a paper, listed but never added
    assert (got["P.A-1 PTM"].kind, got["P.A-1 PTM"].include) == ("event", True)  # a meeting, not a paper
    assert (got["S.A-1 Exam"].kind, got["S.A-1 Exam"].end_date) == ("exam_window", "2027-09-28")
    for label in ("Maha Shivaratri", "Ramzan", "Ugadi", "May Day", "Dr. B.R. Ambedkar Jayanti", "Bonalu"):
        assert (got[label].kind, got[label].confidence) == ("public", "high"), label
