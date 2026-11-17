# Deploy to the internet (Task 17)

Safe order: **tag, create database, deploy from the tag, migrate and load, smoke test, UI check, export and verify.**

## 0. Settings are environment variables, never code

| Variable | Value |
|---|---|
| `DATABASE_URL` | the hosted PostgreSQL connection string (`postgres://...` works: it is converted automatically) |
| `SECRET_KEY` | new random value for production: `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `ENVIRONMENT` | `production` (or `staging`) |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | the first ADMIN login (12+ characters) |
| `DEMO_USER_PASSWORD` | optional, staging/demo only |
| `CELERY_ALWAYS_EAGER` | `true` if you have no worker/Redis; otherwise `CELERY_BROKER_URL=redis://...` and run a worker |
| `LOG_LEVEL` | `INFO` |

## 1. Hosted database
Create a PostgreSQL database at your host and copy its connection string into the host's environment settings, never into a file in git.

## 2. Deploy from the tag
Connect the GitHub repository, choose **Docker** as the runtime, set the Dockerfile path to `phase-4/Dockerfile` and the root directory to `phase-4`,
deploy the ref `v1.0.0-rc1`. The container start-up runs migrations, loads the seed data into an **empty** database only, and creates the admin login
(`RUN_BOOTSTRAP=1`). Set the health check path to `/health`.

## 3. Migrations and loader on the live database
Done by step 2 on first start. To do it by hand from your laptop:
```bash
DATABASE_URL='postgres://...' SECRET_KEY=x ADMIN_PASSWORD='...' python -m scripts.bootstrap
```

## 4. Smoke test the live address
```bash
python smoke_test.py --base-url https://YOUR-APP --email ADMIN_EMAIL --password 'ADMIN_PASSWORD'
# add --skip-job if you run without a worker AND without CELERY_ALWAYS_EAGER
```

## 5. Phone check
Open `https://YOUR-APP/docs` and `https://YOUR-APP/ui` on your phone. Log in, press **Run payroll**, wait for the green message, then open a payslip.

## 6. Verify the live data
```bash
DATABASE_URL='postgres://...' SECRET_KEY=x python -m scripts.final_audit --out live_export \
   --base-url https://YOUR-APP --email ADMIN_EMAIL --password 'ADMIN_PASSWORD'
```

## If it fails
Read the JSON logs on the host (`level`, `message`, `exception`, `request_id`). Most first-deploy failures: wrong `DATABASE_URL`, missing `SECRET_KEY`, health check path not `/health`, first request slow because a free instance was asleep.
