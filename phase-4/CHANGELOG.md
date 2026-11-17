# Changelog
All notable changes. Format: [Keep a Changelog](https://keepachangelog.com).

## [1.0.0-rc1] - 2026-11-17
### Added
- Background job for the 18-month payroll (`POST /api/v1/payroll/bulk-runs`, `GET /api/v1/jobs/{id}`) on Celery + Redis; progress stored in the database.
- Dockerfile, Docker Compose (API, worker, PostgreSQL, Redis), container bootstrap (migrate, seed an empty database, create admin).
- GitHub Actions CI: tests with coverage, PostgreSQL smoke test, container and secret checks.
- JSON structured logs with request ids; `/health` that checks the database (503 when it is down).
- Pagination (`page`, `page_size`, `X-Total-Count`) on every list endpoint; cached financial reports with ledger-fingerprint invalidation.
- Exports (CSV streaming, Excel) for employees, payroll and ledger with date filters and an incremental `since` mode.
- Small web interface at `/ui`; real examples on every endpoint in `/docs`; `smoke_test.py`, `scripts/final_audit.py`, `scripts/backup.py`, `scripts/perf_report.py`, `locustfile.py`.
- Migrations `0008_task_16` (background_jobs) and `0009_task_18` (performance indexes).
### Changed
- **Breaking:** every business route moved under `/api/v1` (old paths return 404). `/health` also remains at the root.
- Hosted `postgres://` and `postgresql://` URLs are converted to the installed psycopg2 driver.
- Runtime and test dependencies are split (`requirements.txt`, `requirements-dev.txt`).
