# LedgerForge: payroll and accounting engine (release candidate 1.0.0-rc1)

An API for a company's employees, attendance, leave, payroll, double-entry ledger, invoices, expenses and reports.
Python, FastAPI, PostgreSQL, Celery + Redis. Everything starts with one command.

## Start it (5 minutes, needs Docker)

```bash
git clone https://github.com/nayanamp03/ledgerforge.git
cd ledgerforge/phase-4
cp .env.example .env
```

Open `.env` and fill in three things (the file is never committed and never copied into an image):

| Setting | What to put |
|---|---|
| `SECRET_KEY` | run `python -c "import secrets; print(secrets.token_urlsafe(48))"` and paste the result |
| `POSTGRES_PASSWORD` | any long password you invent |
| `ADMIN_PASSWORD` | at least 12 characters; this is the password of `ADMIN_EMAIL` |

```bash
docker compose up --build
```

The first start takes a few minutes: it builds the image, creates the tables and loads the seed data (about 150,000 rows).
When you see `bootstrap finished`, open:

* **http://localhost:8000/ui**: the small web interface (log in, run payroll, view a payslip)
* **http://localhost:8000/docs**: every endpoint with a copy-paste example
* **http://localhost:8000/health**: should say `"database": "ok"`

Stop with `Ctrl+C`; `docker compose down` removes the containers (add `-v` to also delete the database).

### Without Docker (laptop, SQLite, no Redis)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env     # then set SECRET_KEY, and add these three lines:
#   DATABASE_URL=sqlite:///./ledgerforge.db
#   CELERY_ALWAYS_EAGER=true
#   ADMIN_PASSWORD=choose-12-plus-characters
python -m scripts.bootstrap
uvicorn app.main:app --reload
```

## Ten copy-paste examples

Replace `ADMIN_EMAIL` / password with yours. Needs `curl`; `jq` is optional.

```bash
export BASE=http://localhost:8000

# 1. Log in and keep the token
export TOKEN=$(curl -s -X POST $BASE/api/v1/auth/login -H "Content-Type: application/json" \
  -d '{"email":"admin@example.com","password":"YOUR_ADMIN_PASSWORD"}' | jq -r .access_token)

# 2. Is the service healthy? (also checks the database)
curl -s $BASE/health

# 3. Find an employee
curl -s "$BASE/api/v1/employees?q=sharma&page_size=3" -H "Authorization: Bearer $TOKEN"

# 4. One employee's salary on a date
curl -s "$BASE/api/v1/employees/EMP-0002/salary?on=2025-09-30" -H "Authorization: Bearer $TOKEN"

# 5. A payslip as JSON, then as PDF
curl -s $BASE/api/v1/payslips/EMP-0002/PR-2025-04 -H "Authorization: Bearer $TOKEN"
curl -s $BASE/api/v1/payslips/EMP-0002/PR-2025-04/pdf -H "Authorization: Bearer $TOKEN" -o payslip.pdf

# 6. Monthly payroll totals, compared with the official numbers
curl -s $BASE/api/v1/payroll/runs/PR-2025-04/summary -H "Authorization: Bearer $TOKEN"

# 7. Run the whole 18-month payroll in the background, then watch the progress
JOB=$(curl -s -X POST $BASE/api/v1/payroll/bulk-runs -H "Authorization: Bearer $TOKEN" | jq -r .job_id)
curl -s $BASE/api/v1/jobs/$JOB -H "Authorization: Bearer $TOKEN"        # repeat until "status":"SUCCEEDED"

# 8. Trial balance (second call is served from the cache: see the X-Cache header)
curl -si "$BASE/api/v1/reports/trial-balance" -H "Authorization: Bearer $TOKEN" | head -20

# 9. Download payroll rows for two months as a spreadsheet
curl -s "$BASE/api/v1/exports/payroll?format=xlsx&from_date=2025-04-01&to_date=2025-05-31" \
  -H "Authorization: Bearer $TOKEN" -o payroll.xlsx

# 10. Only what changed since a date (incremental export of new/leaving employees)
curl -s "$BASE/api/v1/exports/employees?since=2026-01-01" -H "Authorization: Bearer $TOKEN" -o employees_changes.csv
```

## Who can do what

| Role | Can |
|---|---|
| `ADMIN` | everything, including changing tax rules |
| `HR` | employees, attendance, leave, payroll, payslips, background jobs, employee/payroll exports |
| `ACCOUNTANT` | ledger, invoices, expenses, reports, payroll export, ledger export |
| `EMPLOYEE` | their own payslips and leave only |

Set `DEMO_USER_PASSWORD` in `.env` to also get `hr@ledgerforge.local`, `accountant@ledgerforge.local`, `employee@ledgerforge.local` (demo/staging only).

## Run the tests

```bash
pytest -q                                  # 394 tests
pytest -q --cov=app --cov-report=term-missing   # with coverage (95 %)
python smoke_test.py --base-url http://localhost:8000 --email admin@example.com --password '...'
python -m scripts.final_audit --out final_export      # the five official checks + payroll comparison
```

## If something goes wrong

| Symptom | Fix |
|---|---|
| `Set SECRET_KEY in .env` when starting compose | you skipped `cp .env.example .env` or left the value empty |
| `/health` says `"database":"error"` and returns 503 | the database is down or the URL is wrong: `docker compose logs db` |
| Job stays `QUEUED` | the worker is not running: `docker compose logs worker` and check Redis is healthy |
| `409 A bulk payroll job is already running` | one is in progress; wait, or look at `GET /api/v1/jobs` |
| Port 8000 busy | change `"8000:8000"` in `docker-compose.yml` |

More: [architecture](docs/ARCHITECTURE.md) · [deploy guide](docs/DEPLOY.md) · [hosting comparison](docs/HOSTING_COMPARISON.md) ·
[performance](docs/PERFORMANCE.md) · [backup and restore](docs/BACKUP_RESTORE.md) · [CI](docs/CI.md) ·
[release notes](RELEASE_NOTES.md) · [changelog](CHANGELOG.md)
