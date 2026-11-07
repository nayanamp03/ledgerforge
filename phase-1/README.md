# LedgerForge

The payroll, accounting, and employee data engine behind **Aura Workforce** (Growmar, Python track).

It serves one fictional client, **Zenith Nova Technologies**, with 745 people on record. All names and data are fictional and for training only.

**Phase 1 status (Tasks 1 to 5):** Project setup, company data model with migrations, one-command data loader, employee and team API, and effective-dated salary history. Includes 56 automated tests.

## Run this project in 10 steps

### 1. Install prerequisites

Install Python 3.11 or newer and Git.

### 2. Get the code

```bash
git clone https://github.com/nayanamp03/ledgerforge.git
cd ledgerforge
```

### 3. Create a virtual environment

```bash
python -m venv .venv
```

### 4. Activate the virtual environment

**Windows PowerShell:**

```powershell
.venv\Scripts\Activate.ps1
```

**Linux/macOS:**

```bash
source .venv/bin/activate
```

### 5. Install the libraries

```bash
python -m pip install -r requirements.txt
```

### 6. Create your settings file

**Windows PowerShell:**

```powershell
Copy-Item .env.example .env
```

**Linux/macOS:**

```bash
cp .env.example .env
```

### 7. Build the database tables

```bash
alembic upgrade head
```

### 8. Load the example company data

```bash
python -m scripts.seed_example
```

### 9. Start the API

```bash
uvicorn app.main:app --reload
```

Open the interactive API documentation at http://127.0.0.1:8000/docs.

### 10. Run the tests

Open a second terminal in the project directory, activate the virtual environment, and run:

```bash
pytest
```

The data files for Phase 1 are already in `data/`. SQLite is used by default, so no separate database server is required. PostgreSQL configuration is available through `DATABASE_URL` in `.env` and `docker-compose.dev.yml`.

## What you can do

Open `/docs` to explore the interactive API.

| Area | Endpoints |
|---|---|
| System | `GET /health` |
| Departments | `GET /departments`, `GET /departments/{id}`, `GET /departments/{id}/members?on=2025-06-30` |
| Employees | `GET /employees` with search and filters; `GET/PATCH/DELETE /employees/{id}`; `POST /employees` |
| Teams | `GET /employees/{id}/team` for direct reports |
| Salary | `GET /employees/{id}/salary?on=2025-12-31`, `GET /employees/{id}/salary/revisions`, `POST /employees/{id}/salary/revisions` |

Supported employee filters include `q`, `department_id`, `employment_status`, `include_exited`, `page`, and `page_size`.

Errors: unknown IDs return **404**, invalid input returns **422**, and conflicts such as duplicate email addresses, backdated raises, or already-exited employees return **409**.

## Project layout

```text
app/            Application models, schemas, routers, and services
alembic/        Database migration scripts
scripts/        Data-loading scripts
data/           CSV files used by the loader
tests/          Automated tests using fresh seeded databases
docs/           ER diagram, design notes, and evidence outputs
```

## How I verified it works

- `pytest`: 56 tests passed, including boundary-date checks and salary rules.
- The data loader reports CSV-versus-database row counts and integrity checks.
- The project evidence folder contains test output and seed-run records.
- Salary history validation covers 2,459 salary revisions.

## Rules I follow

- Never commit `.env`.
- Use separate branches for individual tasks when required.
- Write tests for API endpoints.
- Represent money with `Decimal`, never `float`.

## Limitations and next steps

Authentication is not implemented yet; JWT and roles are planned for Task 13. API endpoints are currently open, and `date_of_birth` is not returned.

Attendance, leave, and the payroll engine are planned for Phase 2.
