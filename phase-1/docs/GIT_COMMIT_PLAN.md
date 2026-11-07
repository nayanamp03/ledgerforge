# Git plan: show your work task by task

Graders look at your commit history ("clean Git history" is part of the engineering score), so do not push everything in one commit.

## Task 1 (do this for real, with the ORIGINAL starter from your kit)
```bash
# in a new folder `ledgerforge`: copy the contents of 05_Starter_Project, then
git init && git branch -M main
git add . && git commit -m "LF-01: add starter project"
git remote add origin https://github.com/<you>/ledgerforge.git && git push -u origin main
# make the venv, install, seed, run, pytest (see README), then add your README
git add README.md && git commit -m "LF-01: README with 10-step run guide" && git push
git tag v0.0.1 && git push --tags
```

## Tasks 2 to 5 (add the files from this package group by group)
One branch per task, merge into `main` when the task is done.

| Task | Branch | Files | Commit message |
|---|---|---|---|
| 2 | `lf-02-employee-model` | `app/models.py` (Department, Role, Employee, EmployeeAssignment part), `app/database.py`, `app/config.py`, `alembic.ini`, `alembic/`, `docs/er-diagram.*`, `tests/test_migrations.py` | `LF-02: org data model, Alembic migration, ER diagram` |
| 3 | `lf-03-seeder` | `scripts/seed.py`, `scripts/seed_example.py`, `data/`, `tests/conftest.py`, `tests/test_seed.py`, `pytest.ini` | `LF-03: one-command idempotent loader with count checks` |
| 4 | `lf-04-employee-api` | `app/errors.py`, `app/schemas.py`, `app/services/employees.py`, `app/routers/employees.py`, `app/routers/departments.py`, `app/main.py`, `tests/test_employees.py`, `tests/test_departments.py` | `LF-04: employee and team API with tests` |
| 5 | `lf-05-salary` | salary models in `app/models.py`, `alembic/versions/0002_*`, `app/services/salary.py`, `app/routers/salary.py`, `tests/test_salary.py`, `docs/design-notes.md` | `LF-05: effective-dated salary structure and revisions` |

Because the package holds the finished Phase 1 code, a commit in the middle may not run on its own
(for example `app/models.py` already has the salary tables). That is fine for history. What must be true is
that the final commit passes `pytest`, and that you can explain every file.

Merge each branch:
```bash
git checkout main && git merge --no-ff lf-02-employee-model -m "Merge LF-02" && git push
```

## Finish Phase 1
```bash
pytest                       # all green
git tag phase-1 && git push --tags
```
GitHub: Settings, Collaborators, Add people, enter `fobesitech`. Check that it shows as added.
