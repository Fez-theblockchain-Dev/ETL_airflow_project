# Crypto Market ETL Pipeline

[![CI](https://github.com/Fez-theblockchain-Dev/ETL_airflow_project/actions/workflows/ci.yml/badge.svg)](https://github.com/Fez-theblockchain-Dev/ETL_airflow_project/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12-blue)
![Airflow](https://img.shields.io/badge/Apache%20Airflow-3.4-017CEE)
![Postgres](https://img.shields.io/badge/PostgreSQL-16-336791)
![Streamlit](https://img.shields.io/badge/Streamlit-dashboard-FF4B4B)

An end-to-end batch data pipeline that pulls daily market data for eight cryptocurrencies
from the public Coinbase Exchange API, lands it in a layered Postgres warehouse, models it
into analytics tables with SQL, gates every run on data-quality checks, and serves the
results in an interactive Streamlit dashboard. It runs on Apache Airflow 3.

![Dashboard overview](docs/images/dashboard-overview.jpg)

## What this project demonstrates

| Area | How |
|---|---|
| **Orchestration** | Airflow 3 TaskFlow DAG with dynamic task mapping (one extract task per asset), retries with exponential backoff, `max_active_runs=1`, and runtime params for backfills |
| **Layered warehouse** | `raw` (untouched JSON) → `staging` (typed, validated) → `marts` (analytics), plus an `audit` schema |
| **Idempotency** | Every write is an upsert or a transactional rebuild, so a run can be retried or replayed safely. Re-running a window changes 0 rows |
| **Incremental loads + backfills** | Daily runs re-load a 7-day overlap to catch late corrections; one parameter loads years of history |
| **Data quality** | 8 SQL checks after every load. `error` checks fail the run, `warn` checks are logged. Results are stored and shown in the dashboard. Bad rows are quarantined with a reason, never silently dropped |
| **SQL modeling** | Window functions for returns, 7/30/200-day moving averages, annualized volatility and drawdown |
| **Security** | Separate DB roles: the pipeline owns the warehouse, and the dashboard uses a **read-only** role limited to `marts` and `audit` |
| **Testing & CI** | Unit tests, integration tests against real Postgres, a DAG integrity test on real Airflow, and a headless dashboard smoke test, all in GitHub Actions |
| **Reproducibility** | One `docker compose` stack, pinned versions, `make` targets for every workflow |

## Architecture

```mermaid
flowchart LR
    API["Coinbase Exchange API<br/>daily OHLCV candles"]

    subgraph Airflow["Apache Airflow 3 · daily 00:30 UTC"]
        direction TB
        E["extract<br/>(mapped × 8 assets)"] --> S["stage<br/>validate · dedupe · upsert"]
        S --> M["build_marts<br/>SQL window functions"]
        M --> Q["quality_gate<br/>8 checks"]
    end

    subgraph WH["Postgres warehouse"]
        direction TB
        RAW[("raw.api_batches<br/>JSONB payloads")]
        STG[("staging.daily_prices")]
        MART[("marts.fct_daily_metrics<br/>marts.dim_asset")]
        AUD[("audit.data_quality_results<br/>audit.rejected_records")]
    end

    API --> E
    E --> RAW
    S --> STG
    S -. bad rows .-> AUD
    M --> MART
    Q --> AUD
    MART --> D["Streamlit dashboard<br/>(read-only role)"]
    AUD --> D
```

More detail, including the design decisions and trade-offs, is in [docs/architecture.md](docs/architecture.md).

## Quick start

**Requirements:** Docker Desktop (4.x or newer, with about 4 GB of memory for Docker) and `make`.

```bash
git clone https://github.com/Fez-theblockchain-Dev/ETL_airflow_project.git
cd ETL_airflow_project
make up          # builds images, starts Postgres + Airflow + dashboard
make backfill    # loads 365 days of history (takes about a minute)
```

| Service | URL | Login |
|---|---|---|
| Airflow UI | http://localhost:8080 | `admin` / `admin` |
| Dashboard | http://localhost:8501 | none |
| Warehouse (any SQL client) | `localhost:5433`, db `warehouse` | `etl` / `etl` |

After that, the DAG runs by itself every day. Run `make help` to list every command.

## The dashboard

Three views, all driven by the same filter row (asset, time range, comparison set):

- **Market overview**: relative performance indexed to 100, a risk-vs-return scatter,
  a correlation heatmap of daily returns, and the latest snapshot table.
- **Asset deep dive**: KPI tiles, price with 30- and 200-day moving averages, and drawdown from peak.
- **Pipeline health**: results of the latest quality-gate run, recent pipeline runs, and row counts.
  The data-quality status also shows in the header of every page.

| Asset deep dive | Pipeline health |
|---|---|
| ![Asset view](docs/images/dashboard-asset.jpg) | ![Pipeline health](docs/images/dashboard-pipeline-health.jpg) |

The colors are a palette checked for color-vision deficiency, and each color is tied to an
asset, so filtering never repaints the remaining series. Lines also carry direct end labels,
so you never have to read identity from color alone.

**Hosting it for free:** without `DASHBOARD_DSN` set, the dashboard reads a CSV snapshot from
`dashboard/sample_data/` (refresh it with `make snapshot`). That means you can deploy
`dashboard/app.py` to [Streamlit Community Cloud](https://streamlit.io/cloud) with no database.

## Data model

| Table | Grain | Notes |
|---|---|---|
| `raw.api_batches` | one API response per asset per run | Untouched JSONB payload plus window, run id and record count. Append-only, so it supports replay and audit |
| `staging.daily_prices` | asset × day | Typed OHLCV. PK `(product_id, price_date)`. Upserts write only when values actually changed (`IS DISTINCT FROM`) |
| `marts.dim_asset` | asset | Symbol and display name |
| `marts.fct_daily_metrics` | asset × day | Returns (1/7/30-day), moving averages (7/30/200), 30-day annualized volatility, running peak and drawdown |
| `marts.v_asset_summary` | asset | Latest row per asset (view) |
| `audit.data_quality_results` | check × run | Every check result, passed or not |
| `audit.rejected_records` | rejected row | The quarantined record and the reason it failed validation |

### Data-quality checks

| Check | Severity | Rule |
|---|---|---|
| `expected_assets_present` | error | Every configured asset has data |
| `prices_positive` | error | OHLC values are greater than 0 |
| `ohlc_consistent` | error | `low ≤ open, close ≤ high` |
| `no_incomplete_days` | error | No candle for a day that hasn't closed yet |
| `freshness` | error | Newest candle per asset is at most 2 days old |
| `marts_row_parity` | error | The fact table has exactly one row per staging row |
| `date_continuity` | warn | No missing days in any asset's history |
| `extreme_daily_moves` | warn | Flags daily moves above 50% (a possible bad tick) |

## Project structure

```
.
├── dags/crypto_prices_daily.py     # Airflow DAG: thin orchestration layer
├── src/crypto_etl/                 # orchestration-agnostic pipeline package
│   ├── extract.py                  #   Coinbase client: chunking, retries, backoff
│   ├── transform.py                #   typing, validation, de-duplication
│   ├── load.py                     #   raw landing, idempotent upserts, quarantine
│   ├── quality.py                  #   data-quality gate
│   ├── pipeline.py                 #   the steps the DAG schedules
│   └── __main__.py                 #   CLI: python -m crypto_etl --days 30
├── sql/
│   ├── ddl/001_warehouse.sql       # schemas, tables, views, grants (idempotent)
│   └── marts/fct_daily_metrics.sql # analytics model
├── dashboard/                      # Streamlit app (data access, charts, theme)
├── tests/
│   ├── unit/                       # no DB or network needed
│   ├── integration/                # real Postgres, faked API
│   └── test_dag_integrity.py       # runs on real Airflow
├── docker/                         # Dockerfiles + Postgres init (roles, DBs)
├── docker-compose.yml
├── Makefile
└── .github/workflows/ci.yml
```

The pipeline logic lives in a plain Python package, not in the DAG file. That keeps the DAG
small, makes every step unit-testable without Airflow, and means the same code runs from the
CLI (`make run-local`), from tests, or from another orchestrator.

## Development

```bash
make setup             # .venv with dev + dashboard deps (needs python3.12: brew install python@3.12)
make test              # unit tests
make test-integration  # integration tests against a disposable warehouse_test DB (stack must be up)
make lint              # ruff lint + format check
make run-local DAYS=30 # run the pipeline without Airflow
make psql              # SQL shell on the warehouse
```

## Roadmap

- Move the SQL models to **dbt** (tests, docs and lineage) and run them from Airflow
- Switch `fct_daily_metrics` from a full rebuild to an incremental merge once history grows
- Land raw payloads in object storage (S3/GCS) as Parquet instead of Postgres JSONB
- Add alerting (Slack or email) on quality-gate failures through Airflow callbacks
- Deploy to a managed Airflow service, such as Astronomer or Cloud Composer

## Data source

Market data comes from the public [Coinbase Exchange API](https://docs.cdp.coinbase.com/exchange/reference/exchangerestapi_getproductcandles)
(no API key needed). This is a portfolio project, not investment advice.
