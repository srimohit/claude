"""Helpers shared by the fetchAPI, migrate, visualize and daily-report scripts.

The scripts run under ``python -I`` (isolated mode), which does not put the script's
own folder on ``sys.path``. Each script therefore inserts this directory explicitly
before importing from here::

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
    from pipeline_common import ...  # noqa: E402

This module also holds the log-line contract. ``fetch_api.py`` and
``convert_to_parquet.py`` write their results with the ``*_FMT`` strings below, and
``build_report.py`` reads them back with the matching ``*_RE`` patterns, so changing a
format in one place changes both sides.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Final

TIMESTAMP_FORMAT: Final[str] = "%Y-%m-%d_%H-%M-%S"
LOG_FORMAT: Final[str] = "%(asctime)s | %(levelname)s | %(message)s"

# --------------------------------------------------------------------------- #
# Log-line contract (writers use *_FMT with %-style args, the report uses *_RE)
# --------------------------------------------------------------------------- #
# fetchAPI.log: url, HTTP status, byte count, saved path.
FETCH_OK_FMT: Final[str] = "SUCCESS %s | HTTP %s | %d bytes -> %s"
FETCH_OK_RE: Final[re.Pattern[str]] = re.compile(r"SUCCESS (\S+) \| HTTP (\d+) \| (\d+) bytes")
# migrate.log: file name, rows, columns, CSV bytes, Parquet bytes, target path.
MIGRATE_OK_FMT: Final[str] = "SUCCESS %s | %d rows x %d cols | %d -> %d bytes -> %s"
MIGRATE_OK_RE: Final[re.Pattern[str]] = re.compile(
    r"SUCCESS (\S+) \| (\d+) rows x (\d+) cols \| (\d+) -> (\d+) bytes"
)
# Both logs: the first field must contain no spaces (a URL or a bare file name).
FAIL_FMT: Final[str] = "FAILED %s | %s"
FAIL_RE: Final[re.Pattern[str]] = re.compile(r"FAILED (\S+) \| (.+)")


def setup_logging(logger: logging.Logger, log_dir: Path, file_name: str) -> None:
    """Send ``logger`` to ``log_dir/file_name`` and to stderr.

    Safe to call more than once: handlers from an earlier call are closed and
    replaced instead of stacking up and duplicating every line.
    """
    log_dir.mkdir(parents=True, exist_ok=True)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    formatter = logging.Formatter(LOG_FORMAT)
    file_handler = logging.FileHandler(log_dir / file_name, encoding="utf-8")
    file_handler.setFormatter(formatter)
    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.setLevel(logging.INFO)
    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)


def parse_run_time(name: str) -> datetime | None:
    """Parse a run directory name, or return None if it is not a timestamp."""
    try:
        return datetime.strptime(name, TIMESTAMP_FORMAT)
    except ValueError:
        return None


def list_runs(directory: Path) -> list[Path]:
    """Return the timestamp-named sub-directories of ``directory``, oldest first.

    Directories whose names are not ``YYYY-MM-DD_HH-MM-SS`` are ignored, so a stray
    folder can never be mistaken for the newest run.
    """
    if not directory.is_dir():
        return []
    runs = (p for p in directory.iterdir() if p.is_dir() and parse_run_time(p.name))
    # Names sort lexically in chronological order.
    return sorted(runs)


def find_latest_run(data_dir: Path, description: str) -> Path:
    """Return the newest timestamped sub-directory of ``data_dir``.

    ``description`` names the kind of data for the error message. Raises
    FileNotFoundError if there is no run.
    """
    runs = list_runs(data_dir)
    if not runs:
        raise FileNotFoundError(f"No {description} directories found in {data_dir}")
    return runs[-1]
