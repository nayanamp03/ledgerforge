"""Task 15 evidence: your three reports next to the course tool's official figures.

    python -m scripts.task15_evidence                       # compares with an export of YOUR ledger (no official kit needed)
    python -m scripts.task15_evidence --official "C:\\path\\to\\03_Data\\csv"   # compares with the OFFICIAL course CSV files

Writes docs/evidence/task15_summary_vs_mine.txt, docs/evidence/task15_trial_balance.csv and docs/evidence/task15_reports.html.
"""
from __future__ import annotations

import argparse
import html
import io
import sys
from contextlib import redirect_stdout
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--official", help="folder with the official CSV files (default: an export of your own database)")
    ap.add_argument("--out", default=str(ROOT / "docs" / "evidence"))
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    import pandas as pd

    import verify_ledgerforge as v
    from app.database import SessionLocal
    from app.services import financial_reports as fr

    if args.official:
        data = args.official
        source = f"OFFICIAL files in {data}"
    else:
        from scripts import export_tables

        data = str(ROOT / "my_export")
        sys.argv = ["export_tables", "--out", data]
        with redirect_stdout(io.StringIO()):
            export_tables.main()
        source = f"an export of your own database ({data})"

    buf = io.StringIO()
    ok = True
    with redirect_stdout(buf), SessionLocal() as db:
        tb, pl, bs = fr.trial_balance(db), fr.profit_and_loss(db), fr.balance_sheet(db)
        (out / "task15_trial_balance.csv").write_text(fr.trial_balance_csv(tb))
        print(f"TASK 15 EVIDENCE   (official figures taken from {source})\n")
        print("=== python verify_ledgerforge.py summary ===")
        v.summary(data)
        jl, coa = v.rd(data, "journal_lines"), v.rd(data, "chart_of_accounts")
        g = jl.merge(coa[["account_code", "account_type"]], on="account_code").assign(net=lambda d: d.credit - d.debit).groupby("account_type").net.sum()
        off = {"Revenue": Decimal(str(round(g["INCOME"], 2))), "Expenses": Decimal(str(round(-g["EXPENSE"], 2)))}
        off["Profit"] = off["Revenue"] - off["Expenses"]
        print("\n=== my own reports ===")
        mine = {"Revenue": pl["total_income"], "Expenses": pl["total_expenses"], "Profit": pl["net_profit"]}
        print(f"{'':10}{'official':>20}{'mine':>20}{'difference':>14}")
        for k in ("Revenue", "Expenses", "Profit"):
            d = mine[k] - off[k]
            ok &= d == 0
            print(f"{k:<10}{off[k]:>20,.2f}{mine[k]:>20,.2f}{d:>14,.2f}")
        print("\n=== python verify_ledgerforge.py trial-balance task15_trial_balance.csv ===")
        res = v.tb(str(out / "task15_trial_balance.csv"), data)
        ok &= bool(res)
        print(f"Trial balance: debits {tb['total_debit']:,.2f}  credits {tb['total_credit']:,.2f}  balanced: {tb['balanced']}  ({len(tb['rows'])} accounts)")
        print(f"Journal lines posted to group accounts (must be 0): {tb['lines_on_group_accounts']}")
        print("\n=== balance sheet ===")
        print(f"Assets                               {bs['total_assets']:>20,.2f}")
        print(f"Liabilities                          {bs['total_liabilities']:>20,.2f}")
        print(f"Equity accounts                      {bs['equity_accounts']:>20,.2f}")
        print(f"Profit of earlier years (not closed) {bs['earlier_years_profit']:>20,.2f}")
        print(f"Profit of the current year           {bs['current_profit']:>20,.2f}")
        print(f"Liabilities + equity + profit        {bs['total_liabilities_and_equity']:>20,.2f}")
        print(f"Difference (must be 0.00)            {bs['difference']:>20,.2f}   balanced: {bs['balanced']}")
        ok &= bs["balanced"] and tb["balanced"]
        print(f"\nALL CHECKS PASSED: {ok}")
        (out / "task15_reports.html").write_text(render_html(tb, pl, bs), encoding="utf-8")
    text = buf.getvalue()
    print(text)
    (out / "task15_summary_vs_mine.txt").write_text(text, encoding="utf-8")
    return 0 if ok else 1


