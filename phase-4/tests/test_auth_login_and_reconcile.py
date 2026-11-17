"""Phase 4 coverage run: the two weakest areas were the login endpoint and payroll-to-ledger reconciliation."""
from dataclasses import replace

from sqlalchemy import select

from app.models import User
from app.services import payroll_posting


# ------------------------------------------------------------------ login
def test_login_returns_a_token_that_works(client, test_users):
    r = client.post("/auth/login", json={"email": "test-hr@ledgerforge.local", "password": "TestPassword123!"})
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer" and body["expires_in"] > 0
    assert client.get("/payroll/runs", headers={"Authorization": f"Bearer {body['access_token']}"}).status_code == 200


def test_login_email_is_case_and_space_insensitive(client, test_users):
    r = client.post("/auth/login", json={"email": "  TEST-HR@LedgerForge.local ", "password": "TestPassword123!"})
    assert r.status_code == 200


def test_wrong_password_and_unknown_user_get_the_same_401(client, test_users):
    wrong = client.post("/auth/login", json={"email": "test-hr@ledgerforge.local", "password": "nope"})
    unknown = client.post("/auth/login", json={"email": "nobody@ledgerforge.local", "password": "TestPassword123!"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "Invalid email or password"}  # does not reveal which part was wrong
    assert wrong.headers["www-authenticate"] == "Bearer"


def test_inactive_user_cannot_log_in(client, db, test_users):
    user = db.scalar(select(User).where(User.email == "test-hr@ledgerforge.local"))
    user.is_active = False
    db.commit()
    assert client.post("/auth/login", json={"email": user.email, "password": "TestPassword123!"}).status_code == 401


def test_login_rejects_a_malformed_body(client):
    assert client.post("/auth/login", json={"email": "x"}).status_code == 422


# ------------------------------------------------------------------ reconcile_payroll
def test_reconcile_payroll_on_the_official_ledger(db):
    result = payroll_posting.reconcile_payroll(db)
    assert result["posted"] + result["not_posted"] == 18
    assert result["largest_difference"] == 0
    assert result["all_match"] is (result["not_posted"] == 0)


def test_reconcile_notices_a_difference_in_amounts(db, monkeypatch):
    real = payroll_posting.build_payroll_lines

    def tampered(session, run_id):
        lines = list(real(session, run_id))
        first = lines[0]
        lines[0] = replace(first, debit=first.debit + 5) if first.debit else replace(first, credit=first.credit + 5)
        return lines

    monkeypatch.setattr(payroll_posting, "build_payroll_lines", tampered)
    result = payroll_posting.reconcile_payroll(db)
    assert result["all_match"] is False and result["largest_difference"] >= 5


def test_reconcile_counts_runs_that_are_not_posted(db, monkeypatch):
    monkeypatch.setattr(payroll_posting, "already_posted", lambda *_a, **_k: None)
    result = payroll_posting.reconcile_payroll(db)
    assert result == {**result, "posted": 0, "not_posted": 18, "all_match": False}


def test_compare_with_posted_for_an_unposted_run(db, monkeypatch):
    monkeypatch.setattr(payroll_posting, "already_posted", lambda *_a, **_k: None)
    out = payroll_posting.compare_with_posted(db, "PR-2025-04")
    assert out["posted"] is False and out["matches_posted"] is None and out["engine_lines"] > 0
