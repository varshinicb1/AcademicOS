"""The upload harness's file checks: what a school's file is, whether it is safe to
open, and its rows (ONB-2).

A school onboarding sends us spreadsheets, scanned certificates and logos from
machines we know nothing about. This module is the one place that decides, from
the bytes and never from the file name alone, what a file is and whether the
product will open it. It is pure: no store, no network, nothing written.

What it does
  * `detect`  the file's real type from its first bytes (CSV, .xlsx, PDF, PNG,
    JPEG), refusing a name that lies (`marks.pdf` that is a program), a legacy
    `.xls`/`.doc` (macros live there; the message says how to re-save it), and
    macro-enabled workbooks (`.xlsm`, or an .xlsx that carries `vbaProject.bin`).
  * `check_safe`  size per type; a zip bomb (declared size, ratio, entry count,
    path traversal); PDFs that run code or carry files (`/JavaScript`, `/Launch`,
    `/EmbeddedFile`, ...) or are encrypted; images that are too large to decode
    safely; the EICAR test signature; and, only when the operator configured one,
    a ClamAV daemon (`ACOS_CLAMD_SOCKET` or `ACOS_CLAMD_HOST`).
  * `table_rows`  the rows of a CSV (BOM, UTF-16, Windows-1252, `;` and tab
    delimiters) or the first sheet of an .xlsx, with cells cleaned (non-breaking
    spaces, `NULL`/`N/A`, Excel's `9.87E+09` phone numbers).
  * `map_header`  the file's own column names to the import's columns, by a list
    of aliases ("Student Name" is `name`, "Class" is `grade`), and the columns
    that were not understood, so the school is told instead of silently losing them.

What it does not do: it is not an antivirus engine. Without a configured scanner
the answer says `scanned: "structural"`, never "clean". `ACOS_UPLOAD_SCAN=required`
(the default when ACOS_ENV=production) makes an unreachable scanner refuse the file instead of letting it
through; `structural` opts out on purpose.
"""
from __future__ import annotations

import csv
import io
import os
import re
import socket
import struct
import zipfile
from dataclasses import dataclass, field
from typing import Optional

MAX_SHEET_BYTES = 2_000_000          # a roster of 2,000 rows is well under 500 KB
MAX_DOC_BYTES = 5_000_000            # a scanned certificate or a letterhead
MAX_IMAGE_PIXELS = 40_000_000        # decoding more than this is a decompression bomb
MAX_ZIP_ENTRIES = 500
MAX_ZIP_RATIO = 200
MAX_UNPACKED = 20_000_000
MAX_CELL_CHARS = 2_000
EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"

FAMILY_TYPES = {
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
    "png": "image/png",
    "jpeg": "image/jpeg",
}
SHEET_FAMILIES = ("csv", "xlsx")
EXTENSIONS = {"csv": {"csv", "txt"}, "xlsx": {"xlsx"}, "pdf": {"pdf"}, "png": {"png"}, "jpeg": {"jpg", "jpeg"}}

_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_PROGRAMS = (b"MZ", b"\x7fELF", b"#!", b"\xca\xfe\xba\xbe", b"\xfe\xed\xfa", b"\xcf\xfa\xed\xfe")
_PDF_ACTIVE = (b"/JavaScript", b"/JS", b"/Launch", b"/EmbeddedFile", b"/RichMedia", b"/SubmitForm", b"/ImportData")
_ACTIVE_ZIP_PARTS = ("vbaproject.bin", "xl/embeddings/", "xl/activex/", "xl/macrosheets/")


class UploadRefused(ValueError):
    """The file cannot be accepted; the message tells the person what to do next."""

    def __init__(self, message: str, code: str = "refused"):
        super().__init__(message)
        self.code = code


@dataclass
class Detected:
    family: str                      # csv | xlsx | pdf | png | jpeg
    content_type: str
    extension: str
    notes: list[str] = field(default_factory=list)


@dataclass
class SafetyReport:
    scanned: str = "structural"      # structural | clamav
    warnings: list[str] = field(default_factory=list)


def _extension(filename: str) -> str:
    name = (filename or "").rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def clean_filename(filename: str) -> str:
    """A name safe to show and to put in a download header: no path, no control
    characters, no quotes, at most 120 characters."""
    name = (filename or "file").replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r'[\x00-\x1f\x7f"<>|:*?;]+', "_", name).strip(" .") or "file"
    return name[:120]


