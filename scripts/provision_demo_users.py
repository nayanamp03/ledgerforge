import os
import uuid
import getpass

from sqlalchemy import select

from app.database import SessionLocal
from app.models import Employee, User
from app.security import hash_password, ROLES


DEMO_USERS = [
    {
        "email": "admin@ledgerforge.local",
        "role": "ADMIN",
        "employee_id": None,
    },
    {
        "email": "hr@ledgerforge.local",
        "role": "HR",
        "employee_id": None,
    },
    {
        "email": "accountant@ledgerforge.local",
        "role": "ACCOUNTANT",
        "employee_id": None,
    },
    {
        "email": "employee@ledgerforge.local",
        "role": "EMPLOYEE",
        "employee_id": "EMP-0002",
    },
]


def main():
    password = os.environ.get("DEMO_USER_PASSWORD")

    if not password:
        password = getpass.getpass("Enter a password for demo accounts: ")

    if len(password) < 12:
        raise SystemExit("Password must contain at least 12 characters.")

    with SessionLocal.begin() as db:
        for item in DEMO_USERS:
            if item["role"] not in ROLES:
                raise ValueError(f"Invalid role: {item['role']}")

            existing = db.scalar(
                select(User).where(User.email == item["email"])
            )

            if existing:
                print(f"SKIPPED: {item['email']} already exists")
                continue

            if item["employee_id"]:
                employee = db.get(Employee, item["employee_id"])

                if employee is None:
                    raise ValueError(
                        f"Employee {item['employee_id']} does not exist"
                    )

            user = User(
                user_id=str(uuid.uuid4()),
                email=item["email"],
                password_hash=hash_password(password),
                role=item["role"],
                employee_id=item["employee_id"],
                is_active=True,
            )

            db.add(user)
            print(f"CREATED: {item['email']} ({item['role']})")

    print("Demo-user provisioning complete.")


if __name__ == "__main__":
    main()