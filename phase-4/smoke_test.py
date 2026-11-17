"""Smoke test against a running LedgerForge (local, staging or live).

    python smoke_test.py --base-url https://your-app.onrender.com --email hr@ledgerforge.local --password '...'
    (or set SMOKE_BASE_URL, SMOKE_EMAIL, SMOKE_PASSWORD)

Checks: health (database answers) -> login -> versioned API answers -> one payroll calculation matches the official
totals -> the 18-month background job starts and reports progress -> the web interface loads.
Uses only the Python standard library, so it runs anywhere. Exit code 0 = all passed."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

results: list[bool] = []


def call(base: str, path: str, method="GET", body=None, token=None, timeout=60):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            ctype = r.headers.get("Content-Type", "")
            return r.status, (json.loads(raw) if "json" in ctype else raw.decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except Exception:  # noqa: BLE001
            return e.code, raw.decode("utf-8", "replace")


def check(ok: bool, name: str, detail: str = "") -> bool:
    print(("PASS  " if ok else "FAIL  ") + name + ("  -  " + detail if detail else ""))
    results.append(ok)
    return ok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default=os.environ.get("SMOKE_BASE_URL", "http://127.0.0.1:8000"))
    ap.add_argument("--email", default=os.environ.get("SMOKE_EMAIL"))
    ap.add_argument("--password", default=os.environ.get("SMOKE_PASSWORD"))
    ap.add_argument("--run-id", default="PR-2025-04")
    ap.add_argument("--skip-job", action="store_true", help="skip the background job check (no worker available)")
    a = ap.parse_args()
    base = a.base_url.rstrip("/")
    if not a.email or not a.password:
        print("Give --email and --password (or SMOKE_EMAIL / SMOKE_PASSWORD).")
        return 2
    print(f"Smoke test against {base}\n")

    status, body = call(base, "/health")
    check(status == 200 and body.get("database") == "ok", "Health (database answers)", f"HTTP {status} {body if status != 200 else ''}")

    status, body = call(base, "/api/v1/auth/login", "POST", {"email": a.email, "password": a.password})
    token = body.get("access_token") if status == 200 else None
    check(bool(token), "Login", f"HTTP {status}")
    if not token:
        print("\nCannot continue without a token.")
        return 1

    status, body = call(base, "/api/v1/payroll/runs?page_size=100", token=token)
    check(status == 200 and isinstance(body, list) and len(body) >= 18, "Versioned API lists the payroll runs", f"HTTP {status}, runs={len(body) if isinstance(body, list) else '?'}")

    status, body = call(base, f"/api/v1/payroll/runs/{a.run_id}/summary", token=token)
    check(status == 200 and body.get("matches_official") is True, f"One payroll calculation ({a.run_id}) equals the official totals",
          f"HTTP {status}, employees={body.get('employees') if isinstance(body, dict) else '?'}, net={body.get('net_pay') if isinstance(body, dict) else '?'}")

    status, _ = call(base, "/payroll/runs")  # old, unversioned path must be gone
    check(status == 404, "Old unversioned path is gone", f"HTTP {status}")

    status, body = call(base, "/api/v1/employees?page_size=1", token=token)
    check(status == 200, "Employees endpoint answers", f"HTTP {status}")

    status, body = call(base, "/api/v1/payroll/runs")
    check(status == 401, "Endpoints are protected (no token = 401)", f"HTTP {status}")

    if not a.skip_job:
        status, body = call(base, "/api/v1/payroll/bulk-runs", "POST", {"run_ids": [a.run_id, "PR-2025-05"]}, token=token)
        ok = status == 202
        check(ok, "Background job accepted (202)", f"HTTP {status}")
        if ok:
            job_id, final = body["job_id"], None
            for _ in range(120):
                _, j = call(base, f"/api/v1/jobs/{job_id}", token=token)
                if j["status"] in ("SUCCEEDED", "FAILED"):
                    final = j
                    break
                time.sleep(1)
            check(bool(final) and final["status"] == "SUCCEEDED" and final["result"]["all_match_official"],
                  "Background job finishes and matches official totals", f"status={final['status'] if final else 'timeout'}")

    status, body = call(base, "/ui")
    check(status == 200 and "LedgerForge" in str(body), "Web interface /ui loads", f"HTTP {status}")

    status, _ = call(base, "/docs")
    check(status == 200, "/docs opens", f"HTTP {status}")

    print(f"\n{sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
