---
name: skills-pipeline-review-context
description: Structure and recurring issues of the fetchAPI -> migrate -> visualize / daily-report pipeline in the CLAUDECODE repo (review of 2026-12-12)
metadata:
  type: project
---

The data pipeline lives under `.claude/skills/`: `fetchAPI/scripts/fetch_api.py` downloads six CSVs, `migrate/scripts/convert_to_parquet.py` converts them, then `visualize/scripts/build_dashboard.py` (note capital S) and `daily-report/scripts/build_report.py` read the Parquet. Each step writes a timestamped run folder plus a log.

**Why:** Reviewed 2026-12-12. The repo has no commits yet; `.env` holds a real API key (now git-ignored; never read it).

**How to apply:**
- Scripts run with `python -I`, which does not add the script's folder to `sys.path`. Shared code lives in `.claude/skills/_common/pipeline_common.py`, and each script inserts that folder explicitly.
- Scripts talk through regexes over log lines. The format strings and regexes live together in `pipeline_common.py` (`*_FMT` / `*_RE`); change them as a pair.
- The dashboard palette size is read from `template.html`'s `--series-N` variables.
- The P0-P3 findings from the 2026-12-12 review were applied the same day. Re-verify before reporting anything from that list as open.