def detect(data: bytes, filename: str, allowed: tuple[str, ...]) -> Detected:
    """The file's type from its bytes. `allowed` is the families this upload takes."""
    if not data:
        raise UploadRefused("this file is empty; choose the file again", "empty")
    ext = _extension(filename)
    head = data[:16]
    if ext in ("xlsm", "xlsb", "xltm", "docm", "pptm"):
        raise UploadRefused("macro-enabled Excel files are not accepted; open it in Excel and use "
                            "File > Save As > Excel Workbook (.xlsx) or CSV", "macro")
    if head.startswith(_OLE):
        raise UploadRefused("this is an old-format Office file (.xls/.doc); open it in Excel and use "
                            "File > Save As > Excel Workbook (.xlsx) or CSV, then upload that", "legacy_office")
    if any(head.startswith(p) for p in _PROGRAMS):
        raise UploadRefused("this file is a program, not a document or a spreadsheet", "program")
    if head.startswith(b"%PDF-"):
        family = "pdf"
    elif head.startswith(b"\x89PNG\r\n\x1a\n"):
        family = "png"
    elif head.startswith(b"\xff\xd8\xff"):
        family = "jpeg"
    elif head.startswith(b"PK\x03\x04"):
        family = "xlsx"
    elif head.startswith(b"<svg") or b"<svg" in data[:512].lower():
        raise UploadRefused("SVG images are not accepted (they can carry scripts); save it as PNG or JPEG", "svg")
    elif head.startswith((b"GIF8", b"BM", b"RIFF")):
        raise UploadRefused("this image type is not accepted; save it as PNG or JPEG", "image_type")
    else:
        family = "csv"
    if family == "xlsx" and ext not in ("xlsx", ""):
        raise UploadRefused(f"this is a zip archive, not an .xlsx workbook (its name ends in .{ext}); "
                            "upload the .xlsx itself", "zip")
    if family not in allowed:
        wanted = " or ".join(sorted({"CSV" if f == "csv" else "Excel (.xlsx)" if f == "xlsx" else f.upper()
                                     for f in allowed}))
        raise UploadRefused(f"this upload takes {wanted}; this file is {family.upper()}", "wrong_type")
    notes: list[str] = []
    if ext and ext not in EXTENSIONS[family]:
        notes.append(f"the name ends in .{ext} but the contents are {family.upper()}; read as {family.upper()}")
    return Detected(family=family, content_type=FAMILY_TYPES[family], extension=sorted(EXTENSIONS[family])[0],
                    notes=notes)


def check_safe(data: bytes, detected: Detected) -> SafetyReport:
    """Refuse a file that is too large or carries active content; otherwise say what
    was checked. Raises UploadRefused."""
    report = SafetyReport(warnings=list(detected.notes))
    limit = MAX_SHEET_BYTES if detected.family in SHEET_FAMILIES else MAX_DOC_BYTES
    if len(data) > limit:
        raise UploadRefused(f"this file is {len(data) / 1e6:.1f} MB; the most this upload takes is "
                            f"{limit / 1e6:.0f} MB. For a spreadsheet, split it by class; for a scan, "
                            "lower its resolution", "too_large")
    if EICAR in data:
        raise UploadRefused("this file was blocked: it carries the antivirus test signature", "virus")
    fam = detected.family
    if fam == "csv" and b"\x00" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise UploadRefused("this does not look like a text CSV file (it holds binary data); "
                            "save it as CSV from Excel and try again", "binary")
    if fam == "xlsx":
        _check_zip(data)
    elif fam == "pdf":
        _check_pdf(data)
    elif fam in ("png", "jpeg"):
        _check_image(data, report)
    _clamav(data, report)
    return report


def _check_zip(data: bytes) -> None:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, NotImplementedError, ValueError, OSError):
        raise UploadRefused("this is not a complete Excel .xlsx file; save it again from Excel", "bad_zip") from None
    with z:
        infos = z.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise UploadRefused("this workbook has too many parts to import; keep one sheet of rows", "zip_bomb")
        unpacked = 0
        for i in infos:
            n = i.filename
            if n.startswith(("/", "\\")) or ".." in n.replace("\\", "/").split("/"):
                raise UploadRefused("this workbook has an unsafe part name and was refused", "zip_path")
            if any(n.lower().startswith(p) or n.lower().endswith(p) for p in _ACTIVE_ZIP_PARTS):
                raise UploadRefused("this workbook contains macros or embedded objects and was refused; "
                                    "copy the rows into a new workbook or save as CSV", "macro")
            unpacked += i.file_size
            if i.compress_size and i.file_size / max(i.compress_size, 1) > MAX_ZIP_RATIO and i.file_size > 1_000_000:
                raise UploadRefused("this workbook expands far beyond its size and was refused", "zip_bomb")
        if unpacked > MAX_UNPACKED:
            raise UploadRefused("this workbook is too large once opened; keep one sheet of the rows to import",
                                "zip_bomb")
        if "xl/workbook.xml" not in z.namelist():
            raise UploadRefused("this zip file is not an Excel workbook", "bad_zip")


