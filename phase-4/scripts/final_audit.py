"""Task 20 final audit: export the data of the database you point DATABASE_URL at, then run the five official checks
and the payroll comparison, and also compare the payroll rows served by the export API with the official rows.

    # against the LIVE database (set DATABASE_URL to the hosted connection string for this one command only)
    DATABASE_URL=postgresql://... SECRET_KEY=x python -m scripts.final_audit --out live_export
    # optionally also test the live API's payroll export:
    ... --base-url https://your-app.example.com --email admin@... --password '...'

Exit code 0 only if everything passes. Output is plain text: paste it into the report."""
from __future__ import annotations

import argparse
import csv
import io
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(cmd: list[str]) -> tuple[int, str]:
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr).strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="final_export")
    ap.add_argument("--official", default=str(ROOT / "data"), help="folder with the official CSV files")
    ap.add_argument("--base-url")
    ap.add_argument("--email")
    ap.add_argument("--password")
    a = ap.parse_args()
    ok_all = True

    print("== 1. Export the data ==")
    code, out = run([sys.executable, "-m", "scripts.export_tables", "--out", a.out])
    print(out)
    ok_all &= code == 0

    print("\n== 2. The official checks on the exported data ==")
    code, out = run([sys.executable, "verify_ledgerforge.py", "checks", "--data", a.out])
    print(out)
    ok_all &= code == 0

    print("\n== 3. Payroll comparison: exported payroll rows vs the official answer key ==")
    code, out = run([sys.executable, "verify_ledgerforge.py", "payroll", str(Path(a.out) / "payroll_items.csv"), "--data", a.official])
    print(out)
    ok_all &= code == 0

    if a.base_url:
        print("\n== 4. Payroll rows served by the live export endpoint vs the official answer key ==")
        base = a.base_url.rstrip("/")
        req = urllib.request.Request(base + "/api/v1/auth/login", data=json.dumps({"email": a.email, "password": a.password}).encode(),
                                     headers={"Content-Type": "application/json"})
        token = json.load(urllib.request.urlopen(req, timeout=60))["access_token"]
        req = urllib.request.Request(base + "/api/v1/exports/payroll?format=csv", headers={"Authorization": "Bearer " + token})
        data = urllib.request.urlopen(req, timeout=300).read().decode("utf-8")
        api_csv = Path(a.out) / "payroll_from_api.csv"
        api_csv.write_text(data, encoding="utf-8")
        print(f"downloaded {sum(1 for _ in csv.reader(io.StringIO(data))) - 1} payroll rows from {base}")
        code, out = run([sys.executable, "verify_ledgerforge.py", "payroll", str(api_csv), "--data", a.official])
        print(out)
        ok_all &= code == 0

    print("\nFINAL AUDIT:", "ALL PASSED" if ok_all else "FAILURES FOUND (fix them or write an honest note)")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
