# Tasks 14 and 15: notes for your report

## Task 14: where the tax number comes from (step 1 of the task)

| What the Task 7 engine used | Where it lived | Where it lives now |
|---|---|---|
| PF 12%, ceiling 15,000, ESI 0.75% / 3.25%, limit 21,000, PT 200 / 25,000, overtime 2x / 50 h / 208 h | `statutory_rates` table, **plus** default numbers copied into the `Rates` class | `statutory_rates` only. `Rates` has no defaults, so `Rates()` fails |
| Standard deduction 75,000, rebate limit 12,00,000, cess 4% | `tax_parameters` table, **plus** defaults in the `TaxRules` class | `tax_parameters` only (now dated). `TaxRules` has no defaults |
| Slabs | `tax_slabs`, picked by financial year only (the `effective_from` column was ignored) | `tax_slabs`, picked by the **date** of the payroll run |
| "12%" written inside the payslip text | Hard-coded string | Built from the rate that was used |
| The 12 in "12 x monthly pay" and "/ 12" | Literal | `MONTHS_PER_YEAR`: a fact of the calendar, not a tax rule |

## How a rule change stays safe
* Slabs and tax parameters are **dated**. The engine uses the version with the latest `effective_from` on or before the end of the payroll month.
* `PUT /tax/slabs/{id}` and `PUT /tax/parameters/{name}` are **ADMIN only** (HR, ACCOUNTANT, EMPLOYEE get 403, no login gets 401).
* A change creates a **new version** from `effective_from`. The old rows stay. If a version already starts on that exact day, it is corrected in place and the audit trail keeps the old value.
* A date on or before the last non-draft payroll period is refused (409), so closed months cannot change.
* Slab sets are validated: start at 0, no gaps or overlaps, rates 0 to 100, only the last slab open-ended.
* Every change is written to `tax_rule_audit` (who, when, old, new, reason). `GET /tax/audit`, ADMIN only.
* The PF, ESI and TDS reports read the **stored** payroll (`payroll_items`), so they cannot change when a rule changes.

## Annual tax in steps (`GET /tax/breakdown`)
yearly fixed pay - standard deduction = taxable income, then slab tax, then rebate (or marginal relief just above the limit), then cess, then annual tax, then / 12.
Example, EMP-0002 in FY2026-27 (monthly fixed pay 1,59,050): taxable 18,33,600, slab tax 1,66,720, cess 6,668.80, annual 1,73,388.80, monthly 14,449.07.

## Think for yourself: old and new tax regime together. Questions I would ask first
1. Does each employee **choose** a regime? Who records the choice, when (start of year only, or can it change?), and who may change it?
2. Is the choice stored **per employee per financial year** with a date? Today `load_rules` always uses `regime = "NEW"`.
3. The old regime depends on **declarations**: HRA exemption (rent paid, city), 80C, 80D, home-loan interest, LTA. Where are they stored, who proves them, and what do we assume until proof arrives?
4. Standard deduction, rebate limit and cess differ by regime. Do `tax_parameters` need a `regime` column? (Yes: the primary key would become parameter + regime + date.)
5. Should payroll compute both and show the employee the cheaper one, or only the chosen one?
6. What happens when someone switches regime **mid-year**? Tax already deducted has to be re-spread over the remaining months.
7. Which regime is the default for people who never choose?
8. Our TDS is a flat projection (12 x this month's fixed pay). Real payroll recomputes each month: tax for the full year minus tax already deducted, divided by the months left. Do we move to that?
9. The payslip, Form 16 and the TDS report must show the regime. Which columns change?
10. Tests: every rule needs one test per regime, and a test that switching regime changes only that employee.

## Task 15: how the reports avoid double counting
* Only **posting (leaf) accounts** hold numbers. The group accounts (1000, 2000, 3000, 4000, 5000) are added up once, in code, from their children. `lines_on_group_accounts` in the trial balance proves no journal line points at a group.
* Trial balance lists posting accounts only.
* Balance sheet: assets and expenses use debit - credit; liabilities, equity and income use credit - debit. Accumulated depreciation (1590) is a credit inside the assets, so it reduces them.
* **Current profit.** The books carry profit of FY2025-26 that was never closed into Retained Earnings. The balance sheet therefore shows two lines: *profit of earlier years (not closed)* and *profit of the current financial year*. Assets = Liabilities + Equity accounts + both profit lines, to the paisa, on every date tested.

## Think for yourself: one department's profit, without code
Revenue is booked to **service lines** (4001 to 4004), not to departments, but payroll cost lines carry a `cost_center_department_id`. Without code I would: (1) list that department's salary, overtime, bonus and employer PF/ESI from the cost-centre lines; (2) add its expense bills if they carry a cost centre; (3) work out its revenue share, e.g. by project hours or by the invoices its people delivered. **What is missing:** a link from invoices to departments, shared costs (rent, cloud, insurance) with an allocation rule (headcount? area?), and whether support departments (HR, Finance) are charged out to the ones that earn revenue. Without those, a department shows only a cost, not a profit.

## What the evidence shows
* `docs/evidence/task15_summary_vs_mine.txt`: on a **freshly seeded official database**, revenue 1,260,930,052.00, expenses 1,036,246,464.42 and profit 224,683,587.58 equal the official `verify_ledgerforge.py summary` to the paisa, and `trial-balance` reports **0 mismatches** over 40 accounts.
* Your **live** `ledgerforge.db` is 20,000.00 higher in revenue than the official data (accounts 1001, 1100, 2200 and 4001 differ). That is the invoice and payment activity of your Task 10 demo, not a report error. For the official comparison always use a freshly seeded database.
* `docs/evidence/task14_task15_full_test_suite.txt`: the whole suite, **333 passed**, run on the official data (the 03_Data CSV files).
