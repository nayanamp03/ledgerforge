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


## Task 6: attendance and leave

* **Counting rules** are in the README ("Attendance and leave rules"). A half day is 0.5 present and 0.5 loss of pay; work from home is present; paid leave is not loss of pay; absent and unpaid leave are loss of pay.
* **MISSING_CHECKOUT (198 rows):** the check-in proves the person came, so the day counts as present (or WFH). `hours_worked` is empty in the data, so overtime stays 0 and nothing is guessed. These days are reported as `missing_checkout_days` so HR can review them. Loss of pay is never charged because a machine missed a check-out.
* **Working days** are weekdays minus holidays, counted from a calendar. `working_days` (calendar) and `days_recorded` (rows that exist) are both returned: they differ for someone who joined or left mid-month, which Task 7 will need.
* **Leave day counting** reproduces the `days` column of all 3,441 requests in the data. Maternity leave is the exception: 26 weeks is exactly 130 weekdays and holidays are not given back.
* **Balances** are a snapshot of one financial year (FY2026-27): EMP-0004's SL used (6) equals their two approved SL requests this year, and an older April 2025 CL request is not in it. So a CL, SL or EL request must fall inside that year. ML and BL are checked against the quota in `leave_types`; LOP has no limit.
* **The balance is checked twice:** when applying and again when approving, because two requests can each fit the balance alone but not together (tested). A failed approval changes nothing.
* **State flow:** Pending becomes Approved or Rejected, and only Pending requests can change (409 otherwise). Nobody decides their own request. Overlapping Pending or Approved requests are refused (409); the data has none.
* **Services only flush; the router commits or rolls back**, as in Task 5, so a failed request leaves no half-saved change.
* **Half-day leave (sketch, not built):** add `day_part` (FULL, FIRST_HALF, SECOND_HALF) to `leave_requests`; a half-day request covers one date and counts 0.5; the balance falls by 0.5 (columns already hold one decimal); that day's summary is 0.5 present and 0.5 leave. The data has no half-day leave requests (every `days` value is whole), only HALF_DAY_UNPAID attendance rows.
* **Loader:** attendance (150,155 rows) loads in chunks of 2,000 inside the same single transaction; the whole loader takes about 11 seconds.

## Task 9: the double-entry ledger

* **The chart of accounts** (47 rows) loads as whole-number codes: the file stores parent codes as `1000.0`, which the loader turns into `1000`. Five roots (1000 Assets, 2000 Liabilities, 3000 Equity, 4000 Income, 5000 Expenses) hold the rest. Group accounts (`is_group = Y`) are headings: they add up their children and never take a posting.
* **Debit and credit in plain words:** a debit is where value arrives or a cost is taken; a credit is where it comes from or what is owed. Assets and expenses grow with debits; liabilities, equity and income grow with credits. Accumulated depreciation (1590) is an asset that grows on the credit side, because it reduces the asset it belongs to.
* **The rule that stops money disappearing:** total debits equal total credits in every entry. The entry is validated completely before anything is written, so a refused entry saves nothing (tested).
* **Think for yourself: what do we offer instead of editing a posted entry? A reversal.** A new entry is posted that swaps every debit and credit of the original (same accounts and cost centres), dated on or after the original, with a reason, linked through `reversal_of_source_id`. The original stays in the books, so history is complete and auditable. If the original was wrong, a new correct entry is posted after the reversal. A reversal cannot be reversed, and an entry cannot be reversed twice. The same idea answers the Task 10 question about a sent invoice that is later cancelled: post the mirror image of its invoice entry.
* **Read-only is enforced in the model**, so no endpoint or script can edit or delete a posted entry by accident. The database also refuses a line that is both a debit and a credit (check constraint). Limit: the loader clears tables with bulk deletes to reload test data, and anyone with raw database access could still change rows. A production system would also remove UPDATE and DELETE permission on `journal_entries` and `journal_lines`.
* **Financial year** follows April to March and is written like the data (`2025-26`); `posting_period` is the entry month (`2026-03`).
* **Balances and the trial balance:** `account_balance(account, date)` counts every entry dated on or before that day; a group account is the sum of the accounts under it. The trial balance lists each account's net balance and checks both that total debits equal total credits and that assets = liabilities + equity + (income - expenses).
* **Manual journals** get ids `MJ-0001`, `MJ-0002`, ...; a reversal gets `REV-<original entry id>`. System entries (payroll, invoices, payments) will be posted by their own services, not through the manual endpoint.
* **Posting a payroll run** (`services/payroll_posting.py`): the figures come from the payroll engine, never from the answer key (a test deletes the answer key and the entry is identical). One entry per run, dated the last day of the pay period. **Debits** are the employer's cost, charged to each employee's department as cost-centre lines: 5001 earned fixed pay, 5002 overtime, 5003 variable pay, 5004 employer PF, 5005 employer ESI. **Credits** are what the company now owes: 2100 net pay, 2110 PF (employee plus employer), 2120 ESI (employee plus employer), 2130 TDS, 2140 professional tax, and 1300 for loan recoveries taken from pay. It balances by arithmetic: gross + employer PF + employer ESI equals net + everything withheld + the employer's PF and ESI.
* **Department of each employee** is the one on their assignment on the LAST day they worked in the period (the period end, or their exit date if they left earlier). A person transferred mid-month, such as EMP-0194 (D03 to D02 on 4 February 2026), is charged to the new department for that whole month. I first tried the first day worked (2 of 7,340 official rows disagreed, both mid-month transfers), the period start (146 disagreed) and the period end (82 disagreed); the last day worked matches all 7,340. A test compares every row with the official `department_id`.
* **Posting twice is refused** (409). A posted run is corrected by a reversal, like any other entry. The run's `journal_entry_id` is set to the entry that exists.
* **Check 2, payroll equals ledger every month** (`reconcile_payroll`, `GET /payroll/ledger-reconciliation`, `scripts/post_payroll.py`): for each run, debits to 5001 to 5005 are compared with the run's employer cost and the credit to 2100 with its net pay. All 18 runs match with a largest difference of 0.00 (`docs/evidence/task9_payroll_reconciliation.txt`).
* **Verified against the official ledger** (`tests/test_official_books.py`): for all 18 runs the lines my code builds from the engine are the official entry line for line: same accounts, amounts, cost centres, order and wording (for example "Salaries & Wages - D01" and "Recovery of employee advances"). The official entry is "Payroll posting PR-2025-04", dated the last day of the period, created by the user who ran payroll.
* **Check results:** the kit's `verify_ledgerforge.py checks` passes 5 of 5 on the official data as loaded into the database, and also 5 of 5 on a ledger where the 18 official payroll entries were deleted and re-posted by my code (`docs/evidence/verify_checks_my_payroll_postings.txt`).
* **Loading the official ledger:** `journal_entries` (2,524) and `journal_lines` (6,784) load as they are. The financial year in these two tables is written `2025-26` (no `FY`), unlike the tax and leave tables, and the code follows that.

