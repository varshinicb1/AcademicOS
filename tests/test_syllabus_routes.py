"""Subtopic sign-off, one-click recalculation, the class syllabus tracker and
the exam syllabus lock (MS-9, MS-13, MS-15 .. MS-17). Built on the cover
tests' synthetic school (test_cover_routes.w): class 10 has sections A and B,
Ana teaches both Science, Bala both Maths, and the student Asha is in 10-B.
The school's today is Monday 2026-06-01."""
from __future__ import annotations

from fastapi import HTTPException

from test_cover_routes import BASE, w  # noqa: F401 - `w` is a fixture
from test_parent_notices import _items, _parent

from academicos.curriculum import calendar as calendar_mod

SYL = f"{BASE}/syllabus"
GEN = "/api/v1/papers/generate-from-template"
PRESET10 = "preset:cbse:10:science:unit_test"
PRESET9 = "preset:cbse:9:science:unit_test"


def _book(w, *, slugs=True):
    """Science 10: two chapters of three subtopics each, with estimates."""
    s = w.store
    board = s.create_board(name="CBSE", code="CBSE")
    book = s.create_book(subject_id=w.sci10, board_id=board.id, title="Science 10")
    unit = s.create_unit(canonical_id="u:1", book_id=book.id, unit_no="1", name="U", marks=20, seq=0)
    chapters, subs = [], []
    for c, slug in enumerate(("chemical-reactions-equations", "acids-bases-salts")):
        cid = f"{book.id}:chapter:{slug}" if slugs else f"c:{c}"
        ch = s.create_chapter(canonical_id=cid, unit_id=unit.id, name=f"Chapter {c + 1}", seq=c)
        chapters.append(ch.id)
        t = s.create_topic(canonical_id=f"t:{c}", chapter_id=ch.id, name="T", seq=0)
        subs.append([s.create_subtopic(canonical_id=f"s:{c}:{k}", topic_id=t.id, name=f"Part {c + 1}.{k}",
                                       seq=k).id for k in range(3)])
    s.create_period_configuration(school_id="school_1", academic_year_id=w.year, period_minutes=40)
    calendar_mod.compute_teaching_time_estimates(s, academic_year_id=w.year, book_id=book.id, periods_per_week=6)
    return book.id, chapters, subs


def _sign(w, section, subtopic, status="completed", op=None, headers=None, params=None, **extra):
    body = {"sectionId": section, "subtopicId": subtopic, "status": status,
            "opId": op or f"op-{section}-{subtopic}-{status}", **extra}
    return w.c.put(f"{SYL}/progress", json=body, params=params, headers=headers or w.t["ana"])


def _finish_chapter(w, section, subtopics):
    for sid in subtopics:
        assert _sign(w, section, sid).status_code == 200


# ----------------------------------------------------------- sign-off

def test_sign_off_is_idempotent_versioned_and_audited(w):
    book, _, subs = _book(w)
    first = _sign(w, w.a10, subs[0][0], "in_progress", op="tap-0001", periodsUsed=1)
    assert first.status_code == 200, first.text
    assert first.json()["applied"] is True and first.json()["progress"]["version"] == 1
    replay = _sign(w, w.a10, subs[0][0], "in_progress", op="tap-0001", periodsUsed=1)
    assert replay.status_code == 200 and replay.json()["applied"] is False
    assert replay.json()["progress"]["version"] == 1                       # the retry changed nothing
    stale = _sign(w, w.a10, subs[0][0], "completed", op="tab-0002", expectedVersion=0)
    assert stale.status_code == 409 and "reload" in stale.json()["detail"]
    # the refused op id was released, so the same tap can be sent again once reloaded
    ok = _sign(w, w.a10, subs[0][0], "completed", op="tab-0002", expectedVersion=1)
    assert ok.status_code == 200 and ok.json()["progress"]["version"] == 2
    got = w.c.get(f"{SYL}/progress", params={"bookId": book, "sectionId": w.a10}, headers=w.t["ana"]).json()
    row = next(r for r in got["subtopics"] if r["subtopicId"] == subs[0][0])
    assert row["status"] == "completed" and got["completedSubtopics"] == 1 and got["totalSubtopics"] == 6
    from academicos.assessment.audit_log import get_audit_log
    from academicos.curriculum import routes as cr
    assert len(get_audit_log(cr._cfg.data_root).for_action("subtopic_progress_set")) == 2


