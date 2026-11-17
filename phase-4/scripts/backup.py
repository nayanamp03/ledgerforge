"""Task 18: back up the database and PROVE the backup restores.

    python -m scripts.backup backup  --out backups/            # make a backup file
    python -m scripts.backup restore backups/<file> --target-url postgresql://user:pw@host/fresh_db
    python -m scripts.backup verify  backups/<file> --target-url <fresh database url>   # restore + compare row counts

SQLite:      uses SQLite's own online-backup API (consistent even while the app is running).
PostgreSQL:  uses pg_dump (custom format) and pg_restore. These tools must be installed (they are in the postgres image
             and in `apt install postgresql-client`).
The connection string comes from DATABASE_URL (never typed into a file). Passwords are passed to pg_* through the
PGPASSWORD environment variable, so they never appear in the process list or in logs."""
from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

from sqlalchemy import create_engine, inspect, text

from app.config import settings


def _pg_parts(url: str) -> tuple[dict, str]:
    u = urlparse(url.replace("postgresql+psycopg2://", "postgresql://"))
    env = {**os.environ, "PGPASSWORD": unquote(u.password or "")}
    args = {"host": u.hostname or "localhost", "port": str(u.port or 5432), "user": unquote(u.username or ""), "db": (u.path or "/").lstrip("/")}
    return env, args  # type: ignore[return-value]


def backup(out_dir: Path, url: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    if url.startswith("sqlite"):
        src = Path(url.split("sqlite:///", 1)[1])
        dest = out_dir / f"ledgerforge_{stamp}.sqlite"
        with sqlite3.connect(src) as source, sqlite3.connect(dest) as target:
            source.backup(target)
        return dest
    env, p = _pg_parts(url)
    dest = out_dir / f"ledgerforge_{stamp}.dump"
    subprocess.run(["pg_dump", "-Fc", "--no-owner", "--no-privileges", "-h", p["host"], "-p", p["port"], "-U", p["user"], "-f", str(dest), p["db"]],
                   check=True, env=env)
    return dest


def restore(dump: Path, target_url: str) -> None:
    if target_url.startswith("sqlite"):
        shutil.copyfile(dump, Path(target_url.split("sqlite:///", 1)[1]))
        return
    env, p = _pg_parts(target_url)
    subprocess.run(["pg_restore", "--no-owner", "--no-privileges", "--exit-on-error", "-h", p["host"], "-p", p["port"], "-U", p["user"],
                    "-d", p["db"], str(dump)], check=True, env=env)


def row_counts(url: str) -> dict[str, int]:
    engine = create_engine(url.replace("postgres://", "postgresql+psycopg2://").replace("postgresql://", "postgresql+psycopg2://"))
    with engine.connect() as conn:
        return {t: conn.execute(text(f'SELECT COUNT(*) FROM "{t}"')).scalar_one() for t in sorted(inspect(conn).get_table_names())}


def compare(source_url: str, target_url: str) -> bool:
    a, b = row_counts(source_url), row_counts(target_url)
    print(f"{'table':<28}{'source':>10}{'restored':>10}")
    ok = True
    for t in sorted(set(a) | set(b)):
        same = a.get(t) == b.get(t)
        ok &= same
        print(f"{t:<28}{a.get(t, '-'):>10}{b.get(t, '-'):>10}  {'OK' if same else 'MISMATCH'}")
    print("\nRESTORE CHECK:", "every table has the same number of rows" if ok else "DIFFERENCES FOUND")
    return ok


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backup")
    b.add_argument("--out", default="backups")
    for name in ("restore", "verify"):
        r = sub.add_parser(name)
        r.add_argument("file")
        r.add_argument("--target-url", required=True, help="a FRESH, empty database (never the live one)")
    a = ap.parse_args()
    if a.cmd == "backup":
        path = backup(Path(a.out), settings.database_url)
        print(f"backup written: {path}  ({path.stat().st_size / 1_048_576:.1f} MB)")
        return 0
    if a.target_url.rstrip("/") == settings.database_url.rstrip("/"):
        print("Refusing to restore over the live database. Create a fresh database and pass its URL.")
        return 2
    restore(Path(a.file), a.target_url)
    print("restored into the fresh database")
    if a.cmd == "verify":
        return 0 if compare(settings.database_url, a.target_url) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
