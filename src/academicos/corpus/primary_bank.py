"""Classes 1-5: where the served bank is thin, and the gate a model-written question passes to join it.

Classes 1-5 already serve questions (the NCERT textbook source, #149). What they lack is depth: most
chapters have none, and Hindi is the thinnest. This module has two jobs and no model call:

* `gap_rows`: a measured chapter-by-language gap, so the next generation run is aimed at chapters
  that serve nothing rather than at the ones that already do.
* `check_draft` / `to_record`: what a model-written class 1-5 question must satisfy, and the record
  it becomes. It is the same grounded-only rule as classes 9-10 (`bank_merge.ai_not_grounded`) plus
  the checks small children's papers need: the script of the language the question claims, no
  Latin digits in a Hindi stem, a short stem, and `metadata.reviewFlags` that tell the reviewer what to
  look at. Every record is `ai_generated`, so the merge holds it `in_review` until a school's reviewer
  approves it (QB-5). Nothing here reads or writes a student's data.
"""
from __future__ import annotations

import re
from collections import Counter

from . import cbse_blueprint as bp
from . import cbse_generate as cg

PRIMARY_GRADES = (1, 2, 3, 4, 5)
# Subjects whose bank twin is wanted in both languages; Hindi is Hindi only, English is English only.
BOTH_LANGUAGES = ("Mathematics", "EVS")
LANGUAGES = ("en", "hi")

_DEVANAGARI = re.compile("[ऀ-ॿ]")
_LATIN_LETTER = re.compile("[A-Za-z]")
_LATIN_DIGIT = re.compile("[0-9]")
_FIGURE_WORDS = re.compile(r"\b(picture|figure|diagram|look at|shown)\b|चित्र|तस्वीर|देखो|देखें", re.I)
# Longest stem, in words, before a reviewer is asked to check the reading level.
MAX_STEM_WORDS = {1: 20, 2: 25, 3: 35, 4: 45, 5: 55}


def target_languages(subject: str) -> tuple[str, ...]:
    if subject == "Hindi":
        return ("hi",)
    if subject in BOTH_LANGUAGES:
        return LANGUAGES
    return ("en",)


def gap_rows(books: dict, questions: list[dict]) -> list[dict]:
    """One row per class 1-5 chapter and wanted language: how many questions it serves.

    `books` is ncert_books.json's `classes`; `questions` is the served bank. A chapter matches on the
    id the bank files it under (`taxonomyChapterId`, else the first of `chapterIds`)."""
    served: Counter = Counter()
    for q in questions:
        if q.get("grade") in PRIMARY_GRADES:
            cid = q.get("taxonomyChapterId") or (q.get("chapterIds") or [None])[0]
            served[(q.get("subject"), q["grade"], cid, q.get("language") or "en")] += 1
    rows = []
    for key, block in sorted(books.items()):
        subject, grade = key.split("|")
        grade = int(grade)
        if grade not in PRIMARY_GRADES:
            continue
        for ch in block.get("chapters", []):
            for lang in target_languages(subject):
                rows.append({"subject": subject, "grade": grade, "chapterId": ch["id"], "chapter": ch["name"],
                             "number": ch.get("number"), "book": ch.get("book"), "language": lang,
                             "served": served[(subject, grade, ch["id"], lang)]})
    return rows


def gap_summary(rows: list[dict]) -> dict:
    by: dict = {}
    for r in rows:
        b = by.setdefault((r["subject"], r["grade"], r["language"]), [0, 0, 0])
        b[0] += 1
        b[1] += 1 if r["served"] else 0
        b[2] += r["served"]
    return {k: {"chapters": v[0], "withQuestions": v[1], "questions": v[2]} for k, v in sorted(by.items())}


def _words(text: str) -> int:
    return len(text.split())


def script_problem(text: str, language: str) -> str | None:
    """Why `text` is not in the script of `language`, or None."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return None
    dev = sum(1 for c in letters if _DEVANAGARI.match(c))
    if language == "hi":
        if _LATIN_DIGIT.search(text):
            return "latin-digit-in-hindi"
        if dev / len(letters) < 0.6:
            return "not-hindi-script"
    elif dev:
        return "devanagari-in-english"
    return None


def check_draft(item: dict, grade: int, language: str, section: bp.Section) -> str | None:
    """Why a draft class 1-5 question is refused, or None. Runs the generator's own validator first."""
    if grade not in PRIMARY_GRADES:
        return "not-primary-grade"
    if language not in LANGUAGES:
        return "unknown-language"
    why = cg.validate(item, section)
    if why:
        return why
    quotes = [q for q in (item.get("evidence") or []) if isinstance(q, str) and q.strip()]
    if not quotes:
        return "no-evidence"
    texts = [item.get("stem") or "", item.get("modelAnswer") or "", *(item.get("options") or {}).values(), *quotes]
    for t in texts:
        problem = script_problem(t, language)
        if problem:
            return problem
    return None


def review_flags(item: dict, grade: int, language: str) -> list[str]:
    """What the reviewer should look at. A flag is a prompt, never a verdict."""
    flags = ["ai-written", "key-from-model"]
    if language == "hi":
        flags.append("hindi-needs-native-reader")
    if _words(item.get("stem") or "") > MAX_STEM_WORDS[grade]:
        flags.append("stem-long-for-class")
    if _FIGURE_WORDS.search(item.get("stem") or ""):
        flags.append("refers-to-a-figure")
    if item.get("pairKey"):
        flags.append("translation-pair")
    return flags


def to_record(item: dict, section: bp.Section, chapter: cg.Chapter, topic: str, *, chapter_id: str,
              model: str) -> dict:
    """A checked draft as the bank stores it: `cg.to_record`, then the grounding, the language and the flags."""
    rec = cg.to_record(item, section, chapter, topic, chapter_id=chapter_id, topic_id="", model=model)
    quotes = [q for q in item["evidence"] if isinstance(q, str) and q.strip()]
    scheme = rec["answerScheme"]
    scheme["provenance"] = "textbook_grounded"
    scheme["metadata"]["evidence"] = quotes
    rec["id"] = f"ai:primary:{chapter.book_code}:{chapter.number:02d}:{chapter.language}:{section.key}:{item.get('option', 1)}"
    rec["questionBankId"] = f"ai-primary:{chapter.book_code}"
    rec["language"] = chapter.language
    rec["difficulty"] = "easy" if chapter.grade <= 2 else "medium"
    meta = rec.setdefault("metadata", {})
    meta["reviewFlags"] = review_flags(item, chapter.grade, chapter.language)
    if item.get("pairKey"):
        meta["translationPair"] = f"{chapter.book_code}:{chapter.number:02d}:{item['pairKey']}"
    rec["rights"] = {"origin": "AI draft from an NCERT chapter", "redistribution": "unknown", "basis": "",
                     "attribution": f"Written from NCERT {chapter.subject} class {chapter.grade}, chapter "
                                    f"{chapter.number}; reviewer approval required (QB-5)"}
    return rec
