"""Show (and optionally post) the ledger entry for a payroll run, built from the payroll ENGINE (Task 9).

    python -m scripts.post_payroll PR-2025-04            # print the entry as a table and compare it with the ledger
    python -m scripts.post_payroll PR-2026-09 --post     # post it if it is not in the ledger yet
"""
from __future__ import annotations

import argparse
from decimal import Decimal

from sqlalchemy import select

from app.database import SessionLocal
from app.models import Account
from app.services.ledger import entry_lines
from app.services.payroll_posting import build_payroll_lines, compare_with_posted, post_payroll_run


def table(rows, names) -> None:
    print(f"{'#':>3}  {'account':<38} {'cost centre':<12} {'debit':>16} {'credit':>16}")
    td = tc = Decimal(0)
    for n, (code, cc, debit, credit) in enumerate(rows, start=1):
        print(f"{n:>3}  {code + ' ' + names.get(code, ''):<38} {cc or '':<12} {debit:>16,.2f} {credit:>16,.2f}")
        td, tc = td + debit, tc + credit
    print(f"{'':>3}  {'TOTAL':<38} {'':<12} {td:>16,.2f} {tc:>16,.2f}   {'balanced' if td == tc else 'NOT BALANCED'}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_id")
    parser.add_argument("--post", action="store_true")
    args = parser.parse_args()
    with SessionLocal() as db:
        names = {a.account_code: a.account_name for a in db.scalars(select(Account))}
        info = compare_with_posted(db, args.run_id)
        print(f"Payroll run {args.run_id}: engine would post {info['engine_lines']} lines")
        if info["posted"]:
            print(f"Already in the ledger as {info['entry_id']}. Engine entry equals the ledger entry: {info['matches_posted']}\n")
        elif args.post:
            entry = post_payroll_run(db, args.run_id, "SCRIPT")
            db.commit()
            print(f"Posted as {entry.entry_id}\n")
        else:
            print("Not posted yet (use --post to post it)\n")
        lines = build_payroll_lines(db, args.run_id)
        table([(l.account_code, l.cost_center, l.debit, l.credit) for l in lines], names)


if __name__ == "__main__":
    main()
