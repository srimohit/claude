---
name: migrate
description: Migrates the fetched data stored in the ".claude/skills/fetchAPI/data/" directory to a new location. Use when you want to move your data to a different directory. 
--- 

## Quick run
Do not write new conversion code. Run the bundled script from the project root:

```
.venv/bin/python -I .claude/skills/migrate/scripts/convert_to_parquet.py        # macOS/Linux
.venv\Scripts\python.exe -I .claude\skills\migrate\scripts\convert_to_parquet.py  # Windows
```

By default it converts the newest run in `.claude/skills/fetchAPI/data/` and writes Parquet files to `.claude/skills/migrate/data/<same timestamp>/`. Optional flags: `--source DIR`, `--dest DIR`, `--compression {snappy,gzip,zstd,none}`. The source CSVs are left untouched. It exits with code 1 if any file fails. Afterwards, report the output directory, the log file, and the number of successes and failures.

## Usage

### Step-1: Pick the python environment
Before you start, make sure to pick the python environment in which you want to run the code. You can run/install dependencies using my '.venv' environment which is located at "C:\CLAUDECODE\.venv" on Windows, or at "<project root>/.venv" on macOS/Linux. The script needs `pandas` and `pyarrow`.

### Step-2: Run the Python Script To Migrate Data
- You need to run the Python Script stored at ".claude/skills/migrate/scripts/convert_to_parquet.py".
- It converts each CSV file to Parquet and logs the result to ".claude/skills/migrate/logs/<YYYY-MM-DD_HH-MM-SS>/migrate.log".
