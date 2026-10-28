"""Helper for the Task 6 hand-count. It shows RAW rows from attendance.csv. It never adds anything up:
the counting is yours.

    python -m scripts.hand_count_helper find
    python -m scripts.hand_count_helper show EMP-0123 2025-09
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

DATA = Path(__file__).resolve().parents[1] / "data"
COLS = ["attendance_date", "weekday", "status", "leave_type_code", "check_in", "check_out",
        "hours_worked", "overtime_hours", "late_flag", "data_quality_flag"]


def load() -> pd.DataFrame:
    df = pd.read_csv(DATA / "attendance.csv", dtype=str, keep_default_na=False)
    df["month"] = df["attendance_date"].str[:7]
    return df


def find() -> None:
    df = load()
    ot = df["overtime_hours"].astype(float) > 0
    kinds = {
        "A) a month with a MISSING_CHECKOUT day": df["data_quality_flag"] == "MISSING_CHECKOUT",
        "B) a month with a half day or an absent (loss-of-pay) day": df["status"].isin(["HALF_DAY_UNPAID", "ABSENT_LOP"]),
        "C) a month with overtime AND a late day": ot & (df["late_flag"] == "Y"),
    }
    for label, mask in kinds.items():
        print(label)
        picks = df[mask].drop_duplicates(["employee_id", "month"]).iloc[[7, 31, 63]]
        for _, r in picks.iterrows():
            print(f"    {r['employee_id']}  {r['month']}")
    hol = pd.read_csv(DATA / "holidays.csv", dtype=str)
    print("\nTip: a month that also has a holiday makes a better test. Holidays:")
    print(hol[["holiday_date", "holiday_name"]].to_string(index=False))


def show(employee_id: str, month: str) -> None:
    df = load()
    rows = df[(df["employee_id"] == employee_id) & (df["month"] == month)]
    if rows.empty:
        sys.exit(f"No attendance rows for {employee_id} in {month}")
    print(rows[COLS].to_string(index=False))
    hol = pd.read_csv(DATA / "holidays.csv", dtype=str)
    inside = hol[hol["holiday_date"].str[:7] == month]
    print("\nHolidays in this month:", ", ".join(inside["holiday_date"] + " " + inside["holiday_name"]) or "none")
    print(f"Rows listed: {len(rows)}   (count the rest yourself)")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["find"]:
        find()
    elif args[:1] == ["show"] and len(args) == 3:
        show(args[1], args[2])
    else:
        sys.exit(__doc__)