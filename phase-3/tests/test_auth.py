
"""Task 13: authentication, role permissions and security tests."""

import os

import pytest
from jose import jwt
from sqlalchemy import select

from app.config import settings
from app.models import User
from app.security import ALGORITHM, create_access_token


# Protected routes must reject requests without a token.
@pytest.mark.parametrize(
    "path",
    [
        "/employees",
        "/payroll/runs",
        "/ledger/accounts",
        "/clients",
        "/vendors",
        "/payslips/EMP-0004/PR-2026-09",
    ],
)
def test_protected_routes_require_authentication(client, path):
    response = client.get(path)
    assert response.status_code == 401, f"{path}: expected 401, got {response.status_code}"


# An employee must not access HR or finance-only routes.
@pytest.mark.parametrize(
    "path",
    [
        "/employees",
        "/payroll/runs",
        "/ledger/accounts",
        "/clients",
        "/vendors",
    ],
)
def test_employee_gets_403_for_restricted_routes(client, auth_headers, path):
    response = client.get(
        path,
        headers=auth_headers("EMPLOYEE", "EMP-0004"),
    )
    assert response.status_code == 403, f"{path}: expected 403, got {response.status_code}"


def test_employee_cannot_read_another_employees_payslip(client, auth_headers):
    response = client.get(
        "/payslips/EMP-0002/PR-2026-09",
        headers=auth_headers("EMPLOYEE", "EMP-0004"),
    )
    assert response.status_code == 403


def test_employee_cannot_read_another_employees_record(client, auth_headers):
    response = client.get(
        "/employees/EMP-0002",
        headers=auth_headers("EMPLOYEE", "EMP-0004"),
    )
    assert response.status_code == 403


def test_demo_user_passwords_are_hashed(db, test_users):
    users = db.scalars(select(User)).all()

    assert users
    assert all(user.password_hash.startswith("$2") for user in users)
    assert all(len(user.password_hash) >= 50 for user in users)


def test_access_token_expires_after_30_minutes(db, test_users):
    user = db.scalar(select(User).where(User.role == "HR"))
    assert user is not None

    token = create_access_token(user)
    payload = jwt.decode(
        token,
        settings.secret_key,
        algorithms=[ALGORITHM],
    )

    assert payload["exp"] - payload["iat"] == 1800


def test_secret_key_is_loaded_from_environment():
    assert os.environ.get("SECRET_KEY")
    assert settings.secret_key == os.environ["SECRET_KEY"]
    assert settings.secret_key != "change-me-in-your-own-env"


def test_deactivated_user_token_is_rejected(client, db, auth_headers):
    headers = auth_headers("EMPLOYEE", "EMP-0004")

    user = db.scalar(
        select(User).where(
            User.role == "EMPLOYEE",
            User.employee_id == "EMP-0004",
        )
    )
    assert user is not None and user.is_active

    # Deactivate the account after its token has already been issued.
    user.is_active = False
    db.commit()

    response = client.get(
        "/payslips/EMP-0004/PR-2026-09",
        headers=headers,
    )

    assert response.status_code == 401
