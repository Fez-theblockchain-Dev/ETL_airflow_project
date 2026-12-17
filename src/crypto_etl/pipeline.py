"""Pipeline steps. Each function is one unit of work an orchestrator can schedule and retry.

Data passed between steps is small (window bounds, batch ids, counts); the data itself
stays in the warehouse. That keeps Airflow XComs tiny and makes every step re-runnable.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone

from crypto_etl import config, db, load, quality, transform
from crypto_etl.extract import CoinbaseClient

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Window:
    """Half-open extraction window ``[start, end)`` aligned to UTC midnight."""

    start: datetime
    end: datetime

    @property
    def end_date(self) -> date:
        return self.end.date()

    def to_dict(self) -> dict[str, str]:
        return {"start": self.start.isoformat(), "end": self.end.isoformat()}

    @classmethod
    def from_dict(cls, data: dict[str, str]) -> Window:
        return cls(datetime.fromisoformat(data["start"]), datetime.fromisoformat(data["end"]))


def plan_window(reference: datetime, lookback_days: int) -> Window:
    """Window covering the ``lookback_days`` complete UTC days before ``reference``."""
    if lookback_days < 1:
        raise ValueError("lookback_days must be >= 1")
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    end = reference.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return Window(start=end - timedelta(days=lookback_days), end=end)


def ensure_schema(dsn: str) -> None:
    with db.connect(dsn) as conn:
        db.run_sql_file(conn, "ddl/001_warehouse.sql")
        load.upsert_dim_asset(conn)
    log.info("Warehouse schema is up to date")


def extract_to_raw(
    dsn: str, product_id: str, window: Window, run_id: str, client: CoinbaseClient | None = None
) -> int:
    """Pull one asset's candles and land the untouched payload in ``raw``."""
    client = client or CoinbaseClient()
    candles = client.get_daily_candles(product_id, window.start, window.end)
    with db.connect(dsn) as conn:
        batch_id = load.insert_raw_batch(
            conn,
            source=config.SOURCE_NAME,
            product_id=product_id,
            window_start=window.start,
            window_end=window.end,
            run_id=run_id,
            payload=candles,
        )
    log.info("Landed %s raw candles for %s as batch %s", len(candles), product_id, batch_id)
    return batch_id


@dataclass
class StageStats:
    batches: int = 0
    raw_records: int = 0
    valid_rows: int = 0
    rejected_rows: int = 0
    upserted_rows: int = 0


def stage_batches(dsn: str, batch_ids: list[int], window: Window) -> dict[str, int]:
    """Transform raw batches and upsert them into ``staging``, in one transaction."""
    stats = StageStats()
    with db.connect(dsn) as conn:
        for batch_id, product_id, payload in load.fetch_raw_batches(conn, batch_ids):
            frame = transform.candles_to_frame(product_id, payload)
            valid, rejected = transform.validate_prices(frame, window.end_date)
            stats.batches += 1
            stats.raw_records += len(payload)
            stats.valid_rows += len(valid)
            stats.rejected_rows += load.quarantine_rejects(conn, rejected, batch_id)
            stats.upserted_rows += load.upsert_daily_prices(conn, valid, batch_id)
    if stats.batches != len(set(batch_ids)):
        raise RuntimeError(f"Expected {len(set(batch_ids))} raw batches, found {stats.batches}")
    log.info("Staging stats: %s", stats)
    return asdict(stats)


def build_marts(dsn: str) -> int:
    with db.connect(dsn) as conn:
        db.run_sql_file(conn, "marts/fct_daily_metrics.sql")
        rows = conn.execute("SELECT count(*) FROM marts.fct_daily_metrics").fetchone()[0]
    log.info("Rebuilt marts.fct_daily_metrics with %s rows", rows)
    return int(rows)


def check_quality(dsn: str, window: Window, run_id: str) -> list[dict[str, object]]:
    # Results are committed before raising so failed checks stay visible in `audit`.
    with db.connect(dsn) as conn:
        results = quality.run_checks(conn, as_of=window.end_date, run_id=run_id)
    quality.raise_on_failures(results)
    return [{**asdict(r), "passed": r.passed} for r in results]


def run_all(dsn: str, window: Window, run_id: str) -> None:
    """Run every step in order without an orchestrator (used by the CLI and tests)."""
    ensure_schema(dsn)
    client = CoinbaseClient()
    batch_ids = [extract_to_raw(dsn, p, window, run_id, client) for p in config.PRODUCT_IDS]
    stage_batches(dsn, batch_ids, window)
    build_marts(dsn)
    check_quality(dsn, window, run_id)
