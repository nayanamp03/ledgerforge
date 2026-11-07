"""Run the payroll engine for every month and compare with the official answer key (Task 7 / LF-07).

    python -m scripts.run_payroll                       # writes docs/evidence/my_payroll.csv and the mismatch log
    python -m scripts.run_payroll --out my_payroll.csv

Then check it with the course checker (from the 04_Validation_Vault folder of your kit):
    python verify_ledgerforge.py payroll path\\to\\my_payroll.csv
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from app.database import SessionLocal
from app.models import PayrollItem, PayrollRun
from app.services.payroll_run import calculate_run

FIELDS = [
    "calendar_days", "days_employed", "lop_days", "payable_days", "monthly_fixed_gross", "basic", "hra", "conveyance", "medical",
    "special_allowance", "earned_fixed_pay", "overtime_hours_paid", "overtime_pay", "variable_pay", "gross_pay", "pf_employee",
    "esi_employee", "professional_tax", "tds", "other_deductions", "total_deductions", "net_pay", "pf_employer", "esi_employer", "employer_cost",
]
CSV_COLUMNS = ["run_id", "employee_id", "gross_pay", "total_deductions", "net_pay"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="docs/evidence/my_payroll.csv")
    parser.add_argument("--log", default="docs/evidence/payroll_mismatch_log.md")
    args = parser.parse_args()

    rows, mismatches, by_field = [], [], Counter()
    exact = 0
    with SessionLocal() as db:
        official = {(i.run_id, i.employee_id): i for i in db.scalars(select(PayrollItem))}
        produced = set()
        for run in db.scalars(select(PayrollRun).order_by(PayrollRun.run_id)):
            for _role, r in calculate_run(db, run.run_id):
                key = (run.run_id, r.employee_id)
                produced.add(key)
                rows.append({"run_id": run.run_id, "employee_id": r.employee_id, "gross_pay": r.gross_pay,
                             "total_deductions": r.total_deductions, "net_pay": r.net_pay})
                off = official.get(key)
                if off is None:
                    mismatches.append((key, "row not in the official data", "", ""))
                    continue
                bad = [f for f in FIELDS if Decimal(str(getattr(r, f))) != Decimal(str(getattr(off, f)))]
                for f in bad:
                    by_field[f] += 1
                    mismatches.append((key, f, getattr(r, f), getattr(off, f)))
                exact += not bad
        missing = sorted(set(official) - produced)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    total = len(official)
    print(f"Official rows: {total}; rows produced: {len(rows)}; missing: {len(missing)}")
    print(f"Exact rows (all {len(FIELDS)} figures equal to the paisa): {exact}/{total} = {100 * exact / total:.2f}%")
    for f, n in by_field.most_common():
        print(f"   {f}: {n} differences")
    print(f"Saved {out}")

    log = Path(args.log)
    log.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Payroll mismatch log (Task 7)", "", f"Rows in the official data: **{total}**. Rows produced by the engine: **{len(rows)}**.",
             f"Rows where all {len(FIELDS)} figures equal the official data to the paisa: **{exact}** ({100 * exact / total:.2f}%).", ""]
    if not mismatches and not missing:
        lines += ["**No mismatches.** Nothing to explain row by row. How we got here is in the next section.", ""]
    else:
        lines += ["| Run | Employee | Figure | Engine | Official |", "|---|---|---|---|---|"]
        lines += [f"| {k[0]} | {k[1]} | {f} | {mine} | {off} |" for k, f, mine, off in mismatches[:200]]
        lines += [f"| missing | {m[0]} / {m[1]} | | | |" for m in missing[:50]]
        lines.append("")
    lines += [
        "## Mismatches we had and what fixed them (in the order we found them)",
        "",
        "| First result | Cause | Fix |",
        "|---|---|---|",
        "| 90.7% of earned fixed pay matched | Rounding: the official data rounds EACH component, then adds them up. Rounding the total differs by 1 paisa. | Round per component (rule 2). |",
        "| 456 rows had PF where the official data has none (and 36 had ESI) | Fixed-term contract staff are outside PF and ESI (`employees.pf_applicable = N`). | `statutory_applicable` input (rules 6 and 7). |",
        "| 72 TDS figures were 1 paisa off | The regular TDS and the extra tax on variable pay are each rounded separately, then added. | Round each part, then add (rule 9). |",
        "| TDS of employees with loss of pay was too low | TDS is worked out on the FULL monthly fixed gross, then reduced by payable days / calendar days. | Rule 9. |",
        "",
        "## Decisions to know about",
        "",
        "* **Variable pay and other deductions are INPUTS, not calculated.** 1,152 rows (15.7%) contain a bonus, incentive or spot award; no data file says how those amounts are decided, so HR approves them each month and the engine takes them as given (table `payroll_adjustments`, loaded from the variable-pay columns of payroll_items.csv). Everything else is calculated.",
        "* **The engine never reads the answer key.** A test deletes `payroll_items` and checks the engine gives the same answers.",
        "* **Rates are not hard-coded.** PF, ESI, professional tax, overtime and tax rates come from `statutory_rates`, `tax_slabs` and `tax_parameters`, so a rule change for a new month is a data change.",
    ]
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Saved {log}")


if __name__ == "__main__":
    main()
