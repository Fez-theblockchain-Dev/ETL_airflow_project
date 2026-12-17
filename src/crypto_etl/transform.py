"""Transform: raw candle arrays -> typed, validated, de-duplicated daily price rows.

Rows that fail validation are not dropped silently; they are returned separately so the
loader can quarantine them in ``audit.rejected_records`` with a reason.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd

RAW_COLUMNS = ["time", "low", "high", "open", "close", "volume"]
PRICE_COLUMNS = ["open", "high", "low", "close"]
OUTPUT_COLUMNS = ["product_id", "price_date", "open", "high", "low", "close", "volume"]


def candles_to_frame(product_id: str, candles: list[list[Any]]) -> pd.DataFrame:
    """Convert Coinbase candle arrays to a typed DataFrame (one row per candle)."""
    if not candles:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)
    df = pd.DataFrame(candles, columns=RAW_COLUMNS)
    for col in RAW_COLUMNS:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["price_date"] = pd.to_datetime(df["time"], unit="s", utc=True).dt.date
    df["product_id"] = product_id
    return df[OUTPUT_COLUMNS]


def validate_prices(df: pd.DataFrame, window_end: date) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split rows into ``(valid, rejected)``.

    ``window_end`` is exclusive: candles on or after it belong to a day that has not
    closed yet and would show a partial price, so they are excluded (not rejected).
    """
    if df.empty:
        return df.copy(), df.assign(reason=pd.Series(dtype="string"))

    df = df[df["price_date"] < window_end].copy()

    reasons = pd.Series("", index=df.index, dtype="object")

    def flag(mask: pd.Series, reason: str) -> None:
        reasons.loc[mask & (reasons == "")] = reason

    flag(df[PRICE_COLUMNS + ["volume"]].isna().any(axis=1), "null_or_non_numeric")
    flag((df[PRICE_COLUMNS] <= 0).any(axis=1), "non_positive_price")
    flag(df["volume"] < 0, "negative_volume")
    flag(df["high"] < df["low"], "high_below_low")
    flag(~df["open"].between(df["low"], df["high"]), "open_outside_range")
    flag(~df["close"].between(df["low"], df["high"]), "close_outside_range")

    rejected = df[reasons != ""].assign(reason=reasons[reasons != ""])
    valid = df[reasons == ""]

    # The API can return the same bucket twice across chunk boundaries; keep one.
    valid = (
        valid.sort_values(["product_id", "price_date"])
        .drop_duplicates(subset=["product_id", "price_date"], keep="last")
        .reset_index(drop=True)
    )
    return valid, rejected.reset_index(drop=True)
