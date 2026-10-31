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
| Payroll (HR only) | `GET /payroll/runs`, `GET /payroll/runs/{run_id}/summary` (engine totals vs official totals), `GET /payroll/{employee_id}/{run_id}` (every figure plus a step-by-step explanation) |
| Payslips | `GET /payslips/{employee_id}/{run_id}` (data), `GET /payslips/{employee_id}/{run_id}/pdf` (PDF). Only the owner or HR |
| Leave | `POST /leave-requests`, `GET /leave-requests` (filters `employee_id`, `status`), `GET /leave-requests/{id}`, `POST /leave-requests/{id}/approve`, `POST /leave-requests/{id}/reject`, `GET /employees/{id}/leave-balance` |

**Who is calling (temporary):** payroll and payslip endpoints read two headers, `X-Role` (EMPLOYEE, HR or ADMIN) and `X-Employee-Id` (needed for EMPLOYEE). This is a stand-in for login so the ownership rule can be tested; it is NOT secure, and Task 13 replaces it with a signed token.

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

## Payroll engine rules (Task 7)

`calculate_employee_month()` in `app/services/payroll.py` is a pure function: same input, same output, no database, no clock.
`app/services/payroll_run.py` gathers its inputs (Task 5 salary structures, Task 6 attendance summary, approved adjustments).
Rates are read from `statutory_rates`, `tax_slabs` and `tax_parameters`, never typed into the code. Money is `Decimal`, rounded half-up to 2 places.

1. **Payable days** = days employed in the month minus loss-of-pay (LOP) days. LOP is charged per **calendar** day; a half-day unpaid is 0.5.
2. **Earned pay**: each fixed component (basic, HRA, conveyance, medical, special) x payable days / calendar days, **each rounded on its own, then added up**.
3. **Overtime**: only for overtime-eligible roles. Hours (maximum 50) x (monthly fixed gross / 208) x 2.
4. **Variable pay** (bonus, incentive, spot award) and **other deductions** (loans, advances) are **inputs, not calculated**. No data file says how those amounts are decided, so HR approves them each month (table `payroll_adjustments`).
5. **Gross pay** = earned pay + overtime + variable pay.
6. **PF** = 12% of earned basic, basic capped at 15,000; the employer pays the same. Fixed-term contract staff (`pf_applicable = N`) pay no PF and no ESI.
7. **ESI** = only when the monthly fixed gross is 21,000 or less: employee 0.75%, employer 3.25% of gross pay.
8. **Professional tax** = 200 a month when gross pay is 25,000 or more.
9. **TDS (income tax)**: tax on the year's fixed pay (12 x monthly fixed gross minus the 75,000 standard deduction) through the slabs, plus 4% cess; nothing up to the rebate limit, with marginal relief just above it. Divide by 12, reduce for LOP days, then add the extra tax caused by variable pay (taxed at the top slab it reaches). The two parts are rounded separately.
10. **Total deductions** = PF + ESI + professional tax + TDS + other deductions. **Net pay** = gross - total deductions. **Employer cost** = gross + employer PF + employer ESI.

Run it for every month and compare with the official answer key:

```bash
python -m scripts.run_payroll        # writes docs/evidence/my_payroll.csv and docs/evidence/payroll_mismatch_log.md
python verify_ledgerforge.py payroll docs\evidence\my_payroll.csv      # from the kit's 04_Validation_Vault folder
```

Result: **7,340 of 7,340 rows match to the paisa on all 25 figures.** The engine never reads the answer key (`payroll_items`);
a test deletes it and checks the engine still gives the same answers. See `docs/evidence/payroll_mismatch_log.md`.

## Payslip (Task 8)

* `GET /payslips/{employee_id}/{run_id}` returns the payslip as data; `.../pdf` returns a one-page A4 PDF built with ReportLab.
* The figures come from the payroll engine when the payslip is requested, never from copied data, so the PDF and the engine cannot disagree.
* Money is shown the Indian way: `1,23,456.00`. Net pay is the biggest number on the page.
* Only the owner or HR may fetch a payslip (a stranger gets 403; no figures are leaked in the refusal; nobody identified gets 401).
* Tests compare three payslips (data and PDF text) with the official payroll items.

