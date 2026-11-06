# Ledger rules (Tasks 9 and 10), in plain words

## Debit and credit, for a friend
Money always moves **from somewhere to somewhere**. A double-entry ledger writes down both halves of every move, in two columns:
the **left column (debit)** and the **right column (credit)**. The rule of the book: **for every entry, the left total equals the right total.**
If they differ, something was written down wrongly, so the ledger refuses the entry.

* Customer pays 11,800: **debit** the bank (the bank has more), **credit** receivables (the customer owes less).
* Accounts that are *things we have or spent* (assets, expenses) grow on the **debit** side.
* Accounts that are *things we owe or earned* (liabilities, equity, income) grow on the **credit** side.
* The accounting equation always holds: **assets = liabilities + equity + (income - expenses)**. The test suite checks it at every month end.

## The rules this ledger enforces
1. An entry has at least 2 lines; each line is EITHER a debit OR a credit, never both, never zero or negative; amounts have at most 2 decimals.
2. Total debits equal total credits, or nothing is posted (`Entry does not balance: debits 1,000.00 but credits 900.00 ... Nothing was posted.`).
3. Only active, non-group accounts can be posted to (the group accounts 1000, 2000 ... only add up their sub-accounts).
4. Business events (a payroll run, an invoice, a payment) are posted **once**. A second attempt is refused with 409.
5. **A posted entry is read-only.** It cannot be edited or deleted: the model refuses it, and the API answers `PATCH`, `PUT` and `DELETE` with 409.

## "Your ledger must refuse an edit to a posted entry. What do you offer instead?"  (Task 9)
**Rule: a mistake is never erased. It is corrected by a reversal, then a new correct entry.**
`POST /ledger/entries/{entry_id}/reverse` posts the mirror image of the entry (every debit becomes a credit and the other way round),
linked to the original (`reverses_entry_id`) with a written reason. Then the correct entry is posted as usual.
An entry can be reversed once, and a reversal itself cannot be reversed (post a new correct entry instead).
Why: auditors and tax officers must be able to see everything that was ever written and why it was changed.

## "What happens to the ledger if a sent invoice is later cancelled?"  (Task 10)
| Invoice state | What cancelling does |
|---|---|
| DRAFT | Status becomes CANCELLED. It was never posted, so the ledger is untouched. |
| SENT or OVERDUE, no payment | A **reversal** of the invoice entry is posted (receivable, income and GST all go back), the original stays visible, and the invoice becomes CANCELLED with nothing owed. |
| Any payment received, or PAID | Refused (409). Money has already moved; it needs a credit note or a refund (a later task). |
| Part of the 1 April 2025 opening balance | Refused (409): it has no entry of its own to reverse. |

## Posting rules
| Event | Debit | Credit |
|---|---|---|
| Payroll run (per department as cost centre) | 5001 Salaries, 5002 Overtime, 5003 Bonus, 5004 Employer PF, 5005 Employer ESI | 2100 Net salaries, 2110 PF, 2120 ESI, 2130 TDS, 2140 Professional tax, 1300 Advances recovered |
| Invoice sent | 1100 Accounts receivable (total) | income account (subtotal) and 2200 GST output (GST, domestic clients only) |
| Payment received | 1001 Bank | 1100 Accounts receivable |
| DRAFT or CANCELLED invoice | nothing | nothing |

The payroll posting is built from the payroll **engine**, not copied from the books: for all 18 runs it equals the official entry line by line
(a test removes one run from the ledger, posts it again from the engine and compares).

## Checks
`python -m scripts.export_tables` then `python verify_ledgerforge.py checks --data my_export` gives **5/5** on this project's own data.
Check 1 (every entry balances) is the Task 9 check; check 3 (receivable equals open invoices) is the Task 10 check.

## Known limits (honest list)
* Posted entries are protected by the application. In production the database itself should also forbid changes (permissions or triggers);
  the data loader rebuilds the ledger with bulk statements, so triggers were not added here.
* Half of the story of a cancelled, already-paid invoice (credit notes and refunds) is not built.
* `payroll_runs.journal_entry_id` is a plain text link, not yet a database foreign key.
* Login is the header stand-in from Task 8 (roles ACCOUNTANT and ADMIN open the books); real login arrives in Task 13.
