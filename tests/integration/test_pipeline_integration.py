"""End-to-end pipeline against a real Postgres, with the HTTP API faked.

Needs TEST_WAREHOUSE_DSN pointing at a disposable database: the tables are emptied.
    make test-integration   (creates `warehouse_test` in the compose Postgres)
"""

from __future__ import annotations

import os
from datetime import datetime, timezone

import psycopg
import pytest
from factories import make_candles

from crypto_etl import config, pipeline
from crypto_etl.quality import DataQualityError

pytestmark = pytest.mark.integration

DSN = os.getenv("TEST_WAREHOUSE_DSN")
if not DSN:
    pytest.skip("TEST_WAREHOUSE_DSN not set", allow_module_level=True)

NOW = datetime(2026, 12, 16, 3, 0, tzinfo=timezone.utc)
WINDOW = pipeline.plan_window(NOW, lookback_days=60)


class FakeClient:
    """Stands in for CoinbaseClient: 61 candles per asset, one of them for 'today'."""

    def __init__(self, bad_product: str | None = None):
        self.bad_product = bad_product

    def get_daily_candles(self, product_id, start, end):
        candles = make_candles(start, (end - start).days + 1, base=10.0 + len(product_id))
        if product_id == self.bad_product:
            candles[5][2] = -1.0  # corrupt one high price
        return candles


@pytest.fixture(autouse=True)
def clean_db():
    pipeline.ensure_schema(DSN)
    with psycopg.connect(DSN) as conn:
        conn.execute(
            "TRUNCATE marts.fct_daily_metrics, staging.daily_prices, audit.rejected_records, "
            "audit.data_quality_results, raw.api_batches RESTART IDENTITY CASCADE"
        )


def run(run_id: str, client: FakeClient) -> dict:
    batch_ids = [
        pipeline.extract_to_raw(DSN, p, WINDOW, run_id, client) for p in config.PRODUCT_IDS
    ]
    stats = pipeline.stage_batches(DSN, batch_ids, WINDOW)
    pipeline.build_marts(DSN)
    pipeline.check_quality(DSN, WINDOW, run_id)
    return stats


def scalar(sql: str):
    with psycopg.connect(DSN) as conn:
        return conn.execute(sql).fetchone()[0]


def test_full_run_loads_staging_marts_and_passes_quality():
    stats = run("test_run_1", FakeClient())
    n_assets = len(config.PRODUCT_IDS)

    assert stats["upserted_rows"] == 60 * n_assets  # today's partial candle excluded
    assert scalar("SELECT count(*) FROM marts.fct_daily_metrics") == 60 * n_assets
    assert scalar("SELECT max(price_date) FROM staging.daily_prices").isoformat() == "2026-12-15"
    assert scalar("SELECT bool_and(passed) FROM audit.data_quality_results") is True
    # First 29 days have no 30-day average, the rest do.
    assert (
        scalar(
            "SELECT count(*) FROM marts.fct_daily_metrics WHERE product_id='BTC-USD' "
            "AND ma_30 IS NOT NULL"
        )
        == 31
    )


def test_rerun_is_idempotent():
    run("test_run_1", FakeClient())
    stats = run("test_run_2", FakeClient())
    assert stats["upserted_rows"] == 0  # nothing changed, nothing rewritten
    assert scalar("SELECT count(*) FROM staging.daily_prices") == 60 * len(config.PRODUCT_IDS)


def test_bad_rows_are_quarantined_not_loaded():
    stats = run("test_run_bad", FakeClient(bad_product="ETH-USD"))
    assert stats["rejected_rows"] == 1
    assert scalar("SELECT reason FROM audit.rejected_records") == "non_positive_price"


def test_quality_gate_fails_when_an_asset_is_missing():
    run("test_run_1", FakeClient())
    with psycopg.connect(DSN) as conn:
        conn.execute("DELETE FROM marts.fct_daily_metrics WHERE product_id = 'SOL-USD'")
        conn.execute("DELETE FROM staging.daily_prices WHERE product_id = 'SOL-USD'")
    with pytest.raises(DataQualityError, match="expected_assets_present"):
        pipeline.check_quality(DSN, WINDOW, "test_run_dq")
    # The failed results are still recorded for the dashboard.
    assert (
        scalar(
            "SELECT count(*) FROM audit.data_quality_results WHERE run_id='test_run_dq' "
            "AND NOT passed"
        )
        >= 1
    )
