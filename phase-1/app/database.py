import warnings

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, DeclarativeBase

from .config import settings

_is_sqlite = settings.database_url.startswith("sqlite")
if _is_sqlite:
    # SQLite has no native DECIMAL, so SQLAlchemy warns on every Numeric column. Our values are exact
    # (we send Decimal in and get Decimal back); PostgreSQL, used in production, has a real NUMERIC type.
    warnings.filterwarnings("ignore", message=".*does \\*not\\* support Decimal objects natively.*")
engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if _is_sqlite else {},
)

if _is_sqlite:
    # SQLite ignores foreign keys unless you switch them on for every connection.
    @event.listens_for(engine, "connect")
    def _enable_sqlite_fks(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
