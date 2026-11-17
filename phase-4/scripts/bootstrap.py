"""Container start-up: wait for the database, migrate, load the seed data ONLY if the database is empty,
create the first admin login from environment variables. Safe to run on every start (idempotent).

    python -m scripts.bootstrap

Environment: DATABASE_URL, SECRET_KEY (required);  ADMIN_EMAIL + ADMIN_PASSWORD (optional: creates/keeps one ADMIN login);
DEMO_USER_PASSWORD (optional: also creates the four demo logins hr@/accountant@/employee@... for a demo or staging site)."""
from __future__ import annotations

import logging
import os
import sys
import time
import uuid

from alembic import command
from alembic.config import Config
from sqlalchemy import func, select, text

from app.database import SessionLocal, engine
from app.logging_config import setup_logging
from app.models import Employee, User
from app.security import ROLES, hash_password

log = logging.getLogger("ledgerforge.bootstrap")


def wait_for_database(timeout: int = 60) -> None:
    deadline = time.time() + timeout
    while True:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except Exception as exc:  # noqa: BLE001
            if time.time() > deadline:
                raise SystemExit(f"Database not reachable after {timeout}s: {type(exc).__name__}")
            log.info("waiting for the database ...")
            time.sleep(2)


def migrate() -> None:
    cfg = Config("alembic.ini")
    cfg.set_main_option("script_location", "alembic")
    command.upgrade(cfg, "head")
    log.info("migrations applied")


def seed_if_empty() -> None:
    from scripts import seed

    with SessionLocal() as db:
        employees = db.scalar(select(func.count()).select_from(Employee))
    if employees:
        log.info("database already has data (%s employees): seed skipped", employees)
        return
    log.info("empty database: loading the seed data")
    seed.run(verbose=False)


def ensure_user(email: str, role: str, password: str, employee_id: str | None = None) -> None:
    assert role in ROLES
    with SessionLocal.begin() as db:
        if db.scalar(select(User).where(func.lower(User.email) == email.lower())):
            return
        if employee_id and db.get(Employee, employee_id) is None:
            employee_id = None
        db.add(User(user_id=str(uuid.uuid4()), email=email, password_hash=hash_password(password), role=role,
                    employee_id=employee_id, is_active=True))
    log.info("created login %s (%s)", email, role)


def provision_users() -> None:
    admin_email, admin_password = os.environ.get("ADMIN_EMAIL"), os.environ.get("ADMIN_PASSWORD")
    if admin_email and admin_password:
        if len(admin_password) < 12:
            raise SystemExit("ADMIN_PASSWORD must have at least 12 characters")
        ensure_user(admin_email, "ADMIN", admin_password)
    demo = os.environ.get("DEMO_USER_PASSWORD")
    if demo:
        if len(demo) < 12:
            raise SystemExit("DEMO_USER_PASSWORD must have at least 12 characters")
        for email, role, emp in [("hr@ledgerforge.local", "HR", None), ("accountant@ledgerforge.local", "ACCOUNTANT", None),
                                 ("employee@ledgerforge.local", "EMPLOYEE", "EMP-0002")]:
            ensure_user(email, role, demo, emp)


def main() -> int:
    setup_logging()
    wait_for_database()
    migrate()
    setup_logging()  # alembic reconfigures logging while it runs; switch ours back on
    seed_if_empty()
    provision_users()
    log.info("bootstrap finished")
    return 0


if __name__ == "__main__":
    sys.exit(main())
