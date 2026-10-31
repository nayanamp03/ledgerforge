"""Post payroll runs to the ledger from the payroll engine, then print the payroll-versus-ledger table (check 2).

    python -m scripts.post_payroll PR-2025-04
    python -m scripts.post_payroll --all
    python -m scripts.post_payroll --all --created-by U-0099   # record this user instead of the run's own run_by

Run it on a database where the runs are not in the ledger yet. Runs already posted are skipped and said so.
"""
from __future__ import annotations

import argparse
import sys

from sqlalchemy import select

from app.database import SessionLocal
from app.errors import BusinessRuleError
from app.models import PayrollRun
from app.services.payroll_posting import post_payroll_run, reconcile_payroll


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run_ids", nargs="*", help="for example PR-2025-04")
    ap.add_argument("--all", action="store_true", help="every run, oldest first")
    ap.add_argument("--created-by", default=None, help="user id recorded on the entries (default: the user who ran each payroll)")
    args = ap.parse_args()
    if not args.run_ids and not args.all:
        sys.exit(__doc__)
    with SessionLocal() as db:
        run_ids = args.run_ids or db.scalars(select(PayrollRun.run_id).order_by(PayrollRun.period_start)).all()
        for run_id in run_ids:
            try:
                entry = post_payroll_run(db, run_id, args.created_by)
                db.commit()
                print(f"posted   {run_id} as {entry.entry_id}  ({entry.total_debit:,.2f})")
            except BusinessRuleError as exc:
                db.rollback()
                print(f"skipped  {run_id}: {exc.message}")
        rec = reconcile_payroll(db)
    print(f"\n{'run':<12}{'entry':<11}{'payroll employer cost':>24}{'ledger':>20}{'diff':>8}{'payroll net':>20}{'ledger':>20}{'diff':>8}  status")
    for r in rec["runs"]:
        f = lambda v: "-" if v is None else f"{v:,.2f}"
        print(f"{r['run_id']:<12}{r['entry_id'] or '-':<11}{f(r['payroll_employer_cost']):>24}{f(r['ledger_employer_cost']):>20}{f(r['cost_difference']):>8}"
              f"{f(r['payroll_net']):>20}{f(r['ledger_net']):>20}{f(r['net_difference']):>8}  {r['status']}")
    print(f"\n{rec['posted']} posted, {rec['not_posted']} not posted, largest monthly difference = {rec['largest_difference']:,.2f}")


if __name__ == "__main__":
    main()
