# Scale, offline and cost: what is measured and what is not

Every number below says which it is. "Measured" has the command beside it. "Estimated" is a calculation
from list prices or from a measured figure and has not been billed or observed on a deployed service.

## Measured: the macro reads as the number of schools grows

Command: `PYTHONPATH=src python scripts/load_probe.py --schools N --rounds R` (Python 3.12, one process,
requests one at a time through the in-process app, throwaway data root, synthetic schools; nothing touches a
deployed service). Each school has a principal, a year, a calendar, a grade and saved macro settings; each
route is timed as that school's own principal.

| Schools | Route | p50 ms | p95 ms | max ms |
|---------|-------|--------|--------|--------|
| 10 (3 rounds) | `GET macro/settings` | 3.5 | 5.5 | 5.8 |
| 10 | `GET macro/calendar-summary` | 4.5 | 7.0 | 7.5 |
| 10 | `POST macro/calendar-import/read` (10 lines) | 4.8 | 6.0 | 12.1 |
| 100 (3 rounds) | `GET macro/settings` | 3.4 | 5.1 | 8.4 |
| 100 | `GET macro/calendar-summary` | 4.4 | 6.9 | 12.5 |
| 100 | `POST macro/calendar-import/read` | 4.4 | 6.4 | 10.9 |

At 100 schools the data on disk was 14.5 MB in all (curriculum 4.9 MB, users 3.1 MB) and the process peaked
at about 325 MB. Latency did not grow from 10 to 100 schools: every query is scoped by school, so a
school's request does not read another's rows.

**1000 schools: not measured yet.** The probe takes about 11 minutes at that size (it paces itself under the
app's own limit of 120 registrations a minute) and the run in this session was stopped before it finished.
Run `python scripts/load_probe.py --schools 1000 --rounds 1` and add its table here. Until then the 1000-school
row below is not an estimate either.

## What this does not show

- **Concurrency.** Requests ran one at a time. Many principals tapping together is not tested here.
- **Cloud SQL and the network.** The two relational stores are SQLite files synced to GCS as whole-file
  snapshots, which is why Cloud Run is pinned to one instance (AGENTS.md 5.5). That snapshot, not the
  reads above, is what grows with schools: its size and sync time are the limit to watch. Moving them to
  Cloud SQL is R-A1 in the developer handover and is the real step for more than a handful of schools.
- **Cold starts** on Cloud Run with `min-instances=0`.
- **A real school's volume** (a full 17-subject, 12-grade matrix and a year of sign-offs). The probe schools
  are small.

Run `python scripts/smoke_live.py <backend-url> --commit <sha>` against a deployed service after any deploy
(it is read-only and signs in nowhere). A concurrent load test belongs on the staging service in
[staging-and-budget.md](staging-and-budget.md), not on production.

## Offline

The school pages and phone apps keep each signed-in user's last read and show it, labelled with the time it
was saved, when the server cannot be reached; a refusal from the server is never covered up and another
user on the same phone never sees it (`frontend/test/ops_offline_test.dart`, TA-8 and SA-8).

**Sign-offs are queued** (MS-13). A subtopic signed off with no signal is kept on the phone, shown as
"Waiting to send", and sent when the connection returns with the `opId` it was made with, so the server
applies it once however often it is sent. One waiting change per subtopic (a second choice replaces the
first); different subtopics each wait. A sign-off that meets a newer version on the server (409) or is
refused is kept in the refused list with the server's reason and is never overwritten silently.
`POST /api/v1/curriculum/syllabus/progress/batch` replays up to 100 items in one request with the same
checks as a single save, for a client that prefers one request. Proved by `frontend/test/ops_offline_test.dart`,
`frontend/test/widget/syllabus_pages_test.dart` and `tests/test_syllabus_routes.py` (replay, conflict,
bounds, role). **Not tested:** on a real phone with the radio off; two phones signing off the same
subtopic while both are offline (the second to reconnect gets the 409 and is told).

## Estimated cost by number of schools (not billed)

Command: `python scripts/cost_model.py` (add `--schools N` for one size, `--json` for the assumptions). Every
price and usage figure in it is an **assumption** listed at the top of the script; none was read from a bill,
and the AI price is a placeholder until the provider's rate card is put in. The range is the point estimate
x0.75 to x1.6.

| Schools | Estimated monthly total (USD) | Per school | Needs R-A1 | Largest line |
|---------|-------------------------------|------------|------------|--------------|
| 1 | 79-168 (point 105) | 104.79 | no | Cloud SQL (55) |
| 10 | 111-237 (point 148) | 14.79 | no | Cloud SQL (55) |
| 100 | 566-1206 (point 754) | 7.54 | yes | AI provider (220) |
| 1000 | 4594-9800 (point 6125) | 6.12 | yes | AI provider (2200) |

What it says, and what it does not:

- **Up to about 10 schools** the bill is the fixed floor (Cloud SQL and one Cloud Run instance, about
  [infrastructure.md](infrastructure.md)'s 90-110 USD) and a school adds little.
- **Past 10 schools** the SQLite snapshot stores cannot run on more than one instance, so R-A1 (Cloud SQL
  for the two stores) comes first; the 100 and 1000 rows assume it is done and are the least certain.
- **From about 100 schools the AI provider and SMS lines, not the servers, are the largest costs**, so the
  token counts below matter more than the instance size.
- Not modelled: egress, a staging environment, support time, taxes, and the payment-gateway fee (no gateway
  is chosen).

## AI usage is now countable

Each provider call records the provider's own `prompt_tokens` and `completion_tokens` (counts only, never
prompt text) beside its latency and outcome, and `/health/llm` sums them since the process started
(`llm/telemetry.py`, `tests/test_llm_sarvam_hardening.py`). That gives the real per-month token figure to put
in `scripts/cost_model.py` in place of the assumption. **Still missing:** a per-school split, persistence
across restarts (the totals reset with the process; `ACOS_LLM_TELEMETRY_PATH` keeps the per-call lines), and
an alert on a spend threshold; those need the owner's choice of limit.

Put the first month's real bill beside this page when it arrives and replace the estimates.
