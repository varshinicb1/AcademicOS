"""SEC: a damaged or hostile .xlsx is a clear refusal, never a 500 (fuzz round, 2026-12-05)."""
from __future__ import annotations

import pytest

from academicos.operations.xlsx import XlsxError, read_rows, workbook


def _good() -> bytes:
    return workbook([("s", [["name", "phone"], ["Asha", "9876543210"]])])


def test_the_control_reads():
    assert read_rows(_good())[1][0] == "Asha"


@pytest.mark.parametrize("cut", [40, 120, 300, -60, -10])
def test_a_cut_off_workbook_is_refused(cut):
    data = _good()
    with pytest.raises(XlsxError):
        read_rows(data[:cut] if cut > 0 else data[:cut])


def test_no_single_damaged_byte_escapes_as_a_crash():
    """Flip every 7th byte of a real workbook: the answer is rows or an XlsxError, nothing else."""
    data = _good()
    for i in range(0, len(data), 7):
        bad = bytearray(data)
        bad[i] ^= 0xFF
        try:
            read_rows(bytes(bad))
        except XlsxError:
            pass


def test_the_upload_check_refuses_a_zip_with_an_impossible_version():
    """A damaged central directory (zip 'version 7.7') raised NotImplementedError out of the upload check."""
    from academicos.operations import upload_harness as uh
    data = bytearray(_good())
    eocd = bytes(data).rfind(b"PK\x01\x02")      # a central-directory entry: bytes 6-7 are 'version needed'
    data[eocd + 6] = 99
    det = uh.Detected(family="xlsx", content_type="x", extension="xlsx")
    with pytest.raises(uh.UploadRefused):
        uh.check_safe(bytes(data), det)
