# Hosting comparison (Task 17)

Prices and limits change often. **Render's row is checked against Render's own free-tier documentation (Nov 2026).
The other rows are from my general knowledge and are NOT freshly verified: open each provider's pricing page and fix the
cells before you share this table with your team.**

| | Render (web + Postgres) | Neon (Postgres only) | Supabase (Postgres only) | A small VPS + Docker Compose |
|---|---|---|---|---|
| Sleeping behaviour | Free web service sleeps after 15 min idle, ~1 min to wake | Database scales to zero when idle and wakes in about a second (verify) | Free projects pause after a period of inactivity (verify) | Never sleeps |
| Database limits | Free Postgres: 1 GB, **expires after 30 days** (14-day grace, then deleted), no backups | Free plan has a small storage cap (verify) | Free plan has a small storage cap (verify) | Whatever the disk holds |
| Storage for files | Ephemeral disk on free plan (SQLite file would be lost: use Postgres) | n/a | n/a | Persistent disk |
| Background worker / Redis | Worker is a paid service; Key Value (Redis) has a free instance | n/a | n/a | Whole compose file runs as is |
| Price per month | Free to start; paid web from about $7, paid Postgres extra | Free to start | Free to start | A few dollars to ~10 depending on provider (verify) |
| Effort | Lowest: connect GitHub, set env vars | Needs a separate host for the API | Needs a separate host for the API | Highest: you maintain the server |

## Decision (edit with your own reasoning)

* **To start / demo:** Render free web service for the API **+ a separate free Postgres that does not expire** (Neon or Supabase), because Render's own free database is deleted after 30 days, and it has no backups.
* **Background job on a free plan:** run with `CELERY_ALWAYS_EAGER=true`. The job then runs inside the request (about 3 seconds for 18 months), so it is *not* truly in the background. Acceptable for a demo; documented as a known limit.
* **If real users depend on it:** pay for the small web instance (no sleeping) and a paid database with backups, add the worker and a Redis (`CELERY_BROKER_URL`). Cost of failure is the deciding rule: a sleeping API or an expired database would hurt real payroll users far more than a few dollars a month.