def render_html(tb, pl, bs) -> str:
    from app.services.financial_reports import flatten

    def money(x):
        return f"{x:,.2f}"

    def tree(nodes):
        rows = ""
        for depth, n in flatten(nodes):
            cls = "grp" if n["is_group"] else ""
            rows += f"<tr class='{cls}'><td style='padding-left:{12 + depth * 18}px'>{n['account_code']} {html.escape(n['account_name'])}</td><td class='n'>{money(n['amount'])}</td></tr>"
        return rows

    tbrows = "".join(f"<tr><td>{r['account_code']}</td><td>{html.escape(r['account_name'])}</td><td class='n'>{money(r['debit'])}</td><td class='n'>{money(r['credit'])}</td></tr>" for r in tb["rows"])
    return f"""<!doctype html><meta charset=utf-8><title>LedgerForge reports</title>
<style>body{{font:14px system-ui,sans-serif;margin:24px;color:#1a1a1a;max-width:1100px}}h1{{font-size:20px}}h2{{font-size:16px;margin:28px 0 6px}}
table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #ddd;padding:4px 8px;text-align:left}}.n{{text-align:right;font-variant-numeric:tabular-nums}}
.grp td{{font-weight:600;background:#f3f4f6}}tfoot td,.tot td{{font-weight:700;border-top:2px solid #333}}.ok{{color:#0a7d33;font-weight:700}}.cols{{display:grid;grid-template-columns:1fr 1fr;gap:24px}}</style>
<h1>LedgerForge: the three core reports</h1>
<h2>1. Trial balance (all dates)</h2><table><tr><th>Code</th><th>Account</th><th class=n>Debit</th><th class=n>Credit</th></tr>{tbrows}
<tfoot><tr><td></td><td>Total ({'balanced' if tb['balanced'] else 'NOT BALANCED'})</td><td class=n>{money(tb['total_debit'])}</td><td class=n>{money(tb['total_credit'])}</td></tr></tfoot></table>
<h2>2. Profit and loss (all dates)</h2><table>{tree(pl['income'])}<tr class=tot><td>Total income</td><td class=n>{money(pl['total_income'])}</td></tr>{tree(pl['expenses'])}
<tr class=tot><td>Total expenses</td><td class=n>{money(pl['total_expenses'])}</td></tr><tr class=tot><td>Net profit</td><td class=n>{money(pl['net_profit'])}</td></tr></table>
<h2>3. Balance sheet (as of the latest entry)</h2><div class=cols><table><tr><th colspan=2>Assets</th></tr>{tree(bs['assets'])}<tr class=tot><td>Total assets</td><td class=n>{money(bs['total_assets'])}</td></tr></table>
<table><tr><th colspan=2>Liabilities</th></tr>{tree(bs['liabilities'])}<tr class=tot><td>Total liabilities</td><td class=n>{money(bs['total_liabilities'])}</td></tr>
<tr><th colspan=2>Equity</th></tr>{tree(bs['equity'])}<tr><td>Profit of earlier years (not yet closed)</td><td class=n>{money(bs['earlier_years_profit'])}</td></tr>
<tr><td>Profit of the current year</td><td class=n>{money(bs['current_profit'])}</td></tr><tr class=tot><td>Total equity</td><td class=n>{money(bs['total_equity'])}</td></tr>
<tr class=tot><td>Liabilities + equity</td><td class=n>{money(bs['total_liabilities_and_equity'])}</td></tr></table></div>
<p class=ok>Assets - (liabilities + equity) = {money(bs['difference'])}: {'balanced' if bs['balanced'] else 'NOT balanced'}</p>"""


if __name__ == "__main__":
    raise SystemExit(main())
