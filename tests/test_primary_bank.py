"""Classes 1-5 gap measurement and the gate a model-written question passes (corpus/primary_bank.py)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from academicos.corpus import bank_merge  # noqa: E402
from academicos.corpus import cbse_blueprint as bp  # noqa: E402
from academicos.corpus import primary_bank as pb  # noqa: E402
import primary_bank as cli  # noqa: E402

SECTION_A = bp.for_paper("Mathematics", 2).sections[0]


def _mcq(**over):
    item = {"section": "A", "qtype": bp.MCQ, "marks": 1, "bloomLevel": "remember",
            "stem": "How many legs does a hen have?",
            "options": {"A": "Two", "B": "Four", "C": "Six", "D": "Eight"}, "correctOption": "A",
            "evidence": ["A hen has two legs."]}
    item.update(over)
    return item


def _hindi_mcq(**over):
    item = _mcq(stem="मुर्गी के कितने पैर होते हैं?",
                options={"A": "दो", "B": "चार", "C": "छह", "D": "आठ"},
                evidence=["मुर्गी के दो पैर होते हैं।"])
    item.update(over)
    return item


def test_gap_counts_by_chapter_and_language():
    books = {"Hindi|1": {"chapters": [{"id": "h/a", "name": "A", "number": 1, "book": "x"},
                                      {"id": "h/b", "name": "B", "number": 2, "book": "x"}]},
             "Mathematics|2": {"chapters": [{"id": "m/a", "name": "A", "number": 1, "book": "y"}]},
             "Science|8": {"chapters": [{"id": "s/a", "name": "A"}]}}
    qs = [{"grade": 1, "subject": "Hindi", "language": "hi", "taxonomyChapterId": "h/a"},
          {"grade": 2, "subject": "Mathematics", "language": "en", "chapterIds": ["m/a"]}]
    rows = pb.gap_rows(books, qs)
    assert {(r["chapterId"], r["language"]): r["served"] for r in rows} == {
        ("h/a", "hi"): 1, ("h/b", "hi"): 0, ("m/a", "en"): 1, ("m/a", "hi"): 0}
    assert pb.gap_summary(rows)[("Mathematics", 2, "hi")] == {"chapters": 1, "withQuestions": 0, "questions": 0}


def test_good_drafts_pass_in_both_languages():
    assert pb.check_draft(_mcq(), 2, "en", SECTION_A) is None
    assert pb.check_draft(_hindi_mcq(), 2, "hi", SECTION_A) is None


def test_refusals():
    assert pb.check_draft(_mcq(evidence=[]), 2, "en", SECTION_A) == "no-evidence"
    assert pb.check_draft(_mcq(), 7, "en", SECTION_A) == "not-primary-grade"
    assert pb.check_draft(_mcq(), 2, "hi", SECTION_A) == "not-hindi-script"
    assert pb.check_draft(_hindi_mcq(stem="मुर्गी के 2 पैर होते हैं, कितने पैर हैं?"), 2, "hi", SECTION_A) == "latin-digit-in-hindi"
    assert pb.check_draft(_mcq(stem="मुर्गी के कितने पैर होते हैं?"), 2, "en", SECTION_A) == "devanagari-in-english"
    assert pb.check_draft(_mcq(correctOption="E"), 2, "en", SECTION_A) is not None


def test_flags_and_record_are_held_for_review():
    flags = pb.review_flags(_hindi_mcq(stem="चित्र देखो। " + "यह " * 40 + "क्या है?", pairKey="k"), 1, "hi")
    assert {"ai-written", "hindi-needs-native-reader", "stem-long-for-class", "refers-to-a-figure",
            "translation-pair"} <= set(flags)


def test_collect_builds_grounded_records_the_merge_holds_in_review(tmp_path):
    (tmp_path / "drafts").mkdir()
    draft = {"book": "ahsr1", "number": 3, "subject": "Hindi", "grade": 2, "language": "hi", "title": "मुर्गी",
             "chapterId": "hindi-2/murgi", "model": "test-model", "pages": [4],
             "items": [_hindi_mcq(), _hindi_mcq(evidence=[]), {**_hindi_mcq(), "section": "Z"}]}
    (tmp_path / "drafts" / "ahsr1-03.hi.json").write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")
    records, refused, files = cli.collect(tmp_path)
    assert files == ["ahsr1-03.hi.json"] and len(records) == 1
    assert sorted(w.split("#")[1] + ":" + why for w, why in refused) == ["1:no-evidence", "2:unknown-section"]
    rec = records[0]
    assert rec["language"] == "hi" and rec["grade"] == 2 and rec["source"] == "ai_generated"
    assert not bank_merge.ai_not_grounded(rec)
    assert "hindi-needs-native-reader" in rec["metadata"]["reviewFlags"]
    held, marked = bank_merge.mark_review_state(records, frozenset())
    assert marked == 1 and held[0]["reviewState"] == bank_merge.IN_REVIEW


def test_collect_skips_a_stem_the_bank_already_serves(tmp_path):
    (tmp_path / "drafts").mkdir()
    draft = {"book": "b", "number": 1, "subject": "English", "grade": 1, "language": "en", "chapterId": "e/1",
             "items": [_mcq()]}
    (tmp_path / "drafts" / "b-01.en.json").write_text(json.dumps(draft), encoding="utf-8")
    first, _, _ = cli.collect(tmp_path)
    assert len(first) == 1
    again, refused, _ = cli.collect(tmp_path, {" ".join(first[0]["stem"].split()).lower()})
    assert again == [] and refused[0][1] == "already-served"
