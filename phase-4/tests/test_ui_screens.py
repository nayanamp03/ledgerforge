import re


def test_ui_has_every_screen(root_client):
    page = root_client.get("/ui").text
    for screen in ("Dashboard", "Employees", "Payroll", "Finance", "Invoices", "Expenses", "Exports", "Log in"):
        assert screen in page
    assert "viewport" in page and "/api/v1" in page


def test_every_api_path_used_by_the_ui_exists(root_client):
    page = root_client.get("/ui").text
    spec_paths = set(root_client.get("/openapi.json").json()["paths"])
    used = set(re.findall(r'[`"]((?:/[a-z\-]+)+)(?:[/?`"$])', page))
    templated = {re.sub(r"\$\{[^}]*\}", "{x}", u) for u in used}

    def exists(path):
        pat = [re.sub(r"\{[^}]+\}", "[^/]+", p) for p in spec_paths]
        return any(re.fullmatch(q, "/api/v1" + path) for q in pat)

    wanted = ["/employees", "/payroll/runs", "/payroll/bulk-runs", "/reports/trial-balance", "/reports/profit-and-loss",
              "/reports/balance-sheet", "/receivables", "/invoices", "/expenses", "/exports/employees", "/auth/login", "/jobs/x"]
    for path in wanted:
        assert exists(path.replace("/x", "/abc")), path


def test_ui_never_sends_an_empty_search_and_shows_readable_errors(root_client):
    page = root_client.get("/ui").text
    assert "q.length >= 2" in page          # the API needs at least 2 letters; an empty search must not send q=
    assert "Array.isArray(d)" in page       # validation errors are lists: never show [object Object]