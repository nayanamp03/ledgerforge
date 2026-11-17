"""Task 16: every business route lives under /api/v1; /health tests the database."""
import pytest

from app.config import API_PREFIX


def test_business_routes_exist_only_under_api_v1(root_client, auth_headers):
    h = auth_headers("HR")
    assert root_client.get("/payroll/runs", headers=h).status_code == 404  # old path is gone
    assert root_client.get("/employees", headers=h).status_code == 404
    assert root_client.get(f"{API_PREFIX}/payroll/runs", headers=h).status_code == 200


def test_every_documented_route_is_versioned_or_system(root_client):
    paths = root_client.get("/openapi.json").json()["paths"]
    outside = [p for p in paths if not p.startswith(API_PREFIX) and p != "/health"]
    assert outside == []
    assert len(paths) >= 65


def test_every_endpoint_has_a_real_example(root_client):
    """Task 19: no endpoint on /docs is without a copy-paste example."""
    spec = root_client.get("/openapi.json").json()
    missing = [f"{m.upper()} {p}" for p, item in spec["paths"].items() for m, op in item.items() if "**Example**" not in op.get("description", "")]
    assert missing == []


def test_request_bodies_and_responses_carry_examples(root_client):
    spec = root_client.get("/openapi.json").json()
    login = spec["paths"]["/api/v1/auth/login"]["post"]["requestBody"]["content"]["application/json"]
    assert login["example"]["email"]
    runs = spec["paths"]["/api/v1/payroll/runs"]["get"]["responses"]["200"]["content"]["application/json"]
    assert runs["example"][0]["run_id"].startswith("PR-")


def test_health_is_available_at_both_paths(root_client):
    for path in ("/health", f"{API_PREFIX}/health"):
        r = root_client.get(path)
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "ok" and body["database"] == "ok" and body["version"] == "1.0.0-rc1"


def test_health_returns_503_when_the_database_is_down(root_client):
    from sqlalchemy.exc import OperationalError

    from app.database import get_db
    from app.main import app

    class BrokenSession:
        def execute(self, *_a, **_k):
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    app.dependency_overrides[get_db] = lambda: BrokenSession()
    try:
        r = root_client.get("/health")
    finally:
        app.dependency_overrides.pop(get_db, None)
    assert r.status_code == 503
    assert r.json() == {"status": "degraded", "database": "error", "service": "ledgerforge", "version": "1.0.0-rc1"}


def test_ui_page_and_root_redirect(root_client):
    page = root_client.get("/ui")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    assert "LedgerForge" in page.text and "viewport" in page.text  # mobile friendly
    redirect = root_client.get("/", follow_redirects=False)
    assert redirect.status_code in (302, 307) and redirect.headers["location"] == "/ui"


def test_protected_endpoints_still_need_a_token(client):
    assert client.get("/payroll/runs").status_code == 401
    assert client.post("/payroll/bulk-runs").status_code == 401


@pytest.mark.parametrize("path", ["/departments", "/payroll/runs", "/clients", "/vendors", "/expenses", "/ledger/accounts", "/receivables"])
def test_list_endpoints_are_paginated_with_headers(client, auth_headers, path):
    h = auth_headers("ADMIN")
    r = client.get(path + "?page=1&page_size=2", headers=h)
    assert r.status_code == 200
    assert len(r.json()) <= 2
    assert int(r.headers["X-Total-Count"]) >= len(r.json())
    assert r.headers["X-Page"] == "1" and r.headers["X-Page-Size"] == "2"


def test_pagination_pages_do_not_overlap_and_are_capped(client, auth_headers):
    h = auth_headers("HR")
    first = client.get("/payroll/runs?page=1&page_size=10", headers=h)
    second = client.get("/payroll/runs?page=2&page_size=10", headers=h)
    assert first.headers["X-Total-Count"] == "18" and len(first.json()) == 10 and len(second.json()) == 8
    assert not {r["run_id"] for r in first.json()} & {r["run_id"] for r in second.json()}
    assert client.get("/payroll/runs?page_size=501", headers=h).status_code == 422
    assert client.get("/payroll/runs?page=0", headers=h).status_code == 422
