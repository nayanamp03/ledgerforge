# Automatic test run on every push (Task 16, "think for yourself")

File: `.github/workflows/ci.yml` (repository root; every job runs inside `phase-4/`). It starts on every push and pull request.

| Job | What it does | What it protects |
|---|---|---|
| **tests** | installs dependencies, runs every test with coverage, fails below 85 % (measured 96 %) | a change that breaks payroll maths, ledger rules or security cannot be merged without someone seeing red |
| **postgres-smoke** | starts a real PostgreSQL, migrates, seeds, starts the API, runs `smoke_test.py` | problems tests on SQLite cannot see: driver, SQL differences, migrations, start-up |
| **docker** | builds the image, proves there is no `.env` or database file inside, validates the compose file, greps the repo for secret-looking strings | a secret leaking into an image or into git |

What it does **not** protect: wrong business rules nobody wrote a test for, and the live site itself (that is the smoke test's job after a deploy).
Suggested next step: on GitHub, turn on branch protection so `main` only accepts changes whose CI is green.
