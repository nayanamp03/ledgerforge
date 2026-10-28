# LedgerForge

The payroll, accounting, and employee data engine behind **Aura Workforce** (Growmar, Python track).

It serves one fictional client, **Zenith Nova Technologies**, with 745 people on record. All names and data are fictional and for training only.

**Phase 1 status (Tasks 1 to 5):** Project setup, company data model with migrations, one-command data loader, employee and team API, and effective-dated salary history. Includes 56 automated tests.

**Phase 2 status:** Task 6 (attendance and leave) is done: working-day rules, monthly attendance summary, leave apply/approve/reject with balances, and 119 automated tests in total. Tasks 7 to 10 (payroll engine, payslips, ledger, invoices) are next.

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
| Attendance | `GET /employees/{id}/attendance?month=2026-03` (day by day), `GET /employees/{id}/attendance/summary?month=2026-03` (monthly numbers) |
| Leave | `POST /leave-requests`, `GET /leave-requests` (filters `employee_id`, `status`), `GET /leave-requests/{id}`, `POST /leave-requests/{id}/approve`, `POST /leave-requests/{id}/reject`, `GET /employees/{id}/leave-balance` |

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

- `pytest`: 119 tests pass: 56 from Phase 1 (boundary-date and salary rules) plus attendance, working-day and leave tests (`docs/evidence/pytest_task6_final.txt`).
- Task 6: the monthly summary equals a hand count for 3 employee-months (24 comparisons, `docs/evidence/hand_count_table.md`); day counting reproduces the `days` column of all 3,441 leave requests in the data.
- The full loader (12 tables, 150,155 attendance rows) runs in about 11 seconds (`docs/evidence/seed_task6_final.txt`).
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

Attendance and leave are done (Task 6). The payroll engine, payslips, ledger and invoices are the rest of Phase 2. Approving leave changes only the used and balance columns of `leave_balances`; the `pending_days` column is left as loaded, and approval is open to any other employee until roles exist (Task 13). The loader reloads every table, so leave approved through the API is reset by the next seed run.


## Attendance and leave rules (Task 6)

### How each attendance status is counted in the monthly summary
| Status in the data | Counted as |
|---|---|
| PRESENT | 1 day present (in office) |
| WFH | 1 day present (work from home), also shown separately as wfh_days |
| PAID_LEAVE | 1 day paid leave (not loss of pay) |
| ABSENT_LOP | 1 day loss of pay |
| UNPAID_LEAVE | 1 day loss of pay |
| HALF_DAY_UNPAID | 0.5 day present and 0.5 day loss of pay |

- Weekends and company holidays are not working days, so they are never counted.
- Late days = rows with late_flag = 'Y'.
- Overtime hours = the sum of overtime_hours as stored.

### MISSING_CHECKOUT rows (198 rows)
These rows have a check-in but no check-out, and hours_worked is empty (NULL).
- **Rule:** the day counts as present (or WFH), because the check-in proves the person came to work.
- **Overtime:** 0, because the hours are unknown and we do not guess.
- **Not counted as loss of pay**, because penalising pay on incomplete data would be unfair.
- The summary also returns missing_checkout_days, so HR can review these rows.
- Why: the rule is written down so any two payroll clerks get the same answer.

### Leave rules
- A request starts as Pending, then becomes Approved or Rejected. Only Pending requests can change.
- Days are counted as working days: weekdays minus holidays.
  (The official data follows this on every non-maternity request.)
- Approving reduces the balance. A request is rejected if the balance is too low.
- LOP leave is unpaid and has no balance, so it is never rejected for balance.
- Maternity leave (ML) counts every weekday, holidays included (26 weeks = 130 weekdays).
- CL, SL and EL balances are a snapshot of one financial year (FY2026-27); a request must fall inside it.
- ML and BL are checked against the quota in leave_types; LOP has no limit.
- Overlapping Pending/Approved requests are refused (409); nobody can decide their own request.
- The pending_days column is left as loaded; approval changes only the used and balance columns.

### Half-day leave (design sketch, not built)
- Add a day_part column to leave_requests: FULL, FIRST_HALF or SECOND_HALF.
- A half-day request can only cover one date, and counts as 0.5 day.
- The balance is reduced by 0.5 (balances and days already use one decimal place).
- In the attendance summary that day counts as 0.5 present and 0.5 leave.