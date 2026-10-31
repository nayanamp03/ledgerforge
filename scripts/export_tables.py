"""Export tables to CSV files with the same column names as the input files.

    python -m scripts.export_tables --out your_export
    python -m scripts.export_tables --out your_export --tables journal_entries journal_lines chart_of_accounts

The folder can then be given to the checker:  python verify_ledgerforge.py checks --data your_export/
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

from sqlalchemy import select

from app import models  # noqa: F401  (registers every table)
from app.database import Base, SessionLocal


def export(out_dir: Path, only: list[str] | None = None) -> dict[str, int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    with SessionLocal() as db:
        for table in Base.metadata.sorted_tables:
            if only and table.name not in only:
                continue
            with open(out_dir / f"{table.name}.csv", "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f, lineterminator="\n")
                writer.writerow([c.name for c in table.columns])
                n = 0
                for row in db.execute(select(table)):
                    writer.writerow(["" if v is None else v for v in row])  # NULL -> empty, like the input files
                    n += 1
            counts[table.name] = n
    return counts


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, help="folder to write the CSV files into")
    ap.add_argument("--tables", nargs="*", help="only these tables (default: all)")
    args = ap.parse_args()
    for name, n in export(Path(args.out), args.tables).items():
        print(f"{name:<24}{n:>9} rows")
