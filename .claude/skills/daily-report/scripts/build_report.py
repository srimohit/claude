"""Build the daily data report and notify the user on the desktop.

The report summarises the newest fetchAPI -> migrate run:

* fetch status (from the newest ``fetchAPI.log``),
* migration status (from the newest ``migrate.log``),
* data volume per table and a rows/size trend across every fetch run,
* a sales analysis computed from the migrated Parquet files,
* a few data-quality checks.

Output is one self-contained HTML file (inline SVG charts, no network access,
no extra dependencies beyond pandas/pyarrow) at
``.claude/skills/daily-report/reports/<timestamp>/daily_report.html``.
Nothing outside that reports directory is modified.
"""

from __future__ import annotations

import argparse
import csv
import html
import re
import subprocess
import sys
import webbrowser
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Final, Literal, NamedTuple

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_common"))
from pipeline_common import (  # noqa: E402
    FAIL_RE,
    FETCH_OK_RE,
    MIGRATE_OK_RE,
    TIMESTAMP_FORMAT,
    list_runs,
    parse_run_time,
)

SKILL_DIR: Final[Path] = Path(__file__).resolve().parent.parent
SKILLS_DIR: Final[Path] = SKILL_DIR.parent
FETCH_DATA_DIR: Final[Path] = SKILLS_DIR / "fetchAPI" / "data"
FETCH_LOG_DIR: Final[Path] = SKILLS_DIR / "fetchAPI" / "logs"
MIGRATE_DATA_DIR: Final[Path] = SKILLS_DIR / "migrate" / "data"
MIGRATE_LOG_DIR: Final[Path] = SKILLS_DIR / "migrate" / "logs"
REPORTS_DIR: Final[Path] = SKILL_DIR / "reports"
TEMPLATE_PATH: Final[Path] = SKILL_DIR / "assets" / "report_template.html"
PLACEHOLDER_RE: Final[re.Pattern[str]] = re.compile(r"__(TITLE|GENERATED|BODY)__")

STALE_AFTER: Final[timedelta] = timedelta(hours=26)
VOLUME_DROP_WARN: Final[float] = 0.10  # warn if total rows fall by more than 10%

Status = Literal["OK", "WARN", "FAIL"]
OK: Final[Status] = "OK"
WARN: Final[Status] = "WARN"
FAIL: Final[Status] = "FAIL"

ValueFormat = Callable[[float], str]
Series = Sequence[tuple[str, float]]


# --------------------------------------------------------------------------- #
# Data containers
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class FetchRecord:
    """One download attempt parsed from ``fetchAPI.log``."""

    name: str
    ok: bool
    detail: str  # bytes on success, error text on failure


@dataclass(frozen=True)
class MigrateRecord:
    """One CSV -> Parquet conversion parsed from ``migrate.log``."""

    name: str
    ok: bool
    rows: int = 0
    csv_bytes: int = 0
    parquet_bytes: int = 0
    error: str = ""


@dataclass(frozen=True)
class RunVolume:
    """Row count and size per table for one fetch run."""

    run: str
    rows: dict[str, int]
    size: dict[str, int]

    @property
    def total_rows(self) -> int:
        """Total rows across tables."""
        return sum(self.rows.values())

    @property
    def total_bytes(self) -> int:
        """Total bytes across tables."""
        return sum(self.size.values())


@dataclass(frozen=True)
class SalesSummary:
    """Headline sales metrics computed from the migrated Parquet files."""

    transactions: int
    units: int
    gross: float
    discount: float
    net: float
    avg_basket: float
    returns_count: int
    refunds: float
    refund_rate: float
    first_day: str
    last_day: str
    daily: tuple[tuple[str, float], ...]
    top_products: tuple[tuple[str, float], ...]
    stores: tuple[tuple[str, float], ...]


class QualityCheck(NamedTuple):
    """Outcome of one data-quality check."""

    name: str
    status: Status
    note: str


