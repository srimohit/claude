"""Build a self-contained HTML sales dashboard from the migrated Parquet files.

Reads the newest run in ``.claude/skills/migrate/data/`` (or ``--data-dir``),
embeds the data as JSON into ``template.html`` and writes ``dashboard.html``
next to this script. The output has no external dependencies: open it in any
browser.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Final

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
from pipeline_common import find_latest_run  # noqa: E402

SKILL_DIR: Final[Path] = Path(__file__).resolve().parent.parent
MIGRATE_DATA_DIR: Final[Path] = SKILL_DIR.parent / "migrate" / "data"
OUTPUT_DIR: Final[Path] = SKILL_DIR / "visualizations"
TEMPLATE_PATH: Final[Path] = OUTPUT_DIR / "template.html"
DEFAULT_OUTPUT: Final[Path] = OUTPUT_DIR / "dashboard.html"

# Columns each Parquet table must provide; checked up front for a clear error message.
REQUIRED_COLUMNS: Final[dict[str, tuple[str, ...]]] = {
    "dim_date": ("date_sk", "date"),
    "dim_store": ("store_sk", "store_name"),
    "dim_product": ("product_sk", "product_name", "category"),
    "fact_sales": (
        "date_sk", "store_sk", "product_sk", "payment_method",
        "quantity", "gross_amount", "discount_amount", "net_amount",
    ),
    "fact_returns": (
        "date_sk", "store_sk", "product_sk", "return_reason", "returned_qty", "refund_amount",
    ),
}  # fmt: skip
SERIES_VAR_RE: Final[re.Pattern[str]] = re.compile(r"--series-(\d+)\s*:")


def palette_size(template: str) -> int:
    """Return how many categorical colour slots (``--series-N``) the template defines."""
    return len({int(n) for n in SERIES_VAR_RE.findall(template)})


def read_table(data_dir: Path, name: str) -> pd.DataFrame:
    """Read ``name.parquet`` and verify it has every column the dashboard needs."""
    frame = pd.read_parquet(data_dir / f"{name}.parquet")
    missing = [c for c in REQUIRED_COLUMNS[name] if c not in frame.columns]
    if missing:
        raise ValueError(f"{name}.parquet is missing required column(s): {', '.join(missing)}")
    return frame


def _index_map(surrogate_keys: pd.Series) -> dict[int, int]:
    """Map each surrogate key to its 0-based position."""
    return {int(sk): i for i, sk in enumerate(surrogate_keys)}


def _map_keys(keys: pd.Series, index: dict[int, int], column: str) -> list[int]:
    """Map surrogate keys to positions, raising if any key has no dimension row.

    An unmapped key would become NaN and corrupt the embedded JSON, so fail here
    with a message that names the offending column and values.
    """
    mapped = keys.map(index)
    if mapped.isna().any():
        orphans = sorted(keys[mapped.isna()].dropna().astype(int).unique().tolist())
        orphan_count = int(mapped.isna().sum())
        raise ValueError(
            f"{orphan_count} row(s) have {column} values missing from the dimension "
            f"table (first few: {orphans[:5]}) or null; fix the data before charting."
        )
    return mapped.astype(int).tolist()


def build_payload(data_dir: Path, max_slots: int) -> dict[str, Any]:
    """Return the column-oriented JSON payload the dashboard template renders.

    ``max_slots`` is the number of categorical colours the template defines; payment
    methods are coloured one slot each, so more methods than slots is an error.
    """
    dates = read_table(data_dir, "dim_date").sort_values("date_sk")
    stores = read_table(data_dir, "dim_store").sort_values("store_sk")
    products = read_table(data_dir, "dim_product").sort_values("product_sk")
    sales = read_table(data_dir, "fact_sales")
    returns = read_table(data_dir, "fact_returns")

    # Sorted so each payment method keeps the same colour slot on every run.
    payments = sorted(sales["payment_method"].dropna().astype(str).unique())
    reasons = sorted(returns["return_reason"].dropna().astype(str).unique())
    if len(payments) > max_slots:
        raise ValueError(
            f"{len(payments)} payment methods exceed the {max_slots} colour slots defined "
            "in template.html; add more --series-N colours there or reduce the methods."
        )

    date_idx = _index_map(dates["date_sk"])
    store_idx = _index_map(stores["store_sk"])
    product_idx = _index_map(products["product_sk"])

    sales = sales.dropna(subset=["payment_method"])
    returns = returns.dropna(subset=["return_reason"])

    return {
        "source": data_dir.name,
        "dates": dates["date"].astype(str).tolist(),
        "stores": stores["store_name"].astype(str).tolist(),
        "products": [
            {"name": str(name), "category": str(category)}
            for name, category in zip(products["product_name"], products["category"], strict=True)
        ],
        "payments": payments,
        "reasons": reasons,
        "sales": {
            "d": _map_keys(sales["date_sk"], date_idx, "sales.date_sk"),
            "s": _map_keys(sales["store_sk"], store_idx, "sales.store_sk"),
            "p": _map_keys(sales["product_sk"], product_idx, "sales.product_sk"),
            "pay": sales["payment_method"].astype(str).map(payments.index).tolist(),
            "qty": sales["quantity"].tolist(),
            "gross": sales["gross_amount"].round(2).tolist(),
            "disc": sales["discount_amount"].round(2).tolist(),
            "net": sales["net_amount"].round(2).tolist(),
        },
        "returns": {
            "d": _map_keys(returns["date_sk"], date_idx, "returns.date_sk"),
            "s": _map_keys(returns["store_sk"], store_idx, "returns.store_sk"),
            "p": _map_keys(returns["product_sk"], product_idx, "returns.product_sk"),
            "reason": returns["return_reason"].astype(str).map(reasons.index).tolist(),
            "qty": returns["returned_qty"].tolist(),
            "amt": returns["refund_amount"].round(2).tolist(),
        },
    }


def render_html(payload: dict[str, Any], template: str) -> str:
    """Embed ``payload`` into ``template`` as an inert JSON script block."""
    # allow_nan=False makes a stray NaN fail the build instead of emitting invalid JSON
    # that would blank the dashboard in the browser. "</" is escaped so a value can
    # never close the <script> element early.
    data_json = json.dumps(payload, separators=(",", ":"), allow_nan=False).replace("</", "<\\/")
    return template.replace("__DATA_JSON__", data_json)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--data-dir",
        type=Path,
        help="Directory of Parquet files (default: newest run in migrate/data).",
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="HTML file to write.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Build the dashboard and return a process exit code."""
    args = parse_args(argv)
    try:
        data_dir = (
            args.data_dir.resolve()
            if args.data_dir
            else find_latest_run(MIGRATE_DATA_DIR, "migrated Parquet")
        )
        template = TEMPLATE_PATH.read_text(encoding="utf-8")
        payload = build_payload(data_dir, palette_size(template))
        html = render_html(payload, template)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(html, encoding="utf-8")
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(
        f"Wrote {args.output} ({len(html) / 1024:.0f} KB) from {data_dir} | "
        f"{len(payload['sales']['d'])} sales rows, {len(payload['returns']['d'])} returns"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
