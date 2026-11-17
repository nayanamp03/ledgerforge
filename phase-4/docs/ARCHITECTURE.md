# Architecture

```mermaid
flowchart LR
  user([Browser / phone / curl]) -->|HTTPS| api
  subgraph Container setup
    api["API (FastAPI + Uvicorn)\n/api/v1, /health, /ui, /docs"]
    worker["Worker (Celery)\nbulk payroll job"]
    redis[("Redis\nmessage queue")]
    db[("PostgreSQL\nbusiness data + background_jobs")]
  end
  api -->|1 create job row| db
  api -->|2 enqueue job id| redis
  redis -->|3 deliver| worker
  worker -->|4 calculate, write progress| db
  user -->|5 poll GET /api/v1/jobs/id| api
  api -->|read progress| db
  api --> cache[(In-process report cache\nkeyed by ledger fingerprint)]
  subgraph Inside the API
    auth[JWT + roles ADMIN/HR/ACCOUNTANT/EMPLOYEE] --> routers[Routers]
    routers --> services[Services: payroll, ledger, invoices, tax, reports, exports]
  end
```

## Payroll to ledger

```mermaid
flowchart TD
  att[Attendance + leave] --> eng[Payroll engine]
  sal[Salary history] --> eng
  tax[Dated tax rules] --> eng
  eng --> run[Payroll run: process, approve, pay]
  run -->|posts once, idempotent| led[Immutable double-entry ledger]
  led --> rep[Trial balance, P&L, balance sheet, statutory reports]
  eng -.compare.-> official[(Official payroll rows)]
```

Key rules: the API never trusts the queue for state (progress lives in `background_jobs`); ledger entries are never edited, only reversed;
secrets come only from environment variables.
