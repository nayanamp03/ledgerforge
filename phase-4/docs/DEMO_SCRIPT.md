# 5-minute demo script

| Time | Show | Say |
|---|---|---|
| 0:00 | Problem in one sentence | "A payroll and accounting backend where the payroll maths and the books always agree." |
| 0:30 | `/docs` on the live URL, open one endpoint with its example | "Every endpoint has a real example; everything is under /api/v1." |
| 1:15 | `/ui` on your phone: log in, Run payroll, watch the progress bar | "18 months run as a background job; the page polls the progress endpoint." |
| 2:15 | Open a payslip (and the PDF) | "Each figure traces to the calculation steps." |
| 3:00 | Terminal: `python -m scripts.final_audit` output | "Five official checks and 7,340 of 7,340 payroll rows match." |
| 3:45 | `docker compose ps`, the CI run, the backup restore output | "Anyone can start it with one command; CI runs on every push; I restored a backup into a fresh database." |
| 4:30 | Honest limits (from RELEASE_NOTES) and the one thing you would rebuild | your own words |
