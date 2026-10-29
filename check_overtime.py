from app.database import SessionLocal
from app.services.payroll import calculate_employee_month_from_db

db = SessionLocal()

try:
    for employee_id, month in [
        ("EMP-0307", "2025-11"),
        ("EMP-0535", "2026-07"),
    ]:
        result = calculate_employee_month_from_db(
            db, employee_id, month
        )
        print(
            employee_id,
            month,
            "overtime =", result["overtime_pay"],
            "fixed pay =", result["earned_fixed_pay"],
        )
finally:
    db.close()