@dataclass
class Report:
    """Everything the HTML renderer needs."""

    generated: datetime
    fetch_run: str | None = None
    fetch_records: list[FetchRecord] = field(default_factory=list)
    migrate_run: str | None = None
    migrate_records: list[MigrateRecord] = field(default_factory=list)
    history: list[RunVolume] = field(default_factory=list)
    sales: SalesSummary | None = None
    quality: list[QualityCheck] = field(default_factory=list)
    issues: list[tuple[Status, str]] = field(default_factory=list)

    @property
    def status(self) -> Status:
        """Overall status: the worst severity among the issues."""
        levels = {s for s, _ in self.issues}
        return FAIL if FAIL in levels else WARN if WARN in levels else OK

    def flag(self, status: Status, message: str) -> None:
        """Record a finding that affects the overall status."""
        self.issues.append((status, message))


# --------------------------------------------------------------------------- #
# Collecting inputs
# --------------------------------------------------------------------------- #
def read_log(log_dir: Path, file_name: str) -> list[str]:
    """Return the lines of ``log_dir/file_name`` (empty if unreadable)."""
    try:
        return (log_dir / file_name).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def parse_fetch_log(lines: list[str]) -> list[FetchRecord]:
    """Extract per-URL results from fetchAPI log lines."""
    records: list[FetchRecord] = []
    for line in lines:
        if match := FETCH_OK_RE.search(line):
            url, _, size = match.groups()
            records.append(FetchRecord(url.rsplit("/", 1)[-1], True, f"{int(size):,} bytes"))
        elif match := FAIL_RE.search(line):
            url, error = match.groups()
            records.append(FetchRecord(url.rsplit("/", 1)[-1], False, error))
    return records


def parse_migrate_log(lines: list[str]) -> list[MigrateRecord]:
    """Extract per-file results from migrate log lines."""
    records: list[MigrateRecord] = []
    for line in lines:
        if match := MIGRATE_OK_RE.search(line):
            name, rows, _, csv_bytes, pq_bytes = match.groups()
            records.append(
                MigrateRecord(Path(name).stem, True, int(rows), int(csv_bytes), int(pq_bytes))
            )
        elif match := FAIL_RE.search(line):
            name, error = match.groups()
            records.append(MigrateRecord(Path(name).stem, False, error=error))
    return records


def count_csv_rows(path: Path) -> int:
    """Count data records in a CSV (excluding the header and blank lines).

    Uses the ``csv`` module so a quoted field containing a newline is one record,
    not two, and blank lines are skipped the way ``pandas.read_csv`` skips them.
    """
    with path.open("r", encoding="utf-8", newline="") as handle:
        records = sum(1 for row in csv.reader(handle) if row)
    return max(records - 1, 0)


def collect_history(fetch_runs: list[Path]) -> list[RunVolume]:
    """Measure rows and bytes per table for each fetch run."""
    history: list[RunVolume] = []
    for run in fetch_runs:
        rows: dict[str, int] = {}
        size: dict[str, int] = {}
        for csv_path in sorted(run.glob("*.csv")):
            rows[csv_path.stem] = count_csv_rows(csv_path)
            size[csv_path.stem] = csv_path.stat().st_size
        if rows:
            history.append(RunVolume(run.name, rows, size))
    return history