def _check_pdf(data: bytes) -> None:
    if b"%%EOF" not in data[-2048:]:
        raise UploadRefused("this PDF looks cut off (it did not upload whole); choose it again", "pdf_truncated")
    if b"/Encrypt" in data:
        raise UploadRefused("this PDF is password-protected; remove the password and upload it again",
                            "pdf_encrypted")
    for token in _PDF_ACTIVE:
        if re.search(re.escape(token) + rb"(?![A-Za-z])", data):
            raise UploadRefused("this PDF contains scripts or attached files and was refused; print it to a "
                                "new PDF (Print > Save as PDF) and upload that", "pdf_active")


def _image_size(data: bytes, family: str) -> Optional[tuple[int, int]]:
    if family == "png" and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    if family == "jpeg":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return w, h
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    return None


def _check_image(data: bytes, report: SafetyReport) -> None:
    fam = "png" if data.startswith(b"\x89PNG") else "jpeg"
    size = _image_size(data, fam)
    if size is None or size[0] < 1 or size[1] < 1:
        raise UploadRefused("this image could not be read; save it again as PNG or JPEG", "image_unreadable")
    if size[0] * size[1] > MAX_IMAGE_PIXELS:
        raise UploadRefused(f"this image is {size[0]} x {size[1]} pixels, which is too large to process; "
                            "reduce it to under 6000 x 6000", "image_huge")
    if size[0] < 100 or size[1] < 100:
        report.warnings.append(f"this image is only {size[0]} x {size[1]} pixels; it may print blurred")
    try:                                               # a full decode, when Pillow is there
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
        with Image.open(io.BytesIO(data)) as im:
            im.load()
    except ImportError:
        report.warnings.append("the image was checked by its header only; no full decoder is installed")
    except Exception:  # noqa: BLE001 - any decoder failure is "not a usable image"
        raise UploadRefused("this image is damaged and could not be opened; save it again as PNG or JPEG",
                            "image_unreadable") from None


def scan_required() -> bool:
    """Production refuses uploads when no scanner answers, unless the operator has said
    ACOS_UPLOAD_SCAN=structural on purpose (ONB-3). Elsewhere the strict content checks stand alone."""
    mode = os.environ.get("ACOS_UPLOAD_SCAN", "").strip().lower()
    if mode:
        return mode == "required"
    return os.environ.get("ACOS_ENV", "").strip().lower() == "production"


def _clamav(data: bytes, report: SafetyReport) -> None:
    """Scan with the operator's ClamAV daemon, when there is one."""
    sock_path, host = os.environ.get("ACOS_CLAMD_SOCKET"), os.environ.get("ACOS_CLAMD_HOST")
    required = scan_required()
    if not sock_path and not host:
        if required:
            raise UploadRefused("uploads are paused: the virus scanner is not set up on this server. "
                                "Tell your AcademicOS contact; nothing was lost", "scanner_missing")
        return
    try:
        if sock_path:
            s = socket.socket(socket.AF_UNIX)
            s.settimeout(15)
            s.connect(sock_path)
        else:
            s = socket.create_connection((host, int(os.environ.get("ACOS_CLAMD_PORT", "3310"))), timeout=15)
        with s:
            s.sendall(b"zINSTREAM\0")
            for i in range(0, len(data), 8192):
                chunk = data[i:i + 8192]
                s.sendall(struct.pack(">I", len(chunk)) + chunk)
            s.sendall(struct.pack(">I", 0))
            answer = s.recv(4096).decode("utf-8", "replace").strip("\0\n ")
    except (OSError, ValueError):
        if required:
            raise UploadRefused("uploads are paused: the virus scanner did not answer. Try again in a "
                                "minute; nothing was lost", "scanner_down") from None
        report.warnings.append("the virus scanner did not answer; the file was checked structurally only")
        return
    if answer.endswith("FOUND"):
        raise UploadRefused("this file was blocked by the virus scanner", "virus")
    if not answer.endswith("OK"):
        raise UploadRefused("the virus scanner gave an answer this server does not understand; try again",
                            "scanner_down")
    report.scanned = "clamav"


