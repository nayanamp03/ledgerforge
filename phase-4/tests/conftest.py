import os
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="ledgerforge_tests_"))
os.environ["DATABASE_URL"] = f"sqlite:///{TMP / 'test.db'}"
os.environ["DATA_DIR"] = str(ROOT / "data")
os.environ["SECRET_KEY"] = "test-only-secret-key-for-ledgerforge-tests-2026"
os.environ["CELERY_ALWAYS_EAGER"] = "true"  # background jobs run inside the test process: no Redis needed
os.environ["LOG_JSON"] = "true"

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402


def alembic_config(url: str | None = None) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    if url:
        cfg.attributes["override_url"] = url
    return cfg


@pytest.fixture(scope="session")
def template_db():
    """Build the schema with Alembic and load the CSVs ONCE; every test copies this file."""
    command.upgrade(alembic_config(), "head")
    from app.database import engine
    from scripts import seed

    seed.run(verbose=False)


    engine.dispose()    


    template = TMP / "template.db"
    shutil.copyfile(TMP / "test.db", template)
    return template


@pytest.fixture(autouse=True)
def clear_report_cache():
    from app.cache import report_cache

    report_cache.clear()
    yield


@pytest.fixture(autouse=True)
def fresh_db(template_db):
    from app.database import engine

    engine.dispose()
    shutil.copyfile(template_db, TMP / "test.db")
    yield
    engine.dispose()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    # Every business route lives under /api/v1, so tests call "/employees" and the client adds the prefix.
    return TestClient(app, base_url="http://testserver/api/v1")


@pytest.fixture
def root_client():
    """A client WITHOUT the prefix: for /health, /docs and /ui."""
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


@pytest.fixture
def db():
    from app.database import SessionLocal

    with SessionLocal() as session:
        yield session

@pytest.fixture
def test_users(db):
    import uuid

    from app.models import User
    from app.security import hash_password

    users = [
        ("test-hr@ledgerforge.local", "HR", None),
        ("test-admin@ledgerforge.local", "ADMIN", None),
        ("test-accountant@ledgerforge.local", "ACCOUNTANT", None),
        ("test-employee@ledgerforge.local", "EMPLOYEE", "EMP-0002"),
        ("test-employee2@ledgerforge.local", "EMPLOYEE", "EMP-0004"),
    ]

    created = {}

    for email, role, employee_id in users:
        user = User(
            user_id=str(uuid.uuid4()),
            email=email,
            password_hash=hash_password("TestPassword123!"),
            role=role,
            employee_id=employee_id,
            is_active=True,
        )
        db.add(user)
        created[email] = user

    db.commit()
    return created


@pytest.fixture
def blank_books(fresh_db):
    """Empty the ledger and the invoices (the official ones are loaded by default) so a test can start from blank books.

    Tests of the official data do NOT use this; they read the loaded ledger as it is.
    """
    from sqlalchemy import delete

    from app.database import SessionLocal
    from app.models import Invoice, InvoiceItem, InvoicePayment, JournalEntry, JournalLine

    with SessionLocal.begin() as session:
        for model in (InvoicePayment, InvoiceItem, Invoice, JournalLine, JournalEntry):  # children first
            session.execute(delete(model))

@pytest.fixture
def auth_headers(db, test_users):
    from sqlalchemy import select
    from app.models import User
    from app.security import create_access_token

    def make(role, employee_id=None):
        stmt = select(User).where(User.role == role)

        if employee_id is not None:
            stmt = stmt.where(User.employee_id == employee_id)

        user = db.scalar(stmt)
        assert user is not None, f"Test user not found: {role}, {employee_id}"

        token = create_access_token(user)

        return {
            "Authorization": f"Bearer {token}"
        }

    return make            
