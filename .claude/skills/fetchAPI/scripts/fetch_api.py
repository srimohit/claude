"""Fetch CSV datasets concurrently with async httpx, save them and log results.

Data is saved to ``.claude/skills/fetchAPI/data/<timestamp>/`` and a log file is
written to ``.claude/skills/fetchAPI/logs/<timestamp>/fetchAPI.log``.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Final

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
from pipeline_common import (  # noqa: E402
    FAIL_FMT,
    FETCH_OK_FMT,
    TIMESTAMP_FORMAT,
    setup_logging,
)

BASE_URL: Final[str] = (
    "https://raw.githubusercontent.com/anshlambagit/AnshLambaYoutube/"
    "refs/heads/main/DBT_Masterclass/"
)
FILE_NAMES: Final[tuple[str, ...]] = (
    "dim_customer.csv",
    "dim_store.csv",
    "dim_date.csv",
    "dim_product.csv",
    "fact_sales.csv",
    "fact_returns.csv",
)
URLS: Final[tuple[str, ...]] = tuple(BASE_URL + name for name in FILE_NAMES)

SKILL_DIR: Final[Path] = Path(__file__).resolve().parent.parent

logger = logging.getLogger("fetchAPI")


async def fetch_and_save(client: httpx.AsyncClient, url: str, data_dir: Path) -> bool:
    """Fetch one URL and save it into ``data_dir``.

    Returns True on success, False on any failure (which is logged).
    """
    file_name = url.rsplit("/", 1)[-1]
    logger.info("Requesting %s", url)
    try:
        response = await client.get(url)
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        detail = f"HTTP {exc.response.status_code} {exc.response.reason_phrase}"
        logger.error(FAIL_FMT, url, detail)
        return False
    except httpx.HTTPError as exc:
        logger.error(FAIL_FMT, url, f"{type(exc).__name__}: {exc!r}")
        return False

    target = data_dir / file_name
    try:
        target.write_bytes(response.content)
    except OSError as exc:
        logger.error(FAIL_FMT, url, f"could not write {target}: {type(exc).__name__}: {exc}")
        return False
    logger.info(
        FETCH_OK_FMT,
        url,
        response.status_code,
        len(response.content),
        target,
    )
    return True


async def main() -> int:
    """Run all fetches concurrently and return a process exit code."""
    stamp = datetime.now().strftime(TIMESTAMP_FORMAT)
    data_dir = SKILL_DIR / "data" / stamp
    log_dir = SKILL_DIR / "logs" / stamp
    data_dir.mkdir(parents=True, exist_ok=True)
    setup_logging(logger, log_dir, "fetchAPI.log")

    logger.info("Starting fetch of %d URLs", len(URLS))
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        outcomes = await asyncio.gather(
            *(fetch_and_save(client, url, data_dir) for url in URLS),
            return_exceptions=True,
        )

    # Backstop: an unexpected exception in one task must not hide the summary.
    results: list[bool] = []
    for url, outcome in zip(URLS, outcomes, strict=True):
        if isinstance(outcome, BaseException):
            logger.error(FAIL_FMT, url, f"unexpected {type(outcome).__name__}: {outcome}")
            results.append(False)
        else:
            results.append(outcome)

    succeeded = sum(results)
    failed = len(results) - succeeded
    logger.info("Done: %d succeeded, %d failed", succeeded, failed)
    logger.info("Data directory: %s", data_dir)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
