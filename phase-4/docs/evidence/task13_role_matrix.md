
# Task 13 — Role Permission Matrix

## Roles

- ADMIN: Full administrative access.
- HR: Employee management, payroll administration and leave approvals.
- ACCOUNTANT: Finance, ledger, invoices and expenses.
- EMPLOYEE: Access to personal employee information and payslips only.

## Route Permissions

| Module | Endpoint / Operation | Authorized roles |
|---|---|---|
| Authentication | POST /auth/login | Public |
| Departments | All department endpoints | HR, ACCOUNTANT, ADMIN |
| Employees | List, create, update, delete, team | HR, ADMIN |
| Employees | Read individual employee | HR, ADMIN, employee accessing own record |
| Attendance | Read attendance and summaries | HR, ADMIN, employee accessing own data |
| Salary | Read salary information | HR, ADMIN, employee accessing own data |
| Salary | Create salary revisions | HR, ADMIN |
| Leave | Apply for leave | Authenticated; employees for themselves |
| Leave | Read requests and balances | HR, ADMIN, employee accessing own data |
| Leave | Approve or reject requests | HR, ADMIN |
| Payroll | Payroll runs and payroll summaries | HR, ADMIN |
| Payslips | Read payslip and PDF | HR, ADMIN, employee accessing own payslip |
| Ledger | Accounts, entries, balances, trial balance | ACCOUNTANT, ADMIN |
| Ledger | Payroll preview and posting | ACCOUNTANT, ADMIN |
| Invoices | All invoice and receivables endpoints | ACCOUNTANT, ADMIN |
| Expenses | All expense and vendor endpoints | ACCOUNTANT, ADMIN |
| Payroll workflow | Process and approve payroll | HR, ADMIN |
| Payroll workflow | Pay and reverse payroll | ACCOUNTANT, ADMIN |

## Security Decisions

1. Passwords are stored as bcrypt hashes.
2. Access tokens expire after 30 minutes.
3. The JWT secret is loaded from the environment.
4. User activity is checked against the database on every authenticated request.
5. Deactivating a user invalidates their existing token.
6. Employees cannot access another employee's payslip or personal data.
7. Authorization is enforced by the backend, not by frontend visibility.
