"""Classes 1-5 question bank: measure the gap, and collect model-written drafts for the merge.

    python scripts/primary_bank.py gap [--md docs/primary-bank-gap.md] [--json PATH]
    python scripts/primary_bank.py collect [--check]

`gap` reads the served bank and ncert_books.json and writes, per class, subject and language, how many
chapters serve a question. It is the work order for the next generation run (a chapter that serves
nothing comes first).

`collect` reads the draft files in academicos-data/corpus/ai-cbse-1-5/drafts/ -- one per chapter and
language, written from the chapter's own text by gen_cbse_chapter.py --bridge or by hand -- runs every
question through corpus/primary_bank.check_draft, and writes academicos-data/corpus/ai-cbse-1-5/questions.json,
which merge_question_banks.py reads as its second `ai` source. Every record is `ai_generated`: the
merge holds it `in_review` until a school's reviewer approves it (QB-5). Refusals are listed with a reason.

Draft file shape (one chapter, one language):

    {"book": "ahsr1", "number": 1, "subject": "Hindi", "grade": 1, "language": "hi",
     "title": "...", "chapterId": "hindi-1/...", "model": "...", "pages": [2, 3],
     "items": [{"section": "A", "qtype": "mcq", "marks": 1, "bloomLevel": "remember", "stem": "...",
                "options": {"A": "", "B": "", "C": "", "D": ""}, "correctOption": "A",
                "evidence": ["a sentence copied from the chapter"], "pairKey": "optional"}]}
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from academicos.corpus import cbse_blueprint as bp  # noqa: E402
from academicos.corpus import cbse_generate as cg  # noqa: E402
from academicos.corpus import primary_bank as pb  # noqa: E402

DATA = ROOT / "academicos-data"
SERVED = DATA / "syllabus" / "questions.json"
BOOKS = DATA / "syllabus" / "ncert_books.json"
CORPUS = DATA / "corpus" / "ai-cbse-1-5"


def collect(directory: Path, served_stems: set[str] = frozenset()) -> tuple[list[dict], list[tuple[str, str]], list[str]]:
    """(records, (id-or-position, why) refused, draft files read). Deterministic: sorted by id."""
    records: dict[str, dict] = {}
    refused: list[tuple[str, str]] = []
    files = sorted((directory / "drafts").glob("*.json")) if (directory / "drafts").is_dir() else []
    for path in files:
        d = json.loads(path.read_text(encoding="utf-8"))
        grade, lang = int(d["grade"]), d["language"]
        blueprint = bp.for_paper(d["subject"], grade)
        pages = tuple((int(p), "") for p in d.get("pages") or [])
        chapter = cg.Chapter(book_code=d["book"], subject=d["subject"], grade=grade, language=lang,
                             number=int(d["number"]), title=d.get("title", ""), pages=pages)
        sections = {s.key: s for s in blueprint.sections}
        for i, item in enumerate(d.get("items") or []):
            where = f"{path.name}#{i}"
            section = sections.get(item.get("section"))
            if section is None:
                refused.append((where, "unknown-section"))
                continue
            item = {**item, "option": item.get("option") or i + 1}
            why = pb.check_draft(item, grade, lang, section)
            if why:
                refused.append((where, why))
                continue
            rec = pb.to_record(item, section, chapter, d.get("topic", ""), chapter_id=d["chapterId"],
                               model=d.get("model", "unknown"))
            if " ".join(rec["stem"].split()).lower() in served_stems:
                refused.append((where, "already-served"))
            elif rec["id"] in records:
                refused.append((where, "duplicate-id"))
            else:
                records[rec["id"]] = rec
    return [records[k] for k in sorted(records)], refused, [p.name for p in files]


def gap_markdown(rows: list[dict], summary: dict) -> str:
    out = ["# Classes 1-5 question bank: chapters with no served question", "",
           "Measured by `python scripts/primary_bank.py gap` against `academicos-data/syllabus/questions.json` "
           "and `ncert_books.json`. Regenerate it; do not edit it. A chapter counts as served when at least one "
           "question in that language is filed under it. Hindi is wanted for the Hindi books; Mathematics and EVS "
           "want an English and a Hindi twin; English is English only.", "",
           "| Subject | Class | Language | Chapters | With a question | Questions |", "|---|---|---|---|---|---|"]
    for (subject, grade, lang), v in summary.items():
        out.append(f"| {subject} | {grade} | {lang} | {v['chapters']} | {v['withQuestions']} | {v['questions']} |")
    out += ["", "## Chapters to generate first", ""]
    for r in rows:
        if not r["served"]:
            out.append(f"- {r['subject']} {r['grade']} ({r['language']}) ch {r['number']}: {r['chapter']} "
                       f"[{r['book']}] `{r['chapterId']}`")
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gap")
    g.add_argument("--md", type=Path, default=None)
    g.add_argument("--json", type=Path, default=None)
    c = sub.add_parser("collect")
    c.add_argument("--check", action="store_true", help="report only; write nothing")
    c.add_argument("--dir", type=Path, default=CORPUS)
    args = ap.parse_args()

    served = json.loads(SERVED.read_text(encoding="utf-8"))["questions"]
    if args.cmd == "gap":
        books = json.loads(BOOKS.read_text(encoding="utf-8"))["classes"]
        rows = pb.gap_rows(books, served)
        summary = pb.gap_summary(rows)
        for (subject, grade, lang), v in summary.items():
            print(f"{subject:12s} class {grade} {lang}: {v['withQuestions']}/{v['chapters']} chapters, {v['questions']} questions")
        if args.md:
            args.md.write_text(gap_markdown(rows, summary), encoding="utf-8")
        if args.json:
            args.json.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return 0

    stems = {" ".join((q.get("stem") or "").split()).lower() for q in served}
    records, refused, files = collect(args.dir, stems)
    by = collections.Counter((r["subject"], r["grade"], r["language"]) for r in records)
    print(f"{len(records)} records from {len(files)} draft files; {len(refused)} refused")
    for (subject, grade, lang), n in sorted(by.items()):
        print(f"  {subject:12s} class {grade} {lang} {n}")
    for where, why in refused[:40]:
        print(f"  refused: {where} ({why})")
    if args.check:
        return 0
    args.dir.mkdir(parents=True, exist_ok=True)
    out = args.dir / "questions.json"
    out.write_text(json.dumps({"questions": records, "source": "ai-cbse-1-5", "draftFiles": files},
                              ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
