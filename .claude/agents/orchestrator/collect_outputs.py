"""Collect the newest output of every pipeline skill into one run folder.

Run from the project root after fetchAPI -> migrate -> visualize -> daily-report::

    .venv/bin/python -I .claude/agents/orchestrator/collect_outputs.py

Creates ``.claude/agents/orchestrator/runs/<YYYY-MM-DD_HH-MM-SS>/`` containing::

    fetchAPI/data/   fetchAPI/fetchAPI.log
    migrate/data/    migrate/migrate.log
    visualize/dashboard.html
    daily-report/daily_report.html
    manifest.json

The skills' own output folders are only read, never modified or deleted.
Exits with code 1 if any expected output is missing.
"""

from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILLS = PROJECT_ROOT / ".claude" / "skills"
RUNS_DIR = Path(__file__).resolve().parent / "runs"


def newest_subdir(parent: Path) -> Path | None:
    """Return the newest timestamp-named sub-folder of ``parent`` or None."""
    if not parent.is_dir():
        return None
    runs = sorted(p for p in parent.iterdir() if p.is_dir())
    return runs[-1] if runs else None


def newest_file(parent: Path, name: str) -> Path | None:
    """Return ``name`` inside the newest sub-folder of ``parent`` or None."""
    run = newest_subdir(parent)
    candidate = run / name if run else None
    return candidate if candidate and candidate.is_file() else None


def collect(run_dir: Path) -> tuple[dict[str, str], list[str]]:
    """Copy outputs into ``run_dir``; return (copied map, missing labels)."""
    dashboard = SKILLS / "visualize" / "visualizations" / "dashboard.html"
    sources: dict[str, tuple[Path | None, Path]] = {
        "fetchAPI data": (newest_subdir(SKILLS / "fetchAPI" / "data"), run_dir / "fetchAPI" / "data"),
        "fetchAPI log": (newest_file(SKILLS / "fetchAPI" / "logs", "fetchAPI.log"), run_dir / "fetchAPI" / "fetchAPI.log"),
        "migrate data": (newest_subdir(SKILLS / "migrate" / "data"), run_dir / "migrate" / "data"),
        "migrate log": (newest_file(SKILLS / "migrate" / "logs", "migrate.log"), run_dir / "migrate" / "migrate.log"),
        "visualize dashboard": (dashboard if dashboard.is_file() else None, run_dir / "visualize" / "dashboard.html"),
        "daily report": (
            newest_file(SKILLS / "daily-report" / "reports", "daily_report.html"),
            run_dir / "daily-report" / "daily_report.html",
        ),
    }
    copied: dict[str, str] = {}
    missing: list[str] = []
    for label, (src, dest) in sources.items():
        if src is None:
            missing.append(label)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dest)
        else:
            shutil.copy2(src, dest)
        copied[label] = str(src.relative_to(PROJECT_ROOT))
    return copied, missing


def main() -> int:
    """Create the run folder, copy outputs, write the manifest."""
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    run_dir = RUNS_DIR / stamp
    run_dir.mkdir(parents=True)
    copied, missing = collect(run_dir)
    manifest = {"run": stamp, "copied_from": copied, "missing": missing}
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    print(f"Run folder: {run_dir.relative_to(PROJECT_ROOT)}")
    for label, src in copied.items():
        print(f"  OK       {label}: {src}")
    for label in missing:
        print(f"  MISSING  {label}")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