## Task 10: clients, invoices and payments

* **Status flow** (`services/invoices.py`): `DRAFT` -> `SENT` -> `PARTIALLY_PAID` -> `PAID`; an open invoice past its due date becomes `OVERDUE` and still collects payments until it is `PAID`; a `DRAFT` or an open invoice with no money received can be `CANCELLED`. Only a DRAFT can be sent, and a PAID or CANCELLED invoice takes no more money. The status words are those of the official data: DRAFT, SENT, PARTIALLY_PAID, PAID, OVERDUE, CANCELLED.
* **Posting rules.** Sending debits 1100 Accounts Receivable for the total and credits each income account for its lines plus 2200 GST Output Payable for the GST. A payment debits 1001 Bank and credits 1100 Accounts Receivable. **A DRAFT or CANCELLED invoice never posts** (tested), so nothing is owed until an invoice is sent.
* **GST:** 18% for domestic clients, 0% for export clients (no GST line is posted for an export invoice). **Invoice amounts are whole rupees**: every one of the 1,542 official lines and all 743 subtotals, GST amounts and totals has no paise. A line is quantity x unit price rounded half up to the rupee, and GST is subtotal x rate rounded the same way. The official unit price is `round(amount / quantity, 2)` on every line, so the amount is the real figure and 9% of lines differ from my rounding by one rupee (checked: never more).
* **Payments** cannot exceed the balance due, cannot be dated before the invoice, need a bank reference and one of the four payment modes, and change nothing when refused.
* **Think for yourself: what happens to the ledger if a sent invoice is later cancelled?** It is never edited or deleted. Its entry is reversed (every debit and credit swapped), so receivable and income both fall back by the same amounts and the history shows the invoice and the cancellation. An invoice that already has receipts cannot be cancelled: it needs a credit note, which is outside this task.
* **Receivables list** (`GET /receivables`, `GET /receivables/{client_id}`): open invoices (SENT, PARTIALLY_PAID, OVERDUE) added up per client, biggest debt first, with the overdue part and the oldest due date.
* **Check 3, receivables equal open invoices** (`GET /receivables/reconciliation`): the ledger balance of 1100 must equal the sum of `balance_due` of the open invoices. On the official books it gives 139,394,278.00 on both sides, the figure the kit's checker prints (`tests/test_official_books.py`). Further tests show it passes after a full life cycle and that it notices when the books and the invoices disagree.
* **Verified against the official data:** my posting rules give the official entry for all 687 posted invoices (receivable, revenue and GST lines, wording, date and creator) and for all 709 receipts (bank and receivable lines). The 51 invoices carried in from the previous year have no invoice entry because the opening balances hold them; the 4 cancelled invoices and the 1 draft were never posted, and a cancelled invoice owes nothing (`balance_due` 0). Invoice numbers count 1..n in each financial year, like `INV/2025-26/0001`. All 743 official invoices were replayed through `create_invoice`: GST rate, due date and GST agree on every one.
* **Loader:** the invoice and journal tables are optional in the loader. A missing CSV is skipped and printed as skipped; a child table (invoice items, payments, journal lines) is skipped when its parent file is missing. Missing required files are still an error.
