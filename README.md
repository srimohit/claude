<img src="assets/banner.svg" alt="Fetch, migrate, visualize and report" width="100%">

# Claude Code Data Pipeline

![Claude Code](https://img.shields.io/badge/Claude%20Code-D97757?style=flat-square&logo=claude&logoColor=white)
![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white)
![LangChain](https://img.shields.io/badge/LangChain-1C3C3C?style=flat-square&logo=langchain&logoColor=white)
![Parquet](https://img.shields.io/badge/Parquet-50ABF1?style=flat-square&logo=apacheparquet&logoColor=white)
![Airflow](https://img.shields.io/badge/Airflow-017CEE?style=flat-square&logo=apacheairflow&logoColor=white)
![uv](https://img.shields.io/badge/uv-5B2A86?style=flat-square&logo=uv&logoColor=white)

Two things live in this repository:

1. **`1_llm_call.ipynb`**: a short notebook that calls Claude through LangChain and shows what a
   plain LLM call cannot do (create files), which is where Claude Code comes in.
2. **A four-stage data pipeline** implemented as Claude Code skills under `.claude/skills/`:
   `fetchAPI`, `migrate` and `visualize`, plus `daily-report`, which summarises the whole run.

**The dashboard it builds** (sample retail data):

<img src="assets/dashboard.png" alt="Retail sales dashboard with net sales, daily trend, stores and refunds" width="100%">

## Setup

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync                      # creates .venv and installs the locked dependencies
cp .env.example .env         # then put your key in .env
```

`.env` holds `ANTHROPIC_API_KEY`. It is git-ignored; never commit it. Only `.env.example` is tracked.

## The notebook

Open `1_llm_call.ipynb` with the `.venv` kernel and run the cells top to bottom. The first code cell
loads `.env` with `python-dotenv` and fails fast if the key is missing.

## The data pipeline

```mermaid
flowchart LR
    gh[/"6 CSV datasets<br/>on GitHub"/] --> f["1. fetchAPI"]
    f -->|CSV| m["2. migrate"]
    m -->|Parquet| v["3. visualize"]
    m -->|Parquet| r["4. daily-report"]
    v --> d([HTML dashboard])
    f -.->|logs| r
    m -.->|logs| r
    r --> h([HTML report])
    classDef key fill:#F2B84B,stroke:#F2B84B,color:#10182B,font-weight:bold
    classDef warn stroke:#F2B84B,stroke-width:2px,stroke-dasharray:5 4
    class d,h key
```

<details>
<summary>See the daily report</summary>

<img src="assets/daily-report.png" alt="Daily data report with fetch and Parquet results" width="100%">

</details>

Run each script with the project interpreter and `-I` (isolated mode), from the repository root.
On Windows use `.venv\Scripts\python.exe` and backslashes.

| Stage | Command | What it does |
| --- | --- | --- |
| 1. fetchAPI | `.venv/bin/python -I .claude/skills/fetchAPI/scripts/fetch_api.py` | Downloads six CSV datasets concurrently into `fetchAPI/data/<timestamp>/` and logs to `fetchAPI/logs/<timestamp>/fetchAPI.log`. Exit code 1 if any download fails. |
| 2. migrate | `.venv/bin/python -I .claude/skills/migrate/scripts/convert_to_parquet.py` | Converts the newest fetched run to Parquet in `migrate/data/<timestamp>/`. Options: `--source`, `--dest`, `--compression {snappy,gzip,zstd,none}`. The source CSVs are never modified. |
| 3. visualize | `.venv/bin/python -I .claude/skills/visualize/scripts/build_dashboard.py` | Builds a self-contained interactive HTML sales dashboard from the newest Parquet run. Options: `--data-dir`, `--output`. Fails with a clear error if a fact row points at a missing dimension row. |
| 4. daily-report | `.venv/bin/python -I .claude/skills/daily-report/scripts/build_report.py` | Reads the fetch and migrate logs and the Parquet data, then writes an HTML report (status, row counts with trends, sales analysis, data-quality checks) to `daily-report/reports/<timestamp>/`. Options: `--no-notify`, `--open`. Exits 1 when the overall status is FAIL, so cron or CI can detect a failed load. |

Typical daily run: `fetchAPI`, then `migrate`, then `visualize`, then `daily-report`. Each stage picks up
the newest output of the stage before it. Inside Claude Code you can also ask for them by name (for
example "run the daily report"); each skill's `SKILL.md` describes its behaviour.

Generated data, logs, reports and the built dashboard are git-ignored.

## Project layout

```
.claude/
  claude.md          project standards (PEP 8, type hints, docstrings, ...)
  agents/            code_reviewer and orchestrator agents
  skills/
    _common/         pipeline_common.py: logging, run discovery and the log-line format
                     shared by the scripts (each inserts it on sys.path, since -I skips it)
    fetchAPI/ migrate/ visualize/ daily-report/   one folder per pipeline stage
1_llm_call.ipynb     LLM demo notebook
examples/            create_dataframe.py: the small pandas demo the notebook alludes to
pyproject.toml       dependencies and ruff/mypy settings (managed with uv; lock file is uv.lock)
```

The scripts talk to each other through the log files, so the log-line formats live in one
place (`_common/pipeline_common.py`) and are used by both the writers and the report parser.

## Development

```bash
.venv/bin/ruff format .claude/skills examples     # formatting (line length 100)
.venv/bin/ruff check .claude/skills examples      # lint
.venv/bin/mypy .claude/skills/_common .claude/skills/*/scripts/*.py examples
```

## Contributing

Follow the standards in [`.claude/claude.md`](.claude/claude.md): PEP 8, type hints, PEP 257
docstrings, `snake_case` names, and a clean notebook (no large stored outputs). Work on a branch, commit
with meaningful messages, and review code before opening a pull request.
