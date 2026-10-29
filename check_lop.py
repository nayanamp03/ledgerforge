from decimal import Decimal as D, ROUND_HALF_UP
import pandas as pd

payroll = pd.read_csv("data/payroll_items.csv", dtype=str).fillna("")
salary = pd.read_csv("data/salary_structures.csv", dtype=str).fillna("")

q = D("0.01")
cols = {
    "BASIC": "basic",
    "HRA": "hra",
    "CONV": "conveyance",
    "MED": "medical",
    "SPECIAL": "special_allowance",
}

salary["monthly_amount"] = salary["monthly_amount"].map(D)
mismatches = []

for _, row in payroll.iterrows():
    days = D(row["calendar_days"])
    if days <= 0:
        continue

    factor = (days - D(row["lop_days"])) / days

    active = salary[
        (salary["employee_id"] == row["employee_id"])
        & (salary["effective_from"] <= row["period_start"])
        & (
            (salary["effective_to"] == "")
            | (salary["effective_to"] >= row["period_end"])
        )
    ]

    monthly = dict(zip(active["component_id"], active["monthly_amount"]))
    expected = {
        col: (monthly[component] * factor).quantize(q, rounding=ROUND_HALF_UP)
        for component, col in cols.items()
        if component in monthly
    }

    actual = {col: D(row[col]) for col in cols.values()}
    expected_total = sum(expected.values(), D("0.00"))
    official_total = D(row["earned_fixed_pay"])

    if expected != actual or expected_total != official_total:
        mismatches.append(
            (row["payroll_item_id"], row["employee_id"], expected, actual,
             str(expected_total), str(official_total))
        )

print("Rows checked:", len(payroll))
print("Rows with mismatches:", len(mismatches))
print("Examples:", mismatches[:5])