# --------------------------------------------------------------------------- #
# Analysis
# --------------------------------------------------------------------------- #
def analyse_sales(parquet_dir: Path) -> tuple[SalesSummary, list[QualityCheck]]:
    """Compute sales metrics and data-quality checks from migrated Parquet files.

    Raises FileNotFoundError / OSError / KeyError / ValueError if the data is
    unusable (including a dimension table with duplicate keys, which would inflate
    totals); the caller turns that into a FAIL finding instead of crashing.
    """
    sales = pd.read_parquet(parquet_dir / "fact_sales.parquet")
    returns = pd.read_parquet(parquet_dir / "fact_returns.parquet")
    products = pd.read_parquet(parquet_dir / "dim_product.parquet")
    stores = pd.read_parquet(parquet_dir / "dim_store.parquet")
    dates = pd.read_parquet(parquet_dir / "dim_date.parquet")

    net = float(sales["net_amount"].sum())
    refunds = float(returns["refund_amount"].sum())

    # validate="many_to_one" raises if a dimension has duplicate keys (a fan-out join).
    dated = sales.merge(
        dates[["date_sk", "date"]], on="date_sk", how="left", validate="many_to_one"
    )
    daily = dated.groupby("date")["net_amount"].sum().sort_index()

    by_product = (
        sales.groupby("product_sk")["net_amount"]
        .sum()
        .rename("net")
        .reset_index()
        .merge(
            products[["product_sk", "product_name"]],
            on="product_sk",
            how="left",
            validate="many_to_one",
        )
        .sort_values("net", ascending=False)
    )
    by_store = (
        sales.groupby("store_sk")["net_amount"]
        .sum()
        .rename("net")
        .reset_index()
        .merge(
            stores[["store_sk", "store_name"]], on="store_sk", how="left", validate="many_to_one"
        )
        .sort_values("net", ascending=False)
    )

    summary = SalesSummary(
        transactions=len(sales),
        units=int(sales["quantity"].sum()),
        gross=float(sales["gross_amount"].sum()),
        discount=float(sales["discount_amount"].sum()),
        net=net,
        avg_basket=net / len(sales) if len(sales) else 0.0,
        returns_count=len(returns),
        refunds=refunds,
        refund_rate=refunds / net if net else 0.0,
        first_day=str(daily.index.min()) if len(daily) else "n/a",
        last_day=str(daily.index.max()) if len(daily) else "n/a",
        daily=tuple((str(d), float(v)) for d, v in daily.items()),
        top_products=tuple(
            (str(r.product_name), float(r.net)) for r in by_product.head(5).itertuples()
        ),
        stores=tuple((str(r.store_name), float(r.net)) for r in by_store.itertuples()),
    )

    quality: list[QualityCheck] = []

    def check(name: str, bad: int, what: str) -> None:
        quality.append(
            QualityCheck(name, OK if bad == 0 else WARN, f"{bad:,} {what}" if bad else "none")
        )

    check("Duplicate sales_id", int(sales["sales_id"].duplicated().sum()), "duplicate rows")
    # promotion_sk is legitimately empty for sales without a promotion.
    required = sales.drop(columns=["promotion_sk"], errors="ignore")
    check(
        "Null values in fact_sales (excl. promotion_sk)",
        int(required.isna().sum().sum()),
        "null cells",
    )
    check(
        "Unknown product keys",
        int((~sales["product_sk"].isin(products["product_sk"])).sum()),
        "rows",
    )
    check("Unknown store keys", int((~sales["store_sk"].isin(stores["store_sk"])).sum()), "rows")
    check("Unknown date keys", int((~sales["date_sk"].isin(dates["date_sk"])).sum()), "rows")
    check(
        "Returns without a sale",
        int((~returns["sales_id"].isin(sales["sales_id"])).sum()),
        "rows",
    )
    check("Negative amounts", int((sales["net_amount"] < 0).sum()), "rows")
    return summary, quality


# --------------------------------------------------------------------------- #
# Formatting helpers
# --------------------------------------------------------------------------- #
def human_bytes(value: float) -> str:
    """Format a byte count, e.g. ``327.6 KB``."""
    for unit in ("B", "KB", "MB", "GB"):
        if abs(value) < 1024 or unit == "GB":
            return f"{value:,.0f} {unit}" if unit == "B" else f"{value:,.1f} {unit}"
        value /= 1024
    return f"{value:,.1f} GB"


def money(value: float) -> str:
    """Format a currency amount with thousands separators."""
    return f"{value:,.0f}"


def whole_number(value: float) -> str:
    """Format a count with thousands separators."""
    return f"{value:,.0f}"


def delta_text(now: float, before: float | None) -> str:
    """Return ``+12 (+3.4%)`` style change text, or an en dash if no baseline."""
    if before is None:
        return "–"
    diff = now - before
    pct = f" ({diff / before:+.1%})" if before else ""
    return f"{diff:+,.0f}{pct}"


def esc(value: object) -> str:
    """HTML-escape any value."""
    return html.escape(str(value), quote=True)


class SafeHtml(str):
    """Markup that is already escaped and is inserted into the page verbatim."""


def cell_html(value: str) -> str:
    """Return ``value`` ready for HTML: escaped unless it is marked as ``SafeHtml``."""
    return value if isinstance(value, SafeHtml) else esc(value)


