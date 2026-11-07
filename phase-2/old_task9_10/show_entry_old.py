"""Print one journal entry as a table (evidence for the report).

    python -m scripts.show_entry JE-000123
"""
from __future__ import annotations

import sys

from sqlalchemy import select

from app.database import SessionLocal
from app.models import ChartAccount, JournalEntry
from app.services.ledger import lines_of


def render(entry_id: str) -> str:
    with SessionLocal() as db:
        e = db.get(JournalEntry, entry_id)
        if e is None:
            return f"{entry_id} not found"
        names = {a.account_code: a.account_name for a in db.scalars(select(ChartAccount))}
        out = [
            f"{e.entry_id}  {e.entry_date}  period {e.posting_period}  FY {e.financial_year}  [{e.status}]",
            f"{e.source_type} / {e.source_id}   {e.description}",
        ]
        if e.reversal_of_source_id:
            out.append(f"Reverses: {e.reversal_of_source_id}")
        out.append("")
        out.append(f"{'No':>3}  {'Account':<34}{'Debit':>16}{'Credit':>16}  Cost centre")
        out.append("-" * 80)
        for l in lines_of(db, entry_id):
            label = f"{l.account_code} {names[l.account_code]}"
            out.append(f"{l.line_no:>3}  {label:<34}{(f'{l.debit:,.2f}' if l.debit else ''):>16}{(f'{l.credit:,.2f}' if l.credit else ''):>16}  {l.cost_center_department_id or ''}")
        out.append("-" * 80)
        out.append(f"{'':>3}  {'Total':<34}{e.total_debit:>16,.2f}{e.total_credit:>16,.2f}")
        out.append("Balanced: " + ("yes" if e.total_debit == e.total_credit else "NO"))
        return "\n".join(out)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(render(sys.argv[1]))