def test_deferred_needs_a_reason_and_only_the_class_teacher_signs_off(w):
    _, _, subs = _book(w)
    assert _sign(w, w.a10, subs[0][1], "deferred").status_code == 422
    assert _sign(w, w.a10, subs[0][1], "deferred", reason="lab closed").status_code == 200
    assert _sign(w, w.a10, subs[0][2], headers=w.t["bala"]).status_code == 403    # teaches Maths there
    assert _sign(w, w.a10, subs[0][2], headers=w.stu).status_code == 403
    assert _sign(w, w.a10, subs[0][2], headers=w.p2).status_code == 404            # school 2 has no year set up
    assert _sign(w, w.a10, subs[0][2], headers=w.p2,
                 params={"academicYearId": w.year}).status_code == 403             # nor may it name school 1's
    assert _sign(w, w.a10, subs[0][2], headers=w.p).status_code == 200             # the principal may
    assert _sign(w, w.a9, subs[0][2], headers=w.p).status_code == 422              # not a class 9 book
    unknown = w.c.put(f"{SYL}/progress", json={"sectionId": w.a10, "subtopicId": subs[0][0], "status": "completed",
                                               "opId": "op-unknown", "schoolId": "school_2"}, headers=w.t["ana"])
    assert unknown.status_code == 422                                              # unknown fields refused


def test_a_finished_chapter_tells_the_class_and_parents_once(w):
    _, _, subs = _book(w)
    sid, mum = _parent(w)
    _finish_chapter(w, w.b10, subs[0][:2])
    assert not _items(w, w.stu, "chapter_completed")
    last = _sign(w, w.b10, subs[0][2])
    assert last.json()["chapterCompleted"]
    assert len(_items(w, w.stu, "chapter_completed")) == 1
    assert len(_items(w, {"Authorization": f"Bearer {mum['token']}"}, "chapter_completed")) == 1
    _sign(w, w.b10, subs[0][2], "partial", op="undo-0001")
    _sign(w, w.b10, subs[0][2], "completed", op="redo-0001")
    assert len(_items(w, w.stu, "chapter_completed")) == 1                         # deduped


def test_signed_off_work_is_kept_and_recalculation_plans_the_rest(w):
    book, _, subs = _book(w)
    r = w.c.post(f"{SYL}/recalculate", json={"bookId": book, "sectionId": w.a10}, headers=w.t["ana"])
    assert r.status_code == 200, r.text
    before = {l.subtopic_id for l in w.store.scheduled_lessons_for_book(w.year, book, w.a10)}
    assert subs[0][0] in before
    _sign(w, w.a10, subs[0][0])
    again = w.c.post(f"{SYL}/recalculate", json={"bookId": book, "sectionId": w.a10}, headers=w.t["ana"])
    assert again.status_code == 200, again.text
    assert again.json()["pace"]["status"] in ("on_track", "using_buffer", "behind")
    future = {l.subtopic_id for l in w.store.scheduled_lessons_for_book(w.year, book, w.a10)
              if l.date >= "2026-06-01" and l.status == "planned"}
    assert subs[0][0] not in future                                                # signed off: not re-planned
    assert w.c.post(f"{SYL}/recalculate", json={"bookId": book, "sectionId": w.a10},
                    headers=w.t["bala"]).status_code == 403


# ----------------------------------------------------------- the tracker

