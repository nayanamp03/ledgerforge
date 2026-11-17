# Performance (Task 18)

Measured with `python -m scripts.perf_report` (median of 3 runs, each the median of 5 timings). Data: the seeded dataset
(745 employees, 150,155 attendance rows, 6,784 journal lines, 7,340 payroll rows).

## 18-month payroll (7,340 employee-months)

| Database | Before indexes | After indexes |
|---|---|---|
| SQLite | 2.72 s | 2.64 s |
| PostgreSQL 16 | 2.99 s | 3.00 s |

The time is Python calculation, not database waiting, so indexes cannot help it. That is exactly why it runs as a
**background job**: the API answers at once and the progress endpoint shows `done / total`.

## Eight queries, before and after the indexes of migration `0009_task_18` (ms, lower is better)

| Query | SQLite before | SQLite after | Postgres before | Postgres after |
|---|---|---|---|---|
| Q3 trial balance (sum all journal lines by account) | 3.91 | **2.61** | 3.08 | 3.03 |
| Q4 payroll rows of one month | 1.75 | 1.81 | 4.14 | 3.93 |
| Q5 ledger lines of one account in a date range | 1.17 | 1.00 | 1.40 | 1.51 |
| Q1 employee search `LIKE '%sha%'` | 0.15 | 0.14 | 0.33 | 0.34 |
| Q8 expenses of one vendor, newest first | 0.13 | 0.12 | 0.32 | 0.34 |
| Q2 attendance of one employee, one month | 0.10 | 0.10 | 0.23 | 0.25 |
| Q7 who worked in a department on a date | 0.11 | 0.10 | 0.46 | 0.48 |
| Q6 open invoices of one client | 0.12 | 0.11 | 0.26 | 0.26 |

## What EXPLAIN showed, and what I did

* **Q3** SQLite scanned `journal_lines` then looked up each entry. A covering index `(entry_id, account_code, debit, credit)`
  plus `(status, entry_date)` on entries removes the table reads: **-33 % on SQLite**.
* **Q8** needed a temporary sort (`USE TEMP B-TREE FOR ORDER BY`); index `(vendor_id, expense_date)` removes it.
* **Q5** gets `(account_code, entry_id)`; small gain.
* **Q1** (`LIKE '%text%'`) cannot use an ordinary index at all. On PostgreSQL the real fix at scale is a `pg_trgm` index. Not added: nobody searches 745 rows slowly.
* **Honest conclusion:** on PostgreSQL with this little data the planner already does the right thing and the new indexes change
  nothing measurable (differences above are noise). I kept them because the ledger grows every month and they are cheap
  insurance, but **the evidence for them is the SQLite number and the removed sort, not a Postgres speed-up.**
  Re-run `perf_report` on the hosted database once it holds real volume.

## Cached report

Trial balance, P&L and balance sheet share one expensive aggregate. It is cached for 5 minutes with a key that contains
a fingerprint of the ledger, so posting anything invalidates it at once (tested). Measured over HTTP on PostgreSQL:

| Endpoint | First call (MISS) | Next 20 calls (HIT, median) |
|---|---|---|
| `/reports/trial-balance` | 17.8 ms | 5.8 ms |
| `/reports/profit-and-loss` | 8.6 ms | 5.0 ms |

The gain is modest because the dataset is small; it grows with the ledger. Response header `X-Cache: HIT|MISS` shows which.

## The one number to watch daily

**p95 response time of `/health` plus the error rate (5xx share of requests)**, both visible in the JSON access log
(`duration_ms`, `status`). Reason: `/health` includes a database round trip, so slow or failing means the database or
the service is in trouble, and the 5xx share is what users actually feel. (Your own answer may differ: write it in your report.)

## Test coverage and the weakest area (Task 16)
Full run: **394 tests, 96 % line coverage** (`docs/evidence/pytest_coverage.txt`). The first measurement showed the weakest
areas were `payroll_posting.reconcile_payroll` (54 %) and the login endpoint (67 %); `tests/test_auth_login_and_reconcile.py`
adds 9 tests for them (wrong password, inactive user, tampered amounts, unposted runs). One module,
`app/routers/payroll_posting.py`, stays at 0 % because it is dead code (not mounted).
