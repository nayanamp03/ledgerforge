# Payroll mismatch log (Task 7)

Rows in the official data: **7340**. Rows produced by the engine: **7340**.
Rows where all 25 figures equal the official data to the paisa: **7340** (100.00%).

**No mismatches.** Nothing to explain row by row. How we got here is in the next section.

## Mismatches we had and what fixed them (in the order we found them)

| First result | Cause | Fix |
|---|---|---|
| 90.7% of earned fixed pay matched | Rounding: the official data rounds EACH component, then adds them up. Rounding the total differs by 1 paisa. | Round per component (rule 2). |
| 456 rows had PF where the official data has none (and 36 had ESI) | Fixed-term contract staff are outside PF and ESI (`employees.pf_applicable = N`). | `statutory_applicable` input (rules 6 and 7). |
| 72 TDS figures were 1 paisa off | The regular TDS and the extra tax on variable pay are each rounded separately, then added. | Round each part, then add (rule 9). |
| TDS of employees with loss of pay was too low | TDS is worked out on the FULL monthly fixed gross, then reduced by payable days / calendar days. | Rule 9. |

## Decisions to know about

* **Variable pay and other deductions are INPUTS, not calculated.** 1,152 rows (15.7%) contain a bonus, incentive or spot award; no data file says how those amounts are decided, so HR approves them each month and the engine takes them as given (table `payroll_adjustments`, loaded from the variable-pay columns of payroll_items.csv). Everything else is calculated.
* **The engine never reads the answer key.** A test deletes `payroll_items` and checks the engine gives the same answers.
* **Rates are not hard-coded.** PF, ESI, professional tax, overtime and tax rates come from `statutory_rates`, `tax_slabs` and `tax_parameters`, so a rule change for a new month is a data change.