def test_students_and_parents_see_their_class_and_only_locked_scopes(w):
    book, chapters, subs = _book(w)
    sid, mum = _parent(w)
    _finish_chapter(w, w.b10, subs[0])
    mine = w.c.get(f"{SYL}/class-tracker", headers=w.stu)
    assert mine.status_code == 200, mine.text
    body = mine.json()
    assert body["sectionId"] == w.b10 and "not what a student has mastered" in body["measure"]
    [science] = body["books"]
    assert science["completedSubtopics"] == 3 and science["percent"] == 50
    assert [c["status"] for c in science["chapters"]] == ["completed", "not_started"]
    assert body["lockedScopes"] == []
    draft = w.c.post(f"{SYL}/locks", json={"label": "PA1", "bookId": book, "sectionId": w.b10,
                                           "cutoffDate": "2026-07-01"}, headers=w.p).json()
    assert w.c.get(f"{SYL}/class-tracker", headers=w.stu).json()["lockedScopes"] == []   # a draft stays hidden
    w.c.post(f"{SYL}/locks/{draft['id']}/lock", headers=w.p)
    mum_h = {"Authorization": f"Bearer {mum['token']}"}
    seen = w.c.get(f"{SYL}/class-tracker", params={"studentId": sid}, headers=mum_h)
    assert seen.status_code == 200, seen.text
    seen = seen.json()
    assert [l["label"] for l in seen["lockedScopes"]] == ["PA1"]
    assert len(_items(w, w.stu, "exam_syllabus_published")) == 1
    assert len(_items(w, mum_h, "exam_syllabus_published")) == 1
    assert w.c.get(f"{SYL}/class-tracker", params={"studentId": "someone-else"}, headers=mum_h).status_code == 404
    assert w.c.get(f"{SYL}/class-tracker", params={"studentId": "x"}, headers=w.stu).status_code == 403
    assert w.c.get(f"{SYL}/class-tracker", params={"sectionId": w.b10}, headers=w.p2).status_code == 403


# ----------------------------------------------------------- locks

def test_a_lock_takes_only_fully_completed_chapters_and_lists_the_half_taught(w):
    book, chapters, subs = _book(w)
    for section in (w.a10, w.b10):
        _finish_chapter(w, section, subs[0])
    _sign(w, w.a10, subs[1][0])                       # chapter 2 started in A only
    r = w.c.post(f"{SYL}/locks", json={"label": "PA1", "bookId": book, "cutoffDate": "2026-07-01"}, headers=w.p)
    assert r.status_code == 200, r.text
    lock = r.json()
    assert lock["status"] == "draft" and lock["chapterIds"] == [chapters[0]]
    assert lock["partialChapters"] == []              # class-wide: B has not started chapter 2
    one = w.c.post(f"{SYL}/locks", json={"label": "PA1 A", "bookId": book, "sectionId": w.a10,
                                         "cutoffDate": "2026-07-01"}, headers=w.p).json()
    assert one["chapterIds"] == [chapters[0]] and one["partialChapters"] == [chapters[1]]
    assert w.c.post(f"{SYL}/locks", json={"label": "X", "bookId": book, "cutoffDate": "2026-07-01"},
                    headers=w.t["ana"]).status_code == 403
    assert w.c.post(f"{SYL}/locks", json={"label": "X", "bookId": book, "cutoffDate": "2026-07-01"},
                    params={"academicYearId": w.year}, headers=w.p2).status_code == 403


def test_locked_is_immutable_and_unlocking_makes_a_new_version(w):
    book, chapters, subs = _book(w)
    lock = w.c.post(f"{SYL}/locks", json={"label": "PA1", "bookId": book, "cutoffDate": "2026-07-01",
                                          "chapterIds": [chapters[0]]}, headers=w.p).json()
    empty = w.c.post(f"{SYL}/locks", json={"label": "E", "bookId": book, "cutoffDate": "2026-07-01",
                                           "chapterIds": []}, headers=w.p).json()
    assert w.c.post(f"{SYL}/locks/{empty['id']}/lock", headers=w.p).status_code == 409
    edited = w.c.put(f"{SYL}/locks/{lock['id']}", json={"chapterIds": chapters}, headers=w.p)
    assert edited.status_code == 200 and edited.json()["chapterIds"] == chapters
    locked = w.c.post(f"{SYL}/locks/{lock['id']}/lock", headers=w.p).json()
    assert locked["status"] == "locked" and len(locked["sha256"]) == 64
    assert w.c.put(f"{SYL}/locks/{lock['id']}", json={"chapterIds": [chapters[0]]}, headers=w.p).status_code == 409
    assert w.c.post(f"{SYL}/locks/{lock['id']}/lock", headers=w.p).status_code == 409
    assert w.c.post(f"{SYL}/locks/{lock['id']}/unlock", json={"reason": ""}, headers=w.p).status_code == 422
    assert w.c.post(f"{SYL}/locks/{lock['id']}/unlock", json={"reason": "chapter 2 not finished"},
                    headers=w.p2).status_code == 403
    v2 = w.c.post(f"{SYL}/locks/{lock['id']}/unlock", json={"reason": "chapter 2 not finished"}, headers=w.p)
    assert v2.status_code == 200, v2.text
    v2 = v2.json()
    assert v2["version"] == 2 and v2["status"] == "draft" and v2["lineageId"] == lock["lineageId"]
    old = w.c.get(f"{SYL}/locks/{lock['id']}", headers=w.t["ana"]).json()
    assert old["status"] == "superseded" and old["unlockReason"] == "chapter 2 not finished"
    assert old["chapterIds"] == chapters and old["sha256"] == locked["sha256"]   # the locked record is kept
    listed = w.c.get(f"{SYL}/locks", headers=w.t["ana"]).json()
    assert {(l["version"], l["status"]) for l in listed if l["lineageId"] == lock["lineageId"]} == {
        (1, "superseded"), (2, "draft")}
    assert w.c.get(f"{SYL}/locks", headers=w.stu).status_code == 403


