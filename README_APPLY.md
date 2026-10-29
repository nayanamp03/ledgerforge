# Tasks 7 and 8 for LedgerForge: how to add them to your project

This zip is an **overlay**: the files below go into your existing `ledgerforge` project folder (same paths).
It was built on top of the project you sent last (branch `task-6-attendance-leave`, merged to `main`), so Task 6 is untouched.
Tested: on a fresh copy of your project plus this overlay, `pytest` gives **173 passed**, and
`verify_ledgerforge.py payroll` gives **7340/7340 = 100.00%**.

## Apply it

1. In your project folder: `git status` must say "working tree clean". Switch to your Task 7 branch:
   `git checkout task-7-payroll-engine`
2. Unzip this file **into the project folder**, overwriting when asked (right click, Extract All, choose the `ledgerforge` folder).
   Seven existing files are replaced (marked CHANGED below). If you edited any of them after sending me your last zip, run
   `git diff` first and keep your own edits.
3. Install the two new libraries (PDF maker and PDF reader for tests): `python -m pip install -r requirements.txt`
4. Build the new tables and load the data:
   ```
   alembic upgrade head
   python -m scripts.seed
   ```
   The count table should end with `payroll_runs 18`, `payroll_items 7340`, `payroll_adjustments 7340`.
5. Run the engine for every month and compare with the official data:
   ```
   python -m scripts.run_payroll
   ```
   Expected: `Exact rows ... 7340/7340 = 100.00%`.
6. Run the course checker from your kit's `04_Validation_Vault` folder:
   `python verify_ledgerforge.py payroll "C:\Users\Nayana mp\ledgerforge\ledgerforge\docs\evidence\my_payroll.csv"`
   (use your own path). Expected: `Exact matches ... 7340/7340 = 100.00%`. **Take this screenshot yourself.**
7. `pytest` should end with `173 passed`.
8. Start the API (`uvicorn app.main:app --reload`) and open `/docs`. Payroll and payslip endpoints ask for headers:
   `X-Role: HR` (or `X-Role: EMPLOYEE` plus `X-Employee-Id: EMP-0002`). Try `GET /payslips/EMP-0002/PR-2025-04/pdf`.

## What is in it

**Task 7: payroll engine**
- NEW `app/services/payroll.py`: the pure engine `calculate_employee_month()`, one function per rule, rules written in the file header
- NEW `app/services/payroll_run.py`: gathers inputs from Tasks 5 and 6 and runs a month
- NEW `app/routers/payroll.py`: `GET /payroll/runs`, `/payroll/runs/{run_id}/summary`, `/payroll/{employee_id}/{run_id}` (HR only)
- NEW `alembic/versions/0004_task_7_payroll_tables.py`; NEW `scripts/run_payroll.py`
- NEW `data/`: statutory_rates, tax_slabs, tax_parameters, payroll_runs, payroll_items (CSV)
- NEW tests: `test_payroll_rules.py` (one test per rule, real rows), `test_payroll_engine.py` (all 7,340 rows, run totals, API)
- NEW docs: `docs/decimal_demo.md`, `docs/evidence/payroll_mismatch_log.md`, `my_payroll.csv`, `verify_payroll_output.txt`
- CHANGED `app/models.py`, `scripts/seed.py`, `tests/test_migrations.py`, `README.md` (new tables, loader entries, rules section)

**Task 8: payslip**
- NEW `app/services/payslip.py`: payslip data, Indian number format, one-page PDF (ReportLab)
- NEW `app/routers/payslips.py`: `GET /payslips/{employee_id}/{run_id}` and `.../pdf`
- NEW `app/security.py`: a header-based STAND-IN for login so "only the owner or HR" can be built and tested (real login is Task 13)
- NEW `tests/test_payslips.py`; NEW evidence: three sample PDFs and `task8_payslip_comparison.md`
- CHANGED `app/main.py` (registers the routers), `app/schemas.py` (payroll and payslip shapes), `requirements.txt` (reportlab, pypdf)

## Suggested commits (two tasks, two commits)

```
git add alembic data scripts app/services/payroll.py app/services/payroll_run.py app/routers/payroll.py app/models.py app/schemas.py ^
        tests/test_payroll_rules.py tests/test_payroll_engine.py tests/test_migrations.py docs/decimal_demo.md docs/evidence/payroll_mismatch_log.md ^
        docs/evidence/my_payroll.csv docs/evidence/verify_payroll_output.txt README.md
git commit -m "Task 7: payroll calculation engine (7340/7340 rows match)"
git add -A
git commit -m "Task 8: payslip data, PDF, Indian number format, ownership checks"
git push --set-upstream origin task-7-payroll-engine
```
(In PowerShell write each `git add` on one line, without the `^`.) Check `git status` shows no `.env` before `git add -A`.
Two commits on one branch is fine; you may also split Task 8 onto its own branch `task-8-payslip` if you prefer.

## Be ready to explain (the demo will ask)

- Why variable pay and other deductions are inputs, not calculated (no data says how they are decided).
- Why each salary component is rounded before adding (1 paisa differences).
- Why TDS is worked out on the full monthly fixed gross and then reduced for loss-of-pay days.
- Why the engine never reads `payroll_items` (it is the answer key), and how the test proves it.
- Why the header login is only a stand-in and what Task 13 changes.
