"""The macro-scheduler's routes (MS-1, MS-2, MS-4, MS-8): who may read and
save the settings, versioning over HTTP, the plan's scoping, and summative
blocks. Built on the cover tests' synthetic school (test_cover_routes.w)."""
from __future__ import annotations

from test_cover_routes import BASE, w  # noqa: F401 - `w` is a fixture

from academicos.curriculum import calendar as calendar_mod

MACRO = f"{BASE}/macro"


def _config(**over):
    c = {"norms": {"workingDaysPerWeek": 6, "periodsPerDay": 8, "periodMinutes": 40},
         "subjects": [{"name": "Science", "periodsPerWeek": "6", "dailyCap": 2},
                      {"name": "Maths", "periodsPerWeek": "6", "dailyCap": 2},
                      {"name": "FL", "periodsPerWeek": "0.5", "shareGroup": "flra"},
                      {"name": "RA", "periodsPerWeek": "0.5", "shareGroup": "flra"}],
         "buffer": {"teach": 5, "buffer": 1}}
    c.update(over)
    return c


def _save(w, headers=None, grade=10, version=0, **over):
    return w.c.put(f"{MACRO}/settings", json={"grade": grade, "expectedVersion": version, "config": _config(**over)},
                   headers=headers or w.p)


def _book(w):
    s = w.store
    board = s.create_board(name="CBSE", code="CBSE")
    book = s.create_book(subject_id=w.sci10, board_id=board.id, title="Science 10")
    unit = s.create_unit(canonical_id="u:1", book_id=book.id, unit_no="1", name="U", marks=20, seq=0)
    for c in range(2):
        ch = s.create_chapter(canonical_id=f"c:{c}", unit_id=unit.id, name=f"Chapter {c + 1}", seq=c)
        t = s.create_topic(canonical_id=f"t:{c}", chapter_id=ch.id, name="T", seq=0)
        for k in range(3):
            s.create_subtopic(canonical_id=f"s:{c}:{k}", topic_id=t.id, name=f"Part {c + 1}.{k}", seq=k)
    s.create_period_configuration(school_id="school_1", academic_year_id=w.year, period_minutes=40)
    calendar_mod.compute_teaching_time_estimates(s, academic_year_id=w.year, book_id=book.id, periods_per_week=6)
    return book.id


def test_the_principal_saves_settings_and_staff_read_them(w):
    r = _save(w)
    assert r.status_code == 200, r.text
    got = w.c.get(f"{MACRO}/settings", params={"grade": 10}, headers=w.t["ana"]).json()
    assert got["version"] == 1 and got["inheritedFrom"] == 10
    assert got["weeklyPeriods"] == 48 and got["allocatedPeriods"] == "13"
    assert set(got["provisional"]) == {"paCushion", "summative", "alternation"}     # left to defaults
    assert [i["code"] for i in got["issues"]] == ["under_capacity"]
    assert [v["version"] for v in got["versions"]] == [1]


def test_only_a_calendar_admin_saves_and_students_read_nothing(w):
    assert _save(w, headers=w.t["ana"]).status_code == 403
    assert w.c.get(f"{MACRO}/settings", headers=w.stu).status_code == 403
    assert w.c.post(f"{MACRO}/settings/check", json={"config": _config()}, headers=w.t["ana"]).status_code == 403


def test_a_stale_save_is_refused_and_nothing_is_lost(w):
    assert _save(w).status_code == 200
    assert _save(w, version=1, buffer={"teach": 4, "buffer": 1}).status_code == 200
    stale = _save(w, version=1, buffer={"teach": 9, "buffer": 1})
    assert stale.status_code == 409 and "reload" in stale.json()["detail"]
    got = w.c.get(f"{MACRO}/settings", params={"grade": 10}, headers=w.p).json()
    assert got["config"]["buffer"] == {"teach": 4, "buffer": 1} and got["version"] == 2


def test_impossible_settings_are_refused_with_reasons(w):
    r = _save(w, subjects=[{"name": "Science", "periodsPerWeek": "60"}])
    assert r.status_code == 422 and "the week has 48" in r.json()["detail"]
    r = _save(w, subjects=[{"name": "FL", "periodsPerWeek": "0.5"}])
    assert r.status_code == 422 and "partner" in r.json()["detail"]
    assert _save(w, norms={"workingDaysPerWeek": 7, "periodsPerDay": 8, "periodMinutes": 40}).status_code == 422
    assert _save(w, grade=7).status_code == 422                       # no class 7 this year
    bad_field = w.c.put(f"{MACRO}/settings", json={"grade": 10, "expectedVersion": 0, "config": _config(),
                                                   "schoolId": "school_2"}, headers=w.p)
    assert bad_field.status_code == 422                                # unknown fields are refused