# ----------------------------------------------------------- papers

def _locked(w, book, chapters):
    lock = w.c.post(f"{SYL}/locks", json={"label": "PA1", "bookId": book, "cutoffDate": "2026-07-01",
                                          "chapterIds": chapters}, headers=w.p).json()
    return lock, w.c.post(f"{SYL}/locks/{lock['id']}/lock", headers=w.p).json()


def test_a_paper_from_a_lock_draws_only_on_its_chapters(w, monkeypatch):
    from academicos.assessment import paper_template_routes as ptr
    book, chapters, _ = _book(w)
    seen = {}

    def spy(template, scope, **kw):
        seen["chapters"] = list(template.scope.chapter_ids)
        seen["borrow"] = kw.get("fill_from_outside_scope")
        raise HTTPException(418, "stop here")
    monkeypatch.setattr(ptr, "_plan", spy)
    _, locked = _locked(w, book, [chapters[0]])
    r = w.c.post(GEN, json={"templateId": PRESET10, "syllabusLockId": locked["id"]}, headers=w.t["ana"])
    assert r.status_code == 418, r.text
    assert seen == {"chapters": ["chemical-reactions-equations"], "borrow": False}


def test_a_paper_outside_its_lock_is_refused(w, monkeypatch):
    from academicos.assessment import paper_template_routes as ptr
    monkeypatch.setattr(ptr, "_plan", lambda *a, **k: (_ for _ in ()).throw(HTTPException(418, "unreachable")))
    book, chapters, _ = _book(w)
    draft = w.c.post(f"{SYL}/locks", json={"label": "D", "bookId": book, "cutoffDate": "2026-07-01",
                                           "chapterIds": [chapters[0]]}, headers=w.p).json()
    _, locked = _locked(w, book, [chapters[0]])
    gen = lambda **b: w.c.post(GEN, json={"templateId": PRESET10, **b}, headers=w.t["ana"])  # noqa: E731
    assert gen(syllabusLockId=draft["id"]).status_code == 409                        # not locked
    assert gen(syllabusLockId=locked["id"], fillFromOutsideScope=True).status_code == 422
    assert gen(syllabusLockId=locked["id"], scope={"chapterIds": ["acids-bases-salts"]}).status_code == 422
    assert w.c.post(GEN, json={"templateId": PRESET9, "syllabusLockId": locked["id"]},
                    headers=w.t["ana"]).status_code == 422                          # another class
    assert w.c.post(GEN, json={"templateId": PRESET10, "syllabusLockId": locked["id"]},
                    headers=w.p2).status_code == 403                                # another school
    assert gen(syllabusLockId="lock_missing").status_code == 404


def test_a_lock_the_bank_cannot_match_is_refused_not_narrowed(w, monkeypatch):
    from academicos.assessment import paper_template_routes as ptr
    monkeypatch.setattr(ptr, "_plan", lambda *a, **k: (_ for _ in ()).throw(HTTPException(418, "unreachable")))
    book, chapters, _ = _book(w, slugs=False)
    _, locked = _locked(w, book, chapters)
    r = w.c.post(GEN, json={"templateId": PRESET10, "syllabusLockId": locked["id"]}, headers=w.t["ana"])
    assert r.status_code == 409 and "Chapter 1" in r.json()["detail"]


