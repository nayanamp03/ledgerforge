"""Safely initialize the payroll chart of accounts."""

from app.database import SessionLocal
from app.models import ChartOfAccount


ACCOUNTS = [
    ("5001", "Salaries & Wages Expense", "EXPENSE", "DEBIT"),
    ("5002", "Overtime Expense", "EXPENSE", "DEBIT"),
    ("5003", "Incentives & Bonus Expense", "EXPENSE", "DEBIT"),
    ("5004", "Employer PF Contribution Expense", "EXPENSE", "DEBIT"),
    ("5005", "Employer ESI Contribution Expense", "EXPENSE", "DEBIT"),
    ("2100", "Salaries Payable", "LIABILITY", "CREDIT"),
    ("2110", "PF Payable", "LIABILITY", "CREDIT"),
    ("2120", "ESI Payable", "LIABILITY", "CREDIT"),
    ("2130", "TDS on Salary Payable", "LIABILITY", "CREDIT"),
    ("2140", "Professional Tax Payable", "LIABILITY", "CREDIT"),
    ("2150", "Other Payroll Deductions Payable", "LIABILITY", "CREDIT"),
]


def run() -> None:
    inserted = 0
    existing = 0

    with SessionLocal() as db:
        try:
            for code, name, account_type, normal_balance in ACCOUNTS:
                account = db.get(ChartOfAccount, code)

                if account is not None:
                    existing += 1
                    print(f"EXISTS: {code} - {account.account_name}")
                    continue

                db.add(
                    ChartOfAccount(
                        account_code=code,
                        account_name=name,
                        account_type=account_type,
                        normal_balance=normal_balance,
                        is_active=True,
                    )
                )
                inserted += 1
                print(f"ADDED: {code} - {name}")

            db.commit()
            print(f"\nComplete: {inserted} added, {existing} already existed.")

        except Exception:
            db.rollback()
            raise


if __name__ == "__main__":
    run()