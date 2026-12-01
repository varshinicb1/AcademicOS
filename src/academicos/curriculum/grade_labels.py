"""Class names as a school writes them, and the number AcademicOS keeps (ERP-5).

A grade is a whole number: 1 to 12 for classes, and 0, -1 and -2 for UKG, LKG and Nursery, so the
order of classes is the order of the numbers and nothing below Class 1 needs a table of its own.
`parse_grade` reads what a school's sheet says ("10th", "Class 5", "VIII", "LKG", "ukg") and
`grade_label` writes it back for screens and receipts ("LKG", "10").
"""
from __future__ import annotations

import re
from typing import Optional

MIN_GRADE, MAX_GRADE = -2, 12
PRE_PRIMARY = {-2: "Nursery", -1: "LKG", 0: "UKG"}
_NAMES = {"nursery": -2, "nur": -2, "pre nursery": -2, "prenursery": -2, "pre-nursery": -2, "playgroup": -2,
          "play group": -2, "lkg": -1, "lower kg": -1, "lower kindergarten": -1, "kg1": -1, "kg 1": -1, "kg-1": -1,
          "ukg": 0, "upper kg": 0, "upper kindergarten": 0, "kg2": 0, "kg 2": 0, "kg-2": 0}
_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10, "xi": 11,
          "xii": 12}
_WORDS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
          "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12}


def grade_label(number: int) -> str:
    """"LKG" for -1, "10" for 10. The word "Class" is left to the screen, which adds it to numbers only."""
    return PRE_PRIMARY.get(number, str(number))


def parse_grade(text: str) -> Optional[int]:
    """The grade a school's cell means, or None when it is not one. Accepts 10, 10th, 1st, Class 5,
    Std. 8, VIII, Tenth, LKG, UKG, Nursery. Never guesses: "11/12" or "Hall" is None."""
    t = re.sub(r"^(class|std\.?|standard|grade)\s*", "", (text or "").strip().lower()).strip(" .")
    if not t:
        return None
    if t in _NAMES:
        return _NAMES[t]
    if t in _WORDS:
        return _WORDS[t]
    if t in _ROMAN:
        return _ROMAN[t]
    m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?", t)
    if m:
        n = int(m.group(1))
        return n if 1 <= n <= MAX_GRADE else None
    return None


def split_class_section(text: str) -> tuple[Optional[int], str]:
    """"2nd-UTKARSH" -> (2, "UTKARSH"); "LKG TULIP" -> (-1, "TULIP"); "10" -> (10, ""). The grade is None
    when the front of the text is not a class."""
    t = (text or "").strip()
    for sep in ("-", " ", "/", "_"):
        if sep in t:
            head, tail = t.split(sep, 1)
            g = parse_grade(head)
            if g is not None:
                return g, tail.strip()
    return parse_grade(t), ""