# --------------------------------------------------------------------------- #
# SVG charts (single series, 2px lines, rounded bars, native hover tooltips)
# --------------------------------------------------------------------------- #
def _svg_text(css: str, x: float, y: float, content: str, anchor: str = "") -> str:
    """Return one SVG ``<text>`` element."""
    anchor_attr = f' text-anchor="{anchor}"' if anchor else ""
    return f'<text class="{css}" x="{x:.1f}" y="{y:.1f}"{anchor_attr}>{esc(content)}</text>'


def line_chart(points: Series, value_fmt: ValueFormat, width: int = 560, height: int = 200) -> str:
    """Render a single-series line chart as inline SVG with per-point tooltips."""
    if not points:
        return '<p class="muted">No data.</p>'
    left, right, top, bottom = 56, 12, 12, 26
    values = [v for _, v in points]
    low, high = min(0.0, min(values)), max(values)
    if high == low:
        high = low + 1
    plot_w, plot_h = width - left - right, height - top - bottom

    def x_at(i: int) -> float:
        return left + (plot_w / 2 if len(points) == 1 else plot_w * i / (len(points) - 1))

    def y_at(v: float) -> float:
        return top + plot_h * (1 - (v - low) / (high - low))

    parts = [f'<svg viewBox="0 0 {width} {height}" role="img" class="chart">']
    for frac in (0, 0.5, 1):  # recessive grid with three labelled ticks
        tick = low + (high - low) * frac
        y = y_at(tick)
        parts.append(
            f'<line class="grid" x1="{left}" x2="{width - right}" y1="{y:.1f}" y2="{y:.1f}"/>'
        )
        parts.append(_svg_text("axis", left - 6, y + 4, value_fmt(tick), "end"))
    path = " ".join(f"{x_at(i):.1f},{y_at(v):.1f}" for i, (_, v) in enumerate(points))
    parts.append(f'<polyline class="line" points="{path}"/>')
    for i, (label, v) in enumerate(points):
        if len(points) <= 30 or i in (0, len(points) - 1):
            parts.append(
                f'<circle class="dot" cx="{x_at(i):.1f}" cy="{y_at(v):.1f}" r="4">'
                f"<title>{esc(label)}: {esc(value_fmt(v))}</title></circle>"
            )
    if len(points) > 30:  # wide invisible hit targets keep every day hoverable
        step = plot_w / (len(points) - 1)
        for i, (label, v) in enumerate(points):
            parts.append(
                f'<rect class="hit" x="{x_at(i) - step / 2:.1f}" y="{top}" '
                f'width="{step:.1f}" height="{plot_h}">'
                f"<title>{esc(label)}: {esc(value_fmt(v))}</title></rect>"
            )
    parts.append(_svg_text("axis", left, height - 6, points[0][0], "start"))
    if len(points) > 1:
        parts.append(_svg_text("axis", width - right, height - 6, points[-1][0], "end"))
    parts.append("</svg>")
    return "".join(parts)


def bar_chart(items: Series, value_fmt: ValueFormat, width: int = 560) -> str:
    """Render a horizontal single-series bar chart with direct value labels."""
    if not items:
        return '<p class="muted">No data.</p>'
    row_h, label_w, value_w = 28, 170, 70
    bar_w = width - label_w - value_w
    # Baseline at zero so negative values extend left and zero draws no bar; the
    # scale covers the full min..max range so no bar can overflow the plot area.
    low, high = min(0.0, min(v for _, v in items)), max(0.0, max(v for _, v in items))
    span = (high - low) or 1.0
    zero_x = label_w + bar_w * (-low) / span
    height = row_h * len(items)
    parts = [f'<svg viewBox="0 0 {width} {height}" role="img" class="chart">']
    for i, (label, v) in enumerate(items):
        y = i * row_h
        w = bar_w * abs(v) / span
        if v != 0:
            w = max(w, 2)  # keep tiny non-zero values visible
        x = zero_x - w if v < 0 else zero_x
        parts.append(_svg_text("axis", label_w - 8, y + 18, label, "end"))
        parts.append(
            f'<rect class="bar" x="{x:.1f}" y="{y + 5}" width="{w:.1f}" height="16" rx="4">'
            f"<title>{esc(label)}: {esc(value_fmt(v))}</title></rect>"
        )
        parts.append(_svg_text("value", max(x + w, zero_x) + 6, y + 18, value_fmt(v)))
    parts.append("</svg>")
    return "".join(parts)


