# LedgerForge: payroll, accounting and employee data engine

Aura Workforce, Python track. One project built in phases for a fictional client, Zenith Nova Technologies (745 employees). All data is fictional.

| Folder | Phase | Tasks | What it adds |
|---|---|---|---|
| `phase-1/` | Foundation | 1 to 5 | Setup, database model and migrations, one-command loader, employee API, salary history |
| `phase-2/` | Core development | 6 to 10 | Attendance and leave, payroll engine, payslip PDF, double-entry ledger, invoices |
| `phase-3/` | Connected system | 11 to 15 | Vendor bills, payroll posting for all months, logins and roles, tax rules and reports, financial statements |
| `phase-4/` | Product | 16 to 20 | Background payroll job, `/api/v1`, Docker Compose, CI, health and logs, exports, backup, web UI, docs. See `phase-4/README.md` |

## How the phases connect
It is one application. Each folder is a complete, runnable copy of the project at the end of that phase, so phase-2 contains everything from phase-1 and phase-3 contains everything from phase-2. The latest and most complete version is the highest phase folder.

## Run the latest version
    cd phase-4
    python -m venv .venv
    .venv\Scripts\Activate.ps1
    python -m pip install -r requirements-dev.txt
    Copy-Item .env.example .env      (set SECRET_KEY, DATABASE_URL=sqlite:///./ledgerforge.db and CELERY_ALWAYS_EAGER=true in .env; never commit .env)
    python -m scripts.bootstrap      (migrates and loads the data)
    pytest
    uvicorn app.main:app --reload    (open http://127.0.0.1:8000/docs and /ui)

Or with Docker: see phase-4/README.md (cp .env.example .env, then docker compose up --build).

Each phase folder has its own README, tests and evidence (test output, checker output, design notes).