def scan_http(data: bytes) -> SafetyReport:
    """The virus scan for an upload route that has its own type checks (photos, scans, logo, leave
    documents, question-bank ingest). A refused file is a 422, a scanner that is missing or down in
    production a 503, both with a message that says what to do next."""
    from fastapi import HTTPException
    report = SafetyReport()
    try:
        _clamav(data, report)
    except UploadRefused as e:
        raise HTTPException(422 if e.code == "virus" else 503, str(e)) from None
    return report


# ------------------------------------------------------------------ tables

_NULLS = {"null", "nan", "n/a", "na", "none", "-", "--", "nil", "#n/a"}
_SCI = re.compile(r"^\d(\.\d+)?[eE]\+?\d+$")


def decode_text(data: bytes) -> tuple[str, list[str]]:
    """The CSV text and what was assumed about its encoding."""
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", "replace"), []
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace"), ["the file was saved as UTF-16 (Excel's 'Unicode Text'); read as such"]
    try:
        return data.decode("utf-8"), []
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace"), [
            "the file is not UTF-8; read as Windows-1252, so check names with accents or Hindi letters. "
            "In Excel use Save As > CSV UTF-8 to be safe"]


def clean_cell(value: str) -> str:
    v = (value or "").replace("\xa0", " ").replace("​", "").strip()
    if v.startswith("'") and len(v) > 1:                   # Excel's "keep as text" marker
        v = v[1:]
    if v.lower() in _NULLS:
        return ""
    if _SCI.match(v):                                       # 9.87E+09 -> a phone number Excel mangled
        try:
            v = str(int(float(v)))
        except ValueError:
            v = v                                           # not a number after all: keep the text
    return v[:MAX_CELL_CHARS]


def table_rows(data: bytes, family: str) -> tuple[list[list[str]], list[str]]:
    """Every row of the file as cleaned text cells, and notes about how it was read."""
    notes: list[str] = []
    if family == "xlsx":
        from .xlsx import XlsxError, read_rows
        try:
            raw = read_rows(data)
        except XlsxError as e:
            raise UploadRefused(str(e), "bad_xlsx") from None
    else:
        text, notes = decode_text(data)
        sample = text[:4096]
        delim = max((",", ";", "\t", "|"), key=sample.count)
        if sample.count(delim) == 0:
            delim = ","
        elif delim != ",":
            notes.append(f"the columns are separated by {'a tab' if delim == chr(9) else repr(delim)}; read as such")
        try:
            raw = list(csv.reader(io.StringIO(text), delimiter=delim))
        except csv.Error as e:
            raise UploadRefused(f"this CSV could not be read ({e}); save it again from Excel as CSV UTF-8",
                                "bad_csv") from None
    return [[clean_cell(c) for c in r] for r in raw], notes


def norm_header(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (h or "").strip().lower()).strip("_")


def map_header(raw: list[str], columns: list[str], aliases: dict[str, tuple[str, ...]]
               ) -> tuple[list[str], list[str], list[str]]:
    """The header to import with, what was renamed, and the columns not understood.

    `aliases` maps a column to other names schools use for it. A column is renamed
    only on an exact alias match, so the school is never silently guessed at; a column
    that matches nothing is reported, and (when close to one) with a suggestion."""
    import difflib
    lookup = {norm_header(c): c for c in columns}
    for col, names in aliases.items():
        for n in names:
            lookup.setdefault(norm_header(n), col)
    out, renamed, unknown, used = [], [], [], set()
    for h in raw:
        n = norm_header(h)
        target = lookup.get(n)
        if target and target not in used:
            used.add(target)
            out.append(target)
            if n != target:
                renamed.append(f"read column '{h}' as '{target}'")
        else:
            out.append(n)
            if n:
                close = difflib.get_close_matches(n, list(lookup), n=1, cutoff=0.8)
                unknown.append(f"column '{h}' was not used" + (f" (did you mean '{lookup[close[0]]}'?)"
                                                                  if close and lookup[close[0]] not in used else ""))
    return out, renamed, unknown
