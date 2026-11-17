# Phase 4 report: Tasks 16 to 20

Items marked **[YOU]** need something only you can produce (a live URL, a screenshot, your own words). Everything else is filled with real output from my runs.

## Task 16: Make it a product
| Requirement | Result | Evidence |
|---|---|---|
| 18-month payroll as a background job with progress endpoint | `POST /api/v1/payroll/bulk-runs` then `GET /api/v1/jobs/{id}` | `tests/test_background_jobs.py` |
| All routes under `/api/v1` | yes; old paths 404 | `tests/test_versioning_and_health.py` |
| 30+ tests, coverage, weakest area | 394 tests; coverage 96 % | `docs/evidence/pytest_coverage.txt` |
| Dockerfile without secrets | `.dockerignore`, no blanket COPY, tested | `tests/test_platform.py` |
| Compose with API, database, queue | `docker-compose.yml` (+ worker) | **[YOU]** screenshot of `docker compose ps` |
| Tag v1.0.0-rc1, clone and compose steps | `docs/RELEASE_CANDIDATE.md` | **[YOU]** run the tag commands |
| Think for yourself: CI | `.github/workflows/ci.yml`, explained in `docs/CI.md` | **[YOU]** link to a green run |

## Task 17: Release to production
| Requirement | Result |
|---|---|
| Hosting comparison table and choice | `docs/HOSTING_COMPARISON.md` (**[YOU]** verify non-Render cells, write your reason) |
| Hosted PostgreSQL, settings as env vars | `docs/DEPLOY.md` (**[YOU]** do it) |
| Deploy from tag, migrate, load | container bootstrap; **[YOU]** live link |
| `smoke_test.py` | written; passed 11/11 locally on SQLite and PostgreSQL (`docs/evidence/smoke_test_*.txt`); **[YOU]** run against the live address |
| UX layer: login, run payroll, view payslip on a phone | `/ui`; **[YOU]** phone screenshot |
| Checks on live data | `scripts/final_audit.py`; local PostgreSQL run in `docs/evidence/final_audit_postgres.txt`; **[YOU]** run on live |
| Think: what breaks first with 100 users? | my guess to test in Task 18 with Locust: the single API process doing CPU-heavy payslip/PDF and payroll work, and database connections; **[YOU]** write yours, then run `locustfile.py` |

## Task 18: Fast and recoverable
Performance table: `docs/PERFORMANCE.md` (honest: no measurable gain from indexes on PostgreSQL at this size; 33 % on one SQLite query).
Pagination: every list endpoint. Cache: reports, with `X-Cache` header. JSON logs and `/health` that returns 503 when the database fails (tested).
Backup restored into a fresh PostgreSQL with identical row counts: `docs/evidence/backup_restore_postgres.txt`.
Optional Locust test: `locustfile.py` (**[YOU]** run and record the slowest response). Think: the one number to watch is in `docs/PERFORMANCE.md`.

## Task 19: Exports and documentation
Exports (CSV streaming, Excel) with date filters and incremental `since`; payroll export equals official rows 7,340/7,340 (`docs/evidence/final_audit_postgres.txt`, step 4).
Examples on every endpoint (test enforces it). README with 10 copy-paste examples, Mermaid diagram in `docs/ARCHITECTURE.md`.
**[YOU]** Friend test: give the README to a friend with no help; write below what they stumbled on and what you fixed.

| Where they got stuck | What I changed |
|---|---|
| | |

## Task 20: Final audit, demo, handover
Five official checks: 5/5. Payroll comparison: 7,340/7,340 (`docs/evidence/final_audit_postgres.txt`, local; **[YOU]** repeat on the live database and paste it here).
`RELEASE_NOTES.md` written (edit "Known limits" to match what you really observed). **[YOU]** tag v1.0.0, record the demo (`docs/DEMO_SCRIPT.md`), do the Final Challenge (`docs/FINAL_CHALLENGE.md`).
