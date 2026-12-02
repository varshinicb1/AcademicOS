# Holistic Progress Card (HPC-1)

A narrative, observation-based card beside the marks report card, with the viewpoints of the teacher, a peer
view the teacher records, the student, and the family. Code: `operations/hpc.py`, `hpc_routes.py`; tests:
`tests/test_hpc.py`.

## What ships, and what does not
- Ships: the mechanism. Stages (NEP 5+3+3+4), competencies per stage, a three-level scale (`beginner`,
  `progressing`, `proficient`), four viewpoints, a short reflection from each, consent and audit on every write,
  reads logged. No ranking, no comparison of children.
- **Does not ship the official competency list or wording.** AGENTS.md section 7: nothing is invented. A
  principal loads each stage's list from the official NCERT/PARAKH (or the state's) document with
  `PUT /api/v1/hpc/framework/{stage}`. Until then the card says it has no framework. **Owner: someone with the
  official documents loads the lists** (or sends them to be turned into a seed file).
- The three levels are AcademicOS's neutral scale. Whether a board's own level names differ is to be checked
  against its document and mapped on screen.
- A peer view is the teacher recording what classmates said. A child never rates a named classmate.

## Not built yet
- Screens (the class sheet, the student's own page, the printable card) and the PDF. The JSON is complete.
- Hindi strings for those screens, and a seed list once the official text is in hand.
- Any claim of matching Gujarat's digital HPC: not checked.
