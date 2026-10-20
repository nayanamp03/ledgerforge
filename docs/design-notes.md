# Design notes (Phase 1)

> These are starting notes. Read each one, check it against the code, and rewrite anything in your own words before you submit.

## Task 2: the data model

**Which columns can be empty, and why (3 lines)**
1. `employees.exit_date`, `exit_type`, `exit_reason` (and `resignation_date`) are empty while a person still works here, and `resignation_date` stays empty for people who were let go. `exit_date IS NULL` means "still employed".
2. `employees.manager_id` is empty only for the top person (the CEO). For every period table, `effective_to` empty means "this is the current period".
3. `salary_revisions.previous_annual_fixed`, `pct_change` and `approved_by` are empty on the `Joining` record because there is no earlier pay to compare with.

**Why `manager_id` points to `employees`:** a manager is also an employee. One table with a self-reference gives any depth of reporting levels without a separate managers table.

**Who was in department D05 on 30 June 2025?** `employees` only knows today, so we use the history table: `employee_assignments` rows where `effective_from <= date` and (`effective_to` is empty or `effective_to >= date`), for that department. Built as `GET /departments/D05/members?on=2025-06-30`; the answer is 10 people (hand-checked against the CSV).

**Decision, history periods:** `effective_to` is inclusive and equals the next period's `effective_from` minus one day. That way a date falls in exactly one period.

## Task 3: the loader

* Order: departments, roles, employees, assignments, salary components, salary revisions, salary structures (parents before children). Clearing runs in the reverse order.
* One transaction for the whole load. Any error, including a count mismatch, rolls everything back.
* Employees are inserted without managers first, then managers are filled in, because a manager can appear later in the file than the person who reports to them.
* Dates become `date`, money becomes `Decimal` straight from text (never through float), empty text becomes NULL.

**What the five official checks protect** (`verify_ledgerforge.py checks`)
1. *Every journal entry balances:* double-entry bookkeeping. If debits and credits differ, the books are wrong.
2. *Payroll equals ledger, every month:* what payroll says the company paid is exactly what accounting recorded.
3. *Receivables equal open invoices:* the money the books say clients owe equals the unpaid invoices.
4. *Payroll employees exist:* nobody is paid who is not in the employee table (no ghost payslips).
5. *Nobody is paid after leaving:* no salary leaks out after an exit date.

## Task 4: employee API

* **Soft delete.** `DELETE` sets `exit_date`; the row stays. Payroll, tax and the ledger must be able to recreate any past month, and that needs the person's record forever. Leaving also closes the person's open assignment and open pay rows on the exit date, as the dataset does.
* **Does a manager's team include people who left? Decision: not by default**, because nobody manages them any more and a manager looking at "my team" expects current people. `include_exited=true` shows everyone, for HR and audits.
* Lists show only what is needed to find a person. `date_of_birth` is never returned (it returns only after login and roles exist, Task 13).
* A change of department, role or manager through `PATCH` also writes a new assignment period, so the history stays true.
* Bad references (unknown department, role from a different department, manager who left, reporting loop) are rejected with 422.

## Task 5: salary history

* A pay record is valid on day D when `effective_from <= D` and (`effective_to` is empty or `D <= effective_to`).
* **A raise effective 1 January:** pay on 31 December is the old pay, pay on 1 January is the new pay. Tests cover this for three employees from the dataset and for a raise created through the API.
* `revise_salary()` never edits old pay. It closes the open rows the day before, opens new rows on the effective date, and refuses backdated raises, raises after an exit, and pay changes that do nothing.
* Components follow `salary_components.calculation_rule`: basic 40% of monthly gross, HRA 50% of basic, conveyance and medical fixed (reduced below 20,000), special allowance as the balancing figure. **Rounding finding:** rounding to whole rupees with *half-even* ("banker's") rounding reproduces all 2,459 dataset revisions; half-up does not (515 mismatches). Check test `test_split_monthly_reproduces_every_revision_in_the_dataset`.
* Level-up included: each revision shows `pct_change`, and raises above 20% are flagged `large_raise`.
* The money fields in JSON come out as strings (for example `"109370.00"`): that keeps them exact. Do not turn them into floats.
