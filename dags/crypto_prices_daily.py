"""
### Crypto prices: daily ETL

Pulls daily OHLCV candles for a basket of crypto assets from the public Coinbase
Exchange API, lands the raw JSON, validates and upserts it into `staging`, rebuilds the
analytics marts and gates the run on data-quality checks.

```
ensure_schema ─┐
plan_window ───┴─> extract[asset] (mapped, one per asset) ─> stage ─> build_marts ─> quality_gate
```

* **Idempotent**: every write is an upsert or a rebuild, so any run can be retried.
* **Incremental**: a normal run re-loads the last `lookback_days` (default 7) complete days.
* **Backfill**: trigger with config `{"lookback_days": 365}` (see `make backfill`).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pendulum
from airflow.sdk import BaseHook, Param, dag, get_current_context, task
from psycopg.conninfo import make_conninfo

# Only lightweight modules at top level: the DAG processor re-parses this file often,
# so pandas/requests (via crypto_etl.pipeline) are imported inside the tasks.
from crypto_etl import config

WAREHOUSE_CONN_ID = "warehouse_postgres"


def _warehouse_dsn() -> str:
    conn = BaseHook.get_connection(WAREHOUSE_CONN_ID)
    return make_conninfo(
        host=conn.host,
        port=conn.port or 5432,
        dbname=conn.schema,
        user=conn.login,
        password=conn.password,
    )


def _run_reference_time() -> datetime:
    """End of the data interval for scheduled runs; trigger time for manual runs."""
    ctx = get_current_context()
    dag_run = ctx["dag_run"]
    return (
        ctx.get("data_interval_end")
        or getattr(dag_run, "run_after", None)
        or datetime.now(timezone.utc)
    )


@dag(
    dag_id="crypto_prices_daily",
    description="Coinbase daily candles -> Postgres warehouse -> dashboard marts",
    doc_md=__doc__,
    # 00:30 UTC: the previous day's candle has closed.
    schedule="30 0 * * *",
    start_date=pendulum.datetime(2026, 1, 1, tz="UTC"),
    catchup=False,
    max_active_runs=1,
    default_args={
        "owner": "data-engineering",
        "retries": 2,
        "retry_delay": timedelta(minutes=2),
        "retry_exponential_backoff": True,
    },
    params={
        "lookback_days": Param(
            config.DEFAULT_LOOKBACK_DAYS,
            type="integer",
            minimum=1,
            maximum=2000,
            description="Complete days to (re)load ending yesterday. Use 365+ to backfill.",
        )
    },
    tags=["etl", "crypto", "coinbase"],
)
def crypto_prices_daily():
    @task
    def ensure_schema() -> None:
        from crypto_etl import pipeline

        pipeline.ensure_schema(_warehouse_dsn())

    @task
    def plan_window(params: dict | None = None) -> dict[str, str]:
        from crypto_etl import pipeline

        lookback = int((params or {}).get("lookback_days", config.DEFAULT_LOOKBACK_DAYS))
        return pipeline.plan_window(_run_reference_time(), lookback).to_dict()

    @task(max_active_tis_per_dagrun=4)
    def extract(product_id: str, window: dict[str, str]) -> int:
        from crypto_etl import pipeline

        run_id = get_current_context()["run_id"]
        return pipeline.extract_to_raw(
            _warehouse_dsn(), product_id, pipeline.Window.from_dict(window), run_id
        )

    @task
    def stage(batch_ids: list[int], window: dict[str, str]) -> dict[str, int]:
        from crypto_etl import pipeline

        return pipeline.stage_batches(
            _warehouse_dsn(), list(batch_ids), pipeline.Window.from_dict(window)
        )

    @task
    def build_marts() -> int:
        from crypto_etl import pipeline

        return pipeline.build_marts(_warehouse_dsn())

    @task
    def quality_gate(window: dict[str, str]) -> list[dict]:
        from crypto_etl import pipeline

        run_id = get_current_context()["run_id"]
        return pipeline.check_quality(_warehouse_dsn(), pipeline.Window.from_dict(window), run_id)

    schema = ensure_schema()
    window = plan_window()
    batch_ids = extract.partial(window=window).expand(product_id=list(config.PRODUCT_IDS))
    schema >> batch_ids

    staged = stage(batch_ids, window)
    marts = build_marts()
    staged >> marts >> quality_gate(window)


crypto_prices_daily()
