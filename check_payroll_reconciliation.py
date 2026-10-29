from decimal import Decimal
import pandas as pd
from app.database import SessionLocal
from app.services.payroll import calculate_employee_month_from_db

df = pd.read_csv("data/payroll_items.csv")
db = SessionLocal()

fields = [
    "earned_fixed_pay",
    "overtime_pay",
    "gross_pay",
    "pf_employee",
    "esi_employee",
    "professional_tax",
    "total_deductions",
    "net_pay",
]

matches = {field: 0 for field in fields}
errors = []

try:
    for _, row in df.iterrows():
        try:
            result = calculate_employee_month_from_db(
                db,
                str(row["employee_id"]),
                str(row["period_start"])[:7],
                variable_pay=Decimal(str(row["variable_pay"])),
                other_deductions=Decimal(str(row["other_deductions"])),
                tds=Decimal(str(row["tds"])),
            )

            for field in fields:
                expected = Decimal(str(row[field])).quantize(
                    Decimal("0.01")
                )
                actual = Decimal(str(result.get(field, 0))).quantize(
                    Decimal("0.01")
                )

                if expected == actual:
                    matches[field] += 1
                else:
                    errors.append(
                        (
                            row["payroll_item_id"],
                            field,
                            str(expected),
                            str(actual),
                        )
                    )

        except Exception as exc:
            errors.append(
                (
                    row["payroll_item_id"],
                    "ERROR",
                    type(exc).__name__,
                    str(exc),
                )
            )
finally:
    db.close()

print(f"Total reference records: {len(df)}")
print("\nField reconciliation:")
for field in fields:
    print(
        f"{field}: {matches[field]}/{len(df)} "
        f"({matches[field] / len(df) * 100:.2f}%)"
    )

print(f"\nTotal mismatches/errors: {len(errors)}")
print("\nFirst 25 mismatches:")
for error in errors[:25]:
    print(error)