def test_a_chapter_with_only_started_work_shows_in_progress(w):
    """A chapter whose subtopics are signed off In progress or Partly done, with none
    Done yet, is in progress for the teacher, the class and parents, not "not started"."""
    book, _, subs = _book(w)
    assert _sign(w, w.a10, subs[0][0], "in_progress").status_code == 200
    assert _sign(w, w.a10, subs[1][0], "partial").status_code == 200
    got = w.c.get(f"{SYL}/progress", params={"bookId": book, "sectionId": w.a10}, headers=w.t["ana"]).json()
    assert [c["status"] for c in got["chapters"]] == ["in_progress", "in_progress"]
    assert [c["completed"] for c in got["chapters"]] == [0, 0]


def test_the_availability_check_takes_the_lock_and_says_what_the_bank_cannot_fill(w, monkeypatch):
    """Demo step 15's check: before any paper is made, the teacher sees, from the same lock the paper
    will use, whether the bank can fill it (6.9, 6.10)."""
    from academicos.assessment import pool as pool_mod
    from test_paper_templates import _fixture_pool, _record
    ch1, ch2 = "chemical-reactions-equations", "acids-bases-salts"
    full = ([_record(f"in1_{i}", 1, ch1) for i in range(12)] + [_record(f"in3_{i}", 3, ch1) for i in range(8)]
            + [_record(f"out1_{i}", 1, ch2) for i in range(12)])
    book, chapters, _ = _book(w)
    _, locked = _locked(w, book, [chapters[0]])
    url = f"/api/v1/schools/school_1/teacher-templates/{PRESET10}/availability"
    monkeypatch.setitem(pool_mod._CACHE, ("Science", "X"), _fixture_pool(full))
    ok = w.c.post(url, json={"syllabusLockId": locked["id"]}, headers=w.t["ana"])
    assert ok.status_code == 200, ok.text
    assert ok.json()["complete"] is True and all(s["shortfall"] == 0 for s in ok.json()["sections"])
    # the other chapter's questions never count toward the locked scope
    monkeypatch.setitem(pool_mod._CACHE, ("Science", "X"), _fixture_pool([q for q in full if q["id"].startswith("out")]))
    thin = w.c.post(url, json={"syllabusLockId": locked["id"]}, headers=w.t["ana"]).json()
    assert thin["complete"] is False and sum(s["shortfall"] for s in thin["sections"]) > 0
    # the same refusals as generation
    for body in ({"syllabusLockId": locked["id"], "fillFromOutsideScope": True},
                 {"syllabusLockId": locked["id"], "scope": {"chapterIds": [ch2]}}):
        assert w.c.post(url, json=body, headers=w.t["ana"]).status_code == 422
    assert w.c.post(url, json={"syllabusLockId": "lock_missing"}, headers=w.t["ana"]).status_code == 404
    assert w.c.post(url, json={"syllabusLockId": locked["id"]}, headers=w.p2).status_code in (403, 404)

# ----------------------------------------------------------- offline replay and the principal's overview

BATCH = f"{SYL}/progress/batch"


def _item(section, subtopic, status="completed", op=None, **extra):
    return {"sectionId": section, "subtopicId": subtopic, "status": status,
            "opId": op or f"off-{section}-{subtopic}-{status}", **extra}