# --------------------------------------------------------------------------- #
# HTML rendering
# --------------------------------------------------------------------------- #
ICON: Final[dict[Status, str]] = {OK: "✔", WARN: "▲", FAIL: "✖"}


def badge(status: Status) -> SafeHtml:
    """Status label with an icon so colour is never the only signal."""
    return SafeHtml(f'<span class="badge {status}">{ICON[status]} {status}</span>')


def table(headers: list[tuple[str, bool]], rows: Sequence[Sequence[str]]) -> str:
    """Build an HTML table; ``headers`` is (text, right_aligned).

    Cells are escaped unless they are ``SafeHtml`` (for example a ``badge``).
    """
    head = "".join(
        f'<th class="{"n" if right else ""}">{esc(text)}</th>' for text, right in headers
    )
    body = "".join(
        "<tr>"
        + "".join(
            f'<td class="{"n" if headers[i][1] else ""}">{cell_html(cell)}</td>'
            for i, cell in enumerate(row)
        )
        + "</tr>"
        for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def render_banner(report: Report) -> str:
    """Overall status and the list of findings."""
    items = (
        "".join(f"<li>{badge(s)} {esc(m)}</li>" for s, m in report.issues)
        or "<li>No issues found.</li>"
    )
    return f'<div class="banner"><b>Overall: {badge(report.status)}</b><ul>{items}</ul></div>'


def render_fetch(report: Report) -> str:
    """Section 1: per-file fetch results."""
    ok = sum(r.ok for r in report.fetch_records)
    rows = [[r.name, badge(OK if r.ok else FAIL), r.detail] for r in report.fetch_records]
    grid = (
        table([("File", False), ("Result", False), ("Detail", False)], rows)
        if rows
        else "<p>No fetch log found.</p>"
    )
    return (
        f"<h2>1. Data fetch</h2><p class='muted'>Run {esc(report.fetch_run or 'none')} · "
        f"{ok} succeeded, {len(report.fetch_records) - ok} failed</p>" + grid
    )


def render_migrate(report: Report) -> str:
    """Section 2: per-table Parquet migration results."""
    ok = sum(r.ok for r in report.migrate_records)
    rows = [
        [
            r.name,
            badge(OK if r.ok else FAIL),
            f"{r.rows:,}",
            human_bytes(r.csv_bytes),
            human_bytes(r.parquet_bytes),
            f"{r.parquet_bytes / r.csv_bytes:.2f}×" if r.ok and r.csv_bytes else r.error,
        ]
        for r in report.migrate_records
    ]
    headers = [
        ("Table", False),
        ("Result", False),
        ("Rows", True),
        ("CSV", True),
        ("Parquet", True),
        ("Parquet ÷ CSV", True),
    ]
    grid = table(headers, rows) if rows else "<p>No migrate log found.</p>"
    return (
        f"<h2>2. Migration to Parquet</h2><p class='muted'>Parquet run "
        f"{esc(report.migrate_run or 'none')} · {ok} succeeded, "
        f"{len(report.migrate_records) - ok} failed. Small tables grow in Parquet "
        "because of fixed metadata overhead; only the large ones shrink.</p>" + grid
    )


def render_volume(report: Report) -> str:
    """Section 3: rows and size per table with trends across fetch runs."""
    out = "<h2>3. Data volume</h2>"
    if not report.history:
        return out + "<p>No fetched data found.</p>"
    latest = report.history[-1]
    previous = report.history[-2] if len(report.history) > 1 else None
    rows = []
    for name in sorted(latest.rows):
        before_rows = previous.rows.get(name) if previous else None
        before_size = previous.size.get(name) if previous else None
        rows.append(
            [
                name,
                f"{latest.rows[name]:,}",
                delta_text(latest.rows[name], before_rows),
                human_bytes(latest.size[name]),
                delta_text(latest.size[name], before_size),
            ]
        )
    out += table(
        [
            ("Table", False),
            ("Rows", True),
            ("Δ rows vs previous run", True),
            ("Size", True),
            ("Δ bytes vs previous run", True),
        ],
        rows,
    )
    trend_rows = [(r.run, float(r.total_rows)) for r in report.history]
    trend_size = [(r.run, float(r.total_bytes)) for r in report.history]
    if len(report.history) <= 1:
        out += "<p class='muted'>Only one fetch run so far — trends appear after the next run.</p>"
    return (
        out + '<div class="grid2" style="margin-top:12px">'
        f'<div class="card"><h3>Total rows per fetch run</h3>'
        f"{line_chart(trend_rows, whole_number)}</div>"
        f'<div class="card"><h3>Total downloaded size per fetch run</h3>'
        f"{line_chart(trend_size, human_bytes)}</div></div>"
    )


def render_sales(report: Report) -> str:
    """Section 4: KPIs and charts from the sales summary."""
    s = report.sales
    if s is None:
        return "<h2>4. Sales analysis</h2><p>Unavailable — see issues above.</p>"
    kpis = [
        ("Net sales", money(s.net)),
        ("Transactions", f"{s.transactions:,}"),
        ("Units", f"{s.units:,}"),
        ("Avg transaction", f"{s.avg_basket:,.2f}"),
        ("Discounts", money(s.discount)),
        ("Refunds", f"{money(s.refunds)} ({s.refund_rate:.1%})"),
    ]
    tiles = "".join(
        f'<div class="kpi card"><b>{esc(v)}</b><span>{esc(k)}</span></div>' for k, v in kpis
    )
    return (
        f"<h2>4. Sales analysis</h2><p class='muted'>Sales dates {esc(s.first_day)} to "
        f"{esc(s.last_day)}; {s.returns_count:,} return lines.</p>"
        f'<div class="kpis">{tiles}</div>'
        '<div class="grid2" style="margin-top:12px">'
        f'<div class="card"><h3>Net sales per day</h3>{line_chart(s.daily, money)}</div>'
        f'<div class="card"><h3>Net sales by store</h3>{bar_chart(s.stores, money)}</div>'
        f'<div class="card"><h3>Top 5 products by net sales</h3>'
        f"{bar_chart(s.top_products, money)}</div></div>"
    )


def render_quality(report: Report) -> str:
    """Section 5: data-quality checks (empty when the analysis could not run)."""
    if not report.quality:
        return ""
    rows = [[c.name, badge(c.status), c.note] for c in report.quality]
    headers = [("Check", False), ("Result", False), ("Found", False)]
    return "<h2>5. Data quality</h2>" + table(headers, rows)


def render_html(report: Report, template: str) -> str:
    """Fill the page ``template`` (placeholders ``__TITLE__``, ``__GENERATED__``, ``__BODY__``)."""
    body = "".join(
        (
            render_banner(report),
            render_fetch(report),
            render_migrate(report),
            render_volume(report),
            render_sales(report),
            render_quality(report),
        )
    )
    stamp = esc(report.generated.strftime("%Y-%m-%d %H:%M"))
    values = {"TITLE": stamp, "GENERATED": stamp, "BODY": body}
    # One pass, so placeholder-like text inside the body is never substituted again.
    return PLACEHOLDER_RE.sub(lambda m: values[m.group(1)], template)


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
def assess(report: Report, fetch_runs: list[Path], migrate_runs: list[Path]) -> None:
    """Turn the collected facts into OK/WARN/FAIL findings on the report."""
    if not fetch_runs:
        report.flag(FAIL, "No fetched data found — run the fetchAPI skill first.")
        return
    failed = [r.name for r in report.fetch_records if not r.ok]
    if failed:
        report.flag(FAIL, f"Fetch failed for: {', '.join(failed)}.")
    if not report.fetch_records:
        report.flag(WARN, "No fetch log found for the newest run, so per-file results are missing.")
    run_time = parse_run_time(report.fetch_run or "")
    if run_time and report.generated - run_time > STALE_AFTER:
        age = report.generated - run_time
        report.flag(
            WARN,
            f"Newest fetch is {age.days}d {age.seconds // 3600}h old — "
            "today's fetch may not have run.",
        )
    if not migrate_runs:
        report.flag(FAIL, "No migrated Parquet data found — run the migrate skill.")
    elif report.migrate_run != report.fetch_run:
        report.flag(
            WARN,
            f"Parquet data ({report.migrate_run}) is older than the newest fetch "
            f"({report.fetch_run}); sales figures reflect the Parquet data.",
        )
    migrate_failed = [r.name for r in report.migrate_records if not r.ok]
    if migrate_failed:
        report.flag(FAIL, f"Migration failed for: {', '.join(migrate_failed)}.")
    if len(report.history) > 1:
        now, before = report.history[-1].total_rows, report.history[-2].total_rows
        if before and (before - now) / before > VOLUME_DROP_WARN:
            report.flag(WARN, f"Total rows dropped {before:,} → {now:,} versus the previous fetch.")
    for check in report.quality:
        if check.status != OK:
            report.flag(check.status, f"Data quality — {check.name}: {check.note}.")


def build_report(now: datetime) -> Report:
    """Collect inputs, run the analysis, and return the populated Report."""
    report = Report(generated=now)
    fetch_runs = list_runs(FETCH_DATA_DIR)
    migrate_runs = list_runs(MIGRATE_DATA_DIR)
    report.history = collect_history(fetch_runs)
    if fetch_runs:
        report.fetch_run = fetch_runs[-1].name
        fetch_log = read_log(FETCH_LOG_DIR / report.fetch_run, "fetchAPI.log")
        report.fetch_records = parse_fetch_log(fetch_log)
    if migrate_runs:
        report.migrate_run = migrate_runs[-1].name
        logs = list_runs(MIGRATE_LOG_DIR)
        if logs:  # newest migration log; its directory is named after migration time, not data time
            report.migrate_records = parse_migrate_log(read_log(logs[-1], "migrate.log"))
        try:
            report.sales, report.quality = analyse_sales(migrate_runs[-1])
        except (OSError, KeyError, ValueError) as exc:
            report.flag(FAIL, f"Sales analysis failed: {type(exc).__name__}: {exc}")
    assess(report, fetch_runs, migrate_runs)
    return report


def notify(title: str, message: str) -> None:
    """Show a macOS desktop notification (silently skipped on other platforms)."""
    if sys.platform != "darwin":
        return
    script = [
        "on run argv",
        "display notification (item 1 of argv) with title (item 2 of argv)",
        "end run",
    ]
    args = ["osascript"] + [part for line in script for part in ("-e", line)] + [message, title]
    try:
        subprocess.run(args, check=True, capture_output=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Notification not shown: {exc}", file=sys.stderr)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--no-notify", action="store_true", help="skip the desktop notification")
    parser.add_argument(
        "--open", action="store_true", help="open the report in the default browser"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Build the report, write it, notify, and print a short summary."""
    args = parse_args(argv)
    now = datetime.now()
    report = build_report(now)

    out_dir = REPORTS_DIR / now.strftime(TIMESTAMP_FORMAT)
    out_file = out_dir / "daily_report.html"
    try:
        template = TEMPLATE_PATH.read_text(encoding="utf-8")
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file.write_text(render_html(report, template), encoding="utf-8")
    except OSError as exc:
        print(f"ERROR: could not write the report: {exc}", file=sys.stderr)
        return 1

    # Lead with an issue at the overall severity, not simply the first one recorded.
    headline = next((m for st, m in report.issues if st == report.status), None)
    summary = f"{report.status}: " + (headline or "all checks passed")
    if report.sales is not None:
        summary += f" | net sales {money(report.sales.net)}"
    print(f"Report: {out_file}")
    print(summary)
    for status, message in report.issues:
        print(f"  [{status}] {message}")
    if not args.no_notify:
        notify(f"Daily data report — {report.status}", summary)
    if args.open:
        webbrowser.open(out_file.as_uri())
    # Non-zero on FAIL so cron/CI can detect a failed daily load (WARN stays 0).
    return 1 if report.status == FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