def test_the_check_previews_without_saving(w):
    r = w.c.post(f"{MACRO}/settings/check", json={"config": _config(subjects=[{"name": "A", "periodsPerWeek": "50"}])},
                 headers=w.p).json()
    assert r["ok"] is False and r["issues"][0]["code"] == "over_capacity"
    assert w.c.get(f"{MACRO}/settings", params={"grade": 10}, headers=w.p).json()["version"] == 0


def test_another_schools_principal_sees_none_of_it(w):
    _save(w)
    other = w.c.get(f"{MACRO}/settings", params={"grade": 10}, headers=w.p2)
    assert other.status_code in (200, 404)
    if other.status_code == 200:
        assert other.json()["config"] is None
    assert w.c.get(f"{MACRO}/settings", params={"academicYearId": w.year}, headers=w.p2).status_code == 403


def test_the_calendar_summary_counts_the_year_month_by_month(w):
    _save(w)
    r = w.c.get(f"{MACRO}/calendar-summary", params={"grade": 10}, headers=w.t["ana"])
    assert r.status_code == 200, r.text
    s = r.json()
    assert len(s["months"]) == 12 and s["calendarDays"] == 365
    assert s["workingDays"] == calendar_mod.working_days_for_year(w.store, w.year).working_days
    assert s["effectiveWeeks"] == round(s["teachingDays"] / 6, 1)


def test_the_plan_is_the_class_teachers_and_the_principals_only(w):
    book = _book(w)
    _save(w)
    mine = w.c.get(f"{MACRO}/plan", params={"bookId": book, "sectionId": w.a10}, headers=w.t["ana"])
    assert mine.status_code == 200, mine.text
    plan = mine.json()
    assert plan["bufferPeriods"] == plan["periods"] // 6 and plan["teachingPeriods"] + plan["bufferPeriods"] == plan["periods"]
    assert plan["months"][0]["lessons"][0]["name"] == "Chapter 1"
    assert plan["pace"]["status"] in ("on_track", "using_buffer", "behind")
    assert w.c.get(f"{MACRO}/plan", params={"bookId": book, "sectionId": w.a10}, headers=w.p).status_code == 200
    assert w.c.get(f"{MACRO}/plan", params={"bookId": book, "sectionId": w.a10},
                   headers=w.t["bala"]).status_code == 403          # teaches the class Maths, not Science
    assert w.c.get(f"{MACRO}/plan", params={"bookId": book, "sectionId": w.a10}, headers=w.p2).status_code == 404
    assert w.c.get(f"{MACRO}/plan", params={"bookId": book, "sectionId": w.a10, "academicYearId": w.year},
                   headers=w.p2).status_code == 403          # school 2 cannot name school 1's year either
    assert w.c.get(f"{MACRO}/plan", params={"bookId": book, "sectionId": w.a10}, headers=w.stu).status_code == 403
    assert w.c.get(f"{MACRO}/plan", params={"bookId": book, "sectionId": w.a9}, headers=w.p).status_code == 422


def test_summative_blocks_preview_then_apply_to_the_calendar(w):
    preview = w.c.post(f"{MACRO}/summative-blocks", json={"label": "SA1", "start": "2026-09-21", "grades": [10]},
                       headers=w.p)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["applied"] is False and (body["revisionDays"], body["examDays"]) == (6, 6)
    assert body["exam"] == {"label": "SA1", "start": "2026-09-21", "end": "2026-09-26"}      # Mon-Sat, 6-day week
    assert body["revision"]["start"] == "2026-09-14" and body["revision"]["end"] == "2026-09-19"
    cal = w.store.get_calendar_for_year(w.year)
    assert not [h for h in w.store.holidays_for_calendar(cal.id) if h.kind == "exam_window"]
    applied = w.c.post(f"{MACRO}/summative-blocks", json={"label": "SA1", "start": "2026-09-21", "grades": [10],
                                                          "apply": True}, headers=w.p)
    assert applied.status_code == 200 and applied.json()["applied"] is True
    windows = [h for h in w.store.holidays_for_calendar(cal.id) if h.kind == "exam_window"]
    assert {(h.label, h.date, h.end_date, tuple(h.grades)) for h in windows} == {
        ("SA1 revision", "2026-09-14", "2026-09-19", (10,)), ("SA1", "2026-09-21", "2026-09-26", (10,))}
    s = w.c.get(f"{MACRO}/calendar-summary", params={"grade": 10}, headers=w.p).json()
    sep = next(m for m in s["months"] if m["month"] == "2026-09")
    assert sep["examDays"] == 12
    assert w.c.post(f"{MACRO}/summative-blocks", json={"label": "X", "start": "2026-09-20"},
                    headers=w.p).status_code == 422                 # a Sunday
    assert w.c.post(f"{MACRO}/summative-blocks", json={"label": "X", "start": "2026-09-21"},
                    headers=w.t["ana"]).status_code == 403