def test_offline_sign_offs_replay_once_and_one_bad_item_stops_nothing(w):
    book, _, subs = _book(w)
    items = [_item(w.a10, subs[0][0]), _item(w.a10, subs[0][1], "in_progress"),
             _item(w.a9, subs[0][2]),                                    # not a book that class uses
             _item(w.a10, subs[0][2], "deferred")]                       # deferred needs a reason
    r = w.c.post(BATCH, json={"items": items}, headers=w.t["ana"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert [x["outcome"] for x in body["results"]] == ["applied", "applied", "rejected", "rejected"]
    assert [x["httpStatus"] for x in body["results"]][2:] == [422, 422]
    assert (body["applied"], body["rejected"], body["alreadyApplied"], body["conflicts"]) == (2, 2, 0, 0)
    # The app resends the whole batch (the first reply never arrived): nothing changes twice.
    again = w.c.post(BATCH, json={"items": items[:2]}, headers=w.t["ana"]).json()
    assert [x["outcome"] for x in again["results"]] == ["already_applied", "already_applied"]
    got = w.c.get(f"{SYL}/progress", params={"bookId": book, "sectionId": w.a10}, headers=w.t["ana"]).json()
    by = {s["subtopicId"]: s for s in got["subtopics"]}
    assert by[subs[0][0]]["status"] == "completed" and by[subs[0][0]]["version"] == 1
    assert by[subs[0][1]]["status"] == "in_progress"


def test_an_offline_sign_off_over_a_newer_save_is_a_conflict_not_an_overwrite(w):
    _, _, subs = _book(w)
    assert _sign(w, w.a10, subs[0][0], "in_progress", op="live-save-1").status_code == 200       # version 1
    stale = _item(w.a10, subs[0][0], "completed", op="queued-offline-1", expectedVersion=0)
    r = w.c.post(BATCH, json={"items": [stale]}, headers=w.t["ana"]).json()
    assert r["results"][0]["outcome"] == "conflict" and r["results"][0]["httpStatus"] == 409 and r["conflicts"] == 1


def test_a_batch_is_the_teachers_own_and_bounded(w):
    _, _, subs = _book(w)
    other = w.c.post(BATCH, json={"items": [_item(w.a10, subs[0][0])]}, headers=w.t["bala"]).json()
    assert other["results"][0]["outcome"] == "rejected" and other["results"][0]["httpStatus"] == 403
    assert w.c.post(BATCH, json={"items": []}, headers=w.t["ana"]).status_code == 422
    assert w.c.post(BATCH, json={"items": [_item(w.a10, subs[0][0], op=f"op-{i:03d}") for i in range(101)]},
                    headers=w.t["ana"]).status_code == 422
    assert w.c.post(BATCH, json={"items": [_item(w.a10, subs[0][0])], "schoolId": "school_2"},
                    headers=w.t["ana"]).status_code == 422                         # unknown fields are refused
    assert w.c.post(BATCH, json={"items": [_item(w.a10, subs[0][0])]}, headers=w.stu).status_code == 403
    assert w.c.post(BATCH, json={"items": [_item(w.a10, subs[0][0])]}).status_code == 401


def test_the_principals_overview_shows_coverage_pace_and_capacity_for_every_class(w):
    book, _, subs = _book(w)
    _finish_chapter(w, w.a10, subs[0])
    r = w.c.get(f"{SYL}/coverage-overview", headers=w.p)
    assert r.status_code == 200, r.text
    body = r.json()
    mine = next(x for x in body["rows"] if x["sectionId"] == w.a10 and x["bookId"] == book)
    assert mine["subject"] == "Science" and mine["completedSubtopics"] == 3 and mine["totalSubtopics"] == 6
    assert mine["percent"] == 50 and mine["pace"] in ("on_track", "using_buffer", "behind")
    assert mine["teacherId"] == w.uid["ana"]
    b = next(x for x in body["rows"] if x["sectionId"] == w.b10 and x["bookId"] == book)
    assert b["percent"] == 0                                                      # B has signed nothing off
    assert body["behind"] == sum(x["pace"] == "behind" for x in body["rows"])
    # nothing from another school, and only a principal (or a reports admin) may look
    assert all(x["sectionId"] not in (w.a9,) or x["grade"] == 9 for x in body["rows"])
    assert w.c.get(f"{SYL}/coverage-overview", headers=w.t["ana"]).status_code == 403
    assert w.c.get(f"{SYL}/coverage-overview", headers=w.stu).status_code == 403
    assert w.c.get(f"{SYL}/coverage-overview").status_code == 401
    assert w.c.get(f"{SYL}/coverage-overview", headers=w.p2).status_code in (200, 404)
    if w.c.get(f"{SYL}/coverage-overview", headers=w.p2).status_code == 200:
        assert w.c.get(f"{SYL}/coverage-overview", headers=w.p2).json()["rows"] == []
