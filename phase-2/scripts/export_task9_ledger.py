"""Export Task 9 ledger and validation data to CSV."""
import csv
from pathlib import Path

from app.database import SessionLocal
from app.models import (
    ChartOfAccount, JournalEntry, JournalLine,
    PayrollRun, PayrollItem, Employee,
)

EXPORT_DIR = Path("task9_export")


def write_csv(filename, columns, rows):
    path = EXPORT_DIR / filename
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(columns)
        writer.writerows(rows)
    print(f"Exported {len(rows)} rows: {path}")


def run():
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    with SessionLocal() as db:
        for filename, model in [
            ("chart_of_accounts.csv", ChartOfAccount),
            ("journal_lines.csv", JournalLine),
            ("payroll_runs.csv", PayrollRun),
            ("payroll_items.csv", PayrollItem),
            ("employees.csv", Employee),
        ]:
            columns = list(model.__table__.columns.keys())
            records = db.query(model).order_by(
                getattr(model, columns[0])
            ).all()
            rows = [
                [getattr(record, column) for column in columns]
                for record in records
            ]
            write_csv(filename, columns, rows)

        payroll_links = {
            run.journal_entry_id: run.run_id
            for run in db.query(PayrollRun).all()
            if run.journal_entry_id
        }

        columns = [
            "entry_id", "entry_date", "description", "status",
            "reversal_of_entry_id", "created_at", "source_type", "source_id",
        ]
        entries = db.query(JournalEntry).order_by(
            JournalEntry.entry_id
        ).all()

        rows = []
        for entry in entries:
            run_id = payroll_links.get(entry.entry_id)
            rows.append([
                entry.entry_id, entry.entry_date, entry.description,
                entry.status, entry.reversal_of_entry_id, entry.created_at,
                "PAYROLL_RUN" if run_id else "",
                run_id or "",
            ])

        write_csv("journal_entries.csv", columns, rows)

        print(
            "WARNING: invoices.csv cannot be exported because "
            "the database has no invoice table."
        )


if __name__ == "__main__":
    run()
