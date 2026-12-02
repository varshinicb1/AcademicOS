"""How much of the app's text each language covers (LANG-1). Measured, not estimated.

Reads every `tr('...')` / `trf('...')` literal under frontend/lib (the English text is the key) and every key of a
language's tables, and prints, per language, how many keys have a translation and which files have the most gaps.
A string built at run time cannot be seen here, so the count is of literal keys only; the Dart test
`test/i18n/hindi_app_screens_test.dart` is what fails the build for a missed phone-app string.

    python scripts/i18n_coverage.py            # the table
    python scripts/i18n_coverage.py --gaps 20  # also the 20 files with most untranslated keys
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "frontend" / "lib"
WS = LIB / "presentation" / "workspace"
CALL = re.compile(r"""\btrf?\(\s*(?:r?'((?:[^'\\]|\\.)*)'|r?"((?:[^"\\]|\\.)*)")""")
ENTRY = re.compile(r"""^\s*(?:r?'((?:[^'\\]|\\.)*)'|r?"((?:[^"\\]|\\.)*)")\s*:""", re.M)


def _unescape(s: str) -> str:
    return s.replace("\\'", "'").replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\").replace("\\$", "$")


def used_keys() -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for f in LIB.rglob("*.dart"):
        if f.name.startswith("strings"):
            continue
        for m in CALL.finditer(f.read_text(encoding="utf-8")):
            out.setdefault(_unescape(m.group(1) if m.group(1) is not None else m.group(2)), set()).add(
                str(f.relative_to(LIB)))
    return out


def table_keys(path: Path, start_marker: str) -> set[str]:
    text = path.read_text(encoding="utf-8")
    i = text.find(start_marker)
    body = text[i:] if i >= 0 else text
    return {_unescape(a if a is not None else b) for a, b in ENTRY.findall(body)}


def languages() -> dict[str, tuple[set[str], str]]:
    """code -> (the keys it translates, how it was made). Add a language's table file here when it lands."""
    return {
        "hi": (table_keys(WS / "strings.dart", "const _hi = <String, String>{")
               | table_keys(WS / "strings_hi_review.dart", "const hiMachineTranslated"),
               "partly reviewed, partly machine-translated (strings_hi_review.dart is machine)"),
    }


def main() -> int:
    used = used_keys()
    print(f"literal keys used in frontend/lib: {len(used)}")
    langs = languages()
    for code, (keys, how) in langs.items():
        have = sum(1 for k in used if k in keys)
        print(f"{code}: {have}/{len(used)} = {100 * have / len(used):.1f}%  ({how})")
    if "--gaps" in sys.argv:
        n = int(sys.argv[sys.argv.index("--gaps") + 1])
        keys = langs["hi"][0]
        gaps: Counter[str] = Counter()
        for k, files in used.items():
            if k not in keys:
                for f in files:
                    gaps[f] += 1
        print(f"\nfiles with the most keys lacking Hindi (top {n}):")
        for f, c in gaps.most_common(n):
            print(f"  {c:5d}  {f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
