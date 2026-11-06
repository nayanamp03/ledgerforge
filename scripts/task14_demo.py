"""Task 14 evidence: change a tax slab, rerun a month, show the tax changed, change it back, then show the statutory reports.

    python -m scripts.task14_demo                    # works on a COPY of ledgerforge.db; your real database is not touched
    python -m scripts.task14_demo --employee EMP-0002 --slab TS-010 --rate 12

Writes docs/evidence/task14_before_after.txt as well as printing it.
"""
from __future__ import annotations

import argparse
import io
import os
import shutil
import sys
import tempfile
import uuid
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--employee", default="EMP-0002")
    ap.add_argument("--slab", default="TS-010", help="a slab id of FY2026-27 (default: the 10% slab, 800,000 to 1,200,000)")
    ap.add_argument("--rate", default="12")
    ap.add_argument("--month", default="2026-10", help="the DRAFT month to rerun (must come after the last processed run)")
    ap.add_argument("--out", default=str(ROOT / "docs" / "evidence" / "task14_before_after.txt"))
    args = ap.parse_args()

    work = Path(tempfile.mkdtemp(prefix="task14_demo_")) / "demo.db"
    shutil.copyfile(ROOT / "ledgerforge.db", work)
    os.environ["DATABASE_URL"] = f"sqlite:///{work}"
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))

    from alembic import command
    from alembic.config import Config
    from fastapi.testclient import TestClient
    from sqlalchemy import select

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    command.upgrade(cfg, "head")

    from app.database import SessionLocal
    from app.main import app
    from app.models import PayrollItem, PayrollRun, TaxSlab, User
    from app.security import create_access_token, hash_password
    from app.services import statutory_reports
    from app.services.payroll_run import calculate_one

    year, month = map(int, args.month.split("-"))
    start = date(year, month, 1)
    end = date(year + (month == 12), month % 12 + 1, 1).fromordinal(date(year + (month == 12), month % 12 + 1, 1).toordinal() - 1)
    run_id = f"PR-{year}-{month:02d}"

    buf = io.StringIO()
    with redirect_stdout(buf), SessionLocal() as db:
        tokens = {}
        for role in ("ADMIN", "HR", "ACCOUNTANT"):
            u = User(user_id=str(uuid.uuid4()), email=f"demo-{role.lower()}@x.local", password_hash=hash_password("x"), role=role, is_active=True)
            db.add(u)
            tokens[role] = {"Authorization": f"Bearer {create_access_token(u)}"}
        if db.get(PayrollRun, run_id) is None:
            db.add(PayrollRun(run_id=run_id, period_start=start, period_end=end, employees_paid=0, total_gross=0, total_deductions=0, total_net=0,
                              total_employer_contributions=0, total_employer_cost=0, status="DRAFT"))
        db.commit()
        client = TestClient(app)
        emp = args.employee
        closed = "PR-2026-09"

        def tds(run):
            db.expire_all()
            r = calculate_one(db, emp, run)[1]
            return r.tds, r

        slab = db.get(TaxSlab, args.slab)
        print(f"TASK 14 EVIDENCE: change a tax slab, rerun a month, change it back  (employee {emp})")
        print(f"Rule changed: {slab.slab_id}  {slab.financial_year}  {slab.income_from:,.2f} to {slab.income_to:,.2f}  currently {slab.rate_percent}%")
        print(f"Rerun month : {run_id} (a DRAFT month)     Closed month used as the control: {closed}\n")

        before, res = tds(run_id)
        before_closed, _ = tds(closed)
        stored_closed = db.scalar(select(PayrollItem.tds).where(PayrollItem.run_id == closed, PayrollItem.employee_id == emp))
        print("1. BEFORE the change")
        print(f"   {run_id} TDS = {before:,.2f}   (monthly fixed gross {res.monthly_fixed_gross:,.2f})")
        print(f"   {closed} TDS = {before_closed:,.2f}   stored payroll row = {stored_closed:,.2f}   engine equals stored: {before_closed == stored_closed}")
        for line in res.tax_steps:
            print("   " + line)

        print("\n2. Who may change a rule? (PUT /tax/slabs/{id})")
        body = {"effective_from": start.isoformat(), "rate_percent": args.rate, "reason": "Task 14 demonstration: budget change"}
        for role in ("HR", "ACCOUNTANT"):
            print(f"   {role:<10} -> HTTP {client.put(f'/tax/slabs/{args.slab}', json=body, headers=tokens[role]).status_code}")
        print(f"   no login   -> HTTP {client.put(f'/tax/slabs/{args.slab}', json=body).status_code}")
        bad = {**body, 'effective_from': '2026-08-01'}
        r = client.put(f"/tax/slabs/{args.slab}", json=bad, headers=tokens["ADMIN"])
        print(f"   ADMIN, date inside a paid month (2026-08-01) -> HTTP {r.status_code}: {r.json()['detail']}")
        r = client.put(f"/tax/slabs/{args.slab}", json=body, headers=tokens["ADMIN"])
        print(f"   ADMIN, valid change effective {start}        -> HTTP {r.status_code}")

        after, res2 = tds(run_id)
        after_closed, _ = tds(closed)
        print(f"\n3. AFTER the change ({args.slab} now {args.rate}%)")
        print(f"   {run_id} TDS = {after:,.2f}   change = {after - before:+,.2f}   -> tax changed: {after != before}")
        print(f"   {closed} TDS = {after_closed:,.2f}   unchanged: {after_closed == before_closed == stored_closed}   (past months are not altered)")

        r = client.put(f"/tax/slabs/{args.slab}", json={**body, "rate_percent": str(slab.rate_percent), "reason": "Task 14 demonstration: change reversed"},
                       headers=tokens["ADMIN"])
        back, _ = tds(run_id)
        print(f"\n4. CHANGED BACK (HTTP {r.status_code})")
        print(f"   {run_id} TDS = {back:,.2f}   equals the original: {back == before}")

        print("\n5. Audit trail (GET /tax/audit)")
        for a in client.get("/tax/audit", headers=tokens["ADMIN"]).json():
            print(f"   #{a['audit_id']} {a['changed_at']} {a['rule_key']} effective {a['effective_from']}: {a['old_value']}  ->  {a['new_value']}  ({a['reason']})")

        print("\n6. A STATUTORY REPORT: PF for PR-2026-09 (first 8 rows)")
        pf = statutory_reports.pf_report(db, "PR-2026-09")
        print(f"   {'employee':<10}{'name':<24}{'PF wage':>14}{'employee':>14}{'employer':>14}{'total':>14}")
        for r in pf["rows"][:8]:
            print(f"   {r['employee_id']:<10}{r['employee_name'][:22]:<24}{r['pf_wage']:>14,.2f}{r['employee_share']:>14,.2f}{r['employer_share']:>14,.2f}{r['total']:>14,.2f}")
        t = pf["totals"]
        print(f"   {'TOTAL (' + str(pf['employees']) + ' employees)':<34}{t['pf_wage']:>14,.2f}{t['employee_share']:>14,.2f}{t['employer_share']:>14,.2f}{t['total']:>14,.2f}")
        for kind in ("esi", "tds"):
            rep = statutory_reports.build(db, kind, "PR-2026-09")
            print(f"   {kind.upper()} PR-2026-09: {rep['employees']} employees, totals {dict((k, str(v)) for k, v in rep['totals'].items())}")

        print("\n7. REPORT TOTALS vs PAYROLL SUMS vs LEDGER (every run)")
        rec = statutory_reports.reconcile_all(db)
        print(f"   {'run':<12}{'PF':>16}{'ESI':>14}{'TDS':>16}{'prof. tax':>12}   all equal")
        for r in rec["results"]:
            c = {x["check"]: x for x in r["checks"]}
            print(f"   {r['run_id']:<12}{c['PF (employee + employer)']['report_total']:>16,.2f}{c['ESI (employee + employer)']['report_total']:>14,.2f}"
                  f"{c['TDS']['report_total']:>16,.2f}{c['Professional tax']['payroll_sum']:>12,.2f}   {'YES' if r['all_ok'] else 'NO'}")
        print(f"   {rec['runs']} runs, all reconcile: {rec['all_ok']}")
    text = buf.getvalue()
    print(text)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(text, encoding="utf-8")
    shutil.rmtree(work.parent, ignore_errors=True)


if __name__ == "__main__":
    main()
