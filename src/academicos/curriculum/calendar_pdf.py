"""Text out of a school's calendar PDF, for the calendar reader (MS-1).

Many Indian school calendars are a page of month grids, each with a "DATE / EVENTS & HOLIDAYS" list beside
it that gives only the day of the month; the month is in the grid's heading ("March-2027"). Read line by
line that loses the month. This module reads the words with their positions, takes each month's list, and
writes one line per entry with the date spelled out ("13-20 July 2027 P.A-1 Exam"), which
`calendar_ingest.read_calendar` already understands. A PDF without that layout gives its plain text.

A scanned PDF has no text to read. It is read with OCR (Tesseract, the optional `ocr` extra and the
`tesseract` program): each page is drawn, read, and put back as a PDF with a text layer, and then the
same reading applies. OCR can misread a digit, so the caller is told the file was a scan and marks every
entry "check it". Without the OCR engine the answer says what to do instead.
"""
from __future__ import annotations

import re
from typing import Iterable

_MONTH_HEAD = re.compile(r"^([A-Za-z]{3,9})\s*[-'’]?\s*(\d{4})$")
_SPEC = re.compile(r"^\d{1,2}(?:\s*[-–—]\s*\d{1,2})?(?:\s*,\s*\d{1,2}(?:\s*[-–—]\s*\d{1,2})?)*$")
MAX_PAGES = 30
OCR_DPI = 300


class PdfReadError(ValueError):
    """The PDF could not be opened or has no readable text; the message says what to do."""


def _lines(words: Iterable[tuple], x_min: float, y_min: float, y_max: float) -> list[list[tuple]]:
    """Words right of `x_min` between the two heights, grouped into visual lines, left to right."""
    chosen = sorted((w for w in words if w[0] >= x_min - 3 and y_min < (w[1] + w[3]) / 2 < y_max),
                    key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    out: list[list[tuple]] = []
    for w in chosen:
        mid = (w[1] + w[3]) / 2
        if out and abs(mid - (out[-1][0][1] + out[-1][0][3]) / 2) <= 3:
            out[-1].append(w)
        else:
            out.append([w])
    return [sorted(line, key=lambda w: w[0]) for line in out]


def _specs(spec: str) -> list[str]:
    """"17,18" -> ["17", "18"]; "13-20" stays one range."""
    return [s.strip().replace(" ", "") for s in spec.split(",") if s.strip()]


def _page_entries(page) -> list[str]:
    words = page.get_text("words")
    footers = [(w[1] + w[3]) / 2 for w in words if w[4].lower() == "page"]
    words = [w for w in words if not any(abs((w[1] + w[3]) / 2 - y) <= 4 for y in footers)]   # "Page 1 of 3"
    heads = [w for w in words if w[4] == "DATE"]
    if not heads:
        return []
    heads.sort(key=lambda w: w[1])
    month_words = [w for w in words if _MONTH_HEAD.match(w[4])]
    out: list[str] = []
    for i, h in enumerate(heads):
        near = sorted((m for m in month_words if abs(m[1] - h[1]) <= 18 and m[0] < h[0]), key=lambda m: abs(m[1] - h[1]))
        if not near:
            continue
        mm = _MONTH_HEAD.match(near[0][4])
        month, year = mm.group(1), mm.group(2)
        # a list runs down beside its month's grid, so its last line can sit level with the next month's heading
        y_max = heads[i + 1][1] - 1 if i + 1 < len(heads) else page.rect.height
        current: list[str] | None = None
        for line in _lines(words, h[0], h[3], y_max):
            first = line[0][4]
            if first.lower() == "page":                # a footer ("Page 1 of 3"), not part of the list
                continue
            rest = " ".join(w[4] for w in line[1:])
            # "17, 18 Annual Day": a comma list can be split across words
            j = 0
            spec = first
            while j + 1 < len(line) - 1 and (spec.endswith(",") or line[j + 1][4].startswith(",") or line[j + 1][4] in "-–—"):
                j += 1
                spec += line[j][4]
            if _SPEC.match(spec.replace(" ", "")) and j + 1 < len(line) + 1:
                rest = " ".join(w[4] for w in line[j + 1:])
                current = []
                for s in _specs(spec):
                    out.append(f"{s} {month} {year} {rest}".strip())
                    current.append(len(out) - 1)
            elif current:                         # a wrapped label: it belongs to the entry above
                for k in current:
                    out[k] = f"{out[k]} {' '.join(w[4] for w in line)}"
    return out


def _ocr_pdf(doc) -> bytes:
    """The scanned document as a PDF with a text layer, from Tesseract."""
    try:
        import pytesseract
        from PIL import Image
        import pymupdf
    except ImportError:
        raise PdfReadError("this PDF is a scan and this server has no OCR; paste the calendar's text, "
                           "or send the original file") from None
    out = pymupdf.open()
    try:
        for page in doc:
            pix = page.get_pixmap(dpi=OCR_DPI)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            one = pytesseract.image_to_pdf_or_hocr(img, extension="pdf", config="--psm 6")
            with pymupdf.open(stream=one, filetype="pdf") as p:
                out.insert_pdf(p)
    except pytesseract.TesseractNotFoundError:
        raise PdfReadError("this PDF is a scan and this server has no OCR; paste the calendar's text, "
                           "or send the original file") from None
    except Exception as e:                                         # noqa: BLE001 - any OCR failure, one message
        raise PdfReadError("this scan could not be read; send a clearer scan, or paste the calendar's text") from e
    try:
        return out.tobytes()
    finally:
        out.close()


def read_pdf(data: bytes, *, _scanned: bool = False) -> tuple[str, bool]:
    """The calendar PDF's entries and whether the file was a scan that OCR read."""
    try:
        import pymupdf
    except ImportError:                                            # pragma: no cover - a declared dependency
        raise PdfReadError("this server cannot read PDFs; paste the calendar's text instead") from None
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as e:                                         # noqa: BLE001 - any parse failure, one message
        raise PdfReadError("this file could not be opened as a PDF; upload the calendar again or paste its text") from e
    with doc:
        if doc.page_count > MAX_PAGES:
            raise PdfReadError(f"this PDF has {doc.page_count} pages; upload only the calendar pages")
        entries: list[str] = []
        plain: list[str] = []
        for page in doc:
            entries.extend(_page_entries(page))
            plain.append(page.get_text())
        text = "\n".join(plain).strip()
        if not entries and not text:
            if _scanned:
                raise PdfReadError("no text could be read from this scan; send a clearer scan, or paste the calendar's text")
            ocr_data = _ocr_pdf(doc)
            return read_pdf(ocr_data, _scanned=True)[0], True
    return ("\n".join(entries) if entries else text), _scanned


def pdf_to_text(data: bytes) -> str:
    """The calendar PDF's entries, one per line, or its plain text when it is not a month-grid calendar."""
    return read_pdf(data)[0]
