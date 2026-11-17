# Backup and restore (Task 18)

```bash
# 1. back up whatever DATABASE_URL points at
python -m scripts.backup backup --out backups/

# 2. create a FRESH empty database, then restore into it and compare row counts table by table
createdb -h HOST -U USER ledgerforge_restore
python -m scripts.backup verify backups/ledgerforge_YYYYMMDD_HHMMSS.dump \
       --target-url postgresql://USER:PASSWORD@HOST:5432/ledgerforge_restore
```

* PostgreSQL uses `pg_dump -Fc` / `pg_restore` (install `postgresql-client`). SQLite uses its online-backup API.
* The script refuses to restore over the database in `DATABASE_URL`.
* Passwords travel in `PGPASSWORD`, never on the command line or in logs.
* **Proof** (PostgreSQL 16, 32 tables): `docs/evidence/backup_restore_postgres.txt`: every table has identical row counts.
* A backup you have never restored is only a hope: put the `verify` command in a monthly calendar reminder.
* Hosted databases usually have their own automatic backups; keep this script as the one you control and have tested.
