from __future__ import annotations

from datetime import datetime, timedelta, timezone


def make_candles(start: datetime, days: int, base: float = 100.0) -> list[list[float]]:
    """Synthetic Coinbase-style candles [time, low, high, open, close, volume], newest first."""
    candles = []
    for i in range(days):
        ts = start + timedelta(days=i)
        close = base * (1 + 0.01 * i)
        open_ = close * 0.995
        candles.append(
            [
                int(ts.replace(tzinfo=timezone.utc).timestamp()),
                close * 0.98,
                close * 1.02,
                open_,
                close,
                1000.0 + i,
            ]
        )
    return list(reversed(candles))
