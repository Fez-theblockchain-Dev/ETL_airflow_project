"""Data access for the dashboard.

Reads the warehouse marts through a read-only role when ``DASHBOARD_DSN`` is set.
Without it, falls back to a CSV snapshot in ``dashboard/sample_data`` (written by
``make snapshot``), so the dashboard can be hosted for free with no database.
"""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

SNAPSHOT_DIR = Path(__file__).resolve().parent / "sample_data"

QUERIES: dict[str, str] = {
    "metrics": """
        SELECT a.symbol, a.name, f.price_date, f.open, f.high, f.low, f.close, f.volume_usd,
               f.daily_return, f.return_7d, f.return_30d, f.ma_7, f.ma_30, f.ma_200,
               f.volatility_30d_annualized, f.drawdown
        FROM marts.fct_daily_metrics f
        JOIN marts.dim_asset a USING (product_id)
        ORDER BY a.symbol, f.price_date
    """,
    "summary": "SELECT * FROM marts.v_asset_summary ORDER BY symbol",
    "quality": """
        SELECT run_id, check_name, severity, description, failing_rows, passed, checked_at
        FROM audit.v_latest_quality_run ORDER BY severity, check_name
    """,
    "runs": """
        SELECT run_id, started_at, last_ingested_at, api_batches, raw_records
        FROM audit.v_pipeline_runs ORDER BY started_at DESC LIMIT 20
    """,
}

DATE_COLUMNS = {
    "metrics": ["price_date"],
    "summary": ["as_of_date"],
    "quality": ["checked_at"],
    "runs": ["started_at", "last_ingested_at"],
}


def source() -> str:
    return "warehouse" if os.getenv("DASHBOARD_DSN") else "snapshot"


def load(name: str) -> pd.DataFrame:
    df = _from_warehouse(name) if source() == "warehouse" else _from_snapshot(name)
    for col in DATE_COLUMNS[name]:
        if col in df:
            df[col] = pd.to_datetime(df[col], utc=(col != "price_date" and col != "as_of_date"))
    return df


def _from_warehouse(name: str) -> pd.DataFrame:
    import psycopg

    with psycopg.connect(os.environ["DASHBOARD_DSN"]) as conn, conn.cursor() as cur:
        cur.execute(QUERIES[name])
        cols = [d.name for d in cur.description]
        df = pd.DataFrame(cur.fetchall(), columns=cols)
    # NUMERIC arrives as Decimal; convert those columns to float for plotting.
    text_or_date = set(DATE_COLUMNS[name]) | TEXT_COLUMNS
    for col in df.columns:
        if df[col].dtype == object and col not in text_or_date:
            df[col] = pd.to_numeric(df[col]).astype(float)
    return df


TEXT_COLUMNS = {"symbol", "name", "product_id", "run_id", "check_name", "severity", "description"}


def _from_snapshot(name: str) -> pd.DataFrame:
    path = SNAPSHOT_DIR / f"{name}.csv"
    if not path.exists():
        return pd.DataFrame()
    return pd.read_csv(path)
