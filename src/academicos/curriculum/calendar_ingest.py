"""Reading a school's academic calendar from text, for a person to review (MS-1).

The input is the calendar as lines of text: pasted from a document, or the rows of a CSV or Excel
sheet joined into lines. Each line with a date (or a range of dates) becomes a *proposal*: a date
or range, a name, and the kind of day it looks like. The proposal is only a draft. Nothing here
writes to the calendar, and nothing is guessed silently: a line the reader is unsure of says so,
a line that cannot be a valid calendar entry says why and is left out, and the person confirms or
edits every entry before it is applied (the route re-checks each one then).

No AI is involved: dates and kinds are read by fixed rules, so the same text gives the same
proposals. Scanned or PDF calendars need their text read first (OCR or copy); an extractor behind
`llm/base.py` can feed this reader later without changing the review step.

Days that need a detail the text rarely holds are proposed with that detail missing, and flagged:
a half day needs its last period, a compensatory working day the weekday whose timetable it runs.
A periodic assessment is a paper, not a block on the calendar, so it is listed and left out."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from . import calendar as calendar_mod

MAX_LINES = 400

_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_DAYNUM = r"(\d{1,2})(?:st|nd|rd|th)?"

# 15-17 Aug 2026, 15 to 17 August
_DAY_RANGE = re.compile(rf"\b{_DAYNUM}\s*(?:-|–|—|to|till|until)\s*{_DAYNUM}\s+{_MON},?(?:\s+(\d{{4}}))?", re.I)
_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DMY = re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4}|\d{2})\b")
_D_MON = re.compile(rf"\b{_DAYNUM}\s+{_MON},?(?:\s+(\d{{4}}))?", re.I)
_MON_D = re.compile(rf"\b{_MON}\s+{_DAYNUM},?(?:\s+(\d{{4}}))?\b", re.I)
_RANGE_WORDS = re.compile(r"\s(?:-|–|—|to|till|until)\s", re.I)
_LAST_PERIOD = re.compile(r"(?:till|until|after|upto|up to|last period)\s*(?:period\s*)?(\d{1,2})\b", re.I)
_TIMETABLE_OF = re.compile(r"\b(monday|tuesday|wednesday|thursday|friday|saturday)\s+(?:time ?table|schedule)", re.I)
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

# Order matters: the first rule that matches decides. (kind, strong?, pattern)
_RULES: list[tuple[str, bool, re.Pattern]] = [
    ("event", True, re.compile(r"\bptm\b|parent[- ]?teacher", re.I)),              # before the paper rule: "P.A-1 PTM" is a meeting
    ("periodic_assessment", True, re.compile(r"periodic assessment|\bp\.?\s?a[- ]?\d\b|\bpt[- ]?\d\b|unit test|class test|cycle test", re.I)),
    ("half_day", True, re.compile(r"half[- ]?day|early dismissal|early closure|short day", re.I)),
    ("working_day", True, re.compile(r"compensat|working (?:saturday|sunday|day)|make[- ]?up (?:day|saturday|sunday)", re.I)),
    ("exam_window", True, re.compile(r"summative|\bs\.?\s?a[- ]?\d\b|term[- ]?\d? exam|half[- ]?yearly|annual exam|final exam|"
                                    r"pre[- ]?board|board exam|revision|examination|\bexams?\b", re.I)),
    ("event", True, re.compile(r"annual day|sports day|function|competition|\bfest\b|"
                               r"workshop|orientation|\bevent\b|assembly|open house|field trip|excursion", re.I)),
    ("public", True, re.compile(r"independence|republic day|gandhi|diwali|deepavali|dussehra|dasara|dussera|dusshera|\bholi\b|"
                                r"\beid\b|christmas|good friday|ram navami|rama navami|janmashtami|raksha|ganesh|onam|pongal|"
                                r"makar sankranti|lohri|baisakhi|vaisakhi|mahavir|buddha|guru nanak|muharram|ambedkar|jayanti|"
                                r"shivaratri|shivratri|ramzan|ramadan|bakrid|ugadi|dasami|dashami|vinayaka|chavithi|chaturthi|"
                                r"bathukamma|bonalu|vratham|vratam|boxing day|new year|may day|bhogi|karthika|"
                                r"public holiday|gazetted", re.I)),
    ("school", True, re.compile(r"vacation|summer break|winter break|autumn break|term break|school holiday|"
                                r"closed|no school|foundation day", re.I)),
    ("holiday", True, re.compile(r"holiday|\bbreak\b|\boff\b", re.I)),
]

# A label that is only "2nd Saturday": the school's alternate-Saturday off, which the calendar already holds
# as a rule, not a date to add one by one. A label that names a festival as well ("Holi (2nd Saturday)") is not this.
_SATURDAY_RULE_LABEL = re.compile(r"^\s*(?:the\s+)?(?:\d(?:st|nd|rd|th)|first|second|third|fourth|fifth)\s+saturdays?\s*$", re.I)
# A label that marks a date the school year turns on, not a day that is closed.
_MARKER_LABEL = re.compile(r"new (?:academic )?(?:session|year)\s+begins|school\s+re-?opens?|re-?opening|session\s+(?:starts|begins)|"
                           r"first day of school|last working day|last day of school", re.I)


@dataclass
class Proposal:
    line: int
    source: str
    date: Optional[str] = None
    end_date: Optional[str] = None
    label: str = ""
    kind: Optional[str] = None
    last_period: Optional[int] = None
    timetable_weekday: Optional[int] = None
    grades: Optional[list[int]] = None
    confidence: str = "high"            # high | low: low means the kind is a guess
    include: bool = True                # the box the reviewer starts with
    issues: list[str] = field(default_factory=list)       # fix these before applying
    notes: list[str] = field(default_factory=list)        # worth knowing, not blocking


def _month(name: str) -> int:
    return _MONTHS[name[:3].lower()]


def _resolve_year(month: int, day: int, year_start: date, year_end: date, explicit: Optional[str]) -> Optional[date]:
    """The date, in the academic year when the text gives no year: a year runs across two calendar years."""
    if explicit:
        y = int(explicit)
        y = y + 2000 if y < 100 else y
        candidates = [y]
    else:
        candidates = [year_start.year, year_end.year]
    for y in dict.fromkeys(candidates):
        try:
            d = date(y, month, day)
        except ValueError:
            continue
        if explicit or year_start <= d <= year_end:
            return d
    return None


def _dates_in(line: str, year_start: date, year_end: date) -> tuple[list[date], str, list[str]]:
    """The dates a line names (one, or the two ends of a range), the line with them taken out, and any
    problem reading them (an impossible date such as 31 Feb)."""
    problems: list[str] = []
    found: list[tuple[int, date]] = []
    rest = line

    def take(pattern: re.Pattern, build) -> None:
        nonlocal rest
        for m in list(pattern.finditer(rest)):
            try:
                ds = build(m)
            except ValueError:
                problems.append(f"{m.group(0).strip()!r} is not a real date")
                ds = None
            if ds:
                found.extend((m.start(), d) for d in ds)
            rest = rest[:m.start()] + " " * (m.end() - m.start()) + rest[m.end():]

    def day_range(m):
        a = _resolve_year(_month(m.group(3)), int(m.group(1)), year_start, year_end, m.group(4))
        b = _resolve_year(_month(m.group(3)), int(m.group(2)), year_start, year_end, m.group(4))
        if a is None or b is None:
            raise ValueError
        return [a, b]

    def iso(m):
        return [date(int(m.group(1)), int(m.group(2)), int(m.group(3)))]

    def dmy(m):
        y = int(m.group(3))
        return [date(y + 2000 if y < 100 else y, int(m.group(2)), int(m.group(1)))]      # day first, as in India

    def d_mon(m):
        d = _resolve_year(_month(m.group(2)), int(m.group(1)), year_start, year_end, m.group(3))
        if d is None:
            raise ValueError
        return [d]

    def mon_d(m):
        d = _resolve_year(_month(m.group(1)), int(m.group(2)), year_start, year_end, m.group(3))
        if d is None:
            raise ValueError
        return [d]

    take(_DAY_RANGE, day_range)
    take(_ISO, iso)
    take(_DMY, dmy)
    take(_D_MON, d_mon)
    take(_MON_D, mon_d)
    found.sort(key=lambda p: p[0])
    return [d for _, d in found], rest, problems


def _clean_label(rest: str) -> str:
    label = _RANGE_WORDS.sub(" ", " " + rest + " ")
    label = re.sub(r"^\s*(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\b[,.]?\s+", " ", label, flags=re.I)
    label = re.sub(r"[|;,\t]+", " ", label)
    label = re.sub(r"\s+", " ", label).strip(" -–—:.\"'")
    if label.count("(") > label.count(")"):
        label += ")"
    elif label.count(")") > label.count("("):
        label = label.rstrip(") ")
    return label


def _classify(label: str, prop: Proposal) -> None:
    if _SATURDAY_RULE_LABEL.match(label):
        prop.kind = "holiday"
        prop.include = False
        prop.notes.append("This is the school's alternate-Saturday off. Set the calendar's alternate-Saturday rule "
                          "instead of adding each date; tick it only if one Saturday is a one-off.")
        return
    if _MARKER_LABEL.search(label) and not re.search(r"holiday|closed|vacation", label, re.I):
        prop.kind = "event"
        prop.include = False
        prop.notes.append("This marks a date; it is not a closed day. The year's start and end are set on the "
                          "academic year, so it is left unticked.")
        if re.search(r"re-?open", label, re.I):
            prop.notes.append("If the school was shut before this date (a summer vacation), add that break as its own "
                              "entry; the calendar does not list it unless it names it.")
        return
    for kind, _strong, pattern in _RULES:
        if pattern.search(label):
            prop.kind = kind
            return
    prop.kind = "holiday"
    prop.confidence = "low"
    prop.notes.append("The text does not say what kind of day this is; it is proposed as a holiday. Check it.")


def read_calendar(text: str, *, year_start: str, year_end: str) -> list[Proposal]:
    """One proposal per line that names a date. Lines with no date (titles, headings) are skipped."""
    ys, ye = date.fromisoformat(year_start), date.fromisoformat(year_end)
    proposals: list[Proposal] = []
    for number, raw in enumerate(text.splitlines()[:MAX_LINES], start=1):
        line = raw.strip().lstrip("﻿")
        if not line:
            continue
        dates, rest, problems = _dates_in(line, ys, ye)
        if not dates and not problems:
            continue
        prop = Proposal(line=number, source=line)
        proposals.append(prop)
        if problems:
            prop.issues.extend(problems)
            prop.include = False
            continue
        if len(dates) > 2:
            prop.issues.append("This line names more than two dates; put each day or range on its own line.")
            prop.include = False
            continue
        start, end = dates[0], dates[-1]
        if end < start:
            prop.issues.append(f"The range ends ({end.isoformat()}) before it starts ({start.isoformat()}).")
            prop.include = False
            continue
        prop.date = start.isoformat()
        prop.end_date = end.isoformat() if end != start else None
        prop.label = _clean_label(rest)
        if not prop.label:
            prop.issues.append("This entry has no name; type one.")
        _classify(rest, prop)
        _fill_details(prop, rest)
        if prop.issues:
            prop.include = False
    return proposals


def _fill_details(prop: Proposal, text: str) -> None:
    if prop.kind == "periodic_assessment":
        prop.include = False
        prop.notes.append("A periodic assessment is a paper, not a block on the calendar, so it is not added here. "
                          "Set it up with the planning settings and the paper's date.")
    elif prop.kind == "half_day":
        m = _LAST_PERIOD.search(text)
        if m and 1 <= int(m.group(1)) <= calendar_mod.MAX_PERIOD:
            prop.last_period = int(m.group(1))
        else:
            prop.issues.append("Say after which period the day ends (lastPeriod): a half day keeps periods 1 to that one.")
    elif prop.kind == "working_day":
        m = _TIMETABLE_OF.search(text)
        if m:
            prop.timetable_weekday = _WEEKDAYS.index(m.group(1).lower())
        else:
            prop.issues.append("Choose the weekday whose timetable this working day runs.")
        if prop.end_date:
            prop.issues.append("A compensatory working day is one day; put each day on its own line.")


def check(prop: Proposal, *, year_start: str, year_end: str, calendar, year_grades: set[int],
          existing: list) -> None:
    """Validate a proposal the way the calendar will, and set aside what is already there or listed twice.
    Overlapping closed days are fine: the calendar counts a day once however many entries close it."""
    if prop.kind in (None, "periodic_assessment") or prop.date is None:
        return
    try:
        calendar_mod.validate_holiday(
            date_=prop.date, end_date=prop.end_date, kind=prop.kind, year_start=year_start, year_end=year_end,
            last_period=prop.last_period, grades=prop.grades, timetable_weekday=prop.timetable_weekday,
            calendar=calendar, year_grades=year_grades)
    except ValueError as e:
        msg = str(e)
        if msg not in prop.issues:
            prop.issues.append(msg)
    if prop.issues:
        prop.include = False
        return
    start, end = prop.date, prop.end_date or prop.date
    for h in existing:
        same = h.date == prop.date and (h.end_date or h.date) == end and h.kind == prop.kind \
            and h.label.strip().lower() == prop.label.strip().lower()
        if same:
            prop.include = False
            prop.notes.append("Already on the calendar; it will not be added again.")
            return
        if h.kind in calendar_mod.CLOSURE_KINDS and prop.kind in calendar_mod.CLOSURE_KINDS \
                and h.date <= end and (h.end_date or h.date) >= start:
            prop.notes.append(f"Overlaps {h.label} ({h.date}); the shared days are counted once.")
