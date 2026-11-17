# Release candidate v1.0.0-rc1

## What a new person does

```bash
git clone https://github.com/nayanamp03/ledgerforge.git
cd ledgerforge
git checkout v1.0.0-rc1
cd phase-4
cp .env.example .env        # fill SECRET_KEY, POSTGRES_PASSWORD, ADMIN_PASSWORD
docker compose up --build   # then open http://localhost:8000/docs
```

## What you do to cut the tag (once all tests pass and CI is green)

```bash
git add -A && git commit -m "Phase 4: background jobs, /api/v1, Docker, CI, exports, docs"
git push origin main
git tag -a v1.0.0-rc1 -m "Release candidate 1"
git push origin v1.0.0-rc1
```

## Clean-folder test (do this yourself and keep a screenshot of `docker compose ps`)

```bash
cd $(mktemp -d) && git clone https://github.com/nayanamp03/ledgerforge.git && cd ledgerforge/phase-4
cp .env.example .env && nano .env && docker compose up --build -d
docker compose ps                       # screenshot: db, redis, api, worker all "healthy"/"running"
python smoke_test.py --base-url http://localhost:8000 --email ADMIN_EMAIL --password ADMIN_PASSWORD
```

## Checklist status

| Item | Status |
|---|---|
| `docker compose up` starts a working, seeded API | **Written, NOT yet run by me (no Docker in my sandbox).** The same start-up path (bootstrap, uvicorn, worker logic) ran on PostgreSQL 16 and passed the smoke test. You must run the clean-folder test above. |
| 30 or more tests pass | yes, see `docs/evidence/pytest_coverage.txt` |
| No secret exists inside the image | enforced by `.dockerignore`, no blanket `COPY`, tests, and a CI check; verify with `docker run --rm --entrypoint sh IMAGE -c 'ls -a /app'` |
| The queue handles the bulk run | Celery + Redis in compose; in tests and smoke runs jobs ran in eager mode, so **the Redis path itself is untested here**: verify with example 7 in the README on your machine |
