"""Convert fetched CSV datasets to Parquet in a new location.

By default the newest run directory under ``.claude/skills/fetchAPI/data/`` is
converted and written to ``.claude/skills/migrate/data/<same timestamp>/``. A log
file is written to ``.claude/skills/migrate/logs/<timestamp>/migrate.log``. The
source CSV files are never modified or deleted.
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Final

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
from pipeline_common import (  # noqa: E402
    FAIL_FMT,
    MIGRATE_OK_FMT,
    TIMESTAMP_FORMAT,
    find_latest_run,
    setup_logging,
)

SKILL_DIR: Final[Path] = Path(__file__).resolve().parent.parent
FETCH_DATA_DIR: Final[Path] = SKILL_DIR.parent / "fetchAPI" / "data"

logger = logging.getLogger("migrate")


def convert_file(csv_path: Path, dest_dir: Path, compression: str | None) -> bool:
    """Convert one CSV to Parquet inside ``dest_dir``.

    Returns True on success, False on any failure (which is logged).
    """
    target = dest_dir / f"{csv_path.stem}.parquet"
    try:
        df = pd.read_csv(csv_path)
        df.to_parquet(target, index=False, compression=compression)
    except (OSError, ValueError, ImportError) as exc:
        # Log the bare file name (no spaces) so the daily report's ``\S+`` regex matches.
        logger.error(FAIL_FMT, csv_path.name, f"{type(exc).__name__}: {exc}")
        return False
    logger.info(
        MIGRATE_OK_FMT,
        csv_path.name,
        len(df),
        len(df.columns),
        csv_path.stat().st_size,
        target.stat().st_size,
        target,
    )
    return True


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--source",
        type=Path,
        help="Directory of CSV files to convert (default: newest run in fetchAPI/data).",
    )
    parser.add_argument(
        "--dest",
        type=Path,
        help="Output directory (default: .claude/skills/migrate/data/<source name>).",
    )
    parser.add_argument(
        "--compression",
        default="snappy",
        choices=("snappy", "gzip", "zstd", "none"),
        help="Parquet compression codec (default: snappy).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Convert every CSV in the source directory and return a process exit code."""
    args = parse_args(argv)
    stamp = datetime.now().strftime(TIMESTAMP_FORMAT)
    setup_logging(logger, SKILL_DIR / "logs" / stamp, "migrate.log")

    try:
        source = (
            args.source.resolve()
            if args.source
            else find_latest_run(FETCH_DATA_DIR, "fetched data")
        )
    except FileNotFoundError as exc:
        logger.error("%s", exc)
        return 1
    dest = args.dest.resolve() if args.dest else SKILL_DIR / "data" / source.name
    compression = None if args.compression == "none" else args.compression

    csv_files = sorted(source.glob("*.csv"))
    if not csv_files:
        logger.error("No CSV files found in %s", source)
        return 1
    if dest == source:
        logger.error("Destination must differ from source: %s", source)
        return 1

    dest.mkdir(parents=True, exist_ok=True)
    logger.info("Converting %d CSV files: %s -> %s", len(csv_files), source, dest)
    results = [convert_file(path, dest, compression) for path in csv_files]

    succeeded = sum(results)
    failed = len(results) - succeeded
    logger.info("Done: %d succeeded, %d failed", succeeded, failed)
    logger.info("Parquet directory: %s", dest)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
