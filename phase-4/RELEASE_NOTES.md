# Release notes: LedgerForge v1.0.0-rc1 (to become v1.0.0)

## Included
* Employees, org structure, salary history, attendance and leave
* Payroll engine with dated Indian tax rules; monthly runs (process, approve, pay, reverse); payslips (JSON and PDF)
* Immutable double-entry ledger with reversals; payroll posting; invoices, receivables, vendors, expenses
* Trial balance, profit and loss, balance sheet, statutory reports (PF, ESI, TDS, professional tax)
* JWT login and four roles; every endpoint protected
* **New in this release:** versioned API, background payroll job with progress, Docker/Compose, CI, health check, JSON logs, pagination, report cache, exports, backup/restore tooling, web interface, documentation

## Verified
* Official checks 5/5 and payroll comparison 7,340/7,340 on both SQLite and a local PostgreSQL 16 (see `docs/evidence/`)
* Smoke test 11/11 on both; backup restored with identical row counts (32 tables) on PostgreSQL
* Test suite: 394 tests, coverage 95 %

## Not included / known limits (be honest in the demo)
* Verified locally: Docker image builds successfully, `docker compose up --build` starts PostgreSQL, Redis, API, and the Celery worker, and the worker connects to Redis. The clean-folder validation remains documented in `docs/RELEASE_CANDIDATE.md`.
* The report cache is per process: with several API workers each keeps its own copy (still never stale).
* The bulk payroll job only calculates and compares; it does not post to the ledger.
* **Tax cliff (found while testing):** income just under the new-regime rebate limit pays no tax, and slightly above it pays tax with no marginal relief (example: 1,149,542 pays 0, 1,221,625 pays 22,490). The engine follows the official dataset (7,340/7,340 rows match), so it was not changed; see `test_known_limit_there_is_a_cliff_where_the_rebate_stops`.
* `app/routers/payroll_posting.py` is an old router that is not mounted (the same endpoints live in `app/routers/ledger.py`); it is dead code and shows 0 % coverage.
* No half-day leave, no multi-company, no email notifications, no refresh tokens, no rate limiting.
* Employee search uses `LIKE '%text%'`, which will need a trigram index at large scale.
* Live deployment, the hosted-database evidence and the demo recording are yours to add (see `docs/REPORT_PHASE4.md`).
* `alembic check` reports one index (`uq_journal_entries_once_only_source`) that exists in models/migrations history differently; it predates this phase.
