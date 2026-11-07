# Aura Workforce · Python Track · LedgerForge · Phase 1 Report

**Name:** Nayana M P  **Track:** Python Developers (LedgerForge)  **Phase:** 1 (Tasks 1 to 5)
**GitHub repository:** https://github.com/<your-username>/ledgerforge  **Git tag:** `phase-1`

## 1. Tasks and evidence

| # | Task | Done | Evidence |
|---|---|---|---|
| 1 | Workspace and first API | yes | Screenshot of `/docs` and the `GET /departments` response (11 departments); repo link; tag `v0.0.1`; pytest output |
| 2 | Company model and migrations | yes | `alembic/versions/0001_*.py`, `0002_*.py`; `docs/er-diagram.png`; 3-line NULL explanation in `docs/design-notes.md` |
| 3 | One-command loader | yes | `docs/evidence/seed_run_1.txt` (count table, 745 employees) and `seed_run_2_same_counts.txt` (identical); `verify_ledgerforge.py checks` 5/5 |
| 4 | Employee and team APIs | yes | Screenshot of the endpoints in `/docs`; 25 employee and department tests pass |
| 5 | Salary structures and revisions | yes | Boundary-date test output; screenshot of `GET /employees/EMP-0002/salary/revisions` |

## 2. Proof it works

* `pytest`: **56 passed** (`docs/evidence/pytest_output.txt`).
* Loader: 11 departments, 58 roles, 745 employees, 1,606 assignments, 14 components, 2,459 revisions, 12,295 salary rows; running it twice gives the same counts.
* Official checks on the dataset: **5/5 PASS** (`docs/evidence/verify_ledgerforge_checks.txt`).
* Salary rules reproduce **all 2,459** dataset revisions exactly; no gaps or overlaps in any employee's pay periods.
* Boundary example: EMP-0002 pay on 2020-03-31 is 109,370.00 a month (revision SR-00002), on 2020-04-01 it is 112,979.00 (SR-00003).

## 3. What I learned (write 3 to 5 lines in your own words)

*(Your words here. Ideas: why migrations beat editing tables by hand; why a loader must be safe to run twice; why pay is never overwritten; why money is Decimal.)*

## 4. Problems I hit and how I solved them (write your own; these are real ones from this build)

* A manager can appear later in the employees file than the person who reports to them, so a plain insert breaks the self-referencing foreign key. Fix: insert everyone without a manager first, then fill the managers in.
* Rounding the salary components with half-up rounding gave 515 mismatches against the dataset; half-even rounding gave 0.
* `annual_gross = monthly x 12` is not always the recorded annual pay (rounding), so I removed that field and compare monthly gross instead.
* SQLite ignores foreign keys unless you switch them on for each connection, so I enabled them in `app/database.py`.

## 5. Plan for Phase 2

Attendance and leave service (Task 6), payroll calculation engine matching `payroll_items` (Task 7), payslip generator (Task 8), double-entry ledger core (Task 9).
