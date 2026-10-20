# LedgerForge

The payroll, accounting and employee data engine behind **Aura Workforce** (Growmar, Python track).
It serves one fictional client, **Zenith Nova Technologies** (745 people on record). *All names and data are fictional and for training only.*

**Phase 1 status (Tasks 1 to 5):** project setup, company data model with migrations, one-command data loader,
employee and team API, effective-dated salary history. 56 automated tests.

## Run this project in 10 steps

```bash
# 1. Install Python 3.11 or newer and Git
# 2. Get the code
git clone https://github.com/nayanamp03/ledgerforge.git
cd ledgerforge
# 3. Create a virtual environment
python -m venv .venv
# 4. Activate it   (Windows PowerShell: .venv\Scripts\Activate.ps1)
source .venv/bin/activate
# 5. Install the libraries
pip install -r requirements.txt
# 6. Create your settings file   (Windows: copy .env.example .env)
cp .env.example .env
# 7. Build the database tables (Alembic migrations)
alembic upgrade head
# 8. Load the whole company with one command (safe to run again)
python -m scripts.seed_example
# 9. Start the API, then open http://127.0.0.1:8000/docs
uvicorn app.main:app --reload
# 10. Run the tests
pytest
```

The data files for Phase 1 are already in `data/`. SQLite is used by default, so nothing else has to be installed.
Switch to PostgreSQL later by changing `DATABASE_URL` in `.env` (see `docker-compose.dev.yml`).

## What you can do (open `/docs` for the interactive page)

| Area | Endpoints |
|---|---|
| System | `GET /health` |
| Departments | `GET /departments`, `GET /departments/{id}`, `GET /departments/{id}/members?on=2025-06-30` (who was in a department on a date) |
| Employees | `GET /employees` (search `q`, `department_id`, `employment_status`, `include_exited`, `page`, `page_size`), `GET/PATCH/DELETE /employees/{id}`, `POST /employees` |
| Teams | `GET /employees/{id}/team` (direct reports; `include_exited=true` to include people who left) |
| Salary | `GET /employees/{id}/salary?on=2025-12-31` (pay valid on a date), `GET /employees/{id}/salary/revisions` (history), `POST /employees/{id}/salary/revisions` (record a raise) |

Errors: unknown id gives **404**, bad input gives **422**, a conflict (duplicate e-mail, backdated raise, already left) gives **409**.

## Project layout

```
app/            models.py (tables) · schemas.py (input/output shapes) · routers/ (endpoints) · services/ (business rules)
alembic/        numbered database migrations (0001 org model, 0002 salary model)
scripts/        seed.py = the one-command loader
data/           the CSV files the loader reads
tests/          56 tests; each test gets its own fresh seeded database
docs/           ER diagram, design notes, evidence outputs
```

## How I verified it works

* `pytest`: 56 tests, including boundary dates (day before / day of a raise) and the whole dataset's salary rules.
* The loader prints a CSV-vs-database row count table and 4 integrity checks on every run; a failed load rolls back completely.
* `python verify_ledgerforge.py checks` (from the course kit) on the official data: 5/5 pass.
* Our salary rules reproduce all 2,459 revisions of the dataset exactly.

## Rules I follow

Never commit `.env`. One branch per task (`lf-02-employee-model`). A test for every endpoint. Money is `Decimal`, never `float`.

## Limitations and next steps

No login yet (JWT and roles come in Task 13), so every endpoint is open and `date_of_birth` is simply never returned.
Attendance, leave and the payroll engine start in Phase 2.
