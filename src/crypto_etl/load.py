"""Load: write raw payloads, quarantined rows and clean prices to the warehouse.

All writes are idempotent so any task can be retried or re-run for the same window.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import pandas as pd
import psycopg
from psycopg.types.json import Jsonb

from crypto_etl.config import ASSETS


def insert_raw_batch(
    conn: psycopg.Connection,
    *,
    source: str,
    product_id: str,
    window_start: datetime,
    window_end: datetime,
    run_id: str,
    payload: list[list[Any]],
) -> int:
    """Land the untouched API response in the raw layer and return its batch id."""
    row = conn.execute(
        """
        INSERT INTO raw.api_batches
            (source, product_id, window_start, window_end, run_id, record_count, payload)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING batch_id
        """,
        (source, product_id, window_start, window_end, run_id, len(payload), Jsonb(payload)),
    ).fetchone()
    return int(row[0])


def fetch_raw_batches(
    conn: psycopg.Connection, batch_ids: list[int]
) -> list[tuple[int, str, list[list[Any]]]]:
    return conn.execute(
        "SELECT batch_id, product_id, payload FROM raw.api_batches "
        "WHERE batch_id = ANY(%s) ORDER BY batch_id",
        (list(batch_ids),),
    ).fetchall()


def upsert_dim_asset(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO marts.dim_asset (product_id, symbol, name)
            VALUES (%s, %s, %s)
            ON CONFLICT (product_id) DO UPDATE
               SET symbol = EXCLUDED.symbol, name = EXCLUDED.name
            """,
            [(a.product_id, a.symbol, a.name) for a in ASSETS],
        )


def upsert_daily_prices(conn: psycopg.Connection, df: pd.DataFrame, batch_id: int) -> int:
    """Upsert clean rows into staging. Returns the number of rows inserted or changed."""
    if df.empty:
        return 0
    rows = [
        (
            r.product_id,
            r.price_date,
            float(r.open),
            float(r.high),
            float(r.low),
            float(r.close),
            float(r.volume),
            batch_id,
        )
        for r in df.itertuples(index=False)
    ]
    changed = 0
    with conn.cursor() as cur:
        for row in rows:
            cur.execute(
                """
                INSERT INTO staging.daily_prices
                    (product_id, price_date, open, high, low, close, volume, source_batch_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (product_id, price_date) DO UPDATE SET
                    open = EXCLUDED.open, high = EXCLUDED.high, low = EXCLUDED.low,
                    close = EXCLUDED.close, volume = EXCLUDED.volume,
                    source_batch_id = EXCLUDED.source_batch_id, loaded_at = now()
                WHERE (staging.daily_prices.open, staging.daily_prices.high,
                       staging.daily_prices.low, staging.daily_prices.close,
                       staging.daily_prices.volume)
                   IS DISTINCT FROM
                      (EXCLUDED.open, EXCLUDED.high, EXCLUDED.low, EXCLUDED.close,
                       EXCLUDED.volume)
                """,
                row,
            )
            changed += cur.rowcount
    return changed


def quarantine_rejects(conn: psycopg.Connection, df: pd.DataFrame, batch_id: int) -> int:
    if df.empty:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO audit.rejected_records (batch_id, product_id, record, reason)
            VALUES (%s, %s, %s, %s)
            """,
            [
                (
                    batch_id,
                    r["product_id"],
                    Jsonb(json.loads(pd.Series(r).drop("reason").to_json(date_format="iso"))),
                    r["reason"],
                )
                for r in df.to_dict(orient="records")
            ],
        )
    return len(df)
