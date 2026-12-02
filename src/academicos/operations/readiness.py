"""Is each student's record ready for UDISE+ and APAAR? (UDISE-1, 2026-12-02.)

CBSE tells schools to create APAAR IDs and the state's UDISE+ census asks for a verified student record,
yet neither system offers school software a public API that this project could find (docs/research:
"Government and standards integration points"). So this module does the part code can do honestly: it
reads the office record AcademicOS already holds (operations/student_profile.py), says per student what is
missing or doubtful, per class how many are ready, and prepares one sheet the school's office reads
alongside the portal. It submits nothing and claims no live sync.

What it does NOT hold or ask for: an Aadhaar number (never stored), caste, religion, disability or bank
details. UDISE+ asks for some of these; they are sensitive, the school has them on its own forms, and
whether this product should hold them is a decision for the owner and counsel, not code.

Issues are `error` (a field a census or an APAAR form cannot go without) or `warning` (worth checking).
A student is READY when they have no error. Only students whose status is `active` are assessed.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Optional

# Issue code -> (severity, what to tell the office). Plain words: the office reads this, not an engineer.
ISSUES = {
    "no_profile": ("error", "No office record yet: add the admission number, birth date, gender and parent."),
    "no_admission_no": ("error", "Admission number is missing."),
    "no_dob": ("error", "Date of birth is missing."),
    "age_for_class": ("warning", "Age looks unusual for this class: check the date of birth."),
    "no_gender": ("error", "Gender is missing."),
    "no_parent_name": ("error", "Neither a father's nor a mother's name is recorded."),
    "no_parent_phone": ("warning", "No parent mobile number: the family cannot be reached for APAAR consent."),
    "apaar_id_bad": ("error", "The APAAR ID is not 12 digits."),
    "apaar_id_duplicate": ("error", "Two students carry the same APAAR ID."),
    "apaar_created_without_id": ("error", "Marked created, but the APAAR ID is not entered."),
    "apaar_not_started": ("warning", "APAAR not started: ask the family for consent."),
    "possible_duplicate": ("warning", "Another student has the same name, birth date and parent name."),
}
_APAAR_OK = {"created", "declined"}  # a finished state; the rest are work still to do


def _age_on(dob: str, today: str) -> Optional[int]:
    try:
        d, t = date.fromisoformat(dob), date.fromisoformat(today)
    except ValueError:
        return None
    return t.year - d.year - ((t.month, t.day) < (d.month, d.day))


def issues_for(profile: Optional[dict], *, grade: Optional[int], today: str) -> list[str]:
    """The issue codes for one student, from their profile and class. `possible_duplicate` and
    `apaar_id_duplicate` need the whole school, so `assess_school` adds them."""
    if profile is None:
        return ["no_profile"]
    out = []
    if not profile["admission_no"]:
        out.append("no_admission_no")
    if not profile["dob"]:
        out.append("no_dob")
    elif grade is not None and grade >= 1:
        age = _age_on(profile["dob"], today)
        # A class N child is usually N+5 (Class 1 at 6). A wide band: only the clearly odd is flagged.
        if age is not None and not (grade + 3 <= age <= grade + 9):
            out.append("age_for_class")
    if not profile["gender"]:
        out.append("no_gender")
    if not (profile["father_name"] or profile["mother_name"]):
        out.append("no_parent_name")
    if not profile["parent_phone"]:
        out.append("no_parent_phone")
    apaar_id, status = profile.get("apaar_id", ""), profile.get("apaar_status", "not_started")
    if apaar_id and not re.fullmatch(r"\d{12}", apaar_id):
        out.append("apaar_id_bad")
    if status == "created" and not apaar_id:
        out.append("apaar_created_without_id")
    if status == "not_started":
        out.append("apaar_not_started")
    return out


def assess_school(students: list[dict], *, today: str) -> dict:
    """`students`: one dict per enrolled student with `student_id`, `name`, `grade`, `section`, `profile`
    (or None). Returns the per-student result, the per-class tally and the totals."""
    rows = [s for s in students if (s["profile"] or {}).get("status", "active") == "active"]
    ids: dict[str, list[str]] = {}
    people: dict[tuple, list[str]] = {}
    for s in rows:
        p = s["profile"]
        if not p:
            continue
        if p.get("apaar_id"):
            ids.setdefault(p["apaar_id"], []).append(s["student_id"])
        if p["dob"] and s["name"]:
            key = (s["name"].strip().lower(), p["dob"], (p["father_name"] or p["mother_name"]).strip().lower())
            people.setdefault(key, []).append(s["student_id"])
    out, by_class = [], {}
    for s in rows:
        codes = issues_for(s["profile"], grade=s["grade"], today=today)
        p = s["profile"] or {}
        if p.get("apaar_id") and len(ids.get(p["apaar_id"], [])) > 1:
            codes.append("apaar_id_duplicate")
        if p.get("dob") and s["name"]:
            key = (s["name"].strip().lower(), p["dob"], (p["father_name"] or p["mother_name"]).strip().lower())
            if len(people.get(key, [])) > 1:
                codes.append("possible_duplicate")
        errors = [c for c in codes if ISSUES[c][0] == "error"]
        out.append({"student_id": s["student_id"], "name": s["name"], "grade": s["grade"], "section": s["section"],
                    "issues": codes, "ready": not errors,
                    "apaar_done": (p.get("apaar_status") in _APAAR_OK) if p else False})
        c = by_class.setdefault(s["section"], {"section": s["section"], "grade": s["grade"], "students": 0,
                                               "ready": 0, "apaar_done": 0})
        c["students"] += 1
        c["ready"] += 0 if errors else 1
        c["apaar_done"] += 1 if out[-1]["apaar_done"] else 0
    counts: dict[str, int] = {}
    for r in out:
        for c in r["issues"]:
            counts[c] = counts.get(c, 0) + 1
    ready = sum(1 for r in out if r["ready"])
    return {"students": out, "classes": sorted(by_class.values(), key=lambda c: (c["grade"] is None, c["grade"], c["section"])),
            "total": len(out), "ready": ready, "apaar_done": sum(1 for r in out if r["apaar_done"]),
            "issue_counts": counts}


SHEET_COLUMNS = ["admission_no", "name", "class", "gender", "date_of_birth", "father_name", "mother_name",
                 "parent_phone", "apaar_id", "apaar_status", "ready", "to_fix"]
