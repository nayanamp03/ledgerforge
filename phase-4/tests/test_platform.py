"""Task 16 and 18 plumbing: cache, JSON logs, config, container hygiene, backup, bootstrap."""
import json
import logging
import time
from pathlib import Path

import pytest
import yaml

from app.cache import TTLCache, report_cache

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ cache
def test_ttl_cache_hits_expires_and_clears():
    c, calls = TTLCache(ttl_seconds=0.05), []
    compute = lambda: calls.append(1) or "v"
    assert c.get_or_compute("k", compute) == "v" and c.get_or_compute("k", compute) == "v"
    assert (c.hits, c.misses, len(calls)) == (1, 1, 1)
    time.sleep(0.07)
    c.get_or_compute("k", compute)
    assert len(calls) == 2
    c.clear()
    assert (c.hits, c.misses) == (0, 0)


def test_ttl_cache_is_bounded():
    c = TTLCache(ttl_seconds=60, max_items=3)
    for i in range(10):
        c.get_or_compute(i, lambda i=i: i)
    assert len(c._data) == 3


def test_report_is_cached_and_never_stale_after_posting(client, auth_headers):
    h = auth_headers("ACCOUNTANT")
    assert client.get("/reports/trial-balance", headers=h).headers["X-Cache"] == "MISS"
    again = client.get("/reports/trial-balance", headers=h)
    assert again.headers["X-Cache"] == "HIT"
    body = {"entry_date": "2026-10-05", "description": "cache test",
            "lines": [{"account_code": "1001", "debit": "123.00"}, {"account_code": "4001", "credit": "123.00"}]}
    assert client.post("/ledger/entries", json=body, headers=h).status_code in (200, 201)
    after = client.get("/reports/trial-balance", headers=h)
    assert after.headers["X-Cache"] == "MISS" and after.json() != again.json()
    assert report_cache.hits >= 1


# ------------------------------------------------------------------ logging
def test_json_formatter_produces_searchable_lines():
    from app.logging_config import JsonFormatter

    rec = logging.LogRecord("ledgerforge.test", logging.WARNING, __file__, 1, "hello %s", ("world",), None)
    rec.job_id = "abc"
    line = json.loads(JsonFormatter().format(rec))
    assert line["message"] == "hello world" and line["level"] == "WARNING" and line["job_id"] == "abc" and "ts" in line


def test_every_request_gets_an_id_and_an_access_log(root_client, caplog):
    with caplog.at_level(logging.INFO, logger="ledgerforge.access"):
        r = root_client.get("/health", headers={"X-Request-ID": "trace-123"})
    assert r.headers["X-Request-ID"] == "trace-123"
    rec = [x for x in caplog.records if x.name == "ledgerforge.access"][-1]
    assert rec.path == "/health" and rec.status == 200 and rec.duration_ms >= 0
    assert root_client.get("/health").headers["X-Request-ID"]


# ------------------------------------------------------------------ config
@pytest.mark.parametrize("given", ["postgres://u:p@h:5432/d", "postgresql://u:p@h:5432/d"])
def test_hosted_postgres_urls_are_normalised(given, monkeypatch):
    from app.config import Settings

    monkeypatch.setenv("SECRET_KEY", "x")
    assert Settings(database_url=given).database_url == "postgresql+psycopg2://u:p@h:5432/d"
    assert Settings(database_url="sqlite:///./a.db").database_url == "sqlite:///./a.db"


# ------------------------------------------------------------------ container hygiene
def test_dockerfile_never_copies_secrets():
    text = (ROOT / "Dockerfile").read_text()
    copies = [l for l in text.splitlines() if l.startswith(("COPY", "ADD"))]
    assert copies and not any(".env" in l or ".db" in l for l in copies)
    assert "USER appuser" in text and "HEALTHCHECK" in text
    assert "COPY . " not in text  # no blanket copy


def test_dockerignore_blocks_secrets_and_databases():
    ignored = (ROOT / ".dockerignore").read_text().split()
    for must in (".env", "*.db", ".git", "tests"):
        assert must in ignored


def test_compose_has_the_four_services_and_no_literal_secrets():
    raw = (ROOT / "docker-compose.yml").read_text()
    compose = yaml.safe_load(raw)
    assert set(compose["services"]) == {"db", "redis", "api", "worker"}
    for line in raw.splitlines():
        if any(k in line for k in ("PASSWORD", "SECRET_KEY")) and ":" in line and not line.strip().startswith("#"):
            assert "${" in line, f"literal secret in compose: {line}"
    assert "worker" in compose["services"] and compose["services"]["worker"]["command"][0] == "celery"


def test_env_example_has_no_values_for_secrets_and_env_is_ignored():
    example = dict(l.split("=", 1) for l in (ROOT / ".env.example").read_text().splitlines() if "=" in l and not l.startswith("#"))
    assert example["SECRET_KEY"] == "" and example["POSTGRES_PASSWORD"] == "" and example["ADMIN_PASSWORD"] == ""
    assert ".env" in (ROOT / ".gitignore").read_text().split()


def test_ci_workflow_exists_and_covers_tests_postgres_and_docker():
    wf = yaml.safe_load((ROOT.parent / ".github" / "workflows" / "ci.yml").read_text())
    assert set(wf["jobs"]) == {"tests", "postgres-smoke", "docker"}
    assert True in wf or "on" in wf


# ------------------------------------------------------------------ backup / restore
def test_sqlite_backup_restores_with_identical_row_counts(tmp_path):
    import sqlite3

    from scripts import backup

    src = tmp_path / "live.db"
    with sqlite3.connect(src) as c:
        c.execute("create table t(a)"); c.executemany("insert into t values (?)", [(i,) for i in range(50)])
    dump = backup.backup(tmp_path / "b", f"sqlite:///{src}")
    fresh = tmp_path / "fresh.db"
    backup.restore(dump, f"sqlite:///{fresh}")
    assert backup.row_counts(f"sqlite:///{fresh}") == {"t": 50}
    assert backup.compare(f"sqlite:///{src}", f"sqlite:///{fresh}") is True
    with sqlite3.connect(fresh) as c:
        c.execute("insert into t values (999)")
    assert backup.compare(f"sqlite:///{src}", f"sqlite:///{fresh}") is False


def test_restore_refuses_to_overwrite_the_live_database(monkeypatch):
    from app.config import settings
    from scripts import backup

    monkeypatch.setattr("sys.argv", ["backup", "restore", "x.dump", "--target-url", settings.database_url])
    assert backup.main() == 2


# ------------------------------------------------------------------ bootstrap
def test_bootstrap_does_not_reseed_a_database_that_has_data(monkeypatch):
    from scripts import bootstrap, seed

    monkeypatch.setattr(seed, "run", lambda **k: pytest.fail("seed must not run on a database that already has data"))
    bootstrap.seed_if_empty()


def test_bootstrap_creates_logins_once_and_rejects_weak_passwords(monkeypatch, db):
    from sqlalchemy import func, select

    from app.models import User
    from scripts import bootstrap

    monkeypatch.setenv("ADMIN_EMAIL", "boss@example.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "a-long-enough-password")
    bootstrap.provision_users(); bootstrap.provision_users()
    assert db.scalar(select(func.count()).select_from(User).where(User.email == "boss@example.com")) == 1
    monkeypatch.setenv("ADMIN_PASSWORD", "short")
    with pytest.raises(SystemExit):
        bootstrap.provision_users()
