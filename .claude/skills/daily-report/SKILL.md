---
name: daily-report
description: Builds the daily data report for the fetchAPI -> migrate -> visualize pipeline and notifies the user on the desktop. The report covers fetch status, Parquet migration status, data volume per table with trend charts across runs, a sales analysis (net sales, returns, top products, stores) and data-quality checks. Use this skill whenever the user asks for a daily report, daily summary, status report, health check or "how did today's data load go", or wants to see data volume, row counts, trends or graphs of the fetched data, even if they don't say "report".
---

## Quick run
Do not write new report code. Run the bundled script from the project root:

```
.venv/bin/python -I .claude/skills/daily-report/scripts/build_report.py        # macOS/Linux
.venv\Scripts\python.exe -I .claude\skills\daily-report\scripts\build_report.py  # Windows
```

Optional flags: `--no-notify` (skip the desktop notification), `--open` (open the report in the browser). The script only reads existing pipeline output; it never fetches, converts or deletes anything. It writes one self-contained HTML file (inline SVG charts, works offline) to `.claude/skills/daily-report/reports/<YYYY-MM-DD_HH-MM-SS>/daily_report.html` and exits 0 whenever the report was written, even if the report itself says WARN or FAIL.

Afterwards, tell the user the report path, the overall status (OK / WARN / FAIL), each issue the script printed, and the net-sales headline. If the status is not OK, say what likely caused it and which skill to re-run (fetchAPI, then migrate).

## What the report contains
1. **Data fetch**: per-file success/failure and bytes, parsed from the newest `fetchAPI.log`.
2. **Migration**: per-table rows and CSV vs Parquet size, parsed from the newest `migrate.log`.
3. **Data volume**: rows and size per table with change versus the previous fetch run, plus line charts of total rows and total size across all fetch runs.
4. **Sales analysis**: from the migrated Parquet files — net sales, transactions, units, discounts, refunds and refund rate, daily net-sales chart, sales by store, top 5 products.
5. **Data quality**: duplicate `sales_id`, nulls (`promotion_sk` is allowed to be empty because it means "no promotion"), unknown product/store/date keys, returns without a sale, negative amounts.

The overall status is the worst finding: FAIL for failed fetches or migrations, missing data or an unreadable Parquet set; WARN for a fetch older than 26 hours, Parquet data older than the newest fetch, a row-count drop of more than 10% versus the previous run, or a failed quality check.

## Usage

### Step-1: Pick the python environment
Use the project's `.venv` (at `<project root>/.venv` on macOS/Linux). The script needs `pandas` and `pyarrow`, which are already in `pyproject.toml`. No plotting library is needed.

### Step-2: Make sure the pipeline has run
The report reflects whatever the other skills last produced. If the user wants a report on fresh data, run fetchAPI and migrate first, then this skill. A stale fetch is reported as a WARN rather than hidden.

### Step-3: Run the script and relay the result
Run the command above. The desktop notification (macOS only, via `osascript`) carries the status and net-sales headline; the full detail is in the HTML file.

## Scheduling
This skill runs on demand. To make it daily, schedule the commands fetchAPI -> migrate -> daily-report in that order with cron or launchd; the report script is safe to run unattended.
