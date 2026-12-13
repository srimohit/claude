---
name: visualize
description: Visualizes the migrated Parquet data stored in the ".claude/skills/migrate/data/" directory and generates an interactive HTML sales dashboard. Use this skill when you want to create visual representations of your data for better insights and analysis.
--- 

## Quick run
Do not write new chart code. Run the bundled script from the project root:

```
.venv/bin/python -I .claude/skills/visualize/scripts/build_dashboard.py        # macOS/Linux
.venv\Scripts\python.exe -I .claude\skills\visualize\scripts\build_dashboard.py  # Windows
```

By default it uses the newest run in `.claude/skills/migrate/data/` (override with `--data-dir DIR`) and writes `.claude/skills/visualize/visualizations/dashboard.html` (override with `--output FILE`). It exits with code 1 if the data is missing or invalid. Afterwards, report the output file and the data run it used.

## Usage

### Step-1: Pick the python environment
Before you start, make sure to pick the python environment in which you want to run the code. You can run/install dependencies using my '.venv' environment which is located at "C:\ClaudeCode\.venv" on Windows, or at "<project root>/.venv" on macOS/Linux. The script needs `pandas` and `pyarrow`.

### Step-2: Run the Python Script To Visualize Data & Generate Visualizations
- You need to run the Python Script stored at ".claude/skills/visualize/scripts/build_dashboard.py". It embeds the data into ".claude/skills/visualize/visualizations/template.html" and saves the self-contained dashboard as ".claude/skills/visualize/visualizations/dashboard.html".
- The data must already be migrated to Parquet (run the migrate skill first).
