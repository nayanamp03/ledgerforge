"""Export tables from YOUR database to CSV files with the same names and columns as the course data (Task 9 and 10).

    python -m scripts.export_tables                 # writes to my_export/
    python -m scripts.export_tables --out my_export

Then run the course checks on your own data, from the 04_Validation_Vault folder of your kit:
    python verify_ledgerforge.py checks --data "C:\\path\\to\\ledgerforge\\my_export"
"""
from __future__ import annotations

import argparse
import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from app.database import SessionLocal
from app.models import (Account, Client, Employee, Invoice, InvoiceItem, InvoicePayment, JournalEntry, JournalLine, PayrollItem, PayrollRun)

TABLES = [(Account, "chart_of_accounts"), (JournalEntry, "journal_entries"), (JournalLine, "journal_lines"), (Client, "clients"),
          (Invoice, "invoices"), (InvoiceItem, "invoice_items"), (InvoicePayment, "invoice_payments"), (Employee, "employees"),
          (PayrollRun, "payroll_runs"), (PayrollItem, "payroll_items")]
OUR_OWN_COLUMNS = {"reverses_entry_id"}  # not in the course files


def cell(value):
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return f"{value:.2f}" if value == value.quantize(Decimal("0.01")) else str(value)
    if isinstance(value, date):
        return value.isoformat()
    return value


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="my_export")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with SessionLocal() as db:
        for model, name in TABLES:
            columns = [c.name for c in model.__table__.columns if c.name not in OUR_OWN_COLUMNS]
            with (out / f"{name}.csv").open("w", newline="", encoding="utf-8") as fh:
                writer = csv.writer(fh)
                writer.writerow(columns)
                count = 0
                for row in db.scalars(select(model)):
                    writer.writerow([cell(getattr(row, c)) for c in columns])
                    count += 1
            print(f"{name:<20}{count:>8} rows")
    print(f"Saved to {out.resolve()}")


if __name__ == "__main__":
    main()
