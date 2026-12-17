"""Extract: daily OHLCV candles from the public Coinbase Exchange REST API.

API reference: GET /products/{product_id}/candles
Each candle is ``[time, low, high, open, close, volume]`` where ``time`` is the bucket
start as a Unix timestamp. The API returns at most 300 candles per request, so longer
windows are split into chunks.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from crypto_etl import config

log = logging.getLogger(__name__)

DAILY_GRANULARITY_SECONDS = 86_400
MAX_CANDLES_PER_REQUEST = 300
RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class ExtractError(RuntimeError):
    """Raised when the source API cannot be read after retries."""


def date_chunks(
    start: datetime, end: datetime, max_days: int = MAX_CANDLES_PER_REQUEST
) -> Iterator[tuple[datetime, datetime]]:
    """Split ``[start, end)`` into consecutive windows of at most ``max_days`` days."""
    if end <= start:
        return
    step = timedelta(days=max_days)
    cursor = start
    while cursor < end:
        chunk_end = min(cursor + step, end)
        yield cursor, chunk_end
        cursor = chunk_end


class CoinbaseClient:
    """Small, retrying client for the endpoints this pipeline needs."""

    def __init__(
        self,
        base_url: str = config.COINBASE_BASE_URL,
        session: requests.Session | None = None,
        timeout: float = 30.0,
        max_retries: int = 5,
        backoff_seconds: float = 1.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", "crypto-etl-pipeline/1.0")
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds

    def _get(self, path: str, params: dict[str, Any]) -> Any:
        url = f"{self.base_url}{path}"
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
            except requests.RequestException as exc:
                if attempt == self.max_retries:
                    raise ExtractError(f"GET {url} failed: {exc}") from exc
                log.warning("GET %s network error (attempt %s): %s", url, attempt, exc)
            else:
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code not in RETRYABLE_STATUS or attempt == self.max_retries:
                    raise ExtractError(f"GET {url} returned {resp.status_code}: {resp.text[:200]}")
                log.warning("GET %s returned %s (attempt %s)", url, resp.status_code, attempt)
            time.sleep(self.backoff_seconds * 2 ** (attempt - 1))
        raise ExtractError(f"GET {url} exhausted retries")  # pragma: no cover

    def get_daily_candles(
        self, product_id: str, start: datetime, end: datetime
    ) -> list[list[float]]:
        """Return raw daily candles whose bucket start falls in ``[start, end)``."""
        candles: list[list[float]] = []
        for chunk_start, chunk_end in date_chunks(start, end):
            # Coinbase treats `end` as inclusive; ask for one second less to stay half-open.
            params = {
                "granularity": DAILY_GRANULARITY_SECONDS,
                "start": _iso(chunk_start),
                "end": _iso(chunk_end - timedelta(seconds=1)),
            }
            batch = self._get(f"/products/{product_id}/candles", params)
            if not isinstance(batch, list):
                raise ExtractError(f"Unexpected payload for {product_id}: {str(batch)[:200]}")
            candles.extend(batch)
        log.info("Fetched %s candles for %s (%s -> %s)", len(candles), product_id, start, end)
        return candles


def _iso(ts: datetime) -> str:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
