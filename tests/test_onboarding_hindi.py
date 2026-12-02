"""Every question, choice, help line and checklist title the onboarding wizard gets from the server in
English has a Hindi entry in the app, so a Hindi screen is not half English (ONB-1).

The server sends the wizard's text in English and the app translates it by looking the English up
(`tr` in frontend/lib/presentation/workspace/strings.dart). A question added here with no entry in
strings.dart or strings_hi_review.dart would show in English on a Hindi screen. This test reads the Dart
files as text, so it needs no Flutter; the entries in strings_hi_review.dart are machine-translated and
await a native reader."""
import re
from pathlib import Path

from academicos.operations import onboarding as ob

ROOT = Path(__file__).resolve().parents[1]
FILES = [ROOT / "frontend/lib/presentation/workspace/strings.dart",
         ROOT / "frontend/lib/presentation/workspace/strings_hi_review.dart"]
ENTRY = re.compile(r"""^\s+(?P<q>['"])(?P<k>(?:\\.|(?!(?P=q)).)*)(?P=q):""", re.M)


def _unescape(text: str) -> str:
    return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), text)


def _hindi_keys() -> set[str]:
    keys: set[str] = set()
    for f in FILES:
        keys |= {_unescape(m.group("k")) for m in ENTRY.finditer(f.read_text(encoding="utf-8"))}
    return keys


def _server_text() -> set[str]:
    out: set[str] = set()
    for s in ob.SECTIONS:
        out.add(s.intro)
        for f in s.fields:
            out |= {f.label, f.help, f.pattern_hint}
            out |= {label for _, label in (f.choices or ())}
    for d in ob.DOCUMENTS.values():
        out |= {d.title, d.help}
    return {t for t in out if t}


def test_every_wizard_question_has_hindi():
    missing = sorted(_server_text() - _hindi_keys())
    assert not missing, "add these to frontend/lib/presentation/workspace/strings_hi_review.dart:\n" + "\n".join(missing)


def test_every_section_has_a_hindi_title():
    assert all(s.title_hi.strip() for s in ob.SECTIONS)