## Limitations and next steps

Real authentication is not implemented yet (JWT and roles are planned for Task 13); a header-based stand-in protects payroll and payslips for now. API endpoints are currently open, and `date_of_birth` is not returned.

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
## Ledger, payroll posting and invoices (Tasks 9 and 10)

**Phase 2 status:** Tasks 6 to 10 are done. The kit's checker passes 5 of 5 on the official ledger loaded into the database, and 5 of 5 again when the 18 payroll entries are posted by my code.

| Area | Endpoints |
|---|---|
| Ledger | `GET /accounts`, `GET /accounts/{code}/balance?on=2026-03-31`, `GET /ledger/trial-balance`, `POST /journal-entries`, `GET /journal-entries` and `/{id}`, `POST /journal-entries/{id}/reverse`. There is no edit and no delete. |
| Payroll to ledger (HR only) | `POST /payroll/runs/{run_id}/post`, `GET /payroll/ledger-reconciliation` |
| Invoices | `POST /invoices` (draft), `GET /invoices`, `GET /invoices/{id}`, `POST /invoices/{id}/send`, `POST /invoices/{id}/payments`, `POST /invoices/{id}/cancel`, `POST /invoices/mark-overdue` |
| Receivables | `GET /receivables`, `GET /receivables/{client_id}`, `GET /receivables/reconciliation` |

### Ledger rules (Task 9)

- Every entry has two or more lines; each line is a debit **or** a credit; total debits must equal total credits, or the entry is refused with the amounts and the difference.
- Amounts are `Decimal` with at most 2 decimals; nothing is rounded silently. Entries post only to active, non-heading accounts.
- A posted entry is never edited or deleted (the model refuses it, and the API has no edit or delete). To correct a mistake, **post a reversal**: a new entry with every debit and credit swapped, linked to the original. An entry can be reversed once, and a reversal cannot be reversed.
- Balance of an account on a date = all entries dated on or before it, on the side where the account normally grows (accumulated depreciation grows on the credit side).
- **Payroll posting:** `post_payroll_run` calculates a run with the payroll engine and posts one entry: employer cost debited to 5001 to 5005 by department, and 2100, 2110, 2120, 2130, 2140 and 1300 credited. A run cannot be posted twice.

### Invoice rules (Task 10)

- Status flow: DRAFT, SENT, PARTIALLY_PAID, PAID, OVERDUE, CANCELLED. A DRAFT or CANCELLED invoice never posts to the ledger.
- Sending debits Accounts Receivable (1100) and credits income and GST Output (2200); a payment debits Bank (1001) and credits Accounts Receivable. GST is 18% for domestic clients and 0% for export clients. Invoice amounts are whole rupees, as in all 743 official invoices.
- A sent invoice is cancelled by reversing its ledger entry. An invoice with receipts cannot be cancelled.

### Checks and evidence

```bash
python -m scripts.post_payroll --all              # posts the 18 runs from the engine and prints payroll against the ledger (check 2)
python -m scripts.show_entry JE-000001            # prints one journal entry as a table
python -m scripts.export_tables --out your_export # exports the tables for the kit's checker
python verify_ledgerforge.py checks --data your_export/   # from the kit's 04_Validation_Vault folder
```

- All 18 payroll runs post from the engine, equal the official entries line for line, and agree with payroll to 0.00 (`docs/evidence/task9_payroll_reconciliation.txt`).
- The kit's checker: 5 of 5 on the loaded official data and on a ledger with my payroll postings (`docs/evidence/verify_checks_*.txt`).
- A sample payroll journal entry printed as a table: `docs/evidence/task9_sample_payroll_entry.txt`.
- Check 3 on the official books: ledger 1100 = open invoices = 139,394,278.00.
