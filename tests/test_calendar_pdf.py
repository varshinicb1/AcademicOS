"""Reading a month-grid calendar PDF (MS-1): each month's "DATE / EVENTS & HOLIDAYS" list is read with its
month, so a list that gives only the day of the month still yields full dates. The PDFs here are drawn by the
tests with made-up entries; no school's calendar is kept in the repository."""
from __future__ import annotations

import base64

import pymupdf
import pytest

from test_cover_routes import BASE, w  # noqa: F401 - `w` is a fixture

from academicos.curriculum.calendar_ingest import read_calendar
from academicos.curriculum.calendar_pdf import PdfReadError, pdf_to_text

READ = f"{BASE}/macro/calendar-import/read"


def _grid_pdf(months: dict[str, list[tuple[str, str]]], footer: bool = True) -> bytes:
    """A page of month blocks: a heading and a grid on the left, the DATE list on the right. The last entry of a
    block sits level with the next block's heading, as it does in real calendars."""
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=1008)
    y = 120
    for heading, entries in months.items():
        page.insert_text((140, y), heading, fontsize=11)
        page.insert_text((60, y + 14), "Su  M  Tu  W  Th  F  Sa", fontsize=8)
        page.insert_text((311, y), "DATE", fontsize=8)
        page.insert_text((344, y), "EVENTS & HOLIDAYS", fontsize=8)
        ly = y + 12
        for spec, label in entries:
            for n, part in enumerate(label.split("\n")):
                page.insert_text((311, ly), spec if n == 0 else "", fontsize=8)
                page.insert_text((344, ly), part, fontsize=8)
                ly += 11
        y = max(y + 100, ly + 12)
    if footer:
        page.insert_text((300, 990), "Page 1 of 1", fontsize=8)
        page.insert_text((330, 990), "", fontsize=8)
    return doc.tobytes()


SAMPLE = {
    "March-2030": [("6", "Founders Day"), ("13-20", "Unit Test Week"), ("22", "Spring Festival")],
    "Aug-2030": [("2", "Harvest Day"), ("17,18", "Sports Meet"), ("28", "Long label that wraps\nonto a second line")],
    "Sep-2030": [("4", "Teachers Meet")],
}


def test_each_list_entry_is_written_with_its_month_and_year():
    text = pdf_to_text(_grid_pdf(SAMPLE))
    lines = text.splitlines()
    assert "6 March 2030 Founders Day" in lines
    assert "13-20 March 2030 Unit Test Week" in lines          # a range stays one entry
    assert "17 Aug 2030 Sports Meet" in lines and "18 Aug 2030 Sports Meet" in lines   # a comma list is split
    assert "28 Aug 2030 Long label that wraps onto a second line" in lines             # a wrapped label is joined
    assert "4 Sep 2030 Teachers Meet" in lines                                         # the last block is read too
    assert not any("Page" in l or " of 1" in l for l in lines), "the page footer is not an entry"
    assert len(lines) == 8


def test_the_text_goes_through_the_reader_to_dated_proposals():
    got = {p.label: p for p in read_calendar(pdf_to_text(_grid_pdf(SAMPLE)), year_start="2030-03-01", year_end="2031-02-28")}
    assert (got["Founders Day"].date, got["Founders Day"].end_date) == ("2030-03-06", None)
    assert (got["Unit Test Week"].date, got["Unit Test Week"].end_date) == ("2030-03-13", "2030-03-20")


def test_a_pdf_with_no_grid_gives_its_plain_text_and_a_scan_gives_a_plain_instruction():
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 100), "15 Aug 2030 Independence Day")
    assert "15 Aug 2030 Independence Day" in pdf_to_text(doc.tobytes())
    blank = pymupdf.open()
    blank.new_page()
    with pytest.raises(PdfReadError, match="no text"):
        pdf_to_text(blank.tobytes())
    with pytest.raises(PdfReadError, match="could not be opened"):
        pdf_to_text(b"not a pdf")


def test_the_route_reads_a_pdf_and_refuses_a_bad_one_in_words(w):
    pdf = _grid_pdf({"Aug-2026": [("15", "Independence Day"), ("19-21", "Summative Assessment 1")],
                     "Oct-2026": [("2", "Gandhi Jayanti")]})
    r = w.c.post(READ, json={"pdf": base64.b64encode(pdf).decode()}, headers=w.p)
    assert r.status_code == 200, r.text
    got = {p["label"]: p for p in r.json()["proposals"]}
    assert got["Independence Day"]["date"] == "2026-08-15" and got["Independence Day"]["kind"] == "public"
    assert (got["Summative Assessment 1"]["kind"], got["Summative Assessment 1"]["endDate"]) == ("exam_window", "2026-08-21")
    for body, word in (({"pdf": "not base64!!"}, "whole"), ({"pdf": base64.b64encode(b"junk").decode()}, "could not be opened"),
                       ({"pdf": "eA==", "text": "x"}, "one of the three")):
        bad = w.c.post(READ, json=body, headers=w.p)
        assert bad.status_code == 422 and word in bad.text, (body, bad.text)
    assert w.c.post(READ, json={"pdf": base64.b64encode(pdf).decode()}, headers=w.t["ana"]).status_code == 403
