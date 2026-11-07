
## Ledger, payroll posting and invoices (Tasks 9 and 10)

**Phase 2 status:** Tasks 6 to 10 are done. The kit's checker passes 5 of 5 on the official ledger loaded into the database, and 5 of 5 again when the 18 payroll entries are posted by my code.

| Area | Endpoints |
|---|---|
| Ledger | `GET /accounts`, `GET /accounts/{code}/balance?on=2026-03-31`, `GET /ledger/trial-balance`, `POST /journal-entries`, `GET /journal-entries` and `/{id}`, `POST /journal-entries/{id}/reverse`. There is no edit and no delete. |
| Payroll to ledger (HR only) | `POST /payroll/runs/{run_id}/post`, `GET /payroll/ledger-reconciliation` |
| Invoices | `POST /invoices` (draft), `GET /invoices`, `GET /invoices/{id}`, `POST /invoices/{id}/send`, `POST /invoices/{id}/payments`, `POST /invoices/{id}/cancel`, `POST /invoices/mark-overdue` |
| Receivables | `GET /receivables`, `GET /receivables/{client_id}`, `GET /receivables/reconciliation` |

### Ledger rules (Task 9)

- Every entry has two or more lines; each line is a debit **or** a credit; total debits must equal total credits, or the entry is refused with the amounts and the difference.
- Amounts are `Decimal` with at most 2 decimals; nothing is rounded silently. Entries post only to active, non-heading accounts.
- A posted entry is never edited or deleted (the model refuses it, and the API has no edit or delete). To correct a mistake, **post a reversal**: a new entry with every debit and credit swapped, linked to the original. An entry can be reversed once, and a reversal cannot be reversed.
- Balance of an account on a date = all entries dated on or before it, on the side where the account normally grows (accumulated depreciation grows on the credit side).
- **Payroll posting:** `post_payroll_run` calculates a run with the payroll engine and posts one entry: employer cost debited to 5001 to 5005 by department, and 2100, 2110, 2120, 2130, 2140 and 1300 credited. A run cannot be posted twice.

### Invoice rules (Task 10)

- Status flow: DRAFT, SENT, PARTIALLY_PAID, PAID, OVERDUE, CANCELLED. A DRAFT or CANCELLED invoice never posts to the ledger.
- Sending debits Accounts Receivable (1100) and credits income and GST Output (2200); a payment debits Bank (1001) and credits Accounts Receivable. GST is 18% for domestic clients and 0% for export clients. Invoice amounts are whole rupees, as in all 743 official invoices.
- A sent invoice is cancelled by reversing its ledger entry. An invoice with receipts cannot be cancelled.

### Checks and evidence

```bash
python -m scripts.post_payroll --all              # posts the 18 runs from the engine and prints payroll against the ledger (check 2)
python -m scripts.show_entry JE-000001            # prints one journal entry as a table
python -m scripts.export_tables --out your_export # exports the tables for the kit's checker
python verify_ledgerforge.py checks --data your_export/   # from the kit's 04_Validation_Vault folder
```

- All 18 payroll runs post from the engine, equal the official entries line for line, and agree with payroll to 0.00 (`docs/evidence/task9_payroll_reconciliation.txt`).
- The kit's checker: 5 of 5 on the loaded official data and on a ledger with my payroll postings (`docs/evidence/verify_checks_*.txt`).
- A sample payroll journal entry printed as a table: `docs/evidence/task9_sample_payroll_entry.txt`.
- Check 3 on the official books: ledger 1100 = open invoices = 139,394,278.00.
