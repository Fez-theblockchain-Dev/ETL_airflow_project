# Architecture and design decisions

## Run lifecycle

```
ensure_schema ─┐
plan_window ───┴─> extract[BTC..LINK] (8 mapped tasks, max 4 in parallel)
                     └─> stage ─> build_marts ─> quality_gate
```

1. **ensure_schema** applies `sql/ddl/001_warehouse.sql`. The DDL is idempotent, so schema
   changes ship with the code and apply on the next run.
2. **plan_window** turns the run's data interval (or trigger time, for manual runs) into a
   half-open UTC window `[start, end)`. `end` is midnight today, so today's partial candle is
   never loaded.
3. **extract** (mapped per asset) calls the Coinbase candles endpoint in chunks of up to 300
   days. It retries 429 and 5xx responses with exponential backoff, and fails fast on other
   4xx errors. The untouched response goes into `raw.api_batches`; only the batch id travels
   through XCom.
4. **stage** reads this run's raw batches, types and validates them, and upserts into
   `staging.daily_prices` in one transaction. Rejected rows go to `audit.rejected_records`.
5. **build_marts** rebuilds `marts.fct_daily_metrics` inside a transaction, so dashboard
   readers see either the old version or the new one, never a half-built table.
6. **quality_gate** runs the checks, commits the results, and then fails the task if any
   `error` check failed.

## Decisions and trade-offs

**Why keep the raw layer?** Replaying is cheap, and it makes debugging possible. If a
transformation bug ships, staging can be rebuilt from `raw` without calling the API again,
and you can always see exactly what the source returned.

**Why a full rebuild of the fact table?** At about 3,000 rows a year, a rebuild takes
milliseconds, and it keeps the window metrics (200-day moving average, running peak)
correct after a backfill. The model's header notes how it becomes incremental at scale.

**Why `DELETE` instead of `TRUNCATE` in the rebuild?** `TRUNCATE` takes an `ACCESS EXCLUSIVE`
lock, which would block dashboard queries for the whole rebuild. `DELETE` + `INSERT` in one
transaction keeps readers on the previous snapshot through MVCC.

**Why do moving averages start out NULL?** A "30-day average" computed from 5 days of history
would be misleading. Each window metric is NULL until its window is full.

**Why is the pipeline a package instead of code in the DAG?** The DAG processor re-parses
DAG files every few seconds, so the DAG imports only lightweight modules and loads pandas
inside the tasks. Keeping the logic in `src/crypto_etl` also makes it testable without
Airflow and runnable from a CLI.

**Why mapped tasks per asset?** One failing asset retries on its own without re-fetching the
others, and the Airflow UI shows per-asset status. `max_active_tis_per_dagrun=4` keeps the
public API's rate limit comfortable.

**Why a separate read-only role for the dashboard?** It follows least privilege: the
dashboard can only `SELECT` from `marts` and `audit`. Default privileges cover tables that
are created later.

## Local verification

Run before publishing:

- `make test`: 19 unit tests plus 2 dashboard smoke tests
- `make test-integration`: 4 tests against Postgres 16, covering a full run, an idempotent
  re-run, quarantine, and a quality-gate failure
- DAG integrity tests and `airflow dags test crypto_prices_daily` on Airflow 3.4.1: all 13
  task instances succeeded against the live API
